# Strumenti MCP

Un solo server MCP, un strumento per fonte; ogni strumento ha un parametro `operazione`. I metadati `_meta`
dicono fonte, librerie, se accetta indirizzi (`accepts_urls`) e il tema.

| Strumento | Operazioni | Librerie | `accepts_urls` | Tema |
|---|---|---|---|---|
| `cataloghi` | `cerca`, `dettaglio`, `righe` | opendata-ckan, opendata-opendatasoft, opendata-socrata | sì (`portale`) | dati-aperti |
| `statistiche` | `cerca`, `dettaglio`, `dati` | opendata-sdmx | no | popolazione |
| `web` | `cerca`, `leggi` | opendata-web | sì (`url`) | dati-aperti |
| `bdap` | `bilancio` | opendata-bdap | no | finanza-pubblica |
| `centriditalia` | `cerca`, `dettaglio`, `accoglienza` | opendata-centriditalia | no | popolazione |
| `opencoesione` | `cerca`, `dettaglio`, `totali` | opendata-opencoesione | no | investimenti |
| `openpnrr` | `cerca`, `dettaglio` | opendata-openpnrr | no | investimenti |
| `osm` | `cerca`, `dettaglio`, `profilo` | opendata-osm | no | territorio |
| `census` | `indicatori` | opendata-census | no | popolazione |
| `mef` | `redditi` | opendata-mef | no | finanza-pubblica |
| `miur` | `scuole` | opendata-miur | no | servizi |
| `salute` | `farmacie` | opendata-salute | no | servizi |
| `wikidata` | `comune` | opendata-wikidata | no | popolazione |
| `gtfs` | `fermate` | opendata-gtfs | sì (`feed_url`) | mobilita |
| `landscape` | `stato`, `vincolo` | opendata-landscape | no | territorio |
| `pug` | `zonizzazione`, `zona_punto` | opendata-pug, opendata-ckan, opendata-osm | no | territorio |
| `sinsir` | `contaminazione`, `procedimenti` | opendata-sin-sir | no | ambiente |

## cataloghi
`piattaforma` è `ckan`, `opendatasoft` o `socrata`; `portale` (facoltativo) è l'indirizzo del portale, altrimenti
quello predefinito della libreria. `cerca(piattaforma, testo, portale?, limit 1-20)`, `dettaglio(piattaforma, id,
portale?)`, `righe(piattaforma, id, testo?, limit 1-100, portale?)`. Per `righe` su CKAN `id` è l'id della risorsa.

## statistiche
`cerca(testo, limit 1-50, agenzia?)`, `dettaglio(dataflow_id, agenzia?)` (dimensioni e codici ammessi),
`dati(dataflow_id, chiave?, da?, a?, ultimi? 1-20, agenzia?)`; `da` e `a` sono periodi `AAAA`, `AAAA-MM` o
`AAAA-MM-GG`. Il CSV è troncato a 120000 caratteri. `agenzia` è `istat` (predefinita), `eurostat` o `ocse`;
l'indirizzo di ogni agenzia lo sceglie l'operatore (`ISTAT_SDMX_BASE_URL`, `EUROSTAT_SDMX_BASE_URL`,
`OECD_SDMX_BASE_URL`), mai chi chiama. Per l'`ocse` il `dataflow_id` è `<agencyID>,<id>` (per esempio
`OECD.SDD.STES,DSD_STES@DF_CLI`), come lo restituisce `cerca` nel campo `id`; con le altre agenzie la virgola
è rifiutata. Il nome `istat` non esiste più: è `statistiche`.

Note per agenzia, verificate dal vivo: Eurostat serve le strutture solo in SDMX-ML (il server le legge senza
DOCTYPE né entità) e non offre `availableconstraint`, quindi per `eurostat` `dettaglio` dà `dimensioni: null`;
l'elenco dei suoi dataflow pesa circa 7 MB e quello dell'OCSE circa 10 MB, per questo le due letture hanno un
tetto di 16 MiB (tutte le altre restano a 5 MiB) e l'elenco di Eurostat resta in memoria per un'ora. Gli
identificativi di Eurostat sono maiuscoli (`NAMA_10_GDP`) ma accettano anche le minuscole.

## web
`cerca(testo, limit 1-20)` richiede `SEARXNG_BASE_URL` nell'ambiente; `leggi(url)` legge una pagina pubblica.

## bdap
`bilancio(cod_comune, anno? 2000-2100)`: entrate e spese cumulate per titolo (SIOPE); se l'anno non ha dati
scende fino a 3 anni prima.

## centriditalia
Il codice ISTAT sceglie il livello: 6 cifre comune, 3 provincia, 2 regione. `cerca(codice_istat, limit 1-50)`,
`dettaglio(centro_id)` (serie delle rilevazioni), `accoglienza(codice_istat)` (capienza, presenze e costo medio
dall'ultima rilevazione di ogni centro). I CSV si scaricano in un mirror locale (circa 20 MB) in background
all'avvio del server; finché non c'è lo strumento risponde «Dati in preparazione, riprova tra poco.». Se il primo scarico
fallisce risponde invece «Dati non disponibili: la fonte non risponde.» e riprova alla chiamata successiva dopo una
pausa che raddoppia a ogni fallimento (5 minuti, poi 10, fino a un'ora). Un mirror
scaduto (7 giorni) si serve com'è mentre si rinnova, e se il rinnovo fallisce resta quello vecchio. Il file sta in
`CENTRIDITALIA_DB_PATH` (da mettere su un volume).

## opencoesione
`cerca(codice_istat, tema?, limit 1-50)`, `dettaglio(clp)`, `totali(codice_istat)`. Un tema fuori elenco dà
«Tema non riconosciuto da OpenCoesione». Le interrogazioni sulla base locale non sono esposte.

## openpnrr
`cerca(codice_istat, testo?, limit 1-50)` risolve il codice nel territorio OpenPNRR (se non lo trova risponde con
`progetti` vuoto e una `nota`), `dettaglio(progetto_id)`.

## osm
`cerca(testo, limit 1-10)`, `dettaglio(osm_type node|way|relation, osm_id, geometria? falso)` (riassunto: nome, tag, riquadro, centro, area,
numero di vertici; con `geometria` anche la geometria semplificata a 2000 vertici al massimo, da usare per mostrarla e non per calcoli
di intersezione o di area (per l'area c'è `area_m2`): la semplificazione non conserva la topologia, un poligono
minuscolo può ridursi a un anello degenere e oltre 500 anelli i più corti si scartano (`semplificata: true`); la risposta di Overpass
si legge fino a 5 MiB), `profilo(lat, lon, tipo
commerciale|turistico|trasporti, raggio_m 100-5000, predefinito 1500)`: conteggi dei punti d'interesse attorno al punto.

## census
`indicatori(cod_comune, tema casa|istruzione|lavoro|welfare)`: indicatori del censimento 2011 (8milaCensus, ISTAT).

## mef
`redditi(cod_comune, anno? 2000-2100)`: contribuenti, reddito imponibile medio e quota nelle fasce basse e alte
(IRPEF, Dipartimento delle Finanze); senza anno, il più recente pubblicato; se l'anno chiesto non è ancora pubblicato
si scende fino a 5 anni prima (`anno` nel risultato è quello usato). Il CSV decompresso non può superare 100 MiB
(dimensione dichiarata controllata prima di leggere, lettura limitata): oltre, errore in italiano.

## miur
`scuole(cod_comune)`: plessi statali e paritarie per ordine di scuola (anagrafe del Ministero dell'Istruzione).

## salute
`farmacie(cod_comune)`: farmacie attive, in totale e per tipologia (Ministero della Salute). Il portale
dati.salute.gov.it richiede una configurazione TLS vecchia: la libreria abbassa il livello di sicurezza dei cifrari
(`DEFAULT@SECLEVEL=1`) mantenendo però la verifica del certificato e del nome; l'indirizzo è fisso (lo sceglie
l'operatore), quindi il rischio resta limitato a quel solo host.

## wikidata
`comune(cod_comune)`: popolazione, superficie e sito da Wikidata (CC0). Nella query SPARQL entra solo il codice a
6 cifre già validato. `{"trovato": false}` vale solo per «nessun comune con quel codice»; un errore della fonte (rete,
429, 5xx, risposta inattesa) è un errore dello strumento («Wikidata non ha risposto in modo utilizzabile.»).

Per `census`, `mef`, `miur`, `salute` e `wikidata` il codice del comune deve essere di 6 cifre, gli indirizzi sono
fissi (li sceglie l'operatore) e le librerie scaricano con un client proprio, senza il tetto sul corpo delle
risposte (non accettano un client iniettato); il rischio è limitato perché l'indirizzo non lo sceglie chi chiama.

## gtfs
`fermate(feed_url, limit 1-1000, predefinito 200)`: fermate del trasporto pubblico (identificativo, nome,
coordinate) di un feed GTFS; `totale` conta tutte le fermate del feed, `fermate` ne dà al più `limit`. `feed_url` è
un indirizzo http(s) pubblico scelto da chi chiama: il ZIP si scarica con `safe_client` (redirect compresi) e
`CappedClient` (tetto di 20 MiB sul file scaricato). Prima di leggerlo l'archivio si controlla: al massimo 500
voci, 32 MiB decompressi per voce e 256 MiB in totale, nomi con `..`, percorsi assoluti o `\` rifiutati, file
cifrati rifiutati; non si estrae nulla su disco, si legge in streaming solo `stops.txt` (alla radice o in una
sola cartella). Si leggono al più 200 000 righe di `stops.txt` (conta le righe, non solo le fermate valide): un feed
con più righe è rifiutato con un errore in italiano, non troncato. Il parsing gira in un thread a parte, così non
blocca il server. Fermate con coordinate mancanti o fuori intervallo sono scartate.

## landscape
`stato(regione)`: il piano paesaggistico della regione (nome libero, anche «Regione Puglia») è un servizio
interrogabile? Copre Puglia (PPTR) e Sardegna (PPR); `service_url` è l'indirizzo che l'adattatore interroga, `null`
per le altre regioni. `vincolo(lat, lon, cod_comune)`: tutele paesaggistiche vincolanti nel punto; `{"coperto":
false}` vale sia per «regione non coperta» sia per un errore della fonte (la libreria non li distingue: il vincolo
è da verificare).

## pug
`zonizzazione(comune)`: il dataset di zonizzazione (PUG/PRG) del comune sul portale dati.puglia.it, senza le
geometrie, più `numero_zone`; `zona_punto(comune, lat, lon)`: la zona omogenea (`zona`, `null` se il punto è fuori
dalle zone) e l'attributo che la porta (`zone_key`). Dei parametri solo il nome del comune entra nella richiesta,
come valore di `q` nella ricerca CKAN; il portale è fisso. L'indirizzo della risorsa GeoJSON lo scrive il portale
nei metadati: ricerca, scarico e redirect passano da `safe_client` e `CappedClient`. `{"trovato": false}` vale sia
per «non pubblicata» sia per un errore della fonte (comprese le risorse su indirizzi interni, rifiutate da
`safe_client`). Il GeoJSON si legge fino a 20 MiB (i file veri sono di qualche MB); oltre, il risultato è
`{"trovato": false, "motivo": "dataset trovato ma troppo grande per essere letto"}`. All'agente tornano sempre e
solo il riassunto o la zona del punto, mai le geometrie.

## sinsir
`contaminazione(lat, lon, cod_comune)`: il punto ricade in un Sito di Interesse Nazionale e quanti procedimenti di
bonifica ha il comune (`contaminato`, `sin`, `sin_denominazione`, `sir_procedimenti`, `sir_contaminati`, `matrici`);
`{"interrogabile": false}` se la fonte non risponde. `procedimenti(cod_comune)`: `{"totale", "contaminati"}`.

Per `landscape`, `pug` (solo la ricerca sul portale) e `sinsir` gli indirizzi sono fissi (li sceglie l'operatore) e
le librerie scaricano con un client proprio, senza il tetto sul corpo; il rischio è limitato perché l'indirizzo non
lo sceglie chi chiama.

## Difese di rete
Gli strumenti con `accepts_urls` fanno ogni richiesta (redirect compresi) con `safe_client` del toolkit, che rifiuta
le reti interne, e leggono il corpo con `CappedClient`/`read_capped`: oltre 5 MiB (dopo la decompressione) la lettura
si ferma con un errore in italiano. L'unica eccezione è la ricerca di `web`, che parla col SearXNG dell'operatore.

I salti di redirect si seguono a mano e il loro corpo non si legge mai: solo la risposta finale viene letta, col
tetto. Anche `statistiche` legge dal client con tetto; la verifica TLS è accesa e la disattiva solo
l'operatore con `ISTAT_VERIFY_SSL=false`, che vale solo per l'ISTAT (Eurostat e OCSE verificano sempre). La cache su disco dell'elenco dei dataflow sta in
`~/.cache/opendata-sdmx` (si cambia con `SDMX_PERSISTENT_CACHE_DIR`, vuoto per disattivarla).

## Non diventano operazioni
Strumenti dei server di opendata-ai (commit d2f8541, elenco in `tools/old_tool_names.txt`) che il server nuovo non
offre. La tabella con quelli che hanno un sostituto è nel README, sezione «Che cosa cambia per opendata-ai».
Una colonna di motivi: «esplorazione interna» = serviva a opendata-ai per esplorare una fonte, a un agente di una
situation room basta l'operazione `cerca`/`dettaglio`; «resta in opendata-ai» = è compito dell'applicazione, non di una fonte.

- `ckan_status_show`, `ckan_site_read`: controlli di stato del portale; esplorazione interna.
- `ckan_organization_list`, `ckan_organization_show`, `ckan_group_list`, `ckan_group_show`, `ckan_tag_list`: elenchi di organizzazioni, gruppi ed etichette; esplorazione interna.
- `ckan_datastore_search_sql`: SQL libero sul DataStore, non ammesso (superficie d'attacco); si usa `cataloghi` · `righe`.
- `ckan_resource_download`: scarico di una risorsa qualunque; non ammesso, si leggono le righe con `cataloghi` · `righe`.
- `centriditalia_search_sai`, `centriditalia_reference_values`: progetti SAI e valori ammessi dei filtri; esplorazione interna.
- `istat_get_codelist`, `istat_get_concept`, `istat_territorial_codes`: liste di codici e concetti SDMX; `statistiche` · `dettaglio` dà già dimensioni e codici ammessi del dataflow.
- `istat_imprese_comune`: scorciatoia per le imprese di un comune; per ora senza sostituto (si usa `statistiche` · `cerca`/`dati`).
- `istat_cache_stats`: diagnostica della cache; esplorazione interna.
- `opencoesione_search_soggetti`, `opencoesione_funding_capacity`: soggetti attuatori e capacità di spesa; senza sostituto.
- `opencoesione_reference_values`: valori ammessi dei filtri; un tema fuori elenco dà un errore con l'elenco.
- `opencoesione_query_local`: interrogazioni sulla base locale; non esposte (vedi `opencoesione`).
- `openpnrr_search_misure`, `openpnrr_search_scadenze`, `openpnrr_reference_struttura`: misure, scadenze e struttura del PNRR; esplorazione interna.
- `reverse_geocode`, `osm_lookup_comune`, `osm_list_zones`: ricerca inversa e zone riconosciute; esplorazione interna (`osm` · `cerca`/`dettaglio` coprono l'uso corrente).
- `find_nearby_places`, `search_category_in_bbox`, `explore_area`, `find_ev_charging_stations`: ricerche di luoghi attorno a un punto o in un riquadro; `osm` · `profilo` dà i conteggi per tipo, il resto è esplorazione interna.
- `get_route`, `suggest_meeting_point`, `analyze_commute`: percorsi e punti d'incontro; resta in opendata-ai (nessuna fonte di dati aperti).
- `osm_health`: diagnostica del servizio; esplorazione interna.
- `render_geojson_map`, `render_multi_layer_map`, `compose_map_from_resources`: disegno di mappe; resta in opendata-ai.
