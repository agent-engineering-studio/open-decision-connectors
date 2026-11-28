# opendata-opendatasoft

Async client for the OpenDataSoft Explore API v2.1.

[OpenDataSoft](https://www.opendatasoft.com/) powers many open-data portals. This library is an async client for the Explore API v2.1 (catalog search, dataset metadata, records).

## Install

```
pip install opendata-opendatasoft
```

## Usage

```python
import asyncio
from opendata_opendatasoft import OpenDataSoftClient

async def main():
    async with OpenDataSoftClient() as client:
        found = await client.search_datasets(where="trasporti", limit=5)
        print(found["total_count"])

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
pypi.org for the project `opendata-opendatasoft`: owner `agent-engineering-studio`, repository
`opendata-opendatasoft`, workflow `release.yml`, environment `pypi`.

## Provenance

Extracted from opendata-ai's `opendata_core.opendatasoft` at commit 71c8346.

## License

MIT. See [LICENSE](LICENSE).
