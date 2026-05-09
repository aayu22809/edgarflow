package intel

import (
	"bytes"
	"encoding/json"
	"fmt"
	"html"
	"io"
	"net/http"
	"os"
	"regexp"
	"strings"
	"sync"
	"time"
)

const routerEndpoint = "https://openrouter.ai/api/v1/chat/completions"

// AnalysisEngine is the interface for AI-powered filing analysis.
type AnalysisEngine interface {
	ProcessDocumentContent(formKind, companyName, combinedText string) (string, error)
}

type routerEngine struct {
	apiKey  string
	modelID string
	mu      sync.Mutex
}

// NewEngine constructs an AnalysisEngine using the configured OpenRouter key and model.
func NewEngine(apiKey, modelID string) AnalysisEngine {
	return &routerEngine{apiKey: apiKey, modelID: modelID}
}

type chatRequest struct {
	Model    string        `json:"model"`
	Messages []chatMessage `json:"messages"`
}

type chatMessage struct {
	Role    string `json:"role"`
	Content string `json:"content"`
}

type chatResponse struct {
	Choices []struct {
		Message struct {
			Content string `json:"content"`
		} `json:"message"`
	} `json:"choices"`
}

func (e *routerEngine) ProcessDocumentContent(formKind, companyName, combinedText string) (string, error) {
	focusMap := map[string]string{
		"4":    "insider trading patterns, buy/sell volumes, timing, ownership changes",
		"8-K":  "material events, announcements, management changes, acquisitions",
		"10-K": "annual performance, long-term strategy, comprehensive risks, financial trends",
		"10-Q": "quarterly trends, sequential changes, near-term outlook, segment performance",
	}
	focus, ok := focusMap[formKind]
	if !ok {
		focus = "key information"
	}

	// Truncate if needed
	tokenEst := estimateTokenCount(combinedText)
	if tokenEst > maxContextTokens {
		ratio := float64(maxContextTokens) / float64(tokenEst)
		runes := []rune(combinedText)
		max := int(float64(len(runes)) * ratio * 0.95)
		if max <= 0 {
			max = 1
		}
		if max < len(runes) {
			combinedText = string(runes[:max])
		}
	}

	prompt := fmt.Sprintf(`Analyze these %s %s SEC filings comprehensively.

Focus on: %s

For each filing, extract:
- Filing date and key dates mentioned
- Financial metrics and changes
- Material events and developments
- Risks and opportunities
- Investment signals

Provide both individual filing summaries and overall %s trends.

Filings:
%s`, companyName, formKind, focus, formKind, combinedText)

	payload, _ := json.Marshal(chatRequest{
		Model:    e.modelID,
		Messages: []chatMessage{{Role: "user", Content: prompt}},
	})

	req, err := http.NewRequest("POST", routerEndpoint, bytes.NewReader(payload))
	if err != nil {
		return "", err
	}
	req.Header.Set("Content-Type", "application/json")
	req.Header.Set("Authorization", "Bearer "+e.apiKey)
	req.Header.Set("HTTP-Referer", "https://github.com/edgarflow/edgar-lens")
	req.Header.Set("X-Title", "SEC Filing Analyzer")
	req.Header.Set("X-Provider", "Targon,Chutes")

	done := make(chan struct{})
	go spinUntil(done)

	cl := &http.Client{Timeout: 5 * time.Minute}
	resp, err := cl.Do(req)
	close(done)
	if err != nil {
		return "", err
	}
	defer resp.Body.Close()
	body, _ := io.ReadAll(resp.Body)
	if resp.StatusCode != http.StatusOK {
		return "", fmt.Errorf("router API %d: %s", resp.StatusCode, body)
	}

	var cr chatResponse
	if err := json.Unmarshal(body, &cr); err != nil {
		return "", err
	}
	if len(cr.Choices) == 0 || cr.Choices[0].Message.Content == "" {
		return "", fmt.Errorf("empty response from analysis API")
	}
	return cr.Choices[0].Message.Content, nil
}

func spinUntil(done <-chan struct{}) {
	chars := []rune{'|', '/', '-', '\\'}
	i := 0
	for {
		select {
		case <-done:
			fmt.Print("\r" + strings.Repeat(" ", 50) + "\r")
			return
		default:
			fmt.Printf("\rFetching from API... %c ", chars[i%4])
			i++
			time.Sleep(100 * time.Millisecond)
		}
	}
}

// StripHTMLToText converts HTML content to plain text preserving structure.
func StripHTMLToText(raw string) string {
	// Remove script/style blocks
	reBlock := regexp.MustCompile(`(?si)<(script|style)[^>]*>.*?</(script|style)>`)
	raw = reBlock.ReplaceAllString(raw, "")
	// Block elements → newline
	reBlock2 := regexp.MustCompile(`(?i)<(br|p|div|tr)[^>]*>`)
	raw = reBlock2.ReplaceAllString(raw, "\n")
	// Table cells → pipe separator
	reTD := regexp.MustCompile(`(?i)<td[^>]*>`)
	raw = reTD.ReplaceAllString(raw, " | ")
	// Strip remaining tags
	reTag := regexp.MustCompile(`<[^>]+>`)
	raw = reTag.ReplaceAllString(raw, "")
	// Unescape HTML entities
	raw = html.UnescapeString(raw)
	// Collapse whitespace
	reWS := regexp.MustCompile(`\n\s*\n`)
	raw = reWS.ReplaceAllString(raw, "\n\n")
	reSpace := regexp.MustCompile(` +`)
	raw = reSpace.ReplaceAllString(raw, " ")
	return strings.TrimSpace(raw)
}

// EnsureEngineReady returns an AnalysisEngine or (nil, false) if the key is absent.
func EnsureEngineReady() (AnalysisEngine, bool) {
	key := os.Getenv("OPENROUTER_API_KEY")
	model := os.Getenv("OPENROUTER_MODEL")
	if key == "" || model == "" {
		return nil, false
	}
	return NewEngine(key, model), true
}
