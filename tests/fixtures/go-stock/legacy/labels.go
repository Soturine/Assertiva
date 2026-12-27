// Package legacy is a module of its own: `go test ./...` at the root of the project never reaches it.
package legacy

import "strings"

// Label is what the old shelf printer shows.
func Label(sku string) string { return strings.ToLower(sku) }
