# 0025 Interactive CLI Peer Registry Membership

## Decision

A private, non-multiplexed app server joins the loopback peer registry
(`$VIBE_HOME/active/app-servers/`) and answers held-session requests only when
an interactive session spawns it with `--peer-registry`. The flag is passed by
every interactive session path — the main launch, `vibe --worktree`, the
keyless (no-API-key) preloop, and the onboarding round, whose child the loop
adopts as the session's server — and by no non-session path: headless
(`vibe -p`, `--prompt-file`), `vibe mcp`, `vibe config`, `vibe logout`, the
`--setup` wizard rounds, `vibe run-server`, ACP and the shared app server stay
off the registry. Opted-in private servers also call `refuse_writes()`, so the
listener answers peers' reads and held requests but not the turns-in-flight
writes (`interrupt`, `pending_callback_answer`). The shared app server's
membership and its own `refuse_writes()` rule are unchanged. This extends
[0023](0023-shared-app-server.md), which premised registry membership on
multiplexed/shared servers only.

Every held-session write routes through the session's holder: a peer process
asks the holder, and the holder's own channel answers. A peer never writes
directly to another process's session, and no process answers for a session it
does not hold.

## Rationale

Issue #2: `send_to_session` between two independent interactive CLIs failed
with `session_busy` because private app servers never joined the registry and
held `process_peers=None`, so cross-process routing was impossible. Letting the
interactive CLI opt in makes peer messaging work for that topology.

The tradeoff is security surface. The registry token sits in an owner-only
directory but is readable by any process of the user, including commands the
agent runs. Joining the registry exposes a `127.0.0.1` token-guarded listener
that answers held writes. The blast radius stays bounded by two invariants:
writes route only through the live holder, and only the interactive TUI opts
in. The pending VIBE-6440 security review must re-examine this expanded set of
answerers; the opt-in gate is the lever if that review narrows it.

## Agent Guidance

- Route every cross-process write through the holder's channel; never let a
  peer write to a session it does not hold.
- Pass `--peer-registry` on every interactive session path (main launch,
  worktree, keyless preloop, onboarding round) and on no non-session path;
  adding it to a non-session path is a capability-gate change requiring
  approval.
- Call `refuse_writes()` on opted-in private servers so the listener exposes
  only peers' reads and held requests, not the turns-in-flight writes.
- Keep `park_on_close=false` on opted-in private servers: no background
  take-over or parked session on a private server.
- The registry answers only reads and holder-routed operations
  (`HELD_METHODS`); do not add methods without reviewing the security model.

## Flag To User When

- A change lets a process answer held writes for a session it does not hold,
  or write to a session without routing through its holder.
- A change adds `--peer-registry` to a non-session path, or widens registry
  membership beyond the interactive session paths before VIBE-6440 concludes.
