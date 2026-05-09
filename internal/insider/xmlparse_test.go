package insider

import "testing"

func TestClassifyDirection(t *testing.T) {
	tests := []struct {
		name         string
		code         string
		isDerivative bool
		want         string
	}{
		{name: "purchase buy", code: "P", want: "buy"},
		{name: "sale sell", code: "S", want: "sell"},
		{name: "gift other", code: "G", want: "other"},
		{name: "derivative exercise buy", code: "M", isDerivative: true, want: "buy"},
		{name: "non-derivative exercise other", code: "M", isDerivative: false, want: "other"},
	}

	for _, tc := range tests {
		t.Run(tc.name, func(t *testing.T) {
			got := classifyDirection(tc.code, tc.isDerivative)
			if got != tc.want {
				t.Fatalf("classifyDirection(%q, %v) = %q, want %q", tc.code, tc.isDerivative, got, tc.want)
			}
		})
	}
}

func TestHas10b5Footnote(t *testing.T) {
	refs := []footnoteRef{{ID: "F1"}}
	footnotes := map[string]string{
		"F1": "Transaction executed under Rule 10b5-1 trading plan.",
	}
	if !has10b5Footnote(refs, footnotes) {
		t.Fatal("expected 10b5-1 footnote to be detected")
	}

	plainRefs := []footnoteRef{{ID: "F2"}}
	plainNotes := map[string]string{
		"F2": "Shares withheld to satisfy tax obligations.",
	}
	if has10b5Footnote(plainRefs, plainNotes) {
		t.Fatal("unexpected planned detection for non-10b5-1 footnote")
	}
}
