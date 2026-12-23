# On this box

**On this box** (home menu) shows the drive across the top: how much is free
(and of how much), how much of it downloads keep free, and one line that says
what needs you first ("2 games need you: 1 damaged, 1 differs from RomM", a
BIOS file RomM has, a conversion that failed), else "Compressing in the
background" or "Everything here looks fine". Beside it, the drive as one bar
with its key: games from RomM-o-Cera, games from elsewhere, media,
Batocera and saves, what's free for downloads and the striped part kept free.

Under it, the eight sections are tabs: **Games**, **Elsewhere**, **Space**,
**Compress**, **BIOS**, **Checks**, **Conversions** and **Game info**. LB and RB (or left
and right) move between them; a count beside a tab's name says how many rows
want a look (games here, games that could be smaller, systems missing BIOS
files, what the last check found, conversions running or waiting), and the
note at the right of the row says something about the tab shown. Up and down
move along a tab's list, and **A** opens the row in that section's own screen,
on that row: the deleting, compressing, fetching and downloading again are all
done there, each asking first, as described below.

- **Games**: the games from RomM, biggest first, each with its cover, system
  and size. A opens Games from RomM on that game. A game's size here and in
  Free up space is what deleting it frees: its files, what the app installed
  of it into its emulator, and its update and DLC the app fetched.
- **Elsewhere**: the games the app didn't download (copied over by hand, or on
  the box before it), the same way. A opens Games from elsewhere on that game.
- **Space**: the biggest systems at the left (a bar each, in the drive's
  colours), the two ways to get room back at the right: Clean up leftovers and
  Free up space. A on a system frees up space in just that one.
- **Compress**: each system with games that could be smaller, how many and how
  big, and what they become ("to CHD"), or what they need first. A opens that
  system's games; systems whose games can't be converted say so, and A says why.
- **BIOS**: each system's BIOS files: complete, missing ones RomM has, missing
  everywhere. A opens BIOS files on that system.
- **Checks**: what the last check found, damaged first (with the needs-you
  mark), then Games ES can't see and what it couldn't fully check. Never
  checked: **Check now** starts a quick check.
- **Conversions**: the one running (with its bar), the queue, and what finished
  lately. A opens Conversions on that row.
- **Game info**: what Fill in game info does, a way to do every system in one
  go, and each system with games here: A on one fills in just that system
  (it asks first, as from a game list's menu).

## Games from RomM

Everything RomM-o-Cera downloaded, biggest first (**Y** sorts by name or
newest first instead), with the cover and details from RomM beside the list,
as in a game list. **A** opens the game's page; **X** opens the same menu as a
game on the box in a game list: **Play now**
([Browsing and downloading](browsing-and-downloading.md#play-now)), **More like
this**, **Delete from this box** and **Download again** (while RomM's record
can't be fetched, A opens that menu too, and only Delete from this box works). To delete several at once, pick them (X ›
Pick several, see [Controls](controls.md#picking-several)). While they go,
the top bar ("Deleting 12 of 40 games") and Activity's card say how far along
it is, from any screen; one batch runs at a time. It runs in the app, so
quitting (or **Play now**) asks first, then stops it after the game it's on
and closes: the games not reached yet stay on the box. Any game it
downloaded can also be deleted from its game list. The games it didn't
download have a list of their own, [Games from elsewhere](#games-from-elsewhere).
In a game list, a game put on the box
another way (copied over by hand, say) is marked ✓ and plays too, and so is
one the app downloaded whose file something else replaced, cut short or
rewrote since (its size and time changed). Its menu offers **Delete from this box** ("Not downloaded by
RomM-o-Cera, or changed since: frees 1.2 GB (3 files)") and **Replace with
RomM's copy** ([below](#replace-with-romms-copy)), and nothing is deleted or
downloaded until you confirm. The confirm says the game wasn't
downloaded by RomM-o-Cera and lists the exact files that go or get replaced:
the game file and the tracks its `.cue`/`.gdi` names; in a plain folder named
like the game, the files named like the folder and their tracks; a playlist
(`.m3u`) of yours alone, never the discs it lists; a folder game
(`Game.ps3`) whole. Never anything else in or beside the folder (notes, saves,
states, patches, cheats, other games), and never a file one of the app's own
downloads holds. Saves and states are always kept, and so are art, videos and
manuals (`images/`, `videos/`, `manuals/`): deleting a game never deletes them,
whoever put them there, and the app never writes RomM's art over a file that's
already there. A game's update and DLC that the app fetched go with it
(a Switch game's files, what it unpacked for xenia or shadPS4, what it had
RPCS3 or Azahar install, what it wrote into Cemu's storage), never one you put into the emulator yourself. A game folder that also holds your own files (notes, a
manual, pictures, saves, patches, cheats, anything you added) keeps them, and
the folder stays: only the files the download wrote go. A playlist (`.m3u`) of
your own that lists the game is never deleted: the confirm names it, and ES goes
on listing it with nothing to start.

## Games from elsewhere

![Games from elsewhere](../screenshots/games-from-elsewhere.png)

Every game EmulationStation lists that RomM-o-Cera didn't download, on any
system: copied over by hand, or there before the app. It works as Games from
RomM does: biggest first (**Y** sorts by name or newest first), with RomM's
cover and details beside the list for a game RomM has too, and several can be
picked (X › Pick several). RomM's game is found by the file's name, then by
what's in the file (up to 32 MB: a cartridge game under any name), then by its
title, disc and region; the column says so when RomM calls it something else
("RomM has it as …", in amber when only the title matches). A playlist
(`.m3u`) is one game with the discs only it lists.

**A** opens the game's menu:

- **Play now** starts it.
- **Open the game page** and **More like this**, for a game RomM has.
- **Replace with RomM's copy**, below.
- **Delete from this box** names the files that go, and takes only those.
  Saves, states and anything else beside them stay.

With games picked, **X** replaces or deletes them all, asking once.

### Replace with RomM's copy

The game here is compared with RomM's first, in the background (the top bar
says how far along it is; in Games from elsewhere, **X** › **Stop comparing**
ends it, and so does quitting, which asks first):

- **The same game**: nothing is downloaded. It moves to Games from RomM and
  counts as downloaded from then on. Its file, its name and its entry in
  EmulationStation stay as they are.
- **Different, or it can't be told**: the usual download dialog, which says
  why and names the files that go once RomM's copy is in. Nothing goes before
  that, and a file changed in the meantime is kept. When RomM's game was
  matched by its title only, it says RomM's copy is another release.
- **RomM's copy is here already** (this is a second one): it says so, and how
  much deleting this one frees.

What's compared is the game itself, however either is packed: a `.gb` here is
the same as RomM's `.zip` of it. Every file of RomM's copy has to be here, byte
for byte, and no other game data beside it (a disc's sheet, pictures and notes
don't count). For a disc compressed here, a DVD's `.chd` usually holds a
checksum of the disc, which `chdman verify` vouches for; a CD's or a
Dreamcast's is unpacked to a scratch folder and compared track by track, which
needs the disc's size in free space. `.rvz`, `.zcci`, `.zcxi` and `.wux` are
read by their own tools. The rest (`.zar`, `.wua`, an Xbox `.squashfs`, a PS3
folder made from RomM's disc image) can't be told, as what they hold isn't
RomM's file any more. In a game that is a folder of files, only the files that
are RomM's count as downloaded: your saves and notes in it stay yours, and
Delete keeps them.

## Space

The top of On this box shows the whole drive as one bar: games from RomM-o-Cera, games from elsewhere,
media (covers, videos, manuals), and Batocera itself with your saves. The
empty part is free space; its striped end is the **Keep free on disk**
reserve (Settings) that downloads never use, so you can see how much is left
for downloads.

- **Free up space**: every game that EmulationStation
  lists, the app's and yours put here another way, least played first (**Y** sorts by size or name
  instead). **A** picks games, or the X Actions menu picks the least played, biggest
  ones until 10, 20, 50 or 100 GB would be freed; check the ticks, then X
  deletes them in one go, after asking: for a game the app downloaded, only the
  files its download wrote; for one put here another way, the same files
  Delete would list for it (a playlist alone, never the discs it lists), and
  the confirm names them. A game copied from a Mac takes the `._` file the Mac
  wrote beside it (`._Game.zip`) too. Saves and states are kept.
- **Clean up leftovers**: partial files and empty folders (empty, or holding
  only files the system makes by itself, like `Thumbs.db` or `.DS_Store`; a
  folder with a manual, cover, save or any other file of yours is never one) that interrupted
  downloads or conversions left behind (including a half-made `.ps3` game
  folder, or a game left part-unpacked when the app closed or the power
  went: **Unfinished unpack**; the `._` file a Mac wrote beside a file that's gone since: **Leftover
  Mac file**; a partial download only when it's one of the app's own downloads, and
  any partial file only once it's been unchanged for an hour), and **copies of games already here
  converted**, whatever put them here: an archive, image
  or loose tracks next to the same game's `.chd`, `.rvz`, `.iso.squashfs`,
  `.zcci`, `.zar`, `.wux`, `.wua` or `.ps3` folder (say `Game.7z` beside `Game.rvz`). Each
  copy names the converted game it duplicates. A copy is only offered when
  the converted game is proven whole and the same game: a `.chd` must be a
  standalone CHD v5 whose header, hunk map and metadata all fit in the file,
  whose tracks (or DVD image) hold the same number of bytes as the copy's
  (its `.cue`/`.gdi` tracks, loose tracks, `.iso`, the ISO a `.cso` decodes
  to, or the tracks in a `.zip`; within a sector per track), and that passes
  `chdman verify`. An `.rvz`, `.zcci`, `.wux` or `.iso.squashfs` must pass
  Check games' quick check and hold an image the size of the copy's (a plain
  `.iso`/`.gcm`/`.wud`/cartridge, or the one in a `.zip`), so a `.7z` or `.rar`
  beside one isn't offered. A `.zar` or `.wua` must pass its footer check, a
  `.ps3` folder what RPCS3 boots it by. A file an `.m3u` playlist or another
  `.cue`/`.gdi`/`.ccd` still points at is never offered (point the playlist at
  the converted files first), nor a `.sbi` or `.sub`, nor a `.zip` holding
  anything besides the disc (a memory card, a walkthrough). Never while a conversion runs, never for a
  file a queued conversion will use, and not on arcade systems (where
  `game.zip` and `game.chd` belong together). Partial downloads still queued
  are kept so they can resume. **A** deletes one, **Y** all of them, and the
  X Actions menu the ones you pick; each asks first, opening on Keep.
- **By system**: where the space went in each folder in `roms`, in the same
  colours as the bar. Hidden folders (names starting with a dot) aren't
  systems, so they aren't listed, but the bar counts their space. Pick a system to free up space in
  just that one: it lists the games EmulationStation shows there, so a file
  EmulationStation hides or doesn't list, or a folder that isn't a system, has
  nothing to offer there. A folder with no games EmulationStation lists says so,
  and where to reach it from a PC (`\\BATOCERA\share\roms\<folder>`).

## Compress games already here

Disc games already on the box that could still be compressed: ones copied
over by hand, or downloaded while a format was off. The scan goes through
every system and lists each one with its game count, size and the format it
would become (CHD, RVZ, squashfs, .zcci, .zar, .wux, .wua, a `.ps3` game folder),
biggest first. An Xbox 360 disc that only starts a package (as an image, or as
a `.zar` made of it before) is listed as becoming a "xenia launcher": it can't
start until then.

- **A** on a system lists its games: **A** compresses one; the **X** menu
  compresses all of them, or the ones you pick.
- **X** on a system compresses the whole system (in the list Activity's
  **Compress games** opens). You're asked first: a big system can take hours.

Games a converter applies to but can't convert come last, as **can't convert**
rows per system: an encrypted 3DS dump, an encrypted PS3 disc without its key
(or with **Decrypt PS3 discs** off), a damaged or LZ4 `.cso`, a file named like the new
one already here ("a file named X.chd is already here (another copy of it, or
another disc or game)": keep the one that plays and delete the other, or rename
one if they're different discs or games), a game still being written (try again in a minute),
another game here that would also become the same file, two of its discs that
would become the same file, a missing track. **A** lists them
with the reason for each. They're left as they are and never queued; fix or
replace the file and it shows up with the others.

It all runs in the background like any other conversion (see
[Conversions](#conversions)), pauses while you play, and each original is
deleted only after its copy checks out. CHD works even with **Compress disc
games to CHD** off (asking for it here is the point); the other formats show
dimmed with "needs a setting" until their switch in Settings → Disc
compression is on. Xbox images that aren't bootable yet are the exception:
with **Make Xbox images bootable** on and Xbox to squashfs off, they're
listed as "to bootable .iso" and only made bootable. Games already queued
don't show up again. Over SSH,
`rb_chd_plan.py` does the same
([Disc compression](disc-compression.md#converting-a-library-you-already-have)).

## BIOS files

Also in Settings. Every system with games on the box: what's complete, what's
missing that your RomM has, what's missing everywhere, and what was fetched
when. **A** gets the missing files of one system from RomM, **X** all of
them (after asking). Each file is matched and checked against Batocera's
checksum; a wrong file already there is kept beside it as `.bak-romm`.
Files go to `/userdata/bios`. A BIOS that Batocera lists as a zip (several
systems of old computers and consoles) is judged the way Batocera judges it, by
the files inside: every one must be there under its name and, where Batocera
lists a checksum, match it. RomM's firmware is matched to such a zip by its
name, and a zip whose files turn out wrong after downloading is thrown away.
A platform's game list offers the same for its system (X › Get BIOS).

### PS4 system modules

For some games shadPS4 needs parts of a PS4's own firmware, its system modules.
**None come with the app, and it gets them from nowhere but your own RomM
server.** You provide them, decrypted, from a console you own.

1. Put them in one `.zip` and upload it to RomM as **firmware** for the
   **PlayStation 4** platform, or put it in RomM's library at `bios/ps4/` and
   rescan PS4. The modules (`.sprx`, `.prx`) can be at the top of the zip or in
   a folder, as long as `libSceLibcInternal.sprx` is with them.
2. On the box, open **BIOS files**, pick **PlayStation 4** and press **A**. The
   PS4 game list offers it too (X › Install PS4 system modules). The platform
   needs at least one game in RomM.

A full set is about 500 MB, and needs twice that free while it's unpacked, on top
of the space Settings keeps free. The download speed limit applies. Keep the app
open until it's done: closing it stops the install, and you start it again.

| Batocera | Where they go |
|---|---|
| 43.1 | `system/configs/shadps4/user/sys_modules` |
| 44 | `system/configs/shadPS4/sys_modules` |

That's where each version's shadPS4 looks; a folder you set in shadPS4's own
settings is used instead. After going from 43.1 to 44, install them again.

- **Modules you put there yourself are never touched.** With any there, the app
  installs nothing, as that would mix two firmwares. To have RomM's instead,
  delete yours first.
- **Another firmware in RomM** is offered, and replaces only the files the app
  installed. Folders for single games (`CUSA…`) are left alone.
- A zip that's damaged, still encrypted or something else changes nothing. Sony's
  own update file (`PS4UPDATE.PUP`) is encrypted and can't be used.

**Play now** asks first when a system has none of the BIOS files Batocera
lists for it: the game would most likely close again at once. One of several
alternatives (a file per region) being there is enough for it not to ask.

### PS4 packages

shadPS4 on Batocera plays a game's unpacked files, never a package (`.pkg`). A
package you download stays as it is, and Activity says "Not playable", until you
turn on **Settings › Disc compression › Unpack PS4 packages** (off by default).
Then:

1. The app asks, and downloads **Orbis** (about 2 MB, x86_64 and 64-bit ARM,
   checked by SHA-256). Orbis is
   [a separate open-source project](https://github.com/Antti/orbis): it isn't
   part of RomM-o-Cera, and it comes from its own GitHub page.
2. Packages you download are unpacked in the background, with their update and
   DLC, and EmulationStation lists the game. Packages already on the box: On this
   box › Compress games already here.
3. A package is deleted only after every checksum it holds matches, Orbis has
   unpacked it, and every file in its list is there with the right size.

**Updates and DLC.** Keep them in RomM in the game's own folder:

```
ps4/Game/Game.pkg
ps4/Game/update/Game v1.09.pkg
ps4/Game/dlc/Extra level.pkg
```

Downloading the game then fetches its newest update and all its DLC too. The
update goes into the game, so it starts as that version. DLC goes to
`roms/ps4/DLC`, where Batocera has shadPS4 look for it. For an update you add to
RomM later, use **Download again** on the game. If an update or DLC can't be
used, the game is still unpacked without it, and Activity says why.

On the box a game is the folder `roms/ps4/Game.ps4game`, with the game's files and
an empty `Game.ps4`, which is what EmulationStation lists. Delete games in the
app: deleting one in EmulationStation removes only that empty file.

While it's unpacked, a game needs room for its packages and the folder. If there
isn't enough, it waits.

It's for homebrew and for unlocked dumps of games you own. What stays packed,
with the reason shown in Activity and on the Compress screen:

- **Packages from the PlayStation Store** are locked to their console. Nothing
  here can open them.
- **Updates that only hold changes** to an earlier version (delta updates), and
  updates for another edition of the game.
- **Damaged or cut short packages**: download them again.
- **Several games' packages downloaded in one folder**: Compress games already
  here unpacks each, inside that folder.

**Games kept as `.zar`.** A game that's already unpacked and packed into one
`.zar` (with its update inside) can have its DLC beside it in RomM:

```
ps4/Game/Game.zar
ps4/Game/dlc/Extra level.pkg
```

The game's page lists the DLC, and the download prompt asks whether to bring it
along (**Get its DLC** fetches it for a game already here). Each
add-on is checked and unpacked to `roms/ps4/DLC`, where Batocera has shadPS4
look, and its package is deleted. This needs Orbis too: until **Unpack PS4
packages** is on, the packages wait in `saves/ps4/dlc-packages` and the download
says so; once Orbis is here, **Get its DLC** unpacks them. Unpacking waits
while a game is running, and while there isn't room for it beside its package.
An add-on folder in `roms/ps4/DLC` that the app didn't make is never
replaced, nor one you've added files to. **Remove its DLC**, and deleting the
game, take only what the app unpacked. An update in RomM's `update/` folder isn't fetched for a
`.zar` game: put it into the `.zar`.

Some games also need [PS4 system modules](#ps4-system-modules), and not every
game runs in shadPS4.

### PS Vita games

Batocera plays them in Vita3K, which runs only what it has **installed**.
EmulationStation lists `.zip` and `.psvita` files, never `.vpk`. RomM-o-Cera
downloads a Vita game as RomM has it and never installs it, so a finished
download says "Not playable" in Activity until Vita3K has the game:

1. Set Vita3K up once (F1 › Applications › Vita3K-config on the box: its wizard,
   then **File › Install Firmware** for the firmware and the font package you
   downloaded yourself). Batocera's own notes in `roms/psvita/_info.txt` have the
   steps.
2. Install the game from its `.zip` (a decrypted dump) through Vita3K's **File**
   menu. Batocera's notes say only the `.zip` form works for now, not a `.vpk`.
3. Give the file in `roms/psvita` its title id in square brackets, as in
   `Lorem Quest [PCSE00000].zip`. Vita3K starts the installed game by that id;
   a file without one only opens Vita3K's installer again. Once the id is in
   the name and the game is installed, the row says **Ready to play**.

To save the space, a `.psvita` file named the same way (`Lorem Quest
[PCSE00000].psvita`, empty) does instead of the `.zip` once the game is
installed. Installed games live in `saves/psvita` (`system/configs/vita3k` on
Batocera 43).

## Check games

The last check's findings, damaged ones first, beside a panel that says what's
wrong with the focused game and what downloading it again does. **Y** runs a
quick check; **X** Actions has **Quick check**, **Full check** and
**Download all damaged again**, which includes games RomM-o-Cera didn't
download and says how many. Under the findings,
[Games ES can't see](#games-es-cant-see) opens with A. Before the first check,
the list starts with **Check now**. B stops a check that's running; when it
finishes, Check games shows what it found. If the drive stops answering or is
swapped mid-check, the check stops and saves nothing. **Download again** on a
finding of a game RomM-o-Cera downloaded replaces the file it shows, even when
RomM's copy comes under another name or format (a zipped cue/bin for a
damaged `.chd`); its row says **downloaded** once RomM's copy is in, and the
next check looks at it. A finding in a copy put here another way can be
downloaded again too: the confirm says it wasn't downloaded by RomM-o-Cera and
lists the files RomM's copy replaces.

**Quick check** looks for missing tracks, damaged zips, disc images cut short
(an interrupted copy: shorter than the disc's own filesystem says) and files
whose size doesn't match RomM. **Full check** also checksums every file and
verifies CHDs — slow, hours for a big library.

Games converted on the box are checked against RomM's copy of what they were
made from:

| Format | Quick check | Full check also |
|---|---|---|
| CHD | sectors against RomM's image | `chdman verify` |
| RVZ | its headers, cut short, disc size against RomM's image | `dolphin-tool` reads the whole disc; its CRC32/SHA-1 must be RomM's |
| `.iso.squashfs` | its superblock, cut short, the image inside and its size (an Xbox game partition cut here counts as right) | the image read out whole; uncut, its CRC32 must be RomM's |
| `.zcci` | its header, cut short, size against RomM's original | every block decoded; CRC32 against RomM's |
| `.zar` | its footer, cut short | its whole SHA-256 |
| `.xbox360` launcher | the package it names is there and is one | the same |
| `.wux` | its header and sector index, cut short, its disc's size against RomM's `.wud` | expanded whole by wuatool; CRC32 and SHA-1 against RomM's `.wud` |
| `.wua` | its footer, cut short | its whole SHA-256 |
| `.ps3` folder | `EBOOT.BIN`, `PARAM.SFO` (with the game's ID), `PS3_DISC.SFB` | every file read to its end |
| `.ps4game` folder | `eboot.bin` and `sce_sys/param.sfo` are there and are what they should be, and so is the `.ps4` EmulationStation lists | every file read to its end |

A check that needs a tool the box doesn't have (`chdman`; `dolphin-tool`,
which turning on GameCube and Wii to RVZ installs; `unsquashfs` 4.5 or later)
counts the game as not verified, and the screen names the tool, rather than
flagging it. A `.ps3` folder is matched with RomM's disc image (`Game.zip`
or `Game.iso` for `Game.ps3`).

If RomM can't be reached, or a list can't be read, the screen says so in red
instead of showing an empty, all-clear list. Go back and open it again to retry.

Games that weren't fully verified (say `chdman verify` didn't finish) or
aren't in RomM under the same file name are listed under **Not fully checked**;
its panel names the games that aren't in RomM. Even for those, a quick check
reads every CHD's own header: a file that only has a `.chd` name, or a CHD cut
short (its index past the end of the file), is **Damaged**.
A file the box can't read shows as **Can't be read** and is left out of
**Download all damaged again**. A quick check keeps the last full check's
findings for files that haven't changed.

The last check's results stay here until you check again. A game whose file
has changed since (replaced or deleted) drops off the list, and so does a
missing file once you delete its game. A check that finds no games left on
the box clears the list.

Damaged games can be downloaded again, one at a time (**A**) or all at once
(X › **Download all damaged again**); a fresh copy replaces a cut-short CHD. To download several findings
again, amber ones included, pick them (X › Pick several) and choose
**Download … again** from the X Actions menu. A damaged game RomM names differently is found
by its RetroAchievements hash, else by the matching title, disc and region;
saves move to the new name and playlists follow. A game downloaded again
replaces the copy the app put on the box (say the CHD it compressed the game
to), not just the file named in the finding. Its row says **queued** while the
download waits or runs; if the download fails, the row says **failed** and the
panel says why, and it can be downloaded again. Once it's done the row says
**downloaded** until the next check, which shows the game as it is then: if it's
broken again, it can be downloaded again.

A folder with no game file in it (only a manual, notes or pictures) isn't a
game: Check games doesn't flag it and the app doesn't count it as on the box.
That's the folder compressing keeps for your own files when it puts the game's
CHD beside it ([Disc compression](disc-compression.md)). Downloading the game
again unpacks into that folder beside your files, and never writes over one of
them: if the download has a file of the same name, it stops and says so. A
folder of that name with no game file named like it in it (another game, a
cheat, a patch, a save, a translation or another release) is never taken for
this game: it isn't counted as on the box, checked or deleted as it. A download
of the game unpacks beside what's in it, never over any of it, and compresses
only the files it brought.

Red findings are certain (a part the game needs to boot is missing); amber
ones are worth a look (some complete discs list dummy files past their end;
a trimmed image, an ISO or a DS or 3DS cart with its padding cut off,
is smaller than RomM's copy and still plays).

### Games ES can't see

The row under the findings. EmulationStation only lists files whose extension the system
takes (its list in `es_systems.cfg`: PS2 and PSP take no `.zip`, N64 takes no
`.rvz`…) and silently skips the rest. This looks through every system folder
— no RomM needed, nothing is checksummed — and lists, by system:

- **Archives the system doesn't take** (a `.zip`/`.7z`/`.rar` in `ps2/`, say).
  **Unpack** shows what's inside, then unpacks it exactly as after a download:
  same safety checks (no paths or links out of the folder, never into a game
  that's already there under that name, nor beside a file of the same name ES
  lists, like a `.chd`: it says to delete the archive if that's the same game,
  or rename one of them if not), converted to CHD/RVZ/… if that's on,
  and the archive is deleted once it's out.
- **Games in the wrong system folder** (a GameCube image in `n64/`): a loose
  file whose extension one to three other systems take. **Move to …** offers
  each of them (a plain GameCube/Wii `.iso` is told apart by its disc header). The game's
  tracks or playlist discs move with it; nothing is ever moved over a file
  that's already there.
- **Files ES can't list here**: no system takes the extension, only launchers
  like Ports do, so many do that it says nothing (`.bin`, `.iso`), or the file
  sits inside a folder (a BIOS chip set, say). Listed so you know.

Every file also has **Delete**, for a leftover you don't want (an archive of a
game that's already here, say). It asks first, naming the size and the tracks
a `.cue`/`.gdi` names in its own folder, each on a line of its own, which go with it, and it takes exactly the files it
named, as they were when it asked. A playlist (`.m3u`) goes alone, never with
the discs it lists, and a track another sheet or playlist also names stays.
Saves and states stay. If RomM-o-Cera installed the file, it forgets it, and
the files it wrote for that game go with it.

To do several at once, pick them as in any list (X › **Pick several files**
or **Pick all**, then **A** picks; see
[Controls](controls.md#picking-several)). The X Actions menu then offers **Unpack**
for every picked archive or **Delete** for all of them, each after one
confirmation. They're done one after another, counted in the top bar and
Activity as they go; one that can't be (a damaged
archive, say) is left as it is and named at the end, and the rest go on.

Skipped: media folders, `gamelist.xml`, hidden and unfinished files, notes,
pictures, saves and memory cards, patches and cheats (`.ips`, `.bps`, `.ppf`,
`.cht`…), backups and parked files (`.bak…`, `.disabled`,
`.torrent`, numbered copies), the tracks a `.cue`/`.gdi` (or the discs an `.m3u`)
names, and the other files of a game folder ES lists a game in. Nothing is
deleted unless you choose Delete and confirm. ES shows unpacked or moved games after its next reload (when
you leave RomM-o-Cera); game info RomM-o-Cera added follows a moved game.

## Conversions

Also in Activity (**X Actions › Conversions**). The conversion running now, with its progress and
time left, then the queue and recent results. **A** on a queued one offers
**Convert next** or **Remove from the queue** (the original stays as it is);
on a failed one, **Try again**. **X** starts the queue now (when nothing is
playing and there's room), and **Y** clears the finished results. One that
waits for room says *Waiting for space*, with what it needs; it starts by
itself once there's room.
Conversions run only while no game is playing, and pause while
EmulationStation is busy. See [Disc compression](disc-compression.md).

## Fill in game info

Game info and media from RomM for games already on the box, matched by file
name: descriptions and details, region, language, screenshot, box art, logo,
title screen, video, manual… ([what goes where](browsing-and-downloading.md#game-info-in-emulationstation)).
Only what's empty is filled — your own scrapes and edits are never replaced,
and art is added only where there's no file yet under the name EmulationStation
gives it (`images/<game>-image.png`…): a file, a link or a folder already there,
whoever put it there, is never written over, so an image that is only the box
art again (what v0.10 and earlier left) stays. Art of yours under those names
that no gamelist entry links isn't linked for you either: link it in
EmulationStation's metadata editor. What the game has is read from EmulationStation
itself as well as `gamelist.xml`, which it writes only now and then, so a game
just filled isn't listed again; a media path to a file that is gone (a game
deleted and downloaded again gets its old entry back) counts as missing. A game counts as complete when it has
everything RomM has for it that [Settings → Metadata](settings.md) asks for:
one RomM has no video or logo for isn't listed for lacking them, nor is one
whose video is over the size limit or whose file RomM couldn't serve (noted
in `media-skipped.json` the first time; a new file at RomM, or a limit it
fits under, is tried again). This does every system; to do just one, use
that platform's list menu, or Settings → Metadata → Fill in game info.

## Game info lost after CHD conversion (v0.6.3 and earlier)

Up to v0.6.3, a game converted to CHD could lose its EmulationStation info
(description, cover, play count) because EmulationStation saved its own lists
over ours. Since v0.6.4 the app hands all game info to EmulationStation
through its API instead, and ships a one-time repair that finds the lost info
in the gamelist backups and gives it back (only empty fields are filled; play
history is merged; your gamelists are backed up first):

```sh
ssh root@<box>
cd /userdata/roms/pygame/rommbrowser
python3 rb_repair.py --dry-run     # what would be restored
python3 rb_repair.py
```
