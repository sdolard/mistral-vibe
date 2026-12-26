# 0026 External Status Line Commands

## Decision

`statusLine` is an opt-in, server-owned external-command contract. The app
server alone reads the command, builds the versioned JSON payload, executes
it within the documented resource bounds and sanitizes its stdout. Clients
receive only the additive `statusLineEnabled` bit and a typed render response;
they never need the command text. Effective-config reads and journal exports
redact the setting, and settings-field APIs omit it. The payload is camelCase
and additive, and contains no workspace path, credentials, command output or
stderr.

A project-layer command runs only in a trusted project. The default is off:
no command execution, render RPC or extra footer rows. The Rust client is a
thin renderer above the existing bottom bar, not a second command runner.

The command contract and its numeric bounds are specified in
[Status line command](../reference/configuration.md#status-line-command);
the RPC and client fencing rules are in
[Status line render](../reference/app-server-protocol.md#status-line-render).

**Typed segments (extended 2026-12-26, fork ticket #9, after explicit user and
architecture review).** A command may emit one versioned JSON document instead
of plain text; its segments carry a text, an optional style from the closed
semantic palette and an optional `https:` link. The server validates and bounds
every segment and degrades per item: an invalid style or link is dropped and
its text kept, a malformed document or unknown version falls back to the plain
text path. The render response keeps `lines` — the text projection derived
from the segments, the single source of truth — and adds the additive optional
`segments` field (ADR 0014 tolerance); clients that do not know segments keep
rendering `lines`. The Rust client maps the palette to the theme's `text_*`
accessors, renders spans, and opens a validated link on click through the typed
`external_url` action after re-validating it with the server's strict rule. No
ANSI/OSC crosses the wire and no OSC 8 is emitted in the footer; the existing
execution and output bounds are unchanged. Mechanics live in the two reference
sections linked above.

**Payload enrichment (extended 2026-12-26, fork ticket #8).** The version 1
input payload additively exposes `session.id` from the existing session
identity and `context.compactionThreshold` from the existing runtime snapshot.
`context.window` remains the active model's raw maximum context length. Both
new values are optional and omitted when unavailable; no Runtime/Core, harness
or existing API transport is changed. Fields that would require a new
measurement, API signal or security review — durations, cached-token counters
without a presence signal, rate limits, TPS/TTFT, output style and `TMPDIR` —
remain deferred rather than publishing misleading zeroes or inferred values.
Telemetry keeps the existing render events and never carries payload values.

## Rationale

An arbitrary shell command is a security and privacy boundary, not a UI
segment. Keeping execution on the app server lets the CLI, Desktop and ACP
share the same payload and guardrails while ADR 0016 keeps the Rust client
thin. Additive payload versioning lets scripts evolve without a flag day.
Sending the command to every client would expand the secret-bearing surface
without enabling any rendering capability. Typed segments were preferred over
raw ANSI/OSC passthrough (rejected): a closed palette and validated links stay
bounded and testable, older clients keep the text projection, and no
terminal-injection surface reopens.

## Agent Guidance

- Keep command discovery, payload construction, process execution,
  sanitization and telemetry on the app server; project config must pass the
  existing trust merge.
- Use the typed `statusLine/render` models and camelCase wire fields. Fence
  answers by session and request nonce, track the cwd that scheduled each
  render, coalesce refreshes, and abort/clear on session switch, real cwd
  relocation or opt-out. A committed relocation announces the destination
  runtime so its `statusLineEnabled` bit takes effect without a session-ID
  change.
- Normalize every recognized terminal line boundary and strip ANSI control
  strings (OSC, DCS, SOS, PM and APC) and C0/C1 controls other than tab and
  line boundaries on the server; keep the client's line and length bounds as
  defense in depth.
- Render at most the documented lines above the bottom bar, preserving its
  hit targets, selection and transcript minimum. Client-side checks are
  defense in depth, not a second implementation of command execution.
- Update the schema, payload/reference documentation, telemetry and UI
  scenarios in the same change. Do not expose the command through Settings
  Manager, Le Chat Web or another config projection without an explicit
  security review.
- Validate segments per item on the server and degrade per item (drop the
  style or link, keep the text); never let one bad segment fail the whole
  render. Keep `lines` derived from the segments and apply the per-line
  character budget coherently to both.
- Mirror the strict link rule on the client before opening (`https` only,
  parsed URL, non-empty host, no userinfo, no control characters, bounded
  length): `external_url::is_safe` alone is weaker. Keep Rust deserialization
  tolerant so an unknown style never blanks the footer, store link hit areas
  on the client `View` (cleared each frame, gated out of modal overlays) and
  compute hit rects after ellipsize.

## Flag To User When

- A change would send the command or its output to a client, execute an
  untrusted project value, relax the timeout/output/environment bounds, or
  add interactive/JS/WASM status APIs; these need explicit user and
  architecture review.
- A change would allow link schemes beyond `https:`, arbitrary click actions,
  menus or callbacks, OSC 8 in the footer, or move link opening off the typed
  `external_url` action.
