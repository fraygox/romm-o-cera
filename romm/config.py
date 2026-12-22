"""config.json: the Settings table, defaults, load/save, and the helpers built on it."""
import atexit
import copy
import json
import os
import threading
import time
import urllib.parse
from dataclasses import dataclass
from typing import Callable, Optional

from . import core as _core, i18n as _i18n


def _parses(fn):
    """valid= for a value fn() turns into what the app uses: False when it can't."""
    def valid(v):
        try:
            fn(v)
        except (TypeError, ValueError, OverflowError):
            return False
        return True
    return valid


def _str_or_null(v):
    return v is None or isinstance(v, str)


# what Settings cycles through
DOWNLOAD_HOURS = ["any", "1-7", "0-6", "2-8", "22-6", "23-7"]
KEEP_FREE_CHOICES = (0, 5, 10, 20, 50, 100)     # GB
SPEEDS = [0, 50, 20, 10, 5, 2]                  # MB/s while a game runs, 0 = no limit
CACHE_LIMITS_MB = [256, 512, 1024, 2048, 4096, 0]     # 0 = no limit


@dataclass(frozen=True, eq=False)
class Setting:
    """One config.json key. SETTINGS' order is the order config.json is written in."""
    key: str                   # the config.json key (stored on disk: never rename it without RENAMED)
    default: object            # its value until the user changes it
    row: str = ""              # its Settings row id ("" = config.json only)
    label: str = ""            # the row's name, also in messages ("turn on Compress disc games to CHD")
    sub: str = ""              # the row's grey line
    help: str = ""             # what the right panel says about it
    kind: str = ""             # Settings' generic rows: "onoff" (a switch), "choice" (cycles choices); "": by hand
    choices: tuple = ()        # a choice row's values, in the order left/right cycles them
    effects: tuple = ()        # what Settings re-wires after a change (names in SettingsScreen.EFFECTS)
    valid: Optional[Callable] = None   # valid(value) -> False: config.json's value is dropped, the default applies


# Sound style's choices, Classic (the sounds the app always had) first; rbui/sfx.py has each one's sounds
SOUND_STYLES = ("classic", "arcade", "wood", "glass", "deep", "laser")
# Text size's choices (rbui/theme.py has each one's factor)
TEXT_SIZES = ("default", "large", "xlarge")
HOME_COLLECTIONS = ("recent", "favourites")     # Home's Collections tab order (home_collections)
GAME_LOOKS = ("list", "compact", "covers")      # how lists of games show them (game_look)
COLLECTION_LOOKS = ("covers", "cards", "list")   # the Collections screen's look (collections_look)

SETTINGS = (
    Setting("url", "",                  # your RomM, e.g. https://romm.example.com
            row="url", label=_i18n.N_("Server address"), sub=_i18n.N_("{A} to edit (http:// or https://)"),
            valid=_str_or_null,
            help=_i18n.N_("Your RomM's address, e.g. https://romm.example.com. {A} edits it. Plain http:// sends the token "
                          "unencrypted.")),
    Setting("token", "",                # RomM client API token (read scopes)
            row="token", label=_i18n.N_("API token"),
            # i18n: Profile and Client API Tokens are RomM's own names: write them as RomM's web page shows them in your language
            sub=_i18n.N_("Made in RomM: Profile, Client API Tokens"),
            valid=_str_or_null,
            # i18n: Profile and Client API Tokens are RomM's own names: write them as RomM's web page shows them in your language
            help=_i18n.N_("A RomM client API token with read access: in RomM, Profile, Client API Tokens. {A} edits it.")),
    Setting("device_id", "",            # this box's device at RomM, once paired with a code to scan ("" = a plain token)
            valid=_str_or_null),
    Setting("device_uid", "",           # this box's own id for RomM, made once: pairing again keeps the same device
            valid=_str_or_null),
    Setting("remote_install", True,     # take the games sent to this box from RomM's web page
            row="remoteinstall", label=_i18n.N_("Install from RomM's web page"),
            sub=_i18n.N_("Games you send to this box from RomM"),
            kind="onoff", effects=("remote_install",),
            help=_i18n.N_("In RomM's web page, a game's menu can send it to this box: it downloads here as if you had "
                          "picked it, and RomM hears how it went. It needs the box paired with a code to scan (Pair by "
                          "scanning a code).")),
    Setting("remote_push", True,        # hold a connection open to RomM, to hear of a game sent here at once
            row="remotepush", label=_i18n.N_("Hear from RomM at once"),    # i18n: a setting: a game sent from RomM's web page starts at once
            sub=_i18n.N_("A game sent from RomM starts in seconds"),
            kind="onoff", effects=("remote_install",),
            help=_i18n.N_("The box keeps one connection open to RomM, and RomM says at once when a game is sent to it. "
                          "The box does the calling: nothing connects to it. Off, or when that connection can't be kept, "
                          "the box asks RomM every 30 seconds instead. It needs Install from RomM's web page.")),
    Setting("remote_background", True,    # take the games sent from RomM while the app is closed too (rb_watch.py)
            row="remotebg", label=_i18n.N_("Receive games with the app closed"),
            sub=_i18n.N_("A game sent from RomM arrives by itself"),
            kind="onoff", effects=("remote_background",),
            help=_i18n.N_("A small helper asks RomM every 30 seconds for games sent to this box and downloads them as the "
                          "app does after you leave it. It starts with the box, as a Batocera service. The box does the "
                          "calling: nothing connects to it. It needs Install from RomM's web page.")),
    Setting("play_sync", True,          # tell RomM what was played on the box (romm/plays.py)
            row="playsync", label=_i18n.N_("Tell RomM what I play"),
            sub=_i18n.N_("Your plays here show in RomM"),
            kind="onoff", effects=("play_sync",),
            help=_i18n.N_("After you play a game this app downloaded, the box tells your RomM which game, when and for "
                          "how long: RomM's last played and play sessions show it. Nothing else is sent, and only to your "
                          "own RomM. It needs a token that may write game data: pairing by scanning a code gives one.")),
    Setting("verify_tls", True,        # False for a self-signed cert, or a path to a CA bundle
            row="tls", label=_i18n.N_("Verify TLS certificate"), sub=_i18n.N_("Off only for a self-signed cert"),
            help=_i18n.N_("Checks your RomM's HTTPS certificate. Turn it off only for a self-signed certificate, or point "
                          "it at your own CA bundle in config.json.")),
    Setting("verify_tls_ca", ""),       # the CA bundle path last used (Settings cycles back to it)
    Setting("swap_ab", False,           # False: south button = confirm (Batocera default)
            row="swap", label=_i18n.N_("Confirm button"), sub=_i18n.N_("Which face button means OK"),
            help=_i18n.N_("Which face button confirms. Batocera's default is the bottom one.")),
    Setting("button_style", "auto",     # button labels: auto | xbox | playstation | nintendo
            row="style", label=_i18n.N_("Button labels"), sub=_i18n.N_("Match the symbols on your controller"),
            valid=_str_or_null,
            help=_i18n.N_("Which symbols the hints show. Auto picks them from the controller's name.")),
    Setting("check_updates", True,      # once a day, ask GitHub if a newer release exists
            row="checkupdates", label=_i18n.N_("Check for updates daily"),
            sub=_i18n.N_("Updates still checks when you ask"),
            kind="onoff", effects=("check_updates",),
            help=_i18n.N_("Once a day, asks GitHub whether a newer version is out; the request says nothing about you. Off,"
                          " Updates still checks when you select it.")),
    Setting("chd", True,                # background CHD conversion of extracted disc games
            row="chd", label=_i18n.N_("Compress disc games to CHD"),
            sub=_i18n.N_("CD systems, PS2 and PSP, in the background"),
            kind="onoff", effects=("downloader",),
            help=_i18n.N_("Turns CD and DVD games (PlayStation, PS2, PSP, Saturn, Dreamcast…) into CHD in the background. "
                          "Lossless, verified before the original is deleted.")),
    Setting("chd_threads", "auto",      # chdman threads: "auto" or a number (see chd_threads())
            row="chdthreads", label=_i18n.N_("Compression threads"),
            sub=_i18n.N_("More is faster; fewer keeps the menus snappier"),
            help=_i18n.N_("CPU threads conversions may use while nothing else runs. Auto leaves some for the menus.")),
    Setting("chd_low_memory", "auto",   # CDs without chdman's leaky FLAC codec: "auto" (on under 4 GB RAM), true, false
            row="chdlowmem", label=_i18n.N_("Low-memory mode"), sub=_i18n.N_("Skips chdman's leaky FLAC codec for CDs"),
            valid=lambda v: isinstance(v, bool) or v == "auto",
            help=_i18n.N_("Skips chdman's FLAC codec, which leaks memory on some builds: CD audio comes out a bit bigger, "
                          "still lossless. Auto turns it on under 4 GB of RAM.")),
    Setting("keep_free_gb", 20,         # downloads and CHD conversions never leave less than this free (GB)
            row="keepfree", label=_i18n.N_("Keep free on disk"),
            sub=_i18n.N_("Downloads wait instead of filling the drive"),
            kind="choice", choices=KEEP_FREE_CHOICES, effects=("downloader",),
            valid=_parses(lambda v: int(float(v or 0) * (1 << 30))),     # 0: no reserve; inf/nan fail; null/"" show as Nothing but keep 20 GB (keep_free_bytes)
            help=_i18n.N_("Downloads and conversions never leave less than this free. One that doesn't fit waits for room; "
                          "smaller ones keep going.")),
    Setting("menu_music", False,        # RomM soundtracks as EmulationStation's menu music (the Music screen switches it)
            valid=lambda v: isinstance(v, bool)),
    Setting("menu_music_cap_gb", 10,    # the most space those tracks may take (GB); 0: no limit
            valid=_parses(lambda v: int(float(v or 0) * (1 << 30)))),
    Setting("extract_parallel", True,   # the next download starts while the last one is being extracted
            row="overlap", label=_i18n.N_("Download while extracting"),
            sub=_i18n.N_("Next download starts during unpacking"),
            kind="onoff", effects=("downloader",),
            help=_i18n.N_("The next game downloads while one unpacks. Turn it off on slow storage (SD cards, USB sticks).")),
    Setting("rvz", False,               # convert GameCube/Wii images to RVZ (downloads dolphin-tool when turned on)
            row="rvz", label=_i18n.N_("GameCube and Wii to RVZ"),
            help=_i18n.N_("Turns GameCube, Wii and Triforce images into RVZ, usually 30-60% smaller and lossless; the original is "
                          "deleted once the copy is verified. Downloads dolphin-tool (about 8 MB) once.")),
    Setting("xbox_bootable", True,      # Xbox: keep only the game partition xemu boots; "X.xiso" -> "X.iso" (ES lists .iso)
            row="xboxboot", label=_i18n.N_("Make Xbox images bootable"),
            sub=_i18n.N_("Game partition only; .xiso renamed to .iso"),
            kind="onoff", effects=("downloader",),
            help=_i18n.N_("xemu boots only a disc's game partition (a full image says \"Please insert an Xbox disc\"). This "
                          "keeps just that part and renames .xiso to .iso so EmulationStation lists them.")),
    Setting("squashfs", False,          # pack Xbox images into zstd squashfs (Batocera mounts them at launch)
            row="squashfs", label=_i18n.N_("Xbox to squashfs"),
            sub=_i18n.N_("Packed smaller; Batocera opens it at launch"),
            kind="onoff", effects=("downloader",),
            help=_i18n.N_("Packs Xbox games into squashfs, usually 15-45% smaller, which Batocera opens at launch. "
                          "Lossless, verified before the original is deleted. Full disc images need Make Xbox images "
                          "bootable.")),
    Setting("z3ds", True,               # compress decrypted 3DS cartridge images to Azahar's .zcci (lossless)
            row="z3ds", label=_i18n.N_("3DS to .zcci"), sub=_i18n.N_("Compressed copies Azahar opens directly"),
            kind="onoff", effects=("downloader",),
            help=_i18n.N_("Compresses decrypted 3DS games to Azahar's .zcci, often 40-60% smaller. Lossless, verified "
                          "before the original is deleted; encrypted dumps are left alone.")),
    Setting("nsz_block", True,          # Switch: a solid .nsz or .xcz (Eden can't start it) rewritten block-compressed
            row="nszblock", label=_i18n.N_("Switch .nsz/.xcz for Eden"),
            sub=_i18n.N_("Solid ones rewritten so Eden starts them"),
            kind="onoff", effects=("downloader",),
            help=_i18n.N_("Eden can't start a solid-compressed .nsz or .xcz. This rewrites it block-compressed (about 15% bigger), "
                          "which Eden plays. Lossless, no keys needed; checked before the original is replaced.")),
    Setting("switch_keys", True,        # prod.keys and title.keys in RomM's Switch firmware -> Eden's keys folder
            row="switchkeys", label=_i18n.N_("Switch keys from your RomM"),
            sub=_i18n.N_("Your own prod.keys and title.keys, for Eden"),
            kind="onoff", effects=("switch_keys",),
            help=_i18n.N_("Copies prod.keys and title.keys from your RomM's Switch firmware to Eden. They must be your own, "
                          "from a console you own: none come with the app. Key files you put there yourself are never "
                          "replaced.")),
    Setting("bulk_extras", True,        # a Switch game downloaded as one of many brings its update and DLC too
            row="bulkextras", label=_i18n.N_("Updates and DLC with many games"),
            sub=_i18n.N_("Lists, collections and Backlog bring them too"),
            kind="onoff",
            help=_i18n.N_("A Switch game downloaded as one of many (a list, a collection, Backlog, a kept collection) "
                          "brings its newest update and its DLC, which can be bigger than the game. Off, only the games "
                          "come: Get its update and DLC in a game's Actions fetches them later.")),
    Setting("azahar_install", True,     # 3DS: a decrypted .cia is installed by Azahar and gets an .app link ES starts
            row="ciainstall", label=_i18n.N_("Install 3DS .cia games"),
            sub=_i18n.N_("Azahar installs them as they arrive"),
            kind="onoff", effects=("downloader",),
            help=_i18n.N_("A 3DS .cia is an installer. Azahar installs a decrypted game once it's downloaded, and "
                          "EmulationStation lists it; its update and DLC in RomM can come with it. Each .cia is "
                          "deleted once it's installed. Deleting the game removes what was installed and keeps "
                          "its saves.")),
    Setting("ps3_install", True,        # PS3 packages (.pkg): a PSN game, an update, DLC -> installed through RPCS3 (Batocera 44)
            row="ps3install", label=_i18n.N_("Install PS3 packages"),
            sub=_i18n.N_("PSN games, updates and DLC, through RPCS3"),
            kind="onoff", effects=("downloader",),
            help=_i18n.N_("A PSN game you download is installed into RPCS3 and gets the file EmulationStation starts it "
                          "by; a PS3 game's update and DLC in RomM can come with it. Needs Batocera 44. Never replaces a "
                          "file RPCS3 already had. Off, packages stay as they are.")),
    Setting("zar", False,               # Xbox 360 images -> .zar for xenia-canary (downloads two small tools)
            row="zar", label=_i18n.N_("Xbox 360 to .zar"),
            help=_i18n.N_("Turns Xbox 360 images into .zar for xenia-canary, often 40-60% smaller. It keeps the game's "
                          "files, not the whole disc, each checked before the image is deleted. Downloads two small tools "
                          "once.")),
    Setting("x360_packages", True,      # Xbox 360 discs that only start a package -> a launcher and its packages
            label=_i18n.N_("Xbox 360 package discs")),    # (they can't start otherwise; fetches the Xbox 360 tools when
                                                # there's an Xbox 360 image; no Settings row: config.json only)
    Setting("wux", True,                # Wii U .wud -> .wux, lossless, no keys (downloads wuatool when turned on)
            row="wux", label=_i18n.N_("Wii U to .wux"), sub=_i18n.N_("Lossless; Cemu opens .wux directly"),
            help=_i18n.N_("Compresses Wii U disc images (.wud) into .wux for Cemu, often much smaller. Lossless and needs "
                          "no keys: checked byte for byte before the .wud is deleted. Needs wuatool (about 3 MB), "
                          "downloaded by itself when needed.")),
    Setting("wua", False,               # decrypt Wii U .wud/.wux -> .wua with the user's own disc keys (Cemu)
            row="wua", label=_i18n.N_("Decrypt Wii U discs"), sub=_i18n.N_("Uses disc keys for games you own"),
            help=_i18n.N_("Turns Wii U discs into .wua for Cemu with the disc keys of games you own: in Cemu's keys.txt, "
                          "bios/wiiukeys or RomM's Wii U firmware (none come with the app). Checked first; a .wua can't "
                          "become the disc image again. A disc without its key becomes a .wux.")),
    Setting("ps3_folders", True,        # PS3 disc images (.iso, zipped .iso) -> "Name.ps3" game folders
            row="ps3folders", label=_i18n.N_("PS3 games as folders"),
            sub=_i18n.N_("Disc images become folders RPCS3 can update"),
            kind="onoff", effects=("downloader",),
            help=_i18n.N_("Turns PS3 disc images (.iso, zipped or not) into .ps3 folders, the layout RPCS3 installs updates"
                          " and DLC for. Checked before the image is deleted. Encrypted discs need Decrypt PS3 discs.")),
    Setting("ps3_decrypt", False,       # decrypt encrypted PS3 discs with the user's own disc keys (bios/ps3keys)
            row="ps3decrypt", label=_i18n.N_("Decrypt PS3 discs"), sub=_i18n.N_("Uses disc keys for games you own"),
            help=_i18n.N_("Decrypts PS3 discs with the disc keys of games you own: put them in bios/ps3keys or RomM's PS3 "
                          "firmware (none come with the app). A wrong key is never used.")),
    Setting("ps4_pkg", False,           # PS4 packages (.pkg), updates and DLC -> game folders (downloads Orbis when turned on)
            row="ps4pkg", label=_i18n.N_("Unpack PS4 packages"),
            help=_i18n.N_("Unpacks PS4 packages (.pkg) of your own games and homebrew, with their update and DLC, so shadPS4 can "
                          "start them. Packages from the PlayStation Store are locked to their console and can't be. Downloads "
                          "Orbis, a separate project, from its own GitHub page.")),
    Setting("cache_limit_mb", 1024,     # cover cache size cap; least recently used covers go first (0 = no cap)
            row="cachelimit", label=_i18n.N_("Cover cache limit"),
            sub=_i18n.N_("Least recently seen covers are removed first"),
            kind="choice", choices=CACHE_LIMITS_MB, effects=("cache_limit",),
            valid=_parses(int),
            help=_i18n.N_("How much space game covers may take. The least recently seen go first.")),
    Setting("download_hours", "any",    # "any", or "S-E" local hours (e.g. "1-7"): downloads only run then
            row="hours", label=_i18n.N_("Download hours"),
            sub=_i18n.N_("Only download in this window (e.g. overnight)"),
            kind="choice", choices=DOWNLOAD_HOURS, effects=("downloader", "wake"),
            valid=lambda v: v == "any" or parse_hours(v) is not None,
            help=_i18n.N_("Downloads only start inside this window, e.g. overnight; one still running pauses when it "
                          "closes. Download now in Activity skips the wait.")),
    Setting("background_downloads", True,  # keep downloading after the app exits
            row="bgdl", label=_i18n.N_("Keep downloading after exit"),
            sub=_i18n.N_("Finishes the queue while you play"),
            kind="onoff", effects=("remote_background",),      # (Receive games with the app closed needs it)
            help=_i18n.N_("When you leave RomM-o-Cera, the queue keeps going in the background, also while you play.")),
    Setting("download_speed", 0,        # MB/s cap for every download (0 = no cap); the lower of this and the one below counts
            row="speedall", label=_i18n.N_("Download speed limit"),
            sub=_i18n.N_("Leaves room for the rest of the house"),
            kind="choice", choices=SPEEDS,
            valid=_parses(lambda v: float(v or 0)),
            help=_i18n.N_("Caps downloads at this speed, in the app and in the background, so they don't take the "
                          "whole connection.")),
    Setting("speed_while_playing", 0,   # MB/s cap for background downloads while a game runs (0 = no cap)
            row="speed", label=_i18n.N_("Download speed while playing"),
            sub=_i18n.N_("Keeps online play and streaming smooth"),
            kind="choice", choices=SPEEDS,
            valid=_parses(lambda v: float(v or 0)),
            help=_i18n.N_("Caps background downloads while a game runs, so online play and streaming stay smooth.")),
    Setting("notify", True,             # EmulationStation popup when background downloads finish/fail
            row="notify", label=_i18n.N_("Popup when downloads finish"),
            sub=_i18n.N_("In EmulationStation, after you exit"),
            kind="onoff",
            help=_i18n.N_("A popup in EmulationStation when background downloads finish.")),
    Setting("notify_app", True,         # the app's "Ready: …" popups as downloads finish (failures always show)
            row="notifyapp", label=_i18n.N_("Popups in the app"),
            sub=_i18n.N_("As downloads finish; problems always show"),
            kind="onoff",
            help=_i18n.N_("A popup in RomM-o-Cera as each download finishes. Off, Activity and the top bar still show how "
                          "downloads are going, and a download that fails or needs you still says so.")),
    Setting("manuals", True,            # fetch the game's manual (PDF) from RomM for ES's manual viewer
            row="manuals", label=_i18n.N_("Download manuals"), sub=_i18n.N_("PDFs from RomM, in the game's menu in ES"),
            kind="onoff", effects=("downloader",),
            help=_i18n.N_("Brings each game's PDF manual from RomM; it opens from the game's menu in EmulationStation.")),
    Setting("restore_saves", True,      # a downloaded game with no save here gets the user's newest one from RomM (romm/saves.py)
            row="restoresaves", label=_i18n.N_("Bring my save from RomM"),
            sub=_i18n.N_("For a downloaded game with no save here"),
            kind="onoff", effects=("downloader",),
            help=_i18n.N_("A downloaded game with no save on this box gets your newest save for it from RomM, where "
                          "RomM's save is the very file this box's emulator reads. A save or save state already "
                          "here is never replaced. A game's Actions can bring one later.")),
    Setting("backup_saves", True,       # a save that changed on the box goes to the user's RomM (romm/savebackup.py)
            row="backupsaves", label=_i18n.N_("Back up my saves to RomM"),
            sub=_i18n.N_("After you play, as a new version"),
            kind="onoff", effects=("backup_saves",),
            help=_i18n.N_("After you play a game this app downloaded, its save goes to your RomM as a new version; nothing "
                          "there is replaced. For the systems Bring my save from RomM covers. Save states aren't sent. It "
                          "needs a token that may write saves: pairing by scanning a code gives one.")),
    Setting("send_screenshots", True,   # screenshots taken in a game go to the user's RomM (romm/shots.py)
            row="sendshots", label=_i18n.N_("Send my screenshots to RomM"),
            sub=_i18n.N_("After you play, to the game's page there"),
            kind="onoff", effects=("send_screenshots",),
            help=_i18n.N_("Screenshots you take while playing a game this app downloaded go to that game in your RomM, "
                          "where only you see them unless you share them. The ones here stay. It needs a token that may "
                          "write them: pairing by scanning a code gives one.")),
    # Settings → Metadata: what EmulationStation gets for a game (library.gamelist_entry)
    Setting("es_image", "screenshot",   # ES's big picture (<image>): the screenshot, or the box art
            row="esimage", label=_i18n.N_("Game image in ES"), sub=_i18n.N_("The big picture: screenshot or box art"),
            kind="choice", choices=("screenshot", "boxart"), effects=("downloader",),
            valid=lambda v: v in ("screenshot", "boxart"),
            help=_i18n.N_("The big picture EmulationStation shows for a game: RomM's screenshot, or its box art. The "
                          "small one stays the box art. RomM has a screenshot only when its config.yml scan: media: "
                          "stores them.")),
    Setting("es_video_mb", 50,          # a game's video clip from RomM, up to this many MB (0: none)
            row="esvideo", label=_i18n.N_("Videos"), sub=_i18n.N_("Game clips from RomM, up to a size"),
            kind="choice", choices=(0, 25, 50, 100), effects=("downloader",),
            valid=_parses(int),
            help=_i18n.N_("Brings each game's video clip from RomM, up to this size; a bigger one is left out. RomM "
                          "stores videos only when its config.yml scan: media: lists video.")),
    Setting("es_extra_art", True,       # the logo, title screen, 3D box, box back, fan art and cartridge too
            row="esextra", label=_i18n.N_("Extra art"), sub=_i18n.N_("Logo, title screen, 3D box, fan art…"),
            kind="onoff", effects=("downloader",),
            help=_i18n.N_("The game's logo, title screen, 3D box, box back, fan art and cartridge, for themes that show "
                          "them. RomM has them only when its config.yml scan: media: stores them.")),
    Setting("es_tags", True,            # region, languages and series (family) in the gamelist
            row="estags", label=_i18n.N_("Region, language and series"),
            sub=_i18n.N_("Flags and the game's family in ES"),
            kind="onoff", effects=("downloader",),
            help=_i18n.N_("Tells EmulationStation the game's region (its flag), languages and series, from RomM's "
                          "file-name tags and metadata.")),
    Setting("sound_style", "classic",   # how the clicks and chimes sound: one of SOUND_STYLES
            row="soundstyle", label=_i18n.N_("Sound style"), sub=_i18n.N_("How the clicks and chimes sound"),
            kind="choice", choices=SOUND_STYLES, effects=("sound_style",),
            valid=lambda v: v in SOUND_STYLES,
            help=_i18n.N_("The set of sounds the app makes: the clicks as you browse and the chimes of a popup. Classic "
                          "is how it always sounded. Each step plays the new style. Browsing sounds and Popup sounds, below, "
                          "set how loud they are.")),
    Setting("sounds", "normal",         # clicks as you browse: normal | quiet | off
            row="sounds", label=_i18n.N_("Browsing sounds"), sub=_i18n.N_("Clicks as you move and press"),
            kind="choice", choices=("normal", "quiet", "off"), effects=("sounds",),
            valid=lambda v: v in ("normal", "quiet", "off"),
            help=_i18n.N_("The clicks as you move around and press buttons: On, Quiet or Off. Popup sounds, below, has "
                          "the chimes.")),
    Setting("popup_sounds", "normal",   # a popup's chime (download ready, queued, failed): normal | quiet | off
            row="popupsounds", label=_i18n.N_("Popup sounds"), sub=_i18n.N_("Chimes when a popup shows"),
            kind="choice", choices=("normal", "quiet", "off"), effects=("popup_sounds",),
            valid=lambda v: v in ("normal", "quiet", "off"),
            help=_i18n.N_("The chime a popup makes when a download is ready, queued or failed. Off keeps the popups, "
                          "without a sound.")),
    Setting("collections_look", "cards",    # Collections: covers (three covers a tile) | cards (a mosaic and the name) | list
            row="colllook", label=_i18n.N_("Collections look"), sub=_i18n.N_("Covers, cards or a list"),
            kind="choice", choices=COLLECTION_LOOKS,
            valid=lambda v: v in COLLECTION_LOOKS,
            help=_i18n.N_("How the Collections screen shows your collections. Covers shows three of each one's covers, "
                          "ten to a screen; Cards a mosaic beside the whole name, six to a screen; List a row each, the "
                          "most at once. Actions on the Collections screen switches it too.")),
    Setting("home_collections", "recent",   # Home's Collections tab: recent (opened lately first) | favourites
            row="homecolls", label=_i18n.N_("Home collections"), sub=_i18n.N_("Which collections Home shows first"),
            kind="choice", choices=HOME_COLLECTIONS,
            valid=lambda v: v in HOME_COLLECTIONS,
            help=_i18n.N_("The order of the collections on Home's Collections tab. Recently opened puts the ones you "
                          "opened lately on this box first; Favourites first puts the ones you marked as favourites "
                          "in RomM first. The rest follow from A to Z.")),
    Setting("game_look", "list",       # every list of games: list (rows under the hero) | compact (more rows
            # under a short hero) | covers (10 across)
            row="gamelook", label=_i18n.N_("Game lists look"), sub=_i18n.N_("Rows, compact rows or covers"),
            kind="choice", choices=GAME_LOOKS,
            valid=lambda v: v in GAME_LOOKS,
            help=_i18n.N_("How lists of games show them. List: six rows under the focused game's description. "
                          "Compact: the same rows, twelve at a time, under its name alone. Covers: twenty covers. "
                          "Actions › View in a list switches it too.")),
    Setting("one_per_game", True,      # a platform's list and search results: one entry for RomM's versions of a game
            row="onepergame", label=_i18n.N_("One entry per game"),
            sub=_i18n.N_("A game's regions and versions show once"),
            kind="onoff",
            help=_i18n.N_("A game RomM has in several regions or versions shows once in a platform's list and in "
                          "search: the copy on this box, else the one RomM's region order picks. The others are "
                          "on its page. Collections and On this box list every copy.")),
    Setting("ratings", True,           # each game's rating from RomM (its average of the sources that score it)
            row="ratings", label=_i18n.N_("Game ratings"), sub=_i18n.N_("RomM's score out of 100, after a game's name"),
            kind="onoff",
            help=_i18n.N_("Shows RomM's rating after a game's name: a number out of 100 in a box, the average of the "
                          "scores your RomM has for it. A game's About tab lists each source's score. Your own "
                          "rating stays the stars on its page.")),
    Setting("text_size", "default",     # the app's text: default | large | xlarge (rbui/theme.py's TEXT_SCALES)
            row="textsize", label=_i18n.N_("Text size"), sub=_i18n.N_("Larger text for reading from the couch"),
            kind="choice", choices=TEXT_SIZES, effects=("text_size",),
            valid=lambda v: v in TEXT_SIZES,
            help=_i18n.N_("How big the app's text is. Large and Extra large are easier to read from across the room; "
                          "lists then show fewer rows at once. Covers keep their size.")),
    Setting("gpu", True,                # draw on the GPU when there is one (from the next start)
            row="gpu", label=_i18n.N_("Draw with the GPU"),
            sub=_i18n.N_("Smoother, above all at 4K; from the next start"),
            kind="onoff", valid=lambda v: isinstance(v, bool), effects=("gpu",),
            help=_i18n.N_("The graphics card draws the app, as often as the screen refreshes: 60 times a second on most "
                          "TVs, 120 where Batocera runs this app at 120 Hz. A box without one SDL can use draws on the "
                          "processor either way. Turn it off if the picture is wrong. Changes when the app starts next.")),
    Setting("max_fps", 0,               # the most frames a second the app draws; 0: no limit of its own
            row="maxfps", label=_i18n.N_("Frame rate limit"), sub=_i18n.N_("Fewer frames use less power"),
            kind="choice", choices=(0, 120, 60, 30),
            valid=lambda v: not isinstance(v, bool) and v in (0, 30, 60, 120),
            help=_i18n.N_("The most frames a second the app draws. Fewer use less power and leave more of the processor to "
                          "downloads. Best is a limit your screen's rate is a multiple of, such as 60 on a 120 Hz screen.")),
    Setting("frame_counter", "off",     # a counter in the corner: off | fps | profiler
            row="framecounter", label=_i18n.N_("Frame counter"), sub=_i18n.N_("How fast the app draws, in the corner"),
            kind="choice", choices=("off", "fps", "profiler"),
            valid=lambda v: v in ("off", "fps", "profiler"),
            help=_i18n.N_("Frames shows how many frames a second the app draws. Details adds how long one takes and what "
                          "the time goes on, with a graph of the last 120. A screen where nothing moves is drawn a few times a "
                          "second only; Details keeps it at the full rate.")),
    Setting("language", "en",           # the language the app speaks: a code of i18n.LANGUAGES
            row="language", label=_i18n.N_("Language"), sub=_i18n.N_("The language of the app's own text"),
            kind="choice", choices=_i18n.LANGUAGE_CODES, effects=("language",),
            valid=lambda v: v in _i18n.LANGUAGE_CODES,
            help=_i18n.N_("The app's menus and messages in your language. Game names, descriptions and platform names "
                          "come from RomM as they are. Spotted a wrong translation? The Translating page of the "
                          "documentation says how to fix it.")),
    Setting("theme", "default",         # colours: a THEMES key (rbui/theme.py), e.g. default, xbox_oled, synthwave
            row="theme", label=_i18n.N_("Theme"), sub=_i18n.N_("Colours for the whole app, previewed live"),
            help=_i18n.N_("Colours for the whole app. {A} shows every theme, previewed live: {A} keeps one, {B} goes back, "
                          "{Y} picks its OLED version. Left and right step through them here.")),
    Setting("update_channel", "stable",  # stable: releases only; nightly: also the nightly build
            row="channel", label=_i18n.N_("Update channel"), sub=_i18n.N_("Stable releases, or nightly builds"),
            kind="choice", choices=("stable", "nightly"), effects=("update_channel",),
            valid=lambda v: v in ("stable", "nightly"),
            help=_i18n.N_("Stable gets tested releases. Nightly also gets builds of the newest changes: fixes sooner, less "
                          "tested.")),
    Setting("theme_auto", False,        # True: a PlayStation / Xbox / Nintendo pad picks the theme made for it
            row="themeauto", label=_i18n.N_("Match theme to controller"),
            sub=_i18n.N_("Follows a PlayStation, Xbox or Nintendo pad"),
            kind="onoff", valid=lambda v: isinstance(v, bool),
            help=_i18n.N_("A PlayStation, Xbox or Nintendo controller shows the theme made for it instead of yours. High "
                          "contrast and Custom are always kept.")),
    # Settings → Theme → Custom: the player's own theme, every colour made from these four (rbui/theme.py's
    # custom_palette); "theme": "custom" uses it
    Setting("theme_custom_accent", 195,     # the accent's hue in degrees (0 red, 120 green, 240 blue)
            valid=lambda v: type(v) is int and 0 <= v < 360),
    Setting("theme_custom_tint", 225,       # the hue the backgrounds and greys lean toward, degrees
            valid=lambda v: type(v) is int and 0 <= v < 360),
    Setting("theme_custom_strength", 30,    # how far they lean, 0 (neutral grey) to 100
            valid=lambda v: type(v) is int and 0 <= v <= 100),
    Setting("theme_custom_mode", "dark",    # dark | oled (pure black) | light
            valid=lambda v: v in ("dark", "oled", "light")),
    Setting("platform_map", {},         # per-slug overrides of PLATFORM_MAP (null hides)
            valid=_parses(lambda v: dict(v or {}))),
    Setting("notes_seen", "",           # the version whose release notes What's new last showed
            valid=lambda v: isinstance(v, str)),
    Setting("welcome_seen", False,      # the first-run Welcome was finished or put off (Later)
            valid=lambda v: isinstance(v, bool)),
)
SETTING = {s.key: s for s in SETTINGS}
DEFAULT_CONFIG = {s.key: s.default for s in SETTINGS}     # a plain dict: old workers and tests read it


# config.json carries "config_version" (written last). A file without it is
# version 1: every file saved before the key existed.
CONFIG_VERSION = 2
RENAMED = {}               # old config.json key -> its new name; load_config moves the value over
_logged_once = set()


def log_once(key, msg):
    """log(msg) the first time this process sees key (workers load the config per disc)."""
    if key not in _logged_once:
        _logged_once.add(key)
        _core.log(msg)


def text_size(cfg):
    """The text size the app draws at: ROMM_BROWSER_TEXT_SIZE (the screenshot harness), else
    the setting."""
    forced = os.environ.get("ROMM_BROWSER_TEXT_SIZE")
    return forced if forced in TEXT_SIZES else config_value(cfg, "text_size")


def config_value(cfg, key):
    """cfg[key], or its default when cfg (a partial dict, or None) doesn't have it."""
    return (cfg or {}).get(key, DEFAULT_CONFIG[key])


# Environment overrides (handy for testing / other launchers); config.json wins
# for anything the Settings screen saves, env wins over both when set.
ENV_OVERRIDES = {"ROMM_URL": "url", "ROMM_TOKEN": "token", "ROMM_VERIFY_TLS": "verify_tls"}


def parse_hours(v):
    """(start, end) hours from "S-E", or None for any time."""
    try:
        a, b = (int(x) for x in str(v).split("-"))
        if 0 <= a < 24 and 0 <= b <= 24 and a != b:
            return a, b % 24
    except ValueError:
        pass
    return None


def hours_label(v):
    hb = parse_hours(v)
    if not hb:
        return _i18n.tr("Any time")

    def h(x):
        if x == 0:
            return _i18n.tr("midnight")         # i18n: the hour 0:00, where download hours start or end ("midnight – 6 am")
        if x == 12:
            return _i18n.tr("noon")             # i18n: the hour 12:00, where download hours start or end
        hour = {"h12": x % 12 or 12, "h24": x}
        if x < 12:
            # i18n: an hour of the day, where download hours start or end ("1 am – 7 am"). Also given:
            #   %(h24)d, the same hour from 0 to 23: a language that writes 24-hour time translates this
            #   as "%(h24)d:00" (or "%(h24)d h").
            return _i18n.tr("%(h12)d am") % hour
        return _i18n.tr("%(h12)d pm") % hour    # i18n: the same as "%(h12)d am", after noon. Also given: %(h24)d, 13 to 23
    # a range of hours: "1 am – 7 am"
    return _i18n.tr("%(start)s – %(end)s") % {"start": h(hb[0]), "end": h(hb[1])}    # i18n: a range of hours: "1 am – 7 am"


def in_download_hours(cfg, now=None):
    hb = parse_hours(config_value(cfg, "download_hours"))
    if not hb:
        return True
    hr = time.localtime(now).tm_hour
    a, b = hb
    return a <= hr < b if a < b else (hr >= a or hr < b)


def auto_chd_threads(n=None):
    """chdman runs only while no game is up, at nice 19. Plenty of threads
    (6+): leave 2 for EmulationStation and the system. Few (3-5, e.g. a Pi
    or a small handheld): leave 1 — 2 would halve the work for little gain.
    1-2 threads: 1."""
    n = n or _core.cpu_threads()
    if n >= 6:
        return n - 2
    if n >= 3:
        return n - 1
    return 1


def chd_threads(cfg):
    v = config_value(cfg, "chd_threads")
    try:
        v = int(v)
    except (TypeError, ValueError):
        return auto_chd_threads()
    return max(1, min(v, _core.cpu_threads()))


def chd_low_memory(cfg):
    """True: compress CDs without FLAC (cdlz,cdzl). Default: on for low-RAM boxes."""
    v = config_value(cfg, "chd_low_memory")
    if isinstance(v, bool):
        return v
    return _core.low_ram()


def norm_verify(v):
    """verify_tls -> True | False | CA-bundle path. Only an explicit off value
    disables verification; anything odd (null, "", 0, typos of booleans) is
    treated as ON so a malformed config can't silently drop TLS checks."""
    if v is False:
        return False
    if isinstance(v, str):
        t = v.strip()
        if t.lower() in ("0", "false", "no", "off"):
            return False
        if t.lower() in ("", "1", "true", "yes", "on"):
            return True
        return t                      # a CA-bundle path
    return True


def tls_choices(cfg):
    """What Verify TLS certificate steps through: on, off, and the CA bundle last used, if any."""
    cur = norm_verify(cfg.get("verify_tls", True))
    ca = cur if isinstance(cur, str) else (cfg.get("verify_tls_ca") or "")
    return [True, False] + ([ca] if ca else [])


def set_verify(cfg, value):
    """Sets verify_tls, remembering the CA bundle in verify_tls_ca when leaving it (so it can
    be picked again)."""
    cur = norm_verify(cfg.get("verify_tls", True))
    if isinstance(cur, str):
        cfg["verify_tls_ca"] = cur
    cfg["verify_tls"] = value


def step_verify(cfg, step):
    """Verify TLS certificate one choice left (-1) or right (+1), wrapping."""
    cycle = tls_choices(cfg)
    cur = norm_verify(cfg.get("verify_tls", True))
    i = next((k for k, v in enumerate(cycle) if v == cur), 0)
    set_verify(cfg, cycle[(i + step) % len(cycle)])


def clean_server_url(v):
    """A typed server address as the app keeps it: https:// added when there's no scheme,
    no trailing slash. Raises RommError for one carrying user:password@."""
    v = (v or "").strip()
    if v and "://" not in v:
        v = "https://" + v
    if url_has_userinfo(v):
        raise _core.RommError(_i18n.tr("Leave user:password out of the URL — the token is the login"))
    return v.rstrip("/")


def env_configured():
    """The server and token come from the environment (another launcher): no first-run Welcome."""
    return bool(os.environ.get("ROMM_URL") and os.environ.get("ROMM_TOKEN"))


def url_has_userinfo(url):
    return bool(urllib.parse.urlsplit(url or "").username)


def display_url(url, mask="***@"):
    """URL for the screen: never shows user:password@ (the token is the login); mask="" drops
    it altogether (a QR code's address)."""
    u = urllib.parse.urlsplit(url or "")
    if u.username or u.password:
        host = u.hostname or ""
        if u.port:
            host += ":%d" % u.port
        url = urllib.parse.urlunsplit((u.scheme, mask + host, u.path, u.query, u.fragment))
    return url


def _read_config_file():
    """config.json's object, or None when there's none (or it can't be opened).
    Raises ValueError when it isn't a readable JSON object. One being written
    (save_config_aside) is there already, for all in this process."""
    want = _aside["want"]
    return copy.deepcopy(want[0]) if want is not None else _config_on_disk()


def _config_on_disk():
    try:
        with open(_core.CONFIG_PATH) as f:
            data = json.load(f)
    except OSError:
        return None
    if not isinstance(data, dict):
        raise ValueError("not an object")
    return data


def _migrate_config(data):
    """A config.json of any version, with its keys under today's names. Runs on
    every load: a rollback to an older release saves without config_version, so
    the next start migrates again (a rename only fills a key that isn't there).
    A newer release's file loads as it is."""
    data.pop("config_version", None)
    for old, new in RENAMED.items():
        if old in data:
            v = data.pop(old)
            if new not in data:
                data[new] = v
                log_once("renamed " + old, "config.json: %s is now %s" % (old, new))
    if data.get("sounds") == "clicks":      # v0.15.4's Clicks only: the clicks on, the chimes off
        data["sounds"] = "normal"
        data.setdefault("popup_sounds", "off")
    return data


def _check_config(data):
    """Drops values the app can't use (the wrong type), so their default
    applies; each key is logged once per process. Only values the app already
    read as the default, or that broke it, are dropped: an on/off key keeps
    whatever it holds ("false" is on, as it always was)."""
    for k in list(data):
        st = SETTING.get(k)
        if st and st.valid and not st.valid(data[k]):
            log_once("invalid " + k, "config.json: %s isn't usable (%s); using the default"
                     % (k, type(data[k]).__name__))
            del data[k]
    return data


def _from_env():
    """{key: value} the environment sets (ENV_OVERRIDES), as load_config reads them."""
    out = {}
    for env, key in ENV_OVERRIDES.items():
        v = os.environ.get(env)
        if v:
            out[key] = norm_verify(v) if key == "verify_tls" else v.strip() if key == "token" else v
    return out


def load_config():
    cfg = dict(DEFAULT_CONFIG)
    try:
        data = _read_config_file()
    except ValueError:
        _core._keep_unreadable(_core.CONFIG_PATH)
        data = None
    if data is not None:
        cfg.update(_check_config(_migrate_config(data)))
    cfg.update(_from_env())
    cfg["verify_tls"] = norm_verify(cfg.get("verify_tls", True))
    cfg["token"] = (cfg.get("token") or "").strip()
    _i18n.set_language(cfg["language"])
    return cfg


def config_unreadable():
    """True when config.json exists but isn't a readable JSON object."""
    try:
        _config_on_disk()
    except ValueError:
        return True
    return False


def reset_config():
    """Start over from the defaults (the unreadable file is kept beside it)."""
    _core._keep_unreadable(_core.CONFIG_PATH)
    save_config(dict(DEFAULT_CONFIG), force=True)
    _core.log("config.json reset to defaults")


def save_config(cfg, force=False):
    """Persist the user-editable keys (atomic, 0600: it holds the token).
    Refuses (ConfigUnreadable) to write over a config.json that can't be read,
    unless force (reset_config)."""
    with _aside_lock:
        with _aside_state:
            _aside["want"] = None                # (older than this one)
        _write_config(cfg, force)


# A change in Settings is written by a thread of its own: the write is made sure to be on the card
# (fsync), which takes a slow one half a second with the screen standing still. Until it's written,
# this process reads what it will be (_read_config_file); a helper process is started after config_settle().
_aside = {"want": None, "busy": False}
_aside_lock = threading.Lock()                   # one write at a time
_aside_state = threading.Lock()                  # _aside's own


def save_config_aside(cfg, failed):
    """save_config(cfg) in the background; one asked for while another is written goes after it, only
    the newest. failed(e), from the thread that wrote it: it couldn't be saved (ConfigUnreadable, OSError)."""
    keep = copy.deepcopy({k: cfg[k] for k in DEFAULT_CONFIG if k in cfg})
    with _aside_state:
        _aside["want"] = (keep, failed)
        if _aside["busy"]:
            return
        _aside["busy"] = True
    try:
        threading.Thread(target=_write_asides, name="save-config", daemon=True).start()
    except RuntimeError:                         # (a box out of threads: here and now, then)
        with _aside_state:
            _aside["busy"] = False
        config_settle()


def _write_asides():
    while True:
        config_settle()
        with _aside_state:
            if _aside["want"] is None:
                _aside["busy"] = False
                return


def config_settle():
    """What save_config_aside was given is on disk when this returns (or couldn't be put there): written
    here when no thread has got to it yet, so it waits for none. At exit too, however the app ends."""
    while True:
        with _aside_lock:
            want, err = _aside["want"], None
            if want is None:
                return
            try:
                _write_config(want[0])
            except Exception as e:               # noqa: BLE001 — said, and never tried for ever
                err = e
            with _aside_state:
                if _aside["want"] is want:       # (else a newer one came in: that one next)
                    _aside["want"] = None
        if err is not None:
            want[1](err)


atexit.register(config_settle)


def _write_config(cfg, force=False):
    if not force and config_unreadable():
        _core._keep_unreadable(_core.CONFIG_PATH)
        raise _core.ConfigUnreadable("config.json can't be read; not saving over it")
    os.makedirs(_core.DATA_DIR, exist_ok=True)
    keep = {k: cfg[k] for k in DEFAULT_CONFIG if k in cfg}
    env = _from_env()
    if env:                    # ROMM_URL / ROMM_TOKEN values never land in the file: it keeps its own
        try:
            before = _config_on_disk() or {}
        except ValueError:
            before = {}
        for key, v in env.items():
            if keep.get(key) == v:
                keep.pop(key)
                if key in before:
                    keep[key] = before[key]
    keep["config_version"] = CONFIG_VERSION
    _core.atomic_write_json(_core.CONFIG_PATH, keep, mode=0o600, indent=1)


def cache_limit_bytes(cfg):
    try:
        mb = int(config_value(cfg, "cache_limit_mb"))
    except (TypeError, ValueError):
        mb = DEFAULT_CONFIG["cache_limit_mb"]
    return max(0, mb) << 20


def keep_free_bytes(cfg):
    """Space downloads and conversions must leave free (Settings, default 20 GB)."""
    v = config_value(cfg, "keep_free_gb")
    try:
        return max(0, int(float(v) * (1 << 30)))
    except (TypeError, ValueError, OverflowError):    # OverflowError: inf, or a value too big for float
        return DEFAULT_CONFIG["keep_free_gb"] << 30
