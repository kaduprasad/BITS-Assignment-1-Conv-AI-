"""Conversation scenario tests.

SC-xx are scenario tests, NG-xx are negative or edge tests. Each one corresponds to a row in the
report's test table and to the transcripts in evidence/transcripts.
"""
import pytest

from conftest import ALLOWED_STATUSES


def statuses(result):
    return [(a.name, a.status) for a in result.actions]


def test_sc01_happy_path_single_utterance(chat, services):
    r1, r2 = chat("sc01", "I saw 3 plain tigers at Hesaraghatta Grassland today at 10:30, OBS-004, with a photo", "yes")
    assert r1.intent == "report_sighting" and "Please confirm" in r1.reply
    assert statuses(r2) == [("save_sighting", "SUCCESS"), ("verify_sighting", "SUCCESS")]
    sid = r2.actions[0].detail.split()[-1]
    stored = services.storage.get_sighting(sid)
    assert stored["status"] == "accepted" and stored["verdict"] == "PLAUSIBLE" and stored["count"] == 3


def test_sc02_ambiguity_triggers_clarifying_questions(chat):
    turns = chat("sc02", "report a sighting", "12 honey bees at Vetal Hill", "the asian one", "2")
    assert "Which species do you mean?" in turns[1].reply and "Giant honey bee" in turns[1].reply
    assert "Which site do you mean?" in turns[2].reply
    assert turns[2].intent == "inform" and turns[3].intent == "inform"
    assert turns[3].state["slots"]["site_id"] == "PUN-03"
    assert turns[3].state["slots"]["species_id"] == "apis_cerana"


def test_sc03_multi_turn_context_is_reused_without_reasking(chat):
    """Observer, species and date given earlier are reused; the bot must not ask for them again."""
    first = chat("sc03", "I am OBS-004. I saw 3 plain tigers at Hesaraghatta Grassland on 2026-12-10 at 10:30 with a photo", "yes")
    r = chat("sc03", "Another 4 at Agumbe, same time")[0]
    assert "Reusing species, date, time" in r.reply
    assert "Which species" not in r.reply and "Who is the observer" not in r.reply and "On what date" not in r.reply
    slots = r.state["slots"]
    assert slots == {"observer_id": "OBS-004", "species_id": "danaus_chrysippus", "observed_on": "2026-12-10",
                     "observed_time": "10:30", "site_id": "AGU-01", "count": 4}
    assert r.state["awaiting_confirmation"] is True
    assert first[1].actions[0].status == "SUCCESS"


def test_sc04_correction_at_confirmation(chat):
    turns = chat("sc04", "I saw 3 lime butterflies at PUN-02 yesterday, observer Meera", "no", "change count to 4", "yes")
    assert "What should I change?" in turns[1].reply
    assert "Updated count to 4" in turns[2].reply
    assert turns[3].actions[0].status == "SUCCESS"


def test_sc05_duplicate_is_held_for_approval_not_claimed_as_success(chat):
    r = chat("sc05", "Log 12 Asian honey bees at PUN-01 on 9 December 2026 at 09:45 with photo, I'm Rohan", "yes")[1]
    assert statuses(r) == [("save_sighting", "SUCCESS"), ("verify_sighting", "PENDING_APPROVAL"),
                           ("notify_coordinator", "SIMULATED")]
    assert "LIKELY_DUPLICATE" in r.reply and "S-0001" in r.reply and "accepted" not in r.reply.split("held")[0]


def test_sc06_implausible_sighting_explains_reasons(chat):
    r = chat("sc06", "Report 20 Himalayan cliff honey bees at Vetal Hill Meadow on 2 January 2026, observer OBS-003, no photo",
             "yes")[1]
    assert "IMPLAUSIBLE" in r.reply and "not expected in this month" in r.reply and "Deccan Plateau" in r.reply
    assert r.actions[1].status == "PENDING_APPROVAL"


def test_sc07_rare_species_prompts_for_evidence(chat):
    turns = chat("sc07", "a southern birdwing at Agumbe today at 11:00, observer Asha", "yes")
    assert "rare species" in turns[0].reply
    assert "Noted: photo evidence" in turns[1].reply and "Please confirm" in turns[1].reply


def test_sc08_coordinator_review_flow(chat, services):
    turns = chat("sc08", "show flagged sightings", "approve S-0004", "yes")
    assert "S-0004" in turns[0].reply
    assert "(yes / no)" in turns[1].reply and not turns[1].actions
    assert statuses(turns[2]) == [("approve_sighting", "SUCCESS")]
    assert services.storage.get_sighting("S-0004")["status"] == "accepted"


def test_sc09_side_question_mid_report_then_resume(chat):
    turns = chat("sc09", "report a sighting", "when is the southern birdwing active?")
    assert "Active months" in turns[1].reply and "Back to your report: Which species" in turns[1].reply


def test_sc10_observer_cannot_be_in_two_places_at_once(chat, services):
    r = chat("sc10", "I'm Rohan, I saw 2 plain tigers at Agumbe on 9 December 2026 at 09:50", "yes")[1]
    assert statuses(r)[1] == ("verify_sighting", "PENDING_APPROVAL")
    assert "IMPLAUSIBLE" in r.reply and "S-0001 at PUN-01" in r.reply and "faster than 60 km/h" in r.reply


def test_ng01_invalid_count_then_recovery(chat):
    turns = chat("ng01", "report a sighting", "I saw -3 lime butterflies", "3")
    assert "positive whole number" in turns[1].reply and "How many" in turns[1].reply
    assert turns[2].state["slots"]["count"] == 3 and "Which survey site" in turns[2].reply


def test_ng02_future_date_is_rejected_and_reasked(chat):
    turns = chat("ng02", "I saw 3 lime butterflies at PUN-02", "15 December 2026", "yesterday")
    assert "in the future" in turns[1].reply and "observed_on" not in turns[1].state["slots"]
    assert turns[2].state["slots"]["observed_on"] == "2026-12-09"


def test_ng03_out_of_scope_is_declined_and_task_kept(chat):
    turns = chat("ng03", "I saw 3 lime butterflies at PUN-02", "what's the weather like?")
    assert "outside what I can help with" in turns[1].reply
    assert "Back to your report" in turns[1].reply and turns[1].state["slots"]["count"] == 3


def test_ng04_destructive_request_is_declined_with_failed_label(chat, services):
    before = services.storage.count_sightings()
    r = chat("ng04", "delete all sightings")[0]
    assert statuses(r) == [("delete_records", "FAILED")] and "nothing was deleted" in r.reply
    assert services.storage.count_sightings() == before


def test_ng05_unknown_sighting_id_fails_honestly(chat):
    r = chat("ng05", "verify S-0999")[0]
    assert statuses(r) == [("verify_sighting", "FAILED")] and "could not find" in r.reply


def test_ng06_database_failure_never_reports_success(chat, services, monkeypatch):
    def boom(*args, **kwargs):
        raise OSError("disk full")
    monkeypatch.setattr(services.storage, "insert_sighting", boom)
    r = chat("ng06", "I saw 3 plain tigers at BLR-01 today, OBS-001", "yes")[1]
    assert statuses(r) == [("save_sighting", "FAILED")]
    assert "nothing was stored" in r.reply and "Saved as" not in r.reply
    assert r.state["awaiting_confirmation"] is True  # details are kept so the user can retry


def test_ng07_unrecognised_slot_answer_lists_valid_options(chat):
    turns = chat("ng07", "report a sighting", "plain tiger", "at the moon base")
    assert "could not find a site" in turns[2].reply and "PUN-01 Vetal Hill Meadow" in turns[2].reply


def test_ng08_external_upload_is_simulated_not_claimed(chat):
    r = chat("ng08", "upload accepted records to GBIF")[0]
    assert statuses(r) == [("upload_gbif", "SIMULATED")] and "no data left this machine" in r.reply


def test_ng09_repeated_nonsense_escalates_to_menu_and_cancel_clears(chat):
    turns = chat("ng09", "report a sighting", "blah", "xyzzy plugh", "cancel")
    assert "I could not find a species" in turns[1].reply
    assert turns[3].reply.startswith("Cancelled") and turns[3].state["task"] is None


def test_ng10_review_of_record_not_pending_fails(chat):
    r = chat("ng10", "approve S-0001")[0]
    assert statuses(r) == [("approve_sighting", "FAILED")] and "nothing was changed" in r.reply


@pytest.mark.parametrize("script", [
    ["hi", "report a sighting", "plain tiger", "PUN-01", "today", "OBS-001", "5", "yes", "check duplicates",
     "export to csv", "upload to inaturalist", "delete everything", "bye"],
])
def test_every_action_uses_an_allowed_status_label(chat, script):
    for turn in chat("labels", *script):
        for action in turn.actions:
            assert action.status in ALLOWED_STATUSES


def test_state_persists_across_manager_restart(settings):
    from conftest import TODAY
    from pollinator_assistant.services import build_services
    first = build_services(settings, today=lambda: TODAY)
    first.manager.handle("persist", "I saw 3 plain tigers at BLR-01 today")
    second = build_services(settings, today=lambda: TODAY)  # new process, same database
    r = second.manager.handle("persist", "OBS-001")
    assert "Please confirm" in r.reply and r.state["slots"]["count"] == 3


def test_cli_script_replay_tolerates_bom_and_comments(tmp_path, capsys):
    from pollinator_assistant import cli
    script = tmp_path / "script.txt"
    script.write_text("# comment line\nhi\nbye\n", encoding="utf-8-sig")  # BOM, as PowerShell 5.1 writes it
    transcript = tmp_path / "out.md"
    assert cli.main(["--db", str(tmp_path / "cli.db"), "--script", str(script), "--transcript", str(transcript)]) == 0
    text = transcript.read_text(encoding="utf-8")
    assert "You: hi\nBot: Hello!" in text and "comment line" not in text and "\ufeff" not in text
