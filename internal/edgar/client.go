package edgar

import (
	"encoding/json"
	"fmt"
	"io"
	"net/http"
	"strings"
	"time"

	"github.com/edgarflow/edgar-lens/internal/conf"
)

const (
	submissionsEndpoint = "https://data.sec.gov/submissions/CIK%s.json"
	archiveBase         = "https://www.sec.gov/Archives/edgar/data"
	maxPerForm          = 5
)

// EdgarClient is the interface for SEC EDGAR interactions.
type EdgarClient interface {
	RetrieveSubmissions(cik string) (*SubmissionRecord, error)
	FetchDocumentBytes(url string) ([]byte, error)
}

type httpEdgarClient struct {
	agent string
	http  *http.Client
}

// NewClient constructs an EdgarClient using the configured SEC user agent.
func NewClient() (EdgarClient, error) {
	agent, err := conf.ResolveContactAgent()
	if err != nil {
		return nil, err
	}
	return &httpEdgarClient{
		agent: agent,
		http:  &http.Client{Timeout: 30 * time.Second},
	}, nil
}

func (c *httpEdgarClient) RetrieveSubmissions(cik string) (*SubmissionRecord, error) {
	conf.GlobalThrottle.Acquire()
	url := fmt.Sprintf(submissionsEndpoint, cik)
	body, err := c.get(url)
	if err != nil {
		return nil, err
	}
	var rec SubmissionRecord
	if err := json.Unmarshal(body, &rec); err != nil {
		return nil, fmt.Errorf("parse submissions: %w", err)
	}
	return &rec, nil
}

func (c *httpEdgarClient) FetchDocumentBytes(url string) ([]byte, error) {
	conf.GlobalThrottle.Acquire()
	return c.get(url)
}

func (c *httpEdgarClient) get(url string) ([]byte, error) {
	req, err := http.NewRequest("GET", url, nil)
	if err != nil {
		return nil, err
	}
	req.Header.Set("User-Agent", c.agent)
	req.Header.Set("Accept", "application/json, text/html")
	resp, err := c.http.Do(req)
	if err != nil {
		return nil, err
	}
	defer resp.Body.Close()
	if resp.StatusCode != http.StatusOK {
		return nil, fmt.Errorf("HTTP %d for %s", resp.StatusCode, url)
	}
	return io.ReadAll(resp.Body)
}

// ExtractEntries filters a SubmissionRecord down to the requested form kinds
// and respects per-form lookback windows and maxPerForm caps.
func ExtractEntries(rec *SubmissionRecord, wantForms map[string]bool, fromDate *time.Time) map[string][]FilingEntry {
	result := make(map[string][]FilingEntry, len(wantForms))
	for f := range wantForms {
		result[f] = nil
	}

	cols := rec.Filings.Recent
	count := len(cols.FormType)
	now := time.Now()

	for i := 0; i < count; i++ {
		fk := cols.FormType[i]
		if !wantForms[fk] {
			continue
		}
		if len(result[fk]) >= maxPerForm {
			continue
		}
		date, err := time.Parse("2006-01-02", cols.FilingDate[i])
		if err != nil {
			continue
		}
		cutoff := now.AddDate(0, 0, -LookbackDays(fk))
		if date.Before(cutoff) {
			continue
		}
		if fromDate != nil && !date.After(*fromDate) {
			continue
		}
		acc := cols.AccessionNumber[i]
		accNoDash := strings.ReplaceAll(acc, "-", "")
		cikPath := cikForArchivePath(rec.CIK)
		docURL := fmt.Sprintf("%s/%s/%s/%s", archiveBase, cikPath, accNoDash, cols.PrimaryDocument[i])
		result[fk] = append(result[fk], FilingEntry{
			Accession:  acc,
			DocURL:     docURL,
			FormKind:   fk,
			FilingDate: date,
		})
	}

	// Early-exit optimization check is implicit (cap per form above).
	return result
}

// DocURL constructs an archive URL for a given CIK, accession, and document filename.
func DocURL(cik, accession, doc string) string {
	accNoDash := strings.ReplaceAll(accession, "-", "")
	return fmt.Sprintf("%s/%s/%s/%s", archiveBase, cikForArchivePath(cik), accNoDash, doc)
}

func cikForArchivePath(cik string) string {
	trimmed := strings.TrimLeft(cik, "0")
	if trimmed == "" {
		return "0"
	}
	return trimmed
}
