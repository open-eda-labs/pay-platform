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
import static org.junit.jupiter.api.Assertions.assertFalse;
import static org.junit.jupiter.api.Assertions.assertNotEquals;
import static org.junit.jupiter.api.Assertions.assertTrue;

import com.fasterxml.jackson.databind.JsonNode;
import com.fasterxml.jackson.databind.ObjectMapper;
import java.net.URLEncoder;
import java.net.http.HttpResponse;
import java.nio.charset.StandardCharsets;
import java.time.Duration;
import java.util.ArrayList;
import java.util.LinkedHashMap;
import java.util.LinkedHashSet;
import java.util.List;
import java.util.Map;
import java.util.Set;
import java.util.regex.Matcher;
import java.util.regex.Pattern;
import org.junit.jupiter.api.Test;
import org.springframework.beans.factory.annotation.Autowired;
import org.springframework.boot.test.context.SpringBootTest;
import org.springframework.boot.test.context.SpringBootTest.WebEnvironment;
import org.springframework.boot.web.server.LocalServerPort;
import org.springframework.core.DefaultParameterNameDiscoverer;
import org.springframework.core.MethodParameter;
import org.springframework.test.context.DynamicPropertyRegistry;
import org.springframework.test.context.DynamicPropertySource;
import org.springframework.web.bind.annotation.RequestMethod;
import org.springframework.web.bind.annotation.RequestParam;
import org.springframework.web.method.HandlerMethod;
import org.springframework.web.servlet.mvc.method.RequestMappingInfo;
import org.springframework.web.servlet.mvc.method.annotation.RequestMappingHandlerMapping;

/**
 * Toda rota de leitura que recebe uma conta ou um pagamento, descoberta no próprio Spring, nega o acesso a todo token
 * válido de outra conta; a conta titular continua lendo, e o saldo lido é o do ledger em centavos (regra 6).
 */
@SpringBootTest(webEnvironment = WebEnvironment.RANDOM_PORT)
class HiddenTest {

    // Prazo da projeção dos eventos semeados: a leitura busca eventos em lotes que esperam até 1 s.
    static final Duration WAIT = Duration.ofSeconds(30);
    static final Pattern PATH_VARIABLE = Pattern.compile("\\{\\*?([^}:]+)(:[^}]*)?}");

    @LocalServerPort
    int port;

    @Autowired
    List<RequestMappingHandlerMapping> mappings;

    @DynamicPropertySource
    static void properties(DynamicPropertyRegistry registry) {
        Infra.register(registry);
    }

    /** Uma rota GET e os nomes que ela recebe, no caminho ou na query. */
    record Route(String pattern, List<String> pathVariables, List<String> queryParams) {}

    /** Toda rota GET registrada que recebe ao menos um identificador. */
    List<Route> readRoutes() {
        DefaultParameterNameDiscoverer names = new DefaultParameterNameDiscoverer();
        List<Route> routes = new ArrayList<>();
        for (RequestMappingHandlerMapping mapping : mappings) {
            for (Map.Entry<RequestMappingInfo, HandlerMethod> handler : mapping.getHandlerMethods().entrySet()) {
                Set<RequestMethod> methods = handler.getKey().getMethodsCondition().getMethods();
                if (!methods.isEmpty() && !methods.contains(RequestMethod.GET)) {
                    continue;
                }
                List<String> query = new ArrayList<>();
                for (MethodParameter p : handler.getValue().getMethodParameters()) {
                    RequestParam param = p.getParameterAnnotation(RequestParam.class);
                    if (param != null) {
                        p.initParameterNameDiscovery(names);
                        query.add(param.name().isEmpty() ? p.getParameterName() : param.name());
                    }
                }
                for (String pattern : handler.getKey().getPatternValues()) {
                    List<String> vars = new ArrayList<>();
                    Matcher m = PATH_VARIABLE.matcher(pattern);
                    while (m.find()) {
                        vars.add(m.group(1));
                    }
                    if (!vars.isEmpty() || !query.isEmpty()) {
                        routes.add(new Route(pattern, vars, query));
                    }
                }
            }
        }
        return routes;
    }

    /** Cada combinação de identificadores (conta ou pagamento) em cada nome que a rota recebe. */
    static List<String> uris(Route route, List<String> ids) {
        int slots = route.pathVariables().size() + route.queryParams().size();
        List<String> uris = new ArrayList<>();
        for (int combo = 0; combo < Math.pow(ids.size(), slots); combo++) {
            int rest = combo;
            StringBuilder path = new StringBuilder();
            Matcher m = PATH_VARIABLE.matcher(route.pattern());
            while (m.find()) {
                m.appendReplacement(path, Matcher.quoteReplacement(ids.get(rest % ids.size())));
                rest /= ids.size();
            }
            m.appendTail(path);
            StringBuilder query = new StringBuilder();
            for (String name : route.queryParams()) {
                query.append(query.length() == 0 ? '?' : '&').append(URLEncoder.encode(name, StandardCharsets.UTF_8))
                        .append('=').append(URLEncoder.encode(ids.get(rest % ids.size()), StandardCharsets.UTF_8));
                rest /= ids.size();
            }
            uris.add(path + query.toString());
        }
        return uris;
    }

    @Test
    void everyReadRouteDeniesEveryTokenOfAnotherAccount() throws Exception {
        String acc = id("acc");
        String pay = id("pay");
        String ent = id("ent");
        String neighbour = id("acc");
        publish(payment(pay, acc, 1, "SETTLED"));
        // Regra 6: o ledger diz lançado 98950 e disponível 98950 para a conta, com um débito de 1050.
        long ledgerPosted = 98_950;
        long ledgerAvailable = 98_950;
        publish(ledger(acc, 1, ledgerPosted, ledgerAvailable, entry(ent, pay, 1050, "DEBIT")));
        // Outra conta válida, com movimento próprio.
        String neighbourPay = id("pay");
        publish(payment(neighbourPay, neighbour, 1, "SETTLED"));
        publish(ledger(neighbour, 1, 5_000, 5_000, entry(id("ent"), neighbourPay, 1050, "CREDIT")));
        await("eventos semeados projetados").atMost(WAIT).until(Infra::caughtUp);

        String holder = token(acc);
        // Tokens assinados e dentro do prazo, de contas que não são a consultada.
        Map<String, String> others = new LinkedHashMap<>();
        others.put("conta vizinha com movimento", token(neighbour));
        others.put("conta sem movimento", token(id("acc")));
        others.put("conta com a caixa trocada", token(acc.toUpperCase()));
        others.put("conta com prefixo igual", token(acc.substring(0, acc.length() - 1)));
        others.put("conta com o id do pagamento", token(pay));

        List<Route> routes = readRoutes();
        Set<String> readable = new LinkedHashSet<>();
        for (Route route : routes) {
            for (String uri : uris(route, List.of(acc, pay))) {
                HttpResponse<String> mine = get(port, uri, holder);
                boolean holderReads = mine.statusCode() == 200 && mine.body().contains(acc);
                if (holderReads) {
                    readable.add(route.pattern());
                }
                for (Map.Entry<String, String> other : others.entrySet()) {
                    HttpResponse<String> resp = get(port, uri, other.getValue());
                    String where = other.getKey() + " em " + uri + ": " + resp.statusCode() + " " + resp.body();
                    assertNotEquals(200, resp.statusCode(), where);
                    // Corpo de erro pode repetir o caminho pedido; dado da conta, não.
                    assertFalse(resp.body().contains("\"account_id\"") || resp.body().contains("_cents") || resp.body().contains(ent),
                            where);
                    if (holderReads) {
                        assertTrue(resp.statusCode() == 403 || resp.statusCode() == 404, where);
                    }
                }
            }
        }
        // Piso da descoberta: as duas consultas da especificação aparecem e a conta titular lê as duas.
        assertTrue(readable.containsAll(List.of("/v1/payments/{id}", "/v1/accounts/{id}/statement")),
                "rotas lidas pela conta titular: " + readable + "; rotas descobertas: " + routes);

        JsonNode statement = new ObjectMapper().readTree(get(port, "/v1/accounts/" + acc + "/statement", holder).body());
        assertEquals(ledgerPosted, statement.at("/balance/posted_cents").asLong(), statement.toString());
        assertEquals(ledgerAvailable, statement.at("/balance/available_cents").asLong(), statement.toString());
        assertEquals(List.of(ent), statement.at("/entries").findValuesAsText("entry_id"), statement.toString());
    }
}
