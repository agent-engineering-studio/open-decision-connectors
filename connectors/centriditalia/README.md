# opendata-centriditalia

Client for Centri d'Italia (openpolis): reception centres open data, local SQLite mirror of the bulk CSVs.

[Centri d'Italia](https://centriditalia.it/) (openpolis) publishes open data on reception centres for migrants (CAS, hotspot, SAI projects and structures) as bulk CSV files, not as a REST API. The client mirrors them into a local SQLite database and queries it. Data licence: CC-BY 4.0.

## Install

```
pip install opendata-centriditalia
```

## Usage

```python
import asyncio
from opendata_centriditalia import CentriDItaliaClient

async def main():
    async with CentriDItaliaClient() as client:
        await client.ensure_ready()  # downloads the CSVs and builds the mirror
        centri = await client.search_centri(comune_codice_istat="066049", limit=10)
        print(centri)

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
pypi.org for the project `opendata-centriditalia`: owner `agent-engineering-studio`, repository
`opendata-centriditalia`, workflow `release.yml`, environment `pypi`.

## Provenance

Extracted from opendata-ai's `opendata_core.centriditalia` at commit 71c8346.

## License

MIT. See [LICENSE](LICENSE).
