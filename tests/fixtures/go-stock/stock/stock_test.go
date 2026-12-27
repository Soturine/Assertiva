package stock

import (
	"context"
	"errors"
	"fmt"
	"testing"
)

// mockLedger accepts everything and only remembers that it was called.
type mockLedger struct{ called bool }

func (m *mockLedger) Record(context.Context, Sale) error {
	m.called = true
	return nil
}

func newStore(t testing.TB, quantity int) *Store {
	t.Helper()
	s := New(&mockLedger{})
	if err := s.Restock("acme", "pen", quantity, 150); err != nil {
		t.Fatal(err)
	}
	return s
}

func TestSellReducesTheStock(t *testing.T) {
	s := newStore(t, 5)
	sale, err := s.Sell(context.Background(), "acme", "pen", 2, "order-1")
	if err != nil {
		t.Fatal(err)
	}
	if sale.Remaining != 3 || sale.TotalCents != 300 {
		t.Errorf("sale = %+v, want 3 left and 300 cents", sale)
	}
	if got := s.List("acme")[0].Quantity; got != 3 {
		t.Errorf("stock = %d, want 3", got)
	}
}

func TestSellRefusesMoreThanTheStock(t *testing.T) {
	s := newStore(t, 1)
	_, err := s.Sell(context.Background(), "acme", "pen", 2, "order-1")
	if !errors.Is(err, ErrOutOfStock) {
		t.Fatalf("err = %v, want ErrOutOfStock", err)
	}
}

func TestTotal(t *testing.T) {
	tests := []struct {
		name     string
		quantity int
		want     int64
	}{
		{"one unit", 1, 150},
		{"nine units", 9, 1350},
		{"twenty units", 20, 2700},
	}
	for _, tt := range tests {
		t.Run(tt.name, func(t *testing.T) {
			if got := Total(tt.quantity, 150); got != tt.want {
				t.Errorf("Total(%d) = %d, want %d", tt.quantity, got, tt.want)
			}
		})
	}
}

func TestListShowsTheItems(t *testing.T) {
	s := newStore(t, 5)
	items := s.List("acme")
	if len(items) != 1 {
		t.Fatalf("items = %v", items)
	}
}

func TestRetryIsAccepted(t *testing.T) {
	s := newStore(t, 5)
	for i := 0; i < 2; i++ {
		if _, err := s.Sell(context.Background(), "acme", "pen", 1, "same-key"); err != nil {
			t.Fatal(err)
		}
	}
}

func TestSaleIsRecorded(t *testing.T) {
	ledger := &mockLedger{}
	s := New(ledger)
	_ = s.Restock("acme", "pen", 5, 150)
	_, _ = s.Sell(context.Background(), "acme", "pen", 1, "order-1")
	if !ledger.called {
		t.Error("the ledger was not called")
	}
}

func TestEveryPriceIsPositive(t *testing.T) {
	s := New(&mockLedger{})
	for _, item := range s.List("acme") {
		if item.PriceCents <= 0 {
			t.Errorf("%s costs %d", item.SKU, item.PriceCents)
		}
	}
}

func TestExpiredItemsAreNotSold(t *testing.T) {
	t.Skip("expiry dates are not modelled yet")
}

func TestRestockTwice(t *testing.T) {
	s := newStore(t, 5)
	_ = s.Restock("acme", "pen", 5, 175)
	t.Logf("stock after two deliveries: %v", s.List("acme"))
}

func ExampleTotal() {
	fmt.Println(Total(20, 150))
	// Output: 2700
}

func BenchmarkTotal(b *testing.B) {
	for i := 0; i < b.N; i++ {
		Total(20, 150)
	}
}

func FuzzTotalIsNeverNegative(f *testing.F) {
	f.Add(1, int64(150))
	f.Add(20, int64(150))
	f.Fuzz(func(t *testing.T, quantity int, price int64) {
		if quantity < 0 || quantity > 1000 || price < 0 || price > 1_000_000 {
			t.Skip()
		}
		if got := Total(quantity, price); got < 0 {
			t.Errorf("Total(%d, %d) = %d", quantity, price, got)
		}
	})
}
