package insider

import "testing"

func TestExtractTicker(t *testing.T) {
	blockWithTicker := `<entry><ticker>NVDA</ticker></entry>`
	if got := extractTicker(blockWithTicker, "NVIDIA Corp"); got != "NVDA" {
		t.Fatalf("extractTicker from explicit tag = %q, want NVDA", got)
	}

	blockFromTitle := `<entry><title>4 - Apple Inc (AAPL)</title></entry>`
	if got := extractTicker(blockFromTitle, "4 - Apple Inc (AAPL)"); got != "AAPL" {
		t.Fatalf("extractTicker from title = %q, want AAPL", got)
	}
}
