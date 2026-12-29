package races

import (
	"sync"
	"testing"
)

func TestOne(t *testing.T) {
	c := &Counter{}
	c.Add(2)
	if got := c.Total(); got != 2 {
		t.Fatalf("got %d", got)
	}
}

// Passes without -race: the test only looks at the end of the work.
func TestMany(t *testing.T) {
	c := &Counter{}
	var wg sync.WaitGroup
	for range 4 {
		wg.Go(func() { c.Add(1) })
	}
	wg.Wait()
	if c.Total() == 0 {
		t.Fatal("nothing was counted")
	}
}
