"""Verification engine tests."""
import pytest

from pollinator_assistant.catalogue import Catalogue, haversine_km
from pollinator_assistant.verification import (IMPLAUSIBLE, LIKELY_DUPLICATE, NEEDS_REVIEW, PLAUSIBLE,
                                               VerificationEngine, month_distance)


@pytest.fixture(scope="module")
def engine():
    return VerificationEngine(Catalogue.load())


def rec(engine, **kw):
    base = {"species_id": "apis_cerana", "site_id": "PUN-01", "observed_on": "2026-12-09", "observed_time": "09:30",
            "count": 12, "observer_id": "OBS-002", "evidence": "photo"}
    base.update(kw)
    site = engine.cat.sites[base["site_id"]]
    base.setdefault("lat", site["lat"])
    base.setdefault("lon", site["lon"])
    return base


def codes(result):
    return {f.code for f in result.findings}


def test_haversine_known_distance():
    # Pune to Bengaluru is roughly 735 km great-circle
    assert 720 < haversine_km(18.5204, 73.8567, 12.9716, 77.5946) < 750
    assert haversine_km(18.5, 73.8, 18.5, 73.8) == 0


def test_month_distance_wraps_around_year():
    assert month_distance(1, [10, 11, 12]) == 1
    assert month_distance(7, [1, 2, 3]) == 4


def test_plausible_record(engine):
    res = engine.verify(rec(engine))
    assert res.verdict == PLAUSIBLE and res.score >= 0.9 and not res.findings


def test_out_of_season_and_range_is_implausible(engine):
    res = engine.verify(rec(engine, species_id="apis_laboriosa", observed_on="2026-01-02"))
    assert res.verdict == IMPLAUSIBLE
    assert {"OUT_OF_SEASON", "OUT_OF_RANGE", "ELEVATION_MISMATCH"} <= codes(res)


def test_shoulder_season_is_only_a_warning(engine):
    res = engine.verify(rec(engine, species_id="apis_dorsata", observed_on="2026-06-15"))
    assert "SHOULDER_SEASON" in codes(res) and res.verdict == PLAUSIBLE


def test_same_observer_near_duplicate(engine):
    existing = [rec(engine, id="S-0001")]
    res = engine.verify(rec(engine, id="S-0099", observed_time="10:15"), existing)
    assert res.verdict == LIKELY_DUPLICATE and res.duplicate_of == ["S-0001"]


def test_other_observer_nearby_is_possible_double_count(engine):
    existing = [rec(engine, id="S-0001", site_id="PUN-03", observer_id="OBS-001")]
    res = engine.verify(rec(engine, id="S-0099"), existing)
    assert res.verdict == NEEDS_REVIEW and res.related == ["S-0001"] and "POSSIBLE_DOUBLE_COUNT" in codes(res)


@pytest.mark.parametrize("change", [
    {"site_id": "PUN-02"},             # 3.9 km away: outside the 1 km radius
    {"observed_time": "12:00"},        # 2.5 h later: outside the 2 h window
    {"species_id": "apis_dorsata"},    # different species
])
def test_not_duplicate_outside_thresholds(engine, change):
    existing = [rec(engine, id="S-0001")]
    res = engine.verify(rec(engine, id="S-0099", **change), existing)
    assert res.verdict != LIKELY_DUPLICATE and not res.related


def test_rejected_records_are_ignored_for_duplicates(engine):
    existing = [rec(engine, id="S-0001", status="rejected")]
    assert engine.verify(rec(engine, id="S-0099"), existing).verdict == PLAUSIBLE


def test_rare_species_without_evidence_needs_review(engine):
    res = engine.verify(rec(engine, species_id="troides_minos", site_id="AGU-01", count=2, evidence="none",
                            observer_id="OBS-001", observed_time="11:00"))
    assert res.verdict == NEEDS_REVIEW and "RARE_WITHOUT_EVIDENCE" in codes(res)


def test_counts_and_hours(engine):
    assert "HIGH_COUNT" in codes(engine.verify(rec(engine, count=250)))
    assert engine.verify(rec(engine, count=5000)).verdict == IMPLAUSIBLE
    assert "OUTSIDE_ACTIVE_HOURS" in codes(engine.verify(rec(engine, observed_time="22:30")))


def test_duplicate_pairs_scan(engine):
    rows = [rec(engine, id="S-1"), rec(engine, id="S-2", observed_time="09:40"), rec(engine, id="S-3", site_id="BLR-01")]
    assert engine.duplicate_pairs(rows) == [("S-1", "S-2", 0.0, True)]


def test_same_observer_in_two_distant_places_is_impossible_travel(engine):
    earlier = rec(engine, id="S-0001", species_id="danaus_chrysippus", site_id="BLR-01", observed_time="10:30")
    res = engine.verify(rec(engine, species_id="danaus_chrysippus", site_id="AGU-01", observed_time="10:40"), [earlier])
    assert "IMPOSSIBLE_TRAVEL" in codes(res) and res.verdict == IMPLAUSIBLE and "S-0001" in res.related


@pytest.mark.parametrize("change", [
    {"observed_on": "2026-12-11"},             # a day later: travel is feasible
    {"observer_id": "OBS-001"},                # different observer
    {"observed_time": None},                   # no time on one record: cannot judge speed
    {"site_id": "PUN-02"},                     # 3.9 km in 10 minutes is within the 15 minute slack
])
def test_feasible_or_unknown_travel_is_not_flagged(engine, change):
    earlier = rec(engine, id="S-0001", species_id="danaus_chrysippus", site_id="PUN-01", observed_time="10:30")
    later = rec(engine, **{"species_id": "danaus_chrysippus", "site_id": "AGU-01", "observed_time": "10:40", **change})
    if change.get("site_id"):
        later = rec(engine, species_id="danaus_chrysippus", site_id="PUN-02", observed_time="10:40")
    assert "IMPOSSIBLE_TRAVEL" not in codes(engine.verify(later, [earlier]))
