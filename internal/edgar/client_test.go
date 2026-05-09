package edgar_test

import (
	"encoding/json"
	"net/http"
	"net/http/httptest"
	"testing"
	"time"

	"github.com/edgarflow/edgar-lens/internal/edgar"
	"github.com/stretchr/testify/assert"
	"github.com/stretchr/testify/require"
)

func TestExtractEntries_FiltersFormKind(t *testing.T) {
	rec := &edgar.SubmissionRecord{
		CIK:  "0001045810",
		Name: "TestCorp",
		Filings: edgar.RecentFilingList{
			Recent: edgar.FilingColumns{
				FormType:        []string{"10-K", "8-K", "4"},
				AccessionNumber: []string{"0001045810-25-000001", "0001045810-25-000002", "0001045810-25-000003"},
				PrimaryDocument: []string{"doc1.htm", "doc2.htm", "doc3.htm"},
				FilingDate:      []string{recentDate(), recentDate(), recentDate()},
			},
		},
	}

	want := map[string]bool{"10-K": true, "4": true}
	result := edgar.ExtractEntries(rec, want, nil)

	assert.Len(t, result["10-K"], 1)
	assert.Len(t, result["4"], 1)
	assert.Empty(t, result["8-K"]) // not in want
}

func TestExtractEntries_RespectsFromDate(t *testing.T) {
	old := time.Now().AddDate(0, -6, 0)
	oldStr := old.Format("2006-01-02")
	recent := recentDate()

	rec := &edgar.SubmissionRecord{
		CIK:  "0000000001",
		Name: "Corp",
		Filings: edgar.RecentFilingList{
			Recent: edgar.FilingColumns{
				FormType:        []string{"10-K", "10-K"},
				AccessionNumber: []string{"0000000001-25-000001", "0000000001-25-000002"},
				PrimaryDocument: []string{"a.htm", "b.htm"},
				FilingDate:      []string{oldStr, recent},
			},
		},
	}

	cutoff := old.Add(time.Hour) // slightly after old
	result := edgar.ExtractEntries(rec, map[string]bool{"10-K": true}, &cutoff)
	assert.Len(t, result["10-K"], 1)
	assert.Equal(t, recent, result["10-K"][0].FilingDate.Format("2006-01-02"))
}

func TestDocURL_Format(t *testing.T) {
	url := edgar.DocURL("0001045810", "0001045810-25-000001", "primary.htm")
	assert.Contains(t, url, "edgar/data/1045810")
	assert.Contains(t, url, "000104581025000001")
	assert.Contains(t, url, "primary.htm")
}

func TestDocURL_AllZeroCIK(t *testing.T) {
	url := edgar.DocURL("0000000000", "0000000000-25-000001", "primary.htm")
	assert.Contains(t, url, "edgar/data/0/")
}

func TestLookbackDays_KnownForms(t *testing.T) {
	cases := map[string]int{
		"10-K": 365,
		"10-Q": 90,
		"8-K":  90,
		"4":    90,
		"5":    365,
	}
	for form, want := range cases {
		assert.Equal(t, want, edgar.LookbackDays(form), "form %s", form)
	}
}

// mockEdgarServer returns a test server serving a minimal submissions JSON.
func mockEdgarServer(t *testing.T) *httptest.Server {
	t.Helper()
	return httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		data := map[string]interface{}{
			"cik":  "0001045810",
			"name": "MockCorp",
			"filings": map[string]interface{}{
				"recent": map[string]interface{}{
					"form":            []string{"10-K"},
					"accessionNumber": []string{"0001045810-25-000001"},
					"primaryDocument": []string{"doc.htm"},
					"filingDate":      []string{recentDate()},
				},
			},
		}
		json.NewEncoder(w).Encode(data)
	}))
}

func recentDate() string {
	return time.Now().AddDate(0, -1, 0).Format("2006-01-02")
}

func TestSubmissionRecord_ParsesCorrectly(t *testing.T) {
	srv := mockEdgarServer(t)
	defer srv.Close()

	// Use httptest server directly with http.Get to verify JSON parsing
	resp, err := http.Get(srv.URL)
	require.NoError(t, err)
	defer resp.Body.Close()

	var rec edgar.SubmissionRecord
	require.NoError(t, json.NewDecoder(resp.Body).Decode(&rec))
	assert.Equal(t, "MockCorp", rec.Name)
	assert.Equal(t, "0001045810-25-000001", rec.Filings.Recent.AccessionNumber[0])
}
