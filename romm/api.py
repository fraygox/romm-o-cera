"""The RomM API client, and pairing a box with a code."""
import hashlib
import json
import os
import queue
import random
import re
import threading
import time
import urllib.parse
from concurrent.futures import Future

import requests

from . import (core as _core, config as _config, covers as _covers, library as _library, net as _net, mine as _mine,
               i18n as _i18n)

NOT_ROMM = _i18n.N_("Not a RomM API response — check the URL (auth proxy in front?)")    # raised as trv(NOT_ROMM)
# what Api.down says (English: shown through trv())
OFFLINE = _i18n.N_("Offline")
TOKEN_REJECTED = _i18n.N_("Token rejected")


_JSON_WS = re.compile(r"[ \t\n\r]*").match
_DECODER = json.JSONDecoder()
BIG_ANSWER = 200_000        # bytes of JSON from which it's read a record at a time (parsed)


def parsed(r):
    """r.json(). A page of games is megabytes, and Python's parser lets no other thread run until it's
    through it: the screen stood still for each page of a long listing on a small box. So a big answer is
    read a record at a time, with the others running in between."""
    if len(getattr(r, "content", None) or b"") < BIG_ANSWER:
        return r.json()
    try:
        return _by_record(r.content.decode("utf-8"))
    except (ValueError, IndexError):            # (not JSON, or not as it's read here: as requests reads it, or refuses it)
        return r.json()


def _shared_names(o, names):
    """o with its keys the very strings in names: the parser shares them within one call only, and a page's
    records, each read by its own, would hold every key once a record (three times the memory)."""
    return {names.setdefault(k, k): _shared_names(v, names) if type(v) is dict else v for k, v in o.items()}


def _by_record(s):
    """json.loads(s) for a list, or an object of which some values are lists, each of their items on its own."""
    names = {}

    def listed(i):
        out, i = [], _JSON_WS(s, i + 1).end()
        while s[i] != "]":
            v, i = _DECODER.raw_decode(s, i)
            out.append(_shared_names(v, names) if type(v) is dict else v)
            i = _JSON_WS(s, i).end()
            if s[i] == ",":
                i = _JSON_WS(s, i + 1).end()
                if s[i] == "]":
                    raise ValueError("a comma before ]")
            elif s[i] != "]":
                raise ValueError("no comma")
        return out, i + 1

    i = _JSON_WS(s, 0).end()
    if s[i] == "[":
        out, i = listed(i)
    elif s[i] == "{":
        out, i = {}, _JSON_WS(s, i + 1).end()
        while s[i] != "}":
            k, i = _DECODER.raw_decode(s, i)
            i = _JSON_WS(s, i).end()
            if not isinstance(k, str) or s[i] != ":":
                raise ValueError("no key")
            i = _JSON_WS(s, i + 1).end()
            out[k], i = listed(i) if s[i] == "[" else _DECODER.raw_decode(s, i)
            i = _JSON_WS(s, i).end()
            if s[i] == ",":
                i = _JSON_WS(s, i + 1).end()
                if s[i] == "}":
                    raise ValueError("a comma before }")
            elif s[i] != "}":
                raise ValueError("no comma")
        i += 1
    else:
        raise ValueError("no list or object")
    if _JSON_WS(s, i).end() != len(s):
        raise ValueError("more after it")
    return out


def _moved_to(base, r):
    """scheme://host[:port] of where redirects took a request, when that isn't the
    server it was sent to (requests drops the token on the way there); else None."""
    if not r.history:
        return None
    was, now = urllib.parse.urlsplit(base), urllib.parse.urlsplit(r.url)
    if (was.scheme, was.netloc) == (now.scheme, now.netloc) or not now.netloc:
        return None
    return "%s://%s" % (now.scheme, now.hostname if ":" not in (now.hostname or "") else "[%s]" % now.hostname) \
        + (":%d" % now.port if now.port else "")


def _unreachable(e):
    """The RommError for a request that never got to RomM (e: requests' exception)."""
    err = _core.RommError(_i18n.tr("Can't reach RomM (%s)") % e.__class__.__name__)
    err.unreachable = True
    return err


def _http_error(msg, status, cls=_core.RommError):
    """A RommError for RomM's answer with this HTTP status (msg: the sentence, already
    translated); logic reads .status, never the text."""
    err = cls(msg)
    err.status = status
    return err


class Api:
    def __init__(self, url, token, verify_tls=True):
        self.base = (url or "").strip().rstrip("/")
        # how its last answer went wrong (OFFLINE, TOKEN_REJECTED: English, shown through trv()), None after a good one
        self.down = None
        # covers, parallel lookups and downloads share the session: keep enough
        # connections open that none is thrown away and set up again (requests
        # keeps 10), and back off together when RomM is busy (see net.py)
        self.s = _net.http_session(HTTP_POOL)
        self.s.verify = _config.norm_verify(verify_tls)
        self.s.headers.update({"Authorization": "Bearer " + (token or "").strip(),
                               "User-Agent": _core.UA})

    @classmethod
    def from_config(cls, cfg):
        return cls(_config.config_value(cfg, "url"), _config.config_value(cfg, "token"), _config.config_value(cfg, "verify_tls"))

    def get(self, path, params=None, timeout=20, scope=None):
        """scope: the token scope this path needs beyond the ones every token of the app
        has; a 403 then says the token isn't allowed it (ScopeMissing), not that it's bad."""
        if not self.base:
            raise _core.RommError(_i18n.tr("No RomM server set — open Settings"))
        if _config.url_has_userinfo(self.base):
            raise _core.RommError(_i18n.tr("Remove user:password@ from the server URL — the token is the login"))
        try:
            r = self.s.get(self.base + path, params=params, timeout=timeout)
        except requests.exceptions.SSLError as e:
            raise _core.TlsRejected(_i18n.tr("TLS certificate rejected — set verify_tls in Settings"), _core.tls_why(e)) from None
        except requests.RequestException as e:
            self.down = OFFLINE
            raise _unreachable(e) from None
        except Exception as e:      # e.g. ValueError from a bad header: its text can hold the token
            ca = self.s.verify
            if isinstance(e, OSError) and isinstance(ca, str) and not os.path.exists(ca):
                raise _core.RommError(_i18n.tr("The CA bundle isn't there: %s") % ca) from None
            raise _core.RommError(_i18n.tr("Request failed (%s)") % e.__class__.__name__) from None
        if r.status_code == 403 and scope:
            raise ScopeMissing(_i18n.tr("This token can't read %(what)s (it needs %(scope)s): pair again, or make a token that may")
                               % {"what": _i18n.trv(SCOPE_WHAT.get(scope, scope)), "scope": scope})
        if r.status_code in (401, 403):
            moved = _moved_to(self.base, r)
            if moved:               # requests drops the token when a redirect changes the host or port
                raise _core.RommError(_i18n.tr("RomM has moved to %s: use that as the server address") % moved)
            self.down = TOKEN_REJECTED
            raise _http_error(_i18n.tr("RomM rejected the token (HTTP %d)") % r.status_code, r.status_code, _core.AuthRejected)
        if r.status_code != 200:
            raise _http_error(_i18n.tr("RomM error HTTP %(status)d on %(path)s") % {"status": r.status_code, "path": path}, r.status_code)
        self.down = None
        try:
            return parsed(r)
        except ValueError:
            raise _core.RommError(_i18n.trv(NOT_ROMM))

    def send(self, method, path, body=None, timeout=20, params=None, files=None):
        """A call that changes something at RomM (the app's few: its own device record, the
        outcome of an install asked for from RomM, what was played on the box and when, a save made
        on it: files, as requests takes them): its JSON answer, None for an empty one. A
        RommError carries RomM's status in .status (404: no such thing for this token; 403: this
        token may not; 409: it's no longer in the state the call needs)."""
        if not self.base:
            raise _core.RommError(_i18n.tr("No RomM server set — open Settings"))
        try:
            r = self.s.request(method, self.base + path, json=body, params=params, files=files, timeout=timeout,
                               allow_redirects=False)
        except requests.exceptions.SSLError as e:
            raise _core.TlsRejected(_i18n.tr("TLS certificate rejected — set verify_tls in Settings"), _core.tls_why(e)) from None
        except requests.RequestException as e:
            raise _unreachable(e) from None
        except Exception as e:      # (as get: its text can hold the token)
            raise _core.RommError(_i18n.tr("Request failed (%s)") % e.__class__.__name__) from None
        st = r.status_code
        if st not in (200, 201, 204):
            _net.discard(r)
            if st == 401:                   # (a device deleted in RomM takes its token with it)
                self.down = TOKEN_REJECTED
            e = _core.AuthRejected(_i18n.tr("RomM rejected the token (HTTP %d)") % st) if st == 401 else \
                _core.RommError(_i18n.tr("RomM error HTTP %(status)d on %(path)s") % {"status": st, "path": path})
            e.status = st
            raise e
        try:
            return r.json() if r.content else None
        except ValueError:
            raise _core.RommError(_i18n.trv(NOT_ROMM)) from None

    # ---- this box as one of your RomM devices (RomM 5.4+): games sent to it from RomM's web page
    def device_update(self, device_id, **fields):
        """Set fields of the box's own device record (capabilities, client_version, hostname)."""
        return self.send("PUT", "/api/devices/%s" % urllib.parse.quote(device_id, safe=""), fields)

    def installs_claim(self, device_id):
        """Take every install waiting for this box, and get all it holds taken, oldest first:
        [{"id", "rom_id", "file_ids", "status": "taken", ...}]. Only the box's own token may."""
        got = self.send("POST", "/api/devices/%s/installs/claim" % urllib.parse.quote(device_id, safe=""))
        return [x for x in got if isinstance(x, dict) and isinstance(x.get("id"), str)
                and isinstance(x.get("rom_id"), int)] if isinstance(got, list) else []

    def install_report(self, device_id, request_id, status, reason=None):
        """End an install this box took: status "done", "already_installed" or "failed" (reason:
        why, RomM shows it). False when RomM no longer has the request (cancelled or ended)."""
        try:
            self.send("PUT", "/api/devices/%s/installs/%s" % (urllib.parse.quote(device_id, safe=""),
                                                              urllib.parse.quote(request_id, safe="")),
                      {"status": status, "reason": (reason or None) and str(reason)[:500]})
        except _core.RommError as e:
            if getattr(e, "status", None) in (404, 409):
                return False
            raise
        return True

    # ---- what was played on this box (RomM 5.5+; the token needs roms.user.write): romm/plays.py
    def play_sessions_send(self, device_id, sessions):
        """Record play sessions at RomM ([{"rom_id", "start_time", "end_time", "duration_ms"}], at
        most PLAY_BATCH): RomM's answer per session, in order, as {index: "created" | "duplicate" |
        "error"}. RommError .status 403: the token may not; 404 or 405: this RomM keeps no play
        sessions (older than 5.5), or the token is another device's."""
        got = self.send("POST", "/api/play-sessions", {"device_id": device_id or None, "sessions": sessions})
        res = got.get("results") if isinstance(got, dict) else None
        return {r["index"]: r.get("status") for r in res or []
                if isinstance(r, dict) and isinstance(r.get("index"), int)}

    def platforms(self):
        plats = self.get("/api/platforms")
        if not isinstance(plats, list) or not all(
                isinstance(p, dict) and p.get("id") is not None and isinstance(p.get("fs_slug"), str)
                and isinstance(p.get("display_name") or p.get("name"), str) for p in plats):
            raise _core.RommError(_i18n.trv(NOT_ROMM))      # some other server's JSON at this address
        return plats

    def server_version(self):
        """RomM's version from its heartbeat ("5.4.0"), None when it doesn't say."""
        try:
            return (self.get("/api/heartbeat", timeout=8).get("SYSTEM") or {}).get("VERSION") or None
        except (_core.RommError, AttributeError):
            return None

    def metadata_priority(self):
        """RomM's order of metadata sources (scan.priority.metadata, GET /api/config): slugs such
        as ["igdb", "moby", "ss"], its preferred first; None when it doesn't say."""
        try:
            got = self.get("/api/config", timeout=8).get("SCAN_METADATA_PRIORITY")
        except (_core.RommError, AttributeError):
            return None
        return [s for s in got if isinstance(s, str)] if isinstance(got, list) else None

    def collections(self):
        return self.get("/api/collections")

    def smart_collections(self):
        return self.get("/api/collections/smart")

    def virtual_collections(self, vtype):
        return self.get("/api/collections/virtual", {"type": vtype})

    def roms(self, platform_ids=None, search=None, collection=None,
             offset=0, limit=60, order_by=None, char_index=False, regions=None,
             verified=None, exclude_tags=None, player_counts=None, statuses=None, order_dir="asc", group=False):
        """collection: (param, id) with param one of collection_id,
        smart_collection_id, virtual_collection_id. player_counts: RomM's own
        player count values to keep (party_values() picks them). statuses:
        your RomM statuses to keep, any of them (USER_LISTS names them). group:
        one entry for RomM's versions of a game (GROUPED has what RomM does).
        order_by None: by name, a search by relevance."""
        params = {"offset": offset, "limit": limit,
                  "with_char_index": "true" if char_index else "false",
                  "with_filter_values": "false", "with_rom_id_index": "false",
                  "order_by": order_by or ("" if search else "name"), "order_dir": order_dir}
        if platform_ids:
            params["platform_ids"] = list(platform_ids)
        if search:
            params["search_term"] = search
        if collection:
            params[collection[0]] = collection[1]
        if regions:
            params["regions"] = list(regions)
            params["regions_logic"] = "any"
        if verified:
            params["verified"] = "true"
        if exclude_tags:
            params["tags"] = list(exclude_tags)
            params["tags_logic"] = "none"
        if player_counts:
            params["player_counts"] = list(player_counts)
            params["player_counts_logic"] = "any"
        if statuses:
            params["statuses"] = list(statuses)
            params["statuses_logic"] = "any"
        if group:
            params.update(self.GROUPED)
        return self.get("/api/roms", params)

    # One entry a game: RomM lists one of the versions it holds of a game (those sharing a metadata id on one
    # platform, each one's sibling_roms) among those the other filters keep. Its pick: the one you made the main
    # version in RomM, then a full release before a prototype, beta or demo, then its own region order
    # (config.yml scan.priority.region; us, wor, eu, jp unless changed), then the file name. The total, the
    # letter index and the pages count entries. Every /api/roms listing can ask for it; only the lists that
    # show games do: one that reads what RomM holds (Check games, Compare, a download of whole platforms, the
    # watcher) asks for every file.
    GROUPED = {"group_by_meta_id": "true"}

    def user_list(self, name, offset=0, limit=60, platform_ids=None):
        """One page of one of your RomM lists (USER_LISTS: "playing",
        "backlog", "finished"...), filtered and ordered by RomM: {"items",
        "total", "filtered"}. A RomM that ignores the status filter (older
        than 5) would hand back the whole library: the page keeps only the
        games whose rom_user is on the list, and "filtered" says the total
        can't be trusted then."""
        statuses, order_by, order_dir = _mine.USER_LISTS[name]
        page = self.roms(platform_ids=platform_ids, offset=offset, limit=limit, order_by=order_by,
                         order_dir=order_dir, statuses=statuses)
        items = page.get("items") or []
        mine = [r for r in items if _mine.on_user_list(r, name)]
        return {"items": mine, "total": page.get("total") or 0, "filtered": len(mine) != len(items)}

    def me(self, max_age=300):
        """Your RomM user (GET /api/users/me): id, username, ra_username,
        ra_progression... Kept for max_age seconds; {} when RomM won't say."""
        got = getattr(self, "_me", None)
        if got and time.monotonic() - got[0] < max_age:
            return got[1]
        try:
            me = self.get("/api/users/me")
        except _core.RommError as e:
            if _core.http_status(e) != 404:
                raise
            me = None
        me = me if isinstance(me, dict) else {}
        self._me = (time.monotonic(), me)
        return me

    def rom_filters(self):
        """The values RomM's filters take across the library, e.g.
        {"player_counts": ["1", "1-2", "1-4", "2"], "genres": [...], ...}.
        A RomM without /api/roms/filters: the same lists from a one-game
        listing's filter_values."""
        try:
            got = self.get("/api/roms/filters")
        except _core.RommError as e:
            if _core.http_status(e) not in (404, 422):   # 422: an older RomM read it as a rom id
                raise
            got = self.get("/api/roms", {"limit": 1, "with_filter_values": "true",
                                         "with_char_index": "false", "with_rom_id_index": "false"})
            got = got.get("filter_values") if isinstance(got, dict) else None
        return got if isinstance(got, dict) else {}

    def random_rom(self, platform_ids=None, collection=None):
        """One game RomM picks at random from these platforms and/or this
        collection ((param, id) as for roms()), or None when they hold none.
        RomM samples by id, so it's as quick in a 60,000-game library."""
        params = {}
        if platform_ids:
            params["platform_ids"] = list(platform_ids)
        if collection:
            params[collection[0]] = collection[1]
        r = self.get("/api/roms/random", params)
        return r if isinstance(r, dict) and r.get("id") else None

    def surprise(self, page, scope=None, keep=None, tries=12):
        """A random game: (rom, None), or (None, "empty") when there's nothing
        to pick from, (None, "skipped") when every game tried was one keep()
        turned down (e.g. already on the box). page(offset, limit) lists the
        games to pick from, filters and all (blocking). scope: random_rom()'s
        arguments when no filter narrows that list, so RomM can pick (a RomM
        without /api/roms/random falls back to page()). A list of up to 250
        is read whole, so the pick is never a skipped one while one is left."""
        def ok(r):          # (RomM's random pick can be a game it has no file for any more)
            return not gone(r) and (keep is None or keep(r))
        if scope is not None:
            try:
                for _ in range(tries):
                    r = self.random_rom(**scope)
                    if r is None:
                        return None, "empty"
                    if ok(r):
                        return r, None
                return None, "skipped"
            except _core.RommError as e:
                if _core.http_status(e) not in (404, 422):   # 422: read as a rom id
                    raise
        total = page(0, 1).get("total") or 0
        if not total:
            return None, "empty"
        if total <= 250:
            got = [r for r in page(0, total).get("items") or [] if ok(r)]
            return (random.choice(got), None) if got else (None, "skipped")
        for off in random.sample(range(total), min(tries, total)):
            got = page(off, 1).get("items") or []
            if got and ok(got[0]):
                return got[0], None
        return None, "skipped"

    def by_hash(self, **hashes):
        """RomM's game with this hash (crc_hash / md5_hash / sha1_hash / ra_hash), or None."""
        params = {k: v for k, v in hashes.items() if v}
        if not params:
            return None
        try:
            r = self.get("/api/roms/by-hash", params)
        except _core.RommError as e:
            if _core.http_status(e) in (404, 422):
                return None
            raise
        if isinstance(r, list):
            r = r[0] if r else None
        return r if isinstance(r, dict) and r.get("id") else None

    def rom(self, rom_id):
        """RomM's whole record of a game; of a version kept in a game's folder (an id below 0:
        library.inner_versions), the record made for it."""
        if rom_id >= 0:
            return present(self.get("/api/roms/%d" % rom_id))
        for r in _library.inner_versions(self.rom(self.game_of(rom_id))):
            if any(f["id"] == -rom_id for f in r["files"]):
                return r
        raise _core.RommError(_i18n.tr("RomM has no such version of the game any more"))

    def rom_batch(self, ids, files=True):
        """{id: record} of these games (RomM's own: an id below 0 is left out) from as few requests as RomM takes:
        ROM_IDS_MAX a request (RomM 5.5's rom_ids), each record with its files (files=False: without, for a
        caller that reads none) and through present() as rom() gives it. It is RomM's list record: what rom()
        has beyond it is yours alone (all_user_notes, user_saves, user_states, user_screenshots,
        user_collections) and isn't here. In the order asked; a game RomM doesn't have, or hides from this
        token, is absent. None when it can't be had that way: one id, a RomM that doesn't know rom_ids (kept
        in ROM_IDS_OK for the session), or a request that failed this time (games of thousands of files can
        take RomM longer than one answer may; nothing is kept about the server then). The caller asks one by
        one, as it did before there was this (roms_by_id does): what one request a game could fetch, it still
        can, and a RomM that is down says so there. Raises only AuthRejected and TlsRejected, which one
        request a game would meet too."""
        ids = [i for i in dict.fromkeys(ids) if isinstance(i, int) and i >= 0]
        if len(ids) < 2 or ROM_IDS_OK.get(self.base) is False:
            return None
        out = {}
        for chunk in _id_chunks(ids):
            # limit: RomM gives every game asked for whatever it says; one that ignores rom_ids gives one game
            params = {"rom_ids": chunk, "with_files": "true" if files else "false", "limit": 1,
                      "with_char_index": "false", "with_filter_values": "false", "with_rom_id_index": "false"}
            try:
                page = self.get("/api/roms", params)
            except _core.RommError as e:
                if _core.http_status(e) in (400, 414, 422, 431):     # the parameter, or an address this long, refused
                    ROM_IDS_OK[self.base] = False
                    return None
                if isinstance(e, (_core.AuthRejected, _core.TlsRejected)):
                    raise
                _core.log("rom_ids: %s; one request a game this time" % e)
                return None
            items = page.get("items") if isinstance(page, dict) else None
            got = [r.get("id") if isinstance(r, dict) else None for r in items] if isinstance(items, list) else [None]
            have = set(got)
            if got != [i for i in chunk if i in have]:           # games not asked for, or out of order: an ordinary page
                ROM_IDS_OK[self.base] = False
                return None
            if len(got) >= 2 or (got and page.get("total") is None):     # (a page counts RomM's games; this answer doesn't)
                ROM_IDS_OK[self.base] = True
            elif got and not ROM_IDS_OK.get(self.base):
                return None                                      # (one game of several can be a page's too; none is none either way)
            out.update((r["id"], present(r)) for r in items)
        return out

    def roms_by_id(self, ids, files=True, some=False):
        """{id: record} of these games, in the order asked, in one request where RomM can (rom_batch) and
        one each where it can't (or couldn't this time) or for a version kept in a game's folder (an id
        below 0), as rom() gives them. A game RomM no longer has is absent. RommError: RomM couldn't be asked.
        some: a caller that takes what there is: asked one each, the first game RomM fails on ends it and
        those had before it are returned (nothing raised)."""
        ids = list(dict.fromkeys(ids))
        try:
            got = self.rom_batch([i for i in ids if i >= 0], files)
        except (_core.AuthRejected, _core.TlsRejected):
            if not some:
                raise
            return {}
        except _core.RommError:
            got = None
        out = {}
        for i in ids:
            if got is not None and i >= 0:
                if i in got:
                    out[i] = got[i]
                continue
            try:
                out[i] = self.rom(i)
            except _core.RommError as e:
                if _core.http_status(e) != 404:
                    if some:
                        break
                    raise
        return out

    def game_of(self, rom_id):
        """RomM's own id for a game: a version kept in a game's folder (below 0) is that game's."""
        if rom_id is None or rom_id >= 0:
            return rom_id
        return self.get("/api/roms/%d/files" % -rom_id)["rom_id"]

    def download_firmware(self, fw_id, name, part, cap, what, too_big, tick=None):
        """Stream a RomM firmware file to `part`: capped at `cap` bytes, never
        whole in memory, and on disk (fsync) before it returns, so a power cut
        can't leave an empty file once the caller renames it in. Raises
        RommError ("<what> download failed …", or too_big past the cap) with
        `part` removed. tick(bytes so far): after each piece; it may sleep.
        what: a key of FIRMWARE_FAILED ("BIOS", "Key", "PS4 system modules")."""
        known = FIRMWARE_FAILED.get(what)

        def failed(arg, http=False):
            if known:
                return _i18n.trv(known[http]) % arg
            return (_i18n.tr("%(file)s download failed: HTTP %(error)d") if http else _i18n.tr("%(file)s download failed (%(error)s)")) % {"file": what, "error": arg}
        try:
            r = self.s.get("%s/api/firmware/%d/content/%s" % (self.base, fw_id, _core.url_part(name)),
                           timeout=60, stream=True)
        except Exception as e:
            raise _core.RommError(failed(e.__class__.__name__)) from None
        try:
            if r.status_code != 200:
                _net.discard(r)
                raise _http_error(failed(r.status_code, http=True), r.status_code)
            n = 0
            with open(part, "wb") as f:
                for chunk in r.iter_content(1 << 20):
                    n += len(chunk)
                    if n > cap:
                        raise _core.RommError(too_big)
                    f.write(chunk)
                    if tick:
                        tick(n)
                f.flush()
                os.fsync(f.fileno())
        except (_core.RommError, requests.RequestException, OSError) as e:
            try:
                os.remove(part)
            except OSError:
                pass
            if isinstance(e, _core.RommError):
                raise
            raise _core.RommError(failed(e.__class__.__name__)) from None
        finally:
            r.close()

    def roms_all(self, limit=500, cap=None, cancel=None, keep=None, fields=None, query=None, progress=None, **kw):
        """Every page of a roms() listing, in order: the first page gives the
        total, the rest are fetched PAGE_WORKERS at a time. cap: stop at that
        many (rounded up to a page). keep(rom): only the games it's True for
        are kept, each page filtered as it arrives (a big platform's full
        listing is hundreds of MB once parsed); fields: only these keys of
        each are kept. query(offset, limit): one page, in place of roms(**kw)
        (a list screen's own filters). progress(listed, total): after each
        page, from the threads fetching them. None if cancel was set."""
        def page_at(off):
            page = query(off, limit) if query else self.roms(offset=off, limit=limit, **kw)
            got = page.get("items") or []
            n = len(got)
            with once:           # a library that grows while it's listed shifts a game onto the next page too
                fresh = [r for r in got if not (isinstance(r, dict) and r.get("id") in ids)]
                ids.update(r["id"] for r in fresh if isinstance(r, dict) and r.get("id") is not None)
                done[0] += n
                if progress:
                    progress(done[0], page.get("total") or 0)
            got = [r for r in fresh if keep(r)] if keep else fresh
            if fields:
                if "_version" in fields:              # the siblings it's read from aren't kept
                    for r in got:
                        _library.version_label(r)
                got = [{k: r[k] for k in fields if k in r} for r in got]
            return n, page.get("total") or 0, got
        ids, once, done = set(), threading.Lock(), [0]
        step, total, items = page_at(0)
        if not step:
            return items
        seen = step
        limit_to = total if cap is None else min(total, cap)
        offsets = list(range(step, limit_to, step))
        pages = fetch_many(page_at, offsets, PAGE_WORKERS, cancel)
        if cancel is not None and cancel.is_set():
            return None
        for off in offsets:
            n, total, got = fetched(pages.pop(off))
            items.extend(got)
            seen += n
            if n < step:                              # the library shrank meanwhile: that's all
                return items
        # it grew meanwhile: the rest one page at a time, as before
        while seen < (total if cap is None else min(total, cap)):
            if cancel is not None and cancel.is_set():
                return None
            n, total, got = page_at(seen)
            if not n:
                break
            items.extend(got)
            seen += n
        return items

    def similar(self, rom_id, limit=30):
        """RomM's similar games, as plain rom dicts (best match first)."""
        out = self.get("/api/roms/%d/similar" % self.game_of(rom_id), {"limit": limit})
        return [x["rom"] for x in out if isinstance(x, dict) and x.get("rom") and not gone(x["rom"])]

    def versions(self, rom):
        """The game's own record and those of RomM's other versions of it (VERSIONS_MAX at most), by title."""
        ids = [i for i in [rom["id"]] + _library.other_versions(rom) if i >= 0][:self.VERSIONS_MAX]
        got = self.rom_batch(ids)
        if got is None:                                 # (a RomM without rom_ids, or that failed on them: one request each)
            got = fetch_many(self.rom, ids, PAGE_WORKERS)
            if all(isinstance(got[i], BaseException) for i in ids):
                fetched(got[ids[0]])                    # (one RomM can't give now doesn't take the others along)
        roms = [got[i] for i in ids if i in got and not isinstance(got[i], BaseException)]
        # (a version kept in a game's folder is there or gone by its own files: _inner_version)
        return sorted((r for r in roms + [v for r in roms for v in _library.inner_versions(r)] if not gone(r)),
                      key=lambda r: _library.game_title(r).lower())
    VERSIONS_MAX = 60

    def recommendations(self, limit=50):
        """RomM's Recommended for you (5.4 and newer), best first:
        [{"rom": {...}, "score": 0.8, "reasons": [{"facet": "genre", "value":
        "Puzzle"}], "seed_rom_id": 12, "seed_rom_name": "..."}]. Empty when
        RomM has nothing to rank yet (or a cold start:
        its best-rated games, reason "top_rated"). None from a RomM without
        recommendations (no such route)."""
        try:
            got = self.get("/api/recommendations", {"limit": limit})
        except _core.RommError as e:
            if _core.http_status(e) == 404:
                return None
            raise
        return [x for x in got if isinstance(x, dict) and isinstance(x.get("rom"), dict)
                and x["rom"].get("id") and not gone(x["rom"])] if isinstance(got, list) else []

    def all_tags(self):
        """Every filename tag in the library (for the "hide prototypes…" filter)."""
        return [t for t in self.rom_filters().get("tags") or [] if isinstance(t, str)]

    def firmware(self, platform_id):
        return self.get("/api/firmware", {"platform_id": platform_id})

    def fetch_cover(self, rom, large=False):
        """Cached cover for a rom: its path, or None when it has none (no
        cover, RomM has no file for it, or what came back isn't usable).
        Raises CoverError when it couldn't be fetched just now (RomM busy,
        unreachable or failing): asking again later may work. A rejected
        token or certificate is None: asking again wouldn't help. Blocking. large=True for
        high-DPI screens (the small cover is ~300 px tall)."""
        keys = ("path_cover_large", "path_cover_small") if large else \
            ("path_cover_small", "path_cover_large")
        path = rom.get(keys[0]) or rom.get(keys[1])
        if not path or not isinstance(path, str):
            return None
        # keyed by the server and the path too (RomM's carries ?ts= of the cover's last change):
        # another RomM's game with the same id, or a cover replaced in RomM, is a new file
        tag = hashlib.sha1((self.base + path).encode("utf-8", "replace")).hexdigest()[:12]
        return self.fetch_asset(path, "%d-%s%s" % (rom["id"], tag, "-L" if large else ""))

    def fetch_screenshot(self, rom, i):
        """Cached copy of a rom's i-th screenshot (screenshot_paths(rom)), as
        fetch_cover: its path, None when there's none, CoverError for now."""
        paths = _mine.screenshot_paths(rom)
        if not 0 <= i < len(paths):
            return None
        tag = hashlib.sha1((self.base + paths[i]).encode("utf-8", "replace")).hexdigest()[:12]   # (as a cover's)
        return self.fetch_asset(paths[i], "%d-shot-%s" % (rom["id"], tag))

    def fetch_collection_cover(self, coll, i):
        """Cached copy of the i-th cover of a collection's record (collection_cover_paths), as
        fetch_cover: its path, None when there's none, CoverError for now."""
        paths = _mine.collection_cover_paths(coll)
        if not 0 <= i < len(paths):
            return None
        return self.fetch_asset(paths[i], "coll-%s" % hashlib.sha1((self.base + paths[i]).encode("utf-8", "replace")).hexdigest()[:16])

    # ---- the jukebox (RomM 5.3+): soundtrack tracks, their facets, favourites and playlists
    def music_all(self, what, cancel=None, **filters):
        """Every item of a paged /api/music/<what> listing ("tracks", "favorites",
        "playlists/<id>/tracks", "games", "albums", "artists", "genres", "years",
        "game-genres", "platforms"), page after page. filters: RomM's own (artist, album,
        genre, game_genre, platform_ids, year, min_year, max_year, min_duration,
        max_duration, search, rom_id, order_by, order_dir); None is left out. None if
        cancel was set."""
        if filters.get("rom_id"):
            filters["rom_id"] = self.game_of(filters["rom_id"])
        params = {k: v for k, v in filters.items() if v is not None and v != []}
        out, off = [], 0
        while True:
            if cancel is not None and cancel.is_set():
                return None
            page = self.get("/api/music/" + what, dict(params, limit=MUSIC_PAGE, offset=off), timeout=60,
                            scope=MUSIC_LISTS_SCOPE if what.startswith(("favorites", "playlists")) else None)
            got = page.get("items") if isinstance(page, dict) else None
            if not isinstance(got, list):
                raise _core.RommError(_i18n.trv(NOT_ROMM))
            out += [x for x in got if isinstance(x, dict)]
            off += len(got)
            total = page.get("total")
            if not got or not isinstance(total, int) or off >= total:
                return out

    def music_page(self, what, limit, **filters):
        """(the first `limit` items, how many there are in all) of a /api/music/<what> listing:
        for a count (limit 1) or the top of a search, without reading every page."""
        params = {k: v for k, v in filters.items() if v is not None and v != []}
        page = self.get("/api/music/" + what, dict(params, limit=max(1, min(limit, MUSIC_PAGE)), offset=0), timeout=60,
                        scope=MUSIC_LISTS_SCOPE if what.startswith(("favorites", "playlists")) else None)
        got = page.get("items") if isinstance(page, dict) else None
        if not isinstance(got, list):
            raise _core.RommError(_i18n.trv(NOT_ROMM))
        total = page.get("total")
        return [x for x in got if isinstance(x, dict)], total if isinstance(total, int) else len(got)

    def music_stats(self):
        """{"total_tracks", "total_duration_seconds"} of the whole jukebox."""
        d = self.get("/api/music/stats")
        return d if isinstance(d, dict) else {}

    def music_playlists(self):
        """The playlists this user may see (their own and public ones)."""
        d = self.get("/api/music/playlists", scope=MUSIC_LISTS_SCOPE)
        return [p for p in d if isinstance(p, dict)] if isinstance(d, list) else []

    def download_music(self, track, part, cap):
        """Stream a jukebox track to `part` (on disk before it returns); its size.
        RommError, with `part` removed, when it can't be fetched or passes cap."""
        path = track.get("stream_url")
        if not isinstance(path, str) or not path.startswith("/") or path.startswith("//"):
            raise _core.RommError(_i18n.tr("That track has no address on this RomM"))     # only server paths: the session carries the token
        try:
            r = self.s.get(self.base + path, timeout=60, stream=True)
        except Exception as e:
            raise _core.RommError(_i18n.tr("Track download failed (%s)") % e.__class__.__name__) from None
        try:
            if r.status_code != 200:
                _net.discard(r)
                raise _http_error(_i18n.tr("Track download failed: HTTP %d") % r.status_code, r.status_code)
            n = 0
            with open(part, "wb") as f:
                for chunk in r.iter_content(1 << 20):
                    n += len(chunk)
                    if n > cap:
                        raise _core.RommError(_i18n.tr("That track is larger than any soundtrack file"))
                    f.write(chunk)
                f.flush()
                os.fsync(f.fileno())
            return n
        except (_core.RommError, requests.RequestException, OSError) as e:
            try:
                os.remove(part)
            except OSError:
                pass
            if isinstance(e, _core.RommError):
                raise
            raise _core.RommError(_i18n.tr("Track download failed (%s)") % e.__class__.__name__) from None
        finally:
            r.close()

    def rom_file(self, file_id, name, cap):
        """One of a game's files whole (cap bytes at most), by the file's own id: the small ones
        RomM keeps with a game (a walkthrough, a patch). RommError when RomM can't give it."""
        path = "/api/roms/%d/files/content/%s" % (file_id, _core.url_part(name))
        try:
            r = self.s.get(self.base + path, timeout=20, stream=True)
        except requests.exceptions.SSLError as e:
            raise _core.TlsRejected(_i18n.tr("TLS certificate rejected — set verify_tls in Settings"), _core.tls_why(e)) from None
        except requests.RequestException as e:
            raise _unreachable(e) from None
        if r.status_code != 200:
            _net.discard(r)
            raise _http_error(_i18n.tr("RomM error HTTP %(status)d on %(path)s") % {"status": r.status_code, "path": path}, r.status_code)
        return _read_capped(r, cap)

    def walkthrough(self, w):
        """The lines of one of a game's walkthroughs (mine.walkthroughs' record), fetched whole
        (WALKTHROUGH_MAX at most) and made ready to show (mine.walkthrough_lines). RommError
        when RomM can't give it."""
        return _mine.walkthrough_lines(self.rom_file(w["id"], w["file_name"], _mine.WALKTHROUGH_MAX))

    def fetch_asset(self, path, key, cap=None):
        """A RomM asset (a server path: cover, screenshot...) in the cover
        cache as <key>.img, fetched once and pruned with the covers (least
        recently used first, under cache_limit). The path, None, or
        CoverError, as fetch_cover says. cap: refuse bigger (COVER_MAX)."""
        if not path or not isinstance(path, str) or not path.startswith("/") or path.startswith("//"):
            return None             # only server-relative paths: the session carries the token
        os.makedirs(_core.COVER_CACHE, exist_ok=True)
        dest = os.path.join(_core.COVER_CACHE, "%s.img" % key)
        if os.path.exists(dest):
            _covers.touch_cached(dest)
            return dest
        try:
            r = self.s.get(self.base + path, timeout=15, stream=True)
        except requests.exceptions.SSLError:
            return None                 # won't change by asking again (Settings says why)
        except requests.RequestException as e:
            raise CoverError("cover: %s" % e.__class__.__name__) from None
        try:
            if r.status_code in (400, 401, 403, 404, 410, 422):
                _net.discard(r)
                return None                                   # no such file, or not for this token
            if r.status_code != 200:
                _net.discard(r)
                raise CoverError("cover: HTTP %d" % r.status_code)
            try:
                data = _read_capped(r, cap or COVER_MAX)
            except requests.RequestException as e:
                raise CoverError("cover: %s" % e.__class__.__name__) from None
            except _core.RommError:
                return None                                   # larger than any cover
            if not data:
                return None
            tmp = "%s.%d.tmp" % (dest, threading.get_ident())     # two loads of one cover never share it
            try:
                _core.write_png(data, tmp)
                os.replace(tmp, dest)
            except (OSError, _core.RommError):
                try:
                    os.remove(tmp)
                except OSError:
                    pass
                return None
            self._cache_written = getattr(self, "_cache_written", 0) + os.path.getsize(dest)
            if self._cache_written > _covers.PRUNE_EVERY and getattr(self, "cache_limit", 0):
                self._cache_written = 0
                _covers.prune_cache(self.cache_limit)
            return dest
        finally:
            r.close()

    # ---- the user's saves (read only: romm/saves.py puts one back where a game has none)
    def saves(self, rom_id):
        """The saves RomM holds for the game, the token's user's own: each with its id, file_name,
        emulator, file_size_bytes, content_hash (MD5) and updated_at. One list for RomM 5.5's
        slots and sync channels alike."""
        d = self.get("/api/saves", params={"rom_id": rom_id}, timeout=15, scope="assets.read")
        return [s for s in d if isinstance(s, dict)] if isinstance(d, list) else []

    def save_send(self, rom_id, emulator, slot, name, data, md5):
        """Add a save as the newest version in a slot (RomM 5.1+; savebackup.py): RomM's record of it.
        RommError .status 403: the token may not (assets.write)."""
        got = self.send("POST", "/api/saves", timeout=60, files={"saveFile": (name, data, "application/octet-stream")},
                        params={"rom_id": rom_id, "emulator": emulator, "core": emulator, "slot": slot})
        if not isinstance(got, dict) or not got.get("id") or got.get("content_hash") not in (None, md5):
            raise _core.RommError(_i18n.trv(NOT_ROMM))       # not what was sent: not taken as backed up
        return got

    def screenshot_send(self, rom_id, name, f):
        """Add a screenshot (an open file) to the player's own of a game; one of the same name is
        written over (shots.shot_name: never another picture's). RommError .status 403: the token may not (assets.write)."""
        got = self.send("POST", "/api/screenshots", timeout=120, params={"rom_id": rom_id},
                        files={"screenshotFile": (name, f, "application/octet-stream")})
        if not isinstance(got, dict) or not got.get("id"):
            raise _core.RommError(_i18n.trv(NOT_ROMM))
        return got

    def save_content(self, save_id, cap):
        """A save's bytes as RomM stores them (never converted: no `core`), at most cap."""
        path = "/api/saves/%d/content" % save_id
        try:
            r = self.s.get(self.base + path, timeout=30, stream=True)
        except requests.RequestException as e:
            raise _unreachable(e) from None
        if r.status_code != 200:
            _net.discard(r)
            raise _http_error(_i18n.tr("RomM error HTTP %(status)d on %(path)s") % {"status": r.status_code, "path": path}, r.status_code)
        try:
            return _read_capped(r, cap)
        except requests.RequestException as e:
            raise _unreachable(e) from None

    def exchange_pair_code(self, code):
        return exchange_pair_code(self.base, code, self.s.verify)


# ------------------------------------------------------------- players

def max_players(count):
    """The most players one of RomM's player counts names: "1-4" is 4, "2" is 2,
    "Up to 8" is 8; 0 when it names no number."""
    nums = [int(n) for n in re.findall(r"\d+", str(count or ""))[:4] if len(n) <= 3]
    return max(nums) if nums else 0


def party_values(counts, n):
    """Of RomM's player count values (GET /api/roms/filters), those meaning n or more players."""
    return [c for c in counts or [] if isinstance(c, str) and max_players(c) >= n]


# ------------------------------------------------------------- ratings

# RomM's sources that score a game, in its default order: (its slug in scan.priority.metadata,
# its name, the record's key, the score's field, what makes it out of 100). metadatum's
# average_rating is the plain average of these (RomM's generated_average_rating).
RATING_SOURCES = (("igdb", "IGDB", "igdb_metadata", "total_rating", 1),
                  ("moby", "MobyGames", "moby_metadata", "moby_score", 10),
                  ("ss", "ScreenScraper", "ss_metadata", "ss_score", 10),
                  ("launchbox", "LaunchBox", "launchbox_metadata", "community_rating", 20),
                  ("gamelist", "gamelist.xml", "gamelist_metadata", "rating", 100))


def _score(v, times=1):
    """A score of RomM's (a number, or one as a string: "85.5") out of 100, 1 to 100; None for
    none (null, "", 0 or "0.0", which IGDB writes for a game nobody rated, or not a number)."""
    if isinstance(v, bool):
        return None
    try:
        n = float(v) * times
    except (TypeError, ValueError):
        return None
    if not 0 < n < float("inf"):
        return None
    return max(1, min(100, int(n + 0.5)))


def rating(rom):
    """RomM's rating of a game, 1 to 100: its average of the sources that score it (what RomM
    sorts and filters by), which every record carries, a list's too. None when it has none."""
    md = rom.get("metadatum") if isinstance(rom, dict) else None
    return _score(md.get("average_rating")) if isinstance(md, dict) else None


def rating_sources(rom, priority=None):
    """The scores behind rating(), [(source's name, 1 to 100)], from a game's full record: in
    RomM's order of metadata sources (priority: Api.metadata_priority(); a source it doesn't
    name goes after those it does), only the sources that score the game."""
    order = [s for s in priority or () if isinstance(s, str)]
    out = []
    for k, (slug, name, key, field, times) in enumerate(RATING_SOURCES):
        md = rom.get(key) if isinstance(rom, dict) else None
        n = _score(md.get(field), times) if isinstance(md, dict) else None
        if n is not None:
            out.append((order.index(slug) if slug in order else len(order), k, name, n))
    return [(name, n) for _at, _k, name, n in sorted(out)]


# ----------------------------------------------------- recommendations

REASON_WORDS = {"igdb": _i18n.N_("Similar on IGDB"), "top_rated": _i18n.N_("Highly rated")}    # facets without a value of their own


def present(rom):
    """A game's record as it can be fetched, when RomM knows a file of it has left its disk (the
    file's own missing_from_fs). A lost update or DLC is left out, neither offered, counted nor
    waited for: with every other file of its title (the folder it's in under update/ or dlc/: a
    title short of a file must not look whole). A lost file of the game itself (a track, a disc
    of its folder) makes the game gone(): a download would leave it incomplete ("_lost_file"
    marks that it's by a file of its own, so a version kept in its folder isn't gone with it).
    Any other lost file stays listed. The update and DLC files left out are kept apart in
    "_lost_extras", for whoever was asked for one by its id (a game sent from RomM names its files)."""
    files = rom.get("files") if isinstance(rom, dict) else None
    if not isinstance(files, list):
        return rom
    lost = [f for f in files if isinstance(f, dict) and f.get("missing_from_fs") is True]
    if not lost:
        return rom
    top = (rom.get("full_path") or "").rstrip("/")

    def title(f):
        cat, full = str(f.get("category")).lower(), f.get("full_path") or ""
        parts = [p for p in (full[len(top) + 1:].split("/") if top and full.startswith(top + "/") else []) if p]
        if len(parts) < 3 or parts[0].lower() != cat:
            return cat, f.get("id")                     # a loose file is a title by itself
        rel = [p.lower() for p in parts[1:]]
        # the title's own folder, as the installer finds it: the one holding code/, content/ and meta/,
        # else the file's folder (title.tmd with its .app files), wherever under update/ or dlc/ it is
        cut = next((i for i, p in enumerate(rel[:-1]) if p in ("code", "content", "meta")), None)
        return cat, "/".join(rel[:-1] if cut is None else rel[:cut])
    extras = {title(f) for f in lost if str(f.get("category")).lower() in ("update", "dlc")}
    if any(str(f.get("category") or "game").lower() == "game" for f in lost):
        rom = dict(rom, _lost_file=rom.get("missing_from_fs") is not True, missing_from_fs=True)   # (the whole game lost stays that)
    if not extras:
        return rom
    out = [isinstance(f, dict) and title(f) in extras for f in files]
    return dict(rom, files=[f for f, o in zip(files, out) if not o], _lost_extras=[f for f, o in zip(files, out) if o])


def gone(rom):
    """RomM still lists the game, but its file has left RomM's library (missing_from_fs): a
    download of it can only fail ("has no file to download")."""
    return isinstance(rom, dict) and rom.get("missing_from_fs") is True


def recommendation_why(item):
    """Why RomM recommends a game, in one line as its web UI words it:
    "Because you played Lorem · Puzzle · 1990s"; "" when it gives no reason."""
    out = []
    seed = item.get("seed_rom_name")
    if isinstance(seed, str) and seed.strip():
        out.append(_i18n.tr("Because you played %s") % seed.strip())
    for r in item.get("reasons") or []:
        if not isinstance(r, dict):
            continue
        facet, value = r.get("facet"), str(r.get("value") or "").strip()
        if facet == "decade" and value:
            value = _i18n.tr("%ss") % value                # RomM gives the decade's first year: "1990s"
        elif facet in REASON_WORDS:
            value = _i18n.trv(REASON_WORDS[facet])
        if value and value not in out:
            out.append(value)
    return " · ".join(out[:4])


# ----------------------------------------------------------------- pairing
# RomM 5.x: the owner of a client API token presses Pair device on it in RomM's web
# UI and gets a short single-use code (8 characters, valid about a minute);
# the device swaps it for the token, unauthenticated. RomM gives the token a
# NEW secret when it's exchanged, so anything else using that token stops
# working: one token per device.

ROM_IDS_MAX = 500         # the most ids RomM takes in one request for games by id
ROM_IDS_CHARS = 6000      # and the most of the address they may take: a proxy in front refuses a longer one (8 k is common)
ROM_IDS_OK = {}           # server address -> True once it has answered by rom_ids, False once it has shown it can't


def _id_chunks(ids):
    """ids in runs of ROM_IDS_MAX at most, each short enough for one request's address."""
    run, chars = [], 0
    for i in ids:
        n = len("rom_ids=%d&" % i)
        if run and (len(run) >= ROM_IDS_MAX or chars + n > ROM_IDS_CHARS):
            yield run
            run, chars = [], 0
        run.append(i)
        chars += n
    if run:
        yield run


LOOKUP_WORKERS = 6        # game records at once: RomM's own work (~45 ms each) is the slow part
PAGE_WORKERS = 4          # listing pages at once
# connections kept open to RomM: the UI's 12 cover threads, lookups, pages and a download
HTTP_POOL = 12 + LOOKUP_WORKERS + PAGE_WORKERS + 2


class _Workers:
    """A few daemon threads running submitted calls (like ThreadPoolExecutor,
    whose threads Python waits for at exit: quitting mid-check would wait out
    the requests in flight)."""

    def __init__(self, n):
        self.q, self.n = queue.SimpleQueue(), n
        for _ in range(n):
            threading.Thread(target=self._run, daemon=True).start()

    def submit(self, fn, *args):
        f = Future()
        self.q.put((f, fn, args))
        return f

    def _run(self):
        while True:
            job = self.q.get()
            if job is None:
                return
            f, fn, args = job
            if not f.set_running_or_notify_cancel():
                continue
            try:
                f.set_result(fn(*args))
            except BaseException as e:
                f.set_exception(e)

    def shutdown(self):
        """Calls not started yet are cancelled; the threads end after their current one."""
        while True:
            try:
                job = self.q.get_nowait()
            except queue.Empty:
                break
            if job is not None:
                job[0].cancel()
        for _ in range(self.n):
            self.q.put(None)


def fetch_many(fn, keys, workers=None, cancel=None):
    """{key: fn(key)} for every key, `workers` calls at a time. A call that
    raises keeps its exception as the value (raise it where it's used). Keys
    left once cancel is set are missing."""
    keys = list(keys)
    if not keys:
        return {}

    def one(k):
        if cancel is not None and cancel.is_set():
            return k, None, True
        try:
            return k, fn(k), False
        except Exception as e:                      # handed to the caller, raised where it's used
            return k, e, False
    out = {}
    pool = _Workers(max(1, min(workers or LOOKUP_WORKERS, len(keys))))
    try:
        for k, v, skipped in [f.result() for f in [pool.submit(one, k) for k in keys]]:
            if not skipped:
                out[k] = v
    finally:
        pool.shutdown()
    return out


def fetched(v):
    """A fetch_many / Prefetch result: the value, or raise what the call raised."""
    if isinstance(v, BaseException):
        raise v
    return v


class Prefetch:
    """fn(key) for keys a loop uses in order, each fetched before the loop gets
    there (`workers` at a time, at most `ahead` keys in advance). get() returns
    fn(key) or raises what it raised; a key not in the list, or asked again, is
    fetched there and then. many(keys): {key: value} for `batch` keys in one call
    (Api.rom_batch), used in place of fn; a key it leaves out, or whose call
    failed, is asked of fn when the loop gets there (which raises why), and
    once it answers None (it can't) the rest go through fn as without it."""

    def __init__(self, fn, keys, workers=None, ahead=None, many=None, batch=50):
        workers = workers or LOOKUP_WORKERS
        self.fn, self.many, self.batch = fn, many, batch
        self.keys = list(dict.fromkeys(keys))
        self.pos = {k: i for i, k in enumerate(self.keys)}
        self.ahead, self.ahead_single = ahead or (2 * batch if many else 3 * workers), ahead or 3 * workers
        self.next = 0
        self.futures = {}
        self.ex = _Workers(max(1, workers)) if self.keys else None
        self._fill(0)

    def _fill(self, done_upto):
        while self.ex and self.next < len(self.keys) and self.next < done_upto + self.ahead:
            if self.many:
                ks = self.keys[self.next:self.next + self.batch]
                f = self.ex.submit(self.many, ks)
                self.futures.update((k, (f,)) for k in ks)      # (a tuple: one call's answer for several keys)
                self.next += len(ks)
                continue
            k = self.keys[self.next]
            self.futures[k] = self.ex.submit(self.fn, k)
            self.next += 1

    def get(self, key):
        i = self.pos.get(key)
        if i is not None:               # the loop is here: keys it went past without asking
            self.next = max(self.next, i)       # are never fetched, the window moves on with it
            for k in [k for k in self.futures if self.pos[k] < i]:
                f = self.futures.pop(k)
                if not isinstance(f, tuple):
                    f.cancel()
            self._fill(i + 1)
        f = self.futures.pop(key, None)
        if isinstance(f, tuple):
            try:
                got = f[0].result()
            except Exception:           # the call for all of them failed: this key's own says why
                got = {}
            f = None
            if got is None:             # it can't: this key and those after it one by one, ahead of the loop as ever
                self.many, self.ahead = None, self.ahead_single
                for k in [k for k in self.futures if isinstance(self.futures[k], tuple)]:
                    del self.futures[k]
                self.next = i
                self._fill(i + 1)
                f = self.futures.pop(key, None)
            elif key in got:
                return got[key]
        return self.fn(key) if f is None else f.result()

    def close(self):
        if self.ex:
            self.ex.shutdown()
            self.ex = None
            self.futures.clear()

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.close()


PAIR_CODE_LEN = 8
# download_firmware's failures, by what's downloaded: whole sentences (trv() where raised)
FIRMWARE_FAILED = {
    "BIOS": (_i18n.N_("BIOS download failed (%s)"), _i18n.N_("BIOS download failed: HTTP %d")),
    "Key": (_i18n.N_("Key download failed (%s)"), _i18n.N_("Key download failed: HTTP %d")),
    "PS4 system modules": (_i18n.N_("PS4 system modules download failed (%s)"),
                           _i18n.N_("PS4 system modules download failed: HTTP %d")),
}
PAIR_BAD_CODE = _i18n.N_("That code isn't valid or has expired — make a new one in RomM")


def romm_label(version):
    """"RomM 5.4.0", or "RomM" when its version isn't known (a long build name is cut)."""
    v = str(version or "").strip()
    return "RomM " + (v if len(v) <= 16 else v[:15] + "…") if v else "RomM"


def online_label(version):
    """The connection with RomM's version: "Online · RomM 5.4.0" (just "Online" without one)."""
    return _i18n.tr("Online · %s") % romm_label(version) if version else _i18n.tr("Online")


def normalize_pair_code(code):
    """The code as RomM wants it (spaces/dashes dropped, upper case), or
    raise RommError with what's wrong. RomM's codes use A-Z and 2-9."""
    c = re.sub(r"[\s\-_.]", "", code or "").upper()
    if not c:
        raise _core.RommError(_i18n.tr("Type the pairing code from RomM"))
    if not re.fullmatch(r"[A-Z0-9]+", c):
        raise _core.RommError(_i18n.tr("A pairing code is only letters and digits"))
    if len(c) != PAIR_CODE_LEN:
        raise _core.RommError(_i18n.tr("A pairing code has %(want)d characters (that was %(got)d)") % {"want": PAIR_CODE_LEN, "got": len(c)})
    return c


def valid_token(tok):
    """A client API token the app can send: rmm_ + a sane, header-safe body."""
    return isinstance(tok, str) and tok.startswith("rmm_") and 20 <= len(tok) <= 512 \
        and re.fullmatch(r"[\x21-\x7e]+", tok) is not None


def exchange_pair_code(url, code, verify_tls=True, timeout=20):
    """Swap a RomM pairing code for a client API token. Returns
    {"token", "name", "scopes"}. Sends no Authorization header (the exchange
    is unauthenticated; a stale token has no business going along). Errors
    are RommError with a message for the user; the token never appears in one."""
    base = (url or "").strip().rstrip("/")
    if not base:
        raise _core.RommError(_i18n.tr("Set the server address first"))
    if _config.url_has_userinfo(base):
        raise _core.RommError(_i18n.tr("Remove user:password@ from the server URL — the token is the login"))
    c = normalize_pair_code(code)
    try:
        r = requests.post(base + "/api/client-tokens/exchange", json={"code": c},
                          headers={"User-Agent": _core.UA}, timeout=timeout,
                          verify=_config.norm_verify(verify_tls), allow_redirects=False)
    except requests.exceptions.SSLError as e:
        raise _core.TlsRejected(_i18n.tr("TLS certificate rejected — set verify_tls in Settings"), _core.tls_why(e)) from None
    except requests.RequestException as e:
        raise _unreachable(e) from None
    except Exception as e:
        raise _core.RommError(_i18n.tr("Request failed (%s)") % e.__class__.__name__) from None
    st = r.status_code
    if st in (400, 404, 410, 422):
        raise _core.RommError(_i18n.trv(PAIR_BAD_CODE))
    if st == 429:
        raise _core.RommError(_i18n.tr("Too many tries — wait a minute, then make a new code in RomM"))
    if st == 403:
        raise _http_error(_i18n.tr("RomM refused: the token's owner is disabled (HTTP 403)"), st)
    if 300 <= st < 400 and base.lower().startswith("http://") \
            and (r.headers.get("Location") or "").lower().startswith("https://"):
        raise _core.RommError(_i18n.tr("This server wants https: change the server address to https://"))
    if st == 405 or 300 <= st < 400:
        raise _core.RommError(_i18n.trv(NOT_ROMM))
    if st != 200:
        raise _http_error(_i18n.tr("RomM error HTTP %d while pairing") % st, st)
    try:
        body = r.json()
    except ValueError:
        raise _core.RommError(_i18n.trv(NOT_ROMM)) from None
    tok = body.get("raw_token") if isinstance(body, dict) else None
    if not valid_token(tok):
        raise _core.RommError(_i18n.tr("RomM's reply had no usable token (is this RomM 5 or newer?)"))
    name = body.get("name") if isinstance(body.get("name"), str) else ""
    scopes = [s for s in body.get("scopes") or [] if isinstance(s, str)]
    _core.log("paired with RomM: token %r, %d scopes" % (name[:60], len(scopes)))
    return {"token": tok, "name": name[:60], "scopes": scopes}


# ---- pairing as a device (RomM 5.4+): the box shows a QR code, its owner approves it in RomM's
# web page, and RomM hands the box a token of its own, bound to a device record. Only such a
# token may take the installs sent to that device.
DEVICE_SCOPES = ("me.read", "roms.read", "roms.user.read", "platforms.read", "assets.read", "firmware.read",
                 "collections.read", "playlists.read", "devices.read", "devices.write",
                 "roms.user.write",        # (what was played here: romm/plays.py)
                 "assets.write")           # (saves made here: romm/savebackup.py)
DEVICE_PAIR_GONE = _i18n.N_("The code ran out or was used: start again")


def _open_post(url, path, body, verify_tls, timeout):
    """POST without a token (pairing: the box has none yet). The response."""
    base = (url or "").strip().rstrip("/")
    if not base:
        raise _core.RommError(_i18n.tr("Set the server address first"))
    if _config.url_has_userinfo(base):
        raise _core.RommError(_i18n.tr("Remove user:password@ from the server URL — the token is the login"))
    try:
        r = requests.post(base + path, json=body, headers={"User-Agent": _core.UA}, timeout=timeout,
                          verify=_config.norm_verify(verify_tls), allow_redirects=False)
    except requests.exceptions.SSLError as e:
        raise _core.TlsRejected(_i18n.tr("TLS certificate rejected — set verify_tls in Settings"), _core.tls_why(e)) from None
    except requests.RequestException as e:
        raise _unreachable(e) from None
    except Exception as e:
        raise _core.RommError(_i18n.tr("Request failed (%s)") % e.__class__.__name__) from None
    if 300 <= r.status_code < 400 and base.lower().startswith("http://") \
            and (r.headers.get("Location") or "").lower().startswith("https://"):
        raise _core.RommError(_i18n.tr("This server wants https: change the server address to https://"))
    return base, r


class DevicePairUnsupported(_core.RommError):
    """This RomM has no pairing as a device (older than 5.4): the 8-character code or a token it is."""


def device_pair_start(url, uid, name, verify_tls=True, timeout=20):
    """Ask RomM for a pairing as a device. {"device_code" (secret: device_pair_poll's), "user_code"
    (what its owner sees), "link" (RomM's approval page, for the QR code), "expires_in", "interval"
    (seconds between polls)}. uid: this box's own id (the same box pairing again keeps its device)."""
    base, r = _open_post(url, "/api/auth/device/init",
                         {"client_device_identifier": uid, "name": name[:255] or "Batocera", "client": "romm-o-cera",
                          "platform": "batocera", "client_version": _core.UA.rpartition("/")[2],
                          "requested_scopes": list(DEVICE_SCOPES)}, verify_tls, timeout)
    if r.status_code == 429:
        raise _core.RommError(_i18n.tr("Too many tries — wait a minute, then pair again"))
    if r.status_code in (404, 405):
        raise DevicePairUnsupported(_i18n.tr("This RomM can't pair a device with a code to scan (it needs RomM 5.4 or newer)"))
    if r.status_code not in (200, 201):
        raise _http_error(_i18n.tr("RomM error HTTP %d while pairing") % r.status_code, r.status_code)
    try:
        d = r.json()
        code, user, path = d["device_code"], d["user_code"], d["verification_path_complete"]
        if not (isinstance(code, str) and isinstance(user, str) and isinstance(path, str) and path.startswith("/")):
            raise ValueError
        return {"device_code": code, "user_code": user, "link": base + path,
                "expires_in": max(30, int(d.get("expires_in") or 600)), "interval": max(2, int(d.get("interval") or 5))}
    except (ValueError, KeyError, TypeError):
        raise _core.RommError(_i18n.trv(NOT_ROMM)) from None


def device_pair_poll(url, device_code, verify_tls=True, timeout=20):
    """Has the pairing been approved? None while it waits; {"token", "device_id", "scopes"} once
    it has (RomM gives the token once). RommError: refused in RomM, or the code ran out."""
    _, r = _open_post(url, "/api/auth/device/token", {"device_code": device_code}, verify_tls, timeout)
    try:
        d = r.json()
    except ValueError:
        raise _core.RommError(_i18n.trv(NOT_ROMM)) from None
    if r.status_code == 400 and isinstance(d, dict):
        why = d.get("detail")
        if why in ("authorization_pending", "slow_down"):
            return None
        if why == "access_denied":
            raise _core.RommError(_i18n.tr("The pairing was refused in RomM"))
        raise _core.RommError(_i18n.trv(DEVICE_PAIR_GONE))
    if r.status_code == 429:
        return None
    if r.status_code != 200 or not isinstance(d, dict):
        raise _http_error(_i18n.tr("RomM error HTTP %d while pairing") % r.status_code, r.status_code)
    tok, did = d.get("access_token"), d.get("device_id")
    if not valid_token(tok) or not isinstance(did, str) or not did:
        raise _core.RommError(_i18n.tr("RomM's reply had no usable token"))
    scopes = [x for x in d.get("scopes") or [] if isinstance(x, str)]
    _core.log("paired with RomM as a device: %d scopes" % len(scopes))
    return {"token": tok, "device_id": did, "scopes": scopes}


MUSIC_PAGE = 1000         # the most /api/music gives in one page
MUSIC_LISTS_SCOPE = "playlists.read"      # favourites and playlists need it; tracks and facets only roms.read
SCOPE_WHAT = {"playlists.read": _i18n.N_("your favourites and playlists")}


class ScopeMissing(_core.RommError):
    """The token is good but wasn't given the scope a call needs."""
COVER_MAX = 32 << 20      # a cover bigger than this isn't a cover


class CoverError(_core.RommError):
    """A cover couldn't be fetched just now (RomM busy or unreachable)."""
BIOS_MAX = 1 << 30         # the largest Batocera firmware files are a few hundred MB


def _read_capped(r, cap):
    """A streamed response's body, refusing (RommError) more than cap bytes:
    never let a server make the app read an endless body into memory."""
    out, n = [], 0
    try:
        for chunk in r.iter_content(1 << 16):
            n += len(chunk)
            if n > cap:
                raise _core.RommError(_i18n.tr("Response larger than %s; refused.") % _core.human_size(cap))
            out.append(chunk)
    finally:
        r.close()
    return b"".join(out)
