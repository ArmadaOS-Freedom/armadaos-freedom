#!/usr/bin/python3 -B
# SPDX-License-Identifier: GPL-2.0-or-later
"""Apply the Wuji Game Mode Settings entry fade through Steam's local bridge."""
import json
import os
from pathlib import Path
import signal
import sys
import threading
import time
from urllib.parse import parse_qs, urlsplit

from websocket import WebSocketException, WebSocketTimeoutException

sys.path.insert(0, "/usr/lib/armada")
from updates import steam_bridge as bridge

STYLE = Path("/usr/share/armada/steam-settings-quick-fade.js")
STYLE_ID = "armada-wuji-steam-settings-quick-fade"
DISPOSE = f"document.getElementById({json.dumps(STYLE_ID)})?.remove(); true"
RETRY_SECONDS = 3


def select_target(pages):
    if not isinstance(pages, list):
        return None
    for page in pages:
        if not isinstance(page, dict) or page.get("type") != "page":
            continue
        ws_url = page.get("webSocketDebuggerUrl")
        url = page.get("url")
        if not bridge._valid_ws_url(ws_url) or not isinstance(url, str):
            continue
        try:
            parsed = urlsplit(url)
        except ValueError:
            continue
        params = parse_qs(parsed.query)
        # Valve's committed document inherits the local Steam origin, but
        # CEF can still advertise the original gamepad popup's about:blank.
        if (parsed.scheme == "about" and parsed.path == "blank" and not parsed.netloc
                and not parsed.fragment and params.get("browserType") == ["4"]
                and params.get("useragent") == ["Valve Steam Gamepad"]):
            return ws_url
        title = page.get("title")
        if (bridge._valid_target_url(url) and parsed.path == "/index.html"
                and params.get("IN_GAMESCOPE") == ["true"] and isinstance(title, str)
                and ("Big Picture" in title or "大屏幕" in title)):
            return ws_url
    return None


class Session:
    def __init__(self, socket):
        self.socket = socket
        self.request_id = 0
        self.document_ready = False

    def receive(self):
        message = json.loads(self.socket.recv())
        if not isinstance(message, dict):
            raise bridge.BridgeError("invalid CEF message")
        if message.get("method") == "Page.domContentEventFired":
            self.document_ready = True
        return message

    def request(self, method, **params):
        self.request_id += 1
        self.socket.send(json.dumps({"id": self.request_id, "method": method, "params": params}))
        deadline = time.monotonic() + 4
        while time.monotonic() < deadline:
            try:
                message = self.receive()
            except WebSocketTimeoutException:
                continue
            if message.get("id") != self.request_id:
                continue
            result = message.get("result")
            if "error" in message or not isinstance(result, dict) or "exceptionDetails" in result:
                raise bridge.BridgeError(f"CEF refused {method}")
            return result
        raise bridge.BridgeError(f"no CEF reply to {method}")

    def evaluate(self, expression):
        result = self.request("Runtime.evaluate", expression=expression, returnByValue=True)
        return result.get("result", {}).get("value")

    def wait_for_document(self, stop):
        # The style survives route changes within the same document. Reapply
        # after reload, without regularly evaluating code in an idle renderer.
        while not stop.is_set() and not self.document_ready:
            try:
                self.receive()
            except WebSocketTimeoutException:
                continue


RETRY_ERRORS = (OSError, ValueError, WebSocketException, bridge.BridgeError)


def watch(source, stop):
    while not stop.is_set():
        # Only use the guarded, same-user loopback endpoint. The style
        # separately verifies the document's origin and Steam window.
        try:
            bridge._verify_guard(os.geteuid())
            endpoint = select_target(bridge._http_get_discovery())
            if endpoint is None:
                stop.wait(RETRY_SECONDS)
                continue
            ws = bridge._default_ws_factory(endpoint)()
        except RETRY_ERRORS:
            stop.wait(RETRY_SECONDS)
            continue
        session = Session(ws)
        try:
            session.request("Page.enable")
            while not stop.is_set():
                session.document_ready = False
                if session.evaluate(source) is True:
                    print("Wuji Steam Settings entry transition ready", flush=True)
                session.wait_for_document(stop)
        except RETRY_ERRORS:
            stop.wait(RETRY_SECONDS)
        finally:
            if stop.is_set():
                try:
                    bridge._verify_guard(os.geteuid())
                    session.evaluate(DISPOSE)
                except RETRY_ERRORS:
                    pass
            ws.close()


def main():
    if os.geteuid() == 0:
        return 1
    source = STYLE.read_text(encoding="utf-8")
    stop = threading.Event()
    for signum in (signal.SIGTERM, signal.SIGINT):
        signal.signal(signum, lambda *_: stop.set())
    watch(source, stop)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
