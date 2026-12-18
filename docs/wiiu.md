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

RomM-o-Cera doesn't install a game's update or DLC from RomM (the files in its
`update/` and `dlc/` folders). The game's page shows that RomM has them, and
their size, under **Update & DLC**. Batocera's Cemu keeps installed titles in
`/userdata/saves/wiiu` (its `mlc01`): an update goes in
`usr/title/0005000e/<id>/`, DLC in `usr/title/0005000c/<id>/`, where `<id>` is
the last 8 digits of the game's title ID. Each one holds the decrypted `code`,
`content` and `meta` folders. Encrypted packages (`title.tmd`, `title.tik` and
`.app` files) go through Cemu's own **File → Install game title, update or
DLC** instead.

An eShop game kept in RomM as encrypted packages isn't something
EmulationStation lists. Its download shows as **Not playable** in Activity.
Install it through Cemu the same way.

## Where Cemu runs

Batocera ships Cemu for x86_64 PCs, and on recent Batocera builds for
Snapdragon handhelds too. wuatool is built for both. The app never offers
Wii U compression on a box whose CPU it isn't built for.
