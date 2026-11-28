# opendata-bdap

Client for BDAP (Banca Dati delle Amministrazioni Pubbliche): municipal budget data.

[BDAP](https://bdap-opendata.rgs.mef.gov.it/) (Banca Dati delle Amministrazioni Pubbliche) publishes the budgets of Italian public bodies. This library fetches municipal budget data for a municipality by ISTAT code.

## Install

```
pip install opendata-bdap
```

## Usage

```python
import asyncio
from opendata_bdap import fetch_bilancio_comune

async def main():
    bilancio = await fetch_bilancio_comune("072021", anno=2023)  # Gioia del Colle
    print(bilancio)

asyncio.run(main())
```

## Development

```
uv sync
uv run ruff check
uv run pytest
```

## Provenance

Extracted from opendata-ai's `opendata_core.bdap` at commit 71c8346.

## License

MIT. See [LICENSE](LICENSE).
