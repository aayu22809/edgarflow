package intel_test

import (
	"testing"

	"github.com/edgarflow/edgar-lens/internal/intel"
	"github.com/stretchr/testify/assert"
)

func TestStripHTMLToText_RemovesTagsKeepsContent(t *testing.T) {
	html := `<html><body><p>Hello <b>world</b></p><script>alert(1)</script></body></html>`
	text := intel.StripHTMLToText(html)
	assert.Contains(t, text, "Hello")
	assert.Contains(t, text, "world")
	assert.NotContains(t, text, "<b>")
	assert.NotContains(t, text, "alert(1)")
}

func TestStripHTMLToText_UnescapesEntities(t *testing.T) {
	html := `<p>Revenue &amp; Profit &gt; $1M</p>`
	text := intel.StripHTMLToText(html)
	assert.Contains(t, text, "Revenue & Profit")
	assert.Contains(t, text, ">")
}

func TestStripHTMLToText_PreservesTableSeparators(t *testing.T) {
	html := `<table><tr><td>Col1</td><td>Col2</td></tr></table>`
	text := intel.StripHTMLToText(html)
	assert.Contains(t, text, "|")
}

func TestEnsureEngineReady_ReturnsFalseWithoutEnv(t *testing.T) {
	// Without env vars set, EnsureEngineReady should return false
	t.Setenv("OPENROUTER_API_KEY", "")
	t.Setenv("OPENROUTER_MODEL", "")
	_, ok := intel.EnsureEngineReady()
	assert.False(t, ok)
}

func TestEnsureEngineReady_ReturnsTrueWithEnv(t *testing.T) {
	t.Setenv("OPENROUTER_API_KEY", "sk-test-key")
	t.Setenv("OPENROUTER_MODEL", "test/model")
	engine, ok := intel.EnsureEngineReady()
	assert.True(t, ok)
	assert.NotNil(t, engine)
}
