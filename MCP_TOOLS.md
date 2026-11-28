# Strumenti MCP

Un solo server MCP, un strumento per fonte; ogni strumento ha un parametro `operazione`. I metadati `_meta`
dicono fonte, librerie, se accetta indirizzi (`accepts_urls`) e il tema.

| Strumento | Operazioni | Librerie | `accepts_urls` | Tema |
|---|---|---|---|---|
| `cataloghi` | `cerca`, `dettaglio`, `righe` | opendata-ckan, opendata-opendatasoft, opendata-socrata | sì (`portale`) | dati-aperti |
| `istat` | `cerca`, `dettaglio`, `dati` | opendata-sdmx | no | popolazione |
| `web` | `cerca`, `leggi` | opendata-web | sì (`url`) | dati-aperti |

## cataloghi
`piattaforma` è `ckan`, `opendatasoft` o `socrata`; `portale` (facoltativo) è l'indirizzo del portale, altrimenti
quello predefinito della libreria. `cerca(piattaforma, testo, portale?, limit 1-20)`, `dettaglio(piattaforma, id,
portale?)`, `righe(piattaforma, id, testo?, limit 1-100, portale?)`. Per `righe` su CKAN `id` è l'id della risorsa.

## istat
`cerca(testo, limit 1-50)`, `dettaglio(dataflow_id)` (dimensioni e codici ammessi), `dati(dataflow_id, chiave?, da?,
a?, ultimi? 1-20)`; `da` e `a` sono periodi `AAAA`, `AAAA-MM` o `AAAA-MM-GG`. Il CSV è troncato a 120000 caratteri.

## web
`cerca(testo, limit 1-20)` richiede `SEARXNG_BASE_URL` nell'ambiente; `leggi(url)` legge una pagina pubblica.

## Difese di rete
Gli strumenti con `accepts_urls` fanno ogni richiesta (redirect compresi) con `safe_client` del toolkit, che rifiuta
le reti interne, e leggono il corpo con `CappedClient`/`read_capped`: oltre 5 MiB (dopo la decompressione) la lettura
si ferma con un errore in italiano. L'unica eccezione è la ricerca di `web`, che parla col SearXNG dell'operatore.
