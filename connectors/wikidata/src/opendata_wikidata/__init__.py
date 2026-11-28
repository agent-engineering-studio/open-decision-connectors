"""Client Wikidata SPARQL per l'arricchimento dei comuni. Dati: CC0."""

from .client import WIKIDATA_LICENSE, WikidataError, comune_by_istat, fetch_comune

__all__ = ["comune_by_istat", "fetch_comune", "WikidataError", "WIKIDATA_LICENSE"]

__version__ = "0.1.0"
