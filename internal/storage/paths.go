package storage

import (
	"os"
	"path/filepath"
)

const (
	FilingsRoot  = "sec_filings"
	AnalysisRoot = "analysis_results"
	CacheDir     = "cache"
	StateFile    = "filing_state.json"
)

func FilingsDir(companyID string) string {
	return filepath.Join(FilingsRoot, companyID)
}

func FormDir(companyID, formKind string) string {
	return filepath.Join(FilingsRoot, companyID, formKind)
}

func AnalysisDir(companyID string) string {
	return filepath.Join(AnalysisRoot, companyID)
}

func EnsureDir(path string) error {
	return os.MkdirAll(path, 0755)
}
