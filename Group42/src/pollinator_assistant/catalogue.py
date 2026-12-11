"""Reference data (species, survey sites, observers) loaded from the synthetic JSON files."""
from __future__ import annotations

import json
import math
from pathlib import Path

from .config import DATA_DIR

MONTH_NAMES = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"]


def haversine_km(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    """Great-circle distance between two WGS84 points in kilometres."""
    phi1, phi2 = math.radians(lat1), math.radians(lat2)
    dphi = phi2 - phi1
    dlmb = math.radians(lon2 - lon1)
    a = math.sin(dphi / 2) ** 2 + math.cos(phi1) * math.cos(phi2) * math.sin(dlmb / 2) ** 2
    return 2 * 6371.0088 * math.asin(math.sqrt(a))


class Catalogue:
    def __init__(self, species: list[dict], sites: list[dict], observers: list[dict]):
        self.species = {s["id"]: s for s in species}
        self.sites = {s["id"]: s for s in sites}
        self.observers = {o["id"]: o for o in observers}

    @classmethod
    def load(cls, data_dir: Path = DATA_DIR) -> "Catalogue":
        def read(name: str) -> list[dict]:
            return json.loads((data_dir / name).read_text(encoding="utf-8"))

        return cls(read("species.json"), read("sites.json"), read("observers.json"))

    def species_label(self, species_id: str) -> str:
        sp = self.species[species_id]
        return f"{sp['common_name']} ({sp['scientific_name']})"

    def site_label(self, site_id: str) -> str:
        return f"{site_id} {self.sites[site_id]['name']}"

    def observer_label(self, observer_id: str) -> str:
        obs = self.observers.get(observer_id)
        return f"{observer_id} {obs['name']}" if obs else observer_id

    def label(self, slot: str, value: str) -> str:
        return {"species_id": self.species_label, "site_id": self.site_label,
                "observer_id": self.observer_label}.get(slot, str)(value)

    def nearest_site(self, lat: float, lon: float) -> tuple[str, float]:
        return min(((sid, haversine_km(lat, lon, s["lat"], s["lon"])) for sid, s in self.sites.items()),
                   key=lambda item: item[1])

    @staticmethod
    def months_text(months: list[int]) -> str:
        return ", ".join(MONTH_NAMES[m - 1] for m in sorted(months))
