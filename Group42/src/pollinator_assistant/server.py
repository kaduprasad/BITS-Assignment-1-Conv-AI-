"""FastAPI server exposing the assistant over HTTP plus a browser chat page (capabilities, chat, live log).

Start with:  python -m uvicorn pollinator_assistant.server:app --port 8042
"""
from __future__ import annotations

import logging
import time
import uuid
from datetime import date
from typing import Callable

from fastapi import FastAPI, HTTPException, Query, Request
from fastapi.responses import HTMLResponse, JSONResponse
from pydantic import BaseModel, Field

from . import __version__
from .config import Settings, get_settings
from .services import build_services
from .views import actions_page, health_page, sightings_page

log = logging.getLogger("pollicheck")


class ChatRequest(BaseModel):
    message: str = Field(..., min_length=1, max_length=2000, description="User utterance")
    session_id: str | None = Field(None, max_length=64, pattern=r"^[A-Za-z0-9_.-]+$")


class ActionOut(BaseModel):
    name: str
    status: str
    detail: str


class ChatResponse(BaseModel):
    session_id: str
    reply: str
    intent: str
    confidence: float
    actions: list[ActionOut]
    nlu: dict
    state: dict
    latency_ms: float


def create_app(settings: Settings | None = None, today: Callable[[], date] | None = None) -> FastAPI:
    settings = settings or get_settings()
    services = build_services(settings, today=today)
    app = FastAPI(title="PolliCheck: pollinator survey verification assistant", version=__version__,
                  description="Group 42, AIMLCZG521 Conversational AI, Assignment 1 Phase I")
    app.state.services = services

    @app.exception_handler(Exception)
    async def unhandled(request: Request, exc: Exception):
        log.exception("unhandled error on %s", request.url.path)
        return JSONResponse(status_code=500, content={"status": "FAILED", "error": type(exc).__name__,
                                                      "detail": "Internal error: the request was not completed."})

    @app.get("/health")
    def health():
        return {"status": "ok", "version": __version__, "sightings": services.storage.count_sightings(),
                "species": len(services.catalogue.species), "sites": len(services.catalogue.sites)}

    @app.post("/chat", response_model=ChatResponse)
    def chat(req: ChatRequest):
        session_id = req.session_id or uuid.uuid4().hex[:12]
        start = time.perf_counter()
        result = services.manager.handle(session_id, req.message)
        latency = (time.perf_counter() - start) * 1000
        return ChatResponse(**{k: v for k, v in result.to_dict().items()}, latency_ms=round(latency, 2))

    @app.get("/sessions/{session_id}")
    def session(session_id: str):
        state = services.storage.load_session(session_id)
        if state is None:
            raise HTTPException(404, f"Session {session_id} not found")
        return state

    @app.get("/sightings")
    def sightings(status: str | None = Query(None, pattern="^(submitted|accepted|pending_review|rejected)$"),
                  species_id: str | None = None, site_id: str | None = None, limit: int = Query(100, ge=1, le=1000)):
        return services.storage.list_sightings(status=status, species_id=species_id, site_id=site_id, limit=limit)

    @app.get("/sightings/{sighting_id}")
    def sighting(sighting_id: str):
        rec = services.storage.get_sighting(sighting_id)
        if rec is None:
            raise HTTPException(404, f"Sighting {sighting_id} not found")
        return rec

    @app.get("/actions")
    def actions(session_id: str | None = None, limit: int = Query(200, ge=1, le=2000)):
        return services.storage.list_actions(session_id, limit)

    @app.get("/catalogue")
    def catalogue():
        cat = services.catalogue
        return {"species": list(cat.species.values()), "sites": list(cat.sites.values()),
                "observers": list(cat.observers.values())}

    @app.get("/", response_class=HTMLResponse)
    def index():
        return CHAT_PAGE

    @app.get("/view/sightings", response_class=HTMLResponse, include_in_schema=False)
    def view_sightings(status: str | None = Query(None, pattern="^(submitted|accepted|pending_review|rejected)$")):
        rows = services.storage.list_sightings(status=status, limit=1000)
        return sightings_page(rows, services.catalogue, status)

    @app.get("/view/actions", response_class=HTMLResponse, include_in_schema=False)
    def view_actions(session_id: str | None = None):
        return actions_page(services.storage.list_actions(session_id, 2000), session_id)

    @app.get("/view/health", response_class=HTMLResponse, include_in_schema=False)
    def view_health():
        by_status: dict[str, int] = {}
        for r in services.storage.list_sightings(limit=1000):
            by_status[r["status"]] = by_status.get(r["status"], 0) + 1
        return health_page(health(), by_status)

    return app


CHAT_PAGE = """<!doctype html>
<html lang="en"><head><meta charset="utf-8"><title>PolliCheck chat</title>
<meta name="viewport" content="width=device-width, initial-scale=1">
<style>
 *{box-sizing:border-box}
 html,body{height:100%}
 body{font-family:Segoe UI,Arial,sans-serif;margin:0;background:#f4f7f2;color:#1d2b1f;display:flex;flex-direction:column}
 header{background:#2e6b3a;color:#fff;padding:10px 20px;display:flex;align-items:center;justify-content:space-between;gap:16px;flex-wrap:wrap}
 header h1{margin:0;font-size:20px} header p{margin:2px 0 0;font-size:13px;opacity:.85}
 nav a{color:#fff;text-decoration:none;font-size:13px;border:1px solid rgba(255,255,255,.5);border-radius:14px;padding:4px 10px;margin-left:6px}
 nav a:hover{background:rgba(255,255,255,.15)}
 main{flex:1;min-height:0;display:grid;grid-template-columns:260px minmax(0,1fr) 300px}
 aside,section{min-height:0;overflow:auto}
 h2{font-size:15px;margin:0 0 10px;color:#2e6b3a;text-transform:uppercase;letter-spacing:.04em}
 #caps{background:#fff;border-right:1px solid #d5e2d3;padding:14px}
 .cap{border:1px solid #d5e2d3;border-radius:10px;padding:10px 12px;margin-bottom:10px;background:#fbfdfa}
 .cap h3{margin:0 0 3px;font-size:14px} .cap p{margin:0 0 6px;font-size:12px;color:#4d5e4f;line-height:1.35}
 .ex{display:block;width:100%;text-align:left;background:#eaf4ea;color:#1d4d27;border:1px solid #b9d6bb;border-radius:8px;
     padding:5px 8px;margin-top:5px;font-size:12px;cursor:pointer;font-family:inherit}
 .ex:hover{background:#d6ebd7}
 .hint{font-size:12px;color:#5b6b5d;margin:4px 0 0}
 #chat{display:flex;flex-direction:column;overflow:hidden}
 .bar{display:flex;align-items:center;justify-content:space-between;padding:10px 16px;border-bottom:1px solid #d5e2d3;background:#f9fbf8}
 .bar h2{margin:0}
 #new{background:#fff;color:#2e6b3a;border:1px solid #2e6b3a;border-radius:8px;padding:5px 12px;font-size:13px;cursor:pointer}
 #log{flex:1;overflow:auto;padding:12px 16px}
 .wrap{display:flex}
 .msg{margin:6px 0;padding:10px 14px;border-radius:10px;white-space:pre-wrap;line-height:1.4;max-width:85%}
 .user{background:#d9ecff;margin-left:auto} .bot{background:#fff;border:1px solid #d5e2d3}
 .meta{font-size:11px;color:#5b6b5d;margin-top:6px}
 .badge{display:inline-block;font-size:11px;font-weight:600;padding:2px 7px;border-radius:9px;margin:4px 6px 0 0;color:#fff}
 .SUCCESS{background:#2e7d32}.SIMULATED{background:#6a5acd}.FAILED{background:#c62828}.PENDING_APPROVAL{background:#ef6c00}
 form{display:flex;gap:8px;padding:10px 16px 14px;border-top:1px solid #d5e2d3;background:#f9fbf8}
 #m{flex:1;padding:10px;font-size:15px;border:1px solid #9bb59c;border-radius:8px}
 #send{padding:10px 18px;background:#2e6b3a;color:#fff;border:0;border-radius:8px;font-size:15px;cursor:pointer}
 #side{background:#fff;border-left:1px solid #d5e2d3;padding:14px}
 .legend div{font-size:12px;margin:4px 0;color:#4d5e4f} .legend .badge{margin:0 6px 0 0}
 .box{border:1px solid #d5e2d3;border-radius:10px;padding:8px 10px;margin:12px 0;background:#fbfdfa;font-size:12px}
 .box a{color:#2e6b3a}
 .turn{border-left:3px solid #2e6b3a;padding:6px 8px;margin:8px 0;background:#f6faf5;border-radius:4px}
 .th{font-size:12px;font-weight:600}
 .act{font-size:12px;margin-top:4px} .act .badge{margin:0 4px 0 0}
 .ad{color:#5b6b5d;font-size:11px;margin-top:2px}
 .na{font-size:11px;color:#7a887b;margin-top:3px}
 @media (max-width:900px){main{display:block;overflow:auto} aside,section{overflow:visible}
  #chat{height:80vh} #caps{border-right:0;border-bottom:1px solid #d5e2d3} #side{border-left:0;border-top:1px solid #d5e2d3}}
</style></head><body>
<header><div><h1>PolliCheck: pollinator survey verification assistant</h1>
<p>Group 42 | Conversational AI Assignment 1 Phase I | synthetic data only</p></div>
<nav><a href="/view/sightings" target="_blank">Sightings</a><a href="/view/actions" target="_blank">Action log</a><a href="/view/health" target="_blank">Health</a><a href="/docs" target="_blank">API docs</a></nav></header>
<main>
<aside id="caps"><h2>What I can do</h2>
 <div class="cap"><h3>1. Report a sighting</h3><p>Tell me what you saw. I ask for anything missing, then confirm before saving.</p>
  <button class="ex">I want to report a sighting</button>
  <button class="ex">I saw 5 plain tigers at Agumbe today at 10:30</button></div>
 <div class="cap"><h3>2. Clear up unclear input</h3><p>If a name fits more than one species or site, I ask you to pick.</p>
  <button class="ex">12 honey bees at Vetal Hill</button></div>
 <div class="cap"><h3>3. Verify with 13 checks</h3><p>Season, range, height, count, time of day, observer, travel and duplicates.</p>
  <button class="ex">verify S-0004</button>
  <button class="ex">Report 20 Himalayan cliff honey bees at Vetal Hill Meadow on 2 January 2026, observer OBS-003, no photo</button></div>
 <div class="cap"><h3>4. Find duplicates</h3><p>I compare records by place and time to find the same sighting reported twice.</p>
  <button class="ex">check duplicates</button></div>
 <div class="cap"><h3>5. Species and observer facts</h3><p>Active months, range, height and observer reliability.</p>
  <button class="ex">When is the southern birdwing active?</button>
  <button class="ex">how reliable is Meera?</button></div>
 <div class="cap"><h3>6. Coordinator review and export</h3><p>See flagged records, approve or reject them, and export to CSV.</p>
  <button class="ex">show flagged sightings</button>
  <button class="ex">approve S-0004</button>
  <button class="ex">export to csv</button></div>
 <div class="cap"><h3>7. Safe and honest</h3><p>Deleting is refused. Outside uploads are only simulated in Phase I.</p>
  <button class="ex">delete all sightings</button>
  <button class="ex">upload to GBIF</button></div>
 <p class="hint">Click an example to send it, or type your own message.</p>
</aside>
<section id="chat">
 <div class="bar"><h2>Chat</h2><button id="new" type="button">New chat</button></div>
 <div id="log"></div>
 <form id="f"><input id="m" autocomplete="off" placeholder="e.g. I saw 5 plain tigers at Agumbe today at 10:30" autofocus>
 <button id="send">Send</button></form>
</section>
<aside id="side"><h2>Live log</h2>
 <div class="legend">
  <div><span class="badge SUCCESS">SUCCESS</span>done and saved</div>
  <div><span class="badge PENDING_APPROVAL">PENDING_APPROVAL</span>held for a coordinator</div>
  <div><span class="badge SIMULATED">SIMULATED</span>prepared, not really sent</div>
  <div><span class="badge FAILED">FAILED</span>refused or not done</div>
 </div>
 <div class="box" id="audit">No actions yet.</div>
 <div id="turns"></div>
</aside>
</main>
<script>
let sid = null, turn = 0;
const $ = id => document.getElementById(id);
function el(tag, cls, text){const e=document.createElement(tag);if(cls)e.className=cls;if(text!=null)e.textContent=text;return e;}
function add(cls, text, extra){const w=el('div','wrap');const d=el('div','msg '+cls,text);if(extra)d.appendChild(extra);
 w.appendChild(d);$('log').appendChild(w);$('log').scrollTop=$('log').scrollHeight;}
function welcome(){add('bot','Hello! I am PolliCheck. I help you report pollinator sightings and check them for mistakes. '
 +'Click an example on the left, or type your own message below. Type help at any time.');}
function logTurn(j){turn++;const t=el('div','turn');
 t.appendChild(el('div','th','#'+turn+'  '+new Date().toLocaleTimeString()+'  |  '+j.intent+' ('+j.confidence+')  |  '+j.latency_ms+' ms'));
 if(!j.actions.length)t.appendChild(el('div','na','no action taken'));
 for(const a of j.actions){const r=el('div','act');r.appendChild(el('span','badge '+a.status,a.status));
  r.appendChild(el('span',null,a.name));r.appendChild(el('div','ad',a.detail));t.appendChild(r);}
 $('turns').prepend(t);}
async function refreshAudit(){if(!sid)return;
 try{const r=await fetch('/actions?session_id='+encodeURIComponent(sid));const rows=await r.json();
  $('audit').textContent=rows.length+' action(s) saved in the database for this session. ';
  const a=el('a',null,'Open');a.href='/view/actions?session_id='+encodeURIComponent(sid);a.target='_blank';$('audit').appendChild(a);}catch(e){}}
let queue = Promise.resolve();
function send(text){if(text)queue=queue.then(()=>post(text));}
async function post(text){add('user',text);$('m').disabled=true;
 try{const r=await fetch('/chat',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({message:text,session_id:sid})});
  const j=await r.json();if(!r.ok){add('bot','Error: '+JSON.stringify(j));return;}sid=j.session_id;
  const extra=el('div');
  for(const a of j.actions){const b=el('span','badge '+a.status,a.status+': '+a.name);b.title=a.detail;extra.appendChild(b);}
  extra.appendChild(el('div','meta','intent '+j.intent+' ('+j.confidence+') | '+j.latency_ms+' ms | session '+sid));
  add('bot',j.reply,extra);logTurn(j);refreshAudit();
 }catch(e){add('bot','Error: could not reach the server.');}
 finally{$('m').disabled=false;$('m').focus();}}
$('f').onsubmit=e=>{e.preventDefault();const t=$('m').value.trim();$('m').value='';send(t);};
document.querySelectorAll('.ex').forEach(b=>b.onclick=()=>send(b.textContent));
$('new').onclick=()=>{sid=null;turn=0;$('log').innerHTML='';$('turns').innerHTML='';$('audit').textContent='No actions yet.';welcome();$('m').focus();};
welcome();
</script></body></html>"""


_app: FastAPI | None = None


def __getattr__(name: str):
    """Lazily build the default app so importing this module (e.g. in tests) has no side effects."""
    global _app
    if name == "app":
        if _app is None:
            _app = create_app()
        return _app
    raise AttributeError(name)


def main() -> None:
    import uvicorn

    settings = get_settings()
    uvicorn.run(create_app(settings), host=settings.host, port=settings.port)


if __name__ == "__main__":
    main()
