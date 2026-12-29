package trim

import "testing"

func FuzzShort(f *testing.F) {
	f.Add("a long name")
	f.Fuzz(func(t *testing.T, name string) {
		if got := Short(name); len(got) > 8 {
			t.Fatalf("%q", got)
		}
	})
}
