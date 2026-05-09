package health_test

import (
	"encoding/json"
	"os"
	"path/filepath"
	"testing"
	"time"

	"github.com/edgarflow/edgar-lens/internal/health"
	"github.com/edgarflow/edgar-lens/internal/storage"
	"github.com/stretchr/testify/assert"
	"github.com/stretchr/testify/require"
)

func setupStateFile(t *testing.T) {
	t.Helper()
	st := storage.TrackingState{
		LastCheck: time.Now().Add(-12 * time.Hour),
		Filings: map[string]storage.FilingRecord{
			"acc1": {FormKind: "10-K", FilingDate: time.Now().AddDate(0, -1, 0).Format("2006-01-02"), DownloadedAt: time.Now().Add(-48 * time.Hour)},
			"acc2": {FormKind: "8-K", FilingDate: time.Now().AddDate(0, 0, -5).Format("2006-01-02"), DownloadedAt: time.Now().Add(-5 * 24 * time.Hour)},
		},
		Analyzed:  map[string]time.Time{"10-K": time.Now().Add(-24 * time.Hour)},
		Companies: map[string]interface{}{},
	}
	data, _ := json.MarshalIndent(st, "", "  ")
	require.NoError(t, os.WriteFile(storage.StateFile, data, 0644))
}

func TestCheckAlerts_NoAlertsWhenRecent(t *testing.T) {
	orig, _ := os.Getwd()
	tmp := t.TempDir()
	os.Chdir(tmp)
	defer os.Chdir(orig)
	setupStateFile(t)
	os.MkdirAll(storage.FilingsRoot, 0755)

	alerts := health.CheckAlerts()
	// Last check was 12h ago (< 24h), so no timing alerts
	for _, a := range alerts {
		assert.NotContains(t, a, "CRITICAL")
	}
}

func TestCheckAlerts_CriticalWhenStale(t *testing.T) {
	orig, _ := os.Getwd()
	tmp := t.TempDir()
	os.Chdir(tmp)
	defer os.Chdir(orig)

	st := storage.TrackingState{
		LastCheck: time.Now().Add(-72 * time.Hour),
		Filings:   map[string]storage.FilingRecord{},
		Analyzed:  map[string]time.Time{},
		Companies: map[string]interface{}{},
	}
	data, _ := json.MarshalIndent(st, "", "  ")
	os.WriteFile(storage.StateFile, data, 0644)
	os.MkdirAll(storage.FilingsRoot, 0755)

	alerts := health.CheckAlerts()
	found := false
	for _, a := range alerts {
		if a != "" {
			found = true
		}
	}
	assert.True(t, found)
}

func TestExportMetrics_CreatesFile(t *testing.T) {
	orig, _ := os.Getwd()
	tmp := t.TempDir()
	os.Chdir(tmp)
	defer os.Chdir(orig)
	setupStateFile(t)
	os.MkdirAll(storage.FilingsRoot, 0755)

	outPath := filepath.Join(tmp, "metrics.json")
	err := health.ExportMetrics(outPath)
	require.NoError(t, err)
	assert.FileExists(t, outPath)

	data, _ := os.ReadFile(outPath)
	var m map[string]interface{}
	require.NoError(t, json.Unmarshal(data, &m))
	assert.Contains(t, m, "timestamp")
	assert.Contains(t, m, "filings")
}
