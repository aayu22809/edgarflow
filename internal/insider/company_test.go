package insider_test

import (
	"testing"
	"time"

	"github.com/edgarflow/edgar-lens/internal/insider"
	"github.com/stretchr/testify/assert"
)

func TestOwnershipEvent_Fields(t *testing.T) {
	ev := insider.OwnershipEvent{
		FilingDate:  time.Date(2025, 7, 15, 0, 0, 0, 0, time.UTC),
		Ticker:      "AAPL",
		CompanyName: "Apple Inc",
		OwnerName:   "Tim Cook",
		Role:        "Chief Executive Officer",
		Direction:   "sell",
		Shares:      1000,
		Price:       200.0,
		TotalValue:  200000,
		Planned:     false,
		Accession:   "0000320193-25-000001",
	}
	assert.Equal(t, "AAPL", ev.Ticker)
	assert.Equal(t, "sell", ev.Direction)
	assert.Equal(t, 200000.0, ev.TotalValue)
}

func TestCompanyActivity_NetFlow(t *testing.T) {
	act := insider.CompanyActivity{
		Ticker:      "MSFT",
		CompanyName: "Microsoft Corp",
		TotalBuys:   500000,
		TotalSells:  200000,
		NetFlow:     300000,
	}
	assert.Equal(t, 300000.0, act.NetFlow)
	assert.Greater(t, act.TotalBuys, act.TotalSells)
}

func TestCompanyConfig_Defaults(t *testing.T) {
	cfg := insider.CompanyConfig{
		Tickers: []string{"NVDA"},
	}
	assert.Equal(t, 0, cfg.RecentCount)
	assert.False(t, cfg.HidePlanned)
	assert.Nil(t, cfg.DateFrom)
	assert.Nil(t, cfg.DateTo)
}
