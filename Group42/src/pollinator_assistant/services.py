"""Wires the components together and seeds the synthetic demo records."""
from __future__ import annotations

import json
from dataclasses import asdict, dataclass
from datetime import date
from typing import Callable

from .catalogue import Catalogue
from .config import DATA_DIR, Settings, get_settings
from .db import Storage
from .dialogue import DialogueManager
from .nlu import NLU
from .verification import VerificationEngine


@dataclass
class Services:
    settings: Settings
    catalogue: Catalogue
    storage: Storage
    nlu: NLU
    engine: VerificationEngine
    manager: DialogueManager


def seed_demo_data(storage: Storage, catalogue: Catalogue, engine: VerificationEngine) -> int:
    """Insert the synthetic seed sightings and verify each one against those before it."""
    seeds = json.loads((DATA_DIR / "seed_sightings.json").read_text(encoding="utf-8"))
    for seed in seeds:
        site = catalogue.sites[seed["site_id"]]
        rec = {**seed, "lat": site["lat"], "lon": site["lon"]}
        rec["id"] = storage.insert_sighting(rec, session_id="seed")
        res = engine.verify(rec, storage.verification_history(rec["species_id"], rec["observer_id"]))
        storage.update_verification(rec["id"], res.verdict, res.score, [asdict(f) for f in res.findings],
                                    "pending_review" if res.flagged else "accepted")
    return len(seeds)


def build_services(settings: Settings | None = None, today: Callable[[], date] | None = None,
                   seed: bool = True) -> Services:
    settings = settings or get_settings()
    catalogue = Catalogue.load()
    storage = Storage(settings.db_path)
    engine = VerificationEngine(catalogue, settings.duplicate_radius_km, settings.duplicate_window_hours,
                                settings.accept_threshold, settings.max_travel_kmh)
    if today is None and settings.fixed_today:
        today = lambda: settings.fixed_today  # noqa: E731
    nlu = NLU(catalogue, today=today or date.today)
    if seed and storage.count_sightings() == 0:
        seed_demo_data(storage, catalogue, engine)
    manager = DialogueManager(storage, catalogue, nlu, engine, settings.export_dir, settings.max_message_chars)
    return Services(settings, catalogue, storage, nlu, engine, manager)
