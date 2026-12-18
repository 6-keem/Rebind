"""A minimal Chrome DevTools Protocol client: just what typesetting needs from an installed Chromium."""
from __future__ import annotations

import base64
import json
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path

from websockets.exceptions import ConnectionClosed
from websockets.sync.client import connect

# what Playwright passed to a headless Chrome, less what only matters for testing
ARGS = [
    "--headless", "--hide-scrollbars", "--mute-audio", "--force-color-profile=srgb",
    "--no-first-run", "--no-default-browser-check", "--disable-default-apps", "--disable-extensions",
    "--disable-sync", "--disable-background-networking", "--disable-component-update", "--disable-breakpad",
    "--disable-background-timer-throttling", "--disable-backgrounding-occluded-windows",
    "--disable-renderer-backgrounding", "--password-store=basic", "--use-mock-keychain",
    "--remote-debugging-port=0",
]

# Chrome's default fonts for an English UI (the table Playwright sets too), so that a glyph missing from the
# book's fonts falls back the same way whatever language the user's browser is set to
FONT_FAMILIES = {
    "darwin": {
        "fontFamilies": {"standard": "Times", "fixed": "Courier", "serif": "Times", "sansSerif": "Helvetica",
                         "cursive": "Apple Chancery", "fantasy": "Papyrus"},
        "forScripts": [
            {"script": "jpan", "fontFamilies": {"standard": "Hiragino Kaku Gothic ProN", "fixed": "Osaka-Mono",
                                                "serif": "Hiragino Mincho ProN", "sansSerif": "Hiragino Kaku Gothic ProN"}},
            {"script": "hang", "fontFamilies": {"standard": "Apple SD Gothic Neo", "serif": "AppleMyungjo",
                                                "sansSerif": "Apple SD Gothic Neo"}},
            {"script": "hans", "fontFamilies": {"standard": ",PingFang SC,STHeiti", "serif": "Songti SC",
                                                "sansSerif": ",PingFang SC,STHeiti", "cursive": "Kaiti SC"}},
            {"script": "hant", "fontFamilies": {"standard": ",PingFang TC,Heiti TC", "serif": "Songti TC",
                                                "sansSerif": ",PingFang TC,Heiti TC", "cursive": "Kaiti TC"}},
        ],
    },
    "win32": {
        "fontFamilies": {"standard": "Times New Roman", "fixed": "Consolas", "serif": "Times New Roman",
                         "sansSerif": "Arial", "cursive": "Comic Sans MS", "fantasy": "Impact"},
        "forScripts": [
            {"script": "cyrl", "fontFamilies": {"standard": "Times New Roman", "fixed": "Courier New",
                                                "serif": "Times New Roman", "sansSerif": "Arial"}},
            {"script": "arab", "fontFamilies": {"fixed": "Courier New", "sansSerif": "Segoe UI"}},
            {"script": "grek", "fontFamilies": {"standard": "Times New Roman", "fixed": "Courier New",
                                                "serif": "Times New Roman", "sansSerif": "Arial"}},
            {"script": "jpan", "fontFamilies": {"standard": ",Meiryo,Yu Gothic", "fixed": "MS Gothic",
                                                "serif": ",Yu Mincho,MS PMincho", "sansSerif": ",Meiryo,Yu Gothic"}},
            {"script": "hang", "fontFamilies": {"standard": "Malgun Gothic", "fixed": "Gulimche", "serif": "Batang",
                                                "sansSerif": "Malgun Gothic", "cursive": "Gungsuh"}},
            {"script": "hans", "fontFamilies": {"standard": "Microsoft YaHei", "fixed": "NSimsun", "serif": "Simsun",
                                                "sansSerif": "Microsoft YaHei", "cursive": "KaiTi"}},
            {"script": "hant", "fontFamilies": {"standard": "Microsoft JhengHei", "fixed": "MingLiU", "serif": "PMingLiU",
                                                "sansSerif": "Microsoft JhengHei", "cursive": "DFKai-SB"}},
        ],
    },
    "linux": {
        "fontFamilies": {"standard": "Times New Roman", "fixed": "Monospace", "serif": "Times New Roman",
                         "sansSerif": "Arial", "cursive": "Comic Sans MS", "fantasy": "Impact"},
    },
}


class Error(RuntimeError):
    """A command failed (the message is the browser's)."""


class Closed(Error):
    """The browser or the page is gone: it crashed or was killed."""


class Timeout(Error):
    pass


class Browser:
    """A headless browser with one page. Use as a context manager."""

    def __init__(self, exe: str, width: int = 1400, height: int = 1000):
        self.profile = Path(tempfile.mkdtemp(prefix="rebind-chrome-"))
        self.proc = subprocess.Popen([exe, *ARGS, f"--user-data-dir={self.profile}", "about:blank"],
                                     stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        try:
            self.ws = connect(self._endpoint(), max_size=None, open_timeout=30, ping_interval=None, proxy=None)
            self.next_id = 0
            self.events: list[dict] = []
            self.errors: list[str] = []  # uncaught exceptions on the page
            target = self.send("Target.createTarget", {"url": "about:blank"})["targetId"]
            self.session = self.send("Target.attachToTarget", {"targetId": target, "flatten": True})["sessionId"]
            for domain in ("Page", "Runtime", "Network", "Inspector"):
                self.send(f"{domain}.enable", page=True)
            self.send("Page.setFontFamilies", FONT_FAMILIES.get(sys.platform, FONT_FAMILIES["linux"]), page=True)
            self.send("Emulation.setDeviceMetricsOverride",
                      {"width": width, "height": height, "deviceScaleFactor": 1, "mobile": False}, page=True)
        except BaseException:
            self.close()
            raise

    def _endpoint(self) -> str:
        """The browser's WebSocket URL, from the file it writes once it listens."""
        port_file = self.profile / "DevToolsActivePort"
        deadline = time.time() + 30
        while time.time() < deadline:
            if self.proc.poll() is not None:
                raise Closed(f"the browser exited on start (code {self.proc.returncode})")
            try:
                port, path = port_file.read_text().split("\n")[:2]
                if port and path:
                    return f"ws://127.0.0.1:{port}{path}"
            except (OSError, ValueError):
                pass
            time.sleep(0.05)
        raise Timeout("the browser did not start")

    def send(self, method: str, params: dict | None = None, page: bool = False, timeout: float = 60) -> dict:
        self.next_id += 1
        msg = {"id": self.next_id, "method": method, "params": params or {}}
        if page:
            msg["sessionId"] = self.session
        try:
            self.ws.send(json.dumps(msg))
        except ConnectionClosed as e:
            raise Closed("the browser closed") from e
        return self._wait(lambda m: m.get("id") == self.next_id, timeout)

    def _wait(self, done, timeout: float) -> dict:
        """Read messages until done(message); keep events, fail on a crash."""
        deadline = time.monotonic() + timeout
        while True:
            left = deadline - time.monotonic()
            if left <= 0:
                raise Timeout("timed out")
            try:
                m = json.loads(self.ws.recv(timeout=left))
            except TimeoutError:
                raise Timeout("timed out") from None
            except ConnectionClosed as e:
                raise Closed("the browser closed") from e
            method = m.get("method")
            if method in ("Inspector.targetCrashed", "Target.detachedFromTarget"):
                raise Closed("the page crashed")
            if method == "Runtime.exceptionThrown":
                d = m["params"]["exceptionDetails"]
                self.errors.append((d.get("exception") or {}).get("description") or d.get("text", ""))
            if done(m):
                if "error" in m:
                    raise Error(m["error"].get("message", str(m["error"])))
                return m.get("result", m.get("params", {}))
            if method:
                self.events.append(m)

    def goto(self, url: str, timeout: float = 60) -> int:
        """Load url and wait for its load event; returns the HTTP status (0 if it failed to load)."""
        self.events.clear()
        nav = self.send("Page.navigate", {"url": url}, page=True, timeout=timeout)
        if nav.get("errorText"):
            return 0
        loader = nav.get("loaderId")
        status = next((e["params"]["response"]["status"] for e in self.events
                       if e["method"] == "Network.responseReceived" and e["params"].get("loaderId") == loader
                       and e["params"].get("type") == "Document"), None)
        if not any(e["method"] == "Page.loadEventFired" for e in self.events):
            self._wait(lambda m: m.get("method") == "Page.loadEventFired", timeout)
        if status is None:
            status = next((e["params"]["response"]["status"] for e in self.events
                           if e["method"] == "Network.responseReceived" and e["params"].get("loaderId") == loader
                           and e["params"].get("type") == "Document"), 0)
        return status

    def evaluate(self, expression: str, timeout: float = 60):
        """The value of a JavaScript expression (a promise is awaited)."""
        r = self.send("Runtime.evaluate", {"expression": expression, "returnByValue": True, "awaitPromise": True},
                      page=True, timeout=timeout)
        if "exceptionDetails" in r:
            d = r["exceptionDetails"]
            raise Error((d.get("exception") or {}).get("description") or d.get("text", "evaluation failed"))
        return r["result"].get("value")

    def pdf(self, path: Path, timeout: float = 300):
        """Print the page to path, at its CSS page size with backgrounds (Playwright's page.pdf options)."""
        r = self.send("Page.printToPDF", {
            "transferMode": "ReturnAsStream", "printBackground": True, "preferCSSPageSize": True,
            "landscape": False, "displayHeaderFooter": False, "scale": 1, "paperWidth": 8.5, "paperHeight": 11,
            "marginTop": 0, "marginBottom": 0, "marginLeft": 0, "marginRight": 0, "pageRanges": "",
            "generateTaggedPDF": False, "generateDocumentOutline": False,
        }, page=True, timeout=timeout)
        with open(path, "wb") as f:
            while True:
                chunk = self.send("IO.read", {"handle": r["stream"], "size": 4 << 20}, page=True)
                f.write(base64.b64decode(chunk["data"]) if chunk.get("base64Encoded") else chunk["data"].encode())
                if chunk.get("eof"):
                    break
        self.send("IO.close", {"handle": r["stream"]}, page=True)

    def close(self):
        ws = getattr(self, "ws", None)
        if ws is not None:
            try:
                self.ws.send(json.dumps({"id": 0, "method": "Browser.close"}))
            except Exception:
                pass
            ws.close()
        try:
            self.proc.wait(5)
        except subprocess.TimeoutExpired:
            self.proc.kill()
            self.proc.wait()
        for _ in range(20):  # the browser's helper processes can still be writing to it as they exit
            shutil.rmtree(self.profile, ignore_errors=True)
            if not self.profile.exists():
                break
            time.sleep(0.1)

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.close()
