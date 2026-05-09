package pipeline

import (
	"fmt"
	"os"
	"path/filepath"
	"strings"
	"sync"
	"time"

	"github.com/edgarflow/edgar-lens/internal/conf"
	"github.com/edgarflow/edgar-lens/internal/edgar"
	"github.com/edgarflow/edgar-lens/internal/intel"
	"github.com/edgarflow/edgar-lens/internal/registry"
	"github.com/edgarflow/edgar-lens/internal/storage"
)

var targetForms = []string{"10-K", "10-Q", "8-K", "4"}

// RunPipeline fetches, downloads, and optionally analyzes filings for a ticker.
// When checkOnly is true the function only reports what is new without
// downloading or analyzing anything.
func RunPipeline(ticker string, forceDownload, forceAnalysis, checkOnly bool, formFilter []string) error {
	reg, err := registry.Load()
	if err != nil {
		return fmt.Errorf("load registry: %w", err)
	}
	profile, ok := reg.ResolveTicker(ticker)
	if !ok {
		return fmt.Errorf("ticker %q not found", ticker)
	}

	cl, err := edgar.NewClient()
	if err != nil {
		return err
	}

	store := storage.NewStateStore("")
	state, err := store.Load()
	if err != nil {
		return err
	}

	if forceDownload {
		fmt.Println("Force mode: clearing cached filings...")
		state.Filings = map[string]storage.FilingRecord{}
		if err := store.Save(state); err != nil {
			return fmt.Errorf("persist cleared state: %w", err)
		}
	}

	fmt.Printf("Checking %s (%s) for new filings...\n", profile.Name, profile.Ticker)

	wantForms := buildFormSet(formFilter)
	var fromDate *time.Time
	if !forceDownload {
		if d := mostRecentFilingDate(state); d != nil {
			fromDate = d
			fmt.Printf("Retrieving only filings after %s...\n", d.Format("2006-01-02"))
		}
	}

	rec, err := cl.RetrieveSubmissions(profile.CIK)
	if err != nil {
		return fmt.Errorf("fetch submissions: %w", err)
	}
	rec.CIK = profile.CIK
	rec.Name = profile.Name

	allEntries := edgar.ExtractEntries(rec, wantForms, fromDate)

	// Filter to only new entries
	newEntries := map[string][]edgar.FilingEntry{}
	for fk, entries := range allEntries {
		for _, e := range entries {
			if _, seen := state.Filings[e.Accession]; !seen {
				newEntries[fk] = append(newEntries[fk], e)
			}
		}
	}

	totalNew := 0
	for _, v := range newEntries {
		totalNew += len(v)
	}
	if totalNew == 0 {
		fmt.Println("No new filings found.")
	} else {
		fmt.Printf("Found %d new filings.\n", totalNew)
		if checkOnly {
			fmt.Println("(--check-only: skipping download and analysis)")
			for fk, entries := range newEntries {
				for _, e := range entries {
					fmt.Printf("  [%s] %s  %s\n", fk, e.FilingDate.Format("2006-01-02"), e.Accession)
				}
			}
			return nil
		}
		if err := downloadEntries(cl, profile.Ticker, newEntries, state, store); err != nil {
			return err
		}
	}

	if checkOnly {
		return nil
	}

	// Persist the company now — even if analysis is skipped — so that
	// --list-companies and multi update-all work regardless.
	state.Companies[strings.ToUpper(ticker)] = map[string]string{
		"name": profile.Name,
		"cik":  profile.CIK,
	}

	// Determine which forms need analysis
	formsToAnalyze := formFilter
	if len(formsToAnalyze) == 0 {
		formsToAnalyze = targetForms
	}

	// Ensure a model is configured; prompt interactively if it isn't.
	if _, err := conf.ActiveModel(); err != nil {
		fmt.Printf("Warning: could not resolve AI model (%v). Skipping analysis.\n", err)
		state.LastCheck = time.Now()
		_ = store.Save(state)
		return nil
	}

	engine, hasEngine := intel.EnsureEngineReady()
	if !hasEngine {
		fmt.Println("Warning: OPENROUTER_API_KEY not set. Skipping analysis.")
		state.LastCheck = time.Now()
		_ = store.Save(state)
		return nil
	}

	fmt.Printf("Using model: %s\n", os.Getenv("OPENROUTER_MODEL"))

	for _, fk := range formsToAnalyze {
		if !needsAnalysis(state, fk, forceAnalysis) {
			if !hasAnalysisFiles(profile.Ticker, fk) {
				// No existing analysis — run it anyway
			} else {
				continue
			}
		}
		if err := analyzeForm(engine, profile, fk, state, store); err != nil {
			fmt.Printf("Error analyzing %s: %v\n", fk, err)
		}
	}

	state.LastCheck = time.Now()
	if err := store.Save(state); err != nil {
		return fmt.Errorf("persist final state: %w", err)
	}
	fmt.Println("\nUpdate check complete.")
	return nil
}

func downloadEntries(cl edgar.EdgarClient, companyID string, entries map[string][]edgar.FilingEntry,
	state *storage.TrackingState, store *storage.StateStore) error {

	var mu sync.Mutex
	var wg sync.WaitGroup
	errs := []string{}

	for fk, list := range entries {
		if len(list) == 0 {
			continue
		}
		fmt.Printf("\nDownloading %d new %s filings...\n", len(list), fk)
		for _, e := range list {
			e := e
			wg.Add(1)
			go func() {
				defer wg.Done()
				if storage.DocumentExists(companyID, fk, e.Accession) {
					fmt.Printf("  Exists: %s\n", e.Accession)
					return
				}
				data, err := cl.FetchDocumentBytes(e.DocURL)
				if err != nil {
					mu.Lock()
					errs = append(errs, fmt.Sprintf("%s: %v", e.Accession, err))
					mu.Unlock()
					return
				}
				if _, err := storage.SaveDocumentBytes(companyID, fk, e.Accession, data); err != nil {
					mu.Lock()
					errs = append(errs, fmt.Sprintf("save %s: %v", e.Accession, err))
					mu.Unlock()
					return
				}
				fmt.Printf("  Downloaded: %s\n", e.Accession)
				mu.Lock()
				state.Filings[e.Accession] = storage.FilingRecord{
					FormKind:     fk,
					FilingDate:   e.FilingDate.Format("2006-01-02"),
					DownloadedAt: time.Now(),
					DocURL:       e.DocURL,
				}
				if err := store.Save(state); err != nil {
					errs = append(errs, fmt.Sprintf("persist %s: %v", e.Accession, err))
				}
				mu.Unlock()
			}()
		}
	}
	wg.Wait()
	if len(errs) > 0 {
		return fmt.Errorf("download errors: %s", strings.Join(errs, "; "))
	}
	return nil
}

func analyzeForm(engine intel.AnalysisEngine, profile registry.CompanyRecord,
	fk string, state *storage.TrackingState, store *storage.StateStore) error {

	dir := storage.FormDir(profile.Ticker, fk)
	entries, err := os.ReadDir(dir)
	if err != nil {
		fmt.Printf("\nSkipping %s — directory not found\n", fk)
		return nil
	}

	fmt.Printf("\n%s\nProcessing %s filings...\n%s\n", strings.Repeat("=", 50), fk, strings.Repeat("=", 50))

	var segments []string
	var count int
	for _, entry := range entries {
		if entry.IsDir() || !strings.HasSuffix(entry.Name(), ".html") {
			continue
		}
		fp := filepath.Join(dir, entry.Name())
		raw, err := os.ReadFile(fp)
		if err != nil {
			continue
		}
		text := intel.StripHTMLToText(string(raw))
		acc := strings.TrimSuffix(entry.Name(), ".html")
		meta := ""
		if r, ok := state.Filings[acc]; ok {
			meta = fmt.Sprintf("\nFiling Date: %s\n", r.FilingDate)
		}
		segments = append(segments, fmt.Sprintf("\n%s\n%s%s\n%s\n%s",
			strings.Repeat("=", 50), entry.Name(), meta, strings.Repeat("=", 50), text))
		count++
	}

	if len(segments) == 0 {
		fmt.Printf("  No filings for %s\n", fk)
		return nil
	}

	combined := strings.Join(segments, "\n")
	fmt.Printf("\nTotal filings: %d\n", count)
	fmt.Printf("\nAnalyzing %s filings with OpenRouter...\n", fk)

	analysis, err := engine.ProcessDocumentContent(fk, profile.Name, combined)
	if err != nil {
		return err
	}

	ts := time.Now().Format("20060102_150405")
	outDir := storage.AnalysisDir(profile.Ticker)
	storage.EnsureDir(outDir)
	outFile := filepath.Join(outDir, fmt.Sprintf("%s_%s_analysis_%s.txt", profile.Ticker, fk, ts))
	content := fmt.Sprintf("%s %s Filing Analysis\nGenerated: %s\nTotal filings analyzed: %d\n%s\n\n%s",
		profile.Name, fk, time.Now().Format("2006-01-02 15:04:05"), count,
		strings.Repeat("=", 50), analysis)
	if err := os.WriteFile(outFile, []byte(content), 0644); err != nil {
		return fmt.Errorf("write analysis file: %w", err)
	}
	fmt.Printf("\nAnalysis saved to %s\n", outFile)

	state.Analyzed[fk] = time.Now()
	if err := store.Save(state); err != nil {
		return fmt.Errorf("persist analyzed state for %s: %w", fk, err)
	}
	return nil
}

func buildFormSet(filter []string) map[string]bool {
	if len(filter) == 0 {
		m := map[string]bool{}
		for _, f := range targetForms {
			m[f] = true
		}
		return m
	}
	m := map[string]bool{}
	for _, f := range filter {
		m[f] = true
	}
	return m
}

func mostRecentFilingDate(state *storage.TrackingState) *time.Time {
	var latest time.Time
	for _, r := range state.Filings {
		d, err := time.Parse("2006-01-02", r.FilingDate)
		if err != nil {
			continue
		}
		if d.After(latest) {
			latest = d
		}
	}
	if latest.IsZero() {
		return nil
	}
	return &latest
}

func needsAnalysis(state *storage.TrackingState, fk string, force bool) bool {
	if force {
		return true
	}
	last, ok := state.Analyzed[fk]
	if !ok {
		return true
	}
	for _, r := range state.Filings {
		if r.FormKind == fk && r.DownloadedAt.After(last) {
			return true
		}
	}
	return false
}

// LoadTrackedCompanies returns the map of tracked company IDs from state.
func LoadTrackedCompanies() (map[string]interface{}, error) {
	store := storage.NewStateStore("")
	state, err := store.Load()
	if err != nil {
		return nil, err
	}
	return state.Companies, nil
}

func hasAnalysisFiles(companyID, fk string) bool {
	dir := storage.AnalysisDir(companyID)
	pattern := filepath.Join(dir, fmt.Sprintf("%s_%s_analysis_*.txt", companyID, fk))
	matches, _ := filepath.Glob(pattern)
	return len(matches) > 0
}
