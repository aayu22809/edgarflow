package cmd

import (
	"fmt"
	"strconv"
	"strings"
	"time"

	"github.com/edgarflow/edgar-lens/internal/insider"
	"github.com/spf13/cobra"
)

var (
	f4HidePlanned bool
	f4Recent      int
	f4DaysBack    int
	f4DateRange   string
)

var form4Cmd = &cobra.Command{
	Use:   "form4 <ticker...>",
	Short: "Insider trading (Form 4) tracker for specific companies",
	Example: `  sec-tracker form4 NVDA
  sec-tracker form4 AAPL MSFT GOOGL
  sec-tracker form4 TSLA -r 20 --hide-planned
  sec-tracker form4 MSFT --days 30 -r 10`,
	Args: cobra.MinimumNArgs(1),
	RunE: func(cmd *cobra.Command, args []string) error {
		cfg := insider.CompanyConfig{
			Tickers:     args,
			RecentCount: f4Recent,
			HidePlanned: f4HidePlanned,
			DaysBack:    f4DaysBack,
		}
		if f4DateRange != "" {
			from, to, err := parseDateRange(f4DateRange)
			if err != nil {
				return fmt.Errorf("invalid date range: %w", err)
			}
			cfg.DateFrom = from
			cfg.DateTo = to
		}
		return insider.FetchCompanyActivity(cfg)
	},
}

func init() {
	form4Cmd.Flags().BoolVarP(&f4HidePlanned, "hide-planned", "p", false, "Hide planned (10b5-1) transactions")
	form4Cmd.Flags().IntVarP(&f4Recent, "recent", "r", 0, "Number of recent transactions to show (0 = all)")
	form4Cmd.Flags().IntVarP(&f4DaysBack, "days", "d", 0, "Limit to transactions within N days")
	form4Cmd.Flags().StringVar(&f4DateRange, "range", "", `Date range: "mm/dd - mm/dd" or "today"`)
}

// parseDateRange parses "mm/dd - mm/dd" or "today" strings.
func parseDateRange(s string) (*time.Time, *time.Time, error) {
	s = strings.TrimSpace(s)
	if strings.EqualFold(s, "today") {
		nowUTC := time.Now().UTC()
		today := time.Date(nowUTC.Year(), nowUTC.Month(), nowUTC.Day(), 0, 0, 0, 0, time.UTC)
		tomorrow := today.Add(24 * time.Hour)
		return &today, &tomorrow, nil
	}

	parts := strings.SplitN(s, "-", 2)
	if len(parts) != 2 {
		return nil, nil, fmt.Errorf("expected 'mm/dd - mm/dd'")
	}
	from, err := parseMMDD(strings.TrimSpace(parts[0]))
	if err != nil {
		return nil, nil, err
	}
	to, err := parseMMDD(strings.TrimSpace(parts[1]))
	if err != nil {
		return nil, nil, err
	}
	to = to.Add(24 * time.Hour) // inclusive end
	return &from, &to, nil
}

func parseMMDD(s string) (time.Time, error) {
	fields := strings.Split(s, "/")
	year := time.Now().UTC().Year()
	var month, day int
	var err error
	switch len(fields) {
	case 2:
		month, err = strconv.Atoi(fields[0])
		if err != nil {
			return time.Time{}, err
		}
		day, err = strconv.Atoi(fields[1])
	case 3:
		month, err = strconv.Atoi(fields[0])
		if err != nil {
			return time.Time{}, err
		}
		day, err = strconv.Atoi(fields[1])
		if err != nil {
			return time.Time{}, err
		}
		yr, e2 := strconv.Atoi(fields[2])
		if e2 != nil {
			return time.Time{}, e2
		}
		if yr < 100 {
			yr += 2000
		}
		year = yr
	default:
		return time.Time{}, fmt.Errorf("invalid date %q", s)
	}
	if err != nil {
		return time.Time{}, err
	}
	return time.Date(year, time.Month(month), day, 0, 0, 0, 0, time.UTC), nil
}
