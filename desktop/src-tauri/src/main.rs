// Desktop shell for rebind: starts the bundled Python server on a free local port,
// shows its web UI in the window, and stops the server when the app quits.
#![cfg_attr(not(debug_assertions), windows_subsystem = "windows")]

use std::net::{TcpListener, TcpStream};
use std::path::{Path, PathBuf};
use std::process::{Child, Command, Stdio};
use std::sync::Mutex;
use std::time::{Duration, Instant};

use tauri::webview::DownloadEvent;
use tauri::{AppHandle, Manager, RunEvent, WebviewWindow, WebviewWindowBuilder};

struct Server(Mutex<Option<Child>>);

fn free_port() -> std::io::Result<u16> {
    Ok(TcpListener::bind("127.0.0.1:0")?.local_addr()?.port())
}

fn start_server(app: &AppHandle, port: u16) -> Result<Child, String> {
    let exe = if cfg!(windows) { "server/server.exe" } else { "server/server" };
    let exe = app
        .path()
        .resolve(exe, tauri::path::BaseDirectory::Resource)
        .map_err(|e| e.to_string())?;
    let data = app.path().app_data_dir().map_err(|e| e.to_string())?;
    let mut cmd = Command::new(&exe);
    cmd.env("REBIND_DATA", &data)
        .env("REBIND_PORT", port.to_string())
        .env("REBIND_VERSION", app.package_info().version.to_string())
        // the server exits when this pipe closes, even if the app is force-quit
        .env("REBIND_EXIT_WITH_PARENT", "1")
        .stdin(Stdio::piped());
    #[cfg(windows)]
    {
        use std::os::windows::process::CommandExt;
        cmd.creation_flags(0x0800_0000); // CREATE_NO_WINDOW: no console window for the server
    }
    cmd.spawn().map_err(|e| format!("{e} ({})", exe.display()))
}

/// Show a message on the loading page, which words it in the system language
/// (desktop/loading/index.html: key is one of its MESSAGES, detail fills {detail}).
fn show_message(window: &WebviewWindow, key: &str, detail: &str) {
    let js = format!("show({key:?}, {detail:?})");
    let _ = window.eval(js);
}

/// Wait until the server accepts connections, then point the window at it.
fn open_when_ready(app: AppHandle, window: WebviewWindow, port: u16) {
    let deadline = Instant::now() + Duration::from_secs(60);
    loop {
        if TcpStream::connect(("127.0.0.1", port)).is_ok() {
            let url = format!("http://127.0.0.1:{port}/").parse().unwrap();
            let _ = window.navigate(url);
            return;
        }
        let exited = app
            .state::<Server>()
            .0
            .lock()
            .unwrap()
            .as_mut()
            .map_or(true, |c| matches!(c.try_wait(), Ok(Some(_))));
        if exited || Instant::now() > deadline {
            show_message(&window, "failed", "");
            return;
        }
        std::thread::sleep(Duration::from_millis(150));
    }
}

/// `name` in `dir`, or `name (2)`, `name (3)`, ... if that file already exists.
fn unique_path(dir: &Path, name: &str) -> PathBuf {
    let p = Path::new(name);
    let stem = p.file_stem().and_then(|s| s.to_str()).unwrap_or("book");
    let ext = p.extension().and_then(|s| s.to_str()).map(|e| format!(".{e}")).unwrap_or_default();
    let mut path = dir.join(name);
    let mut n = 2;
    while path.exists() {
        path = dir.join(format!("{stem} ({n}){ext}"));
        n += 1;
    }
    path
}

/// Files saved by downloads, so the page can ask to reveal one by index (never by a path it chose).
struct Downloads(Mutex<Vec<PathBuf>>);
/// downloads in progress: URL -> where it is being saved
struct Pending(Mutex<std::collections::HashMap<String, PathBuf>>);

#[tauri::command]
fn reveal_download(id: usize, downloads: tauri::State<Downloads>) {
    let Some(path) = downloads.0.lock().unwrap().get(id).cloned() else { return };
    #[cfg(target_os = "macos")]
    let _ = Command::new("open").arg("-R").arg(&path).spawn();
    #[cfg(windows)]
    let _ = Command::new("explorer").arg(format!("/select,{}", path.display())).spawn();
}

/// Whether the window is in full screen, where macOS hides the window buttons beside the tab bar.
#[tauri::command]
fn is_fullscreen(window: tauri::WebviewWindow) -> bool {
    window.is_fullscreen().unwrap_or(false)
}

fn main() {
    let app = tauri::Builder::default()
        .manage(Server(Mutex::new(None)))
        .manage(Downloads(Mutex::new(Vec::new())))
        .manage(Pending(Mutex::new(std::collections::HashMap::new())))
        .invoke_handler(tauri::generate_handler![reveal_download, is_fullscreen])
        .setup(|app| {
            let handle = app.handle().clone();
            let config = app.config().app.windows[0].clone();
            let window = WebviewWindowBuilder::from_config(&handle, &config)?
                .on_download(|webview, event| {
                    match event {
                        // save PDFs to Downloads (the webview has no download UI of its own)
                        DownloadEvent::Requested { url, destination } => {
                            let name = destination
                                .file_name()
                                .and_then(|n| n.to_str())
                                .map(str::to_owned)
                                .or_else(|| url.path_segments().and_then(|mut s| s.next_back()).map(str::to_owned))
                                .unwrap_or_else(|| "book.pdf".into());
                            if let Ok(dir) = webview.app_handle().path().download_dir() {
                                *destination = unique_path(&dir, &name);
                            }
                            // macOS doesn't report the path when the download finishes; keep it by URL
                            webview.app_handle().state::<Pending>().0.lock().unwrap()
                                .insert(url.to_string(), destination.clone());
                        }
                        // tell the page, which shows a card with a "show in Finder" button
                        DownloadEvent::Finished { url, path, success } => {
                            let saved = webview.app_handle().state::<Pending>().0.lock().unwrap()
                                .remove(url.as_str());
                            let Some(path) = path.or(saved) else { return true };
                            if !success {
                                return true;
                            }
                            let name = path.file_name().map(|n| n.to_string_lossy().into_owned()).unwrap_or_default();
                            let downloads = webview.app_handle().state::<Downloads>();
                            let mut list = downloads.0.lock().unwrap();
                            list.push(path);
                            let js = format!("window.__rebindDownloaded?.({{id: {}, name: {name:?}}})", list.len() - 1);
                            let _ = webview.eval(js);
                        }
                        _ => {}
                    }
                    true
                })
                .build()?;

            let port = free_port()?;
            match start_server(&handle, port) {
                Ok(child) => {
                    *app.state::<Server>().0.lock().unwrap() = Some(child);
                    std::thread::spawn(move || open_when_ready(handle, window, port));
                }
                Err(e) => show_message(&window, "spawn", &e),
            }
            Ok(())
        })
        .build(tauri::generate_context!())
        .expect("failed to build the app");

    app.run(|handle, event| {
        if let RunEvent::Exit = event {
            if let Some(mut child) = handle.state::<Server>().0.lock().unwrap().take() {
                let _ = child.kill();
                let _ = child.wait();
            }
        }
    });
}
