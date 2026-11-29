# open-decision-connectors

## Che cos'è

Diciannove librerie Python per interrogare fonti di dati aperti italiane ed europee (ognuna si usa da sola) e un
server MCP con 17 strumenti, uno per fonte, pensato per gli agenti di una situation room. OpenDecision non lo
chiama: lo chiamano le situation room (la prima è opendata-ai).

I rischi naturali (frane, alluvioni, meteo, IdroGEO) non ci sono: andranno con la situation room Limen. Le librerie
`opendata-ispra` e `opendata-meteo` e le quattro librerie di Limen restano nei loro repository.

Le librerie vivono in `connectors/<fonte>/`, importate con la loro storia git; il toolkit condiviso è in
`packages/toolkit`, il server in `server/`. Licenza MIT.

## Gli strumenti

Ogni strumento ha il nome della fonte e un parametro `operazione` (al massimo tre). Il dettaglio dei parametri è
in [`MCP_TOOLS.md`](MCP_TOOLS.md).

| Strumento | Tema | Operazioni | Librerie | `accepts_urls` |
|---|---|---|---|---|
| `cataloghi` | dati-aperti | `cerca`, `dettaglio`, `righe` | opendata-ckan, opendata-opendatasoft, opendata-socrata | sì (`portale`) |
| `web` | dati-aperti | `cerca`, `leggi` | opendata-web | sì (`url`) |
| `statistiche` | popolazione | `cerca`, `dettaglio`, `dati` (con `agenzia`: istat, eurostat, ocse) | opendata-sdmx | no |
| `census` | popolazione | `indicatori` | opendata-census | no |
| `centriditalia` | popolazione | `cerca`, `dettaglio`, `accoglienza` | opendata-centriditalia | no |
| `wikidata` | popolazione | `comune` | opendata-wikidata | no |
| `bdap` | finanza-pubblica | `bilancio` | opendata-bdap | no |
| `mef` | finanza-pubblica | `redditi` | opendata-mef | no |
| `opencoesione` | investimenti | `cerca`, `dettaglio`, `totali` | opendata-opencoesione | no |
| `openpnrr` | investimenti | `cerca`, `dettaglio` | opendata-openpnrr | no |
| `sinsir` | ambiente | `contaminazione`, `procedimenti` | opendata-sin-sir | no |
| `osm` | territorio | `cerca`, `dettaglio`, `profilo` | opendata-osm | no |
| `pug` | territorio | `zonizzazione`, `zona_punto` | opendata-pug, opendata-ckan, opendata-osm | no |
| `landscape` | territorio | `stato`, `vincolo` | opendata-landscape | no |
| `gtfs` | mobilita | `fermate` | opendata-gtfs | sì (`feed_url`) |
| `miur` | servizi | `scuole` | opendata-miur | no |
| `salute` | servizi | `farmacie` | opendata-salute | no |

**Unione fatta:** `cataloghi` = CKAN + OpenDataSoft + Socrata, con il parametro `piattaforma`: le tre fonti
rispondono alla stessa domanda (cerca un dataset, leggilo, leggine le righe) con la stessa forma.

**Considerate e non fatte:**

- `opencoesione` + `openpnrr`: programmi diversi, progetti con campi diversi;
- `landscape` + `pug` + `sinsir`: stessa forma d'ingresso (un punto), ma risposte di natura diversa;
- i dati per comune (`census`, `mef`, `miur`, `salute`, `wikidata`, `bdap`): rispondono a domande diverse; un solo
  strumento avrebbe superato le tre operazioni e confuso la scelta dell'agente.

## Il server

- `POST /mcp`: endpoint MCP (streamable HTTP di mcp 2, senza sessione, risposte JSON).
- `GET /healthz`: `{"status": "ok"}`, senza credenziali; dice solo che il processo è vivo.
- Forma degli strumenti: un parametro `operazione` (enum delle operazioni dello strumento) più l'unione dei
  parametri delle operazioni, tutti facoltativi nello schema pubblicato. Lo schema è piatto, senza `oneOf`/`$ref`,
  per i modelli che non li gestiscono; i parametri sbagliati per l'operazione scelta si rifiutano prima di chiamare la
  fonte, con un messaggio in italiano (risultato MCP con `isError`).
- Forma dei risultati: dove la fonte li dà, `source_label`, `source_url` e `measured_at` (data ISO).
- Metadati nel `_meta` di ogni strumento (`tools/list`): `source`, `libraries`, `accepts_urls`, `temi`.
- Immagine: `ghcr.io/agent-engineering-studio/od-connectors:<versione>` (vedi «Immagine»); `docker compose up --build`
  la costruisce dai sorgenti e il server ascolta sulla porta 8080 della rete interna (nessuna porta pubblicata).
- All'avvio ogni strumento registrato è controllato (metadati, schema, temi); se uno non è conforme il server non
  parte.

I temi (elenco chiuso di 8, esattamente uno per strumento; il controllo è `TEMI_ATTESI` in
`server/src/od_connectors_server/registry.py`):

| Tema | Strumenti |
|---|---|
| `dati-aperti` | `cataloghi`, `web` |
| `popolazione` | `statistiche`, `census`, `centriditalia`, `wikidata` |
| `finanza-pubblica` | `bdap`, `mef` |
| `investimenti` | `opencoesione`, `openpnrr` |
| `ambiente` | `sinsir` |
| `territorio` | `osm`, `pug`, `landscape` |
| `mobilita` | `gtfs` |
| `servizi` | `miur`, `salute` |

**Il server non filtra:** `tools/list` elenca sempre tutti i 17 strumenti. La situation room dichiara i temi per ogni
suo ambito e mostra ai propri agenti solo gli strumenti di quei temi (per opendata-ai l'ambito «dati aperti»
indica `dati-aperti`, `popolazione`, `territorio`).

## Sicurezza

- **Nessuna autenticazione propria.** Il server è pensato per la rete interna della situation room: il compose non
  pubblica nessuna porta (`expose`, mai `ports`) e il servizio sta solo sulla rete `situation-room`.
- **La protezione dal DNS rebinding di MCP è spenta** (`enable_dns_rebinding_protection=False`). Il motivo: quella
  protezione confronta l'intestazione `Host` con un elenco di nomi ammessi, e dentro una rete di container il nome
  cambia (`od-connectors`, un alias, un indirizzo IP) senza che il server lo sappia; il rischio che copre (una pagina
  nel browser di un utente che raggiunge un servizio locale) non esiste su una rete interna senza porta pubblicata.
  Se si espone il server in un altro modo servono **un reverse proxy** che fissi `Host` e autentichi, oppure
  **`OD_CONNECTORS_TOKEN`**.
- **`OD_CONNECTORS_TOKEN`**: se impostato, ogni percorso tranne `/healthz` richiede `Authorization: Bearer <token>`
  (401 altrimenti). Senza token il server lo scrive nel log all'avvio.
- **Strumenti che accettano indirizzi scelti da chi chiama** (`accepts_urls` vero): `cataloghi` (`portale`), `gtfs`
  (`feed_url`), `web` (`url` di `leggi`). Non vanno offerti senza controllo ad agenti che leggono testo non fidato
  (una pagina può suggerire a un agente di chiamare `web` · `leggi` su un indirizzo scelto da un attaccante).
  Difese: ogni richiesta (redirect compresi, seguiti a mano) passa da `safe_client` del toolkit, che rifiuta gli
  indirizzi interni al momento della connessione, e il corpo si legge con `CappedClient`/`read_capped`: oltre 5 MiB
  (dopo la decompressione) la lettura si ferma con un errore. `gtfs` ha in più i suoi tetti (file 20 MiB, 500 voci
  nell'archivio, 256 MiB decompressi, 200 000 righe di `stops.txt`, nessun percorso `..`, nessuna estrazione su
  disco). Gli altri strumenti parlano solo con indirizzi fissi scelti dall'operatore (la ricerca di `web` col SearXNG
  dell'operatore). Le librerie con indirizzi fissi (census, mef, miur, salute, wikidata, bdap, landscape, sin-sir,
  opencoesione, openpnrr, osm) usano il proprio client HTTP, senza il tetto sul corpo: l'indirizzo non lo sceglie chi
  chiama, quindi non c'è un file arbitrario da far scaricare, e le risposte delle fonti pubbliche sono di dimensione nota.
- Il container gira come utente non root, senza capacità aggiuntive; nei log restano solo strumento, operazione,
  esito e tipo dell'eccezione, mai gli argomenti. Il server lo garantisce: dei registri delle librerie (che scrivono indirizzi, query e coordinate)
  conserva solo nome, livello e tipo dell'eccezione, a qualunque livello di log.

## Variabili d'ambiente

Del server:

| Variabile | Predefinito | Significato |
|---|---|---|
| `OD_CONNECTORS_HOST` | `0.0.0.0` | indirizzo di ascolto |
| `OD_CONNECTORS_PORT` | `8080` | porta |
| `OD_CONNECTORS_TOKEN` | vuoto (nessuna credenziale) | token `Bearer` |
| `OD_CONNECTORS_MAX_CONNECTIONS` | `100` (minimo 2) | oltre, il server risponde 503 |
| `OD_CONNECTORS_MEM_LIMIT` | `1g` | solo compose: limite di memoria del container |

Una variabile d'ambiente **vuota** vale come non impostata: all'avvio il server toglie dall'ambiente quelle vuote
prima di caricare le librerie (`od_connectors_server.environment.drop_empty_env`), così `-e CKAN_DEFAULT_BASE_URL=`
non cancella il valore predefinito della libreria. Fa eccezione `SDMX_PERSISTENT_CACHE_DIR`, dove vuoto significa
«cache su disco spenta».

Nel `compose.yaml` passano: `OD_CONNECTORS_TOKEN`, `OD_CONNECTORS_MAX_CONNECTIONS`, `OD_CONNECTORS_MEM_LIMIT`,
`SEARXNG_BASE_URL` (senza non c'è `web` · `cerca`: risponde che non è configurato), e fissati nel compose
`CENTRIDITALIA_DB_PATH=/data/centriditalia.sqlite` e `SDMX_PERSISTENT_CACHE_DIR=/data/sdmx`. Le altre variabili delle
librerie (indirizzi delle fonti, tempi, cache) si passano aggiungendole all'`environment` di un file di override del
compose; senza, valgono i predefiniti della tabella qui sotto.

**Memoria e volumi.** Limite di memoria 1 GiB. Un volume nominato `od-connectors-data` su `/data` tiene il mirror di
centriditalia (circa 20 MB, scaricato in background all'avvio) e la cache SDMX; l'immagine crea `/data` per l'utente
`app` (uid 1000): se al posto del volume nominato si monta una cartella dell'host, deve essere scrivibile da
quell'utente, altrimenti centriditalia risponde «Dati non disponibili».

<details>
<summary>Tutte le variabili lette dalle librerie, con il valore predefinito</summary>

| Variabile | Libreria | Predefinito |
|---|---|---|
| `ASIA_CACHE_MAXSIZE` | sdmx | `256` |
| `ASIA_CACHE_TTL_SECONDS` | sdmx | `86400` |
| `ASIA_FLOW_ID` | sdmx | `183_285` |
| `BDAP_BASE_URL` | bdap | `https://bdap-opendata.rgs.mef.gov.it` |
| `BDAP_CACHE_TTL_SECONDS` | bdap | `86400` |
| `BDAP_HTTP_TIMEOUT` | bdap | `60` |
| `BDAP_USER_AGENT` | bdap | `opendata-ai/1.0 (+territorial-analysis)` |
| `CENTRIDITALIA_BASE_URL` | centriditalia | `https://migrantidb.s3.eu-central-1.amazonaws.com/opendata` |
| `CENTRIDITALIA_DATASET_VERSION` | centriditalia | `v2026` |
| `CENTRIDITALIA_DB_PATH` | centriditalia | `<cartella temporanea>/centriditalia_mirror.sqlite` |
| `CENTRIDITALIA_HTTP_TIMEOUT` | centriditalia | `120` |
| `CENTRIDITALIA_REFRESH_TTL_SECONDS` | centriditalia | `604800` |
| `CENTRIDITALIA_USER_AGENT` | centriditalia | `centriditalia-mcp-server/0.1 (+https://github.com/agent-engineering-studio)` |
| `CKAN_DEFAULT_BASE_URL` | ckan | `https://www.dati.gov.it/opendata` |
| `CKAN_HTTP_TIMEOUT` | ckan | `30` |
| `CKAN_MAX_DOWNLOAD_BYTES` | ckan | `524288` |
| `CKAN_USER_AGENT` | ckan | `ckan-mcp-server/0.1 (+https://github.com/agent-engineering-studio)` |
| `HTTP_TIMEOUT` | osm | `30.0` |
| `EUROSTAT_SDMX_BASE_URL` | sdmx | `https://ec.europa.eu/eurostat/api/dissemination/sdmx/2.1` |
| `ISTAT_CACHE_MAXSIZE` | sdmx | `512` |
| `ISTAT_CACHE_TTL_SECONDS` | sdmx | `3600` |
| `ISTAT_HTTP_TIMEOUT` | sdmx | `60` |
| `ISTAT_SDMX_BASE_URL` | sdmx | `https://esploradati.istat.it/SDMXWS/rest` |
| `ISTAT_USER_AGENT` | sdmx | `istat-mcp-server/0.1 (+https://github.com/agent-engineering-studio)` |
| `ISTAT_VERIFY_SSL` | sdmx | nessuno (vale solo per l'ISTAT; Eurostat e OCSE verificano sempre il TLS) |
| `MAP_ATTRIBUTION` | osm | testo di attribuzione OpenStreetMap |
| `MAP_DEFAULT_ZOOM` | osm | `13` |
| `MAP_MAX_FEATURES_PER_LAYER` | osm | `5000` |
| `MAP_TILE_URL` | osm | `https://tile.openstreetmap.org/{z}/{x}/{y}.png` |
| `MEF_REDDITI_BASE_URL` | mef | `https://www1.finanze.gov.it/finanze3/analisi_stat/v_4_0_0/contenuti` |
| `MEF_REDDITI_CACHE_TTL_SECONDS` | mef | `604800` |
| `MEF_REDDITI_HTTP_TIMEOUT` | mef | `60` |
| `MEF_REDDITI_USER_AGENT` | mef | `opendata-ai/1.0 (+territorial-analysis)` |
| `MIUR_CACHE_TTL_SECONDS` | miur | `604800` |
| `MIUR_HTTP_TIMEOUT` | miur | `90` |
| `MIUR_OPENDATA_BASE_URL` | miur | `https://dati.istruzione.it/opendata/opendata/catalogo/elements1` |
| `MIUR_START_YEAR` | miur | nessuno |
| `MIUR_USER_AGENT` | miur | `opendata-ai/1.0 (+territorial-analysis)` |
| `MIUR_YEARS_BACK` | miur | `4` |
| `MOSAICO_CACHE_MAXSIZE` | sin-sir | `512` |
| `MOSAICO_CACHE_TTL_SECONDS` | sin-sir | `86400` |
| `MOSAICO_FEATURESERVER_URL` | sin-sir | `https://sinacloud.isprambiente.it/arcgisgeo/rest/services/SitiContaminati_UtenteGenerico/FeatureServer` |
| `MOSAICO_HTTP_TIMEOUT` | sin-sir | `30` |
| `MOSAICO_LAYER_PROCEDIMENTO` | sin-sir | `0` |
| `MOSAICO_LAYER_SIN` | sin-sir | `1` |
| `MOSAICO_USER_AGENT` | sin-sir | `opendata-ai/1.0 (+https://github.com/agent-engineering-studio)` |
| `NOMINATIM_URL` | osm | `https://nominatim.openstreetmap.org` |
| `ODS_DEFAULT_BASE_URL` | opendatasoft | `https://public.opendatasoft.com` |
| `ODS_HTTP_TIMEOUT` | opendatasoft | `30` |
| `ODS_USER_AGENT` | opendatasoft | `ods-mcp-server/0.1 (+https://github.com/agent-engineering-studio)` |
| `OPENCOESIONE_BASE_URL` | opencoesione | `https://opencoesione.gov.it/it/api` |
| `OPENCOESIONE_CACHE_MAXSIZE` | opencoesione | `512` |
| `OPENCOESIONE_CACHE_TTL_SECONDS` | opencoesione | `3600` |
| `OPENCOESIONE_HTTP_TIMEOUT` | opencoesione | `60` |
| `OPENCOESIONE_MAX_THROTTLE_WAIT` | opencoesione | `90` |
| `OPENCOESIONE_USER_AGENT` | opencoesione | `opencoesione-mcp-server/0.1 (+https://github.com/agent-engineering-studio)` |
| `OPENPNRR_BASE_URL` | openpnrr | `https://openpnrr.it/api/v1` |
| `OPENPNRR_CACHE_MAXSIZE` | openpnrr | `512` |
| `OPENPNRR_CACHE_TTL_SECONDS` | openpnrr | `3600` |
| `OPENPNRR_HTTP_TIMEOUT` | openpnrr | `60` |
| `OPENPNRR_USER_AGENT` | openpnrr | `openpnrr-mcp-server/0.1 (+https://github.com/agent-engineering-studio)` |
| `OSM_CONTACT_EMAIL` | osm | vuoto |
| `OSM_USER_AGENT` | osm | `opendata-core/0.1 (agent-engineering-studio)` |
| `OSRM_URL` | osm | `https://router.project-osrm.org` |
| `OECD_SDMX_BASE_URL` | sdmx | `https://sdmx.oecd.org/public/rest` |
| `OTTOMILACENSUS_BASE_URL` | census | `https://ottomilacensus.istat.it/fileadmin/download` |
| `OTTOMILACENSUS_CACHE_TTL_SECONDS` | census | `604800` |
| `OTTOMILACENSUS_HTTP_TIMEOUT` | census | `60` |
| `OTTOMILACENSUS_USER_AGENT` | census | `opendata-ai/1.0 (+territorial-analysis)` |
| `OVERPASS_FALLBACK_URLS` | osm | `https://overpass.openstreetmap.fr/api/interpreter,https://overpass.kumi.systems/api/interpreter` |
| `OVERPASS_URL` | osm | `https://overpass-api.de/api/interpreter` |
| `POPRES_CACHE_MAXSIZE` | sdmx | `256` |
| `POPRES_CACHE_TTL_SECONDS` | sdmx | `86400` |
| `POPRES_FLOW_ID` | sdmx | `22_289_DF_DCIS_POPRES1_1` |
| `POPRES_SEX_TOTAL` | sdmx | `9` |
| `POPRES_STATCIV_TOTAL` | sdmx | `99` |
| `POPRES_TIPO_DATO` | sdmx | `JAN` |
| `POPRES_YEARS_BACK` | sdmx | `4` |
| `PPR_CACHE_MAXSIZE` | landscape | `512` |
| `PPR_CACHE_TTL_SECONDS` | landscape | `86400` |
| `PPR_SARDEGNA_HTTP_TIMEOUT` | landscape | `30` |
| `PPR_SARDEGNA_WFS_URL` | landscape | `https://webgis.regione.sardegna.it/geoserver/ows` |
| `PPR_USER_AGENT` | landscape | `opendata-ai/1.0 (+https://github.com/agent-engineering-studio)` |
| `PPTR_CACHE_MAXSIZE` | landscape | `512` |
| `PPTR_CACHE_TTL_SECONDS` | landscape | `86400` |
| `PPTR_HTTP_TIMEOUT` | landscape | `30` |
| `PPTR_PUGLIA_IDENTIFY_URL` | landscape | `https://webapps.sit.puglia.it/arcgis/rest/services/Operationals/PPTR_APPROVATO/MapServer/identify` |
| `PPTR_USER_AGENT` | landscape | `opendata-ai/1.0 (+https://github.com/agent-engineering-studio)` |
| `SALUTE_CACHE_TTL_SECONDS` | salute | `604800` |
| `SALUTE_DOWNLOAD_HOST` | salute | `https://www.dati.salute.gov.it` |
| `SALUTE_FARMACIE_DATASET_URL` | salute | `https://www.dati.salute.gov.it/it/dataset/farmacie/` |
| `SALUTE_HTTP_TIMEOUT` | salute | `90` |
| `SALUTE_USER_AGENT` | salute | `opendata-ai/1.0 (+territorial-analysis)` |
| `SDMX_CIRCUIT_COOLDOWN_SECONDS` | sdmx | `600` |
| `SDMX_CIRCUIT_THRESHOLD` | sdmx | `2` |
| `SDMX_PERSISTENT_CACHE_DIR` | sdmx | `~/.cache/opendata-sdmx` (nell'immagine `/data/sdmx`) |
| `SDMX_PERSISTENT_CACHE_TTL_SECONDS` | sdmx | `86400` |
| `SEARXNG_BASE_URL` | web | `http://localhost:8080` |
| `SOCRATA_DEFAULT_BASE_URL` | socrata | `https://opendata.socrata.com` |
| `SOCRATA_HTTP_TIMEOUT` | socrata | `30` |
| `SOCRATA_USER_AGENT` | socrata | `socrata-mcp-server/0.1 (+https://github.com/agent-engineering-studio)` |
| `TURISMO_CACHE_MAXSIZE` | sdmx | `256` |
| `TURISMO_CACHE_TTL_SECONDS` | sdmx | `86400` |
| `TURISMO_FLOW_ID` | sdmx | `122_54` |
| `WEB_HTTP_TIMEOUT` | web | `30` |
| `WEB_MAX_FETCH_BYTES` | web | `524288` |
| `WEB_SEARCH_MAX_RESULTS` | web | `8` |
| `WEB_SEARCH_PROVIDER` | web | `searxng` |
| `WEB_USER_AGENT` | web | `web-mcp/0.1 (+https://github.com/agent-engineering-studio)` |
| `WIKIDATA_SPARQL_URL` | wikidata | `https://query.wikidata.org/sparql` |
| `WIKIDATA_TIMEOUT` | wikidata | `20` |
| `XDG_CACHE_HOME` | sdmx | nessuno |

</details>

## Che cosa cambia per opendata-ai

Il «pezzo 4» del lavoro: opendata-ai smette di avviare dieci server MCP e ne chiama uno.

- **Un solo indirizzo**, `http://od-connectors:8080/mcp` (variabile proposta `OD_CONNECTORS_MCP_URL`), al posto di
  `CKAN_MCP_URL`, `ODS_MCP_URL`, `SOCRATA_MCP_URL`, `ISTAT_MCP_URL`, `OPENCOESIONE_MCP_URL`, `OSM_MCP_URL`,
  `WEB_MCP_URL`. `ISPRA_MCP_URL` non ha un sostituto.
- **Trasporto**: streamable HTTP di mcp 2, senza sessione, risposte JSON; client `mcp>=2.3,<3`, anche
  `opendata_backend/osm_map.py::_mcp_call`. Con il token, l'intestazione `Authorization: Bearer ...`.
- **Il filtro per temi** lo fa opendata-ai leggendo `_meta["temi"]` da `tools/list`.
- **Variabili delle fonti**: `SEARXNG_BASE_URL` e gli indirizzi Overpass passano dai vecchi container a
  `od-connectors`. `OPENCOESIONE_DB_URL` (base locale di `opencoesione_query_local`) non passa: lo strumento non è
  esposto e nessun codice di questo repository la legge. Il backend importa le librerie da questo repository, tranne
  `opendata-ispra` e `opendata-meteo`, che restano nei loro repository.
- **Dove il backend chiama questi strumenti per nome** (commit d2f8541 di opendata-ai, `git grep` sui nomi dei 70
  strumenti in `opendata-backend`):
  - `config.py`: i prompt degli agenti nominano `ckan_package_search`, `ckan_resource_download`, `ods_*`, `socrata_*`,
    `istat_*` (anche `istat_get_structure`, `istat_get_codelist`, `istat_territorial_codes`, `istat_imprese_comune`),
    `opencoesione_*` (anche `_resolve_territorio`, `_funding_capacity`, `_query_local`), `geocode_address`,
    `find_nearby_places`, `explore_area`, `get_route`, `osm_commercial_profile`, `osm_tourism_profile`,
    `osm_transport_profile`, `web_search`, `web_fetch`, `ispra_risk_indicators`;
  - `orchestrator/synth.py`: `ckan_package_search`, `ckan_package_show`, `ckan_resource_download`, `istat_get_data`,
    `opencoesione_query_local`, `opencoesione_resolve_territorio`, `osm_list_zones`, `web_search`, `web_fetch`;
  - `orchestrator/parsing.py`: `istat_get_data`; `orchestrator/programma.py`: `osm_commercial_profile`;
  - `osm_map.py`: `compose_map_from_resources`;
  - test del backend: `tests/test_config.py` (`find_nearby_places`, `ispra_risk_indicators`, `ods_search_datasets`,
    `opencoesione_funding_capacity`, `opencoesione_resolve_territorio`, `socrata_search_datasets`) e
    `tests/test_synth_merge.py` (`osm_get_zone`, `web_search`): vanno aggiornati con il resto;
  - `bdap_bilancio_comune` non compare nel backend a quel commit (solo nel suo server).

  Con la tabella qui sotto quelle chiamate passano allo strumento nuovo; per gli strumenti senza sostituto i prompt di
  `config.py` e `synth.py` vanno riscritti.
- **Meteo**: nessuno dei server di opendata-ai offriva previsioni meteo come strumento, ma il backend importa
  `opendata_meteo.forecast` (`usecases/pugliatrip.py`): nessuna sostituzione: i rischi naturali andranno con la situation room Limen.
  Fino ad allora `opendata-meteo` resta una dipendenza del backend.
- **`ispra_risk_indicators`** non ha sostituto: opendata-ai smette di mostrare il rischio idrogeologico per comune.
  **`compose_map_from_resources`** (e gli altri strumenti di mappa) non ha un sostituto: la mappa resta compito di
  opendata-ai.

Vecchio strumento → strumento nuovo e operazione (i parametri cambiano nome: la tabella li dà). L'elenco dei nomi
vecchi è `tools/old_tool_names.txt`; quelli senza una riga qui sotto stanno in `MCP_TOOLS.md`, sezione «Non diventano
operazioni», con il motivo.

| Vecchio | Nuovo |
|---|---|
| `bdap_bilancio_comune(cod_comune, anno)` | `bdap` · `bilancio(cod_comune, anno)` |
| `ckan_package_search(q, rows, base_url)` | `cataloghi` · `cerca(piattaforma="ckan", testo=q, limit=rows, portale=base_url)` |
| `ckan_package_show(id, base_url)` | `cataloghi` · `dettaglio(piattaforma="ckan", id, portale)` |
| `ckan_datastore_search(resource_id, q, limit, base_url)` | `cataloghi` · `righe(piattaforma="ckan", id=resource_id, testo=q, limit, portale)` |
| `ods_search_datasets(q, limit, base_url)` | `cataloghi` · `cerca(piattaforma="opendatasoft", …)` |
| `ods_dataset_show(dataset_id, base_url)` | `cataloghi` · `dettaglio(piattaforma="opendatasoft", id=dataset_id, …)` |
| `ods_dataset_records(dataset_id, where, limit, base_url)` | `cataloghi` · `righe(piattaforma="opendatasoft", id=dataset_id, testo, limit, …)`; un `where` ODSQL libero non è più ammesso |
| `socrata_search_datasets`, `socrata_dataset_show`, `socrata_dataset_records` | `cataloghi` · `cerca` / `dettaglio` / `righe` con `piattaforma="socrata"` |
| `istat_list_dataflows(query, limit)` | `statistiche` · `cerca(testo=query, limit, agenzia?)` |
| `istat_get_dataflow(agency, flow_id)`, `istat_get_structure`, `istat_get_constraints(dataflow_id)` | `statistiche` · `dettaglio(dataflow_id, agenzia?)` (dimensioni e codici ammessi) |
| `istat_get_data(dataflow_id, key, start_period, end_period, last_n)` | `statistiche` · `dati(dataflow_id, chiave, da, a, ultimi, agenzia?)` |
| gli stessi con `agency="ESTAT"`, o l'istanza Eurostat | `statistiche` con `agenzia="eurostat"` |
| gli stessi sull'istanza OCSE | `statistiche` con `agenzia="ocse"`: il `dataflow_id` è `<agencyID>,<id>`, come lo restituisce `cerca` |
| `ispra_risk_indicators(cod_comune)` | nessuna sostituzione: i rischi naturali andranno con la situation room Limen |
| `centriditalia_search_centri(…codice…)`, `centriditalia_get_centro`, `centriditalia_territorio_aggregate` | `centriditalia` · `cerca(codice_istat)` / `dettaglio(centro_id)` / `accoglienza(codice_istat)` |
| `opencoesione_search_projects`, `opencoesione_get_project`, `opencoesione_territorial_aggregates` | `opencoesione` · `cerca(codice_istat, tema)` / `dettaglio(clp)` / `totali(codice_istat)` |
| `opencoesione_resolve_territorio` | `opencoesione` · `cerca(codice_istat, tema)`: il codice ISTAT sostituisce la risoluzione del territorio |
| `openpnrr_search_progetti` (con `openpnrr_resolve_territorio`), `openpnrr_get_progetto` | `openpnrr` · `cerca(codice_istat, testo)` / `dettaglio(progetto_id)` |
| `geocode_address(address, limit)` | `osm` · `cerca(testo=address, limit)` |
| `osm_get_zone(osm_type, osm_id)` | `osm` · `dettaglio(osm_type, osm_id)` |
| `osm_commercial_profile` / `osm_tourism_profile` / `osm_transport_profile` (`lat`, `lon`, `radius_m`) | `osm` · `profilo(lat, lon, tipo="commerciale"/"turistico"/"trasporti", raggio_m)`; il riquadro (`south`…`east`) non è più ammesso |
| `web_search(query, max_results)`, `web_fetch(url)` | `web` · `cerca(testo, limit)` / `leggi(url)` |
| tutti gli altri strumenti dei 10 server | nessuno: esplorazione interna di opendata-ai (elenco in `MCP_TOOLS.md`) |

## Sviluppo

```
uv sync --all-packages --all-extras --all-groups
make test          # i test di ogni progetto del workspace e di tools/
make test-offline  # gli stessi, con la rete esterna bloccata (pytest-socket)
make lint
docker compose up --build  # dai sorgenti locali; richiede la rete «situation-room» (vedi sotto)
```

**La rete.** `compose.yaml` si aggancia a una rete esterna `situation-room`, che possiede il compose della
situation room. Per usare il server da solo, una volta: `docker network create situation-room`.

Nessun test deve uscire in rete: le librerie usano mock e fixture, e il CI esegue anche `make test-offline`.
Il CI (`.github/workflows/ci.yml`) fa lint, test su Python 3.11 e 3.13, test con la rete bloccata e la costruzione
dell'immagine con un controllo di `/healthz`; non pubblica né spinge nulla (l'immagine la pubblica solo
`image.yml`, vedi «Immagine»).

## Immagine

L'immagine è `ghcr.io/agent-engineering-studio/od-connectors:<versione>` (e `:sha-<sha corto>`; non esiste `latest`),
costruita dal `Dockerfile` della radice. Il workflow `.github/workflows/image.yml` la costruisce e la spinge **solo**
con un tag Git `od-connectors-v<versione>`, dove `<versione>` è la `version` di `server/pyproject.toml`: mai da un ramo
né da una pull request. Un avvio manuale è ammesso solo sul tag stesso (`gh workflow run image.yml --ref
od-connectors-v<versione>`: su un ramo il lavoro viene saltato), così workflow, codice, etichetta `sha-` e provenienza
sono quelli del tag. Un lavoro a sola lettura, senza cache, controlla che il tag corrisponda alla versione ed esegue
`make test-offline`; solo dopo parte la pubblicazione (l'unica con permessi di scrittura), che avvia l'immagine spinta,
per digest, e controlla `/healthz`. I tag `od-connectors-v*` sono già protetti dalla regola dei tag `*-v*` del
repository (crearli è riservato a chi ha il permesso).
`release.yml` (PyPI) ignora questi tag, e `tools/release_target.py` li rifiuta.

Per pubblicare, chi ha il permesso: aggiornare `version` in `server/pyproject.toml` (e il riferimento in
`compose.yaml`), poi

```
git tag od-connectors-v<versione> && git push origin od-connectors-v<versione>
```

Non è mai stato fatto: nessuna immagine è stata pubblicata. La prima volta il pacchetto GHCR va reso pubblico a mano
(le impostazioni del pacchetto non si cambiano dal workflow).

Provenienza (attestazione firmata, più provenienza e SBOM di BuildKit):

```
gh attestation verify oci://ghcr.io/agent-engineering-studio/od-connectors:<versione> -R agent-engineering-studio/open-decision-connectors
```

`compose.yaml` usa `${OD_CONNECTORS_IMAGE:-ghcr.io/agent-engineering-studio/od-connectors:0.1.0}` con `pull_policy:
missing`: `docker compose up --build` la costruisce dai sorgenti per lo sviluppo locale, `docker compose pull` scarica
quella pubblicata, e un semplice `docker compose up` usa l'immagine già presente.

## Storia e licenze

- Le 19 librerie hanno la loro storia (`git log --follow connectors/<cartella>/…`), importata con `git filter-repo`
  dai repository d'origine allo SHA fissato in `tools/sources.tsv`. `tools/verify_history.sh` lo verifica per ognuna:
  numero di commit, primo commit del README e, soprattutto, che l'albero di `connectors/<cartella>` alla fusione
  di import sia identico all'albero d'origine allo SHA fissato. Gli alberi d'origine li prende clonando da GitHub
  (`agent-engineering-studio/<repo>`, ramo `main`, controllando lo SHA fissato), quindi gira anche su un clone fresco
  di questo repository (con la storia completa); con `SOURCES_DIR=<cartella dei cloni locali>` lavora senza rete.
  Controlla anche, con `git ls-remote`, che ogni repository d'origine abbia ancora `main` allo SHA fissato e nessun altro
  ramo o tag, e che `tools/sources.tsv` abbia 19 righe: è il controllo da superare prima di cancellarli. Funziona solo
  finché i 19 repository esistono (poi la modalità GitHub dà sempre KO) o con `SOURCES_DIR` su copie locali.
- Il codice dei 10 server di opendata-ai (ora strumenti delle librerie) è senza storia, dopo un controllo dei segreti.
- Il codice è MIT. I dati che gli strumenti restituiscono restano sotto la licenza di ciascuna fonte: per esempio
  OpenStreetMap è ODbL (con l'attribuzione «© OpenStreetMap contributors»), ISTAT e Centri d'Italia sono CC BY 4.0,
  Wikidata è CC0, i portali hanno le loro (IODL, CC BY). Chi riusa i dati rispetta quelle licenze.
- Rilascio: per tag `<distribuzione>-v<versione>` (per esempio `opendata-ckan-v0.1.0`); il tag deve corrispondere
  alla versione del `pyproject.toml` (`python tools/release_target.py <tag>`). `.github/workflows/release.yml` pubblica
  su PyPI con la pubblicazione fidata (ambiente `pypi`). Non è mai stato eseguito: nessun tag esiste.
- Le PR entrano solo con commit di merge, per non perdere la storia importata.
