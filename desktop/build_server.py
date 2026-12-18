"""Build the bundled server for the desktop app (run on each target OS).

Outputs desktop/build/server/ (the frozen Python server). Typesetting uses a
Chromium-based browser already installed on the machine (see layout.installed_chromium).
"""
import os
import shutil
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
        "--collect-all", "playwright", "--collect-all", "pypdfium2", "--collect-all", "pypdfium2_raw",
        "--collect-binaries", "pymupdf", "--collect-submodules", "pymupdf", "--collect-all", "mammoth",
        # PyMuPDF's optional layout analysis (an ONNX model, ~125 MB) is not used here
        "--exclude-module", "pymupdf.layout", "--exclude-module", "onnxruntime",
        HERE / "server_entry.py", cwd=ROOT)
    # data files of the excluded layout module, and C headers/libs for building against MuPDF
    for d in ("layout", "mupdf-devel"):
        shutil.rmtree(BUILD / "server" / "_internal" / "pymupdf" / d, ignore_errors=True)


if __name__ == "__main__":
    main()
