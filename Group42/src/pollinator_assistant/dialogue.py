"""Dialogue manager: frame-based slot filling with per-session state persisted in SQLite.

Every side-effecting step is reported as an Action labelled SUCCESS, SIMULATED, FAILED or
PENDING_APPROVAL, so the assistant never claims an outcome that did not happen.
"""
from __future__ import annotations

import csv
import logging
import re
from dataclasses import asdict, dataclass, field
from datetime import datetime
from pathlib import Path

from .catalogue import Catalogue
from .db import Storage
from .nlu import NLU, NLUResult
from .verification import VerificationEngine

log = logging.getLogger(__name__)

REQUIRED = ("species_id", "site_id", "observed_on", "count", "observer_id")
EDITABLE = ("species_id", "site_id", "observed_on", "observed_time", "count", "observer_id", "evidence")
SLOT_LABELS = {"species_id": "species", "site_id": "site", "observed_on": "date", "observed_time": "time",
               "count": "count", "observer_id": "observer", "evidence": "evidence", "lat": "location"}
QUESTIONS = {
    "species_id": "Which species did you see? (for example: Asian honey bee, plain tiger, lime butterfly)",
    "site_id": "Which survey site was it? Give a site code such as PUN-01 or a name such as Pashan Lake.",
    "observed_on": "On what date was it? (for example: today, yesterday, 9 December or 2026-12-09)",
    "count": "How many individuals did you count?",
    "observer_id": "Who is the observer? Give your observer ID (OBS-001 to OBS-004) or your registered name.",
}
SIDE_INTENTS = ("greet", "help", "verify_sighting", "check_duplicates", "list_sightings", "species_info",
                "observer_info", "review_decision", "export_data")
HELP_TEXT = ("I can help you with:\n"
             "  1. Report a sighting, e.g. 'I saw 5 plain tigers at Agumbe today at 10:30'\n"
             "  2. Verify a record for duplicates or implausible details, e.g. 'verify S-0004'\n"
             "  3. Find duplicates, e.g. 'check duplicates'\n"
             "  4. List records, e.g. 'show flagged sightings'\n"
             "  5. Species or observer facts, e.g. 'when is the southern birdwing active?'\n"
             "  6. Coordinator review and export, e.g. 'approve S-0004', 'export to csv'")


@dataclass
class Action:
    name: str
    status: str
    detail: str


@dataclass
class DialogueState:
    session_id: str
    task: str | None = None
    slots: dict = field(default_factory=dict)
    pending_slot: str | None = None
    ambiguities: dict = field(default_factory=dict)
    awaiting_confirmation: bool = False
    pending_review: dict | None = None
    context: dict = field(default_factory=dict)
    unknown_streak: int = 0
    turn: int = 0
    history: list = field(default_factory=list)

    def clear_task(self) -> None:
        self.task = None
        self.slots = {}
        self.pending_slot = None
        self.ambiguities = {}
        self.awaiting_confirmation = False
        self.pending_review = None

    def summary(self) -> dict:
        return {"task": self.task, "pending_slot": self.pending_slot, "slots": self.slots,
                "ambiguities": self.ambiguities, "awaiting_confirmation": self.awaiting_confirmation,
                "pending_review": self.pending_review, "turn": self.turn,
                "context": {k: v for k, v in self.context.items() if k != "last_report"}}


@dataclass
class TurnResult:
    session_id: str
    reply: str
    intent: str
    confidence: float
    nlu: dict
    actions: list[Action]
    state: dict

    def to_dict(self) -> dict:
        return {**asdict(self), "actions": [asdict(a) for a in self.actions]}


class DialogueManager:
    def __init__(self, storage: Storage, catalogue: Catalogue, nlu: NLU, engine: VerificationEngine,
                 export_dir: Path, max_message_chars: int = 500, gps_snap_km: float = 5.0):
        self.storage = storage
        self.cat = catalogue
        self.nlu = nlu
        self.engine = engine
        self.export_dir = Path(export_dir)
        self.max_chars = max_message_chars
        self.gps_snap_km = gps_snap_km

    # turn loop
    def handle(self, session_id: str, text: str) -> TurnResult:
        data = self.storage.load_session(session_id)
        st = DialogueState(**data) if data else DialogueState(session_id=session_id)
        st.turn += 1
        actions: list[Action] = []
        text = (text or "").strip()
        intent, confidence, nlu = "unknown", 0.0, {}
        if not text:
            reply = "I did not receive any text." + (self._resume(st) or " Type 'help' to see what I can do.")
        elif len(text) > self.max_chars:
            reply = f"That message is longer than {self.max_chars} characters. Please send a shorter message."
        else:
            r = self.nlu.parse(text, expecting=st.pending_slot)
            try:
                reply = self._dispatch(st, r, actions)
            except Exception as exc:  # keep the conversation alive and never report a false success
                log.exception("turn failed")
                actions.append(Action("handle_turn", "FAILED", f"Internal error ({type(exc).__name__})"))
                reply = "Something went wrong on my side, so that step did not complete. Please try again or type 'cancel'."
            intent, confidence, nlu = r.intent, r.confidence, r.to_dict()
        for a in actions:
            try:
                self.storage.log_action(session_id, a.name, a.status, a.detail)
            except Exception:
                log.exception("could not write action log")
        st.history = (st.history + [{"turn": st.turn, "user": text, "intent": intent, "bot": reply}])[-20:]
        self.storage.save_session(session_id, asdict(st))
        return TurnResult(session_id, reply, intent, confidence, nlu, actions, st.summary())

    def _dispatch(self, st: DialogueState, r: NLUResult, actions: list[Action]) -> str:
        i = r.intent
        st.unknown_streak = st.unknown_streak + 1 if i == "unknown" else 0

        if i == "cancel":
            had = st.task or st.pending_review
            st.clear_task()
            return "Cancelled. Nothing from that request was saved." if had else "There is nothing in progress to cancel."
        if i == "goodbye":
            note = " Your unfinished report was discarded and nothing was saved." if st.task else ""
            st.clear_task()
            return "Goodbye, and thank you for surveying pollinators!" + note
        if i == "delete_request":
            actions.append(Action("delete_records", "FAILED", "Declined: deleting records is not permitted from the assistant"))
            return ("I cannot delete survey records: removing data needs a coordinator with database access, so nothing "
                    "was deleted. If a record is wrong, a coordinator can say 'reject S-0004' instead." + self._resume(st))
        if i == "out_of_scope":
            return ("Sorry, that is outside what I can help with. I only handle pollinator survey records: reporting and "
                    "verifying sightings, finding duplicates, and species or observer information." + self._resume(st))

        if st.ambiguities:
            slot = next(iter(st.ambiguities))
            choice = self.nlu.resolve_choice(r.text, st.ambiguities[slot], slot)
            if choice:
                if r.intent == "unknown":  # a bare clarification answer is an inform turn
                    r.intent, r.confidence = "inform", 0.8
                    st.unknown_streak = 0
                st.slots[slot] = choice
                del st.ambiguities[slot]
                r.slots.pop(slot, None)
                r.ambiguous.pop(slot, None)
                note, err, changed = self._merge(st, r)
                return f"Got it: {self.cat.label(slot, choice)}. " + note + self._advance(st, err)
            if not r.slots and not r.errors and i not in SIDE_INTENTS:
                return "Sorry, I could not tell which one you meant. " + self._ask_ambiguity(st)

        if st.pending_review and i in ("affirm", "deny"):
            return self._apply_review(st, actions, approve_change=(i == "affirm"))

        if st.task == "report":
            if st.awaiting_confirmation and i == "affirm":
                return self._commit(st, actions)
            if st.awaiting_confirmation and i == "deny" and not r.slots:
                st.awaiting_confirmation = False
                st.pending_slot = "__change__"
                return ("No problem. What should I change? For example 'count is 4' or 'site is PUN-02'. "
                        "Say 'cancel' to discard the report.")
            if st.pending_slot == "evidence" and i in ("affirm", "deny") and "evidence" not in r.slots:
                st.slots["evidence"] = "photo" if i == "affirm" else "none"
                note = "Noted: photo evidence. " if i == "affirm" else "Noted: no evidence. "
                return note + self._advance(st)
            if i in ("affirm", "deny") and not r.slots:
                if st.pending_slot == "__change__":
                    return self._advance(st)
                return "I still need an answer to this. " + self._advance(st)
            if i in ("inform", "correct", "report_sighting") or (r.slots and i not in SIDE_INTENTS):
                note, err, changed = self._merge(st, r)
                if not changed and not err and i == "report_sighting":
                    note = "We are already working on a report. " + note
                return note + self._advance(st, err, changed)
            if i == "unknown" and st.pending_slot in QUESTIONS:
                return self._advance(st, None, [])

        handlers = {
            "greet": self._greet, "help": lambda s, r_, a: HELP_TEXT,
            "report_sighting": self._start_report, "inform": self._inform,
            "verify_sighting": self._verify_existing, "check_duplicates": self._check_duplicates,
            "list_sightings": self._list_sightings, "species_info": self._species_info,
            "observer_info": self._observer_info, "review_decision": self._review_decision,
            "export_data": self._export, "affirm": self._nothing_pending, "deny": self._nothing_pending,
            "correct": self._inform,
        }
        handler = handlers.get(i, self._fallback)
        reply = handler(st, r, actions)
        if i in SIDE_INTENTS and not (i == "review_decision" and st.pending_review):
            reply += self._resume(st)
        return reply

    # report frame
    def _merge(self, st: DialogueState, r: NLUResult) -> tuple[str, str | None, list[str]]:
        notes, changed, err_slot = [], [], None
        for slot in EDITABLE:
            if slot in r.slots:
                old, new = st.slots.get(slot), r.slots[slot]
                if old is not None and old != new:
                    notes.append(f"Updated {SLOT_LABELS[slot]} to {self._fmt(slot, new)}.")
                st.slots[slot] = new
                st.ambiguities.pop(slot, None)
                changed.append(slot)
        if "lat" in r.slots:
            site, dist = self.cat.nearest_site(r.slots["lat"], r.slots["lon"])
            if dist <= self.gps_snap_km:
                st.slots["lat"], st.slots["lon"] = r.slots["lat"], r.slots["lon"]
                if "site_id" not in r.slots:
                    st.slots["site_id"] = site
                    notes.append(f"Your GPS point is {dist:.1f} km from {self.cat.site_label(site)}, so I used that site.")
                changed.append("lat")
            else:
                notes.append(f"Those coordinates are {dist:.0f} km from the nearest registered site "
                             f"({self.cat.site_label(site)}), so I cannot use them.")
                err_slot = "site_id"
        for slot, cands in r.ambiguous.items():
            if slot not in st.slots:
                st.ambiguities[slot] = cands
        for slot, msg in r.errors.items():
            notes.append(msg[0].upper() + msg[1:] + ".")
            err_slot = "site_id" if slot == "lat" else slot
        return (" ".join(notes) + " ") if notes else "", err_slot, changed

    def _advance(self, st: DialogueState, err_slot: str | None = None, changed: list[str] | None = None) -> str:
        if st.ambiguities:
            return self._ask_ambiguity(st)
        missing = [s for s in REQUIRED if s not in st.slots]
        if missing:
            slot = err_slot if err_slot in missing else missing[0]
            prefix = ""
            if st.pending_slot == slot and changed is not None and not changed and not err_slot:
                prefix = f"I could not find a {SLOT_LABELS[slot]} in that. "
                if slot == "site_id":
                    prefix += "Registered sites: " + ", ".join(self.cat.site_label(s) for s in self.cat.sites) + ". "
            st.pending_slot = slot
            return prefix + QUESTIONS[slot]
        sp = self.cat.species[st.slots["species_id"]]
        if sp["rarity"] == "rare" and "evidence" not in st.slots:
            st.pending_slot = "evidence"
            return (f"The {sp['common_name']} is a rare species, so evidence matters. Do you have a photo, audio "
                    "recording or specimen? (photo / audio / specimen / none)")
        st.pending_slot = None
        st.awaiting_confirmation = True
        return f"Please confirm this sighting: {self._summary(st.slots)}. Shall I save and verify it? (yes / no)"

    def _ask_ambiguity(self, st: DialogueState) -> str:
        slot, cands = next(iter(st.ambiguities.items()))
        st.pending_slot = slot
        options = "; ".join(f"{n}. {self.cat.label(slot, c)}" for n, c in enumerate(cands, 1))
        return f"Which {SLOT_LABELS[slot]} do you mean? {options}. Reply with a number or a name."

    def _start_report(self, st: DialogueState, r: NLUResult, actions: list[Action]) -> str:
        st.clear_task()
        st.task = "report"
        notes = []
        ctx = st.context
        if ctx.get("observer_id") and "observer_id" not in r.slots and "observer_id" not in r.errors:
            st.slots["observer_id"] = ctx["observer_id"]
            notes.append(f"Observer {self.cat.observer_label(ctx['observer_id'])} is remembered from this session.")
        last = ctx.get("last_report")
        if "carry_over" in r.flags and last:
            reuse = ["species_id", "observed_on", "site_id"]
            if re.search(r"\bsame time\b", r.text.lower()):
                reuse.append("observed_time")
            reused = []
            for slot in reuse:
                if slot in last and slot not in r.slots and slot not in r.ambiguous and slot not in r.errors:
                    if slot == "site_id" and "lat" in r.slots:
                        continue
                    st.slots[slot] = last[slot]
                    reused.append(SLOT_LABELS[slot])
            if reused:
                notes.append(f"Reusing {', '.join(reused)} from your last report ({ctx.get('last_sighting_id')}).")
        note, err, _ = self._merge(st, r)
        return (" ".join(notes) + " " if notes else "") + note + self._advance(st, err)

    def _inform(self, st: DialogueState, r: NLUResult, actions: list[Action]) -> str:
        if any(k in r.slots or k in r.ambiguous or k in r.errors for k in (*EDITABLE, "lat")):
            return self._start_report(st, r, actions)
        if "sighting_id" in r.slots:
            return self._verify_existing(st, r, actions)
        if "status_filter" in r.slots:
            return self._list_sightings(st, r, actions)
        return self._fallback(st, r, actions)

    def _commit(self, st: DialogueState, actions: list[Action]) -> str:
        s = st.slots
        site = self.cat.sites[s["site_id"]]
        rec = {"species_id": s["species_id"], "site_id": s["site_id"], "lat": s.get("lat", site["lat"]),
               "lon": s.get("lon", site["lon"]), "observed_on": s["observed_on"],
               "observed_time": s.get("observed_time"), "count": s["count"], "observer_id": s["observer_id"],
               "evidence": s.get("evidence", "none")}
        try:
            sid = self.storage.insert_sighting(rec, st.session_id)
        except Exception as exc:
            log.exception("insert failed")
            actions.append(Action("save_sighting", "FAILED", f"Database write failed ({type(exc).__name__}); nothing was stored"))
            return ("I could not save the sighting because the database write failed, so nothing was stored. "
                    "Your details are kept: say 'yes' to try again or 'cancel' to discard them.")
        actions.append(Action("save_sighting", "SUCCESS", f"Stored as {sid}"))
        rec["id"] = sid
        st.context.update(last_sighting_id=sid, last_report=dict(s), observer_id=s["observer_id"])
        st.clear_task()
        return f"Saved as {sid}. " + self._run_verification(rec, actions)

    def _run_verification(self, rec: dict, actions: list[Action]) -> str:
        sid = rec["id"]
        current_status = rec.get("status", "submitted")
        try:
            others = self.storage.verification_history(rec["species_id"], rec["observer_id"])
            res = self.engine.verify(rec, others)
        except Exception as exc:
            log.exception("verification failed")
            actions.append(Action("verify_sighting", "FAILED", f"Verification error ({type(exc).__name__}); {sid} left unverified"))
            return "Verification could not run, so the record stays unverified for manual review."
        reviewed = rec.get("decided_by") == "coordinator"
        new_status = None if reviewed else ("pending_review" if res.flagged else "accepted")
        self.storage.update_verification(sid, res.verdict, res.score, [asdict(f) for f in res.findings], new_status)
        issues = [f.message for f in res.findings if f.severity != "info"]
        text = f"Verification verdict: {res.verdict} (score {res.score:.2f}). "
        text += ("Findings: " + " ".join(issues) + " ") if issues else \
            "All checks passed: in season, within range, normal count, no duplicates. "
        if reviewed:
            actions.append(Action("verify_sighting", "SUCCESS",
                                  f"Re-check of {sid}: {res.verdict}; coordinator decision '{current_status}' kept"))
            return text + f"Status stays '{current_status}' because a coordinator already decided it."
        if res.flagged:
            actions.append(Action("verify_sighting", "PENDING_APPROVAL",
                                  f"{sid} verdict {res.verdict}: held as pending_review until a coordinator decides"))
            if current_status != "pending_review":
                actions.append(Action("notify_coordinator", "SIMULATED",
                                      "Review alert prepared but not sent: no messaging channel in Phase I"))
            return text + f"{sid} is held for coordinator review (a coordinator can say 'approve {sid}' or 'reject {sid}')."
        actions.append(Action("verify_sighting", "SUCCESS", f"{sid} verdict PLAUSIBLE: status accepted"))
        return text + f"{sid} is accepted."

    # side tasks
    def _target_id(self, st: DialogueState, r: NLUResult) -> str | None:
        if "sighting_id" in r.slots:
            return r.slots["sighting_id"]
        if "refers_previous" in r.flags:
            return st.context.get("last_sighting_id")
        return None

    def _verify_existing(self, st: DialogueState, r: NLUResult, actions: list[Action]) -> str:
        sid = self._target_id(st, r)
        if not sid:
            return "Which sighting should I verify? Give its ID, for example S-0004, or say 'show sightings'."
        rec = self.storage.get_sighting(sid)
        if not rec:
            actions.append(Action("verify_sighting", "FAILED", f"{sid} not found"))
            return f"I could not find sighting {sid}, so nothing was checked. Say 'show sightings' to see valid IDs."
        st.context["last_sighting_id"] = sid
        head = f"{sid}: {self._summary(rec)}. Current status: {rec['status']}. "
        return head + self._run_verification(rec, actions)

    def _check_duplicates(self, st: DialogueState, r: NLUResult, actions: list[Action]) -> str:
        sid = self._target_id(st, r)
        if sid:
            rec = self.storage.get_sighting(sid)
            if not rec:
                actions.append(Action("duplicate_check", "FAILED", f"{sid} not found"))
                return f"I could not find sighting {sid}, so no duplicate check was run."
            res = self.engine.verify(rec, self.storage.verification_history(rec["species_id"], rec["observer_id"]))
            dups = [f.message for f in res.findings if f.code in ("DUPLICATE_SAME_OBSERVER", "POSSIBLE_DOUBLE_COUNT")]
            actions.append(Action("duplicate_check", "SUCCESS", f"{len(dups)} candidate(s) for {sid}"))
            if not dups:
                return f"No duplicate candidates for {sid} within {self.engine.radius_km:g} km and {self.engine.window_hours:g} h."
            return f"Duplicate candidates for {sid}: " + " ".join(dups)
        pairs = self.engine.duplicate_pairs(self.storage.list_sightings(limit=100000))
        actions.append(Action("duplicate_scan", "SUCCESS", f"{len(pairs)} near-duplicate pair(s) found"))
        if not pairs:
            return "No near-duplicate pairs found across all sightings."
        lines = [f"  {a} and {b}: {d} km apart, {'same observer (likely duplicate)' if same else 'different observers (possible double count)'}"
                 for a, b, d, same in pairs]
        return f"I found {len(pairs)} near-duplicate pair(s):\n" + "\n".join(lines)

    def _list_sightings(self, st: DialogueState, r: NLUResult, actions: list[Action]) -> str:
        status = r.slots.get("status_filter")
        rows = self.storage.list_sightings(status=status, species_id=r.slots.get("species_id"),
                                           site_id=r.slots.get("site_id"), observed_on=r.slots.get("observed_on"))
        actions.append(Action("list_sightings", "SUCCESS", f"{len(rows)} record(s) returned"))
        scope = f" with status {status}" if status else ""
        if not rows:
            return f"No sightings found{scope}."
        lines = [f"  {s['id']} | {s['observed_on']} {s['observed_time'] or 'time n/a'} | {s['count']} x "
                 f"{self.cat.species[s['species_id']]['common_name']} | {s['site_id']} | {s['observer_id']} | "
                 f"{s['status']} ({s['verdict'] or 'unverified'})" for s in rows[:15]]
        more = f"\n  ...and {len(rows) - 15} more" if len(rows) > 15 else ""
        return f"{len(rows)} sighting(s){scope}:\n" + "\n".join(lines) + more

    def _species_info(self, st: DialogueState, r: NLUResult, actions: list[Action]) -> str:
        ids = [r.slots["species_id"]] if "species_id" in r.slots else r.ambiguous.get("species_id", [])
        if not ids:
            return "Which species? I know: " + ", ".join(sp["common_name"] for sp in self.cat.species.values()) + "."
        lines = []
        for sid in ids:
            sp = self.cat.species[sid]
            lo, hi = sp["elevation_m"]
            a, b = sp["active_hours"]
            lines.append(f"{self.cat.species_label(sid)}: {sp['rarity']} {sp['group']}. Active months: "
                         f"{Catalogue.months_text(sp['active_months'])}. Range: {', '.join(sp['regions'])}. "
                         f"Elevation {lo} to {hi} m. Active {a:02d}:00 to {b:02d}:00. "
                         f"Usual maximum per survey: {sp['max_count']}.")
        return "\n".join(lines)

    def _observer_info(self, st: DialogueState, r: NLUResult, actions: list[Action]) -> str:
        oid = r.slots.get("observer_id") or st.context.get("observer_id")
        if not oid:
            return "Which observer? Give an ID such as OBS-003."
        o = self.cat.observers[oid]
        return (f"{self.cat.observer_label(oid)}: {o['level']} observer, reliability {o['reliability']:.2f}, "
                f"{o['surveys_completed']} surveys completed. Reliability below 0.60 adds a review flag for "
                "uncommon and rare species.")

    def _review_decision(self, st: DialogueState, r: NLUResult, actions: list[Action]) -> str:
        decision = "approve" if re.search(r"\b(approve|accept)\b", r.text.lower()) else "reject"
        sid = self._target_id(st, r)
        if not sid:
            return f"Which sighting should I {decision}? Give its ID, for example S-0004."
        rec = self.storage.get_sighting(sid)
        if not rec:
            actions.append(Action(f"{decision}_sighting", "FAILED", f"{sid} not found"))
            return f"I could not find sighting {sid}, so nothing was changed."
        if rec["status"] != "pending_review":
            actions.append(Action(f"{decision}_sighting", "FAILED", f"{sid} is '{rec['status']}', not pending_review"))
            return f"{sid} is '{rec['status']}', not waiting for review, so nothing was changed."
        st.pending_review = {"sighting_id": sid, "decision": decision}
        st.context["last_sighting_id"] = sid
        new = "accepted" if decision == "approve" else "rejected"
        return (f"{sid}: {self._summary(rec)}; verdict {rec['verdict'] or 'unverified'} (score {rec['score'] or 0:.2f}). "
                f"{decision.capitalize()} it and set the status to '{new}'? (yes / no)")

    def _apply_review(self, st: DialogueState, actions: list[Action], approve_change: bool) -> str:
        sid, decision = st.pending_review["sighting_id"], st.pending_review["decision"]
        st.pending_review = None
        if not approve_change:
            return f"Okay, {sid} was left unchanged."
        new = "accepted" if decision == "approve" else "rejected"
        try:
            ok = self.storage.set_status(sid, new)
        except Exception as exc:
            ok = False
            log.exception("status update failed: %s", exc)
        if not ok:
            actions.append(Action(f"{decision}_sighting", "FAILED", f"Could not update {sid}"))
            return f"I could not update {sid}, so its status is unchanged."
        actions.append(Action(f"{decision}_sighting", "SUCCESS", f"{sid} status set to {new}"))
        return f"Done: {sid} is now '{new}'."

    def _export(self, st: DialogueState, r: NLUResult, actions: list[Action]) -> str:
        status = r.slots.get("status_filter") or "accepted"
        rows = self.storage.list_sightings(status=status, limit=100000)
        target = r.slots.get("external_target")
        if target:
            actions.append(Action(f"upload_{target.lower()}", "SIMULATED",
                                  f"Would upload {len(rows)} {status} record(s) to {target}; no connection in Phase I, nothing sent"))
            return (f"Uploading to {target} is simulated in this phase: {len(rows)} {status} record(s) would be sent, "
                    "but no data left this machine. Say 'export to csv' for a real local export.")
        try:
            self.export_dir.mkdir(parents=True, exist_ok=True)
            path = self.export_dir / f"sightings_{status}_{datetime.now():%Y%m%d_%H%M%S}.csv"
            cols = ["id", "species_id", "site_id", "lat", "lon", "observed_on", "observed_time", "count",
                    "observer_id", "evidence", "status", "verdict", "score"]
            with path.open("w", newline="", encoding="utf-8") as fh:
                writer = csv.DictWriter(fh, fieldnames=cols, extrasaction="ignore")
                writer.writeheader()
                writer.writerows(rows)
        except OSError as exc:
            actions.append(Action("export_csv", "FAILED", f"Could not write the export file ({type(exc).__name__})"))
            return "I could not write the export file, so no export was produced."
        shown = f"{self.export_dir.name}/{path.name}"
        actions.append(Action("export_csv", "SUCCESS", f"Wrote {len(rows)} row(s) to {shown}"))
        return f"Exported {len(rows)} {status} sighting(s) to {shown}."

    def _greet(self, st: DialogueState, r: NLUResult, actions: list[Action]) -> str:
        return ("Hello! I am PolliCheck, the pollinator survey verification assistant. I can log a sighting, check it "
                "for duplicates or implausible details, and answer species or observer questions. What would you like to do?")

    def _nothing_pending(self, st: DialogueState, r: NLUResult, actions: list[Action]) -> str:
        return "There is nothing waiting for a yes or no right now. Type 'help' to see what I can do."

    def _fallback(self, st: DialogueState, r: NLUResult, actions: list[Action]) -> str:
        if st.unknown_streak >= 2:
            return "I am still not sure what you need. " + HELP_TEXT + self._resume(st)
        return ("Sorry, I did not understand that. You can say things like 'I saw 5 plain tigers at Agumbe today', "
                "'verify S-0004' or 'show flagged sightings'." + self._resume(st))

    # formatting
    def _resume(self, st: DialogueState) -> str:
        if st.pending_review:
            return f" (Still waiting for yes or no on the review of {st.pending_review['sighting_id']}.)"
        if st.task != "report":
            return ""
        if st.awaiting_confirmation:
            return f" Back to your report: {self._summary(st.slots)}. Shall I save and verify it? (yes / no)"
        if st.ambiguities:
            return " Back to your report: " + self._ask_ambiguity(st)
        if st.pending_slot in QUESTIONS:
            return " Back to your report: " + QUESTIONS[st.pending_slot]
        return " Back to your report: " + self._advance(st)

    def _fmt(self, slot: str, value) -> str:
        return self.cat.label(slot, value) if slot in ("species_id", "site_id", "observer_id") else str(value)

    def _summary(self, s: dict) -> str:
        text = (f"{s['count']} x {self.cat.species_label(s['species_id'])} at {self.cat.site_label(s['site_id'])} "
                f"on {s['observed_on']}")
        if s.get("observed_time"):
            text += f" at {s['observed_time']}"
        text += f", observer {self.cat.observer_label(s['observer_id'])}, evidence: {s.get('evidence') or 'none given'}"
        return text
