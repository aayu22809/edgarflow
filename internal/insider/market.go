package insider

import (
	"fmt"
	"io"
	"math"
	"net/http"
	"regexp"
	"sort"
	"strings"
	"sync"
	"time"

	"github.com/edgarflow/edgar-lens/internal/conf"
)

var tickerInParensRE = regexp.MustCompile(`\(([A-Z][A-Z0-9.\-]{0,9})\)`)

const (
	recentSubmissionsURL = "https://efts.sec.gov/LATEST/search-index?q=%22form+type%3D4%22&dateRange=custom&startdt=%s&enddt=%s&hits.hits._source=period_of_report,file_date,entity_name,period_of_report&hits.hits.total.value=true&hits.hits.hits._source=true"
	latestFilingsURL     = "https://www.sec.gov/cgi-bin/browse-edgar?action=getcurrent&type=4&dateb=&owner=include&count=%d&search_text=&output=atom"
)

// MarketConfig controls the market-wide scan.
type MarketConfig struct {
	Limit       int
	HidePlanned bool
	MinNetFlow  *float64 // nil = no filter
	MinBuys     *float64 // nil = no filter
	MinSells    *float64 // nil = no filter
	SortByCount bool
	DateFrom    *time.Time
	DateTo      *time.Time
}

// ScanMarketActivity fetches and displays recent market-wide Form 4 activity.
func ScanMarketActivity(cfg MarketConfig) error {
	agent, err := conf.ResolveContactAgent()
	if err != nil {
		return err
	}

	limit := cfg.Limit
	if limit <= 0 {
		limit = 30
	}

	fmt.Printf("Fetching %d recent Form 4 filings...\n", limit)

	entries, err := fetchRecentForm4Index(limit*3, agent)
	if err != nil {
		return fmt.Errorf("fetch index: %w", err)
	}

	// Parse all entries concurrently
	var mu sync.Mutex
	var wg sync.WaitGroup
	results := make(map[string]*CompanyActivity)

	sem := make(chan struct{}, 5)
	for _, entry := range entries {
		entry := entry
		wg.Add(1)
		sem <- struct{}{}
		go func() {
			defer wg.Done()
			defer func() { <-sem }()
			events, err := fetchAndParseXML(entry.url, entry.ticker, entry.name, entry.accession, agent)
			if err != nil || len(events) == 0 {
				return
			}
			mu.Lock()
			defer mu.Unlock()
			key := strings.ToUpper(entry.ticker)
			if key == "" {
				key = strings.ToUpper(entry.name)
			}
			if key == "" {
				key = entry.accession
			}
			act, exists := results[key]
			if !exists {
				displayTicker := entry.ticker
				if strings.TrimSpace(displayTicker) == "" {
					displayTicker = "N/A"
				}
				act = &CompanyActivity{
					Ticker:      displayTicker,
					CompanyName: entry.name,
				}
				results[key] = act
			}
			for _, e := range events {
				if cfg.HidePlanned && e.Planned {
					continue
				}
				if cfg.DateFrom != nil && e.FilingDate.Before(*cfg.DateFrom) {
					continue
				}
				if cfg.DateTo != nil && e.FilingDate.After(*cfg.DateTo) {
					continue
				}
				act.Events = append(act.Events, e)
				switch e.Direction {
				case "buy":
					act.TotalBuys += e.TotalValue
				case "sell":
					act.TotalSells += e.TotalValue
				}
			}
			act.NetFlow = act.TotalBuys - act.TotalSells
		}()
	}
	wg.Wait()

	// Collect and apply filters
	var activities []*CompanyActivity
	for _, act := range results {
		if len(act.Events) == 0 {
			continue
		}
		if cfg.MinNetFlow != nil && math.Abs(act.NetFlow) < *cfg.MinNetFlow {
			continue
		}
		if cfg.MinBuys != nil && act.TotalBuys < *cfg.MinBuys {
			continue
		}
		if cfg.MinSells != nil && act.TotalSells < *cfg.MinSells {
			continue
		}
		activities = append(activities, act)
	}

	// Sort
	sort.Slice(activities, func(i, j int) bool {
		if cfg.SortByCount {
			return len(activities[i].Events) > len(activities[j].Events)
		}
		return math.Abs(activities[i].NetFlow) > math.Abs(activities[j].NetFlow)
	})

	if len(activities) > limit {
		activities = activities[:limit]
	}

	renderMarketActivity(activities, cfg)
	return nil
}

func renderMarketActivity(activities []*CompanyActivity, cfg MarketConfig) {
	fmt.Printf("\n%s\n", strings.Repeat("=", 70))
	fmt.Printf("MARKET-WIDE INSIDER ACTIVITY\n")
	fmt.Printf("%s\n", strings.Repeat("=", 70))

	if len(activities) == 0 {
		fmt.Println("No activity matching criteria.")
		return
	}

	for _, act := range activities {
		fmt.Printf("\n%-6s %s\n", act.Ticker, act.CompanyName)
		fmt.Printf("  Buys: %-12s  Sells: %-12s  Net: %s  (%d tx)\n",
			formatDollars(act.TotalBuys),
			formatDollars(act.TotalSells),
			formatDollars(act.NetFlow),
			len(act.Events),
		)
		// Show top 3 events
		shown := act.Events
		if len(shown) > 3 {
			shown = shown[:3]
		}
		for _, e := range shown {
			dir := "OTHER"
			switch e.Direction {
			case "buy":
				dir = "BUY "
			case "sell":
				dir = "SELL"
			}
			planned := ""
			if e.Planned {
				planned = " [planned]"
			}
			fmt.Printf("    %s  %s  %s  %s%s\n",
				e.FilingDate.Format("01/02"),
				dir,
				truncate(e.OwnerName, 18),
				formatDollars(e.TotalValue),
				planned,
			)
		}
	}
	fmt.Printf("\n%s\n", strings.Repeat("=", 70))
}

type indexEntry struct {
	ticker    string
	name      string
	url       string
	accession string
}

func fetchRecentForm4Index(count int, agent string) ([]indexEntry, error) {
	url := fmt.Sprintf(latestFilingsURL, count)
	conf.GlobalThrottle.Acquire()
	req, err := http.NewRequest("GET", url, nil)
	if err != nil {
		return nil, err
	}
	req.Header.Set("User-Agent", agent)
	resp, err := (&http.Client{Timeout: 20 * time.Second}).Do(req)
	if err != nil {
		return nil, err
	}
	defer resp.Body.Close()
	if resp.StatusCode != http.StatusOK {
		return nil, fmt.Errorf("HTTP %d for %s", resp.StatusCode, url)
	}
	body, err := io.ReadAll(resp.Body)
	if err != nil {
		return nil, err
	}

	return parseAtomEntries(string(body)), nil
}

func parseAtomEntries(body string) []indexEntry {
	// Extract hrefs and titles from atom feed
	var entries []indexEntry
	blocks := splitOnTag(body, "<entry>", "</entry>")
	for _, block := range blocks {
		href := extractTag(block, "<filing-href>", "</filing-href>")
		if href == "" {
			// Try link href attr
			href = extractAttr(block, "link", "href")
		}
		company := extractTag(block, "<company-name>", "</company-name>")
		if company == "" {
			company = extractTag(block, "<title>", "</title>")
		}
		ticker := extractTicker(block, company)
		acc := extractAccessionFromURL(href)
		if href != "" && acc != "" {
			entries = append(entries, indexEntry{
				ticker:    ticker,
				name:      strings.TrimSpace(company),
				url:       href,
				accession: acc,
			})
		}
	}
	return entries
}

func splitOnTag(s, open, close string) []string {
	var parts []string
	for {
		start := strings.Index(s, open)
		if start < 0 {
			break
		}
		end := strings.Index(s[start:], close)
		if end < 0 {
			break
		}
		parts = append(parts, s[start+len(open):start+end])
		s = s[start+end+len(close):]
	}
	return parts
}

func extractTag(s, open, close string) string {
	start := strings.Index(s, open)
	if start < 0 {
		return ""
	}
	start += len(open)
	end := strings.Index(s[start:], close)
	if end < 0 {
		return ""
	}
	return strings.TrimSpace(s[start : start+end])
}

func extractAttr(s, tag, attr string) string {
	reStr := fmt.Sprintf(`<%s[^>]*\s%s=["']([^"']*)["']`, tag, attr)
	// simple scan
	needle := attr + `="`
	idx := strings.Index(s, needle)
	if idx < 0 {
		needle = attr + `='`
		idx = strings.Index(s, needle)
	}
	if idx < 0 {
		_ = reStr
		return ""
	}
	start := idx + len(needle)
	end := strings.IndexAny(s[start:], `"'`)
	if end < 0 {
		return ""
	}
	return s[start : start+end]
}

func extractAccessionFromURL(url string) string {
	parts := strings.Split(url, "/")
	for i, p := range parts {
		if len(p) == 18 && strings.Count(p, "-") == 2 {
			_ = i
			return p
		}
		// accession without dashes
		if len(p) == 20 && !strings.Contains(p, "-") {
			// insert dashes: XXXXXXXXXX-XX-XXXXXX
			return p[:10] + "-" + p[10:12] + "-" + p[12:]
		}
	}
	return ""
}

func extractTicker(block, company string) string {
	candidates := []string{
		extractTag(block, "<ticker>", "</ticker>"),
		extractTag(block, "<symbol>", "</symbol>"),
		extractTag(block, "<issuer-trading-symbol>", "</issuer-trading-symbol>"),
	}
	for _, candidate := range candidates {
		candidate = strings.ToUpper(strings.TrimSpace(candidate))
		if candidate != "" {
			return candidate
		}
	}
	m := tickerInParensRE.FindStringSubmatch(strings.ToUpper(company))
	if len(m) == 2 {
		return m[1]
	}
	return ""
}
