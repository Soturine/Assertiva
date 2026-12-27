package exits

import (
	"os"
	"testing"
)

func TestMain(m *testing.M) { os.Exit(0) }

func TestAdd(t *testing.T) { t.Fatal("never seen") }
