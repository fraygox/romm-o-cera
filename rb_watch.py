#!/usr/bin/env python3
"""Takes the games sent to this box from RomM's web page while RomM-o-Cera is closed.

Started by the app when it exits and by a Batocera service at boot (Settings: Receive games
while the app is closed; rommlib.remote_service_set). One instance (flock on watch.lock). It does
no downloading itself: when RomM says a game was sent (one connection held open to it, as the app
holds: Ear) and every REMOTE_EVERY seconds, while the app isn't open, no game is being
played and no download worker is running, it asks RomM whether it holds something for this box, and starts rb_dl.py when it
does. rb_dl.py then queues it, downloads it and tells RomM how it went, as it does for any
queue the app left behind (rommlib.remote_hook). While nothing is played it also tells RomM what
was played on the box since the last look (Tell RomM what I play: Plays). It ends by itself once
the setting is off or the box is no longer paired."""
import os
import sys
import threading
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
    api = rommlib.Api.from_config(cfg)
    return rommlib.remote_waiting(api, cfg["device_id"], unsettled, tell) or kept(api)


KEPT = {"at": 0.0}


def kept(api, now=None):
    """Every TRACK_EVERY seconds: a game was added in RomM to a collection kept on this box
    (rommlib.kept_waiting; the worker's round queues it). Between two looks, and when RomM
    can't say: False."""
    now = time.monotonic() if now is None else now
    if now < KEPT["at"]:
        return False
    KEPT["at"] = now + rommlib.TRACK_EVERY
    try:
        return rommlib.kept_waiting(api)
    except rommlib.RommError as e:
        rommlib.log("watch: kept collections: %s" % e)
        return False


class Ear:
    """The connection to RomM that says at once when a game is sent to this box (rommlib.Push, the
    app's own listener; Settings: Hear from RomM at once). Held only while this process is the one
    looking: not while the app is open (it has its own), a worker downloads or a game is played.
    heard is set when RomM says a game was sent or cancelled; the looks every REMOTE_EVERY go on
    either way, so a connection that can't be kept costs nothing but the wait."""

    def __init__(self):
        self.heard, self.key, self.push = threading.Event(), None, None

    def listen(self, cfg, key):
        want = bool(cfg.get("remote_push", rommlib.DEFAULT_CONFIG["remote_push"]))
        if self.push is not None and (not want or key != self.key):
            self.close()
        if want and self.push is None:
            def on(name, data):
                if name in rommlib.PUSH_EVENTS:      # (not its "connected": a look follows every start anyway)
                    self.heard.set()
            self.key = key
            self.push = rommlib.Push(rommlib.Api.from_config(cfg), rommlib.config_value(cfg, "token"), on).start()

    def close(self):
        if self.push is not None:
            self.push.stop()
        self.push = None

    def wait(self, seconds):
        """Sleep that long, or until RomM says a game was sent."""
        self.heard.wait(seconds)
        self.heard.clear()


class Plays:
    """Tells RomM what was played on the box (rommlib.play_sync_round), off this loop's thread:
    only when a gamelist changed since the last look that got through (a few stat calls to know)
    and not more often than every PLAY_SYNC_GAP seconds, so waiting costs next to nothing.
    The saves made on the box go to RomM the same way (rommlib.backup_round), after the plays:
    RomM takes no play from before a save it was sent. Then the screenshots taken meanwhile
    (rommlib.shots_round). threaded=False: in the caller's thread (tests)."""

    def __init__(self, threaded=True):
        self.threaded, self.sig, self.at, self.thread = threaded, None, 0.0, None

    def maybe(self, cfg):
        if self.thread is not None and self.thread.is_alive():
            return
        now = time.monotonic()
        if now < self.at:
            return
        plays, saves, shots = (cfg.get(k, rommlib.DEFAULT_CONFIG[k]) for k in ("play_sync", "backup_saves", "send_screenshots"))
        if not plays and not saves and not shots:
            if self.sig is not False:
                rommlib.play_forget()
                rommlib.backup_forget()
                rommlib.shots_forget()
                self.sig = False
            return
        sig = (plays, saves, shots, rommlib.gamelists_signature())      # (a setting switched is a look too)
        if sig == self.sig:
            return
        self.at = now + rommlib.PLAY_SYNC_GAP

        def run():
            try:
                api, lib, said = rommlib.Api.from_config(cfg), rommlib.Library(), set()
                for on, look, forget in ((plays, rommlib.play_sync_round, rommlib.play_forget),
                                         (saves, rommlib.backup_round, rommlib.backup_forget),
                                         (shots, rommlib.shots_round, rommlib.shots_forget)):
                    if on:
                        said.add(look(cfg, api, lib)[0])
                    else:
                        forget()
            except Exception as e:           # (never the end of the helper)
                rommlib.log("watch: plays: %r" % e)
                return
            if not said & {"playing", "busy", "down"}:
                self.sig = sig               # else looked at again after the gap
        if self.threaded:
            self.thread = threading.Thread(target=run, daemon=True)
            self.thread.start()
        else:
            run()


def work():
    """Start the download worker (it exits at once when another one, or the app, holds the
    queue). Not waited for: once its downloads are in, it waits for EmulationStation to be idle,
    and a game sent meanwhile starts another."""
    os.environ[FROM_WATCH] = "1"
    rommlib.spawn_detached("rb_dl.py", "/usr/bin/python3" if os.path.exists("/usr/bin/python3") else None)


def main(sleep=None, rounds=None, plays=None):
    """rounds: stop after that many looks (tests). sleep: the wait between looks (tests); by
    default one that RomM's word of a game sent cuts short. plays: a Plays (tests)."""
    ear, plays = Ear(), plays or Plays()
    sleep = sleep or ear.wait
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
                    ear.close()
                    sleep(IDLE)
                    continue
                if rommlib.remote_playing():     # a game is being played: nothing is asked or started until it ends
                    ear.close()
                    sleep(rommlib.REMOTE_EVERY)
                    continue
                plays.maybe(cfg)                 # (nothing is played: ES has written the last game's time)
                key = (cfg["url"], cfg["device_id"], cfg["token"])
                if off and off[0] == key and time.monotonic() < off[1]:
                    ear.close()
                    sleep(rommlib.REMOTE_EVERY)  # RomM turned this pairing away: not asked again for a while
                    continue
                ear.listen(cfg, key)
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
            ear.close()
            try:
                os.remove(rommlib.watch_pid_path())
            except OSError:
                pass


if __name__ == "__main__":
    main()
