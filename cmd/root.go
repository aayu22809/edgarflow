package cmd

import (
	"fmt"
	"os"

	"github.com/spf13/cobra"
)

var rootCmd = &cobra.Command{
	Use:   "sec-tracker",
	Short: "SEC Filing Tracker — fetch, download, and analyze SEC filings",
	Long: `SEC Filing Tracker

Core Commands:
  track   <ticker>         Smart tracking with analysis  ⭐
  fetch   <ticker>         Download SEC filings
  scan    <ticker|query>   Lookup CIK for ticker symbol
  analyze <ticker>         AI-powered filing analysis

Service Commands:
  form4   <ticker...>      Insider trading (Form 4) tracker
  latest  [n]              Recent market-wide insider transactions
  monitor                  System health dashboard

Utility Commands:
  model                    Show/switch AI model
  update-key               Update OpenRouter API key`,
}

// Execute is the entry point called from main.
func Execute() {
	if err := rootCmd.Execute(); err != nil {
		fmt.Fprintln(os.Stderr, err)
		os.Exit(1)
	}
}

func init() {
	rootCmd.AddCommand(trackCmd)
	rootCmd.AddCommand(fetchCmd)
	rootCmd.AddCommand(scanCmd)
	rootCmd.AddCommand(analyzeCmd)
	rootCmd.AddCommand(form4Cmd)
	rootCmd.AddCommand(latestCmd)
	rootCmd.AddCommand(monitorCmd)
	rootCmd.AddCommand(modelCmd)
	rootCmd.AddCommand(updateKeyCmd)
	rootCmd.AddCommand(multiCmd)
}
