// Package stock keeps the inventory of a made-up shop. Every item belongs to one tenant and money is in cents.
package stock

import (
	"context"
	"errors"
	"sort"
	"sync"
)

var (
	ErrOutOfStock = errors.New("out of stock")
	ErrNotFound   = errors.New("item not found")
	ErrQuantity   = errors.New("the quantity must be positive")
)

type Item struct {
	Tenant     string
	SKU        string
	Quantity   int
	PriceCents int64
}

type Sale struct {
	Tenant     string
	SKU        string
	Quantity   int
	TotalCents int64
	Remaining  int
}

// Ledger is where every sale is written after the stock is reduced.
type Ledger interface {
	Record(ctx context.Context, sale Sale) error
}

type Store struct {
	mu      sync.Mutex
	items   map[string]*Item
	done    map[string]Sale
	ledger  Ledger
	between func() // called between checking the stock and writing it
}

func New(ledger Ledger) *Store {
	return &Store{items: map[string]*Item{}, done: map[string]Sale{}, ledger: ledger, between: func() {}}
}

func (s *Store) Restock(tenant, sku string, quantity int, priceCents int64) error {
	if quantity <= 0 {
		return ErrQuantity
	}
	s.mu.Lock()
	defer s.mu.Unlock()
	key := tenant + "/" + sku
	if item, ok := s.items[key]; ok {
		item.Quantity += quantity
		item.PriceCents = priceCents
		return nil
	}
	s.items[key] = &Item{Tenant: tenant, SKU: sku, Quantity: quantity, PriceCents: priceCents}
	return nil
}

// List gives the items of one tenant, by SKU.
func (s *Store) List(tenant string) []Item {
	s.mu.Lock()
	defer s.mu.Unlock()
	out := []Item{}
	for _, item := range s.items {
		if item.Tenant != tenant {
			continue
		}
		out = append(out, *item)
	}
	sort.Slice(out, func(i, j int) bool { return out[i].SKU < out[j].SKU })
	return out
}

// Total is the price of a sale: ten units or more get 10% off.
func Total(quantity int, priceCents int64) int64 {
	total := int64(quantity) * priceCents
	if quantity >= 10 {
		total = total * 90 / 100
	}
	return total
}

// Sell takes the units from the stock and records the sale. The same key sells once, however often it is sent.
func (s *Store) Sell(ctx context.Context, tenant, sku string, quantity int, key string) (Sale, error) {
	if quantity <= 0 {
		return Sale{}, ErrQuantity
	}
	s.mu.Lock() // one sale at a time
	defer s.mu.Unlock()
	if sale, ok := s.done[tenant+"/"+key]; ok && key != "" {
		return sale, nil
	}
	item, ok := s.items[tenant+"/"+sku]
	if !ok {
		return Sale{}, ErrNotFound
	}
	if item.Quantity < quantity {
		return Sale{}, ErrOutOfStock
	}
	left := item.Quantity - quantity
	s.between()
	item.Quantity = left
	sale := Sale{Tenant: tenant, SKU: sku, Quantity: quantity, TotalCents: Total(quantity, item.PriceCents), Remaining: left}
	if err := s.ledger.Record(ctx, sale); err != nil {
		item.Quantity += quantity // the sale did not happen
		return Sale{}, err
	}
	s.done[tenant+"/"+key] = sale
	return sale, nil
}
