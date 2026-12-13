# Agent Hooks

ai-venture hook definitions. Vendor adapters are generated from these during sync.

Do not add project-specific hooks here - this file is kept in sync with the ai-venture.
Projects can add their own hooks directly in their adapter files, outside the
`AI-VENTURE-HOOKS` markers.

## on-session-start

Commands that must run at the beginning of every agent session:

```bash
bash "$(git rev-parse --show-toplevel)/ai-venture-guard.sh"
```

## on-every-change

Read and follow `AGENTS.md` in full. A bare `av` from the human means you broke it: re-read it
now, say so in one line, and continue under it.

## on-task-start

Begin the first user-visible response of each session with the `AV-SESSION-002` banner, once.

After that banner, render the AI-venture Board and first-response SESSION introduction required by
`AV-RESPONSE-001` in `AGENTS.md`.

Before substantive work, load the Venture Context, Goals, Roadmap, and the standards and skills
`AGENTS.md` routes.
