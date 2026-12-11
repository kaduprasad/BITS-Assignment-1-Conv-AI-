"""Command-line chat interface.

Interactive:   python -m pollinator_assistant.cli
Replay script: python -m pollinator_assistant.cli --script evidence\\scripts\\t1.txt --transcript out.md
"""
from __future__ import annotations

import argparse
import sys
import uuid
from pathlib import Path

from .config import get_settings
from .services import build_services

COLOURS = {"SUCCESS": "\033[32m", "SIMULATED": "\033[35m", "FAILED": "\033[31m", "PENDING_APPROVAL": "\033[33m"}


def format_turn(user: str, result, colour: bool = False) -> str:
    lines = [f"You: {user}", f"Bot: {result.reply}"]
    for a in result.actions:
        tag = f"[{a.status}]"
        if colour:
            tag = f"{COLOURS.get(a.status, '')}{tag}\033[0m"
        lines.append(f"     {tag} {a.name}: {a.detail}")
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="PolliCheck pollinator survey verification assistant (CLI)")
    parser.add_argument("--session", default=None, help="session id (resume an earlier conversation)")
    parser.add_argument("--db", default=None, help="SQLite database path (default from PHV_DB_PATH)")
    parser.add_argument("--script", default=None, help="file with one user message per line to replay")
    parser.add_argument("--transcript", default=None, help="write the conversation to this file")
    args = parser.parse_args(argv)
    if hasattr(sys.stdout, "reconfigure"):  # never crash on characters the Windows console cannot encode
        sys.stdout.reconfigure(errors="replace")

    overrides = {"db_path": Path(args.db)} if args.db else {}
    services = build_services(get_settings(**overrides))
    session = args.session or f"cli-{uuid.uuid4().hex[:8]}"
    out: list[str] = [f"# Session {session}"]
    colour = sys.stdout.isatty() and not args.script

    def run(message: str) -> None:
        result = services.manager.handle(session, message)
        print(format_turn(message, result, colour) + "\n", flush=True)
        out.append(format_turn(message, result))

    if args.script:
        for line in Path(args.script).read_text(encoding="utf-8-sig").splitlines():
            if line.strip() and not line.startswith("#"):
                run(line.strip())
    else:
        print(f"PolliCheck CLI (session {session}). Type 'help' for options, 'quit' to leave.\n")
        while True:
            try:
                message = input("You: ").strip()
            except (EOFError, KeyboardInterrupt):
                print()
                break
            if not message:
                continue
            result = services.manager.handle(session, message)
            print(format_turn(message, result, colour).split("\n", 1)[1] + "\n", flush=True)
            out.append(format_turn(message, result))
            if result.intent == "goodbye":
                break
    if args.transcript:
        Path(args.transcript).write_text("\n\n".join(out) + "\n", encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
