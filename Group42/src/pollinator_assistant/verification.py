"""Rule-based verification engine: duplicate and implausibility checks with explainable findings."""
from __future__ import annotations

from dataclasses import asdict, dataclass, field
from datetime import datetime
from typing import Iterable

from .catalogue import Catalogue, haversine_km

PLAUSIBLE = "PLAUSIBLE"
NEEDS_REVIEW = "NEEDS_REVIEW"
LIKELY_DUPLICATE = "LIKELY_DUPLICATE"
IMPLAUSIBLE = "IMPLAUSIBLE"

# Warnings that always require a human decision, whatever the score.
FORCE_REVIEW = {"RARE_WITHOUT_EVIDENCE", "POSSIBLE_DOUBLE_COUNT", "UNKNOWN_OBSERVER"}


@dataclass
class Finding:
    code: str
    severity: str  # critical | warning | info
    message: str


@dataclass
class VerificationResult:
    verdict: str
    score: float
    findings: list[Finding] = field(default_factory=list)
    duplicate_of: list[str] = field(default_factory=list)
    related: list[str] = field(default_factory=list)

    def to_dict(self) -> dict:
        return asdict(self)

    @property
    def flagged(self) -> bool:
        return self.verdict != PLAUSIBLE


def month_distance(month: int, active: Iterable[int]) -> int:
    """Smallest circular distance in months between `month` and the active window."""
    return min(min(abs(month - m), 12 - abs(month - m)) for m in active)


def _timestamp(rec: dict) -> datetime | None:
    if not rec.get("observed_time"):
        return None
    return datetime.fromisoformat(f"{rec['observed_on']}T{rec['observed_time']}")


class VerificationEngine:
    def __init__(self, catalogue: Catalogue, radius_km: float = 1.0, window_hours: float = 2.0,
                 accept_threshold: float = 0.70, max_travel_kmh: float = 60.0):
        self.cat = catalogue
        self.radius_km = radius_km
        self.window_hours = window_hours
        self.accept_threshold = accept_threshold
        self.max_travel_kmh = max_travel_kmh

    def travel_conflict(self, a: dict, b: dict) -> tuple[float, float] | None:
        """Same observer at two places too far apart for the time between the records: (km, hours)."""
        if a["observer_id"] != b["observer_id"]:
            return None
        ta, tb = _timestamp(a), _timestamp(b)
        if not (ta and tb):
            return None
        dist = haversine_km(a["lat"], a["lon"], b["lat"], b["lon"])
        hours = abs((ta - tb).total_seconds()) / 3600
        # 15 minutes of slack so neighbouring transects walked back to back are not flagged
        if dist > self.radius_km and dist / max(hours, 0.25) > self.max_travel_kmh:
            return dist, hours
        return None

    def is_near_duplicate(self, a: dict, b: dict) -> tuple[bool, float, float | None]:
        """Same species, within radius_km, and within window_hours (or same day if a time is missing)."""
        if a["species_id"] != b["species_id"]:
            return False, 0.0, None
        dist = haversine_km(a["lat"], a["lon"], b["lat"], b["lon"])
        if dist > self.radius_km:
            return False, dist, None
        ta, tb = _timestamp(a), _timestamp(b)
        if ta and tb:
            gap = abs((ta - tb).total_seconds()) / 3600
            return gap <= self.window_hours, dist, gap
        return a["observed_on"] == b["observed_on"], dist, None

    def verify(self, rec: dict, existing: Iterable[dict] = ()) -> VerificationResult:
        sp = self.cat.species[rec["species_id"]]
        site = self.cat.sites[rec["site_id"]]
        observer = self.cat.observers.get(rec["observer_id"])
        findings: list[Finding] = []
        duplicate_of: list[str] = []
        related: list[str] = []
        name = sp["common_name"]

        month = int(rec["observed_on"][5:7])
        gap = month_distance(month, sp["active_months"])
        window = Catalogue.months_text(sp["active_months"])
        if gap >= 2:
            findings.append(Finding("OUT_OF_SEASON", "critical",
                                    f"{name} is not expected in this month (active: {window})."))
        elif gap == 1:
            findings.append(Finding("SHOULDER_SEASON", "warning",
                                    f"Month is just outside the usual window for {name} (active: {window})."))

        if site["region"] not in sp["regions"]:
            findings.append(Finding("OUT_OF_RANGE", "critical",
                                    f"{name} is not known from the {site['region']} (range: {', '.join(sp['regions'])})."))

        lo, hi = sp["elevation_m"]
        if not lo <= site["elevation_m"] <= hi:
            findings.append(Finding("ELEVATION_MISMATCH", "warning",
                                    f"Site elevation {site['elevation_m']} m is outside {lo} to {hi} m for {name}."))

        count = int(rec["count"])
        if count > 5 * sp["max_count"]:
            findings.append(Finding("IMPLAUSIBLE_COUNT", "critical",
                                    f"Count {count} is far above the usual survey maximum of {sp['max_count']}."))
        elif count > sp["max_count"]:
            findings.append(Finding("HIGH_COUNT", "warning",
                                    f"Count {count} is above the usual survey maximum of {sp['max_count']}."))

        if rec.get("observed_time"):
            hour = int(rec["observed_time"][:2])
            start, end = sp["active_hours"]
            if not start <= hour < end:
                findings.append(Finding("OUTSIDE_ACTIVE_HOURS", "warning",
                                        f"{rec['observed_time']} is outside the usual activity hours "
                                        f"{start:02d}:00 to {end:02d}:00."))

        evidence = rec.get("evidence") or "none"
        if sp["rarity"] == "rare" and evidence == "none":
            findings.append(Finding("RARE_WITHOUT_EVIDENCE", "warning",
                                    f"{name} is rare: a photo, audio or specimen is required."))

        if observer is None:
            findings.append(Finding("UNKNOWN_OBSERVER", "warning", f"Observer {rec['observer_id']} is not registered."))
            reliability = 0.5
        else:
            reliability = observer["reliability"]
            if reliability < 0.6:
                sev = "info" if sp["rarity"] == "common" else "warning"
                findings.append(Finding("LOW_RELIABILITY_OBSERVER", sev,
                                        f"Observer reliability is {reliability:.2f} ({observer['level']})."))

        for other in existing:
            if other.get("id") == rec.get("id") or other.get("status") == "rejected":
                continue
            conflict = self.travel_conflict(rec, other)
            if conflict:
                dist, hours = conflict
                related.append(other["id"])
                findings.append(Finding("IMPOSSIBLE_TRAVEL", "critical",
                                        f"The same observer reported {other['id']} at {other['site_id']}, {dist:.0f} km away "
                                        f"and {hours * 60:.0f} min apart: that needs travel faster than "
                                        f"{self.max_travel_kmh:g} km/h."))
                continue
            match, dist, hours = self.is_near_duplicate(rec, other)
            if not match:
                continue
            when = f"{hours * 60:.0f} min apart" if hours is not None else "same day"
            if other["observer_id"] == rec["observer_id"]:
                duplicate_of.append(other["id"])
                findings.append(Finding("DUPLICATE_SAME_OBSERVER", "critical",
                                        f"Same observer already reported {name} {dist:.2f} km away, {when} ({other['id']})."))
            else:
                related.append(other["id"])
                findings.append(Finding("POSSIBLE_DOUBLE_COUNT", "warning",
                                        f"Another observer reported {name} {dist:.2f} km away, {when} ({other['id']})."))

        crit = sum(f.severity == "critical" for f in findings)
        warn = sum(f.severity == "warning" for f in findings)
        score = 1.0 - 0.45 * crit - 0.15 * warn
        if evidence in ("photo", "specimen", "audio"):
            score += 0.05
        score = max(0.0, min(1.0, score * (0.7 + 0.3 * reliability)))

        codes = {f.code for f in findings}
        if duplicate_of:
            verdict = LIKELY_DUPLICATE
        elif crit:
            verdict = IMPLAUSIBLE
        elif codes & FORCE_REVIEW or score < self.accept_threshold:
            verdict = NEEDS_REVIEW
        else:
            verdict = PLAUSIBLE
        return VerificationResult(verdict, round(score, 2), findings, duplicate_of, related)

    def duplicate_pairs(self, sightings: list[dict]) -> list[tuple[str, str, float, bool]]:
        """All near-duplicate pairs: (id_a, id_b, distance_km, same_observer)."""
        pairs = []
        live = [s for s in sightings if s.get("status") != "rejected"]
        for i, a in enumerate(live):
            for b in live[i + 1:]:
                match, dist, _ = self.is_near_duplicate(a, b)
                if match:
                    pairs.append((a["id"], b["id"], round(dist, 2), a["observer_id"] == b["observer_id"]))
        return pairs
