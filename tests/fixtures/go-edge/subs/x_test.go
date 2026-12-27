package subs

import "testing"

func TestTable(t *testing.T) {
	for _, c := range []struct {
		name string
		want int
	}{{"a b", 3}, {"a b", 4}} {
		t.Run(c.name, func(t *testing.T) {
			if got := Add(1, 2); got != c.want {
				t.Errorf("Add = %d, want %d", got, c.want)
			}
		})
	}
}

func BenchmarkAdd(b *testing.B) {
	for b.Loop() {
		Add(1, 2)
	}
}
