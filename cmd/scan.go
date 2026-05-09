package cmd

import (
	"fmt"

	"github.com/edgarflow/edgar-lens/internal/registry"
	"github.com/spf13/cobra"
)

var scanCmd = &cobra.Command{
	Use:   "scan <ticker|query>",
	Short: "Lookup CIK number for a ticker symbol",
	Args:  cobra.ExactArgs(1),
	RunE: func(cmd *cobra.Command, args []string) error {
		reg, err := registry.Load()
		if err != nil {
			return err
		}
		q := args[0]

		// Try exact lookup first
		if rec, ok := reg.ResolveTicker(q); ok {
			fmt.Println("\nCompany Information:")
			fmt.Println("----------------------------------------")
			fmt.Printf("Ticker: %s\n", rec.Ticker)
			fmt.Printf("Name:   %s\n", rec.Name)
			fmt.Printf("CIK:    %s\n", rec.CIK)
			return nil
		}

		// Fall through to search
		results := reg.SearchCompanies(q)
		if len(results) == 0 {
			fmt.Printf("Ticker %q not found\n", q)
			return nil
		}
		fmt.Printf("\nSearch results for %q:\n", q)
		fmt.Println("------------------------------------------------------------")
		for _, r := range results {
			fmt.Printf("%-6s | %s | %s\n", r.Ticker, r.CIK, r.Name)
		}
		return nil
	},
}
