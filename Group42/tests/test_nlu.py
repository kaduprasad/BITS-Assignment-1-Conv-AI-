"""NLU unit tests."""
import pytest

from conftest import TODAY
from pollinator_assistant.catalogue import Catalogue
from pollinator_assistant.nlu import NLU


@pytest.fixture(scope="module")
def nlu():
    return NLU(Catalogue.load(), today=lambda: TODAY)


@pytest.mark.parametrize("text,intent", [
    ("Hi there", "greet"),
    ("what can you do?", "help"),
    ("I saw 5 plain tigers at Agumbe", "report_sighting"),
    ("verify S-0004", "verify_sighting"),
    ("any duplicates?", "check_duplicates"),
    ("show flagged sightings", "list_sightings"),
    ("when is the lime butterfly active?", "species_info"),
    ("how reliable is OBS-003", "observer_info"),
    ("approve S-0004", "review_decision"),
    ("export to csv", "export_data"),
    ("delete all sightings", "delete_request"),
    ("tell me a joke", "out_of_scope"),
    ("yes please", "affirm"),
    ("nope", "deny"),
    ("cancel", "cancel"),
    ("actually make it 6", "correct"),
    ("xyzzy plugh", "unknown"),
])
def test_intent_classification(nlu, text, intent):
    assert nlu.parse(text).intent == intent


def test_full_slot_extraction(nlu):
    r = nlu.parse("I saw 12 Asian honey bees at Vetal Hill Meadow on 9 December 2026 at 9:45 am, OBS-002, with a photo")
    assert r.slots == {"species_id": "apis_cerana", "site_id": "PUN-01", "observed_on": "2026-12-09",
                       "observed_time": "09:45", "count": 12, "observer_id": "OBS-002", "evidence": "photo"}


@pytest.mark.parametrize("text,expected", [
    ("2026-12-01", "2026-12-01"), ("01/12/2026", "2026-12-01"), ("yesterday", "2026-12-09"),
    ("3 days ago", "2026-12-07"), ("March 14", "2026-03-14"), ("14th of March", "2026-03-14"),
])
def test_date_formats(nlu, text, expected):
    assert nlu.parse(text).slots["observed_on"] == expected


def test_generic_terms_are_ambiguous(nlu):
    r = nlu.parse("12 honey bees at Vetal Hill")
    assert r.ambiguous["species_id"] == ["apis_cerana", "apis_dorsata", "apis_laboriosa"]
    assert r.ambiguous["site_id"] == ["PUN-01", "PUN-03"]
    assert r.slots["count"] == 12


def test_fuzzy_match_handles_typos(nlu):
    r = nlu.parse("plain tigre at hesaragatta")
    assert r.slots["species_id"] == "danaus_chrysippus" and r.slots["site_id"] == "BLR-01"


@pytest.mark.parametrize("text,slot", [
    ("I saw -3 lime butterflies", "count"),
    ("on 15 December 2026", "observed_on"),
    ("on 31/02/2026", "observed_on"),
    ("observer OBS-009", "observer_id"),
    ("at site XYZ-99", "site_id"),
])
def test_invalid_values_become_errors_not_slots(nlu, text, slot):
    r = nlu.parse(text)
    assert slot in r.errors and slot not in r.slots


def test_bare_number_only_counts_when_expected(nlu):
    assert nlu.parse("7").slots == {}
    assert nlu.parse("7", expecting="count").slots == {"count": 7}


def test_another_one_is_not_a_count(nlu):
    r = nlu.parse("Report another one at Pashan Lake")
    assert "count" not in r.slots and "carry_over" in r.flags


def test_resolve_choice(nlu):
    honey = ["apis_cerana", "apis_dorsata", "apis_laboriosa"]
    assert nlu.resolve_choice("the giant one", honey, "species_id") == "apis_dorsata"
    assert nlu.resolve_choice("3", honey, "species_id") == "apis_laboriosa"
    assert nlu.resolve_choice("second", ["PUN-01", "PUN-03"], "site_id") == "PUN-03"
    assert nlu.resolve_choice("5", ["PUN-01", "PUN-03"], "site_id") is None
