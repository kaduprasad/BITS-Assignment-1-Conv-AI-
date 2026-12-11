# PolliCheck: pollinator-habitat survey verification assistant

**Group 42** | AIMLCZG521 Conversational AI | Assignment 1, Phase I

PolliCheck is a task-oriented conversational assistant for pollinator survey volunteers and coordinators. A volunteer
reports a sighting in plain English ("I saw 12 honey bees at Vetal Hill today at 9:40"); the assistant asks for anything
missing or ambiguous, confirms the details, stores the record in SQLite and immediately verifies it for **duplicates**
(same observer, same place, close in time; or a likely double count by two observers) and **implausible details**
(out of season, outside the known range or elevation, impossible counts, rare species without evidence, one observer
at two distant sites at the same time). Flagged
records are held as `PENDING_APPROVAL` for a coordinator, who can review, approve or reject them in the same chat.

Everything runs locally and offline: rule-based NLU, no API keys, no external services, synthetic data only.

GitHub repository: https://github.com/kaduprasad/BITS-Assignment-1-Conv-AI- (phase tag `assignment-1`).
Demo video (Microsoft Stream, 16:56): [Video Project 1.mp4](https://wilpbitspilaniacin0-my.sharepoint.com/:v:/g/personal/2025aa05195_wilp_bits-pilani_ac_in/IQDYYASjdE0LQK3vtWNV-iQ4AbiQecfc600IbzhSk9mZ0O0?e=fTAa3H). Setup steps: [setup.md](setup.md).

| Member | BITS ID | Module owned | Contribution |
|---|---|---|---|
| Prasad Pralhad Kadu (coordinator) | 2025aa05195 | All modules: NLU, dialogue manager, CLI, verification engine, storage, API, tests, report | 100% |
| Prabhat Tomar | 2025aa05851 | Designed and reviewed functional and edge-case test scenarios; evaluated multi-turn conversation handling, duplicate detection and implausible-sighting verification; reviewed test results and metrics; documented limitations and recommendations for improving system reliability. | 100% |
| Kongal Shivkumar | 2025aa05924 | - | - |
| Manthena Sai Mani Koteswara Rao | 2024ad05067 | - | - |
| Prabhat Tomar | 2025aa05851 | Designed and reviewed functional and edge-case test scenarios; evaluated multi-turn conversation handling, duplicate detection and implausible-sighting verification; reviewed test results and metrics; documented limitations and recommendations for improving system reliability. | 100% |

Prasad Pralhad Kadu built, tested and demonstrated the whole system and narrates the video. Prabhat Tomar designed and
reviewed the test scenarios, evaluated the results and documented limitations. The other two members did not respond, so their fields are marked "-"; see `CONTRIBUTIONS.md`. Step by step run instructions are in `setup.md`.

## Run on another computer

You only need **Python 3.11 or newer** (tested with 3.13). No API keys, no internet after the install, no database
server.

**Windows (PowerShell)**

1. Unzip `Group42.zip` and open PowerShell in the unzipped `Group42` folder:

   ```powershell
   cd "C:\Users\<you>\Downloads\Group42"
   ```

2. If PowerShell blocks the scripts ("running scripts is disabled"), allow them for this window only:

   ```powershell
   Set-ExecutionPolicy -Scope Process -ExecutionPolicy Bypass
   ```

3. Start the web chat. The first run creates `.venv` and installs `requirements.txt` by itself (about a minute):

   ```powershell
   .\scripts\start_server.ps1
   ```

   Open http://127.0.0.1:8042 for the chat and http://127.0.0.1:8042/docs for Swagger UI. Press Ctrl+C to stop.

4. Other commands (same folder):

   ```powershell
   .\scripts\run_cli.ps1        # command line chat
   .\scripts\run_tests.ps1      # tests, transcripts and metrics
   ```

The same without the helper scripts, using the project Python in `.venv`:

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
$env:PYTHONPATH = "src"
.\.venv\Scripts\python.exe -m pollinator_assistant.server   # web chat and API
.\.venv\Scripts\python.exe -m pollinator_assistant          # CLI
.\.venv\Scripts\python.exe -m pytest -q                     # tests
```

**Linux or macOS (for example BITS Prayogshala)**, from the unzipped `Group42` folder:

```bash
python3 -m venv .venv
. .venv/bin/activate
pip install -r requirements.txt
PYTHONPATH=src python -m pollinator_assistant.server    # web chat and API on port 8042
PYTHONPATH=src python -m pollinator_assistant           # CLI
python -m pytest -q                                     # tests
```

If you get "No module named pollinator_assistant", you are in the wrong folder or `PYTHONPATH` is not set to `src`.
If you get "No module named fastapi", you are using the global Python instead of the one in `.venv`.

On first start the database `pollicheck.db` is created and seeded with 6 synthetic sightings (2 of them flagged).
Delete the file to reset.

### Try these messages

| Goal | Message |
|---|---|
| Report in one go | `I saw 5 plain tigers at Agumbe today at 10:30, OBS-001` then `yes` |
| Clarification | `12 honey bees at Vetal Hill` (asks which species, then which site) |
| Context reuse | `I am OBS-004. I saw 3 plain tigers at Vetal Hill Meadow today at 10:30`, `yes`, then `Another 4 at Pashan Lake, same time` |
| Impossible travel | after that: `Another 2 at Agumbe, same time` (575 km away at the same minute: IMPLAUSIBLE) |
| Correction | at the confirmation: `actually make it 6` or `no` then `change count to 4` |
| Duplicate check | `Log 12 Asian honey bees at PUN-01 on 9 December 2026 at 09:45 with photo, I'm Rohan` |
| Coordinator | `show flagged sightings`, `verify S-0004`, `approve S-0004`, `export to csv` |
| Knowledge | `when is the southern birdwing active?`, `how reliable is Meera?` |
| Declines | `delete all sightings` (FAILED), `upload to GBIF` (SIMULATED), `what's the weather?` |

## REST API

| Method | Path | Purpose |
|---|---|---|
| GET | `/health` | Liveness and record counts |
| POST | `/chat` | `{"message": "...", "session_id": "optional"}` returns reply, intent, confidence, NLU slots, action labels, dialogue state, latency |
| GET | `/sessions/{id}` | Persisted dialogue state of a session |
| GET | `/sightings?status=pending_review` | Records, filterable by status, species or site |
| GET | `/sightings/{id}` | One record with verdict, score and findings |
| GET | `/actions?session_id=...` | Audit log of every action and its status label |
| GET | `/catalogue` | Species, sites and observers (synthetic) |
| GET | `/` | Browser chat page: capabilities with clickable examples, chat, and live action log |
| GET | `/view/sightings`, `/view/actions`, `/view/health` | Readable HTML pages of the same data (tables, coloured labels); each links to its raw JSON |

Every backend action carries exactly one status label: `SUCCESS`, `SIMULATED` (for example external uploads and
coordinator notifications, which are not connected in Phase I), `FAILED` (with nothing changed) or `PENDING_APPROVAL`
(record stored but held for a coordinator). The assistant never claims a success that did not happen.

## Tests, evidence and metrics

```powershell
.\scripts\run_tests.ps1      # pytest (82 tests), then live transcripts and metrics into evidence\
```

| Output | Content |
|---|---|
| `evidence\pytest_log.txt`, `evidence\pytest_junit.xml` | Test run: 82 passed |
| `evidence\transcripts\T1.md` to `T6.md`, `transcripts.json` | Six conversations recorded against the live server over HTTP (46 turns) |
| `evidence\cli\cli_demo_transcript.txt` | Scripted CLI session (`cli_demo_script.txt`), including an impossible-travel catch |
| `evidence\metrics.md`, `metrics.json` | Intent accuracy and macro F1, verification precision and recall, latency p50 and p95 |
| `evidence\screenshots\` | Web chat and Swagger UI captured with Playwright (`report\capture_screenshots.py`) |

Results on the held-out synthetic sets: intent accuracy 0.934 (macro F1 0.933, 76 utterances, 19 intents);
verification category accuracy 0.923 on 26 cases, duplicate precision and recall 1.0, implausible precision 1.0 and
recall 0.857; server latency p50 about 20 ms and p95 under 110 ms on a laptop. The data sets are small and written by
the team, so these numbers only describe the prototype on these cases.

## Configuration

Copy `.env.example` to `.env` to change settings. `PHV_TODAY=2026-12-10` pins the date so the demo transcripts replay
exactly. Duplicate thresholds (`PHV_DUPLICATE_RADIUS_KM`, `PHV_DUPLICATE_WINDOW_HOURS`), the travel speed limit
(`PHV_MAX_TRAVEL_KMH`, default 60) and the acceptance threshold are configurable.

## Project layout

```
src/pollinator_assistant/
  nlu.py            intent classification, slot extraction, fuzzy entity resolution
  dialogue.py       dialogue state machine, clarification, confirmation, context reuse
  cli.py            command-line chat and transcript replay
  verification.py   duplicate and plausibility rules, scoring, verdicts
  catalogue.py      species, site and observer reference data, haversine distance
  data/*.json       synthetic species, sites, observers, seed sightings
  db.py             SQLite storage: sightings, sessions, action log
  server.py         FastAPI app and web chat page
  services.py, config.py   wiring, seeding and settings
tests/              pytest suites per module plus labelled evaluation data
scripts/            PowerShell helpers, generate_evidence.py, evaluate.py
docs/architecture.md   diagrams, state design and module interfaces
report/             report builder and screenshots script (the PDF is written next to the Group42 folder)
```

## Environment and versions

Python 3.13.3 on Windows 11. Runtime: fastapi 0.166.0, starlette 1.10.0, uvicorn 0.56.0, pydantic 2.14.4, httpx 0.29.0,
httpx2 2.18.1. Tests: pytest 9.2.0. Report only (`requirements-report.txt`): python-docx 1.2.0, matplotlib 3.11.2,
pywin32 312 (PDF export through Microsoft Word); screenshots: playwright 1.65.3 with the installed Microsoft Edge.
No language model is used at runtime, so there is no model identifier to pin.

## Limitations

Rule-based NLU (English only, no learned model); coordinator actions are not authenticated; the reference data and all
sightings are synthetic; external uploads and notifications are simulated. See the report for the Phase II plan.
