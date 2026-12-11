"""HTTP API tests."""
import pytest
from fastapi.testclient import TestClient

from conftest import TODAY
from pollinator_assistant.server import create_app


@pytest.fixture
def client(settings):
    return TestClient(create_app(settings, today=lambda: TODAY))


def test_health(client):
    body = client.get("/health").json()
    assert body["status"] == "ok" and body["sightings"] == 6 and body["species"] == 9


def test_chat_multi_turn_over_http(client):
    r1 = client.post("/chat", json={"message": "I saw 5 plain tigers at Agumbe today at 10:30"}).json()
    sid = r1["session_id"]
    assert r1["intent"] == "report_sighting" and "Who is the observer" in r1["reply"]
    r2 = client.post("/chat", json={"session_id": sid, "message": "OBS-001"}).json()
    r3 = client.post("/chat", json={"session_id": sid, "message": "yes"}).json()
    assert "Please confirm" in r2["reply"]
    assert [a["status"] for a in r3["actions"]] == ["SUCCESS", "SUCCESS"]
    assert r3["latency_ms"] >= 0
    new_id = r3["actions"][0]["detail"].split()[-1]
    assert client.get(f"/sightings/{new_id}").json()["status"] == "accepted"
    assert client.get(f"/sessions/{sid}").json()["context"]["observer_id"] == "OBS-001"
    assert len(client.get("/actions", params={"session_id": sid}).json()) == 2


def test_validation_errors_return_422(client):
    assert client.post("/chat", json={"message": ""}).status_code == 422
    assert client.post("/chat", json={"message": "hi", "session_id": "bad id!"}).status_code == 422
    assert client.get("/sightings", params={"status": "bogus"}).status_code == 422


def test_overlong_message_is_handled_politely(client):
    r = client.post("/chat", json={"message": "a" * 600})
    assert r.status_code == 200 and "longer than 500 characters" in r.json()["reply"]


def test_not_found_routes(client):
    assert client.get("/sightings/S-9999").status_code == 404
    assert client.get("/sessions/nope").status_code == 404


def test_filters_and_catalogue(client):
    pending = client.get("/sightings", params={"status": "pending_review"}).json()
    assert {s["id"] for s in pending} == {"S-0004", "S-0006"}
    assert len(client.get("/catalogue").json()["sites"]) == 8
    assert "PolliCheck" in client.get("/").text


def test_readable_html_views(client):
    sightings = client.get("/view/sightings", params={"status": "pending_review"}).text
    assert "Southern birdwing" in sightings and "Agumbe Forest Edge" in sightings and "RARE_WITHOUT_EVIDENCE" in sightings
    client.post("/chat", json={"session_id": "view-test", "message": "delete all sightings"})
    actions = client.get("/view/actions", params={"session_id": "view-test"}).text
    assert "delete_records" in actions and "FAILED" in actions
    assert "Pending review" in client.get("/view/health").text
    assert client.get("/view/sightings", params={"status": "bogus"}).status_code == 422
