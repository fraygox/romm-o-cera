# Wii U games

Cemu, Batocera's Wii U emulator, opens three kinds of game file. RomM-o-Cera
can turn a disc image into either of the smaller two, in the background like
the rest of [disc compression](disc-compression.md), paused while a game runs.

| File | What it is | Size | Key to make it | Key to play it | Back to the original disc? |
|---|---|---|---|---|---|
| `.wud` | the whole disc, byte for byte, encrypted | always 25 GB | — | the disc key | it *is* the original |
| `.wux` | the same disc, with each repeated or empty 32 KB sector stored once | usually a few GB | none | the disc key | yes, exactly |
| `.wua` | the game's files, decrypted, in Cemu's own archive | usually the smallest | the disc key, once | none | no |

Most Wii U collections, RomM's included, already hold `.wux` files.

## Which switch does what

- **Wii U to .wux** (on by default): every `.wud` becomes a `.wux`. Nothing is
  lost, no key is needed, and the `.wux` still matches RomM's checksums once
  expanded, so [Check games](on-this-box.md#check-games) can check it.
- **Decrypt Wii U discs** (off by default): a `.wud` or `.wux` whose disc key
  you have becomes a `.wua`. It's the tidiest result: smaller still, and Cemu
  needs no key to play it. It isn't reversible, so it's your choice to make.

With both on, a disc you have the key for becomes a `.wua`, and the rest become
`.wux`. Turning Decrypt on later brings your `.wux` files into
[Compress games already here](on-this-box.md#compress-games-already-here) as
`.wua`. The details, and what's checked before an image is deleted, are under
[Disc compression](disc-compression.md#wii-u-to-wux-on-by-default).

Both use **wuatool**, a small tool (about 3 MB, x86_64 and 64-bit ARM) built
from Cemu's own disc code. The app fetches it by itself once there are Wii U
games to compress; a box without Wii U games downloads nothing.

## Disc keys

Each Wii U disc has its own key. RomM-o-Cera comes with none: it uses the keys
for games you own, from any of these places:

- **Cemu's `keys.txt`**, `/userdata/bios/cemu/keys.txt`: one 32-digit key per
  line (anything after `#` is a comment). It's the file Cemu reads to play
  `.wud` and `.wux` discs, so a key there serves both.
- **`/userdata/bios/wiiukeys/`**: `.key` files (16 bytes each), key lists in
  the `keys.txt` style, or zips of either.
- **Your RomM**, as Wii U firmware (a `keys.txt`, `.key` files, or a zip with
  "key" in its name): copied into `bios/wiiukeys/` when a Wii U disc you
  download, or one already on the box when the app connects, has no key here,
  and when you turn on Decrypt Wii U discs. RomM is asked at most every ten
  minutes.

Every key is tested against the disc itself, so a wrong one is never used. A
disc with no key stays a `.wux`. Compress lists it as can't decrypt, with the
reason.

Cemu reads only its `keys.txt`. So for each `.wud` or `.wux` on the box whose
key is in `bios/wiiukeys/` (or came from RomM) and not in `keys.txt` yet, the
app adds that one key to `keys.txt`, on a line of its own ending in
`# added by RomM-o-Cera`. It does this when a Wii U game is downloaded, when the
app connects to RomM, and when you turn on Decrypt Wii U discs. Your own lines
and Cemu's stay as they are, and no key goes in twice. Keys for discs that
aren't on the box stay out, and a line the app added comes out again the next
time it looks after its disc is gone (deleted, or turned into a `.wua`). To keep a key in `keys.txt`
for good, delete the `# added by RomM-o-Cera` at the end of its line.

A `.wud` or `.wux` that still has no key in `keys.txt` won't start in Cemu.
Activity shows its download as **Not playable**, and says why.

## Updates and DLC

Cemu keeps game updates and DLC outside the game file, in its own storage,
matched to the game by its title ID. They work with any of the three formats,
and converting a disc to `.wua` leaves installed updates and DLC working.

Some later disc printings carry the game's update, and sometimes DLC, on the
disc itself. Cemu ignores those when it plays a `.wud` or `.wux`. When such a
disc becomes a `.wua`, they go into the same `.wua`, each in its own folder as
Cemu's own "Convert to .wua" packs them, so the game starts already updated.

### From your RomM

A game's update and DLC that RomM keeps in its `update/` and `dlc/` folders are
fetched and installed for Cemu, wherever Cemu is on the box. The game's page
lists them ("Update & DLC: Update and 1 DLC · 1.2 GB"), the download prompt
asks whether to bring them along, a game already here has **Get its update and
DLC** in its Actions, and **Updates and DLC with many games** (Settings)
decides for games downloaded as one of many. There is no switch of its own.

Batocera's Cemu keeps installed titles in `/userdata/saves/wiiu` (its `mlc01`):
an update in `usr/title/0005000e/<id>/`, DLC in `usr/title/0005000c/<id>/`,
where `<id>` is the last 8 digits of the game's title ID. Each holds the
decrypted `code`, `content` and `meta` folders. Cemu has no command to install
a title without its window, so RomM-o-Cera writes that folder itself, the way
Cemu's own **File → Install game title, update or DLC** leaves it. Cemu looks
there each time it starts and uses what goes with the game, whichever file the
game is.

Keep each update or DLC in RomM as one title, in one of these forms:

```
wiiu/Game/Game.wua
wiiu/Game/update/Game v80.zip          a zip of either form below (the quickest to fetch)
wiiu/Game/update/Game v80/code/…       decrypted: code/, content/ and meta/
wiiu/Game/dlc/Game DLC/title.tmd       packages: title.tmd, title.tik and the .app files
```

- **Decrypted** (`code`, `content`, `meta`): copied as it is. It needs
  `code/app.xml`, `code/cos.xml` and `meta/meta.xml`, as Cemu asks of a title.
- **Packages** (`title.tmd`, `title.tik`, `.app`, as the eShop served them):
  decrypted while they're installed, every block checked against the hashes
  the title carries. That needs the Wii U common key, and RomM-o-Cera comes
  with no key: put yours as a line in `/userdata/bios/cemu/keys.txt` or a
  file in `/userdata/bios/wiiukeys/`, or keep it in your RomM's Wii U firmware
  (see [Disc keys](#disc-keys); RomM is asked once when no key here fits).
  Every key is tried against the title itself. With none that fits, the
  packages stay as they came: "stays packed: no Wii U common key for it".
  A ticket made for one console only can't be read.
- **A zip** directly in `update/` or `dlc/` holding one of the two: unpacked,
  installed, deleted. A title is hundreds of files, and RomM hands them over
  one by one, so a zip is much quicker.
- Anything else there (a `.wua` holding an update, loose notes) isn't
  fetched. When that's all there is, or the box has no Cemu, the game's page
  only says what RomM has: "in RomM: install them through Cemu".

What happens:

- The files are fetched to `saves/wiiu/dlc-packages` (never into `roms/wiiu`),
  the title is written beside its place in Cemu's storage, checked, moved in
  with one rename, and the fetched files are deleted. So a title needs its
  room twice while it's installed (once more for a zip), and once afterwards.
- Which update: an update holds everything the ones before it did, so only
  the newest is installed. When the name of every update folder or zip gives a
  version of its own ("v80", "(v1.2)"), only the newest is fetched; otherwise
  all are fetched, the newest by the version inside is installed, and the
  others are deleted. An older update is never installed over a newer one the
  app installed earlier. Cemu uses one DLC title per game, so of several the
  newest (then the biggest) is installed: keep one DLC title with all of the
  game's DLC in it.
- Only an update or DLC of that very game is installed, told by the title IDs
  (the game's is read from its `.wua`, from a `.wud`/`.wux` whose disc key is
  here, or from a game folder's `code/app.xml`). One that belongs to another
  game stays where it was fetched: "stays packed: isn't an update or an
  add-on". When the game's own title ID can't be read (a disc with no key
  here), nothing is installed and the files are kept.
- An update or DLC that's in Cemu already and wasn't put there by the app (you
  installed it through Cemu, whatever its version), or that was changed since,
  is never written over: "stays packed: is in Cemu already
  (usr/title/0005000e/…)". A damaged one, or one there's no room for, is kept
  the same way, with the reason; **Get its update and DLC** tries again.
- A title goes in whole or not at all: when one of its files didn't download,
  the rest waits where it was fetched, the download says which file didn't
  come, and **Get its update and DLC** fetches it and installs the title.
- Nothing is installed while a game is running or Cemu is open, and an install
  under way stops when a game starts (it's asked once more right before a
  title takes its place): the files wait and are installed once the game has
  ended and RomM-o-Cera is open.
- If the box loses power during an install, the title isn't shown as
  installed; an older update the app installed stays the one in use, and
  **Get its update and DLC** finishes from the files still here.
- **Remove its update and DLC**, and deleting the game, remove exactly the
  files the app wrote (and any still waiting). Saves (`usr/save`) are never
  touched, nor anything you installed in Cemu yourself.

An eShop game kept in RomM as encrypted packages isn't something
EmulationStation lists. Its download shows as **Not playable** in Activity.
Install it through Cemu's own **File → Install game title, update or DLC**.

## Where Cemu runs

Batocera ships Cemu for x86_64 PCs, and on recent Batocera builds for
Snapdragon handhelds too. wuatool is built for both. The app never offers
Wii U compression on a box whose CPU it isn't built for.
