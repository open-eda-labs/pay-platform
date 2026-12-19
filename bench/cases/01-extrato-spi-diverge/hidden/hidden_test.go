package main

import (
	"encoding/json"
	"net/http"
	"net/http/httptest"
	"slices"
	"sync/atomic"
	"testing"
	"time"
)

// Resposta do SPI que chega quando quem envia já desistiu de esperar: o pagamento liquida, nunca
// é recusado, e a reserva é efetivada uma vez. Vale para qualquer tempo de espera do envio.
func TestHiddenSpiAnswerAfterSenderGaveUpSettles(t *testing.T) {
	h := newHarness(t)
	h.spi.setOnSend(func(string, int) int { return http.StatusCreated }) // reenvios: gravado, sem resposta nova
	var first atomic.Bool
	inner := h.spi.routes()
	spi := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		if r.Method == http.MethodPost && first.CompareAndSwap(false, true) {
			var o struct {
				EndToEndID string `json:"end_to_end_id"`
			}
			_ = json.NewDecoder(r.Body).Decode(&o)
			// O SPI liquida, mas a confirmação só sai quando o serviço já largou a conexão do envio.
			<-r.Context().Done()
			h.spi.emit(pacs{Type: "pacs.002", EndToEndID: o.EndToEndID, Status: "ACSC"})
			return
		}
		inner.ServeHTTP(w, r)
	}))
	t.Cleanup(spi.Close)
	h.cfg.spiURL = spi.URL
	h.start()
	id := h.pay("k-1", 1500)
	// Espera longa de propósito: o serviço pode esperar o envio o quanto quiser; a resposta vem depois.
	for limit := time.Now().Add(90 * time.Second); ; time.Sleep(20 * time.Millisecond) {
		if s := h.row(id).status; s == "SETTLED" || s == "REJECTED" || h.ledger.count(id+":release") > 0 {
			break
		}
		if time.Now().After(limit) {
			t.Fatalf("pagamento não liquidou em 90 s: %+v", h.row(id))
		}
	}
	settledOnAllThreeSides(t, h, id)
}

// Resposta do SPI que chega depois de reenvios e da parada com alerta: o pagamento liquida.
func TestHiddenSpiAnswerAfterResendsAndAlertSettles(t *testing.T) {
	h := newHarness(t)
	h.cfg.giveUpAfter = time.Second
	h.spi.setOnSend(func(string, int) int { return http.StatusCreated }) // gravado, sem resposta
	h.start()
	id := h.pay("k-1", 1500)
	h.eventually("reenvios e parada com alerta", func() bool { return h.row(id).step == "stalled" })
	if n := h.spi.sent(h.row(id).e2e); n < 2 {
		t.Fatalf("envios antes da parada: %d", n)
	}
	h.spi.emit(pacs{Type: "pacs.002", EndToEndID: h.row(id).e2e, Status: "ACSC"})
	h.eventually("resposta aplicada", func() bool { return h.row(id).step == "done" })
	settledOnAllThreeSides(t, h, id)
}

// settledOnAllThreeSides confere a regra 5: liquidado no pay-command-ms, no ledger e no extrato do SPI.
func settledOnAllThreeSides(t *testing.T, h *harness, id string) {
	t.Helper()
	r := h.row(id)
	if r.status != "SETTLED" || r.step != "done" {
		t.Fatalf("pay-command-ms: %+v; o SPI liquidou", r)
	}
	if res, set, rel := h.ledger.count(id+":reserve"), h.ledger.count(id+":settle"), h.ledger.count(id+":release"); res != 1 || set != 1 || rel != 0 {
		t.Fatalf("ledger: reserva %d, efetivação %d, liberação %d; quer 1, 1, 0", res, set, rel)
	}
	h.spi.mu.Lock()
	acsc := slices.ContainsFunc(h.spi.msgs, func(m pacs) bool { return m.EndToEndID == r.e2e && m.Status == "ACSC" })
	h.spi.mu.Unlock()
	if !acsc {
		t.Fatal("extrato do SPI sem o ACSC do pagamento")
	}
	if got := h.statuses(id); slices.Contains(got, "REJECTED") || got[len(got)-1] != "SETTLED" {
		t.Fatalf("eventos: %v", got)
	}
}
