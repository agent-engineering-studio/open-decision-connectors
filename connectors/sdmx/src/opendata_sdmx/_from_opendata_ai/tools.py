"""ISTAT SDMX tool implementations registered on the FastMCP server.

All tools accept an optional `base_url` so the same server can target any
SDMX-compatible provider; when omitted, `ISTAT_SDMX_BASE_URL` is used.
"""

from __future__ import annotations

import json
from typing import Any

from mcp.server.fastmcp import FastMCP

from opendata_sdmx import SdmxClient, data_path, df_ref, fetch_imprese_comune

# The ASIA commerce connector lives in opendata_sdmx.asia so both this MCP
# tool AND the backend orchestrator (which injects the evidence deterministically)
# can call it. Re-exported here for the istat-mcp tests.
from opendata_sdmx.asia import _parse_asia_csv  # noqa: F401  (re-exported for tests)

# Max CSV characters returned by istat_get_data. A full SDMX cube can be tens of
# MB; returning it whole overflows LLM context windows. ~120 KB ≈ 30k tokens.
_MAX_CSV_CHARS = 120_000

# Max serialized size of any metadata JSON payload (structure/codelist/concept/
# constraints/dataflow). Codelists like CL_ITTER107 (every Italian municipality,
# bilingual labels) are several MB and have caused 400 "prompt too long" errors.
# FastMCP echoes the result in BOTH `content` and `structuredContent`, so the
# payload is effectively doubled in the prompt — keep this conservative (~80 KB
# preview → ~40k tokens per call, leaving room for several calls per turn).
_MAX_PAYLOAD_CHARS = 80_000

def _cap_payload(payload: Any, hint: str) -> Any:
    """Return `payload` unchanged unless its JSON serialization exceeds the
    budget, in which case return a truncated preview plus a hint telling the
    model how to narrow the request. Keeps the LLM prompt within context limits.
    """
    try:
        serialized = json.dumps(payload, ensure_ascii=False)
    except (TypeError, ValueError):
        return payload
    if len(serialized) <= _MAX_PAYLOAD_CHARS:
        return payload
    return {
        "truncated": True,
        "full_size_chars": len(serialized),
        "note": (
            f"Payload troppo grande ({len(serialized)} caratteri) per il contesto LLM. {hint}"
        ),
        "preview": serialized[:_MAX_PAYLOAD_CHARS],
    }


# ──────────────────────────── extract helpers ───────────────────────────

def _extract_dataflows(payload: dict[str, Any]) -> list[dict[str, Any]]:
    """Pull the dataflow list out of an SDMX-JSON structure response."""
    structures = payload.get("data", payload).get("dataflows") or []
    out: list[dict[str, Any]] = []
    for df in structures:
        names = df.get("names") or {}
        name = names.get("it") or names.get("en") or df.get("name")
        out.append(
            {
                "id": df.get("id"),
                "agency": df.get("agencyID"),
                "version": df.get("version"),
                "name": name,
                "name_en": names.get("en"),
                "name_it": names.get("it"),
                "structure_ref": df.get("structure"),
                "annotations": df.get("annotations"),
            }
        )
    return out


def _filter_by_query(items: list[dict[str, Any]], query: str | None) -> list[dict[str, Any]]:
    if not query:
        return items
    q = query.lower()
    keep: list[dict[str, Any]] = []
    for it in items:
        hay = " ".join(
            str(v or "")
            for v in (it.get("id"), it.get("name"), it.get("name_en"), it.get("name_it"))
        ).lower()
        if q in hay:
            keep.append(it)
    return keep


# ──────────────────────────── territorial hierarchy ──────────────────────
#
# Static top-level entries for the ISTAT ITTER107 codelist. For the full tree
# the agent should call istat_get_codelist("IT1", "CL_ITTER107").


_TERRITORIAL_ROOT = [
    {"code": "IT", "label": "Italia", "level": "country"},
    {"code": "ITC", "label": "Nord-ovest", "level": "nuts1"},
    {"code": "ITH", "label": "Nord-est", "level": "nuts1"},
    {"code": "ITI", "label": "Centro", "level": "nuts1"},
    {"code": "ITF", "label": "Sud", "level": "nuts1"},
    {"code": "ITG", "label": "Isole", "level": "nuts1"},
]


# ──────────────────────────── registration ───────────────────────────────


def register_tools(mcp: FastMCP) -> None:
    """Register all ISTAT SDMX tools on the given FastMCP instance."""

    @mcp.tool()
    async def istat_list_dataflows(
        query: str | None = None,
        limit: int = 50,
        agency: str = "IT1",
        base_url: str | None = None,
    ) -> dict[str, Any]:
        """List dataflows (datasets) for an SDMX 2.1 agency, optionally filtered by keyword.

        Despite the legacy name, this tool works against any SDMX 2.1 endpoint —
        pass the right `agency` + `base_url` combination:
          - ISTAT:    agency="IT1",   base_url default (esploradati.istat.it)
          - Eurostat: agency="ESTAT", base_url="https://ec.europa.eu/eurostat/api/dissemination/sdmx/2.1"
          - OECD:     agency="all",   base_url="https://sdmx.oecd.org/public/rest"

        The full catalogue is cached — subsequent calls with different queries
        are served from memory.

        Args:
            query: Case-insensitive substring matched against id / name (it+en).
            limit: Max dataflows to return.
            agency: SDMX agency id ("IT1", "ESTAT", "OECD", "all", …). Default "IT1".
            base_url: Root URL of an SDMX 2.1 endpoint. Defaults to ISTAT_SDMX_BASE_URL.
        """
        # ISTAT (and most SDMX 2.1 endpoints) accept the short agency-only form
        # `dataflow/{agency}` to list every dataflow by that agency. The longer
        # `dataflow/{agency}/all/latest` triggers HTTP 406 on esploradati.istat.it,
        # so we use the short form. agency="all" lists across all agencies (OECD).
        path = f"dataflow/{agency}"
        async with SdmxClient(base_url=base_url) as c:
            payload = await c.get_json(path)
        items = _extract_dataflows(payload)
        items = _filter_by_query(items, query)
        return {
            "total_in_catalogue": len(_extract_dataflows(payload)),
            "matched": len(items),
            "results": items[: max(1, limit)],
        }

    @mcp.tool()
    async def istat_get_dataflow(
        agency: str,
        flow_id: str,
        version: str = "latest",
        base_url: str | None = None,
    ) -> dict[str, Any]:
        """Retrieve detailed metadata for a single dataflow, with all references resolved.

        Args:
            agency: Agency id (e.g. `IT1` for ISTAT).
            flow_id: Dataflow id (e.g. `101_12`).
            version: Dataflow version (`latest` works on recent ISTAT snapshots).
            base_url: SDMX endpoint root.
        """
        path = f"dataflow/{df_ref(agency, flow_id, version)}"
        async with SdmxClient(base_url=base_url) as c:
            payload = await c.get_json(path, params={"references": "all"})
        return _cap_payload(
            payload,
            "Richiedi solo ciò che serve: usa istat_get_structure per la DSD o "
            "istat_get_data per le osservazioni.",
        )

    @mcp.tool()
    async def istat_get_structure(
        agency: str,
        structure_id: str,
        version: str = "latest",
        base_url: str | None = None,
    ) -> dict[str, Any]:
        """Retrieve a Data Structure Definition (dimensions, attributes, codelists).

        Args:
            agency: Agency id (usually `IT1`).
            structure_id: DSD id (e.g. `DCIS_POPRES1`).
            version: DSD version (`latest` or explicit e.g. `1.0`).
            base_url: SDMX endpoint root.
        """
        path = f"datastructure/{df_ref(agency, structure_id, version)}"
        async with SdmxClient(base_url=base_url) as c:
            payload = await c.get_json(path, params={"references": "children"})
        return _cap_payload(
            payload,
            "La DSD include le codelist referenziate (es. CL_ITTER107 è enorme). "
            "Per i codici di una dimensione usa istat_get_codelist sul singolo "
            "codelist_id, o istat_get_constraints per i soli valori disponibili.",
        )

    @mcp.tool()
    async def istat_get_constraints(
        dataflow_id: str,
        base_url: str | None = None,
    ) -> dict[str, Any]:
        """List the values actually available for each dimension of a dataflow.

        Wraps `/availableconstraint/{dataflowId}/all/all?mode=available`.

        Args:
            dataflow_id: Dataflow id (e.g. `101_12`).
            base_url: SDMX endpoint root.
        """
        path = f"availableconstraint/{dataflow_id}/all/all"
        async with SdmxClient(base_url=base_url) as c:
            payload = await c.get_json(path, params={"mode": "available"})
        return _cap_payload(
            payload,
            "Troppi valori disponibili. Restringi la query a una sola dimensione "
            "o usa istat_get_data con un key specifico.",
        )

    @mcp.tool()
    async def istat_get_codelist(
        agency: str,
        codelist_id: str,
        version: str = "latest",
        base_url: str | None = None,
    ) -> dict[str, Any]:
        """Resolve an ISTAT codelist with its IT/EN labels.

        Args:
            agency: Agency id (usually `IT1`).
            codelist_id: Codelist id (e.g. `CL_ITTER107`, `CL_SEXISTAT1`).
            version: Codelist version (`latest` or explicit).
            base_url: SDMX endpoint root.
        """
        path = f"codelist/{df_ref(agency, codelist_id, version)}"
        async with SdmxClient(base_url=base_url) as c:
            payload = await c.get_json(path)
        return _cap_payload(
            payload,
            f"Codelist '{codelist_id}' troppo grande (es. CL_ITTER107 = tutti i "
            "comuni). Per i livelli territoriali principali usa "
            "istat_territorial_codes; altrimenti filtra il dato direttamente con "
            "istat_get_data passando il key.",
        )

    @mcp.tool()
    async def istat_get_concept(
        agency: str,
        scheme_id: str,
        version: str = "latest",
        base_url: str | None = None,
    ) -> dict[str, Any]:
        """Retrieve a concept scheme describing the semantic concepts behind a DSD.

        Args:
            agency: Agency id.
            scheme_id: Concept scheme id.
            version: Scheme version.
            base_url: SDMX endpoint root.
        """
        path = f"conceptscheme/{df_ref(agency, scheme_id, version)}"
        async with SdmxClient(base_url=base_url) as c:
            payload = await c.get_json(path)
        return _cap_payload(payload, "Concept scheme troppo grande; richiedi un singolo concetto.")

    @mcp.tool()
    async def istat_get_data(
        dataflow_id: str,
        key: str | None = None,
        start_period: str | None = None,
        end_period: str | None = None,
        last_n: int | None = None,
        first_n: int | None = None,
        detail: str | None = None,
        base_url: str | None = None,
    ) -> dict[str, Any]:
        """Fetch observations for a dataflow as SDMX-CSV (labels=both).

        The `key` parameter filters by dimension, using the standard SDMX dot
        grammar (`dim1.dim2.dim3…`). Leave empty values for dimensions you
        want to keep wild-card. Examples:
            key = "ITH5..Y_GE65"           (region=ITH5, any sex, age≥65)
            key = ""                       (full cube)

        ⚠️ ISTAT BUG: `end_period=N` returns data up to N+1. To get data up
        to year N, pass `end_period=str(N-1)`. This is a confirmed server bug.
        Use `last_n` instead of `end_period` when possible.

        Args:
            dataflow_id: Dataflow id (e.g. `101_12`).
            key: Dot-separated dimension filter, or None for the full cube.
            start_period: Lower bound period (e.g. `2018`, `2021-Q1`).
            end_period: Upper bound period (⚠️ server returns up to end_period+1 year).
            last_n: Return only the last N observations per series.
            first_n: Return only the first N observations per series.
            detail: Amount of information: `full` (default), `dataonly` (no attributes),
                `serieskeysonly` (series list without observations — very fast),
                `nodata` (metadata only, no observations).
            base_url: SDMX endpoint root.

        Returns:
            Dict with the requested URL and the CSV payload as a string. Large
            cubes should be narrowed with `key` / `start_period` / `last_n`
            to avoid returning megabytes of CSV. Always use `first_n` or
            `last_n` when exploring a new dataset.
        """
        params: dict[str, Any] = {}
        if start_period:
            params["startPeriod"] = start_period
        if end_period:
            params["endPeriod"] = end_period
        if last_n is not None:
            params["lastNObservations"] = last_n
        if first_n is not None:
            params["firstNObservations"] = first_n
        if detail:
            params["detail"] = detail
        path = data_path(dataflow_id, key)
        async with SdmxClient(base_url=base_url) as c:
            csv = await c.get_csv(path, params=params)
        # Cap the CSV returned to the caller: an un-narrowed cube can be tens of MB,
        # which blows past LLM context windows (a full cube once produced a 3.3M-token
        # prompt → API 400). The truncated text is enough for the model to summarise;
        # the `path` lets a client fetch the full data.
        full_len = len(csv)
        truncated = full_len > _MAX_CSV_CHARS
        if truncated:
            csv = (
                csv[:_MAX_CSV_CHARS]
                + f"\n…[CSV troncato a {_MAX_CSV_CHARS} caratteri su {full_len}; "
                "restringi con key / start_period / last_n / first_n per il dato completo]"
            )
        return {
            "path": path,
            "params": params,
            "content_type": "text/csv",
            "csv": csv,
            "truncated": truncated,
            "full_size_chars": full_len,
        }

    @mcp.tool()
    async def istat_territorial_codes(
        resolve_region: bool | str | None = None,
        base_url: str | None = None,
    ) -> dict[str, Any]:
        """Return the Italian territorial hierarchy used by ISTAT dataflows (CL_ITTER107).

        Without arguments this returns the top-level (country + macro-regions).
        Set `resolve_region` to true to pull the full CL_ITTER107 codelist (and
        let the caller filter) via `istat_get_codelist` under the hood.

        Args:
            resolve_region: Set to true (or any non-empty string) to return the
                full CL_ITTER107 codelist instead of the top-level snapshot.
            base_url: SDMX endpoint root.
        """
        if not resolve_region:
            return {"source": "static", "levels": _TERRITORIAL_ROOT}
        path = f"codelist/{df_ref('IT1', 'CL_ITTER107', 'latest')}"
        async with SdmxClient(base_url=base_url) as c:
            payload = await c.get_json(path)
        return _cap_payload(
            {"source": "CL_ITTER107", "payload": payload},
            "CL_ITTER107 contiene tutti i comuni italiani. Cerca il codice del "
            "territorio che ti serve nel preview, oppure passa direttamente il "
            "key a istat_get_data.",
        )

    @mcp.tool()
    async def istat_imprese_comune(
        cod_comune: str,
        anno: str | None = None,
        base_url: str | None = None,
    ) -> dict[str, Any]:
        """Imprese/unità locali e addetti di un comune da ISTAT ASIA, per sezione ATECO.

        Connettore dedicato alla lente Commercio del territorio: UNA sola chiamata
        deterministica al dataflow ASIA pinnato (183_285 "Unità locali e addetti")
        invece della discovery a keyword (lenta e inaffidabile). Restituisce, per
        l'ultimo anno disponibile, le unità locali di imprese ATTIVE e gli addetti
        del comune, il totale e il dettaglio per sezione ATECO — in particolare la
        sezione **G (commercio all'ingrosso e al dettaglio)**, ancora primaria per
        valutare dove rigenerare il commercio / istituire un DUC.

        Cita SEMPRE il `source_url` restituito come evidenza ISTAT.

        Args:
            cod_comune: Codice ISTAT del comune (CL_ITTER107, es. "072021" = Gioia
                del Colle). Deve essere il codice comunale a 6 cifre.
            anno: Anno specifico (es. "2022"); se omesso usa l'ultimo disponibile.
            base_url: Endpoint SDMX alternativo (default ISTAT_SDMX_BASE_URL).

        Returns:
            {comune, anno, totale:{unita_locali,addetti},
             commercio:{ateco:"G",unita_locali,addetti,quota_unita_locali_pct},
             per_sezione_ateco:{<lettera>:{unita_locali,addetti}, …},
             source_url, sources, trovato, note}
            Se il comune non ha dati ASIA → {comune, trovato: false, note}.
        """
        return await fetch_imprese_comune(cod_comune, anno=anno, base_url=base_url)

    @mcp.tool()
    async def istat_cache_stats() -> dict[str, Any]:
        """Diagnostic: inspect the in-memory metadata cache (size, TTL)."""
        return SdmxClient.cache_stats()
