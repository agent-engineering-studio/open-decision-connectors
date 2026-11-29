"""Parser GTFS minimale: estrae le fermate (stops.txt) per popolare mobility_node."""

from .parser import GtfsFeedError, GtfsStop, fetch_stops, parse_stops

__all__ = ["GtfsFeedError", "GtfsStop", "parse_stops", "fetch_stops"]

__version__ = "0.1.0"
