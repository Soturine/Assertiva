// Package web answers the shop's HTTP requests.
package web

import (
	"encoding/json"
	"errors"
	"net/http"

	"example.com/stock/stock"
)

type order struct {
	SKU      string `json:"sku"`
	Quantity int    `json:"quantity"`
}

type receipt struct {
	TotalCents int64 `json:"total_cents"`
	Remaining  int   `json:"remaining"`
}

func Handler(store *stock.Store) http.Handler {
	mux := http.NewServeMux()
	mux.HandleFunc("POST /sales", func(w http.ResponseWriter, r *http.Request) {
		var o order
		if err := json.NewDecoder(r.Body).Decode(&o); err != nil {
			http.Error(w, "the body is not an order", http.StatusBadRequest)
			return
		}
		sale, err := store.Sell(r.Context(), r.Header.Get("X-Tenant"), o.SKU, o.Quantity, r.Header.Get("Idempotency-Key"))
		switch {
		case errors.Is(err, stock.ErrOutOfStock):
			http.Error(w, err.Error(), http.StatusConflict)
			return
		case errors.Is(err, stock.ErrNotFound):
			http.Error(w, err.Error(), http.StatusNotFound)
			return
		case err != nil:
			http.Error(w, err.Error(), http.StatusBadGateway)
			return
		}
		w.Header().Set("Content-Type", "application/json")
		_ = json.NewEncoder(w).Encode(receipt{TotalCents: sale.TotalCents, Remaining: sale.Remaining})
	})
	return mux
}
