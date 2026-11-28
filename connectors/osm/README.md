# opendata-osm

OpenStreetMap helpers: Nominatim, Overpass and OSRM clients, GeoJSON utilities, Leaflet map rendering.

OpenStreetMap helpers: async clients for Nominatim (geocoding), Overpass (queries) and OSRM (routing), GeoJSON validation and assembly, zone selection, and a Leaflet HTML map renderer (Jinja2 template bundled).

## Install

```
pip install opendata-osm
```

## Usage

```python
import asyncio
from opendata_osm import MapLayer, render_map
from opendata_osm.client import geocode

async def main():
    places = await geocode("Gioia del Colle", limit=1)
    print(places[0]["display_name"])

asyncio.run(main())

# Render a GeoJSON layer as a self-contained HTML map:
html = render_map([MapLayer(name="points", geojson={
    "type": "FeatureCollection",
    "features": [{"type": "Feature", "properties": {},
                  "geometry": {"type": "Point", "coordinates": [16.93, 40.79]}}],
})])
```

## Development

```
uv sync
uv run ruff check
uv run pytest
```

## Provenance

Extracted from opendata-ai's `opendata_core.osm` at commit 71c8346.

## License

MIT. See [LICENSE](LICENSE).
