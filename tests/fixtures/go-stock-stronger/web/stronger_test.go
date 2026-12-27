package web

import (
	"encoding/json"
	"testing"

	"example.com/stock/stock"
)

func TestSaleTellsTotalAndRemaining(t *testing.T) {
	store := stock.New(anyLedger{})
	if err := store.Restock("acme", "pen", 5, 150); err != nil {
		t.Fatal(err)
	}
	response := post(t, store, `{"sku":"pen","quantity":2}`)
	var got receipt
	if err := json.Unmarshal(response.Body.Bytes(), &got); err != nil {
		t.Fatal(err)
	}
	if want := (receipt{TotalCents: 300, Remaining: 3}); got != want {
		t.Errorf("receipt = %+v, want %+v", got, want)
	}
}
