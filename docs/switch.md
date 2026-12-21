# Switch games

Batocera has no Switch emulator of its own, and RomM-o-Cera doesn't install
one. On a box where you've added one, Switch games download like any others,
and the app does three more things for [Eden](https://eden-emu.dev): it rewrites
the `.nsz` and `.xcz` files Eden can't start, gets a game's update and DLC to where
Eden loads them, and copies [your own keys](#your-own-keys) from your RomM to it.

**RomM-o-Cera comes with no Switch keys or firmware, and downloads them from
nowhere but your own RomM server.** You provide them, from a console you own.

## What the box needs

- **A `switch` system in EmulationStation** (an `es_systems_*.cfg` in
  `system/configs/emulationstation` whose games are in `roms/switch`). Games
  come in whatever formats it lists, usually `.nsp`, `.nsz`, `.xci` and `.xcz`.
- **The emulator, with your own keys and firmware**, set up as its own guide
  says. RomM-o-Cera comes with none. The keys can come from
  [your RomM](#your-own-keys); the [firmware](#firmware) you install yourself.

| Your setup | Games | Solid `.nsz`/`.xcz` rewritten | Updates and DLC |
|---|---|---|---|
| [New-batocera-switch](https://github.com/foclabroc/New-batocera-switch) (`eden-emu`, `eden-pgo`, `eden-nightly`) | yes | yes | go into the add-on's own folders, which Eden already loads; nothing to set |
| Eden added by hand, as an emulator called `eden` or `eden-…` | yes | yes | go into the app's folder, which it offers to add to Eden |
| Another Switch emulator | yes | yes, while the switch is on | downloaded, but you point the emulator at them |

## Your own keys

Eden needs `prod.keys`, and for some games `title.keys`, dumped from **your own
console**. None come with the app, and it never looks for them anywhere but
your RomM. Keep them there and every box gets them:

1. Upload `prod.keys` (and `title.keys`, if you have one) to RomM as
   **firmware** for the **Nintendo Switch** platform. Or put them in RomM's
   library at `bios/switch/` and rescan Switch. The names must be exactly
   these; a zip of them isn't read.
2. Open RomM-o-Cera. Each time it connects, it copies them to Eden and says so
   when it did. The platform needs at least one game in RomM.

| Your setup | Where they go |
|---|---|
| New-batocera-switch | `bios/switch/keys` |
| Eden added by hand | the `keys` folder of Eden's data folder: `saves/switch/eden`, `system/configs/eden` or `system/.local/share/eden`. Eden makes it when it first starts, so start Eden once before this. With more than one, the Eden started last |
| Another Switch emulator, or Eden's data somewhere else | not copied: put them in yourself |

- **Key files you put there yourself are never replaced**, even when RomM's are
  newer. To have RomM's instead, delete yours and open the app again.
- **A newer `prod.keys` in RomM** replaces the copy the app made.
- A file that doesn't hold Switch keys isn't copied, and the app says so.

Setting: **Switch keys from your RomM** (Settings → Downloads), on by default.
Turning it off leaves the keys already copied where they are. Turning it on
copies them at once and says how it went.

## Firmware

Many games also need the console's **firmware**. RomM-o-Cera doesn't install
it, not even from a firmware zip in your RomM: install it yourself from the
firmware you dumped, as your emulator's guide says (in Eden, Tools › Install
Firmware). A game that needs it and doesn't find it fails inside Eden, not in
this app, which still says Ready to play.

## `.nsz` and `.xcz` files Eden can't start

A compressed `.nsz` or `.xcz` comes in two kinds, and Eden plays only the
block-compressed one. **Switch .nsz/.xcz for Eden** (on by default) rewrites the
other kind, called solid, lossless and checked: see
[Disc compression](disc-compression.md#switch-nszxcz-for-eden-on-by-default).
Turn it off if you don't use Eden and want the files as RomM has them.

## Updates and DLC

RomM keeps them in `update/` and `dlc/` folders beside the game. The download
prompt offers **Download with its** update and DLC (counted as RomM has them,
say "Download with its update and 2 DLC") or **Only the game**. A game
already on the box has **Get its update and DLC** in its Actions.

Downloading many games at once (a list, a collection, Backlog, a collection
kept on this box) brings each Switch game's update and DLC without asking
(an Xbox 360 game's too, a PS3 game's on Batocera 44, and a Wii U game's
where Cemu is).
They can be bigger than the game. The size the bulk prompt shows is RomM's
for the game's whole folder, so it counts them (and any older updates, which
are not downloaded). **Updates and DLC with many games** in Settings turns
that off.

- Only the newest update comes: Eden turns on one at a time. Every DLC comes.
- They never go into `roms/switch`, where EmulationStation would list each one
  as a game of its own.
- When RomM can't give one of them, the game is still finished: Activity says
  which didn't come, and **Get its update and DLC** tries again.
- A download keeps to the update and DLC it was queued for. When RomM has lost
  one of them from its disk before the download runs, Activity says which, and
  no older update is fetched in its place, nor by **Retry** in Activity (the
  same download again); **Get its update and DLC** then offers what RomM
  still has.
- One that comes as a solid `.nsz` or `.xcz` is rewritten too, when **Switch
  .nsz/.xcz for Eden** is on.

### Where they go

- **With New-batocera-switch:** `roms/switch_update/update/<game>/` and
  `roms/switch_update/dlc/<game>/`. The add-on sets Eden to load exactly those
  two folders each time a game starts, so the app uses them and leaves Eden's
  settings alone. The app uses them when both folders are there and Eden lists
  them, or EmulationStation runs one of the add-on's Edens.
- **Otherwise:** `saves/switch/updates-dlc/<game>/`. Eden loads them from there
  as External Content, with nothing installed. When Eden doesn't list the
  folder yet, the app offers **Add the folder to Eden, then download** or
  **Download without changing Eden**.

Adding the folder changes that one setting in Eden's `qt-config.ini` (in
`system/configs/eden` or `system/.config/eden`) and keeps a copy of the file as
it was, `qt-config.ini.romm-o-cera.bak`. It's done only while no game runs and
Eden isn't open, since Eden saves its settings over the file when it closes. If
your Eden keeps its settings elsewhere, add the folder yourself under External
Content in Eden's settings.

### Taking them off

Deleting the game deletes its update and DLC too. **Remove its update and DLC**
(the game's Actions) takes off only those, and is there too when the game
itself has gone. Only files the app wrote are deleted, never one you put there;
a file already where one would go is left as it is.

## Not handled

- Installing Eden or its [firmware](#firmware).
- Compressing `.nsp` to `.nsz`, or `.xci` to `.xcz`.
- Mods and cheats.
