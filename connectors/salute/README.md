# opendata-salute

Connector for Ministero della Salute open data: pharmacies by municipality.

The Italian Ministry of Health publishes pharmacies and other health facilities as open data. This library fetches the pharmacies of a municipality by ISTAT code.

## Install

```
pip install opendata-salute
```

## Usage

```python
import asyncio
from opendata_salute import fetch_farmacie_comune

async def main():
    farmacie = await fetch_farmacie_comune("072021")
    print(farmacie)

asyncio.run(main())
```

## Development

```
uv sync
uv run ruff check
uv run pytest
```

## Provenance

Extracted from opendata-ai's `opendata_core.salute` at commit 71c8346.

## License

MIT. See [LICENSE](LICENSE).
