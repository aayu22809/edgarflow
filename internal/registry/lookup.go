package registry

import (
	"encoding/json"
	"fmt"
	"net/http"
	"os"
	"sort"
	"strings"
	"time"

	"github.com/edgarflow/edgar-lens/internal/conf"
)

const (
	tickerIndexURL = "https://www.sec.gov/files/company_tickers.json"
	cacheFile      = "company_tickers_cache.json"
	cacheTTL       = 24 * time.Hour
)

type tickerEntry struct {
	CIKStr int    `json:"cik_str"`
	Ticker string `json:"ticker"`
	Title  string `json:"title"`
}

// CompanyRecord is the resolved data for a company.
type CompanyRecord struct {
	CIK    string
	Ticker string
	Name   string
}

// Registry maps tickers to CIKs using the SEC company ticker file.
type Registry struct {
	idx map[string]CompanyRecord // uppercase ticker → record
}

// Load constructs a Registry, using a local cache if present.
func Load() (*Registry, error) {
	raw, err := loadRaw()
	if err != nil {
		return nil, err
	}
	r := &Registry{idx: make(map[string]CompanyRecord, len(raw))}
	for _, e := range raw {
		tk := strings.ToUpper(e.Ticker)
		r.idx[tk] = CompanyRecord{
			CIK:    fmt.Sprintf("%010d", e.CIKStr),
			Ticker: tk,
			Name:   e.Title,
		}
	}
	return r, nil
}

// ResolveTicker returns the CompanyRecord for a ticker symbol.
func (r *Registry) ResolveTicker(ticker string) (CompanyRecord, bool) {
	rec, ok := r.idx[strings.ToUpper(ticker)]
	return rec, ok
}

// SearchCompanies returns up to 10 companies matching the query in ticker or name.
func (r *Registry) SearchCompanies(query string) []CompanyRecord {
	q := strings.ToUpper(query)
	var out []CompanyRecord
	for tk, rec := range r.idx {
		if strings.Contains(tk, q) || strings.Contains(strings.ToUpper(rec.Name), q) {
			out = append(out, rec)
		}
	}
	sort.Slice(out, func(i, j int) bool {
		ei := out[i].Ticker != q
		ej := out[j].Ticker != q
		if ei != ej {
			return !ei
		}
		return out[i].Ticker < out[j].Ticker
	})
	if len(out) > 10 {
		out = out[:10]
	}
	return out
}

func loadRaw() (map[string]tickerEntry, error) {
	if fi, err := os.Stat(cacheFile); err == nil && time.Since(fi.ModTime()) < cacheTTL {
		data, err := os.ReadFile(cacheFile)
		if err == nil {
			var m map[string]tickerEntry
			if json.Unmarshal(data, &m) == nil {
				return m, nil
			}
		}
	}
	return fetchAndCache()
}

func fetchAndCache() (map[string]tickerEntry, error) {
	fmt.Println("Fetching company tickers from SEC...")
	agent, err := conf.ResolveContactAgent()
	if err != nil {
		return nil, err
	}
	conf.GlobalThrottle.Acquire()
	cl := &http.Client{Timeout: 15 * time.Second}
	req, err := http.NewRequest("GET", tickerIndexURL, nil)
	if err != nil {
		return nil, err
	}
	req.Header.Set("User-Agent", agent)
	resp, err := cl.Do(req)
	if err != nil {
		return nil, fmt.Errorf("fetch tickers: %w", err)
	}
	defer resp.Body.Close()
	if resp.StatusCode != http.StatusOK {
		return nil, fmt.Errorf("fetch tickers: HTTP %d", resp.StatusCode)
	}
	var m map[string]tickerEntry
	if err := json.NewDecoder(resp.Body).Decode(&m); err != nil {
		return nil, fmt.Errorf("decode tickers: %w", err)
	}
	data, _ := json.Marshal(m)
	os.WriteFile(cacheFile, data, 0644)
	return m, nil
}
