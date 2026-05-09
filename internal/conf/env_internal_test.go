package conf

import "testing"

func TestParseEnvValue_StripsWrappingQuotes(t *testing.T) {
	tests := []struct {
		in   string
		want string
	}{
		{in: `"Jane Doe jane@example.com"`, want: "Jane Doe jane@example.com"},
		{in: `'Jane Doe jane@example.com'`, want: "Jane Doe jane@example.com"},
		{in: `plain-value`, want: "plain-value"},
	}

	for _, tc := range tests {
		if got := parseEnvValue(tc.in); got != tc.want {
			t.Fatalf("parseEnvValue(%q) = %q, want %q", tc.in, got, tc.want)
		}
	}
}
