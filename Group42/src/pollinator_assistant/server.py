"""FastAPI server exposing the assistant over HTTP plus a minimal browser chat page.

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

    return app


CHAT_PAGE = """<!doctype html>
<html lang="en"><head><meta charset="utf-8"><title>PolliCheck chat</title>
<style>
 body{font-family:Segoe UI,Arial,sans-serif;margin:0;background:#f4f7f2;color:#1d2b1f}
 header{background:#2e6b3a;color:#fff;padding:12px 20px} header h1{margin:0;font-size:20px}
 header p{margin:2px 0 0;font-size:13px;opacity:.85}
 #log{max-width:900px;margin:16px auto;padding:0 16px}
 .msg{margin:8px 0;padding:10px 14px;border-radius:10px;white-space:pre-wrap;line-height:1.4;max-width:85%}
 .user{background:#d9ecff;margin-left:auto} .bot{background:#fff;border:1px solid #d5e2d3}
 .wrap{display:flex}
 .meta{font-size:11px;color:#5b6b5d;margin-top:6px}
 .badge{display:inline-block;font-size:11px;font-weight:600;padding:2px 7px;border-radius:9px;margin:4px 6px 0 0;color:#fff}
 .SUCCESS{background:#2e7d32}.SIMULATED{background:#6a5acd}.FAILED{background:#c62828}.PENDING_APPROVAL{background:#ef6c00}
 form{max-width:900px;margin:0 auto 24px;padding:0 16px;display:flex;gap:8px}
 input{flex:1;padding:10px;font-size:15px;border:1px solid #9bb59c;border-radius:8px}
 button{padding:10px 18px;background:#2e6b3a;color:#fff;border:0;border-radius:8px;font-size:15px}
</style></head><body>
<header><h1>PolliCheck: pollinator survey verification assistant</h1>
<p>Group 42 | Conversational AI Assignment 1 Phase I | synthetic data only</p></header>
<div id="log"></div>
<form id="f"><input id="m" autocomplete="off" placeholder="e.g. I saw 5 plain tigers at Agumbe today at 10:30" autofocus>
<button>Send</button></form>
<script>
let sid = null;
const log = document.getElementById('log');
function add(cls, text, extra){const w=document.createElement('div');w.className='wrap';
 const d=document.createElement('div');d.className='msg '+cls;d.textContent=text;if(extra)d.appendChild(extra);
 w.appendChild(d);log.appendChild(w);window.scrollTo(0,document.body.scrollHeight);}
document.getElementById('f').onsubmit=async e=>{e.preventDefault();const m=document.getElementById('m');
 const text=m.value.trim();if(!text)return;m.value='';add('user',text);
 const r=await fetch('/chat',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({message:text,session_id:sid})});
 const j=await r.json();if(!r.ok){add('bot','Error: '+JSON.stringify(j));return;}sid=j.session_id;
 const extra=document.createElement('div');
 for(const a of j.actions){const b=document.createElement('span');b.className='badge '+a.status;b.textContent=a.status+': '+a.name;b.title=a.detail;extra.appendChild(b);}
 const meta=document.createElement('div');meta.className='meta';meta.textContent='intent '+j.intent+' ('+j.confidence+') | '+j.latency_ms+' ms | session '+sid;extra.appendChild(meta);
 add('bot',j.reply,extra);};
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
