package races

import "sync"

// Counter counts from several goroutines. Add forgets the lock that Total takes.
type Counter struct {
	mu sync.Mutex
	n  int
}

func (c *Counter) Add(by int) {
	c.n += by
}

func (c *Counter) Total() int {
	c.mu.Lock()
	defer c.mu.Unlock()
	return c.n
}
