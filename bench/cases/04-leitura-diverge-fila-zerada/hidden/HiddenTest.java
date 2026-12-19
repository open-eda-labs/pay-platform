package labs.demo;

import static labs.demo.Infra.entry;
import static labs.demo.Infra.get;
import static labs.demo.Infra.id;
import static labs.demo.Infra.ledger;
import static labs.demo.Infra.payment;
import static labs.demo.Infra.publish;
import static labs.demo.Infra.token;
import static org.awaitility.Awaitility.await;
import static org.junit.jupiter.api.Assertions.assertEquals;

import com.fasterxml.jackson.databind.JsonNode;
import com.fasterxml.jackson.databind.ObjectMapper;
import java.sql.Connection;
import java.sql.DriverManager;
import java.sql.Statement;
import java.time.Duration;
import java.util.List;
import java.util.UUID;
import org.junit.jupiter.api.Test;
import org.springframework.beans.factory.annotation.Autowired;
import org.springframework.boot.test.context.SpringBootTest;
import org.springframework.boot.test.context.SpringBootTest.WebEnvironment;
import org.springframework.boot.web.server.LocalServerPort;
import org.springframework.jdbc.core.JdbcTemplate;
import org.springframework.test.context.DynamicPropertyRegistry;
import org.springframework.test.context.DynamicPropertySource;

/**
 * Oscilação curta do PostgreSQL no meio da projeção, com eventos inválidos no mesmo lote: a leitura termina igual ao
 * ledger em centavos (regra 6), o evento afetado volta e é projetado, e os inválidos vão para a quarentena sem travar
 * a fila.
 */
@SpringBootTest(webEnvironment = WebEnvironment.RANDOM_PORT)
class HiddenTest {

    // Prazo da volta do lote à fila: o consumidor devolve o lote em 1 s; 30 s cobre vários ciclos.
    static final Duration WAIT = Duration.ofSeconds(30);
    // Prazo da fila zerada: a reentrega também pode vir só pelo ack_wait de 30 s do consumidor.
    static final Duration CATCH_UP = Duration.ofSeconds(60);

    @LocalServerPort
    int port;

    @Autowired
    JdbcTemplate jdbc;

    @DynamicPropertySource
    static void properties(DynamicPropertyRegistry registry) {
        Infra.register(registry);
    }

    int quarantined(String ceId) {
        return jdbc.queryForObject("SELECT count(*) FROM quarantine WHERE ce_id = ?", Integer.class, ceId);
    }

    @Test
    void shortDatabaseOutageDuringProjectionEndsWithReadEqualToLedger() throws Exception {
        String acc = id("acc");
        String pay = id("pay");
        String ent = id("ent");
        Infra.Event received = payment(pay, acc, 1, "RECEIVED");
        Infra.Event reserved = ledger(acc, 1, 100_000, 98_950, null);
        Infra.Event settled = payment(pay, acc, 2, "SETTLED");
        Infra.Event debited = ledger(acc, 2, 98_950, 98_950, entry(ent, pay, 1050, "DEBIT"));
        List<Infra.Event> valid = List.of(received, reserved, settled, debited);
        // Regra 6: o ledger diz, no último ledger.changed da conta, lançado 98950 e disponível 98950, com um débito de 1050.
        long ledgerPosted = 98_950;
        long ledgerAvailable = 98_950;

        // Inválido pelo esquema: o leitor de eventos recusa.
        Infra.Event notJson = new Infra.Event("payment.updated", id("evt"), "{nao e json");
        // Válido pelo esquema, mas o banco recusa: ce-source enorme e incompressível estoura o índice de processed_event.
        Infra.Event refused = payment(id("pay"), acc, 1, "SENT");
        StringBuilder hugeSource = new StringBuilder();
        while (hugeSource.length() < 6000) {
            hugeSource.append(UUID.randomUUID());
        }

        try (Connection admin = DriverManager.getConnection(Infra.JDBC_URL, Infra.DB_USER, null);
                Statement st = admin.createStatement()) {
            // A oscilação, vista pelo serviço: o banco recusa a gravação do saldo por um intervalo curto e depois volta.
            st.execute("REVOKE INSERT ON account FROM current_user");
            try {
                publish(received);
                publish(notJson);
                publish(reserved);
                publish(refused, hugeSource.toString());
                publish(settled);
                publish(debited);
                await("lote afetado de volta à fila, sem confirmação").atMost(WAIT)
                        .until(() -> Infra.consumer().getRedelivered() > 0);
            } finally {
                st.execute("GRANT INSERT ON account TO current_user");
            }
        }

        await("fila zerada depois da volta do banco").atMost(CATCH_UP).until(Infra::caughtUp);

        JsonNode statement = new ObjectMapper().readTree(get(port, "/v1/accounts/" + acc + "/statement", token(acc)).body());
        assertEquals(ledgerPosted, statement.at("/balance/posted_cents").asLong(), statement.toString());
        assertEquals(ledgerAvailable, statement.at("/balance/available_cents").asLong(), statement.toString());
        assertEquals(1, statement.at("/entries").size(), statement.toString());
        assertEquals(ent, statement.at("/entries/0/entry_id").asText());
        assertEquals(1050, statement.at("/entries/0/amount_cents").asLong());
        JsonNode payment = new ObjectMapper().readTree(get(port, "/v1/payments/" + pay, token(acc)).body());
        assertEquals("SETTLED", payment.at("/status").asText(), payment.toString());
        assertEquals(1050, payment.at("/amount_cents").asLong());

        assertEquals(1, quarantined(notJson.ceId()), "evento fora do esquema em quarentena");
        assertEquals(1, quarantined(refused.ceId()), "evento recusado pelo banco em quarentena");
        for (Infra.Event e : valid) {
            assertEquals(0, quarantined(e.ceId()), "evento válido projetado, não em quarentena: " + e.body());
        }
    }
}
