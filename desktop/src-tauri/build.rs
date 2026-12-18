fn main() {
    // declare app commands so the remote-origin capability can grant them
    tauri_build::try_build(
        tauri_build::Attributes::new()
            .app_manifest(tauri_build::AppManifest::new().commands(&["reveal_download", "is_fullscreen"])),
    )
    .expect("failed to run tauri-build");
}
