package stock

import (
	"context"
	"errors"
	"sync"
	"testing"
	"time"
)

// fakeLedger keeps what was recorded and can refuse the next sale.
type fakeLedger struct {
	mu    sync.Mutex
	sales []Sale
	fail  error
}

func (f *fakeLedger) Record(_ context.Context, sale Sale) error {
	f.mu.Lock()
	defer f.mu.Unlock()
	if f.fail != nil {
		return f.fail
	}
	f.sales = append(f.sales, sale)
	return nil
}

func shop(t *testing.T, quantity int) (*Store, *fakeLedger) {
	t.Helper()
	ledger := &fakeLedger{}
	s := New(ledger)
	if err := s.Restock("acme", "pen", quantity, 150); err != nil {
		t.Fatal(err)
	}
	return s, ledger
}

func TestLastItemIsSoldOnce(t *testing.T) {
	s, ledger := shop(t, 1)
	s.between = func() { time.Sleep(50 * time.Millisecond) }
	errs := make([]error, 2)
	var wg sync.WaitGroup
	for i := range errs {
		wg.Add(1)
		go func() {
			defer wg.Done()
			_, errs[i] = s.Sell(context.Background(), "acme", "pen", 1, []string{"order-1", "order-2"}[i])
		}()
	}
	wg.Wait()
	sold := 0
	for _, err := range errs {
		if err == nil {
			sold++
		} else if !errors.Is(err, ErrOutOfStock) {
			t.Errorf("err = %v, want ErrOutOfStock", err)
		}
	}
	if sold != 1 || len(ledger.sales) != 1 {
		t.Errorf("sold %d times and recorded %d, want once", sold, len(ledger.sales))
	}
}

func TestTenantsDoNotSeeEachOther(t *testing.T) {
	s, _ := shop(t, 5)
	if err := s.Restock("globex", "ink", 7, 900); err != nil {
		t.Fatal(err)
	}
	items := s.List("acme")
	if len(items) != 1 || items[0].SKU != "pen" {
		t.Errorf("acme sees %v, want only its pen", items)
	}
}

func TestRetrySellsOnce(t *testing.T) {
	s, ledger := shop(t, 5)
	for range 2 {
		if _, err := s.Sell(context.Background(), "acme", "pen", 1, "same-key"); err != nil {
			t.Fatal(err)
		}
	}
	if got := s.List("acme")[0].Quantity; got != 4 {
		t.Errorf("stock = %d, want 4", got)
	}
	if len(ledger.sales) != 1 {
		t.Errorf("recorded %d sales, want 1", len(ledger.sales))
	}
}

func TestStockComesBackWhenTheLedgerFails(t *testing.T) {
	s, ledger := shop(t, 5)
	ledger.fail = errors.New("ledger is down")
	_, err := s.Sell(context.Background(), "acme", "pen", 2, "order-1")
	if !errors.Is(err, ledger.fail) {
		t.Fatalf("err = %v, want the ledger's error", err)
	}
	if got := s.List("acme")[0].Quantity; got != 5 {
		t.Errorf("stock = %d, want 5", got)
	}
}

func TestDiscountStartsAtTen(t *testing.T) {
	if got := Total(10, 150); got != 1350 {
		t.Errorf("Total(10) = %d, want 1350", got)
	}
}
