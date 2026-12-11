"""Readable HTML views of the stored data (sightings, action log, health) for the browser.

The JSON endpoints stay unchanged for API clients; these pages only format the same data.
"""
from __future__ import annotations

from collections import Counter
from html import escape
from urllib.parse import quote

from .catalogue import Catalogue

STYLE = """
 *{box-sizing:border-box}
 body{font-family:Segoe UI,Arial,sans-serif;margin:0;background:#f4f7f2;color:#1d2b1f}
 header{background:#2e6b3a;color:#fff;padding:10px 20px;display:flex;align-items:center;justify-content:space-between;gap:16px;flex-wrap:wrap}
 header h1{margin:0;font-size:20px} header p{margin:2px 0 0;font-size:13px;opacity:.85}
 nav a{color:#fff;text-decoration:none;font-size:13px;border:1px solid rgba(255,255,255,.5);border-radius:14px;padding:4px 10px;margin-left:6px}
 nav a:hover,nav a.on{background:rgba(255,255,255,.2)}
 .page{padding:16px 20px}
 h2{font-size:18px;margin:0 0 4px;color:#2e6b3a} .sub{font-size:13px;color:#5b6b5d;margin:0 0 12px}
 .sub a,.filters a{color:#2e6b3a}
 .filters{margin:0 0 12px;font-size:14px} .filters a{margin-right:6px;padding:3px 10px;border:1px solid #b9d6bb;border-radius:12px;text-decoration:none;background:#fff}
 .filters a.on{background:#2e6b3a;color:#fff;border-color:#2e6b3a}
 table{border-collapse:collapse;width:100%;background:#fff;font-size:14px;border:1px solid #d5e2d3}
 th{background:#eaf4ea;text-align:left;padding:8px;border-bottom:2px solid #b9d6bb;position:sticky;top:0}
 td{padding:8px;border-bottom:1px solid #e3ebe2;vertical-align:top}
 tr:target td{background:#fff6d6}
 .small{font-size:12px;color:#5b6b5d} .nw{white-space:nowrap}
 .pill{display:inline-block;font-size:12px;font-weight:600;padding:2px 8px;border-radius:10px;color:#fff;white-space:nowrap}
 .SUCCESS,.accepted,.PLAUSIBLE,.ok{background:#2e7d32}
 .PENDING_APPROVAL,.pending_review,.NEEDS_REVIEW{background:#ef6c00}
 .SIMULATED,.LIKELY_DUPLICATE{background:#6a5acd}
 .FAILED,.rejected,.IMPLAUSIBLE{background:#c62828}
 .submitted{background:#607d8b}
 .finding{margin:0 0 4px} .critical{color:#c62828;font-weight:600} .warning{color:#b45309;font-weight:600} .info{color:#455a64;font-weight:600}
 .cards{display:flex;gap:12px;flex-wrap:wrap;margin-bottom:16px}
 .card{background:#fff;border:1px solid #d5e2d3;border-radius:10px;padding:14px 18px;min-width:150px}
 .card .n{font-size:28px;font-weight:700;color:#2e6b3a} .card .l{font-size:13px;color:#5b6b5d}
"""

NAV = [("Chat", "/"), ("Sightings", "/view/sightings"), ("Action log", "/view/actions"), ("Health", "/view/health"),
       ("API docs", "/docs")]


def _page(title: str, active: str, body: str) -> str:
    nav = "".join(f'<a href="{href}"{" class=on" if label == active else ""}>{label}</a>' for label, href in NAV)
    return (f'<!doctype html><html lang="en"><head><meta charset="utf-8"><title>PolliCheck: {escape(title)}</title>'
            f'<meta name="viewport" content="width=device-width, initial-scale=1"><style>{STYLE}</style></head><body>'
            f'<header><div><h1>PolliCheck: pollinator survey verification assistant</h1>'
            f'<p>Group 42 | Conversational AI Assignment 1 Phase I | synthetic data only</p></div><nav>{nav}</nav></header>'
            f'<div class="page">{body}</div></body></html>')


def _pill(value: str | None, label: str | None = None) -> str:
    return f'<span class="pill {escape(value)}">{escape(label or value)}</span>' if value else ""


def _when(ts: str | None) -> str:
    return escape((ts or "").replace("T", " "))


def sightings_page(rows: list[dict], cat: Catalogue, status: str | None) -> str:
    counts = Counter(r["status"] for r in rows) if status is None else None
    filters = [("All", None), ("Accepted", "accepted"), ("Pending review", "pending_review"), ("Rejected", "rejected")]
    links = "".join(f'<a href="/view/sightings{"?status=" + v if v else ""}"{" class=on" if v == status else ""}>{n}</a>'
                    for n, v in filters)
    body = []
    for r in rows:
        sp = cat.species.get(r["species_id"], {})
        site = cat.sites.get(r["site_id"], {})
        obs = cat.observers.get(r["observer_id"] or "", {})
        findings = "".join(f'<div class="finding"><span class="{escape(f["severity"])}">{escape(f["code"])}</span> '
                           f'{escape(f["message"])}</div>' for f in r.get("findings") or []) or '<span class="small">none</span>'
        score = f' <span class="small">{r["score"]:.2f}</span>' if r.get("score") is not None else ""
        body.append(
            f'<tr id="{escape(r["id"])}"><td class="nw"><b>{escape(r["id"])}</b></td>'
            f'<td class="nw">{escape(r["observed_on"])}<br><span class="small">{escape(r.get("observed_time") or "")}</span></td>'
            f'<td>{escape(sp.get("common_name", r["species_id"]))}<br><span class="small"><i>{escape(sp.get("scientific_name", ""))}</i></span></td>'
            f'<td>{escape(site.get("name", r["site_id"]))}<br><span class="small">{escape(r["site_id"])}</span></td>'
            f'<td>{r["count"]}</td>'
            f'<td>{escape(obs.get("name", r["observer_id"] or "-"))}<br><span class="small">{escape(r["observer_id"] or "")}</span></td>'
            f'<td>{escape(r.get("evidence") or "none")}</td>'
            f'<td>{_pill(r["status"], r["status"].replace("_", " "))}</td><td>{_pill(r.get("verdict"))}{score}</td><td>{findings}</td></tr>')
    summary = (" | ".join(f"{n} {k.replace('_', ' ')}" for k, n in sorted(counts.items())) if counts else "")
    raw = "/sightings" + (f"?status={status}" if status else "")
    html = (f'<h2>Sightings ({len(rows)})</h2><p class="sub">{escape(summary)} {"| " if summary else ""}'
            f'<a href="{raw}">Raw JSON</a></p><div class="filters">{links}</div>'
            '<table><tr><th>ID</th><th>Date</th><th>Species</th><th>Site</th><th>Count</th><th>Observer</th>'
            '<th>Evidence</th><th>Status</th><th>Verdict</th><th>Findings</th></tr>'
            + ("".join(body) or '<tr><td colspan="10">No sightings.</td></tr>') + "</table>")
    return _page("Sightings", "Sightings", html)


def actions_page(rows: list[dict], session_id: str | None) -> str:
    rows = list(reversed(rows))
    counts = Counter(r["status"] for r in rows)
    body = "".join(
        f'<tr><td>{r["id"]}</td><td class="nw">{_when(r["created_at"])}</td>'
        f'<td><a href="/view/actions?session_id={quote(r["session_id"] or "")}">{escape(r["session_id"] or "-")}</a></td>'
        f'<td class="nw"><b>{escape(r["action"])}</b></td><td>{_pill(r["status"])}</td><td>{escape(r["detail"])}</td></tr>'
        for r in rows)
    scope = (f'Session <b>{escape(session_id)}</b> | <a href="/view/actions">Show all sessions</a> | '
             if session_id else "All sessions, newest first | ")
    raw = "/actions" + (f"?session_id={quote(session_id)}" if session_id else "")
    summary = " ".join(f"{_pill(k)} {n}" for k, n in sorted(counts.items()))
    html = (f'<h2>Action log ({len(rows)})</h2><p class="sub">{scope}<a href="{raw}">Raw JSON</a></p>'
            f'<div class="cards" style="gap:16px;margin-bottom:12px">{summary}</div>'
            '<table><tr><th>#</th><th>Time</th><th>Session</th><th>Action</th><th>Status</th><th>Detail</th></tr>'
            + (body or '<tr><td colspan="6">No actions yet.</td></tr>') + "</table>")
    return _page("Action log", "Action log", html)


def health_page(health: dict, by_status: dict[str, int]) -> str:
    cards = [("Status", _pill(health["status"]) if health["status"] == "ok" else escape(health["status"])),
             ("Version", escape(health["version"])), ("Sightings", health["sightings"]),
             ("Species", health["species"]), ("Sites", health["sites"])]
    cards += [(k.replace("_", " ").capitalize(), n) for k, n in sorted(by_status.items())]
    html = ('<h2>Health</h2><p class="sub">The server is running and the database is reachable. '
            '<a href="/health">Raw JSON</a></p><div class="cards">'
            + "".join(f'<div class="card"><div class="n">{v}</div><div class="l">{escape(str(k))}</div></div>'
                      for k, v in cards) + "</div>")
    return _page("Health", "Health", html)
