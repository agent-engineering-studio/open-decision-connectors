# Strumenti MCP

Un solo server MCP, un strumento per fonte; ogni strumento ha un parametro `operazione`. I metadati `_meta`
dicono fonte, librerie, se accetta indirizzi (`accepts_urls`) e il tema.

| Strumento | Operazioni | Librerie | `accepts_urls` | Tema |
|---|---|---|---|---|
| `cataloghi` | `cerca`, `dettaglio`, `righe` | opendata-ckan, opendata-opendatasoft, opendata-socrata | sì (`portale`) | dati-aperti |
| `istat` | `cerca`, `dettaglio`, `dati` | opendata-sdmx | no | popolazione |
| `web` | `cerca`, `leggi` | opendata-web | sì (`url`) | dati-aperti |
| `bdap` | `bilancio` | opendata-bdap | no | finanza-pubblica |
| `centriditalia` | `cerca`, `dettaglio`, `accoglienza` | opendata-centriditalia | no | popolazione |
| `opencoesione` | `cerca`, `dettaglio`, `totali` | opendata-opencoesione | no | investimenti |
| `openpnrr` | `cerca`, `dettaglio` | opendata-openpnrr | no | investimenti |
| `osm` | `cerca`, `dettaglio`, `profilo` | opendata-osm | no | territorio |

## cataloghi
`piattaforma` è `ckan`, `opendatasoft` o `socrata`; `portale` (facoltativo) è l'indirizzo del portale, altrimenti
quello predefinito della libreria. `cerca(piattaforma, testo, portale?, limit 1-20)`, `dettaglio(piattaforma, id,
portale?)`, `righe(piattaforma, id, testo?, limit 1-100, portale?)`. Per `righe` su CKAN `id` è l'id della risorsa.

## istat
`cerca(testo, limit 1-50)`, `dettaglio(dataflow_id)` (dimensioni e codici ammessi), `dati(dataflow_id, chiave?, da?,
a?, ultimi? 1-20)`; `da` e `a` sono periodi `AAAA`, `AAAA-MM` o `AAAA-MM-GG`. Il CSV è troncato a 120000 caratteri.

## web
`cerca(testo, limit 1-20)` richiede `SEARXNG_BASE_URL` nell'ambiente; `leggi(url)` legge una pagina pubblica.

## bdap
`bilancio(cod_comune, anno? 2000-2100)`: entrate e spese cumulate per titolo (SIOPE); se l'anno non ha dati
scende fino a 3 anni prima.

## centriditalia
Il codice ISTAT sceglie il livello: 6 cifre comune, 3 provincia, 2 regione. `cerca(codice_istat, limit 1-50)`,
`dettaglio(centro_id)` (serie delle rilevazioni), `accoglienza(codice_istat)` (capienza, presenze e costo medio
dall'ultima rilevazione di ogni centro). Il primo uso scarica i CSV in un mirror locale.

## opencoesione
`cerca(codice_istat, tema?, limit 1-50)`, `dettaglio(clp)`, `totali(codice_istat)`. Un tema fuori elenco dà
«Tema non riconosciuto da OpenCoesione». Le interrogazioni sulla base locale non sono esposte.

## openpnrr
`cerca(codice_istat, testo?, limit 1-50)` risolve il codice nel territorio OpenPNRR (se non lo trova risponde con
`progetti` vuoto e una `nota`), `dettaglio(progetto_id)`.

## osm
`cerca(testo, limit 1-10)`, `dettaglio(osm_type node|way|relation, osm_id)`, `profilo(lat, lon, tipo
commerciale|turistico|trasporti, raggio_m 100-5000, predefinito 1500)`: conteggi dei punti d'interesse attorno al punto.

## Difese di rete
Gli strumenti con `accepts_urls` fanno ogni richiesta (redirect compresi) con `safe_client` del toolkit, che rifiuta
le reti interne, e leggono il corpo con `CappedClient`/`read_capped`: oltre 5 MiB (dopo la decompressione) la lettura
si ferma con un errore in italiano. L'unica eccezione è la ricerca di `web`, che parla col SearXNG dell'operatore.

I salti di redirect si seguono a mano e il loro corpo non si legge mai: solo la risposta finale viene letta, col
tetto. Anche `istat` legge dal client con tetto; la verifica TLS dell'ISTAT è accesa e la disattiva solo
l'operatore con `ISTAT_VERIFY_SSL=false`. La cache su disco dell'elenco dei dataflow sta in
`~/.cache/opendata-sdmx` (si cambia con `SDMX_PERSISTENT_CACHE_DIR`, vuoto per disattivarla).
