package cmd

import (
	"fmt"
	"strconv"
	"strings"

	"github.com/edgarflow/edgar-lens/internal/insider"
	"github.com/spf13/cobra"
)

var (
	latestHidePlanned bool
	latestMinArg      string
	latestSortByCount bool
	latestDateRange   string
)

var latestCmd = &cobra.Command{
	Use:   "latest [n]",
	Short: "Recent market-wide insider transactions",
	Example: `  sec-tracker latest 50
  sec-tracker latest 30 --hide-planned
  sec-tracker latest 40 --min 100000
  sec-tracker latest today
  sec-tracker latest "7/20/25 - 7/25/25"`,
	Args: cobra.MaximumNArgs(1),
	RunE: func(cmd *cobra.Command, args []string) error {
		cfg := insider.MarketConfig{
			HidePlanned: latestHidePlanned,
			SortByCount: latestSortByCount,
		}

		// Parse positional arg: could be count or date range
		if len(args) > 0 {
			arg := args[0]
			if n, err := strconv.Atoi(arg); err == nil {
				cfg.Limit = n
			} else {
				latestDateRange = arg
			}
		}
		if cfg.Limit == 0 {
			cfg.Limit = 30
		}

		if latestDateRange != "" {
			from, to, err := parseDateRange(latestDateRange)
			if err != nil {
				return fmt.Errorf("invalid date range: %w", err)
			}
			cfg.DateFrom = from
			cfg.DateTo = to
		}

		if latestMinArg != "" {
			if err := parseMinFilter(latestMinArg, &cfg); err != nil {
				return err
			}
		}

		return insider.ScanMarketActivity(cfg)
	},
}

func init() {
	latestCmd.Flags().BoolVar(&latestHidePlanned, "hide-planned", false, "Hide planned transactions")
	latestCmd.Flags().StringVar(&latestMinArg, "min", "", "Minimum activity: 100000, +500000 (buys), -1000000 (sells)")
	latestCmd.Flags().BoolVarP(&latestSortByCount, "most-active", "m", false, "Sort by transaction count")
	latestCmd.Flags().StringVar(&latestDateRange, "range", "", `Date range filter`)
}

func parseMinFilter(s string, cfg *insider.MarketConfig) error {
	s = strings.TrimSpace(s)
	if strings.HasPrefix(s, "+") {
		v, err := strconv.ParseFloat(s[1:], 64)
		if err != nil {
			return fmt.Errorf("invalid --min value: %s", s)
		}
		cfg.MinBuys = &v
		return nil
	}
	if strings.HasPrefix(s, "-") {
		v, err := strconv.ParseFloat(s[1:], 64)
		if err != nil {
			return fmt.Errorf("invalid --min value: %s", s)
		}
		cfg.MinSells = &v
		return nil
	}
	v, err := strconv.ParseFloat(s, 64)
	if err != nil {
		return fmt.Errorf("invalid --min value: %s", s)
	}
	cfg.MinNetFlow = &v
	return nil
}
