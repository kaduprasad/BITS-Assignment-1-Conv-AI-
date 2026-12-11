# PolliCheck setup: run it on your own computer

PolliCheck is a chat assistant for pollinator (bee and butterfly) survey volunteers. You type a sighting in plain
English, it asks for anything missing, saves the record and checks it for duplicates and mistakes.

Everything runs on your laptop. No internet (after the install), no API keys and no database server are needed.

## 1. What you need

* **Python 3.11 or newer** (tested with 3.13.3). Check it with `python --version`.
  On Windows, tick "Add python.exe to PATH" when you install Python from python.org.
* About 100 MB of free disk space for the packages.

## 2. Get the code

Unzip `Group42.zip`, or clone the GitHub repository https://github.com/kaduprasad/BITS-Assignment-1-Conv-AI-
with `git clone https://github.com/kaduprasad/BITS-Assignment-1-Conv-AI-.git`. Then open a terminal **inside the `Group42` folder**.
This folder has `requirements.txt`, `setup.md`, `src`, `tests` and `scripts` in it.

```powershell
cd "C:\Users\<you>\Downloads\Group42"
```

## 3. Install (one time only)

**Windows (PowerShell)**

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
```

**Linux or macOS**

```bash
python3 -m venv .venv
. .venv/bin/activate
pip install -r requirements.txt
```

This makes a private Python folder called `.venv` and installs FastAPI, Uvicorn, Pydantic, httpx and pytest into it.

## 4. Start the web chat

**Windows (PowerShell)**

```powershell
$env:PYTHONPATH = "src"
.\.venv\Scripts\python.exe -m pollinator_assistant.server
```

**Linux or macOS**

```bash
PYTHONPATH=src python -m pollinator_assistant.server
```

Then open these pages in your browser:

| Page | Address |
|---|---|
| Web chat | http://127.0.0.1:8042 |
| API test page (Swagger) | http://127.0.0.1:8042/docs |
| Health check | http://127.0.0.1:8042/health |

Press **Ctrl+C** in the terminal to stop the server.

The web chat has three columns:

* **Left, What I can do:** the 7 capabilities, each with example messages. Click an example to send it.
* **Centre, Chat:** the conversation. Under each answer you see the action labels and a small line with the
  intent, confidence and time in milliseconds. **New chat** starts a fresh session.
* **Right, Live log:** each turn with its actions, newest first, and how many actions were saved in the database
  for this session.

The links at the top right open readable pages: Sightings (a table with filters, coloured verdicts and each reason), Action log (newest first, with label counts) and Health (record counts), plus the API page. Each page has a Raw JSON link if you want the plain data.

On the first start the file `pollicheck.db` is created with 6 sample sightings (2 of them flagged). Delete this file
to start again from a clean state.

**Shortcut on Windows:** the helper script does steps 3 and 4 for you (it creates `.venv` if it is missing):

```powershell
Set-ExecutionPolicy -Scope Process -ExecutionPolicy Bypass   # only if scripts are blocked
.\scripts\start_server.ps1
```

## 5. Try these messages in the chat

| What it shows | Type this |
|---|---|
| Report in one go | `I saw 5 plain tigers at Agumbe today at 10:30, OBS-001` then `yes` |
| It asks when unclear | `12 honey bees at Vetal Hill` (it asks which species, then which site) |
| It remembers context | `I am OBS-004. I saw 3 plain tigers at Vetal Hill Meadow today at 10:30`, `yes`, then `Another 4 at Pashan Lake, same time` |
| Correction | at the confirmation: `actually make it 6` |
| Duplicate check | `Log 12 Asian honey bees at PUN-01 on 9 December 2026 at 09:45 with photo, I'm Rohan` then `yes` |
| Coordinator review | `show flagged sightings`, `approve S-0004`, `export to csv` |
| Safe refusals | `delete all sightings`, `what's the weather?` |

To get exactly the same answers as the report and the video, pin the demo date before starting the server:

```powershell
$env:PHV_TODAY = "2026-12-10"            # Windows
```

```bash
export PHV_TODAY=2026-12-10              # Linux or macOS
```

## 6. Command line chat (optional)

```powershell
$env:PYTHONPATH = "src"
.\.venv\Scripts\python.exe -m pollinator_assistant
```

Type `quit` to leave. On Linux or macOS: `PYTHONPATH=src python -m pollinator_assistant`.

## 7. Run the tests (optional)

```powershell
.\.venv\Scripts\python.exe -m pytest -q
```

Expected result: `82 passed`. On Linux or macOS: `python -m pytest -q`.

`.\scripts\run_tests.ps1` runs the tests and also refreshes the transcripts and metrics in `evidence\`.

## 8. Settings (optional)

Copy `.env.example` to `.env` to change the port, the database file, the duplicate distance and time window, the
travel speed limit or the pinned date. No secrets are needed.

## 9. If something goes wrong

| Message | Fix |
|---|---|
| `No module named pollinator_assistant` | You are not in the `Group42` folder, or `PYTHONPATH` is not set to `src`. |
| `No module named fastapi` | You used the global `python`. Use `.\.venv\Scripts\python.exe` (or activate `.venv`). |
| `running scripts is disabled on this system` | Run `Set-ExecutionPolicy -Scope Process -ExecutionPolicy Bypass` in that window. |
| `address already in use` (port 8042) | Another server is still running. Close it, or set `$env:PHV_PORT = "8043"` and open that port. |
| Strange old records in the chat | Stop the server, delete `pollicheck.db`, start again. |

## 10. How the app works (short version)

1. **You type** a message in the web chat, the command line chat or the API (`POST /chat`).
2. **NLU** (`nlu.py`) finds what you want (the intent, for example "report a sighting") and pulls out the details:
   species, site, date, time, count and observer.
3. **Dialogue manager** (`dialogue.py`) remembers the conversation, asks for anything missing or unclear, shows a
   summary and saves only after you say "yes".
4. **Storage** (`db.py`) saves the record in the SQLite file `pollicheck.db` and logs every action.
5. **Verification engine** (`verification.py`) checks season, range, height, count, photo evidence, duplicates and
   impossible travel, then gives a verdict with reasons.
6. **Doubtful records** are held as `PENDING_APPROVAL` until a coordinator approves or rejects them in the chat.
7. **Every action** gets one honest label: `SUCCESS`, `SIMULATED` (not really sent in Phase I), `FAILED` or
   `PENDING_APPROVAL`.
