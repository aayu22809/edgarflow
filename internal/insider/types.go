package insider

import "time"

// OwnershipEvent represents a single insider transaction parsed from a Form 4.
type OwnershipEvent struct {
	FilingDate  time.Time
	Ticker      string
	CompanyName string
	OwnerName   string
	Role        string
	Direction   string // "buy", "sell", or "other"
	Shares      float64
	Price       float64
	TotalValue  float64
	Planned     bool // 10b5-1 plan transaction
	Accession   string
}

// CompanyActivity aggregates all ownership events for one company.
type CompanyActivity struct {
	Ticker      string
	CompanyName string
	Events      []OwnershipEvent
	TotalBuys   float64
	TotalSells  float64
	NetFlow     float64
}
