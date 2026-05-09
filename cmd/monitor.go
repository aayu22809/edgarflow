package cmd

import (
	"fmt"

	"github.com/edgarflow/edgar-lens/internal/health"
	"github.com/spf13/cobra"
)

var (
	monVerbose    bool
	monExportFile string
	monAlerts     bool
	monJSON       bool
)

var monitorCmd = &cobra.Command{
	Use:   "monitor",
	Short: "System health dashboard for the filing tracker",
	RunE: func(cmd *cobra.Command, args []string) error {
		switch {
		case monJSON:
			return health.PrintJSON()
		case monAlerts:
			alerts := health.CheckAlerts()
			if len(alerts) == 0 {
				fmt.Println("No alerts")
			} else {
				fmt.Println("ALERTS:")
				for _, a := range alerts {
					fmt.Printf("   %s\n", a)
				}
			}
		case monExportFile != "":
			return health.ExportMetrics(monExportFile)
		default:
			health.Dashboard(monVerbose)
		}
		return nil
	},
}

func init() {
	monitorCmd.Flags().BoolVarP(&monVerbose, "verbose", "v", false, "Show detailed disk usage")
	monitorCmd.Flags().StringVar(&monExportFile, "export", "", "Export metrics to JSON file")
	monitorCmd.Flags().BoolVar(&monAlerts, "alerts", false, "Check for alert conditions only")
	monitorCmd.Flags().BoolVar(&monJSON, "json", false, "Output in JSON format")
}
