# od-connectors-server

Un solo server MCP (`od-connectors`) che espone tutte le fonti di dati aperti: uno strumento per fonte, ognuno con
i metadati `source`, `libraries`, `accepts_urls`, `temi`. Il server non filtra: `tools/list` elenca sempre tutti
gli strumenti registrati.

- `POST /mcp`: endpoint MCP (streamable HTTP, senza sessione).
- `GET /healthz`: `{"status": "ok"}`, senza credenziali. Dice solo che il processo è vivo.
- All'avvio ogni strumento registrato è controllato (metadati, schema a operazioni, temi); se uno non è
  conforme il server non parte e il comando esce con un codice diverso da zero.

## Impostazioni

| Variabile | Predefinito | Significato |
| --- | --- | --- |
| `OD_CONNECTORS_HOST` | `0.0.0.0` | indirizzo di ascolto |
| `OD_CONNECTORS_PORT` | `8080` | porta |
| `OD_CONNECTORS_TOKEN` | vuoto | se impostato, ogni percorso tranne `/healthz` richiede `Authorization: Bearer <token>` |

Senza token il server non chiede alcuna credenziale (lo scrive nel log all'avvio): va eseguito solo su una rete
interna.

## Avvio

```
uv run od-connectors
```
