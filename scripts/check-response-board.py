#!/usr/bin/env python3
"""check-response-board.py - Stop hook enforcing AV-RESPONSE-001/002 and AV-SESSION-002.

A rule stated only in prose loses to the task at hand: an agent absorbed in its work forgets the
session banner and the AI-venture Board, and nothing notices. This hook reacts to the agent's own
outgoing message. It blocks the stop once when

  - the message lacks the Board (the `AI-VENTURE` header with ROLE, LEAD DEPARTMENT, MODEL and
    ELAPSED, a `Summary:` line, and the `NEXT` block), or
  - it is the session's first assistant message and does not begin with the banner, or
  - it breaks the task queue shape of AV-RESPONSE-002: a legacy one-line `QUEUE:` (the numbered
    task queue replaced it, and agents printed both) or no blank line before the `NEXT` block.

Usage (from the vendor's Stop hook, payload JSON on stdin):
    python3 check-response-board.py claude|codex

Safety, same as every other ai-venture hook:
  - Fires at most once per stop: a continuation already caused by a Stop hook
    (`stop_hook_active`) is always let through, so a bug here cannot loop a session.
  - A dispatched WORKER invocation (its staffing contract is in the environment) answers in the
    contract's own format and is left alone.
  - Always exits 0. Anything unexpected (unreadable payload, empty message) means silence.
"""

from __future__ import annotations

import json
import os
import re
import sys
from pathlib import Path

ENVIRONMENT_KEY = "AV_STAFFING_CONTEXT"
BANNER = Path(__file__).resolve().parents[1] / ".agents" / "ai-venture" / "banner.txt"

BOARD_PARTS = {
    "the `AI-VENTURE` Board header": re.compile(r"\+--\s*AI-VENTURE\b"),
    "`ROLE:`": re.compile(r"\bROLE:"),
    "`LEAD DEPARTMENT:`": re.compile(r"\bLEAD DEPARTMENT:"),
    "`MODEL:`": re.compile(r"\bMODEL:"),
    "`ELAPSED:`": re.compile(r"\bELAPSED:"),
    "`Summary:`": re.compile(r"\bSummary:"),
    "the `NEXT` block": re.compile(r"\+--\s*NEXT\b"),
}

REASON = (
    "AV-RESPONSE-001 / AV-SESSION-002: your reply is missing {missing}. Every response carries the "
    "AI-venture Board (ASCII header with ROLE, LEAD DEPARTMENT, MODEL, ELAPSED; then `Summary:`; "
    "then the ASCII NEXT block), and the session's first response begins with the banner. Read "
    ".agents/ai-venture/standards/venture-staffing.md for the exact shapes, then resend the reply "
    "complete with the missing part, in the conversation's language, without other changes. Do not "
    "mention this hook."
)


LEGACY_QUEUE = re.compile(r"^\s*QUEUE:", re.MULTILINE)
NEXT_LINE = re.compile(r"^\s*\+--\s*NEXT\b")

QUEUE_REASON = (
    "AV-RESPONSE-002: {problem}. Open points go once in a numbered task queue (heading in the "
    "reply's language, e.g. `Task queue:` or `Fronta úkolů:`), then one blank line, then the NEXT "
    "block; no one-line `QUEUE:`. See .agents/ai-venture/standards/venture-staffing.md. Resend the "
    "reply with only that fixed, without other changes. Do not mention this hook."
)


def queue_problems(message: str) -> list[str]:
    """Shape problems of the task queue and the line before NEXT; empty when the reply is fine."""
    problems = []
    if LEGACY_QUEUE.search(message):
        problems.append("the reply has a legacy `QUEUE:` line")
    lines = message.splitlines()
    for index, line in enumerate(lines):
        if not NEXT_LINE.match(line):
            continue
        before = index - 1
        if before >= 0 and lines[before].strip().startswith("```"):
            before -= 1
        if before >= 0 and lines[before].strip():
            problems.append("the NEXT block has no blank line before it")
        break
    return problems


def _banner_line() -> str | None:
    """The banner's first line, which carries no `<version>` placeholder."""
    try:
        for line in BANNER.read_text(encoding="utf-8").splitlines():
            if line.strip():
                return line.rstrip()
    except OSError:
        return None
    return None


def _read_jsonl(path: str | None) -> list[dict]:
    if not path:
        return []
    try:
        lines = Path(path).expanduser().read_text(encoding="utf-8", errors="replace").splitlines()
    except OSError:
        return []
    entries = []
    for line in lines:
        try:
            entry = json.loads(line)
        except ValueError:
            continue
        if isinstance(entry, dict):
            entries.append(entry)
    return entries


def _assistant_texts(entry: dict) -> list[str]:
    """User-visible assistant text of one transcript line, either vendor; empty for anything else."""
    if entry.get("isMeta") or entry.get("isSidechain"):
        return []
    message = entry.get("message")
    if entry.get("type") == "assistant" and isinstance(message, dict):
        content = message.get("content")
        if isinstance(content, str):
            return [content]
        if isinstance(content, list):
            return [
                str(block.get("text", ""))
                for block in content
                if isinstance(block, dict) and block.get("type") == "text"
            ]
        return []
    payload = entry.get("payload")
    if (
        entry.get("type") == "response_item"
        and isinstance(payload, dict)
        and payload.get("type") == "message"
        and payload.get("role") == "assistant"
    ):
        parts = payload.get("content")
        if isinstance(parts, list):
            return [str(p.get("text", "")) for p in parts if isinstance(p, dict)]
    return []


def is_first_response(transcript: list[dict], message: str) -> bool:
    """True when no assistant text other than the current message precedes it in the session."""
    texts = [t for entry in transcript for t in _assistant_texts(entry) if t.strip()]
    earlier = [t for t in texts if t.strip() != message.strip()]
    return not earlier


def missing_parts(message: str, first: bool) -> list[str]:
    missing = [name for name, pattern in BOARD_PARTS.items() if not pattern.search(message)]
    if first:
        banner = _banner_line()
        if banner and banner not in message:
            missing.insert(0, "the session banner (AV-SESSION-002)")
    return missing


def decide(payload: dict) -> str | None:
    if payload.get("stop_hook_active") or os.environ.get(ENVIRONMENT_KEY):
        return None
    transcript = _read_jsonl(payload.get("transcript_path"))
    message = payload.get("last_assistant_message")
    if not isinstance(message, str):
        texts = [t for entry in transcript for t in _assistant_texts(entry) if t.strip()]
        message = texts[-1] if texts else ""
    if not message.strip():
        return None
    missing = missing_parts(message, is_first_response(transcript, message))
    if missing:
        return REASON.format(missing=", ".join(missing))
    problems = queue_problems(message)
    if problems:
        return QUEUE_REASON.format(problem="; ".join(problems))
    return None


def main(argv: list[str]) -> int:
    vendor = argv[1] if len(argv) > 1 else "claude"
    try:
        payload = json.loads(sys.stdin.read() or "{}")
        reason = decide(payload) if isinstance(payload, dict) else None
    except Exception:  # A hook bug must never trap or break the session.
        reason = None
    if reason:
        print(json.dumps({"decision": "block", "reason": reason}))
    elif vendor == "codex":
        print("{}")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
