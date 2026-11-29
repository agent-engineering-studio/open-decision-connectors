# od-connectors-toolkit

Toolkit condiviso per gli strumenti di fonte del server MCP `od-connectors`: uno strumento per fonte, un parametro `operazione`, schema piatto (nessun `oneOf`/`$ref`), al massimo tre operazioni, errori in italiano e metadati `_meta` (`source`, `libraries`, `accepts_urls`, `temi`).

Gli strumenti si registrano in un `ToolRegistry`, servito dal server MCP pubblico di basso livello. Gli strumenti con
`accepts_urls=True` usano `safe_client()` per ogni richiesta verso un indirizzo scelto da chi chiama: rifiuta gli
indirizzi interni al momento della connessione, anche dopo un redirect.

I risultati portano `source_label`, `source_url` e `measured_at` (`source_fields`). Il tetto predefinito sul corpo di
una risposta è 5 MiB (`MAX_BODY_BYTES`, `CappedClient`, `read_capped`). Il quadro d'insieme è nel README della radice.
