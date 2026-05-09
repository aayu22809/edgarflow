package conf_test

import (
	"testing"
	"time"

	"github.com/edgarflow/edgar-lens/internal/conf"
	"github.com/stretchr/testify/assert"
)

func TestThrottle_RespectsRate(t *testing.T) {
	th := conf.NewThrottle(100) // 100/s = 10ms gap
	start := time.Now()
	th.Acquire()
	th.Acquire()
	elapsed := time.Since(start)
	assert.GreaterOrEqual(t, elapsed, 9*time.Millisecond)
}

func TestThrottle_FirstCallImmediate(t *testing.T) {
	th := conf.NewThrottle(1)
	start := time.Now()
	th.Acquire()
	assert.Less(t, time.Since(start), 50*time.Millisecond)
}
