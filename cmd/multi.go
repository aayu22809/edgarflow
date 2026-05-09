package cmd

import (
	"bufio"
	"fmt"
	"os"
	"strings"

	"github.com/edgarflow/edgar-lens/internal/pipeline"
	"github.com/spf13/cobra"
)

var multiCmd = &cobra.Command{
	Use:   "multi <subcommand>",
	Short: "Multi-company operations",
}

var multiUpdateAllCmd = &cobra.Command{
	Use:   "update-all",
	Short: "Update all tracked companies",
	RunE: func(cmd *cobra.Command, args []string) error {
		st, err := pipeline.LoadTrackedCompanies()
		if err != nil {
			return err
		}
		for id := range st {
			fmt.Printf("Updating %s...\n", id)
			if e := pipeline.RunPipeline(id, false, false, false, nil); e != nil {
				fmt.Printf("  Error: %v\n", e)
			}
		}
		return nil
	},
}

var multiAddListCmd = &cobra.Command{
	Use:   "add-list <file>",
	Short: "Add and track multiple tickers from a file",
	Args:  cobra.ExactArgs(1),
	RunE: func(cmd *cobra.Command, args []string) error {
		f, err := os.Open(args[0])
		if err != nil {
			return err
		}
		defer f.Close()
		sc := bufio.NewScanner(f)
		for sc.Scan() {
			ticker := strings.TrimSpace(sc.Text())
			if ticker == "" || strings.HasPrefix(ticker, "#") {
				continue
			}
			fmt.Printf("Adding %s...\n", ticker)
			if e := pipeline.RunPipeline(ticker, false, false, false, nil); e != nil {
				fmt.Printf("  Error: %v\n", e)
			}
		}
		return nil
	},
}

func init() {
	multiCmd.AddCommand(multiUpdateAllCmd)
	multiCmd.AddCommand(multiAddListCmd)
}
