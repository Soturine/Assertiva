package web

import (
	"context"
	"net/http"
	"net/http/httptest"
	"strings"
	"testing"

	"example.com/stock/stock"
)

type anyLedger struct{}

func (anyLedger) Record(context.Context, stock.Sale) error { return nil }

func post(t *testing.T, store *stock.Store, body string) *httptest.ResponseRecorder {
	t.Helper()
	request := httptest.NewRequest(http.MethodPost, "/sales", strings.NewReader(body))
	request.Header.Set("X-Tenant", "acme")
	recorder := httptest.NewRecorder()
	Handler(store).ServeHTTP(recorder, request)
	return recorder
}

func TestSaleAnswersOK(t *testing.T) {
	store := stock.New(anyLedger{})
	_ = store.Restock("acme", "pen", 5, 150)
	response := post(t, store, `{"sku":"pen","quantity":2}`)
	if response.Code != http.StatusOK {
		t.Fatalf("status = %d", response.Code)
	}
}

func TestUnknownItemIsNotFound(t *testing.T) {
	response := post(t, stock.New(anyLedger{}), `{"sku":"pen","quantity":2}`)
	if response.Code != http.StatusNotFound || !strings.Contains(response.Body.String(), "item not found") {
		t.Fatalf("answer = %d %q", response.Code, response.Body.String())
	}
}
