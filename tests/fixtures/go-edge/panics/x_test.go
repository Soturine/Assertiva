package panics

import "testing"

func TestBefore(t *testing.T) {}

func TestAt(t *testing.T) {
	if At([]int{1}, 3) != 1 {
		t.Error("no")
	}
}

func TestAfter(t *testing.T) {}
