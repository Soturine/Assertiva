package label

import (
	"strings"
	"testing"
)

func FuzzClean(f *testing.F) {
	f.Add(" a ")
	f.Fuzz(func(t *testing.T, text string) {
		if got := Clean(text); strings.HasPrefix(got, " ") {
			t.Fatalf("%q", got)
		}
	})
}
