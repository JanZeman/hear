# Visual Preview

Canonical procedure for `AV-PREVIEW-001`: how an agent shares a visual preview with the human so
that one click shows the rendered result.

**Audience**: coding agents, in every vendor, operating system, and tool.

## Why

A preview the human cannot open costs more than no preview: they click, nothing happens, and they
have to debug the agent's handoff instead of judging the design. The usual causes are a bare path,
a `file://` link that the chat client or browser refuses, a server that was never started or has
already stopped, and a link nobody opened before sharing it.

## Applies to

Any visual result the human is asked to look at: a screenshot, an image or icon set, a rendered
HTML page or mockup, a chart, or a comparison of variants. It does not apply to source text the
human reads as text.

## Procedure

1. **Collect only the preview files.** Put the screenshot, images, or page with its own assets in
   one place. Nothing else from the repository or home directory belongs in the preview.
2. **Serve them on loopback only.** Run the helper in the background, from the repository root:

   ```text
   python3 scripts/serve-preview.py --name <readable-label> <preview files or one folder>
   ```

   It stages a private copy of only those files, binds `127.0.0.1` on a free port, answers only
   under a random path token, accepts only a loopback `Host` header, refuses directory listings,
   checks the entry page and every image over HTTP, prints the URL, and stops after one hour
   (`--ttl`). Several images get a generated gallery page; a folder with `index.html` is served as
   a site. Another server is acceptable only with the same properties: loopback bind, only the
   preview files, no listing, and a time limit.
3. **Open it and look.** Load the printed URL in a browser available to you (headless browser
   screenshot, in-app browser, or the human's own browser through a browser tool) and confirm that
   the content actually rendered: images visible, layout present, no error page. The helper's HTTP
   check proves delivery, not rendering. If you have no way to render it, say so plainly instead of
   claiming it works.
4. **Share it as a one-click link while the server runs.** Give a descriptive clickable link and
   the visible URL, for example
   `[Compare the three icons](http://127.0.0.1:56432/status-icons-1a2b3c4d5e6f/)`, plus one line on
   what to look at. Say how long the link stays alive. Stop the server when the human is done, or
   restart it and share the new URL if they come back after it stopped.

## Boundaries

- Never bind `0.0.0.0`, a LAN address, or a tunnel to share a preview; that is a new external
  access path and goes to the human first (`AV-MODEL-001`).
- Never serve the repository root, the home directory, or any folder that contains more than the
  preview; never include secrets or personal data the human did not ask to see (`AV-SAFE-001`).
- A `file://` link or a bare path is never a substitute for the served link, even when it opens on
  your side.
- When the human is not on the machine that serves the preview (for example a cloud agent and a
  human on a laptop), a loopback link cannot reach them. Deliver the rendered preview through the
  conversation's own channel instead (an attached image or a published page you have opened), or
  state that no one-click preview is possible from here.
