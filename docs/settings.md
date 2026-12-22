# Settings

**Settings** is on the home screen. It opens on a hub: one row a section
(RomM server, Controller, Downloads, Metadata, Disc compression, Appearance,
Sounds, Performance, Help, Updates), each with its state beside it (the server address, the download
hours, how many converters are on…), and the column on the right lists every
setting in the selected section with its current value. **A** opens a section
on its own screen: the sections become a row of tabs along the top, and the
column beside the rows explains the selected setting and says its default.
There **A** changes a setting (or opens it), **left/right** step through its
choices, **L/R** go to the previous or next section (tapping a tab opens
that section), and **B** goes back to
the hub (Start goes Home from anywhere). Everything is saved to
`/userdata/system/romm-browser/config.json` straight away.

The rows that aren't a setting do something when you press A:

**RomM server**

- **Pair with RomM** signs the box in with the short code RomM shows when
  you press Pair device on a client API token, instead of typing the token: see
  [Connecting](connecting.md#signing-in-pair-with-a-code). It stores the token
  in `token`.
- **Pair by scanning a code** signs the box in without typing: it shows a QR
  code, you approve the box in RomM on your phone, and RomM gives the box a
  token of its own (RomM 5.4 or newer): see
  [Connecting](connecting.md#signing-in-scan-a-code). It stores the token in
  `token` and the box's device in `device_id`.
- **Install from RomM's web page** takes the games you send to this box with
  **Install on device** in RomM: see
  [Sending a game from RomM](connecting.md#sending-a-game-from-romm). It needs
  the box paired by scanning a code.
- **Hear from RomM at once** keeps one connection open from the box to RomM,
  so a game you send starts within a second or two. Off, the box asks RomM
  every 30 seconds instead, as it also does when that connection can't be
  kept. On by default; it does nothing without Install from RomM's web page.
- **Receive games with the app closed** takes the games sent from RomM while
  the app is closed too: a small helper, started with the box as a Batocera
  service, hears of them and downloads them as the app does after you leave
  it. On by default; it needs Install from RomM's web page and **Keep
  downloading after exit** on: see
  [With the app closed](connecting.md#with-the-app-closed).
- **Tell RomM what I play** sends your RomM, after you play a game the app
  downloaded, which game it was, when and for how long, so RomM's last played
  and play sessions show it: see
  [What the box tells RomM](connecting.md#what-the-box-tells-romm). On by
  default. When the box's token isn't allowed to, the row says to pair again
  by scanning a code.
- **Test connection** asks RomM for its platform list right now and says how
  many platforms it found, or why it couldn't.

**Downloads**

- **Arcade games go to** switches where RomM's arcade platform lands:
  `roms/fbneo` (forgiving about romset versions) or `roms/mame` (needs exact
  sets). RomM 5.5's per-emulator arcade platforms go where their name says:
  `mame` and `mame-advmame` to `roms/mame`, `fbneo` and `fba` to `roms/fbneo`.

The other rows are settings, each explained beside the list when it's selected
and listed with its key under [`config.json`](#configjson): among them
**Confirm button** and **Button labels** (Controller), **Download speed
limit**, **Download speed while playing**, **Popup when downloads finish** (in
EmulationStation, after you leave) and **Popups in the app** (Downloads), and
**Cover cache limit** (Performance).

**Sounds**

- **Sound style** picks the set of sounds the app makes, the clicks and the
  chimes together: Classic (the sounds it always had, and the default),
  Arcade (an 8-bit cabinet), Wood (knocks on wooden blocks), Glass (bells
  that ring on), Deep (low, round tones) or Laser (sliding chirps). Each step
  plays the style you land on. Every style is as loud as Classic.
- **Browsing sounds** (the clicks as you move and press) and **Popup sounds** (the chime a
  popup makes when a download is ready, queued or failed) are each On, Quiet
  or Off on its own, whatever the style.

**Metadata**

What the app tells EmulationStation about a game, when it downloads one and
with **Fill in game info** ([what goes where](browsing-and-downloading.md#game-info-in-emulationstation)).
RomM has a piece of media only when its `config.yml` lists it under
`scan: media:` and the game was scanned since; what it doesn't have is left out.

- **Game image in ES**: the big picture EmulationStation shows for a game is
  RomM's screenshot (the default; the cover when it has none) or its box
  art. The small picture (the Box view) stays the box art either way.
- **Videos**: the game's video clip, up to 25, 50 (the default) or 100 MB, or
  Off. A clip over the size is left out, and the game doesn't count as
  incomplete for it afterwards (raising the size brings it next time).
- **Extra art**: the logo, title screen, 3D box, box back, fan art and
  cartridge picture, for themes that show them. On by default.
- **Region, language and series**: the game's region (EmulationStation shows
  its flag), languages and series (its "family"), from RomM's file-name tags
  and metadata. On by default.
- **Download manuals**: the game's PDF manual, in its menu in EmulationStation.
- **Fill in game info** opens the same dialog as On this box: what RomM has
  for games already here, on every system ([On this box](on-this-box.md#fill-in-game-info)).

Turning something off here doesn't remove what EmulationStation already has.

**Performance**

- **Clear cover cache** deletes every cached cover (the row shows how much
  they take); they download again as you browse.

**Help**

- **Documentation** shows a QR code for this documentation beside the
  list; point your phone's camera at it to open the site. Confirm
  shows the code full size, for a far couch.
- **BIOS files** opens the BIOS check: what each system needs, what's
  missing, and what your RomM can fill in.
- **Credits and licenses** lists the software RomM-o-Cera is built on or
  downloads, and its licenses.
- **Reset settings** puts every setting back to its default, including the
  server address and token. The old file is kept beside it as
  `config.json.bad-<date>`, so nothing is lost.

**Updates**

- **Update channel** picks Stable (tested releases) or Nightly (also builds
  of the newest changes); switching asks GitHub again straight away
  ([Updating](../README.md#updating)).
- **Check for updates daily**: once a day the app asks GitHub whether a
  newer version is out on your channel, and says so. Off, there's no daily
  check, but **Updates** still checks whenever you select it.
- **Updates** checks GitHub now. When a newer version is out, the row names
  it, and confirm downloads it and checks it, then restarts the app to
  install it, keeping the version you had. Downloads in progress pause and
  carry on when it's back; a disc being compressed stops (its originals stay)
  and starts over. Nothing of the old version keeps running in the
  background. The app closes and starts again as the new version right
  away, without going back to EmulationStation's menus: for a second or two
  the screen shows EmulationStation's launch screen. (Should that restart
  not be possible, the app quits and EmulationStation opens the new version
  a few seconds later, and says so.) The version doing this is the one you
  update *from*, so an update from v0.22.0 or older still goes through
  EmulationStation.
- **What's new in this version**: this version's release notes from GitHub
  (shown once by themselves after an update).

!!! note "A black screen after the app closes"
    On some boxes (seen on Batocera 44 with an NVIDIA card) EmulationStation
    can lose its window at the moment it takes the screen back from the app:
    the screen stays black, and EmulationStation is still running behind it.
    For half a minute after the app has closed (Exit, Play now, or an update
    that had to go through EmulationStation) a small helper reads the
    compositor's log (`/var/log/labwc.log`). When that log says
    EmulationStation's window was dropped and no game is running, the helper
    restarts EmulationStation (`batocera-es-swissknife --restart`) and then
    starts what was to start (the game for Play now, the app after such an
    update). Downloads carry on through such a restart: they run apart from
    EmulationStation. If EmulationStation itself is scraping, installing
    content or updating Batocera, the helper waits for that to end first, up
    to half an hour, and then leaves it alone. It writes what it did to
    `romm-browser.log` (lines starting `ES NET`). On a box without that log
    (Batocera 43.1) the helper isn't started.
- **Go back to the previous version** (only after an update or a `deploy.sh`) swaps the
  version you had back in and restarts the app the same way. The one you leave
  is kept, so this can be undone too. The download queue stays, and the
  older version reads it by its own rules: a download queued with an update
  or DLC gets the game's newest update and all of its DLC there, also one
  that was queued for particular files (a game sent from RomM with one DLC).

**Low-memory mode** (in Disc compression) is Auto, On or Off: Auto turns it
on for boxes with less than 4 GB of RAM, and the row says which it is and
why ("Auto (Off, 8.0 GB RAM)").

**Language** (in Appearance) is the language of the app's own text: English,
Français, Español, Português (Brasil), Deutsch, Italiano, Polski, Русский,
日本語, 简体中文 or 한국어. It takes effect at once, and the first-run Welcome
asks for it before anything else. Game names, descriptions and platform names
stay as RomM has them, and release notes stay in English. A few messages from
the disc converters are in English in every language. Fixing or adding a
translation: [Translating](translating.md).

**Theme** (in Appearance) sets the colours of the whole app: 26 themes and a
Custom one of your own; Default, PlayStation, Xbox, Kyoto and Red Visor also come in a
pure-black OLED version. Confirm opens
the theme picker, which previews each theme across the whole app as you move
onto it; left and right on the row step through the themes without opening
it. **Match theme to controller** (off by default) shows the PlayStation,
Xbox or Kyoto theme for the controller you're holding instead, and the Theme
row then says what's on screen ("Default (now PlayStation)"). Both are
described in [Themes](themes.md).

**Text size** (in Appearance) is Default, Large or Extra large: how big the
app's own text is, for reading from across the room. Large makes it about a
tenth bigger than Default and Extra large about a fifth. The rows of a list grow with the text, so a
list shows fewer of them at once; covers, tiles and the screen's layout keep
their size, and a line too long for its place slides to show the rest. It
takes effect at once, and Welcome doesn't ask for it.

**Collections look** (in Appearance) is Cards (the default), Covers or List: how the
[Collections](browsing-and-downloading.md#collections) screen shows your collections.
Cards puts a mosaic beside the whole name, six to a screen at the Default text size; Covers shows three of each
one's covers, ten to a screen; List a row each, the most at once. **X Actions › View** on
the Collections screen switches it too. It takes effect at once.

**Game lists look** (in Appearance) is List (the default), Compact or Covers: how a
platform's games, a collection, Backlog and search results show their games. List shows
six rows (a small cover, the name, its region and size) under the focused game's
description; Compact shows the same rows, twelve at a time, under a short strip with just
the focused game's name and where it stands; Covers shows twenty covers, ten across.
**X Actions › View** in a list steps through them too. It takes effect at once.

**One entry per game** (in Appearance, on by default) shows a game RomM has in several
regions or versions once in a platform's list and in search results, instead of once
a file ([Browsing](browsing-and-downloading.md#one-entry-per-game) says which copy and
where the others are). RomM does the grouping, so it costs no extra request. Off lists
every file, as before. A list that's open is asked again when you come back to it.

**Game ratings** (in Appearance, on by default) shows RomM's rating of a game, a number
out of 100 in a small box after its name, on every row of a list, and source by source on
the game's About tab ([Browsing](browsing-and-downloading.md) has the details). It comes
with the lists RomM already sends: it costs no request. Off hides all of it.

**Home collections** (in Appearance) is Recently opened (the default) or
Favourites first: which collections the Collections tab on Home shows. Recently
opened puts the ones you opened lately on this box first; Favourites first puts
the ones marked as favourites in RomM first. The rest follow from A to Z, and
the last card opens all of them.

**Draw with the GPU** (in Performance, on by default) has the graphics card draw
the app, as often as the screen refreshes. Without one the app can use, the
processor draws it, at 60 frames a second, or 30 on a 4K screen. The change
counts from the next start. If the app closes before it shows a picture twice in
a row, it starts on the processor from then on, until the next version or until
you turn the setting off and on.

Batocera sets the screen's mode for this app as it does for games, whatever mode
EmulationStation itself runs in. With none set it may pick 1080p on a 4K TV. For 4K
at 120 frames a second, give the **Pygame** system that mode in
`/userdata/system/batocera.conf`, for example
`pygame.videomode=3840x2160.119880`. Batocera versions write modes differently:
`batocera-resolution listModes` over SSH lists your screen's, the name before the
colon is the one to use.

**Frame rate limit** is the most frames a second the app draws: No limit (the
default), 120, 60 or 30. Fewer use less power and leave more of the processor to
downloads and conversions. It takes effect at once. Movement is evenest when your
screen's rate is a multiple of the limit, such as 60 on a 120 Hz screen. Whatever
the limit, the app slows down to about 8 frames a second when nothing on the screen
moves (a download's numbers still count up), and is back at the full rate with the
next button press.

**Frame counter** shows in the corner how fast the app draws: Frames is the
number of frames a second, Details adds how long one takes, what the time goes
on and a graph of the last 120. A screen where nothing moves is drawn only a few
times a second ("At rest"); with Details it keeps the full rate.

**Record a profile** times every frame for 5 seconds, then notes for 5 more which
parts of the app the time goes to. Go to the slow screen and use it meanwhile. The
file is saved in `/userdata/system/romm-browser/profiles/`.

## `config.json`

| Key | Default | |
|---|---|---|
| `url` | — | RomM base URL |
| `token` | — | client API token |
| `device_id` | — | written by the app: this box's device at RomM once it's paired by scanning a code; empty with a token you typed or got from RomM's Pair device button |
| `device_uid` | — | written by the app: the box's own id for RomM, so pairing again keeps the same device |
| `remote_install` | `true` | take the games sent to this box from RomM's web page; needs the box paired by scanning a code ([Sending a game from RomM](connecting.md#sending-a-game-from-romm)) |
| `remote_push` | `true` | keep a connection open to RomM to hear at once of a game sent to this box; `false`: only ask every 30 seconds |
| `remote_background` | `true` | take the games sent from RomM while the app is closed too, once the box is paired by scanning a code and with `background_downloads` on: a small helper hears from RomM at once (with `remote_push`) and asks every 30 seconds, and starts the background downloader when a game was sent; a Batocera service (`romm_o_cera`) starts it now and with the box, and is removed when this is off ([Games sent from RomM](connecting.md#with-the-app-closed)) |
| `play_sync` | `true` | tell your RomM what you played on the box (RomM 5.5 or newer): after a game the app downloaded is played, one play session (which game, when, how long) and its last played; only plays from when this is on, only the app's games, only to your own RomM; needs a token with `roms.user.write`, which pairing by scanning a code asks for ([What the box tells RomM](connecting.md#what-the-box-tells-romm)) |
| `verify_tls` | `true` | `false` or a CA-bundle path for self-signed certs ([Connecting](connecting.md)) |
| `verify_tls_ca` | — | written by the app: the CA-bundle path `verify_tls` last held, so the Settings row can cycle back to it after On or Off |
| `swap_ab` | `false` | `false`: south button confirms (Batocera's default) |
| `button_style` | `auto` | `auto`, `xbox`, `playstation` or `nintendo` button labels |
| `check_updates` | `true` | daily check of GitHub for a newer version (sends no data beyond the request); `false`: only when you select Updates |
| `update_channel` | `stable` | `stable`: releases; `nightly`: also builds of the newest changes ([Updating](../README.md#updating)) |
| `background_downloads` | `true` | keep downloading after the app exits |
| `download_speed` | `0` | MB/s cap for every download, in the app and in the background (`0` = none) |
| `speed_while_playing` | `0` | MB/s cap for background downloads while a game runs (`0` = none) |
| `download_hours` | `any` | `any`, or a local-time window like `1-7` / `22-6` |
| `keep_free_gb` | `20` | downloads and conversions leave at least this much free (GB); a download that doesn't fit waits for space (`0` = no reserve beyond a small margin) |
| `menu_music` | `false` | keep RomM soundtracks in `/userdata/music/romm-o-cera/` for EmulationStation's menu music ([Music](music.md) switches it) |
| `menu_music_cap_gb` | `10` | the most space those tracks take (GB); `0` = no limit |
| `extract_parallel` | `true` | start the next download while the last one is extracted (`false` for slow storage) |
| `notify` | `true` | EmulationStation popup when background downloads finish or fail (a full drive or a refused token gets a message box either way) |
| `notify_app` | `true` | the app's popup as each download finishes ("Ready: …"); a failed download, or one that needs you, still shows |
| `manuals` | `true` | fetch the game's manual PDF from RomM into `roms/<system>/manuals/` |
| `es_image` | `screenshot` | EmulationStation's big picture for a game: `screenshot` (RomM's screenshot, the cover when it has none) or `boxart` (the cover); the small one is the box art either way |
| `es_video_mb` | `50` | the game's video clip from RomM, up to this many MB (`0`: no videos); a bigger one is left out and noted in `media-skipped.json`, so Fill in game info stops asking for it until the limit allows it |
| `es_extra_art` | `true` | the logo, title screen, 3D box, box back, fan art and cartridge picture too |
| `es_tags` | `true` | region, languages and series (family) in the gamelist |
| `chd` | `true` | background CHD compression of extracted disc games |
| `chd_threads` | `auto` | conversion threads: `auto` (N−2 with 6+ threads, N−1 with 3–5) or a number |
| `chd_low_memory` | `auto` | compress CDs without chdman's FLAC codec, which leaks up to ~1.3 GB per CD in some chdman builds: `auto` (on with less than 4 GB RAM), `true`, `false`. CD audio tracks come out a bit bigger. DVDs never use FLAC |
| `rvz` | `false` | convert GameCube/Wii images to RVZ (turning it on in Settings downloads dolphin-tool) |
| `xbox_bootable` | `true` | Xbox: keep only the game partition xemu boots; rename `.xiso` to `.iso` |
| `squashfs` | `false` | pack Xbox images into zstd squashfs (Batocera mounts them at launch) |
| `z3ds` | `true` | compress decrypted 3DS images to Azahar's `.zcci` |
| `nsz_block` | `true` | rewrite a solid Switch `.nsz` or `.xcz` block-compressed, which Eden can start ([Switch .nsz/.xcz for Eden](disc-compression.md#switch-nszxcz-for-eden-on-by-default)) |
| `switch_keys` | `true` | copy your own `prod.keys` and `title.keys` from your RomM's Switch firmware to Eden; none come with the app, and key files you put there yourself are never replaced ([Your own keys](switch.md#your-own-keys)) |
| `bulk_extras` | `true` | a Switch game downloaded as one of many (a list, a collection, Backlog, a collection kept on this box) brings its newest update and its DLC, a PS4 `.zar` game its DLC, and an Xbox 360, PS3, 3DS or Wii U game its update and DLC where the app installs those; off, only the games come ([Updates and DLC](switch.md#updates-and-dlc)) |
| `azahar_install` | `true` | a 3DS game kept as a decrypted `.cia` is installed by Azahar once it's downloaded, and gets an `.app` file EmulationStation starts; the `.cia` is deleted once it's installed. Its update and DLC `.cia` files in RomM are fetched and installed through Azahar the same way; off, they are only listed on the game's page ([3DS games](browsing-and-downloading.md#3ds-games)) |
| `ps3_install` | `true` | on Batocera 44, a PSN game's package is installed into RPCS3 (then deleted) and gets the `.psn` file EmulationStation starts it by, and a PS3 game's update and DLC in RomM can be fetched and installed; off, packages stay as they are ([Game folders, PSN games, updates and DLC](ps3.md#game-folders-psn-games-updates-and-dlc)) |
| `restore_saves` | `true` | a downloaded game with no save on the box gets your newest save for it from RomM, on the systems where RomM's save is the very file the box's emulator reads and when it was made by that emulator; nothing already there is replaced, and a game's Actions can bring one later whatever this says ([Your save from RomM](browsing-and-downloading.md#your-save-from-romm) lists the systems) |
| `backup_saves` | `true` | after you play a game the app downloaded, its save goes to your RomM (5.1 or newer) as a new version, on the systems `restore_saves` covers; nothing in RomM is replaced or deleted. It needs a token with `assets.write` ([Your saves, backed up to RomM](browsing-and-downloading.md#your-saves-backed-up-to-romm)) |
| `send_screenshots` | `true` | screenshots taken while playing a game the app downloaded go to that game in your RomM, private to you; the ones on the box stay. It needs a token with `assets.write` ([Your screenshots, sent to RomM](browsing-and-downloading.md#your-screenshots-sent-to-romm)) |
| `ps3_folders` | `true` | PS3 disc images (loose or zipped `.iso`) become `.ps3` game folders ([PS3 games](ps3.md)) |
| `ps3_decrypt` | `false` | decrypt encrypted PS3 discs with disc keys for games you own, from `/userdata/bios/ps3keys` ([where disc keys go](ps3.md#where-disc-keys-go)) |
| `ps4_pkg` | `false` | unpack PS4 packages (`.pkg`) of your own games and homebrew, with their update and DLC, into game folders; turning it on in Settings downloads Orbis, a separate project, from its own GitHub page ([PS4 packages](on-this-box.md#ps4-packages)) |
| `x360_packages` | `true` | turn an Xbox 360 disc that only starts a package on it into a launcher and its packages, which Batocera can start (x86_64; downloads the two small Xbox 360 tools the first time there is an Xbox 360 image) |
| `zar` | `false` | convert Xbox 360 images to `.zar` for xenia-canary (x86_64; turning it on in Settings downloads two small tools) |
| `wux` | `true` | compress Wii U disc images (`.wud`) to `.wux`, lossless, no keys needed (x86_64 and 64-bit ARM; needs wuatool, fetched by itself once there are Wii U disc images here) |
| `wua` | `false` | Decrypt Wii U discs: `.wud`/`.wux` discs whose disc key is here become `.wua` for Cemu (turning it on in Settings downloads wuatool and copies the disc keys in RomM's Wii U firmware into `bios/wiiukeys`, as a Wii U download without its key does); a disc without its key becomes `.wux` |
| `language` | `en` | the language of the app's own text: `en`, `fr`, `es`, `pt_BR`, `de`, `it`, `pl`, `ru`, `ja`, `zh_CN`, `ko` |
| `theme` | `default` | colours: `custom` (your own, from the four `theme_custom_` keys), `default`, `playstation`, `xbox`, `nintendo` (Kyoto), `virtualboy` (Red Visor), or any of them with `_oled` (pure black background), e.g. `xbox_oled`; `high_contrast`, `high_contrast_light`; `dmg` (Brick), `famicom` (Red & White), `snes` (Lavender), `megadrive`, `dreamcast`, `gamecube` (Indigo Cube), `n64` (Sixty-Four), `turbografx`, `neogeo`, `atari`, `c64`, `phosphor`, `amber`, `synthwave`, `sakura`, `nord`, `solarized`, `dracula`, `paper` |
| `theme_auto` | `false` | `true`: a PlayStation, Xbox or Nintendo controller picks the theme made for it (Match theme to controller) |
| `theme_custom_accent` | `195` | the Custom theme's accent: a hue in degrees, `0`–`359` (0 red, 120 green, 240 blue); the Custom theme screen steps it by 15 |
| `theme_custom_tint` | `225` | the hue the Custom theme's backgrounds and greys lean toward, `0`–`359` |
| `theme_custom_strength` | `30` | how far they lean: `0` (neutral grey) to `100` |
| `theme_custom_mode` | `dark` | the Custom theme's mode: `dark`, `oled` (pure black) or `light` |
| `sound_style` | `classic` | how the clicks and chimes sound: `classic` (the sounds the app always had), `arcade`, `wood`, `glass`, `deep` or `laser`; anything else is `classic` |
| `sounds` | `normal` | the clicks as you browse: `normal`, `quiet` or `off` (v0.15.4's `clicks` loads as `normal`, with `popup_sounds` `off`) |
| `popup_sounds` | `normal` | the chime a popup makes when a download is ready, queued or failed: `normal`, `quiet` or `off` (the popups still show) |
| `text_size` | `default` | how big the app's text is: `default` (at least 18 px at 720p), `large` (about 1.1× Default) or `xlarge` (Extra large, about 1.2× Default); list rows grow with it, covers and tiles keep their size |
| `gpu` | `true` | draw the app with the graphics card, as often as the screen refreshes; `false`: on the processor (from the next start) |
| `max_fps` | `0` | the most frames a second the app draws: `120`, `60` or `30`; `0`: no limit of its own |
| `frame_counter` | `off` | a counter in the corner: `off`, `fps` (frames a second) or `profiler` (and what each frame's time goes on) |
| `collections_look` | `cards` | the Collections screen's look: `covers` (three covers a tile, ten to a screen), `cards` (a mosaic beside the whole name, six to a screen at Default text size) or `list` (a row each); Actions on that screen switches it too |
| `home_collections` | `recent` | the order of Home's Collections tab: `recent` (the ones opened lately on this box first) or `favourites` (your RomM favourites first); the rest follow from A to Z |
| `ratings` | `true` | show RomM's rating of a game (its average of the sources that score it, out of 100) in a box beside the game's name, and each source's own score on a game's About tab; `false` hides both |
| `one_per_game` | `true` | a platform's list and search results show RomM's versions of a game (other regions, revisions, hacks, the discs of a set) as one entry: the copy on this box when one is, else the one RomM picks (its region order); `false` lists every file. Collections and the On this box tab always list every copy |
| `game_look` | `list` | how every list of games shows them (a platform's games, a collection, Backlog, search results): `list` (rows with each game's name, region and size), `compact` (the same rows, more at once, under a short hero) or `covers` (ten covers across, two rows); X › View in a list switches it too |
| `cache_limit_mb` | `1024` | cover cache cap in MB; least recently used covers are removed first (`0` = no cap) |
| `platform_map` | `{}` | override the target system per RomM platform slug, e.g. `{"arcade": "mame", "msx": null}` (`null` hides it) |
| `notes_seen` | — | written by the app: the version whose notes What's new last showed, so they show once per update |
| `welcome_seen` | `false` | written by the app: the first-run Welcome was finished or put off with Later, so it doesn't open by itself again |
| `config_version` | `2` | written by the app, last; leave it alone |

A value the app can't use, such as text where a number belongs
(`"keep_free_gb": "lots"`), counts as that key's default: the app writes a line
about it to `romm-browser.log` and saves the default the next time a setting
changes. On/off keys take any value as before: `false`, `0` and `null` are off,
anything else is on (so `"false"` in quotes is on).

### If `config.json` can't be read

A typo from editing it by hand doesn't cost you your settings. The app starts
on defaults, keeps a copy of the file as `config.json.bad-<date>`, and says so
at start. Until you fix it, nothing is saved over it: Settings changes still
apply, but only until you exit. Either fix the file over SSH and restart, or
pick **Reset settings** (in that message, or in Settings) and enter the
server and token again.

## `deploy.sh` (installing from a clone)

`deploy.sh <box>` ships the same files as the release zip and swaps the whole
app folder in one step, as an in-app update does: it uploads the new copy to
`/userdata/system/romm-browser/app-staging`, checks that it compiles on the
box, and only then swaps it in; the version it replaces is kept for **Go back
to the previous version**. A copy that fails the check changes nothing. It
won't deploy while a game (or the app) is running unless `FORCE=1`, and never
restarts anything.

| Variable | |
|---|---|
| `ROMM_URL` | RomM base URL, `https://…` or `http://…`. Unset = keep the box's current value. |
| `ROMM_TOKEN` | client API token. Unset = keep the box's current value. |
| `ROMM_VERIFY_TLS` | `false` for a self-signed certificate, or a path (on the box) to a CA bundle. |
| `SSH_KEY`, `SSH_USER` | SSH identity / user (default: your ssh config, `root`). |

## Environment

The app also reads `ROMM_URL`, `ROMM_TOKEN` and `ROMM_VERIFY_TLS` from its
environment (they win over `config.json`), and these paths:
`ROMM_BROWSER_DATA` (default `/userdata/system/romm-browser`),
`ROMM_BROWSER_ROMS` (`/userdata/roms`), `ROMM_BROWSER_SAVES`
(`/userdata/saves`), `ROMM_BROWSER_ES_SYSTEMS` (path to an
`es_systems.cfg`), `ROMM_BROWSER_ES` (ES API, `http://127.0.0.1:1234`),
`ROMM_BROWSER_COMPOSITOR_LOG` (the compositor's log, `/var/log/labwc.log`),
`ROMM_BROWSER_SCALE` (headless render scale).
