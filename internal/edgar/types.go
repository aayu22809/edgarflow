package edgar

import "time"

// SubmissionRecord holds the raw SEC EDGAR submissions response for one CIK.
type SubmissionRecord struct {
	CIK      string           `json:"cik"`
	Name     string           `json:"name"`
	Filings  RecentFilingList `json:"filings"`
}

type RecentFilingList struct {
	Recent FilingColumns `json:"recent"`
}

type FilingColumns struct {
	FormType        []string `json:"form"`
	AccessionNumber []string `json:"accessionNumber"`
	PrimaryDocument []string `json:"primaryDocument"`
	FilingDate      []string `json:"filingDate"`
}

// FilingEntry is a resolved, usable filing descriptor.
type FilingEntry struct {
	Accession   string
	DocURL      string
	FormKind    string
	FilingDate  time.Time
}

// CompanyProfile is a resolved company info record.
type CompanyProfile struct {
	CIK    string
	Ticker string
	Name   string
}

// LookbackDays returns how far back (in days) to search for a given form type.
func LookbackDays(formKind string) int {
	switch formKind {
	case "10-K", "3", "5":
		return 365
	case "10-Q", "4":
		return 90
	case "8-K":
		return 90
	default:
		return 90
	}
}
