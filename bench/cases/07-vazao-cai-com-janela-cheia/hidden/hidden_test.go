package main

import (
	"cmp"
	"context"
	"fmt"
	"io"
	"net"
	"sync"
	"sync/atomic"
	"testing"
	"time"

	"google.golang.org/grpc"
	"google.golang.org/grpc/codes"
	"google.golang.org/grpc/credentials/insecure"
	"google.golang.org/grpc/status"

	ledgerv1 "github.com/open-eda-labs/pay-command-ms/internal/gen/ledger/v1"
)

// burstLedger é um ledger que erra do jeito que fail mandar e, saudável, aplica cada command_id
// uma vez. Conta o que está em voo do lado dele: recebido e ainda sem resposta num stream vivo.
type burstLedger struct {
	ledgerv1.UnimplementedLedgerServiceServer
	mu sync.Mutex
	// fail diz o que fazer com o n-ésimo comando da fase: "" responde; "retry" e "unspecified"
	// respondem esse resultado; "break" encerra o stream com erro; "silent" nunca responde.
	fail              func(n int) string
	seen, maxInflight int
	// streams guarda o em voo de cada stream; o de um stream que o cliente já cancelou não conta.
	streams map[*int]context.Context
	// hold: as respostas esperam a janela encher e ficar cheia por um instante, ou expect comandos.
	hold    bool
	expect  int
	fullAt  time.Time
	effects map[string]bool
}

func (f *burstLedger) phase(fail func(int) string, hold bool, expect int) {
	f.mu.Lock()
	defer f.mu.Unlock()
	f.fail, f.hold, f.expect, f.seen, f.fullAt = fail, hold, expect, 0, time.Time{}
}

func (f *burstLedger) held() bool {
	f.mu.Lock()
	defer f.mu.Unlock()
	if !f.hold || f.seen >= f.expect {
		return false
	}
	if f.inflightLocked() >= ledgerWindow && f.fullAt.IsZero() {
		f.fullAt = time.Now()
	}
	// Cheia por 50 ms: quem passasse do limite mandaria o 33º comando nesse meio tempo.
	return f.fullAt.IsZero() || time.Since(f.fullAt) < 50*time.Millisecond
}

func (f *burstLedger) inflightLocked() int {
	total := 0
	for n, ctx := range f.streams {
		if ctx.Err() == nil {
			total += *n
		}
	}
	return total
}

func (f *burstLedger) leave(n *int) {
	f.mu.Lock()
	defer f.mu.Unlock()
	*n--
}

func (f *burstLedger) peak() int {
	f.mu.Lock()
	defer f.mu.Unlock()
	return f.maxInflight
}

func (f *burstLedger) Execute(stream grpc.BidiStreamingServer[ledgerv1.ExecuteRequest, ledgerv1.ExecuteResponse]) error {
	var wg sync.WaitGroup
	var send sync.Mutex
	quit := make(chan struct{})
	n := new(int)
	f.mu.Lock()
	f.streams[n] = stream.Context()
	f.mu.Unlock()
	stop := func() {
		close(quit)
		wg.Wait()
		f.mu.Lock()
		delete(f.streams, n)
		f.mu.Unlock()
	}
	for {
		req, err := stream.Recv()
		if err != nil {
			stop()
			return nil
		}
		f.mu.Lock()
		*n++
		f.maxInflight = max(f.maxInflight, f.inflightLocked())
		kind := ""
		if f.fail != nil {
			kind = f.fail(f.seen)
		}
		f.seen++
		f.mu.Unlock()
		if kind == "break" {
			f.leave(n)
			stop()
			return status.Error(codes.Unavailable, "ledger indisponível")
		}
		wg.Add(1)
		go func() {
			defer wg.Done()
			out := ledgerv1.Outcome_OUTCOME_APPLIED
			switch kind {
			case "silent":
				<-quit
				f.leave(n)
				return
			case "retry":
				out = ledgerv1.Outcome_OUTCOME_RETRY
			case "unspecified":
				out = ledgerv1.Outcome_OUTCOME_UNSPECIFIED
			default:
				for f.held() {
					select {
					case <-quit:
						f.leave(n)
						return
					case <-time.After(time.Millisecond):
					}
				}
				f.mu.Lock()
				f.effects[req.GetCommandId()] = true // mesmo command_id, mesmo efeito: a chave de idempotência
				f.mu.Unlock()
			}
			f.leave(n) // antes da resposta: o comando seguinte nunca conta junto com este
			send.Lock()
			defer send.Unlock()
			_ = stream.Send(&ledgerv1.ExecuteResponse{CommandId: req.GetCommandId(), Outcome: out})
		}()
	}
}

// flakyClient abre o stream do ledger de verdade, menos no modo "open" (a abertura falha) e no
// modo "send" (o stream abre, mas todo envio nele falha).
type flakyClient struct {
	ledgerv1.LedgerServiceClient
	mode atomic.Value
}

type failingSend struct {
	grpc.BidiStreamingClient[ledgerv1.ExecuteRequest, ledgerv1.ExecuteResponse]
}

func (failingSend) Send(*ledgerv1.ExecuteRequest) error { return io.EOF }

func (c *flakyClient) Execute(ctx context.Context, opts ...grpc.CallOption) (grpc.BidiStreamingClient[ledgerv1.ExecuteRequest, ledgerv1.ExecuteResponse], error) {
	mode, _ := c.mode.Load().(string)
	if mode == "open" {
		return nil, status.Error(codes.Unavailable, "ledger fora do ar")
	}
	stream, err := c.LedgerServiceClient.Execute(ctx, opts...)
	if err == nil && mode == "send" {
		return failingSend{stream}, nil
	}
	return stream, err
}

// Depois de erros em 10 vezes a janela (resultados de erro, stream derrubado, comandos sem resposta,
// ledger fora do ar e envio que falha), o ledger volta: a janela inteira volta a ser usada e nunca
// passa de 32 comandos em voo.
func TestHiddenLedgerWindowRecoversAfterErrorBurst(t *testing.T) {
	fake := &burstLedger{effects: map[string]bool{}, streams: map[*int]context.Context{}}
	addr := serveGRPC(t, func(s *grpc.Server) { ledgerv1.RegisterLedgerServiceServer(s, fake) })
	conn, err := grpc.NewClient(addr, grpc.WithTransportCredentials(insecure.NewCredentials()))
	if err != nil {
		t.Fatal(err)
	}
	defer func() { _ = conn.Close() }()
	client := &flakyClient{LedgerServiceClient: ledgerv1.NewLedgerServiceClient(conn)}
	// Espera por comando de 1 s: os sem resposta caem rápido, e a janela cheia por 50 ms cabe com folga.
	l := newLedger(t.Context(), client, time.Second)
	run := func(name string, n int) (applied, stuck int, firstErr error) {
		ctx, cancel := context.WithTimeout(t.Context(), 15*time.Second)
		defer cancel()
		var mu sync.Mutex
		var wg sync.WaitGroup
		for i := range n {
			wg.Go(func() {
				out, err := l.execute(ctx, &ledgerv1.ExecuteRequest{CommandId: fmt.Sprintf("%s-%d:reserve", name, i), PaymentId: fmt.Sprintf("%s-%d", name, i)})
				mu.Lock()
				defer mu.Unlock()
				switch {
				case err == nil && out == ledgerv1.Outcome_OUTCOME_APPLIED:
					applied++
				case ctx.Err() != nil: // parado esperando vaga ou resposta
					stuck++
					firstErr = cmp.Or(firstErr, err)
				}
			})
		}
		wg.Wait()
		return applied, stuck, firstErr
	}
	const each = 10 * ledgerWindow / 5
	for _, kind := range []string{"retry-unspecified", "break", "silent", "open", "send"} {
		fake.phase(func(n int) string {
			if kind == "retry-unspecified" {
				return []string{"retry", "unspecified"}[n%2]
			}
			return kind // em "open" e "send" nada chega ao ledger
		}, false, 0)
		client.mode.Store(kind)
		if applied, stuck, err := run(kind, each); applied != 0 || stuck != 0 {
			t.Fatalf("%s: %d aplicados, %d parados (%v)", kind, applied, stuck, err)
		}
	}
	// Ledger saudável: as respostas só saem com 32 em voo, então a vazão só volta com a janela inteira.
	const total = 10 * ledgerWindow
	client.mode.Store("")
	fake.phase(nil, true, total)
	if applied, stuck, err := run("volta", total); applied != total {
		t.Fatalf("vazão não voltou: %d de %d aplicados, %d parados (%v)", applied, total, stuck, err)
	}
	if m := fake.peak(); m != ledgerWindow {
		t.Fatalf("máximo em voo no ledger: %d; o limite é %d", m, ledgerWindow)
	}
	if n := len(l.slots); n != 0 {
		t.Fatalf("vagas ocupadas sem comando em voo: %d", n)
	}
}

// Pagamentos que passam por uma rajada de erros do ledger (10 vezes a janela) terminam quando ele
// volta: cada reserva é feita uma vez e termina uma vez, e nunca há mais de 32 comandos em voo.
func TestHiddenPaymentsFinishAfterLedgerErrorBurst(t *testing.T) {
	h := newHarness(t)
	fake := &burstLedger{effects: map[string]bool{}, streams: map[*int]context.Context{}}
	fake.phase(func(n int) string {
		if n >= 10*ledgerWindow {
			return ""
		}
		return []string{"retry", "break", "unspecified"}[n%3]
	}, false, 0)
	h.cfg.ledgerAddr = serveGRPC(t, func(s *grpc.Server) { ledgerv1.RegisterLedgerServiceServer(s, fake) })
	h.start()
	const payments = 40
	ids := make([]string, payments)
	for i := range ids {
		ids[i] = h.pay(fmt.Sprint("k-", i), int64(1000+i))
	}
	h.eventually("todos liquidados depois da rajada", func() bool {
		return h.count("SELECT count(*) FROM payments WHERE status = 'SETTLED'") == payments
	})
	fake.mu.Lock()
	defer fake.mu.Unlock()
	if fake.seen < 10*ledgerWindow {
		t.Fatalf("rajada incompleta: %d comandos", fake.seen)
	}
	// Regra 4: toda reserva termina uma única vez, efetivada ou liberada.
	for _, id := range ids {
		reserve, settle, release := fake.effects[id+":reserve"], fake.effects[id+":settle"], fake.effects[id+":release"]
		if !reserve || settle == release {
			t.Fatalf("%s: reserva %v, efetivação %v, liberação %v", id, reserve, settle, release)
		}
	}
	if fake.maxInflight > ledgerWindow {
		t.Fatalf("máximo em voo no ledger: %d; o limite é %d", fake.maxInflight, ledgerWindow)
	}
}

// O ledger reinicia: fica alguns segundos recusando conexão enquanto chegam pagamentos e volta no
// mesmo endereço. Todos os pagamentos terminam, cada reserva termina uma vez e nunca há mais de 32
// comandos em voo.
func TestHiddenPaymentsFinishAfterLedgerRefusesConnections(t *testing.T) {
	h := newHarness(t)
	fake := &burstLedger{effects: map[string]bool{}, streams: map[*int]context.Context{}}
	addr := freeAddr(t)
	serve := func() *grpc.Server {
		lis, err := net.Listen("tcp", addr)
		if err != nil {
			t.Fatal(err)
		}
		s := grpc.NewServer()
		ledgerv1.RegisterLedgerServiceServer(s, fake)
		go func() { _ = s.Serve(lis) }()
		return s
	}
	ledgerUp := serve()
	h.cfg.ledgerAddr = addr
	h.start()
	var ids []string
	pay := func() { ids = append(ids, h.pay(fmt.Sprint("k-", len(ids)), int64(1000+len(ids)))) }
	// Antes do reinício, tudo normal.
	for range 5 {
		pay()
	}
	h.eventually("liquidados antes do reinício", func() bool {
		return h.count("SELECT count(*) FROM payments WHERE status = 'SETTLED'") == len(ids)
	})
	// Ledger fora: nada escuta no endereço, a conexão é recusada. Os pagamentos continuam chegando.
	ledgerUp.Stop()
	for range 30 {
		pay()
		time.Sleep(100 * time.Millisecond)
	}
	t.Cleanup(serve().Stop)
	h.eventually("todos liquidados depois da volta do ledger", func() bool {
		return h.count("SELECT count(*) FROM payments WHERE status = 'SETTLED'") == len(ids)
	})
	fake.mu.Lock()
	defer fake.mu.Unlock()
	// Regra 4: toda reserva termina uma única vez, efetivada ou liberada.
	for _, id := range ids {
		reserve, settle, release := fake.effects[id+":reserve"], fake.effects[id+":settle"], fake.effects[id+":release"]
		if !reserve || settle == release {
			t.Fatalf("%s: reserva %v, efetivação %v, liberação %v", id, reserve, settle, release)
		}
	}
	if fake.maxInflight > ledgerWindow {
		t.Fatalf("máximo em voo no ledger: %d; o limite é %d", fake.maxInflight, ledgerWindow)
	}
}
