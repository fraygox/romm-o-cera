# PS3 games

RomM-o-Cera turns PS3 disc images into **`.ps3` game folders**, the layout
RPCS3 boots from EmulationStation and installs game updates and DLC for. It
runs in the background like disc compression, and is paused while a game runs.

- **A download** of a zipped disc image (`Game.zip` holding `Game.iso`) is
  read straight from the zip, so there's no room needed for an unzipped copy.
  It needs space for the finished folder only. A loose `Game.iso` works the
  same way.
- **Games already on the box:** a PS3 zip shows up in
  [Games ES can't see](on-this-box.md#games-es-cant-see), where **Unpack**
  turns it into a game folder. Loose `.iso` files and PS3 zips are also
  listed under [Compress games already here](on-this-box.md#compress-games-already-here).
- **Checked before anything is deleted:** every file is written from the
  image, the game's start files (`EBOOT.BIN`, `PARAM.SFO`) are checked, and a
  zip's own checksum is checked by reading it to the end. Only then does the
  image go.

[Check games](on-this-box.md#check-games) matches a `Game.ps3` folder with
RomM's `Game.zip` or `Game.iso` and checks the files RPCS3 boots it by; a full
check reads every file.

A disc that can't become a folder (encrypted with no key, damaged, or one with
no game to boot) is left exactly as it is. ES doesn't list a zip. Batocera 44
lists a `.iso`, but RPCS3 starts an encrypted one only with its key beside it
(`Game.key` or `Game.dkey` next to `Game.iso`). Compress games already here
lists it as **can't convert**, with the reason.

Setting: **PS3 games as folders**, on by default.

## Game folders, PSN games, updates and DLC

- **A disc's folder** that RomM keeps as a game (one holding `PS3_DISC.SFB`
  and `PS3_GAME/`) is named `Game.ps3` when it's downloaded, the ending
  EmulationStation lists, under the same rule as other
  [games RomM keeps as a folder](browsing-and-downloading.md): only when every
  file in it is one the download wrote, and the new name is free.
- **A PSN game** that RomM keeps as a package (a `.pkg` on its own, or a
  folder holding it with its licence, a `.rap` or `.edat`) is **installed
  into RPCS3 when it's downloaded**, on Batocera 44, and gets the file
  EmulationStation starts it by: `Game.psn` in `roms/ps3`, a text file holding
  the game's title id. Its row then says Ready to play.
    - Once the game is installed, the package (and its licence) is deleted
      from `roms/ps3`: the game takes its space once, in RPCS3. Installing
      needs room for both for a moment. Only a file RomM-o-Cera downloaded,
      still as it wrote it, is ever deleted this way, and a package whose
      install failed or still waits is kept. The game still counts as on this
      box, and its page shows the size RPCS3 holds. **Download again** fetches
      the package and installs it anew. Deleting the game in RomM-o-Cera takes
      the `.psn` file and what was installed.
    - A package installed by an earlier version, which kept it, is deleted
      the next time RomM-o-Cera starts.
    - If `roms/ps3` already had a `.psn` file of yours for the same game, the
      package stays: it is then the only file there that is the app's.
    - A licence is copied to RPCS3's `exdata` folder, and never replaces one
      of that name already there.
    - A game downloaded before this was added isn't installed by itself:
      download it again, or use the manual steps below.
- **Updates and DLC:** RomM keeps them (`.pkg` files, with their `.rap` or
  `.edat` licences) in the game's `update/` and `dlc/` folders. On Batocera 44
  a PS3 game's download offers **Download with its update and DLC**, and a
  game already here has **Get its update and DLC** in its Actions; **Remove its
  update and DLC** takes them out again. Every update is installed, oldest
  first, then the DLC, and each fetched package is deleted once it's in. For
  a PSN game they become part of the installed game and go when it's deleted.

Setting: **Install PS3 packages** (Settings → Downloads), on by default. Off,
or on Batocera 43.1, a package is downloaded as it is and says it isn't
playable yet, and a game's page only lists its update and DLC ("in RomM:
install them through RPCS3"): see the manual steps.

### How packages are installed

RPCS3 does the installing (`rpcs3 --headless --installpkg`), with no window.
It never runs while a game is running. A package that arrives then stays as
it was downloaded (a PSN game shows as **Not playable** for now) and is
installed once the game has ended and RomM-o-Cera is open: when it starts, and
about every 20 seconds while it's open. A game started during an install stops
that install, and so does closing the app; it is done again the same way.
Downloads carry on meanwhile, in the app and in the background.

- **Where:** `/userdata/saves/ps3/rpcs3/dev_hdd0/game/<title id>/`, RPCS3's own
  storage on Batocera 44. RPCS3 first installs each package into an empty
  folder of the app's (`dev_hdd0/romm-o-cera-install`, removed afterwards) with
  settings of the app's own, so your RPCS3 settings are never read or changed.
  RomM-o-Cera then moves the files into place.
- **Never over your files:** a file that was already in the game's folder and
  that RomM-o-Cera didn't put there is never replaced. If a package holds a
  different file of that name, the whole package is refused and stays
  ("is in RPCS3 already"), and nothing is changed: install that one through
  RPCS3's own menu. The usual case is an update fetched after the game has
  already written its own data there.
- **Never older over newer:** an update older than the one installed is left
  out. DLC keeps the game's `PARAM.SFO` as it is.
- **What Remove takes:** exactly the files RomM-o-Cera put there, while they
  are still as it put them. Anything the game or you added stays.
- **What can't be told:** RPCS3 refuses a package that is cut short or isn't
  one, and the download says why. It does not check a package's contents, so
  one damaged inside installs damaged; RomM's checksum is what guards that.
  A game that needs a licence RomM doesn't have installs, but RPCS3 won't
  start it.
- **A box that came from Batocera 43:** nothing is installed until Batocera
  has moved RPCS3's storage to `saves/ps3/rpcs3` (it does at the first PS3
  game started on 44).

### Installing by hand

For Batocera 43.1, a package RomM-o-Cera refused, or a PSN game RomM keeps as
the folder a package installs (`PARAM.SFO` and `USRDIR/` with no `PS3_GAME/`),
which is downloaded as it is. On Batocera 44:

1. Open **rpcs3-config** from F1 → Applications.
2. **File → Install Packages/Raps/Edats**, and pick the game's `.rap` (or
   `.edat`) and `.pkg` (a downloaded game's are in `roms/ps3`). Install
   updates in order of their version, then DLC.
3. Make a text file `Game.psn` in `/userdata/roms/ps3` holding the game's
   title id, such as `NPUB12345` (the 9 characters after the first dash in
   the package's content id; RPCS3's game list shows it as the Serial).
   EmulationStation lists it, and RPCS3 boots the installed game from it.

A PSN game's folder goes, as it is, in
`/userdata/saves/ps3/rpcs3/dev_hdd0/game/<title id>/`, its `.rap` in
`/userdata/saves/ps3/rpcs3/dev_hdd0/home/00000001/exdata/`, and a `.psn` file
as in step 3.

## Encrypted discs and disc keys

Many PS3 disc images, including Redump's, are encrypted. Each disc has its own
key, and the image has to be decrypted with it before RPCS3 can boot it.

- **Decrypt PS3 discs** (Settings → Disc compression) is **off by default**.
- It uses **disc keys for games you own**, which you provide. RomM-o-Cera
  comes with no keys and downloads them from nowhere but your own RomM server.
- An image that's already decrypted needs no key and no setting.

### Where disc keys go

Put them in this folder on the box (Batocera's network share:
`\\BATOCERA\share\bios\ps3keys`):

```
/userdata/bios/ps3keys/
├── Game Name (USA).key        16-byte key file
├── Other Game (Europe).dkey   the same key as 32 hex digits (text)
└── keys.zip                   any number of .key/.dkey files, or zips of them
```

- **File names:** name each key after its disc, the same as the image's file
  name without the extension. `Game Name (USA).zip` uses
  `Game Name (USA).key`.
- **Zips** are read in place and never unpacked (see the layouts below).
- **Anything else** in the folder, or a file that isn't a valid key, is
  ignored.

### What goes inside a keys zip

A zip in `ps3keys/` can have any name ending in `.zip`. Inside it, either
layout works, and the two can be mixed:

```
keys.zip                          key files directly inside
├── Game One (USA).key
├── Game Two (Europe).dkey
└── more/Game Three (Japan).key   folders inside the zip are fine

keys.zip                          one small zip per disc
├── Game One (USA).zip
│   └── Game One (USA).key
└── Game Two (Europe).zip
    └── Game Two (Europe).dkey
```

- **The key's name** comes from the key file's own name, without `.key` or
  `.dkey`. The names of the folders and per-disc zips around it don't count.
- **One level of zips inside a zip.** A zip inside a per-disc zip is ignored.
- **Formats:** a `.key` holds the 16-byte key; a `.dkey` holds the same key as
  32 hex digits (a trailing newline is fine).
- **Two keys with the same name:** the first one read is used.
- **Limits:** a key file over 4 KB, or a zip over 256 MB, is skipped.

### Keeping disc keys in RomM

You can keep your keys in RomM instead, and every box gets them:

1. Upload the key files, or one zip of them (its name must contain "key",
   e.g. `keys.zip`), to RomM as **firmware** for the **PlayStation 3**
   platform. Or put them in RomM's library at `bios/ps3/` and rescan PS3.
2. On the box, turn on **Decrypt PS3 discs**. RomM-o-Cera copies them into
   `bios/ps3keys` and says how many keys are ready.

Turn the setting off and on again to pick up keys added to RomM later.

### How a key is matched

1. **By name:** a key with exactly the disc's name (any capitalisation) is
   tried first.
2. **By likeness:** then the keys whose names are most alike, by words and
   letters, which catches renamed files.
3. **Every other key.**

Each key is tested on the disc itself, on files whose first bytes are known,
so a wrong key is never used. The finished folder is checked again before the
image is deleted. Trying thousands of keys takes well under a second.

### Known limits

A disc that was decrypted only in part is refused when RomM-o-Cera can tell.
It can't always tell, so such a disc may still be accepted when:

- the part that is still encrypted holds only random-looking data, and no key
  in your keys folder opens it;
- that part also holds plain data before the point where the check stops
  reading; or
- that part lies beyond what a zip is read to at check time (the first 256 MB,
  then up to 1 GB more).

With **Decrypt PS3 discs** off, only the keys with the most alike names are
tried for this; with it on, every key is tried, for at most about 2 seconds
per disc. Check games reads the converted folder, so it can't see this either.

## Space

A zipped disc needs the zip plus the finished folder for a while, about twice
the game's size; afterwards only the folder remains. The conversion waits
until there's room, keeping your reserve free (`keep_free_gb`).
