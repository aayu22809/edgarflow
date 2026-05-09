package insider

import (
	"fmt"
	"math"
	"sort"
	"strings"
	"time"

	"github.com/edgarflow/edgar-lens/internal/conf"
	"github.com/edgarflow/edgar-lens/internal/edgar"
	"github.com/edgarflow/edgar-lens/internal/registry"
)

// CompanyConfig controls the company Form 4 query.
type CompanyConfig struct {
	Tickers     []string
	RecentCount int
	HidePlanned bool
	DaysBack    int      // 0 = no limit
	DateFrom    *time.Time
	DateTo      *time.Time
}

// FetchCompanyActivity retrieves and displays Form 4 activity for the given tickers.
func FetchCompanyActivity(cfg CompanyConfig) error {
	agent, err := conf.ResolveContactAgent()
	if err != nil {
		return err
	}

	reg, err := registry.Load()
	if err != nil {
		return err
	}

	for _, tk := range cfg.Tickers {
		profile, ok := reg.ResolveTicker(tk)
		if !ok {
			fmt.Printf("Ticker %q not found\n", tk)
			continue
		}
		if err := processCompany(profile, cfg, agent); err != nil {
			fmt.Printf("Error processing %s: %v\n", tk, err)
		}
	}
	return nil
}

func processCompany(profile registry.CompanyRecord, cfg CompanyConfig, agent string) error {
	cl, err := edgar.NewClient()
	if err != nil {
		return err
	}

	rec, err := cl.RetrieveSubmissions(profile.CIK)
	if err != nil {
		return fmt.Errorf("fetch submissions: %w", err)
	}
	rec.CIK = profile.CIK

	cols := rec.Filings.Recent
	n := len(cols.FormType)

	var allEvents []OwnershipEvent

	for i := 0; i < n; i++ {
		if cols.FormType[i] != "4" {
			continue
		}
		filingDate, err := time.Parse("2006-01-02", cols.FilingDate[i])
		if err != nil {
			continue
		}
		// Date filters
		if cfg.DaysBack > 0 && filingDate.Before(time.Now().AddDate(0, 0, -cfg.DaysBack)) {
			continue
		}
		if cfg.DateFrom != nil && filingDate.Before(*cfg.DateFrom) {
			continue
		}
		if cfg.DateTo != nil && filingDate.After(*cfg.DateTo) {
			continue
		}

		acc := cols.AccessionNumber[i]
		accNoDash := strings.ReplaceAll(acc, "-", "")
		cikStripped := strings.TrimLeft(profile.CIK, "0")
		if cikStripped == "" {
			cikStripped = "0"
		}
		indexURL := fmt.Sprintf("https://www.sec.gov/Archives/edgar/data/%s/%s/%s-index.htm",
			cikStripped, accNoDash, acc)

		events, err := fetchAndParseXML(indexURL, profile.Ticker, profile.Name, acc, agent)
		if err != nil {
			continue
		}
		allEvents = append(allEvents, events...)

		if cfg.RecentCount > 0 && len(allEvents) >= cfg.RecentCount+30 {
			break
		}
	}

	// Filter planned
	if cfg.HidePlanned {
		var filtered []OwnershipEvent
		for _, e := range allEvents {
			if !e.Planned {
				filtered = append(filtered, e)
			}
		}
		allEvents = filtered
	}

	// Sort by date desc
	sort.Slice(allEvents, func(i, j int) bool {
		return allEvents[i].FilingDate.After(allEvents[j].FilingDate)
	})

	if cfg.RecentCount > 0 && len(allEvents) > cfg.RecentCount {
		allEvents = allEvents[:cfg.RecentCount]
	}

	renderCompanyActivity(profile, allEvents)
	return nil
}

func renderCompanyActivity(profile registry.CompanyRecord, events []OwnershipEvent) {
	fmt.Printf("\n%s\n", strings.Repeat("=", 60))
	fmt.Printf("INSIDER ACTIVITY — %s (%s)\n", profile.Name, profile.Ticker)
	fmt.Printf("%s\n", strings.Repeat("=", 60))

	if len(events) == 0 {
		fmt.Println("No transactions found.")
		return
	}

	var totalBuys, totalSells float64
	for _, e := range events {
		symbol := "OTHER"
		switch e.Direction {
		case "buy":
			symbol = "BUY "
			totalBuys += e.TotalValue
		case "sell":
			symbol = "SELL"
			totalSells += e.TotalValue
		}
		planned := ""
		if e.Planned {
			planned = " [planned]"
		}
		fmt.Printf("%s  %s  %-20s  %-15s  %s%s\n",
			e.FilingDate.Format("2006-01-02"),
			symbol,
			truncate(e.OwnerName, 20),
			abbreviateRole(e.Role),
			formatDollars(e.TotalValue),
			planned,
		)
	}

	net := totalBuys - totalSells
	fmt.Printf("\n  Total Buys:  %s\n", formatDollars(totalBuys))
	fmt.Printf("  Total Sells: %s\n", formatDollars(totalSells))
	fmt.Printf("  Net Flow:    %s\n", formatDollars(net))
	fmt.Printf("%s\n", strings.Repeat("=", 60))
}

func formatDollars(v float64) string {
	abs := math.Abs(v)
	switch {
	case abs >= 1e9:
		return fmt.Sprintf("$%.1fB", v/1e9)
	case abs >= 1e6:
		return fmt.Sprintf("$%.1fM", v/1e6)
	case abs >= 1e3:
		return fmt.Sprintf("$%.0fK", v/1e3)
	default:
		return fmt.Sprintf("$%.0f", v)
	}
}

func abbreviateRole(role string) string {
	m := map[string]string{
		"Chief Financial Officer":   "CFO",
		"Chief Executive Officer":   "CEO",
		"Chief Operating Officer":   "COO",
		"Chief Technology Officer":  "CTO",
		"Chief Information Officer": "CIO",
		"Executive Vice President":  "EVP",
		"Senior Vice President":     "SVP",
		"Vice President":            "VP",
		"Director":                  "Dir",
		"10% Owner":                 "10%",
		"General Counsel":           "GC",
		"President":                 "Pres",
	}
	for full, abbr := range m {
		role = strings.ReplaceAll(role, full, abbr)
	}
	if len(role) > 15 {
		role = role[:12] + "..."
	}
	return role
}

func truncate(s string, max int) string {
	if len(s) <= max {
		return s
	}
	return s[:max-3] + "..."
}
