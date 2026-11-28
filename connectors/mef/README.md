# opendata-mef

Connector for MEF Dipartimento delle Finanze: IRPEF income declarations by municipality.

The Italian Ministry of Economy and Finance (Dipartimento delle Finanze) publishes IRPEF income-tax declarations aggregated by municipality. This library fetches them for a municipality by ISTAT code.

## Install

```
pip install opendata-mef
```

## Usage

```python
import asyncio
from opendata_mef import fetch_redditi_comune

async def main():
    redditi = await fetch_redditi_comune("072021", anno=2022)
    print(redditi)

asyncio.run(main())
```

## Development

```
uv sync
uv run ruff check
uv run pytest
```

## Provenance

Extracted from opendata-ai's `opendata_core.mef` at commit 71c8346.

## License

MIT. See [LICENSE](LICENSE).
