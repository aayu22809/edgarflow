package cmd

import (
	"fmt"

	"github.com/edgarflow/edgar-lens/internal/pipeline"
	"github.com/spf13/cobra"
)

var (
	flagForceDownload bool
	flagForceAnalysis bool
	flagForms         []string
	flagCheckOnly     bool
	flagListCompanies bool
)

var trackCmd = &cobra.Command{
	Use:   "track <ticker>",
	Short: "Smart tracking: fetch, download, and analyze filings",
	Args:  cobra.MaximumNArgs(1),
	RunE: func(cmd *cobra.Command, args []string) error {
		if flagListCompanies {
			return listTrackedCompanies()
		}
		if len(args) == 0 {
			return fmt.Errorf("ticker required")
		}
		return pipeline.RunPipeline(args[0], flagForceDownload, flagForceAnalysis, flagCheckOnly, flagForms)
	},
}

var fetchCmd = &cobra.Command{
	Use:   "fetch <ticker>",
	Short: "Download SEC filings for a company",
	Args:  cobra.ExactArgs(1),
	RunE: func(cmd *cobra.Command, args []string) error {
		return pipeline.RunPipeline(args[0], false, false, false, flagForms)
	},
}

var analyzeCmd = &cobra.Command{
	Use:   "analyze <ticker>",
	Short: "AI-powered analysis of downloaded filings",
	Args:  cobra.ExactArgs(1),
	RunE: func(cmd *cobra.Command, args []string) error {
		return pipeline.RunPipeline(args[0], false, true, false, flagForms)
	},
}

func listTrackedCompanies() error {
	companies, err := pipeline.LoadTrackedCompanies()
	if err != nil {
		return err
	}
	if len(companies) == 0 {
		fmt.Println("No companies being tracked.")
		return nil
	}
	fmt.Println("Tracked companies:")
	for id := range companies {
		fmt.Printf("  - %s\n", id)
	}
	return nil
}

func init() {
	trackCmd.Flags().BoolVarP(&flagForceDownload, "force-download", "f", false, "Force re-download all filings")
	trackCmd.Flags().BoolVarP(&flagForceAnalysis, "force-analysis", "a", false, "Force re-analysis")
	trackCmd.Flags().StringArrayVarP(&flagForms, "forms", "F", nil, "Specific form types (e.g. 10-K 8-K)")
	trackCmd.Flags().BoolVarP(&flagCheckOnly, "check-only", "c", false, "Only check for updates, don't download")
	trackCmd.Flags().BoolVarP(&flagListCompanies, "list-companies", "l", false, "List tracked companies")

	fetchCmd.Flags().StringArrayVarP(&flagForms, "forms", "F", nil, "Specific form types")
	analyzeCmd.Flags().StringArrayVarP(&flagForms, "forms", "F", nil, "Specific form types")
	analyzeCmd.Flags().BoolVarP(&flagForceAnalysis, "force", "f", false, "Force re-analysis")
}
