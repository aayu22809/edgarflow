package health

import (
	"encoding/json"
	"fmt"
	"os"
	"path/filepath"
	"strings"
	"time"

	"github.com/edgarflow/edgar-lens/internal/storage"
)

// Dashboard prints the system status to stdout.
func Dashboard(verbose bool) {
	state, err := storage.NewStateStore("").Load()
	if err != nil || len(state.Filings) == 0 {
		fmt.Println("No tracking state found. Run the tracker first.")
		return
	}

	fmt.Println("SEC Filing System Monitor")
	fmt.Println(strings.Repeat("=", 60))

	if !state.LastCheck.IsZero() {
		hoursAgo := time.Since(state.LastCheck).Hours()
		fmt.Printf("\nLast Check: %s (%.1f hours ago)\n",
			state.LastCheck.Format("2006-01-02 15:04:05"), hoursAgo)
	}

	stats := computeStats(state)
	fmt.Printf("\nFiling Statistics:\n")
	fmt.Printf("   Total tracked: %d\n", stats.total)
	fmt.Printf("   Last 7 days:   %d\n", stats.last7)
	fmt.Printf("   Last 30 days:  %d\n", stats.last30)
	if !stats.oldest.IsZero() && !stats.newest.IsZero() {
		fmt.Printf("   Date range:    %s to %s\n",
			stats.oldest.Format("2006-01-02"), stats.newest.Format("2006-01-02"))
	}

	fmt.Println("\nFilings by Type:")
	for _, fk := range []string{"10-K", "10-Q", "8-K", "4"} {
		fmt.Printf("   %-5s %4d filings\n", fk, stats.byForm[fk])
	}

	fmt.Println("\nAnalysis Status:")
	for _, fk := range []string{"10-K", "10-Q", "8-K", "4"} {
		if ts, ok := state.Analyzed[fk]; ok {
			needsUpdate := checkNeedsUpdate(fk, ts, state)
			status := "Up to date"
			if needsUpdate {
				status = "NEEDS UPDATE"
			}
			hoursAgo := time.Since(ts).Hours()
			fmt.Printf("   %-5s %s (last: %.1fh ago)\n", fk, status, hoursAgo)
		} else {
			fmt.Printf("   %-5s Never analyzed\n", fk)
		}
	}

	fmt.Printf("\nDisk Usage: %.1f MB\n", diskUsageMB(storage.FilingsRoot))

	if verbose {
		for _, fk := range []string{"10-K", "10-Q", "8-K", "4"} {
			mb := diskUsageMB(filepath.Join(storage.FilingsRoot, fk))
			fmt.Printf("   %-5s %.1f MB\n", fk, mb)
		}
	}

	fmt.Println(strings.Repeat("=", 60))
}

// ExportMetrics writes a JSON metrics file.
func ExportMetrics(outputFile string) error {
	data, err := buildMetricsJSON()
	if err != nil {
		return err
	}
	if err := os.WriteFile(outputFile, data, 0644); err != nil {
		return err
	}
	fmt.Printf("Metrics exported to %s\n", outputFile)
	return nil
}

// PrintJSON writes the metrics payload to stdout.
func PrintJSON() error {
	data, err := buildMetricsJSON()
	if err != nil {
		return err
	}
	fmt.Println(string(data))
	return nil
}

// buildMetricsJSON constructs the shared JSON metrics payload.
func buildMetricsJSON() ([]byte, error) {
	state, err := storage.NewStateStore("").Load()
	if err != nil {
		return nil, err
	}
	stats := computeStats(state)

	type analysisEntry struct {
		LastAnalysis string  `json:"last_analysis"`
		HoursSince   float64 `json:"hours_since"`
		NeedsUpdate  bool    `json:"needs_update"`
	}
	analysisMap := map[string]analysisEntry{}
	for fk, ts := range state.Analyzed {
		analysisMap[fk] = analysisEntry{
			LastAnalysis: ts.Format(time.RFC3339),
			HoursSince:   time.Since(ts).Hours(),
			NeedsUpdate:  checkNeedsUpdate(fk, ts, state),
		}
	}

	out := map[string]interface{}{
		"timestamp":  time.Now().Format(time.RFC3339),
		"last_check": state.LastCheck.Format(time.RFC3339),
		"filings": map[string]interface{}{
			"total":      stats.total,
			"recent_7d":  stats.last7,
			"recent_30d": stats.last30,
			"by_form":    stats.byForm,
		},
		"analysis":      analysisMap,
		"disk_usage_mb": diskUsageMB(storage.FilingsRoot),
	}

	return json.MarshalIndent(out, "", "  ")
}

// CheckAlerts returns alert strings for degraded conditions.
func CheckAlerts() []string {
	state, err := storage.NewStateStore("").Load()
	if err != nil {
		return []string{"ERROR: could not load state"}
	}
	var alerts []string
	if !state.LastCheck.IsZero() {
		h := time.Since(state.LastCheck).Hours()
		if h > 48 {
			alerts = append(alerts, fmt.Sprintf("CRITICAL: No update check in %.0f hours", h))
		} else if h > 24 {
			alerts = append(alerts, fmt.Sprintf("WARNING: No update check in %.0f hours", h))
		}
	}
	for fk, ts := range state.Analyzed {
		h := time.Since(ts).Hours()
		if h > 168 {
			alerts = append(alerts, fmt.Sprintf("WARNING: %s analysis is %.0f hours old", fk, h))
		}
	}
	totalMB := diskUsageMB(storage.FilingsRoot)
	if totalMB > 2000 {
		alerts = append(alerts, fmt.Sprintf("WARNING: High disk usage: %.0f MB", totalMB))
	}
	return alerts
}

type filingStats struct {
	total  int
	last7  int
	last30 int
	byForm map[string]int
	oldest time.Time
	newest time.Time
}

func computeStats(state *storage.TrackingState) filingStats {
	now := time.Now()
	s := filingStats{byForm: map[string]int{}}
	for _, r := range state.Filings {
		s.total++
		s.byForm[r.FormKind]++
		d, err := time.Parse("2006-01-02", r.FilingDate)
		if err != nil {
			continue
		}
		diff := now.Sub(d)
		if diff <= 7*24*time.Hour {
			s.last7++
		}
		if diff <= 30*24*time.Hour {
			s.last30++
		}
		if s.oldest.IsZero() || d.Before(s.oldest) {
			s.oldest = d
		}
		if s.newest.IsZero() || d.After(s.newest) {
			s.newest = d
		}
	}
	return s
}

func checkNeedsUpdate(fk string, lastAnalyzed time.Time, state *storage.TrackingState) bool {
	for _, r := range state.Filings {
		if r.FormKind == fk && r.DownloadedAt.After(lastAnalyzed) {
			return true
		}
	}
	return false
}

func diskUsageMB(root string) float64 {
	var total int64
	_ = filepath.Walk(root, func(_ string, info os.FileInfo, err error) error {
		if err != nil || info.IsDir() {
			return nil
		}
		total += info.Size()
		return nil
	})
	return float64(total) / (1024 * 1024)
}
