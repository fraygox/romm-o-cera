# RomM-o-Cera — a RomM client for Batocera

A controller-driven app that runs **on a Batocera box**: browse and search a
[RomM](https://github.com/rommapp/romm) library from the couch and download
games straight into the right `/userdata/roms/<system>/` folder — extracted,
optionally CHD-compressed, with EmulationStation metadata and cover art.

Runs on **Batocera 43 and 44** (pygame 2.6; Python 3.12 on 43, 3.14 on 44)
and is tested against **RomM 5.5** (5.3 and 5.4 work too). Draws natively at any resolution, 720p to 4K.

> **Use it with care.** RomM-o-Cera is a hobby project with one author and few
> users so far. It downloads, unpacks, converts and deletes files on your box:
> keep a backup of anything you can't replace, and please
> [report problems](https://github.com/fraygox/romm-o-cera/issues/new?template=problem.yml)
> ([what to send](docs/reporting-a-problem.md)).
>
> **Your own games only.** RomM-o-Cera does not include, link to or provide any
> games, BIOS files, firmware or keys. It only talks to the RomM server you run,
> with the games you put on it. Anything a system needs to run — BIOS files,
> firmware, disc or title keys — you must provide yourself, from hardware and
> games you own.

![Home: recently added shelf](screenshots/home.png)

| | |
|---|---|
| ![Platforms](screenshots/platforms.png) | ![A platform's games](screenshots/game-list.png) |
| ![List menu: filters, pick, download all](screenshots/menu.png) | ![Search](screenshots/search.png) |
| ![Collections: download a whole collection](screenshots/collections.png) | ![Activity: queue, unpacking, waiting for space](screenshots/downloads.png) |
| ![Conversions: CHD and RVZ in the background](screenshots/conversions.png) | ![Settings in sections, with help](screenshots/settings.png) |
| ![On this box](screenshots/on-this-box.png) | ![Manage a game on the box](screenshots/manage.png) |
| ![Free up space](screenshots/free-up.png) | ![Compress games already on the box, one system at a time](screenshots/compress.png) |
| ![Credits and licenses](screenshots/credits.png) | |
| ![Music: your RomM soundtracks on shelves you can regroup](screenshots/music.png) | ![A soundtrack playing in the app](screenshots/music-playing.png) |
| ![Signing in: scan a code, approve the box in RomM](screenshots/pair.png) | ![Sounds: a style for the clicks and chimes](screenshots/sounds.png) |

<sub>Screenshots come from `tools/mock_romm.py`: freely distributed homebrew /
open-source games plus invented "lorem ipsum" titles, with generated covers.</sub>

## What it does

- **Find something to play from the couch.** Browse your RomM library by
  platform, collection, recently added or **Recommended for you**, search it
  with an on-screen keyboard, filter a list to games for **2+, 3+ or 4+
  players**, or let **Game night** roll one for tonight's players (and roll
  again if you don't fancy it). Your RomM **Backlog** downloads in one go,
  what fits first. A game's rom hacks, translations and other versions are
  listed on its page, each named for what it is.
  → [Browsing and downloading](docs/browsing-and-downloading.md)
- **In your language.** The app's own text comes in English, French, Spanish,
  Brazilian Portuguese, German, Italian, Polish, Russian, Japanese,
  Simplified Chinese and Korean: Welcome asks first, and Settings → Appearance
  has it later. A game name in any script RomM holds is shown and saved
  safely. The translations are new and not yet checked by native speakers:
  corrections are welcome. → [Translating](docs/translating.md)
- **Download and play.** A game lands in the right `/userdata/roms/<system>/`
  folder, unpacked, checked against RomM's checksums, with its cover,
  description and manual in EmulationStation. **Play now** starts it as soon
  as it's ready. Multi-disc games become one playlist entry.
- **Send a game from RomM's web page.** Sign the box in by scanning a code,
  and it shows up under **Install on device** in RomM (5.4 or newer): pick a
  game there and it downloads on the box, whether the app is open or not.
  → [Connecting to RomM](docs/connecting.md#sending-a-game-from-romm)
- **Keep a collection on the box.** Mark a RomM collection (a smart one too)
  and the games you add to it later download by themselves.
  → [Keeping a collection on this box](docs/browsing-and-downloading.md#keeping-a-collection-on-this-box)
- **Queue as much as you like.** Whole lists and collections at once, picked
  several at a time in any list. Downloads resume, keep going after you exit
  and while you play, wait for space instead of filling the drive (counting
  what each zip really unpacks to), and can be kept to overnight hours.
- **Keep the box tidy.** One menu shows how the box is doing: delete games
  (saves are kept), see where the space went and free some up, clean up
  leftovers, fetch missing BIOS files from RomM, and check for damaged or
  cut-short games and replace them. → [On this box](docs/on-this-box.md)
- **Your games' music.** RomM's soundtracks on shelves you can group by
  system, game genre, composer, decade or name, with search. Play them in the
  app while you browse, or have EmulationStation play them as its menu music:
  your RomM favourites, playlists, the games on the box, or mixes by genre,
  artist, platform and decade. → [Music](docs/music.md)
- **Save space without losing anything.** Disc games are compressed in the
  background, lossless and verified: CHD for CD systems, PS2 and PSP; RVZ
  for GameCube, Wii and Triforce; squashfs for Xbox; .zcci for 3DS; .zar for Xbox
  360; .wux for Wii U, or .wua with your own disc keys. Games already on the
  box can be compressed too. → [Disc compression](docs/disc-compression.md),
  [Wii U games](docs/wiiu.md)
- **PS3 games as game folders** RPCS3 boots and updates; encrypted discs
  use disc keys for games you own, which you provide (off by default). On
  Batocera 44, PSN games and a game's update and DLC are installed into
  RPCS3 for you.
  → [PS3 games](docs/ps3.md)
- **Switch games for Eden**, on a box that has it: a game's update and DLC
  come from RomM with it and Eden loads them, and an `.nsz` or `.xcz`
  Eden can't start is rewritten so it does. Your own `prod.keys` and
  `title.keys` can come from your RomM too; none come with the app.
  → [Switch games](docs/switch.md)
- **PS4 system modules for shadPS4**, unpacked from a zip in your RomM to where
  it looks for them. They're your own, from your console; none come with the app.
  → [PS4 system modules](docs/on-this-box.md#ps4-system-modules)
- **Make it yours.** Button labels match your controller (Xbox, PlayStation,
  Nintendo) or keyboard; 26 colour themes in a picker that previews them
  live, OLED versions, a Custom theme of your own colours, or a theme that
  follows your controller. Text comes in three sizes for the couch, and game
  lists show as rows, compact rows or covers. Touch screens and mice work too.
  → [Themes](docs/themes.md), [Controls](docs/controls.md)
- **Looks after itself.** Settings explain themselves and a QR code opens
  this documentation on your phone; updates install from the box (Stable or
  Nightly), restart the app by themselves and can be undone in one step.
  → [Settings](docs/settings.md)

All the details are on the **[documentation site](https://fraygox.github.io/romm-o-cera/)**
(the same pages are in [docs/](docs/README.md)).

## Install

### 1. Make a RomM token

In RomM, log in as the user whose library the box should see (a Viewer-level
user is enough). Go to **Profile → Client API Tokens**, create a token with these
scopes, and copy the token (`rmm_…`). The app reads your library from RomM and never
changes it. Add `roms.user.write` and it also tells RomM what you played on the box
(RomM 5.5 or newer; Settings → RomM server → Tell RomM what I play turns that off).
Add `assets.write` and the saves you make on the box are backed up to RomM as new
versions, and the screenshots you take in a game go to its page there (each has a
switch under Settings → Downloads).

```
me.read  roms.read  platforms.read  assets.read  collections.read  firmware.read  roms.user.read
```

Pairing by scanning a code (step 3) asks RomM for the scopes itself, that one included.

### 2. Put the app on the box

Pick one:

- **One line over SSH** (root password is `linux` unless you changed it):
  ```sh
  curl -fsSL https://github.com/fraygox/romm-o-cera/releases/latest/download/install.sh | sh
  ```
- **No SSH:** download `romm-o-cera.zip` from the
  [latest release](https://github.com/fraygox/romm-o-cera/releases/latest) and
  copy its `rommbrowser` folder to `\\BATOCERA\share\roms\pygame\` (the
  box's network share).
- **From a clone** (developers): `ROMM_URL=… ROMM_TOKEN=… ./deploy.sh <box-ip>`
  also writes the config for you ([variables](docs/settings.md#deploysh-installing-from-a-clone)).

### 3. First launch

On the box:

1. **Main Menu → Game Settings → Update Gamelists**, so RomM-o-Cera shows up
   under **Pygame**.
2. Open **Pygame → RomM-o-Cera**. A new box opens on **Welcome**: pick your
   language, type your RomM's address and press Start.
3. Scan the code it shows with your phone and approve the box in RomM (or
   press Y and type the code from RomM's **Pair device** button; or, under
   **Advanced**, type a token). All of it is in **Settings** too:
   see [Connecting to RomM](docs/connecting.md).

Back on the home screen, your platforms load. **Hotkey + Start** exits.

Plain HTTP, self-signed certificates and auth proxies:
[Connecting to RomM](docs/connecting.md).

### Updating

On the box: **Settings → Updates**. It downloads the latest release from
GitHub, checks it against the release's SHA256SUMS, confirms every file stays
inside the app folder and compiles, then swaps it in (in one step where the
drive allows it, so a power cut can't leave you without the app) and keeps the
previous version ("Go back to the previous version" appears below Updates).
The app then closes and starts again as the new version by itself, without
going back to EmulationStation's menus; downloads pause for that moment and
carry on.
Re-running the install one-liner works too, and puts back an app folder that
went missing. Your config, queue and logs are never touched.

**Update channel** (Settings, Updates): *Stable* gets releases. *Nightly* also
gets builds of the newest changes as they land: fixes sooner, less tested.
Press Updates to get the newest one now. A nightly shows the day it was built
(What's new: "Built", Settings: its date), not its base release's. Back on Stable you keep the nightly
until a release is newer. From the shell, `… install.sh | VERSION=nightly sh`
installs the newest nightly and sets the channel to Nightly, so the box keeps
following it.

## Documentation

Easiest to read on the **[documentation site](https://fraygox.github.io/romm-o-cera/)**, with search.

| | |
|---|---|
| [Browsing and downloading](docs/browsing-and-downloading.md) | finding games, other versions of a game, Game night, Backlog, filters, Play now, the queue, space, download hours, game info |
| [Music](docs/music.md) | RomM soundtracks played in the app and as menu music: sources, mixes, space |
| [On this box](docs/on-this-box.md) | installed games, games from elsewhere, space, compressing what's here, BIOS, PS4 system modules, Check games, conversions, game info |
| [Disc compression](docs/disc-compression.md) | CHD, RVZ, Xbox, 3DS, Xbox 360, Wii U, converting a library you already have |
| [PS3 games](docs/ps3.md) | `.ps3` game folders, encrypted discs, where disc keys go (`bios/ps3keys`), keys in RomM |
| [Wii U games](docs/wiiu.md) | `.wud`, `.wux` and `.wua`, the two Wii U switches, disc keys, updates and DLC |
| [Switch games](docs/switch.md) | what the box needs, Eden and the Switch add-on, your own keys from your RomM (none come with the app), `.nsz` and `.xcz`, updates and DLC |
| [Settings](docs/settings.md) | every setting and `config.json` key, resetting settings |
| [Themes](docs/themes.md) | the theme picker, every theme, your own Custom theme, matching your controller |
| [Connecting to RomM](docs/connecting.md) | HTTPS, certificates, network share, auth proxies |
| [Controls](docs/controls.md) | controller, keyboard, touch and mouse, every screen's buttons |
| [Reporting a problem](docs/reporting-a-problem.md) | what to send (the problem form asks for it): the version, the log and how to get it, a controller's lines in it, a folder's files |
| [Development](docs/development.md) | no-box development, screenshots, the docs site, releasing, tool builds, tests, files |
| [Translating](docs/translating.md) | the app's languages, fixing or adding a translation |

## Credits

RomM-o-Cera uses or downloads: Dolphin's **dolphin-tool** (GPL-2.0-or-later,
optional download; its license, the licenses of code it bundles and its
exact source are on the same GitHub release), **extract-xiso** (BSD-style license;
this product includes software developed by in <in@fishtank.com>) and
**ZArchive**'s `zarchive` (MIT-0, with **zstd**, BSD-3-Clause), an optional download
for Xbox 360 to .zar whose licenses and source are on the `xbox360-tools` release,
**wuatool**, built on **Cemu**'s disc code (MPL-2.0) with ZArchive, zstd and OpenSSL
(Apache-2.0), an optional download for Wii U to .wux and Decrypt Wii U discs whose licenses and source are
on the `wiiu-tools` release,
**chdman** from MAME (BSD-3-Clause /
GPL-2.0-or-later), **pygame**/**SDL** (LGPL-2.1 / zlib), **Requests**
(Apache-2.0) and **7-Zip** (LGPL-2.1) as shipped by Batocera, and the
**Rubik** font (OFL-1.1). It runs on **Batocera.linux** and talks to **RomM**
(AGPL-3.0). The full list is in Settings → Credits and licenses.

The screenshots show real homebrew games by their authors, published under open
licenses (MIT, zlib, GPL, CC0, CC-BY and others): their names, title screens and
screenshots, shown in a stand-in RomM library next to invented filler titles. Every game,
its author, license and source is listed in
[tools/mock_assets/CREDITS.md](tools/mock_assets/CREDITS.md). RomM-o-Cera itself
provides no games.

## License

GPL-3.0-or-later — see [LICENSE](LICENSE). The bundled Rubik font is © The
Rubik Project Authors, under the SIL Open Font License
([fonts/OFL-Rubik.txt](fonts/OFL-Rubik.txt)); the fixed-width DejaVu Sans Mono that
walkthroughs are shown in is under the Bitstream Vera licence
([fonts/LICENSE-DejaVu.txt](fonts/LICENSE-DejaVu.txt)). Game names in the demo library are
freely distributed homebrew / open-source titles credited to their authors
(descriptions written for the mock) or invented placeholders.
