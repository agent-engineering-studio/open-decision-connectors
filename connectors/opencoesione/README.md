# opendata-opencoesione

Async client for the OpenCoesione API (Italian cohesion-policy projects).

[OpenCoesione](https://opencoesione.gov.it/) publishes Italian cohesion-policy projects. This library provides an async client for its API: projects, subjects, territorial aggregates and funding capacity.

## Install

```
pip install opendata-opencoesione
```

## Usage

```python
import asyncio
from opendata_opencoesione import OpenCoesioneClient

async def main():
    async with OpenCoesioneClient() as client:
        page = await client.search_projects(cod_comune="072006", tema="trasporti", limit=5)
        print(page)

asyncio.run(main())
```

## Development

```
uv sync
uv run ruff check
uv run pytest
```

## Provenance

Extracted from opendata-ai's `opendata_core.opencoesione` at commit 71c8346.

## License

MIT. See [LICENSE](LICENSE).
