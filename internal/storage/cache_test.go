package storage_test

import (
	"os"
	"path/filepath"
	"testing"
	"time"

	"github.com/edgarflow/edgar-lens/internal/storage"
	"github.com/stretchr/testify/assert"
	"github.com/stretchr/testify/require"
)

func TestStateStore_LoadEmpty(t *testing.T) {
	dir := t.TempDir()
	s := storage.NewStateStore(filepath.Join(dir, "state.json"))
	st, err := s.Load()
	require.NoError(t, err)
	assert.Empty(t, st.Filings)
	assert.Empty(t, st.Analyzed)
}

func TestStateStore_SaveAndReload(t *testing.T) {
	dir := t.TempDir()
	path := filepath.Join(dir, "state.json")
	s := storage.NewStateStore(path)

	st := &storage.TrackingState{
		LastCheck: time.Now().Truncate(time.Second),
		Filings: map[string]storage.FilingRecord{
			"0001045810-25-000001": {
				FormKind:     "10-K",
				FilingDate:   "2025-01-15",
				DownloadedAt: time.Now().Truncate(time.Second),
				DocURL:       "https://example.com/doc.htm",
			},
		},
		Analyzed:  map[string]time.Time{},
		Companies: map[string]interface{}{},
	}
	require.NoError(t, s.Save(st))

	loaded, err := s.Load()
	require.NoError(t, err)
	assert.Equal(t, "10-K", loaded.Filings["0001045810-25-000001"].FormKind)
	assert.Equal(t, "2025-01-15", loaded.Filings["0001045810-25-000001"].FilingDate)
}

func TestDocumentExists_ReturnsFalseWhenAbsent(t *testing.T) {
	orig, _ := os.Getwd()
	tmp := t.TempDir()
	os.Chdir(tmp)
	defer os.Chdir(orig)

	assert.False(t, storage.DocumentExists("AAPL", "10-K", "0001045810-25-000001"))
}

func TestSaveDocumentBytes_CreatesFile(t *testing.T) {
	orig, _ := os.Getwd()
	tmp := t.TempDir()
	os.Chdir(tmp)
	defer os.Chdir(orig)

	data := []byte("<html>test</html>")
	fp, err := storage.SaveDocumentBytes("AAPL", "10-K", "0001045810-25-000001", data)
	require.NoError(t, err)
	assert.FileExists(t, fp)

	got, _ := os.ReadFile(fp)
	assert.Equal(t, data, got)
}

func TestDocumentExists_ReturnsTrueAfterSave(t *testing.T) {
	orig, _ := os.Getwd()
	tmp := t.TempDir()
	os.Chdir(tmp)
	defer os.Chdir(orig)

	storage.SaveDocumentBytes("TSLA", "8-K", "acc123", []byte("content"))
	assert.True(t, storage.DocumentExists("TSLA", "8-K", "acc123"))
}
