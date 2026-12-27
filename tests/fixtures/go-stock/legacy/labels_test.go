package legacy

import "testing"

func TestLabelIsUpperCase(t *testing.T) {
	if got := Label("pen"); got != "PEN" {
		t.Errorf("Label = %q, want PEN", got)
	}
}
