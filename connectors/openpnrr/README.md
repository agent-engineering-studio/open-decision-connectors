# opendata-openpnrr

Async client for the OpenPNRR API (openpolis, Italian NRRP open data).

[OpenPNRR](https://openpnrr.it/) (openpolis) publishes the Italian National Recovery and Resilience Plan as open data. This library provides an async client for its API: territories, projects, measures and deadlines.

## Install

```
pip install opendata-openpnrr
```

## Usage

```python
import asyncio
from opendata_openpnrr import OpenPnrrClient

async def main():
    async with OpenPnrrClient() as client:
        page = await client.search_progetti(istat_id="072021", limit=5)
        print(page)

asyncio.run(main())
```

## Development

```
uv sync
uv run ruff check
uv run pytest
```

## Releasing

Pushing a tag `vX.Y.Z` that matches the version in `pyproject.toml` runs
`.github/workflows/release.yml`: tests, build, publication to PyPI through trusted publishing
(no token in the repository) and a GitHub release. It needs, once, a pending publisher on
pypi.org for the project `opendata-openpnrr`: owner `agent-engineering-studio`, repository
`opendata-openpnrr`, workflow `release.yml`, environment `pypi`.

## Provenance

Extracted from opendata-ai's `opendata_core.openpnrr` at commit 71c8346.

## License

MIT. See [LICENSE](LICENSE).
