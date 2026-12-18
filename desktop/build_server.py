"""Build the bundled server for the desktop app (run on each target OS).

Outputs desktop/build/server/ (the frozen Python server). Typesetting uses a
Chromium-based browser already installed on the machine (see layout.installed_chromium).
The rebind_native extension (native/) is compiled by `uv sync`, which needs a Rust toolchain.
"""
import os
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
BUILD = HERE / "build"


def run(*cmd, **kw):
    print("$", " ".join(map(str, cmd)), flush=True)
    subprocess.run(cmd, check=True, **kw)


def main():
    pnpm = "pnpm.cmd" if os.name == "nt" else "pnpm"
    run(pnpm, "install", "--frozen-lockfile", cwd=ROOT / "frontend")
    run(pnpm, "build", cwd=ROOT / "frontend")
    run(sys.executable, "-m", "PyInstaller", "--noconfirm", "--clean", "--onedir",
        "--name", "server", "--distpath", BUILD, "--workpath", BUILD / "pyinstaller",
        "--specpath", BUILD, "--add-data", f"{ROOT / 'web'}{os.pathsep}web",
        "--collect-all", "pypdfium2", "--collect-all", "pypdfium2_raw",
        "--collect-all", "mammoth",
        HERE / "server_entry.py", cwd=ROOT)


if __name__ == "__main__":
    main()
