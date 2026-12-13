# CLAUDE.md

Claude Code adapter for this repository.

<!-- AI-VENTURE-HOOKS:START -->
## Session Start - MANDATORY

Run immediately without asking for confirmation:

```bash
AI_VENTURE_VENDOR=claude bash "$(git rev-parse --show-toplevel)/ai-venture-guard.sh"
```

Follow its output. If the guard fails, stop and ask the human before continuing.

## Every Change - MANDATORY

Read and follow `AGENTS.md` in full. A bare `av` from the human means you broke it: re-read it
now, say so in one line, and continue under it.

@AGENTS.md

## Task Start - MANDATORY

Begin the first user-visible response of each session with the `AV-SESSION-002` banner, once.

After that banner, render the AI-venture Board and first-response SESSION introduction required by
`AV-RESPONSE-001` in `AGENTS.md`.

Before substantive work, load the Venture Context, Goals, Roadmap, and the standards and skills
`AGENTS.md` routes.
<!-- AI-VENTURE-HOOKS:END -->

Keep only vendor-specific Claude content outside this managed block.
