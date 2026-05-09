package storage

import (
	"encoding/json"
	"os"
	"path/filepath"
	"time"
)

// FilingRecord is the persisted metadata for one downloaded filing.
type FilingRecord struct {
	FormKind    string `json:"form"`
	FilingDate  string `json:"filing_date"`
	DownloadedAt time.Time `json:"downloaded_at"`
	DocURL      string `json:"doc_url"`
}

// TrackingState is the full persisted tracker state.
type TrackingState struct {
	LastCheck time.Time               `json:"last_check"`
	Filings   map[string]FilingRecord `json:"filings"`   // accession → record
	Analyzed  map[string]time.Time    `json:"analyzed"`  // form → timestamp
	Companies map[string]interface{}  `json:"companies"` // id → info
}

// StateStore reads and writes tracker state.
type StateStore struct {
	path string
}

func NewStateStore(path string) *StateStore {
	if path == "" {
		path = StateFile
	}
	return &StateStore{path: path}
}

func (s *StateStore) Load() (*TrackingState, error) {
	data, err := os.ReadFile(s.path)
	if os.IsNotExist(err) {
		return &TrackingState{
			Filings:   map[string]FilingRecord{},
			Analyzed:  map[string]time.Time{},
			Companies: map[string]interface{}{},
		}, nil
	}
	if err != nil {
		return nil, err
	}
	var st TrackingState
	if err := json.Unmarshal(data, &st); err != nil {
		return nil, err
	}
	if st.Filings == nil {
		st.Filings = map[string]FilingRecord{}
	}
	if st.Analyzed == nil {
		st.Analyzed = map[string]time.Time{}
	}
	if st.Companies == nil {
		st.Companies = map[string]interface{}{}
	}
	return &st, nil
}

func (s *StateStore) Save(st *TrackingState) error {
	data, err := json.MarshalIndent(st, "", "  ")
	if err != nil {
		return err
	}
	return os.WriteFile(s.path, data, 0644)
}

// SaveDocumentBytes writes a downloaded filing to disk.
func SaveDocumentBytes(companyID, formKind, accession string, data []byte) (string, error) {
	dir := FormDir(companyID, formKind)
	if err := EnsureDir(dir); err != nil {
		return "", err
	}
	fp := filepath.Join(dir, accession+".html")
	if err := os.WriteFile(fp, data, 0644); err != nil {
		return "", err
	}
	return fp, nil
}

// DocumentExists checks whether a filing has already been saved.
func DocumentExists(companyID, formKind, accession string) bool {
	fp := filepath.Join(FormDir(companyID, formKind), accession+".html")
	_, err := os.Stat(fp)
	return err == nil
}
