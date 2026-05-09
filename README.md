### SEC Filing Tracker

A modular Go service for monitoring, downloading, and AI‑analyzing SEC filings (10‑K, 10‑Q, 8‑K, Form 4).

## Quick Start

```bash
# Build
make build

# Configure
cat << 'EOF' > .env
SEC_USER_AGENT=Your Name your@email.com
OPENROUTER_API_KEY=sk-or-v1-...
OPENROUTER_MODEL=deepseek/deepseek-chat-v3.1:free
EOF

# Run
./sec-tracker track AAPL           # Track company filings
./sec-tracker form4 NVDA -r 20     # Insider trading
./sec-tracker form4 --latest 50    # Market-wide activity
./sec-tracker --help               # Show all commands
```

## Commands

| Command   | Description                                  |
|-----------|----------------------------------------------|
| `track`   | **Main** - Fetch, download, analyze filings  |
| `form4`   | Insider trading (company or market-wide)     |
| `analyze` | AI-powered filing analysis                   |
| `model`   | AI model management                          |
| `health`  | System status check                          |

## Repo Layout

```
SEC-Tracker/
├── cmd/           # CLI command definitions
├── internal/
│   ├── conf/      # Configuration, env, throttling
│   ├── edgar/     # SEC EDGAR API client
│   ├── insider/   # Form 4 parsing and market scanning
│   ├── intel/     # OpenRouter AI analysis engine
│   ├── pipeline/  # Download and analysis orchestration
│   ├── registry/  # Ticker/CIK lookup
│   └── storage/   # Local file state management
├── main.go        # Entry point
└── Makefile       # Build automation
```

## Build

```bash
make build    # Build the binary
make test     # Run tests
make clean    # Remove binary
```

## Documentation

- **[FLOW.md](FLOW.md)** - System flow diagram (quick visual)
- **[WALKTHROUGH.md](WALKTHROUGH.md)** - Integration guide, API specs

## License

MIT
