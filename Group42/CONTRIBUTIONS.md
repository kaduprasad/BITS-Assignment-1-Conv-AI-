# Contribution matrix: Group 42

**Prasad Pralhad Kadu (coordinator) built, tested, demonstrated and narrated all modules.** The other three members
did not respond during Phase I, so their contribution fields are marked "-". Their names and registration numbers are
kept so the group is identified as registered. The video timestamp is a placeholder until the Stream recording is
made; commit IDs are in the GitHub repository history.

| Member | BITS ID | Contribution | Module owned | Files | Tests and evidence | Video segment |
|---|---|---|---|---|---|---|
| Prasad Pralhad Kadu (coordinator) | 2025aa05195 | 100% | All modules: NLU, dialogue manager, CLI, verification engine, catalogue and data, SQLite storage, FastAPI server, configuration, evidence tooling, report | All files in `src/`, `tests/`, `scripts/` | All 82 tests, transcripts T1 to T6, CLI demo, metrics, screenshots, report | 00:00 to 00:00 (placeholder) |
| Kongal Shivkumar | 2025aa05924 | - | - | - | - | - |
| Manthena Sai Mani Koteswara Rao | 2024ad05067 | - | - | - | - | - |
| Prabhat Tomar | 2025aa05851 | - | - | - | - | - |

## Key functions and classes shown in the video

| Module | Functions and classes |
|---|---|
| Dialogue and CLI | `DialogueManager.handle`, `DialogueState`, `TurnResult`, slot filling and confirmation, `_run_verification`, coordinator commands, `cli.main` (script replay) |
| NLU | `NLU.parse`, `NLU.resolve_choice`, `EntityIndex.match`, `normalize`, date, time and count extraction |
| Verification | `VerificationEngine.verify`, `is_near_duplicate`, `travel_conflict`, `duplicate_pairs`, `month_distance`, `Catalogue`, `haversine_km` |
| Storage and API | `Storage` (sightings, sessions, `verification_history`, `log_action`), `create_app` and its endpoints, `build_services`, `seed_demo_data`, `Settings` and `get_settings` |

## Technical challenges and resolutions (all handled by Prasad)

| Module | Challenge | Resolution |
|---|---|---|
| Dialogue and CLI | Answers to clarifying questions such as "the first one" were classified as `unknown`, which inflated the fallback counter and showed a misleading intent. The CLI also crashed on script files saved by PowerShell (UTF-8 BOM) and on characters the Windows console cannot encode. | The turn intent is read after dispatch, so a resolved clarification is reported as `inform` and resets the fallback counter. The CLI reads scripts as `utf-8-sig` and reconfigures stdout with `errors="replace"`; a regression test replays a BOM script. |
| NLU | "honey bees" matches three species and "Vetal Hill" could be guessed wrongly; forcing a best guess would save wrong data, and treating every short reply as a choice broke new reports. | Alias collisions return a candidate list so the dialogue asks a clarifying question instead of guessing; `resolve_choice` only interprets short replies (four words or fewer) by ordinal, number or name. |
| Verification | The scripted CLI demo showed that one observer could report at Bengaluru and at Pune in the same minute and both records were accepted, because duplicate checks only compared the same species. | Added the `IMPOSSIBLE_TRAVEL` rule: the history now includes every record of the same observer, and a pair is flagged when the implied speed exceeds `PHV_MAX_TRAVEL_KMH` (default 60) with a 15 minute slack. Five unit tests and a dialogue test cover it. |
| Storage and API | Recorded transcripts and tests changed with the wall clock date ("today", season checks), so evidence could not be reproduced on another day. | Added the `PHV_TODAY` setting and a `today` provider injected through `build_services`; tests, the evidence server and the CLI demo all pin 2026-12-10 and use a fresh SQLite file. |

## Individual contribution declaration

I declare that the identified contributions are accurate, the code and evaluation evidence are authentic, and I can
explain and reproduce the work.

| # | Member | Registration No. | Owned source files and tasks | Contribution | Commit IDs and evidence | Signature and date |
|---|---|---|---|---|---|---|
| 1 | Prasad Pralhad Kadu | 2025aa05195 | All source files, tests, evaluation sets, scripts, report | 100% | GitHub commit history | Signed in the report PDF, 11 December 2026 |
| 2 | Kongal Shivkumar | 2025aa05924 | - | - | - | - |
| 3 | Manthena Sai Mani Koteswara Rao | 2024ad05067 | - | - | - | - |
| 4 | Prabhat Tomar | 2025aa05851 | - | - | - | - |
