#!/usr/bin/env python3
"""check-response-board.py - Stop hook enforcing AV-RESPONSE-001/002 and AV-SESSION-002.

A rule stated only in prose loses to the task at hand: an agent absorbed in its work forgets the
session banner and the AI-venture Board, and nothing notices. This hook reacts to the agent's own
outgoing message. It blocks the stop once when

  - the message lacks a `Summary:` line or the `NEXT` block, or
  - it is the session's first assistant message and lacks the banner or the `AI-VENTURE` header
    (a missing banner is the trap that shows the rules were not loaded: the agent must reload
    them and say so in the reply), or
  - it carries a header without ROLE, LEAD DEPARTMENT, MODEL or ELAPSED, or
  - a later reply carries the banner without a changed Board header, or a later header repeats the previous header's ROLE, LEAD DEPARTMENT and MODEL unchanged: the
    header returns only when one of those changes, never on an ordinary reply, or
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

HEADER = re.compile(r"\+--\s*AI-VENTURE\b")
HEADER_PARTS = {
    "`ROLE:`": re.compile(r"\bROLE:"),
    "`LEAD DEPARTMENT:`": re.compile(r"\bLEAD DEPARTMENT:"),
    "`MODEL:`": re.compile(r"\bMODEL:"),
    "`ELAPSED:`": re.compile(r"\bELAPSED:"),
}
ALWAYS_PARTS = {
    "`Summary:`": re.compile(r"\bSummary:"),
    "the `NEXT` block": re.compile(r"\+--\s*NEXT\b"),
}
IDENTITY_FIELDS = {
    "ROLE": re.compile(r"\bROLE:\s*([^|\n]*)"),
    "LEAD DEPARTMENT": re.compile(r"\bLEAD DEPARTMENT:\s*([^|\n]*)"),
    "MODEL": re.compile(r"\bMODEL:\s*([^|\n]*)"),
}

REASON = (
    "AV-RESPONSE-001 / AV-SESSION-002: your reply is missing {missing}. Every response carries "
    "`Summary:` and ends with the ASCII NEXT block; the session's first response begins with the "
    "banner and the AI-venture Board header (ROLE, LEAD DEPARTMENT, MODEL, ELAPSED), and any later "
    "header is complete too. Read "
    ".agents/ai-venture/standards/venture-staffing.md for the exact shapes, then resend the reply "
    "complete with the missing part, in the conversation's language, without other changes. Do not "
    "mention this hook."
)


# The banner is the trap: only an agent that followed AGENTS.md (AV-SESSION-002 names banner.txt)
# can open the session with it. A first reply without it is evidence that the rules were not loaded,
# so the repair is a reload that the human can see, never a silent fix that hides the signal.
TRAP_REASON = (
    "AV-SESSION-002: your first reply lacks the session banner, which shows that you did not load "
    "the ai-venture rules. Read AGENTS.md in full now. Then resend the reply as the session's first "
    "response, opened by one line in the conversation's language saying that the ai-venture rules "
    "were not loaded and are loaded now, followed by the banner, the Board header, and {missing}. "
    "Do not mention this hook."
)


BANNER_REPEAT_REASON = (
    "AV-SESSION-002: your reply repeats the session banner. The banner opens the session's first "
    "response only, and returns only together with a changed Board header (ROLE, LEAD DEPARTMENT or "
    "MODEL). Resend the reply without the banner, keeping `Summary:` and the NEXT block, without "
    "other changes. Do not mention this hook."
)


REPEAT_REASON = (
    "AV-RESPONSE-001: your reply repeats the AI-venture Board header with the same ROLE, LEAD "
    "DEPARTMENT and MODEL as the previous one. The header returns only when one of those changes. "
    "Resend the reply without the header box, keeping `Summary:` and the NEXT block, without other "
    "changes. Do not mention this hook."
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
    missing = []
    has_header = bool(HEADER.search(message))
    if first and not has_header:
        missing.append("the `AI-VENTURE` Board header")
    if has_header:
        missing += [name for name, pattern in HEADER_PARTS.items() if not pattern.search(message)]
    missing += [name for name, pattern in ALWAYS_PARTS.items() if not pattern.search(message)]
    if first:
        banner = _banner_line()
        if banner and banner not in message:
            missing.insert(0, "the session banner (AV-SESSION-002)")
    return missing


def header_identity(text: str) -> tuple[str, ...] | None:
    """ROLE, LEAD DEPARTMENT and MODEL of the text's first header; None when it has no header."""
    match = HEADER.search(text)
    if not match:
        return None
    box = text[match.start():]
    values = []
    for pattern in IDENTITY_FIELDS.values():
        found = pattern.search(box)
        values.append(" ".join(found.group(1).split()).lower() if found else "")
    return tuple(values)


def repeats_previous_header(transcript: list[dict], message: str) -> bool:
    """True when the message's header shows the same identity as the latest earlier header."""
    current = header_identity(message)
    if current is None:
        return False
    texts = [t for entry in transcript for t in _assistant_texts(entry) if t.strip()]
    earlier = [t for t in texts if t.strip() != message.strip()]
    for text in reversed(earlier):
        previous = header_identity(text)
        if previous is not None:
            return previous == current
    return False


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
    first = is_first_response(transcript, message)
    missing = missing_parts(message, first)
    if missing and first and missing[0].startswith("the session banner"):
        rest = [part for part in missing[1:] if "Board header" not in part]
        return TRAP_REASON.format(missing=", ".join(rest) or "the rest of the reply unchanged")
    if missing:
        return REASON.format(missing=", ".join(missing))
    problems = queue_problems(message)
    if problems:
        return QUEUE_REASON.format(problem="; ".join(problems))
    if not first and repeats_previous_header(transcript, message):
        return REPEAT_REASON
    if not first and _banner_line() and _banner_line() in message and header_identity(message) is None:
        return BANNER_REPEAT_REASON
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
