package mainfails

import (
	"fmt"
	"os"
	"testing"
)

func TestMain(m *testing.M) {
	code := m.Run()
	fmt.Println("teardown: the database is still open")
	os.Exit(code + 3)
}

func TestAdd(t *testing.T) {}
