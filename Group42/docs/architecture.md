# PolliCheck architecture (Group 42)

## High-level view

```mermaid
flowchart LR
  V[Volunteer / coordinator] -->|text| UI[Web chat page, CLI, or any HTTP client]
  UI -->|POST /chat| API[FastAPI server]
  API --> DM[Dialogue manager]
  DM --> NLU[Rule-based NLU]
  NLU --> CAT[(Catalogue: species, sites, observers JSON)]
  DM --> VE[Verification engine]
  VE --> CAT
  DM --> DB[(SQLite: sightings, sessions, action_log)]
  VE -.reads history.-> DB
  DM -->|reply + action labels| API --> UI
```

## Pipeline for one turn

1. **Input guard** (dialogue): empty text and messages over 500 characters are answered politely without parsing.
2. **NLU** (`NLU.parse(text, expecting)`): normalise, extract IDs, site codes, coordinates, date, time and count, then
   match species, site and observer names against aliases (exact, then fuzzy at 0.86 similarity). Generic terms such as
   "honey bee" or "Vetal Hill" produce an ambiguity list instead of a guess. Intent is chosen by ordered rules; the
   `expecting` slot lets a bare answer like "3" or "meadow" be read as that slot.
3. **Dialogue policy** (`DialogueManager.handle`): load session state, resolve pending clarifications, merge slots,
   handle corrections and side questions, choose the next question or action, save state.
4. **Backend action**: store, verify, review, list, export or decline; every action gets one status label.
5. **Response**: reply text, intent and confidence, NLU output, action labels, compact state and latency.

## Data flow for a report

```mermaid
sequenceDiagram
  participant U as User
  participant D as Dialogue manager
  participant N as NLU
  participant S as SQLite
  participant V as Verifier
  U->>D: "12 honey bees at Vetal Hill"
  D->>N: parse(text, expecting=species_id)
  N-->>D: count=12, species ambiguous (3), site ambiguous (2)
  D-->>U: Which species do you mean? 1, 2, 3
  U->>D: "the asian one" ... "OBS-002"
  D-->>U: Please confirm ... (yes / no)
  U->>D: yes
  D->>S: insert_sighting -> S-0007   [SUCCESS]
  D->>S: verification_history(species, observer)
  D->>V: verify(record, history)
  V-->>D: verdict, score, findings
  D->>S: update_verification(status accepted or pending_review)
  D-->>U: verdict and reasons [SUCCESS or PENDING_APPROVAL]
```

## Dialogue state design

State is a JSON document per session in the `sessions` table, so a conversation survives a server restart.

| Field | Meaning |
|---|---|
| `task` | `report` while a sighting is being collected, otherwise empty |
| `slots` | species_id, site_id, observed_on, observed_time, count, observer_id, evidence |
| `pending_slot` | the slot the last question asked for (passed to NLU as `expecting`), or `__change__` after "no" |
| `ambiguities` | slot to candidate list, asked one at a time |
| `awaiting_confirmation` | the summary has been shown and a yes or no is expected |
| `pending_review` | an approve or reject waiting for confirmation |
| `context` | remembered observer, last sighting id, last report (for "another one", "same time", "it") |
| `unknown_streak` | consecutive misunderstood turns; 2 or more shows the menu |
| `history` | the last 20 turns |

```mermaid
stateDiagram-v2
  [*] --> Idle
  Idle --> Collecting: report intent / slots
  Collecting --> Clarifying: ambiguous entity
  Clarifying --> Collecting: choice resolved
  Collecting --> Collecting: ask next missing slot
  Collecting --> Confirming: all required slots
  Confirming --> Collecting: "no" / correction
  Confirming --> Verifying: "yes"
  Verifying --> Idle: SUCCESS or PENDING_APPROVAL
  Idle --> ReviewConfirm: approve / reject S-xxxx
  ReviewConfirm --> Idle: yes / no
  Collecting --> Idle: cancel / bye
  Collecting --> Collecting: side question answered, then "Back to your report"
```

Required slots: species, site, date, count, observer. Time is optional; evidence is asked only for rare species.

## Verification rules

| Code | Severity | Rule |
|---|---|---|
| OUT_OF_SEASON | critical | month is 2 or more months from the active window (circular) |
| SHOULDER_SEASON | warning | 1 month outside the window |
| OUT_OF_RANGE | critical | site region not in the species range |
| ELEVATION_MISMATCH | warning | site elevation outside the species band |
| IMPLAUSIBLE_COUNT / HIGH_COUNT | critical / warning | count above 5x / 1x the usual survey maximum |
| OUTSIDE_ACTIVE_HOURS | warning | time outside the daily activity window |
| RARE_WITHOUT_EVIDENCE | warning | rare species without photo, audio or specimen |
| UNKNOWN_OBSERVER | warning | observer ID not in the register |
| LOW_RELIABILITY_OBSERVER | info (common species) or warning | observer reliability below 0.6 |
| DUPLICATE_SAME_OBSERVER | critical | same species and observer within 1 km and 2 h (same day if no time) |
| POSSIBLE_DOUBLE_COUNT | warning | same species, different observer, same window |
| IMPOSSIBLE_TRAVEL | critical | same observer (any species) at two sites whose distance needs travel faster than 60 km/h, with a 15 minute slack; only when both records have a time |

The verifier compares a new record with the non-rejected history returned by `Storage.verification_history`: every
record of the same species (duplicate and double count rules) plus every record of the same observer (travel rule).

Score = (1 minus 0.45 per critical minus 0.15 per warning, plus 0.05 with evidence) x (0.7 + 0.3 x reliability).
Verdict: LIKELY_DUPLICATE, IMPLAUSIBLE, NEEDS_REVIEW (rare without evidence, double count, unknown observer, or score
below 0.70) or PLAUSIBLE. Only PLAUSIBLE records are auto-accepted; everything else is `PENDING_APPROVAL`.

## Module interfaces

| Module | Interface |
|---|---|
| `nlu.py` | `NLU(catalogue, today).parse(text, expecting=None) -> NLUResult(intent, confidence, slots, ambiguous, errors, flags)`; `NLU.resolve_choice(text, candidates, kind) -> id or None` |
| `dialogue.py` | `DialogueManager(storage, catalogue, nlu, engine, export_dir).handle(session_id, text) -> TurnResult(reply, intent, confidence, nlu, actions[Action(name, status, detail)], state)` |
| `verification.py` | `VerificationEngine(catalogue, radius_km, window_hours, accept_threshold, max_travel_kmh).verify(record, existing) -> VerificationResult(verdict, score, findings, duplicate_of, related, flagged)`; `duplicate_pairs(sightings)` |
| `catalogue.py` | `Catalogue.load()`, `haversine_km`, `nearest_site(lat, lon)`, label helpers |
| `db.py` | `Storage(path)`: `insert_sighting`, `update_verification`, `set_status`, `get_sighting`, `list_sightings`, `verification_history`, `load_session`, `save_session`, `log_action`, `list_actions` |
| `server.py` | `create_app(settings, today) -> FastAPI` with the endpoints listed in the README |

## Technology decisions

| Need | Choice | Why | Alternative considered |
|---|---|---|---|
| Language understanding | Rules, regex and difflib fuzzy matching over a curated alias list | Deterministic, explainable, offline, no keys; the domain vocabulary is small and closed | spaCy or Rasa NLU (needs training data); LLM API (cost, keys, non-deterministic) |
| Dialogue management | Hand-written frame-based state machine | Slot filling with confirmation fits the task; every transition is testable | Rasa Core, LangGraph |
| Verification | Transparent rule engine with a weighted score | Coordinators need reasons, not a black box | Anomaly detection model (no real training data in Phase I) |
| Storage | SQLite (stdlib `sqlite3`) | Suggested stack, zero setup, single file | PostgreSQL |
| Interface | FastAPI plus a CLI and a single-file web page | Typed validation, Swagger docs, easy testing with TestClient | Flask, Streamlit |
| Testing | pytest, TestClient, labelled JSON evaluation sets | Fast and reproducible | Manual testing only |
