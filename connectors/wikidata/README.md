# opendata-wikidata

Wikidata SPARQL client for Italian municipalities.

[Wikidata](https://www.wikidata.org/) SPARQL client used to enrich Italian municipalities (Q-id, population, area). Data licence: CC0.

## Install

```
pip install opendata-wikidata
```

## Usage

```python
import asyncio
from opendata_wikidata import comune_by_istat

async def main():
    comune = await comune_by_istat("072021")
    print(comune)

asyncio.run(main())
```

## Development

```
uv sync
uv run ruff check
uv run pytest
```

## Provenance

Extracted from opendata-ai's `opendata_core.wikidata` at commit 71c8346.

## License

MIT. See [LICENSE](LICENSE).
