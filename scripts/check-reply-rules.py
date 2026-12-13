#!/usr/bin/env python3
"""check-reply-rules.py - Stop check for the reply rules that a script can verify.

Rules stated only in prose lose to the task at hand. This check reads the agent's outgoing
message and blocks the stop once when it breaks a rule that is mechanically visible in the text:

  - AV-COMM-001: a Czech reply addresses the human formally ("vykání"), unless the human writes
    formally too, which is the explicit preference the rule follows.
  - AV-PREVIEW-001: a shared link cannot be opened. A `file://` link never can; a loopback link
    (127.0.0.1, localhost) must answer an HTTP request right now, and from a cloud session it can
    never reach the human at all.

Usage (normally through av-hook.py stop, payload JSON on stdin):
    python3 check-reply-rules.py claude|codex

Safety, same as every other ai-venture hook: a continuation already caused by a Stop hook
(`stop_hook_active`) is let through, a dispatched WORKER (AV_STAFFING_CONTEXT) is left alone, and
the script always exits 0. Anything unexpected means silence.
"""

from __future__ import annotations

import json
import os
import re
import sys
import urllib.error
import urllib.request
from pathlib import Path

ENVIRONMENT_KEY = "AV_STAFFING_CONTEXT"
REMOTE_KEY = "CLAUDE_CODE_REMOTE"

FENCE = re.compile(r"^\s*(```|~~~).*?^\s*\1[^\n]*$", re.MULTILINE | re.DOTALL)
INLINE_CODE = re.compile(r"`[^`\n]*`")
QUOTE_LINE = re.compile(r"^\s*>.*$", re.MULTILINE)
URL = re.compile(r"\b(?:https?|file)://[^\s)<>\]\"'`]+", re.IGNORECASE)
LOOPBACK_HOSTS = {"127.0.0.1", "localhost", "::1", "0.0.0.0"}

CZECH_LETTERS = re.compile(r"[ěščřžýáíéůúťďň]", re.IGNORECASE)
# Second person plural forms used to address one person formally. Bare `-ete` verbs are listed
# explicitly because the ending alone also matches English words (delete, complete).
FORMAL_WORDS = re.compile(
    r"\b(?:vám|vás|váš|vaše|vašeho|vašemu|vaší|vašich|vašim|vašimi|vašem|"
    r"můžete|potřebujete|chcete|budete|byste|jste|pošlete|otevřete|napište|zkuste|spusťte|"
    r"pusťte|vyberte|ověřte|nastavte|zadejte|řekněte|dejte|pište|prosím vás)\b",
    re.IGNORECASE,
)
FORMAL_ENDINGS = re.compile(r"\b\w+(?:íte|áte|ěte|ujte|ejte)\b", re.IGNORECASE)

FORMAL_REASON = (
    "AV-COMM-001: your Czech reply addresses the human formally ({words}). Czech conversation uses "
    "informal address (tykání) unless the human explicitly asked otherwise. Resend the reply with "
    "informal address, without other changes. Do not mention this hook."
)
FILE_REASON = (
    "AV-PREVIEW-001: your reply shares {url}, and a `file://` link never opens for the human. Load "
    ".agents/ai-venture/standards/visual-preview.md, serve the preview with "
    "scripts/serve-preview.py, open it yourself, then resend the reply with that link. Do not "
    "mention this hook."
)
DEAD_REASON = (
    "AV-PREVIEW-001: your reply shares {url}, but it does not answer right now ({error}). Load "
    ".agents/ai-venture/standards/visual-preview.md, start the preview server again, open the link "
    "yourself, then resend the reply with the working link. Do not mention this hook."
)
REMOTE_REASON = (
    "AV-PREVIEW-001: your reply shares {url}, but this session runs in a cloud container, so a "
    "loopback link never reaches the human. Deliver the rendered preview through the conversation "
    "(an attached image or a published page you opened), or say plainly that no one-click preview "
    "is possible from here. Do not mention this hook."
)


def prose(message: str) -> str:
    """The message without code blocks, inline code and quoted lines."""
    text = FENCE.sub(" ", message)
    text = INLINE_CODE.sub(" ", text)
    return QUOTE_LINE.sub(" ", text)


def looks_czech(text: str) -> bool:
    return len(CZECH_LETTERS.findall(text)) >= 5


def formal_words(text: str) -> list[str]:
    """Distinct formal-address words in Czech prose, in order of appearance; empty otherwise."""
    text = prose(text)
    if not looks_czech(text):
        return []
    found = []
    for match in sorted(
        list(FORMAL_WORDS.finditer(text)) + list(FORMAL_ENDINGS.finditer(text)),
        key=lambda m: m.start(),
    ):
        word = match.group(0).lower()
        if word not in found:
            found.append(word)
    return found


def shared_urls(message: str) -> list[str]:
    """`file://` and loopback URLs outside fenced code, at most five, without trailing punctuation."""
    urls = []
    for match in URL.finditer(FENCE.sub(" ", message)):
        url = match.group(0).rstrip(".,;:!?")
        if url.lower().startswith("file://") or _host(url) in LOOPBACK_HOSTS:
            if url not in urls:
                urls.append(url)
    return urls[:5]


def _host(url: str) -> str:
    match = re.match(r"^[a-z]+://(\[[^\]]*\]|[^/:?#]*)", url, re.IGNORECASE)
    return match.group(1).strip("[]").lower() if match else ""


def probe(url: str, timeout: float = 2.0) -> str | None:
    """None when the URL answers below HTTP 400, else a short description of the failure."""
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    try:
        with opener.open(urllib.request.Request(url, method="GET"), timeout=timeout) as response:
            status = response.status
    except urllib.error.HTTPError as exc:
        status = exc.code
    except (urllib.error.URLError, OSError, ValueError) as exc:
        reason = getattr(exc, "reason", exc)
        return f"no connection: {reason}"
    return None if status < 400 else f"HTTP {status}"


def preview_problem(message: str) -> str | None:
    for url in shared_urls(message):
        if url.lower().startswith("file://"):
            return FILE_REASON.format(url=url)
        if os.environ.get(REMOTE_KEY, "").lower() == "true":
            return REMOTE_REASON.format(url=url)
        error = probe(url)
        if error:
            return DEAD_REASON.format(url=url, error=error)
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


def _texts(entry: dict, role: str) -> list[str]:
    """Visible text of one transcript line for the given role, either vendor."""
    if entry.get("isMeta") or entry.get("isSidechain"):
        return []
    message = entry.get("message")
    if entry.get("type") == role and isinstance(message, dict):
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
        and payload.get("role") == role
    ):
        parts = payload.get("content")
        if isinstance(parts, list):
            return [str(p.get("text", "")) for p in parts if isinstance(p, dict)]
    return []


def human_writes_formally(transcript: list[dict]) -> bool:
    return any(formal_words(text) for entry in transcript for text in _texts(entry, "user"))


def decide(payload: dict) -> str | None:
    if payload.get("stop_hook_active") or os.environ.get(ENVIRONMENT_KEY):
        return None
    transcript = _read_jsonl(payload.get("transcript_path"))
    message = payload.get("last_assistant_message")
    if not isinstance(message, str):
        texts = [t for entry in transcript for t in _texts(entry, "assistant") if t.strip()]
        message = texts[-1] if texts else ""
    if not message.strip():
        return None
    words = formal_words(message)
    if words and not human_writes_formally(transcript):
        return FORMAL_REASON.format(words=", ".join(words[:5]))
    return preview_problem(message)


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
