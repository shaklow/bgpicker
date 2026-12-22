//! Native Umbriel JSON-lines event subscription. Families are complete replacement snapshots.
//! Layout targets are not live gesture/animation positions: animate between focus changes locally.

use serde::Deserialize;
use std::{
    collections::HashMap,
    ffi::OsString,
    io::{self, BufRead, BufReader, Read, Write},
    os::unix::net::UnixStream,
    path::{Path, PathBuf},
    sync::{
        atomic::{AtomicBool, Ordering},
        Arc, RwLock,
    },
    thread::{self, JoinHandle},
    time::Duration,
};

const SUBSCRIBE: &[u8] =
    b"{\"cmd\":\"subscribe\",\"events\":[\"overview\",\"windows\",\"workspaces\",\"outputs\"]}\n";
const MAX_SNAPSHOT: usize = 8 * 1024 * 1024;

fn socket_from(
    socket: Option<OsString>,
    runtime: Option<OsString>,
    display: Option<OsString>,
) -> Option<PathBuf> {
    if let Some(path) = socket.filter(|s| !s.is_empty()) {
        return Some(path.into());
    }
    let dir = runtime.filter(|s| !s.is_empty())?;
    let display = display.filter(|s| !s.is_empty())?;
    if Path::new(&display).file_name() != Some(display.as_os_str()) {
        return None;
    }
    let mut name = OsString::from("umbriel-");
    name.push(display);
    name.push(".sock");
    Some(PathBuf::from(dir).join(name))
}

pub fn umbriel_socket_path() -> Option<PathBuf> {
    socket_from(
        std::env::var_os("UMBRIEL_SOCKET"),
        std::env::var_os("XDG_RUNTIME_DIR"),
        std::env::var_os("WAYLAND_DISPLAY"),
    )
}

#[derive(Debug, Clone, PartialEq, Eq, Deserialize)]
pub struct Workspace {
    pub id: String,
    pub output: Option<String>,
    pub active: bool,
    #[serde(default)]
    pub focused: bool,
    pub layout: String,
    #[serde(default)]
    pub focused_window: String,
}

#[derive(Debug, Clone, PartialEq, Eq, Deserialize)]
pub struct Window {
    pub id: String,
    pub workspace: String,
    #[serde(default)]
    pub focused: bool,
    #[serde(default)]
    pub floating: bool,
    #[serde(default)]
    pub pinned: bool,
    #[serde(default)]
    pub minimized: bool,
    #[serde(default)]
    pub parent: String,
    /// Stable native column number, -1 means explicitly outside the strip.
    pub column: Option<i32>,
    /// Compatibility with releases predating the column field (layout target, not animation).
    pub x: Option<i32>,
}

#[derive(Debug, Clone, PartialEq, Eq, Deserialize)]
pub struct Output {
    pub name: String,
    pub focused: bool,
    pub enabled: bool,
}

#[derive(Debug, Default, Clone, PartialEq, Eq)]
pub struct UmbrielState {
    pub windows: Vec<Window>,
    pub workspaces: Vec<Workspace>,
    pub outputs: Vec<Output>,
    pub overview_open: bool,
    pub focused_output: Option<String>,
    last_tiled: HashMap<String, String>,
}

#[derive(Deserialize)]
#[serde(tag = "event", content = "data", rename_all = "lowercase")]
enum Snapshot {
    Windows(Vec<Window>),
    Workspaces(Vec<Workspace>),
    Outputs(Vec<Output>),
    Overview { open: bool },
}

impl UmbrielState {
    pub fn initial() -> Self {
        Self::default()
    }
    fn apply(&mut self, event: Snapshot) {
        match event {
            Snapshot::Overview { open } => {
                self.overview_open = open;
                return;
            }
            Snapshot::Windows(v) => self.windows = v,
            Snapshot::Workspaces(v) => self.workspaces = v,
            Snapshot::Outputs(v) => self.outputs = v,
        }
        self.focused_output = self
            .outputs
            .iter()
            .find(|o| o.enabled && o.focused)
            .map(|o| o.name.clone())
            .or_else(|| {
                self.workspaces
                    .iter()
                    .find(|ws| ws.active && ws.focused)
                    .and_then(|ws| ws.output.clone())
            });
        self.last_tiled.retain(|id, _| {
            self.workspaces
                .iter()
                .any(|ws| ws.id == *id && ws.layout == "scrolling")
        });
        for ws in self
            .workspaces
            .iter()
            .filter(|ws| ws.active && ws.layout == "scrolling")
        {
            if let Some(win) = Self::focused_tiled(ws, &self.windows) {
                self.last_tiled.insert(ws.id.clone(), win.id.clone());
            }
        }
    }
    fn tiled(w: &Window) -> bool {
        !(w.floating || w.pinned || w.minimized || !w.parent.is_empty())
            && w.column.map_or(w.x.is_some(), |c| c >= 0)
    }
    fn focused_tiled<'a>(ws: &Workspace, windows: &'a [Window]) -> Option<&'a Window> {
        windows
            .iter()
            .find(|w| {
                w.workspace == ws.id
                    && if ws.focused_window.is_empty() {
                        w.focused
                    } else {
                        w.id == ws.focused_window
                    }
            })
            .filter(|w| Self::tiled(w))
    }
    pub fn progress(&self, output: &str, column_span: usize) -> f64 {
        if self.outputs.iter().any(|o| o.name == output && !o.enabled) {
            return 0.5;
        }
        let Some(ws) = self
            .workspaces
            .iter()
            .find(|w| w.active && w.output.as_deref() == Some(output) && w.layout == "scrolling")
        else {
            return 0.5;
        };
        let Some(focus) = Self::focused_tiled(ws, &self.windows).or_else(|| {
            let id = self.last_tiled.get(&ws.id)?;
            self.windows
                .iter()
                .find(|w| w.workspace == ws.id && &w.id == id && Self::tiled(w))
        }) else {
            return 0.5;
        };
        let mut columns: Vec<_> = self
            .windows
            .iter()
            .filter(|w| w.workspace == ws.id && Self::tiled(w))
            .filter_map(|w| {
                if focus.column.is_some() {
                    w.column
                } else {
                    w.x
                }
            })
            .collect();
        columns.sort_unstable();
        columns.dedup();
        if columns.len() < 2 {
            return 0.5;
        }
        let Some(rank) = focus
            .column
            .or(focus.x)
            .and_then(|v| columns.binary_search(&v).ok())
        else {
            return 0.5;
        };
        let span = if column_span > 1 {
            column_span
        } else {
            columns.len()
        };
        (rank as f64 / (span - 1) as f64).min(1.0)
    }
}

#[derive(Debug, Clone)]
pub struct UmbrielClientConfig {
    pub socket_path: PathBuf,
    pub reconnect_interval: Duration,
    pub read_timeout: Option<Duration>,
}
impl UmbrielClientConfig {
    pub fn from_env() -> io::Result<Self> {
        umbriel_socket_path().map(Self::new).ok_or_else(|| {
            io::Error::new(
                io::ErrorKind::NotFound,
                "set UMBRIEL_SOCKET or both XDG_RUNTIME_DIR and WAYLAND_DISPLAY",
            )
        })
    }
    /// Verify a documented query before any live wallpaper surface is created.
    pub fn verify_session(&self) -> io::Result<()> {
        let mut stream = UnixStream::connect(&self.socket_path)?;
        let timeout = Some(Duration::from_secs(2));
        stream.set_write_timeout(timeout)?;
        stream.set_read_timeout(timeout)?;
        stream.write_all(b"{\"cmd\":\"workspaces\"}\n")?;
        let mut line = Vec::new();
        BufReader::new(stream)
            .take(MAX_SNAPSHOT as u64)
            .read_until(b'\n', &mut line)?;
        if line.last() == Some(&b'\n')
            && serde_json::from_slice::<serde_json::Value>(&line)
                .is_ok_and(|v| v.get("ok").is_some_and(|ws| ws.is_array()))
        {
            return Ok(());
        }
        Err(io::Error::new(
            io::ErrorKind::InvalidData,
            "unexpected workspaces reply",
        ))
    }
    pub fn new(path: impl Into<PathBuf>) -> Self {
        Self {
            socket_path: path.into(),
            reconnect_interval: Duration::from_millis(1500),
            read_timeout: Some(Duration::from_millis(250)),
        }
    }
}

#[derive(Default)]
struct Shared {
    stop: AtomicBool,
    connected: AtomicBool,
    state: RwLock<UmbrielState>,
}
pub struct UmbrielWatcher {
    shared: Arc<Shared>,
    worker: Option<JoinHandle<()>>,
}
impl UmbrielWatcher {
    pub fn spawn<F: FnMut(bool, &UmbrielState) + Send + 'static>(
        cfg: UmbrielClientConfig,
        mut on_update: F,
    ) -> Self {
        let shared = Arc::new(Shared::default());
        let inner = Arc::clone(&shared);
        let worker = thread::Builder::new()
            .name("bgpicker-umbriel".into())
            .spawn(move || {
                while !inner.stop.load(Ordering::Acquire) {
                    if let Ok(mut stream) = UnixStream::connect(&cfg.socket_path) {
                        let timeout = cfg.read_timeout.unwrap_or(Duration::from_millis(250));
                        if stream.set_read_timeout(Some(timeout)).is_ok()
                            && stream.write_all(SUBSCRIBE).is_ok()
                        {
                            let mut reader = BufReader::new(stream);
                            let mut line = Vec::new();
                            let mut state = UmbrielState::default();
                            while !inner.stop.load(Ordering::Acquire) {
                                let room = MAX_SNAPSHOT.saturating_sub(line.len());
                                if room == 0 {
                                    break;
                                }
                                match (&mut reader).take(room as u64).read_until(b'\n', &mut line) {
                                    Ok(0) => break,
                                    Ok(_) if line.last() != Some(&b'\n') => break,
                                    Err(e)
                                        if matches!(
                                            e.kind(),
                                            io::ErrorKind::TimedOut
                                                | io::ErrorKind::WouldBlock
                                                | io::ErrorKind::Interrupted
                                        ) =>
                                    {
                                        continue
                                    }
                                    Err(_) => break,
                                    Ok(_) => {}
                                }
                                if let Ok(event) = serde_json::from_slice::<Snapshot>(&line) {
                                    state.apply(event);
                                    *inner.state.write().expect("state lock") = state.clone();
                                    inner.connected.store(true, Ordering::Release);
                                    on_update(true, &state);
                                } else if serde_json::from_slice::<serde_json::Value>(&line)
                                    .is_ok_and(|v| v.get("err").is_some())
                                {
                                    break;
                                }
                                line.clear();
                            }
                            if inner.connected.swap(false, Ordering::AcqRel) {
                                let empty = UmbrielState::default();
                                *inner.state.write().expect("state lock") = empty.clone();
                                on_update(false, &empty);
                            }
                        }
                    }
                    let mut remaining = cfg.reconnect_interval;
                    while !remaining.is_zero() && !inner.stop.load(Ordering::Acquire) {
                        let step = remaining.min(Duration::from_millis(50));
                        thread::sleep(step);
                        remaining -= step;
                    }
                }
            })
            .expect("spawn Umbriel IPC watcher");
        Self {
            shared,
            worker: Some(worker),
        }
    }
    pub fn is_connected(&self) -> bool {
        self.shared.connected.load(Ordering::Acquire)
    }
    pub fn snapshot(&self) -> UmbrielState {
        self.shared.state.read().expect("state lock").clone()
    }
    pub fn stop(self) {
        drop(self);
    }
}
impl Drop for UmbrielWatcher {
    fn drop(&mut self) {
        self.shared.stop.store(true, Ordering::Release);
        if let Some(w) = self.worker.take() {
            let _ = w.join();
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use serde_json::{json, Value};
    use std::os::unix::net::UnixListener;
    use std::sync::mpsc;
    fn event(s: &mut UmbrielState, f: &str, data: Value) {
        s.apply(serde_json::from_value(json!({"event":f,"data":data})).unwrap())
    }
    fn ws(id: &str, out: Option<&str>, layout: &str, focused: &str) -> Value {
        json!({"id":id,"active":true,"focused":true,"focused_window":focused,"output":out,"layout":layout})
    }
    fn win(id: &str, ws: &str, col: i32) -> Value {
        json!({"id":id,"workspace":ws,"column":col,"x":33,"row":0})
    }
    #[test]
    fn ranks_real_columns_per_output_and_preserves_tiled_focus() {
        let mut s = UmbrielState::default();
        let mut a = ws("one", Some("DP-1"), "scrolling", "c");
        let b = ws("two", Some("DSI-1"), "dwindle", "e");
        let u = ws("detached", None, "scrolling", "");
        let w = json!([win("a","one",0),win("b","one",1),win("c","one",1),win("d","one",3),
                       win("e","two",2),{"id":"f","workspace":"one","floating":true,"x":-100}]);
        event(&mut s, "windows", w);
        event(
            &mut s,
            "outputs",
            json!([{"name":"DSI-1","focused":true,"enabled":true}]),
        );
        event(&mut s, "workspaces", json!([a, b, u]));
        assert_eq!(s.focused_output.as_deref(), Some("DSI-1"));
        assert_eq!(s.progress("DP-1", 0), 0.5);
        assert_eq!(s.progress("DP-1", 6), 0.2);
        assert_eq!(s.progress("DSI-1", 6), 0.5);
        a["focused_window"] = json!("f");
        event(&mut s, "workspaces", json!([a]));
        assert_eq!(s.progress("DP-1", 6), 0.2);
        event(&mut s, "windows", json!([]));
        assert_eq!(s.progress("DP-1", 6), 0.5);
        event(&mut s, "workspaces", json!([]));
        assert!(s.last_tiled.is_empty());
    }
    #[test]
    fn geometry_fallback_only_when_column_absent() {
        let mut s = UmbrielState::default();
        event(
            &mut s,
            "workspaces",
            json!([ws("w", Some("D"), "scrolling", "right")]),
        );
        event(
            &mut s,
            "windows",
            json!([{"id":"left","workspace":"w","x":-42},{"id":"right","workspace":"w","x":240},
                          {"id":"detached","workspace":"w","column":-1,"x":470}]),
        );
        assert_eq!(s.progress("D", 0), 1.);
        event(&mut s, "overview", json!({"open":true,"mode":"spread"}));
        assert!(s.overview_open);
        event(&mut s, "overview", json!({"open":false,"mode":"spread"}));
        assert!(!s.overview_open);
    }
    #[test]
    fn socket_override_then_display_fallback() {
        let val = |s: &str| Some(OsString::from(s));
        assert_eq!(
            socket_from(val("/override"), None, None),
            Some("/override".into())
        );
        assert_eq!(
            socket_from(val(""), val("/run/user/1"), val("wayland-4")),
            Some("/run/user/1/umbriel-wayland-4.sock".into())
        );
        assert!(socket_from(None, val("/tmp"), None).is_none());
    }
    #[test]
    fn real_socket_subscribes_resets_reconnects_and_handles_partial_lines() {
        let p =
            std::env::temp_dir().join(format!("bgpicker-umbriel-test-{}.sock", std::process::id()));
        let listener = UnixListener::bind(&p).unwrap();
        let (tx, rx) = mpsc::channel();
        let server = thread::spawn(move || {
            for response in [
                r#"{"err":"not ready"}"#,
                r#"{"event":"overview","data":{"open":true,"mode":"workspaces"}}"#,
                r#"{"event":"overview","data":{"open":false,"mode":"workspaces"}}"#,
            ] {
                let (mut stream, _) = listener.accept().unwrap();
                let mut req = String::new();
                BufReader::new(&stream).read_line(&mut req).unwrap();
                assert_eq!(
                    serde_json::from_str::<Value>(&req).unwrap(),
                    serde_json::from_slice::<Value>(SUBSCRIBE).unwrap()
                );
                stream.write_all(&response.as_bytes()[..8]).unwrap();
                thread::sleep(Duration::from_millis(55));
                writeln!(stream, "{}", &response[8..]).unwrap();
            }
        });
        let mut cfg = UmbrielClientConfig::new(&p);
        cfg.read_timeout = Some(Duration::from_millis(15));
        cfg.reconnect_interval = Duration::from_millis(10);
        let w = UmbrielWatcher::spawn(cfg, move |c, s| {
            let _ = tx.send((c, s.overview_open));
        });
        for expected in [(true, true), (false, false), (true, false)] {
            assert_eq!(rx.recv_timeout(Duration::from_secs(5)).unwrap(), expected);
        }
        w.stop();
        server.join().unwrap();
        std::fs::remove_file(p).unwrap();
    }
}
