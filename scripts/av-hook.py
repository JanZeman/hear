#!/usr/bin/env python3
"""av-hook.py - the one entry point for ai-venture's per-turn vendor hooks.

Each vendor adapter registers exactly one ai-venture command per event, and this script runs every
check that belongs to that event, in a fixed order, and answers in the vendor's own format:

    python3 av-hook.py prompt   claude|codex   # UserPromptSubmit
    python3 av-hook.py pre-tool claude|codex   # PreToolUse
    python3 av-hook.py stop     claude|codex   # Stop

prompt     A bare `av` from the human re-sends AGENTS.md in full with the order to reload it and
           say so. Otherwise makes sure the rules are in context (Claude only, see
           `rules_missing`). Then adds the short per-turn reminders.
pre-tool   Adds the credential and repository-boundary reminder for the target of a tool call.
stop       Checks the outgoing reply: Git-state claims and command blocks, the Board, and the
           reply rules a script can verify (informal Czech address, previews that open). All
           blocking reasons are joined into one block, so the agent fixes everything in one pass.

The individual checks stay standalone scripts next to this one, each with its own tests. Session
start keeps its own entry (`ai-venture-guard.sh`), because it serves every vendor, not only the
ones with per-turn hooks.

Safety: every check reads the same payload, a failing or slow check is skipped, and this script
always exits 0, so a bug here can never eat the human's prompt or trap a session.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
TIMEOUT = 20

PROMPT_CHECKS = (
    ("bash", "check-pending-migrations.sh"),
    ("bash", "check-safe-001-reminder.sh"),
    ("bash", "check-git-commit-format-reminder.sh"),
    ("bash", "check-staffing-recovery.sh"),
)
PRE_TOOL_CHECKS = (("bash", "check-credential-repo-boundary.sh"),)
STOP_CHECKS = (
    ("python3", "check-git-state-claim.py"),
    ("python3", "check-response-board.py"),
    ("python3", "check-reply-rules.py"),
)

# A line of AGENTS.md that every copy carries, downstream and at root, and that no ordinary reply
# reproduces: its presence in the transcript proves the rule text reached this session.
RULES_MARKER = "`AV-RESPONSE-001` [`P1`]"
IMPORT_LINE = "@AGENTS.md"

AV_COMMAND = "av"
AV_PREFIX = (
    "The human typed `av`: they saw you break the ai-venture rules, so AGENTS.md follows in full. "
    "Read all of it now. Open your reply with one line in the conversation's language saying that "
    "the rules are reloaded, then answer as a session's first response (banner and Board header), "
    "and continue the previous task under these rules.\n\n"
)
RULES_PREFIX = (
    "The ai-venture rules (AGENTS.md) were not loaded in this session, so they follow now. Follow "
    "them from this turn on. Open your reply with one line in the conversation's language saying "
    "that the rules were not loaded and are loaded now.\n\n"
)


def run_check(interpreter: str, name: str, payload: str, *args: str) -> str:
    """The check's stdout, stripped; empty when it is missing, fails, or times out."""
    script = HERE / name
    if not script.is_file():
        return ""
    try:
        result = subprocess.run(
            [interpreter, str(script), *args],
            input=payload,
            capture_output=True,
            text=True,
            timeout=TIMEOUT,
        )
    except (OSError, subprocess.SubprocessError):
        return ""
    return result.stdout.strip()


def project_root(data: dict) -> Path | None:
    """The repository whose rules apply: the vendor's project dir, else the payload's cwd."""
    for candidate in (os.environ.get("CLAUDE_PROJECT_DIR"), data.get("cwd"), os.getcwd()):
        if not candidate:
            continue
        try:
            top = subprocess.run(
                ["git", "-C", candidate, "rev-parse", "--show-toplevel"],
                capture_output=True,
                text=True,
                timeout=5,
            ).stdout.strip()
        except (OSError, subprocess.SubprocessError):
            top = ""
        if top:
            return Path(top)
    return None


def _state_file(session_id: str) -> Path:
    safe = "".join(c for c in session_id if c.isalnum() or c in "-_")[:80] or "unknown"
    return Path(tempfile.gettempdir()) / "ai-venture-hooks" / f"{safe}.rules-loaded"


def rules_missing(data: dict) -> Path | None:
    """AGENTS.md to inject when this Claude session provably lacks it, else None.

    The rules count as present when CLAUDE.md imports AGENTS.md (Claude Code then loads it with
    CLAUDE.md, also where no hook runs), when the transcript already shows the rule text (the
    guard's forced print, an earlier injection, or the agent's own read of the file), or when this
    script already injected it for this session.
    """
    root = project_root(data)
    if root is None:
        return None
    agents = root / "AGENTS.md"
    if not agents.is_file():
        return None
    try:
        claude_md = (root / "CLAUDE.md").read_text(encoding="utf-8", errors="replace")
    except OSError:
        claude_md = ""
    if any(line.strip() == IMPORT_LINE for line in claude_md.splitlines()):
        return None
    session = str(data.get("session_id") or "")
    if session and _state_file(session).exists():
        return None
    transcript = data.get("transcript_path")
    if transcript:
        try:
            if RULES_MARKER in Path(transcript).expanduser().read_text(
                encoding="utf-8", errors="replace"
            ):
                return None
        except OSError:
            pass
    return agents


def _mark_injected(data: dict) -> None:
    session = str(data.get("session_id") or "")
    if not session:
        return
    state = _state_file(session)
    try:
        state.parent.mkdir(parents=True, exist_ok=True)
        state.touch()
    except OSError:
        pass


def is_av_command(data: dict) -> bool:
    """True for a bare `av`, ignoring case, surrounding space and a dictated full stop."""
    prompt = data.get("prompt")
    return isinstance(prompt, str) and prompt.strip().rstrip(".").strip().lower() == AV_COMMAND


def handle_prompt(vendor: str, payload: str, data: dict) -> str:
    notes = []
    root = project_root(data)
    if is_av_command(data) and root is not None and (root / "AGENTS.md").is_file():
        try:
            notes.append(AV_PREFIX + (root / "AGENTS.md").read_text(encoding="utf-8"))
            _mark_injected(data)
        except OSError:
            pass
    elif vendor == "claude":
        agents = rules_missing(data)
        if agents is not None:
            try:
                notes.append(RULES_PREFIX + agents.read_text(encoding="utf-8"))
                _mark_injected(data)
            except OSError:
                pass
    notes += [run_check(i, n, payload) for i, n in PROMPT_CHECKS]
    text = "\n\n".join(note for note in notes if note)
    if not text:
        return ""
    if vendor == "codex":
        return json.dumps(
            {"hookSpecificOutput": {"hookEventName": "UserPromptSubmit", "additionalContext": text}}
        )
    return text


def handle_pre_tool(vendor: str, payload: str, data: dict) -> str:
    text = "\n".join(filter(None, (run_check(i, n, payload) for i, n in PRE_TOOL_CHECKS)))
    if not text:
        return ""
    if vendor == "codex":
        return json.dumps(
            {"hookSpecificOutput": {"hookEventName": "PreToolUse", "additionalContext": text}}
        )
    # Claude Code surfaces a PreToolUse note only through this envelope; plain stdout is unseen.
    return json.dumps(
        {
            "hookSpecificOutput": {"hookEventName": "PreToolUse", "permissionDecision": "allow"},
            "systemMessage": text,
        }
    )


def handle_stop(vendor: str, payload: str, data: dict) -> str:
    if vendor == "claude":
        strip = HERE / "permission-auto-strip.sh"
        if strip.is_file():
            # Its summary is for the human's transcript view, not a reason to block.
            summary = run_check("bash", strip.name, payload)
            if summary:
                print(summary, file=sys.stderr)
    reasons = []
    for interpreter, name in STOP_CHECKS:
        output = run_check(interpreter, name, payload, vendor)
        try:
            answer = json.loads(output) if output else {}
        except ValueError:
            continue
        if isinstance(answer, dict) and answer.get("decision") == "block" and answer.get("reason"):
            reasons.append(str(answer["reason"]))
    if reasons:
        return json.dumps({"decision": "block", "reason": "\n\n".join(reasons)})
    return "{}" if vendor == "codex" else ""


HANDLERS = {"prompt": handle_prompt, "pre-tool": handle_pre_tool, "stop": handle_stop}


def main(argv: list[str]) -> int:
    event = argv[1] if len(argv) > 1 else ""
    vendor = argv[2] if len(argv) > 2 else "claude"
    handler = HANDLERS.get(event)
    if handler is None:
        return 0
    try:
        payload = sys.stdin.read()
        data = json.loads(payload or "{}")
        if not isinstance(data, dict):
            data = {}
        output = handler(vendor, payload, data)
    except Exception:  # A hook bug must never eat a prompt or trap a session.
        output = "{}" if vendor == "codex" and event == "stop" else ""
    if output:
        print(output)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
