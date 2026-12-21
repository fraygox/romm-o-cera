"""Hearing from RomM the moment a game is sent to this box (or cancelled), without waiting for
the next claim (romm/remote.py asks every REMOTE_EVERY seconds).

RomM 5.4+ has a Socket.IO namespace for devices, /devices at /ws/socket.io, open to a device's own
token. It sends "install:queued" and "install:cancelled"; what was sent is still fetched by a
claim. The box holds one long request open to RomM (Engine.IO 4's polling transport: plain HTTP,
to the address and with the token of everything else), and RomM answers it when there's news or
every 25 seconds. Nothing connects to the box."""
import json
import threading
import time
import uuid

import requests

from . import core as _core

PUSH_PATH = "/ws/socket.io/"
PUSH_NAMESPACE = "/devices"
PUSH_EVENTS = ("install:queued", "install:cancelled")
PUSH_RETRY = (5, 15, 60, 300)        # seconds before connecting again, after each failure in a row
PUSH_REFUSED = "refused"             # RomM turned the box away: not its device's token, or installs are off there


def push_packets(body):
    """The Engine.IO packets of one polling answer."""
    return [p for p in (body or "").split("\x1e") if p]


def push_read(packet, namespace=PUSH_NAMESPACE):
    """What one packet says: ("ping",), ("close",), ("connected",), ("refused", why),
    ("event", name, data) or None for the ones that don't matter here."""
    if packet == "2":
        return ("ping",)
    if packet == "1":
        return ("close",)
    if not packet.startswith("4"):
        return None
    kind, rest = packet[1:2], packet[2:]
    if rest.startswith(namespace + ","):
        rest = rest[len(namespace) + 1:]
    elif rest == namespace:
        rest = ""
    elif rest.startswith("/"):
        return None                                 # another namespace's
    try:
        data = json.loads(rest) if rest else None
    except ValueError:
        return None
    if kind == "0":
        return ("connected",)
    if kind == "1":
        return ("close",)
    if kind == "4":
        return ("refused", (data.get("message") if isinstance(data, dict) else None) or "refused")
    if kind == "2" and isinstance(data, list) and data and isinstance(data[0], str):
        return ("event", data[0], data[1] if len(data) > 1 else None)
    return None


class Push:
    """One listener: on_event(name, data) for each of PUSH_EVENTS, from its own thread.
    state: "" (not connected), "on", or PUSH_REFUSED (it has stopped for good)."""

    def __init__(self, api, token, on_event, sleep=None):
        self.api, self.token, self.on_event = api, token, on_event
        # Its own connection, with the API's token and certificate rules: a request held open for
        # 25 seconds at a time, or one a proxy never answers, mustn't count as RomM being busy
        # for the downloads and covers that share the API's session (net.py's gate).
        self.s = requests.Session()
        self.s.verify = api.s.verify
        self.s.headers.update(api.s.headers)
        self.state = ""
        self._stop = threading.Event()
        self._sleep = sleep or self._stop.wait
        self.thread = threading.Thread(target=self._run, name="push", daemon=True)

    def start(self):
        self.thread.start()
        return self

    def stop(self):
        """No more events; its thread ends when the request it's waiting on is answered (25 seconds
        at most with RomM's settings)."""
        self._stop.set()

    @property
    def stopped(self):
        return self._stop.is_set()

    def _url(self, sid=None):
        q = "?EIO=4&transport=polling&t=" + uuid.uuid4().hex[:8]
        return self.api.base + PUSH_PATH + q + ("&sid=" + sid if sid else "")

    def _get(self, sid, timeout):
        r = self.s.get(self._url(sid), timeout=timeout)
        try:
            if r.status_code != 200:
                raise _core.RommError("HTTP %d" % r.status_code)
            return r.text
        finally:
            r.close()

    def _post(self, sid, body):
        r = self.s.post(self._url(sid), data=body.encode(), timeout=20,
                            headers={"Content-Type": "text/plain;charset=UTF-8"})
        try:
            if r.status_code != 200:
                raise _core.RommError("HTTP %d" % r.status_code)
        finally:
            r.close()

    def _session(self):
        """One connection, until it ends: returns PUSH_REFUSED, or raises."""
        opened = self._get(None, 20)
        if not opened.startswith("0"):
            raise _core.RommError("not a Socket.IO server")
        try:
            hello = json.loads(push_packets(opened)[0][1:])
            sid = hello["sid"]
            wait = (hello.get("pingInterval", 25000) + hello.get("pingTimeout", 20000)) / 1000.0 + 5
        except (ValueError, KeyError, IndexError, TypeError):
            raise _core.RommError("not a Socket.IO server") from None
        self._post(sid, "40%s,%s" % (PUSH_NAMESPACE, json.dumps({"token": self.token})))
        while not self._stop.is_set():
            for packet in push_packets(self._get(sid, wait)):
                got = push_read(packet)
                if got is None:
                    continue
                if got[0] == "ping":
                    self._post(sid, "3")
                elif got[0] == "connected" and not self._stop.is_set():
                    self.state = "on"
                    self.on_event("connected", None)       # what was sent while away: claim now
                elif got[0] == "refused":
                    return PUSH_REFUSED
                elif got[0] == "close":
                    raise _core.RommError("closed by RomM")
                elif len(got) > 2 and got[1] in PUSH_EVENTS and not self._stop.is_set():
                    self.on_event(got[1], got[2])
        return None

    def _run(self):
        fails = 0
        while not self._stop.is_set():
            began = time.monotonic()
            try:
                if self._session() == PUSH_REFUSED:
                    self.state = PUSH_REFUSED
                    _core.log("push: RomM refused this box's token (not a device's, or installs are off there)")
                    return
            except (requests.RequestException, _core.RommError, OSError, ValueError) as e:
                if self._stop.is_set():
                    break
                if self.state == "on" or not fails:
                    _core.log("push: %s" % str(e)[:200])
            was_on, self.state = self.state == "on", ""
            fails = 0 if was_on and time.monotonic() - began > 60 else fails + 1
            # (a listening that had held: the first wait again, not the last one)
            self._sleep(PUSH_RETRY[max(0, min(fails, len(PUSH_RETRY)) - 1)])
        self.state = ""
        self.s.close()
