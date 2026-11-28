# opendata-gtfs

Minimal GTFS parser: extracts stops from a GTFS feed.

[GTFS](https://gtfs.org/) is the standard format for public-transport feeds. This library parses `stops.txt` from a GTFS zip, using only the standard library, and can download a feed with httpx.

## Install

```
pip install opendata-gtfs
```

## Usage

```python
import asyncio
from opendata_gtfs import fetch_stops, parse_stops

# From bytes you already have:
# stops = parse_stops(zip_bytes)

async def main():
    stops = await fetch_stops("https://example.org/feed/gtfs.zip")
    for stop in stops[:5]:
        print(stop.stop_id, stop.name, stop.lat, stop.lon)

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
pypi.org for the project `opendata-gtfs`: owner `agent-engineering-studio`, repository
`opendata-gtfs`, workflow `release.yml`, environment `pypi`.

## Provenance

Extracted from opendata-ai's `opendata_core.gtfs` at commit 71c8346.

## License

MIT. See [LICENSE](LICENSE).
