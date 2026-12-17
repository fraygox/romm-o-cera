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
AFTER_REFUSAL = 3600        # RomM turned this box's pairing away (or a proxy answered for it): asked again after this
SLOWEST = 3600              # a worker that keeps ending with the game still unqueued is started less and less often
FROM_WATCH = "ROMM_DL_FROM_WATCH"   # set for the worker started here: it leaves if the app opened meanwhile


def downloading():
    with rommlib.try_lock(rommlib.DL_LOCK) as fd:
        return fd is None


def look(cfg, unsettled, tell=False):
    """One look: True when rb_dl.py should run. unsettled: the app or a worker was at the queue
    since the last look, so a game it finished may still be untold. tell: say to RomM first that
    this box takes installs (a box paired but never opened since isn't offered in RomM without).
    RommError: RomM couldn't be asked."""
    return rommlib.remote_waiting(rommlib.Api.from_config(cfg), cfg["device_id"], unsettled, tell)


def work():
    """Start the download worker (it exits at once when another one, or the app, holds the
    queue). Not waited for: once its downloads are in, it waits for EmulationStation to be idle,
    and a game sent meanwhile starts another."""
    os.environ[FROM_WATCH] = "1"
    rommlib.spawn_detached("rb_dl.py", "/usr/bin/python3" if os.path.exists("/usr/bin/python3") else None)


def main(sleep=time.sleep, rounds=None):
    """rounds: stop after that many looks (tests)."""
    os.makedirs(rommlib.DATA_DIR, exist_ok=True)
    with rommlib.try_lock(rommlib.watch_lock_path()) as fd:
        if fd is None:
            return                               # one is running already
        try:
            rommlib.atomic_write_text(rommlib.watch_pid_path(), str(os.getpid()))
        except OSError:
            pass                                 # a full disk: it only names this process to who looks
        rommlib.log("watch: started")
        unsettled, off, streak, told = True, None, 0, None
        try:
            while rounds is None or rounds > 0:
                if rounds is not None:
                    rounds -= 1
                cfg = rommlib.load_config()
                if not rommlib.remote_background(cfg):
                    rommlib.log("watch: not wanted any more (a setting is off, or the box isn't paired); ending")
                    return
                if rommlib.app_running() or downloading():
                    unsettled = True             # the app (or a worker) is at the queue: it runs the rounds
                    sleep(IDLE)
                    continue
                if rommlib.remote_playing():     # a game is being played: nothing is asked or started until it ends
                    sleep(rommlib.REMOTE_EVERY)
                    continue
                key = (cfg["url"], cfg["device_id"], cfg["token"])
                if off and off[0] == key and time.monotonic() < off[1]:
                    sleep(rommlib.REMOTE_EVERY)  # RomM turned this pairing away: not asked again for a while
                    continue
                wait = rommlib.REMOTE_EVERY
                try:
                    waiting = look(cfg, unsettled, tell=told != key)
                    told = key
                    if waiting:
                        work()
                        # a game RomM keeps holding that a worker can't queue (RomM failing on it, a
                        # full disk) would start one every round for days: each start waits longer
                        streak += 1
                        wait = min(SLOWEST, rommlib.REMOTE_EVERY * 2 ** (streak - 1))
                    else:
                        streak = 0
                    unsettled, off = False, None
                except rommlib.RommError as e:
                    if getattr(e, "status", None) in (401, 403, 404):
                        off = (key, time.monotonic() + AFTER_REFUSAL)
                        rommlib.log("watch: RomM doesn't take this box's pairing (%s); asking again in an hour" % e)
                    else:
                        wait = AFTER_ERROR
                except OSError as e:
                    rommlib.log("watch: %r" % e)
                    wait = AFTER_ERROR
                sleep(wait)
        finally:
            try:
                os.remove(rommlib.watch_pid_path())
            except OSError:
                pass


if __name__ == "__main__":
    main()
