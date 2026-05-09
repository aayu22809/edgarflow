package insider

import (
	"encoding/xml"
	"fmt"
	"html"
	"io"
	"net/http"
	"regexp"
	"strconv"
	"strings"
	"time"

	"github.com/edgarflow/edgar-lens/internal/conf"
)

type ownershipDoc struct {
	ReportingOwner reportingOwner `xml:"reportingOwner"`
	NonDerivTx     []transaction  `xml:"nonDerivativeTable>nonDerivativeTransaction"`
	DerivTx        []transaction  `xml:"derivativeTable>derivativeTransaction"`
	Footnotes      []footnote     `xml:"footnotes>footnote"`
}

type reportingOwner struct {
	ID           ownerID           `xml:"reportingOwnerId"`
	Relationship ownerRelationship `xml:"reportingOwnerRelationship"`
}

type ownerID struct {
	Name string `xml:"rptOwnerName"`
}

type ownerRelationship struct {
	IsDirector      string `xml:"isDirector"`
	IsOfficer       string `xml:"isOfficer"`
	OfficerTitle    string `xml:"officerTitle"`
	IsTenPctOwner   string `xml:"isTenPercentOwner"`
}

type transaction struct {
	TxDate     valueNode  `xml:"transactionDate"`
	TxCoding   txCoding   `xml:"transactionCoding"`
	TxAmounts  txAmounts  `xml:"transactionAmounts"`
	Underlying underlying `xml:"underlyingSecurity"`
	ConvPrice  valueNode  `xml:"conversionOrExercisePrice"`
	FootnoteID []footnoteRef `xml:"footnoteId"`
}

type footnoteRef struct {
	ID string `xml:"id,attr"`
}

type footnote struct {
	ID   string `xml:"id,attr"`
	Text string `xml:",chardata"`
}

type txCoding struct {
	Code     string `xml:"transactionCode"`
	FormType string `xml:"transactionFormType"`
}

type txAmounts struct {
	Shares valueNode `xml:"transactionShares"`
	Price  valueNode `xml:"transactionPricePerShare"`
}

type underlying struct {
	Shares valueNode `xml:"underlyingSecurityShares"`
}

type valueNode struct {
	Value string `xml:"value"`
}

var reXMLLink = regexp.MustCompile(`(?i)href=["']([^"']+\.xml)["']`)
var reXSL = regexp.MustCompile(`(?i)(xslF345|/xsl)`)

func fetchAndParseXML(indexURL, ticker, companyName, accession, userAgent string) ([]OwnershipEvent, error) {
	body, err := getBytes(indexURL, userAgent)
	if err != nil {
		return nil, err
	}
	content := html.UnescapeString(string(body))

	var xmlURL string
	for _, m := range reXMLLink.FindAllStringSubmatch(content, -1) {
		href := m[1]
		if reXSL.MatchString(href) {
			continue
		}
		xmlURL = resolveURL(indexURL, href)
		break
	}
	if xmlURL == "" {
		return nil, fmt.Errorf("no XML found in %s", indexURL)
	}

	xmlBody, err := getBytes(xmlURL, userAgent)
	if err != nil {
		return nil, err
	}

	// Clean up occasional double XML declarations
	cleaned := regexp.MustCompile(`<\?xml[^>]*\?>\s*<\?xml[^>]*\?>`).
		ReplaceAllString(string(xmlBody), `<?xml version="1.0"?>`)
	cleaned = strings.ReplaceAll(cleaned, "&nbsp;", " ")

	var doc ownershipDoc
	if err := xml.Unmarshal([]byte(cleaned), &doc); err != nil {
		return nil, fmt.Errorf("xml parse: %w", err)
	}

	ownerName := strings.TrimSpace(doc.ReportingOwner.ID.Name)
	role := extractRole(doc.ReportingOwner.Relationship)
	footnotes := make(map[string]string, len(doc.Footnotes))
	for _, fn := range doc.Footnotes {
		if id := strings.TrimSpace(fn.ID); id != "" {
			footnotes[id] = strings.TrimSpace(fn.Text)
		}
	}

	var events []OwnershipEvent
	for _, tx := range doc.NonDerivTx {
		if e := buildEvent(tx, ticker, companyName, ownerName, role, accession, false, footnotes); e != nil {
			events = append(events, *e)
		}
	}
	for _, tx := range doc.DerivTx {
		if e := buildEvent(tx, ticker, companyName, ownerName, role, accession, true, footnotes); e != nil {
			events = append(events, *e)
		}
	}
	return events, nil
}

func buildEvent(tx transaction, ticker, companyName, ownerName, role, accession string, isDerivative bool, footnotes map[string]string) *OwnershipEvent {
	date, err := time.Parse("2006-01-02", tx.TxDate.Value)
	if err != nil {
		date = time.Now()
	}
	direction := classifyDirection(tx.TxCoding.Code, isDerivative)

	var shares, price float64
	if isDerivative {
		shares, _ = strconv.ParseFloat(tx.Underlying.Shares.Value, 64)
		price, _ = strconv.ParseFloat(tx.ConvPrice.Value, 64)
		if price == 0 {
			price, _ = strconv.ParseFloat(tx.TxAmounts.Price.Value, 64)
		}
	} else {
		shares, _ = strconv.ParseFloat(tx.TxAmounts.Shares.Value, 64)
		price, _ = strconv.ParseFloat(tx.TxAmounts.Price.Value, 64)
	}

	total := shares * price
	if isDerivative && shares == 0 && total == 0 {
		return nil
	}

	planned := tx.TxCoding.FormType == "5" || has10b5Footnote(tx.FootnoteID, footnotes)

	return &OwnershipEvent{
		FilingDate:  date,
		Ticker:      ticker,
		CompanyName: companyName,
		OwnerName:   ownerName,
		Role:        role,
		Direction:   direction,
		Shares:      shares,
		Price:       price,
		TotalValue:  total,
		Planned:     planned,
		Accession:   accession,
	}
}

func extractRole(rel ownerRelationship) string {
	switch {
	case rel.IsDirector == "1":
		return "Director"
	case rel.IsOfficer == "1":
		if rel.OfficerTitle != "" {
			return rel.OfficerTitle
		}
		return "Officer"
	case rel.IsTenPctOwner == "1":
		return "10% Owner"
	default:
		return "Other"
	}
}

func getBytes(url, userAgent string) ([]byte, error) {
	conf.GlobalThrottle.Acquire()
	req, err := http.NewRequest("GET", url, nil)
	if err != nil {
		return nil, err
	}
	req.Header.Set("User-Agent", userAgent)
	resp, err := (&http.Client{Timeout: 15 * time.Second}).Do(req)
	if err != nil {
		return nil, err
	}
	defer resp.Body.Close()
	if resp.StatusCode != http.StatusOK {
		return nil, fmt.Errorf("HTTP %d for %s", resp.StatusCode, url)
	}
	return io.ReadAll(resp.Body)
}

func resolveURL(base, href string) string {
	if strings.HasPrefix(href, "http") {
		return href
	}
	if strings.HasPrefix(href, "/") {
		return "https://www.sec.gov" + href
	}
	idx := strings.LastIndex(base, "/")
	if idx < 0 {
		return href
	}
	return base[:idx+1] + href
}

func classifyDirection(code string, isDerivative bool) string {
	c := strings.ToUpper(strings.TrimSpace(code))
	if c == "" {
		return "other"
	}
	switch c {
	case "A", "P":
		return "buy"
	case "S", "D", "F", "I", "J":
		return "sell"
	case "M":
		if isDerivative {
			return "buy"
		}
		return "other"
	default:
		return "other"
	}
}

func has10b5Footnote(refs []footnoteRef, footnotes map[string]string) bool {
	if len(refs) == 0 || len(footnotes) == 0 {
		return false
	}
	for _, ref := range refs {
		text := strings.ToLower(footnotes[strings.TrimSpace(ref.ID)])
		if text == "" {
			continue
		}
		if strings.Contains(text, "10b5-1") || strings.Contains(text, "10b5 1") || strings.Contains(text, "rule 10b5") {
			return true
		}
	}
	return false
}
