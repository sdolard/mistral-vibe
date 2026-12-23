//! How the app-server is launched, and the startup timing marks.

use std::ffi::OsStr;
use std::path::{Path, PathBuf};

use crate::server::{Launch, DEFAULT_APP_SERVER_ARGS};

#[cfg(test)]
mod tests;

/// Launch command from the process environment; see [`resolve_launch`] for the
/// precedence between replay, `VIBE_APP_SERVER_CMD`, `VIBE_APP_SERVER_BIN`, the
/// binary's own source checkout, and the `uv run` default.
pub fn launch_from_env(invocation_cwd: &Path) -> Launch {
    let cmd = std::env::var("VIBE_APP_SERVER_CMD").ok();
    let bin = std::env::var("VIBE_APP_SERVER_BIN").ok();
    let replay = std::env::var("VIBE_REPLAY_BIN").ok();
    let replaying = std::env::var_os("VIBE_REPLAY_FIXTURE").is_some();
    let configured_cwd = std::env::var_os("VIBE_APP_SERVER_CWD");
    let cwd = Some(resolve_launch_cwd(
        invocation_cwd,
        configured_cwd.as_deref(),
    ));
    // Outside any source checkout, `uv run` resolves whatever the PATH holds,
    // which can be a different build than this binary (issue #4). Prefer the
    // checkout this binary was built from; explicit overrides always win, and
    // a cwd inside a checkout keeps the `uv run` default (it syncs the venv).
    let checkout = if cmd.is_none()
        && bin.is_none()
        && configured_cwd.is_none()
        && !replaying
        && checkout_root(invocation_cwd).is_none()
    {
        checkout_launch()
    } else {
        None
    };
    resolve_launch(cmd, bin, replay, replaying, cwd, checkout)
}

/// Decide how to launch the app-server from already-read env values. Precedence:
/// replay (`VIBE_REPLAY_BIN`) -> `VIBE_APP_SERVER_CMD` (a full command line, used
/// by the Makefile / source checkouts) -> `VIBE_APP_SERVER_BIN` (a single
/// installed binary path, used by wheel installs) -> the binary's own source
/// checkout -> the `uv run` default.
///
/// Split out as a pure function so it can be tested without touching process env.
pub fn resolve_launch(
    cmd: Option<String>,
    bin: Option<String>,
    replay: Option<String>,
    replaying: bool,
    cwd: Option<PathBuf>,
    checkout: Option<Launch>,
) -> Launch {
    if replaying {
        if let Some(replay) = replay {
            if !replay.trim().is_empty() {
                return Launch {
                    program: replay,
                    args: Vec::new(),
                    cwd,
                    from_cmd: false,
                };
            }
        }
    }
    // Full command line (program + args), parsed with POSIX shell quoting so an
    // argument path with spaces survives (e.g. `uv run --with-editable "/a b/harness"
    // vibe-app-server`). The value already carries every param
    // it needs, so the always-on params are not appended here; a command's own
    // flag (`Launch::without_target_preload`) still is. On unbalanced quotes
    // shlex returns None; fall back to a plain whitespace split rather than fail.
    if let Some(cmd) = cmd {
        if !cmd.trim().is_empty() {
            let tokens = shlex::split(&cmd)
                .unwrap_or_else(|| cmd.split_whitespace().map(str::to_owned).collect());
            let mut parts = tokens.into_iter();
            let program = parts.next().unwrap_or_else(|| "uv".into());
            return Launch {
                program,
                args: parts.collect(),
                cwd,
                from_cmd: true,
            };
        }
    }
    // Wheel install: the value is the installed app-server path, trimmed of
    // surrounding whitespace (interior spaces preserved, unlike CMD which is
    // split). Only the always-on params follow it.
    if let Some(bin) = bin {
        if !bin.trim().is_empty() {
            return Launch {
                program: bin.trim().to_owned(),
                args: DEFAULT_APP_SERVER_ARGS
                    .iter()
                    .map(|s| (*s).to_owned())
                    .collect(),
                cwd,
                from_cmd: false,
            };
        }
    }
    // A binary built from a source checkout, launched from outside any
    // checkout: run that checkout's own app-server rather than whatever
    // `uv run` would resolve from the cwd. The resolved cwd still applies.
    if let Some(launch) = checkout {
        return Launch { cwd, ..launch };
    }
    Launch {
        cwd,
        ..Launch::default()
    }
}

/// The source-checkout root containing `path`, when it sits inside one.
fn checkout_root(path: &Path) -> Option<PathBuf> {
    path.ancestors()
        .find(|root| root.join("vibe/cli-rust/Cargo.toml").is_file())
        .map(Path::to_path_buf)
}

/// The venv app-server of a checkout root, when that venv exists.
fn checkout_server(root: &Path) -> Option<PathBuf> {
    let server = root.join(".venv/bin/vibe-app-server");
    server.is_file().then_some(server)
}

/// The app-server of the checkout this binary was built from, when that
/// checkout has a ready venv; `None` for wheel and tool installs.
fn checkout_launch() -> Option<Launch> {
    let exe = std::env::current_exe().ok()?.canonicalize().ok()?;
    let server = checkout_server(&checkout_root(&exe)?)?;
    Some(Launch {
        program: server.to_string_lossy().into_owned(),
        args: DEFAULT_APP_SERVER_ARGS
            .iter()
            .map(|s| (*s).to_owned())
            .collect(),
        cwd: None,
        from_cmd: false,
    })
}

/// Anchor the app-server cwd before `--workdir` changes the process directory.
pub fn resolve_launch_cwd(invocation_cwd: &Path, configured: Option<&OsStr>) -> PathBuf {
    let Some(configured) = configured.filter(|path| !path.is_empty()) else {
        return invocation_cwd.to_path_buf();
    };
    let configured = PathBuf::from(configured);
    if configured.is_absolute() {
        configured
    } else {
        invocation_cwd.join(configured)
    }
}

use std::time::Instant;

/// Process-wide startup clock and first-draw instant, which `vibe.startup`
/// reports against.
static PROCESS_START: std::sync::OnceLock<Instant> = std::sync::OnceLock::new();
static FIRST_DRAW: std::sync::OnceLock<Instant> = std::sync::OnceLock::new();

pub fn mark_first_draw() {
    let _ = FIRST_DRAW.set(crate::clock::real_now());
}

pub fn first_frame_duration_ms() -> Option<u64> {
    let start = PROCESS_START.get()?;
    Some(FIRST_DRAW.get()?.duration_since(*start).as_millis() as u64)
}

pub fn agent_ready_duration_ms() -> Option<u64> {
    Some(
        crate::clock::real_now()
            .duration_since(*PROCESS_START.get()?)
            .as_millis() as u64,
    )
}

pub struct StartupRecorder {
    enabled: bool,
    start: Instant,
    marks: Vec<(&'static str, Instant)>,
}

impl Default for StartupRecorder {
    fn default() -> Self {
        Self::new()
    }
}

impl StartupRecorder {
    pub fn new() -> Self {
        let enabled = std::env::var("VIBE_STARTUP_TIMINGS")
            .map(|v| !v.is_empty())
            .unwrap_or(false);
        let start = crate::clock::real_now();
        let _ = PROCESS_START.set(start);
        Self {
            enabled,
            start,
            marks: Vec::new(),
        }
    }

    pub fn record(&mut self, name: &'static str) {
        if self.enabled {
            self.marks.push((name, crate::clock::real_now()));
        }
    }

    pub fn flush(&self) {
        if !self.enabled {
            return;
        }
        for (name, t) in &self.marks {
            eprintln!(
                "vibe-startup {}={}ms",
                name,
                t.duration_since(self.start).as_millis()
            );
        }
    }
}
