# opendata-socrata

Async client for Socrata open-data APIs (Discovery, Views, SODA).

[Socrata](https://dev.socrata.com/) powers many open-data portals. This library is an async client for the Discovery, Views and SODA APIs.

## Install

```
pip install opendata-socrata
```

## Usage

```python
import asyncio
from opendata_socrata import SocrataClient

async def main():
    async with SocrataClient() as client:
        found = await client.search_datasets(q="transit", limit=5)
        print(found)

asyncio.run(main())
```

## Development

```
uv sync
uv run ruff check
uv run pytest
```

## Provenance

Extracted from opendata-ai's `opendata_core.socrata` at commit 71c8346.

## License

MIT. See [LICENSE](LICENSE).
