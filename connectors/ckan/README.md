# opendata-ckan

Async client for the CKAN Action API, with a registry of regional CKAN portals.

[CKAN](https://ckan.org/) is the most common open-data portal software. This library wraps the CKAN Action API with an async client, extracts the publisher of a dataset, and ships a small registry of regional CKAN portals (`opendata_ckan.portals`).

## Install

```
pip install opendata-ckan
```

## Usage

```python
import asyncio
from opendata_ckan import CkanClient

async def main():
    async with CkanClient() as client:
        result = await client.action(
            "package_search",
            base_url="https://dati.puglia.it",
            params={"q": "trasporti", "rows": 5},
        )
        print(result["count"])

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
pypi.org for the project `opendata-ckan`: owner `agent-engineering-studio`, repository
`opendata-ckan`, workflow `release.yml`, environment `pypi`.

## Provenance

Extracted from opendata-ai's `opendata_core.ckan` at commit 71c8346.

## License

MIT. See [LICENSE](LICENSE).
