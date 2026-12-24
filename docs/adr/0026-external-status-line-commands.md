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

## Rationale

An arbitrary shell command is a security and privacy boundary, not a UI
segment. Keeping execution on the app server lets the CLI, Desktop and ACP
share the same payload and guardrails while ADR 0016 keeps the Rust client
thin. Additive payload versioning lets scripts evolve without a flag day.
Sending the command to every client would expand the secret-bearing surface
without enabling any rendering capability.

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

## Flag To User When

- A change would send the command or its output to a client, execute an
  untrusted project value, relax the timeout/output/environment bounds, or
  add interactive/JS/WASM status APIs; these need explicit user and
  architecture review.
