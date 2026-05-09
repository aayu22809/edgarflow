package conf

import (
	"sync"
	"time"
)

// Throttle enforces a maximum request rate. Thread-safe.
type Throttle struct {
	minGap  time.Duration
	lastHit time.Time
	mu      sync.Mutex
}

func NewThrottle(maxPerSec int) *Throttle {
	return &Throttle{minGap: time.Second / time.Duration(maxPerSec)}
}

func (t *Throttle) Acquire() {
	t.mu.Lock()
	defer t.mu.Unlock()
	now := time.Now()
	if gap := t.minGap - now.Sub(t.lastHit); gap > 0 {
		time.Sleep(gap)
	}
	t.lastHit = time.Now()
}

// GlobalThrottle is the shared SEC API rate limiter (10 req/s).
var GlobalThrottle = NewThrottle(10)
