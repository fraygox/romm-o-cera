#!/usr/bin/env python3
"""Takes the games sent to this box from RomM's web page while RomM-o-Cera is closed.

Started by the app when it exits and by a Batocera service at boot (Settings: Receive games
while the app is closed; rommlib.remote_service_set). One instance (flock on watch.lock). It does
no downloading itself: every REMOTE_EVERY seconds, while the app isn't open, no game is being
played and no download worker is running, it asks RomM whether it holds something for this box, and starts rb_dl.py when it
does. rb_dl.py then queues it, downloads it and tells RomM how it went, as it does for any
queue the app left behind (rommlib.remote_hook). It ends by itself once the setting is off or
the box is no longer paired."""
import os
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import rommlib  # noqa: E402

IDLE = 5                    # seconds between looks while the app is open or a worker is downloading
AFTER_ERROR = 120           # RomM couldn't be asked: not again before this


def downloading():
    with rommlib.try_lock(rommlib.DL_LOCK) as fd:
        return fd is None


def look(cfg, unsettled):
    """One look: True when rb_dl.py should run. unsettled: the app or a worker was at the queue
    since the last look, so a game it finished may still be untold. RommError: RomM couldn't be asked."""
    return rommlib.remote_waiting(rommlib.Api.from_config(cfg), cfg["device_id"], unsettled)


def work():
    """Start the download worker (it exits at once when another one, or the app, holds the
    queue). Not waited for: once its downloads are in, it waits for EmulationStation to be idle,
    and a game sent meanwhile starts another."""
    rommlib.spawn_detached("rb_dl.py", "/usr/bin/python3" if os.path.exists("/usr/bin/python3") else None)


def main(sleep=time.sleep, rounds=None):
    """rounds: stop after that many looks (tests)."""
    os.makedirs(rommlib.DATA_DIR, exist_ok=True)
    with rommlib.try_lock(rommlib.watch_lock_path()) as fd:
        if fd is None:
            return                               # one is running already
        rommlib.atomic_write_text(rommlib.watch_pid_path(), str(os.getpid()))
        rommlib.log("watch: started")
        unsettled, off = True, None
        try:
            while rounds is None or rounds > 0:
                if rounds is not None:
                    rounds -= 1
                cfg = rommlib.load_config()
                if not rommlib.remote_background(cfg):
                    rommlib.log("watch: not wanted any more (the setting is off, or the box isn't paired); ending")
                    return
                if rommlib.app_running() or downloading():
                    unsettled = True             # the app (or a worker) is at the queue: it runs the rounds
                    sleep(IDLE)
                    continue
                if rommlib.remote_playing():     # a game is being played: nothing is asked or started until it ends
                    sleep(rommlib.REMOTE_EVERY)
                    continue
                key = (cfg["url"], cfg["device_id"], cfg["token"])
                if off == key:                   # RomM turned this pairing away: nothing to ask until it changes
                    sleep(rommlib.REMOTE_EVERY)
                    continue
                try:
                    if look(cfg, unsettled):
                        work()
                    unsettled = False
                except rommlib.RommError as e:
                    if getattr(e, "status", None) in (401, 403, 404):
                        off = key
                        rommlib.log("watch: RomM doesn't take this box's pairing (%s); waiting for a new one" % e)
                    else:
                        sleep(AFTER_ERROR - rommlib.REMOTE_EVERY)
                sleep(rommlib.REMOTE_EVERY)
        finally:
            try:
                os.remove(rommlib.watch_pid_path())
            except OSError:
                pass


if __name__ == "__main__":
    main()
