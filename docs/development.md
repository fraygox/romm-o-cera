# Development

## Running without a box or a RomM

```sh
python3 -m venv .venv && .venv/bin/pip install pygame==2.6.1 requests pillow
.venv/bin/python tools/mock_romm.py --port 8765 &
ROMM_URL=http://127.0.0.1:8765 ROMM_TOKEN=demo \
ROMM_BROWSER_DATA=/tmp/rb/data ROMM_BROWSER_ROMS=/tmp/rb/roms \
  .venv/bin/python tools/shoot.py /tmp/shots "wait:3,shot:home,act:down,act:ok,wait:2,shot:platforms"
```

`shoot.py` steps: `wait:<s>`, `act:<up|down|left|right|ok|back|x|y|l1|r1|start|select>`,
`type:<text>` (search/edit fields), `shot:<name>`. Add `ROMM_BROWSER_SCALE=3`
to render at 4K. On a Batocera box (its SDL has no headless driver) run it
with `SDL_VIDEODRIVER=x11 DISPLAY=:0`. With `SHOOT_SETTLE=1` a `wait:<s>` ends
as soon as the app has settled (no background load or download running; `<s>`
stays the cap), and `SHOOT_TRACE=<file>` logs the app's state before each step.

The mock library is freely distributed homebrew / open-source games plus
invented "lorem ipsum" titles, with generated covers — keep it that way: no
commercial game names in screenshots, tests or fixtures.

## The screenshot harness

The whole UI at once: every screen and dialog (the theme picker, Custom,
Game night, Backlog and Home's For you shelf included), in the Xbox, PlayStation,
Nintendo and keyboard styles, with a contact sheet (`index.html`). It starts
its own mock RomM and fake EmulationStation, and fails on a hint that
bypasses the glyph helper:

```sh
.venv/bin/python tools/shots.py /tmp/shots [--styles xbox,kb] [--scenes settings,downloads]
.venv/bin/python tools/shots.py /tmp/shots --readme     # also refresh the README's screenshots/
```

Each scene is drawn once the app's background loads have landed (at most 200
frames); `--fixed-wait` always waits a full 50 instead. `--readme` copies the
Xbox-style scenes named in `README_SET` (at the end of `tools/shots.py`) to
`screenshots/`; `tools/release.py screenshots` runs exactly that. A new
README picture is a new `README_SET` entry. `--theme xbox_oled` (any `theme`
key) draws every scene in that theme; `screenshots/themes/` comes from it,
copied by hand.

`ROMM_BROWSER_FIT=1` turns on the fit check: every scene's frame is checked for
the app's own text (what `tr()` made, never RomM's names) cut with "…", a hint
left off the hint bar, text past the edge of what it's drawn on, and letters
over another text's. `OUT/fit.txt` lists them by scene (`fit.json` for tools);
a row's line cut while the row isn't focused is listed as `slides` (it slides
when focused). Run it per language (`-e ROMM_BROWSER_LANG=de`), with
Batocera's CJK fonts mounted at `/usr/share/emulationstation/resources` for
Japanese, Chinese and Korean. `tools/fit_report.py OUT.json DIR...` turns the
runs into the list of translations too long for a place that can't grow, for
the translators. `tests/test_fit_languages.py` runs it on the main screens in
German, Spanish and Russian.

## The documentation site

<https://fraygox.github.io/romm-o-cera/> is built from README.md and docs/ by
`.github/workflows/docs.yml` for each stable release (it describes what Stable
users have), or now with `tools/release.py docs`. `tools/docs_site.py`
reshapes the GitHub Markdown into pages (README.md becomes Home, Install and
Credits), and `mkdocs.yml` lists them. Edit README.md and docs/, never
build/. To preview:

```sh
python3 tools/docs_site.py && pip install -r tools/docs-requirements.txt && mkdocs serve
```

`mkdocs build --strict` fails on a broken link or anchor, so the site never
publishes one. A new page in docs/ also needs its place in `mkdocs.yml`'s
`nav`, a row in docs/README.md, and one in the README's Documentation
table.

## Releasing

Every commit goes to GitHub's `main`; GitHub Actions builds from there, and
`tools/release.py` drives it. There are two channels, picked on the box in
Settings → Update channel:

- **Nightly** follows `main`. Each push that changes the app is tested and
  built as `VERSION+nYYYYMMDD.HHMM.<commit>` (UTC) and replaces the rolling
  `nightly` prerelease (`.github/workflows/nightly.yml`). It's never GitHub's
  "latest", so Stable installs and older versions don't see it.
- **Stable** is a tagged release, `vX.Y.Z`, with its notes in `CHANGELOG.md`
  (`.github/workflows/release.yml`; the docs site updates with it).

A nightly sorts after the release it was built on and before the next:
0.8.1 < 0.8.1+n20261012.1903.ab12cd3 < 0.8.2. Back on Stable, a box keeps
its nightly until a release is newer (never a downgrade).

```sh
tools/release.py setup                    # once per clone (git hooks; see below)
tools/release.py push                     # ship new commits; the nightly builds itself
tools/release.py nightly --wait           # build the nightly now and watch it
tools/release.py changelog                # what the next release's notes would say
tools/release.py review [--notes notes.md]   # open or update the release's pull request (below)
tools/release.py stable --dry-run         # preview: version, title, notes
tools/release.py stable [--bump minor] [--notes notes.md] [--summary "…"] [--no-screenshots] [--wait]
tools/release.py screenshots              # refresh the README screenshots (commits them)
tools/release.py docs                     # publish main's docs site now
```

Notes no commit subject carries (upgrade advice, known issues) go under
`## Unreleased` in CHANGELOG.md: nightly notes show them, and the next
`stable` folds them into its section.

`stable` bumps `VERSION` and `RELEASE_DATE`, adds the CHANGELOG section
(written from the commits since the last release, grouped by Conventional
Commit type, unless `--notes` gives it), refreshes the README screenshots,
commits `chore: vX.Y.Z`, tags it and pushes. The release workflow tests the
tag, builds it and publishes the release; nothing is published if a test
fails. Screenshots need Python with pygame: `ROMM_PY` names it (for example
a docker image). Commit subjects become the notes, so write them for users:
`fix: covers that didn't load are fetched again`.

**The release's pull request.** Commits go straight to `main`, so the review
happens once per release. A branch named `stable` trails `main` and only moves
at a release, and `tools/release.py review` opens a pull request from `main`
into it: everything since the last release. The tests run on it,
[CodeRabbit](https://www.coderabbit.ai) reviews it (`.coderabbit.yaml`) and
SonarQube Cloud analyses it (`.sonarcloud.properties`, automatic analysis: no
CI step). Fixes are committed to `main` as usual and the pull request follows
them. `stable` refuses to cut the release unless that pull request is open, is
at `main`'s commit, and none of its checks failed or is still running
(`--skip-review` cuts it anyway); read the reviews' comments yourself, the
script only looks at the checks. The release then moves `stable` up to its
tag, which GitHub shows as the pull request merged. Nothing builds from
`stable`: nightlies still follow `main`, and a release is still its tag.

`stable` moves in the same push as the tag (`git push --atomic`: all of
`main`, the tag and `stable`, or none), before the release workflow has
published anything. Only the release's pull request reads the branch
(`tools/release.py review` and `.coderabbit.yaml`), and the commits it then
shows as merged are the ones that pull request reviewed; the app's updater and
`install.sh` read GitHub's releases, so a box sees nothing until the workflow
publishes. When the workflow fails after the push, rerun it (`gh run rerun
<run id> --failed -R fraygox/romm-o-cera`) if the failure was a passing one.
When the tagged commit itself is at fault, fix it on `main` and cut the next
version: its pull request holds the fix alone, and its notes have to cover
the unpublished version's changes too.

On a box, `VERSION=nightly` installs the nightly from the shell:
`curl -fsSL https://github.com/fraygox/romm-o-cera/releases/latest/download/install.sh | VERSION=nightly sh`.

### Public commits

Commits are public once pushed. `tools/release.py setup` turns on the hooks in
`tools/hooks/`, which run `tools/check_public.py` before each commit and push:
the author and committer must be `public.email`, and no message or added line
may match a `public.deny` pattern. Both are set per clone in git config, never
in the repo:

```sh
git config public.email you@users.noreply.github.com
git config user.email you@users.noreply.github.com
git config --add public.deny 'your-name|your-domain\.example'
```

## Converter tool builds

Three converters download a tool built here that the box doesn't have, the
first time their switch is turned on in Settings (a fourth, Orbis for PS4
packages, is another project's program, downloaded from its own release). Each
of the three is built in a container from
pinned sources by `make.sh`, packed with its licenses and exact source by
`package.sh`, and published as its own GitHub release
(`dolphin-tool-2609b`, `xbox360-tools-2610a`, `wiiu-tools-2610b`); the app pins
each archive's URL, size and SHA-256 in `romm/tools.py`
(`ROMM_BROWSER_<TOOL>_URL` and `_SHA256` point it at a local build).

- `tools/dolphin-tool/`: dolphin-tool for GameCube and Wii to RVZ, built
  from a tagged Dolphin release:
  `make.sh [x86_64|aarch64]` then `package.sh [x86_64|aarch64]`. The ARM
  build is a cross-build; test it on real ARM hardware: under qemu-user it
  hangs at startup (Dolphin's udev hot-plug listener waits on a real-time
  signal qemu-user uses itself).
- `tools/xbox360-tools/`: extract-xiso and zarchive for Xbox 360 to .zar,
  x86_64 only (Batocera's xenia packages are x86_64 only); ZArchive is the
  commit the xenia-canary Batocera ships pins, so the reader matches.
- `tools/wiiu-tools/`: wuatool for Wii U discs, built on Cemu's disc code
  and ZArchive, with a self-test on synthetic discs; see
  [Disc compression](disc-compression.md).

## Tests

```sh
pip install -r tests/requirements.txt
python -m pytest tests                       # logic + downloads/UI vs the mock RomM
docker build -t rb-test:local tests/         # or in a container (tests/Dockerfile):
docker run --rm --user $(id -u):$(id -g) -e HOME=/tmp -v $PWD:$PWD -w $PWD rb-test:local \
  python -m pytest -q -p no:cacheprovider -n 6 --dist worksteal tests
ROMM_CONTRACT_URL=https://romm.example.com ROMM_CONTRACT_TOKEN=rmm_… \
  python -m pytest tests/test_contract.py    # your RomM still has the API the app uses
python tests/contract/disposable.py --tag 5.5.2   # same, against a throwaway RomM (needs docker)
```

`ruff check .` lints with the few rules in `ruff.toml` (undefined names, unused
imports and variables, a name defined twice); the tests workflow runs it before
the suite. `pipx run ruff check .` needs no install.

The suite runs in parallel with the optional `pytest-xdist`
(`python -m pytest tests -n 6 --dist worksteal`, about 70 s; `-n 12`, about
45 s; the `rb-test:local` image has it); without it the tests run one after
another and take a few minutes. `--dist worksteal` matters: the screenshot
harness is four ~30 s tests (one per controller style), and `tests/conftest.py`
puts one at the head of each worker's share (`SLOW_FIRST`) so idle workers take
over the rest instead of waiting on one worker running them back to back. A new
test that takes more than ~10 s belongs in `SLOW_FIRST`. The tests are independent of order and of each other, and
each xdist worker starts its own mock RomM. Some read the docs: the
`config.json` table in [Settings](settings.md) must list every key with its
default.

The contract tests are read-only and download only the smallest file they
find. `disposable.py` is handy before upgrading RomM: run it with the new tag
first. It needs only docker and `requests` on the host: when your Python has no
`python-socketio`, `pytest` or `pygame`, it scans and runs the tests in the
`rb-test:local` image (and builds the image if it isn't there). `--in-image`
does that even when your Python has them.

### Format tests on a test box

`tools/formats/` compresses and plays every format the app changes, on a
throwaway Batocera box, the way a user does it. There is one case per converter
and system in `rommlib.CONVERTERS` (`createcd-psx`, `rvz-wii`, `zar-xbox360`, …),
plus `xiso-xbox` (Make Xbox images bootable) and `ps3decrypt-ps3`.
`tools/formats/cases.py` builds them from the table, and lists for each case
the files whose change should make it run again. `tests/test_format_cases.py`
keeps the cases in step with the table.

For each case the runner copies an input from your own library onto the box as
`fmt-<key>.<ext>` (cue and gdi sheets are rewritten to the new track names). It
places the BIOS files Batocera's own list asks for by MD5, then launches the
original through EmulationStation's API as a control. Next it compresses the game
with the app's own planner and worker (`rb_chd_plan.py`, `rb_chd.py`; the tools
the app downloads are installed with `install_tool`) and checks the result the way
Check games does. Last, it launches the result. A game counts as playing when the
emulator is still running after about 25 seconds, the launch log shows no load
failure, and the middle of a screenshot changed, isn't blank, and isn't the
emulator's own window or an error box.

```sh
tools/formats/run.py --pick --library ~/roms --bios ~/bios [--lab ~/homebrew]   # local/formats/inputs.json
tools/formats/run.py --box 127.0.0.1:2222 --base 43.1 --changed-since v0.13.1  # or --cases K1,K2, or --all
tools/formats/run.py --box 127.0.0.1:2223 --base 44 --changed-since v0.13.1
tools/formats/run.py --box 127.0.0.1:2222,127.0.0.1:2224,127.0.0.1:2226 --base 43.1 --all   # three boxes share the cases
```

A box plays one game at a time, and most of a case is the two launches, so one
box takes over an hour for every case. Give `--box` several boxes of the same
Batocera and each takes the next case when it's free, the long ones first: the
run takes about its share, and never less than its longest case. Nothing about
a case changes, so the results are the ones a single box gives.

- `--pick` takes the smallest suitable file per case and records which one in
  `local/formats/inputs.json` (git-ignored). Game names stay there, and nothing
  else the harness writes names them. When a format exists only in another form
  (GameCube/Wii `.iso` from `.rvz`, Wii U `.wud` from `.wux`), the input is made on
  the box with the app's own tool.
- Results: `build/formats/<base>/<key>.json`, `summary.md`, and the screenshots.
  The run exits with 1 when a case that could be judged failed: the result
  doesn't compress or doesn't pass the check, or the original plays and the result
  doesn't. A case is **unjudged** when neither plays on that box, or both run but
  the box's screenshots can't show the picture. A VM without a real GPU can't run
  every emulator, and the result says why.
- Use a test box only. The harness turns off EmulationStation's "missing BIOS"
  question, changes the converter settings, and sets the space to keep free to 1 GB.
- `local/formats/passed.json` records each case's last outcome per base with a
  hash of its files, as each case ends: a run that is stopped keeps what it
  finished, and `--cases` runs the rest. `tools/release.py stable` refuses to cut a release when a
  case's files changed since the last tag and it hasn't passed on 43.1 and 44 for
  that code. `--skip-format-tests` overrides this and prints what was skipped.

## Adding a setting

Every `config.json` key is one `Setting` in `rommlib.SETTINGS` (`romm/config.py`), in the order
the file is written in: its default, and for a Settings row its row id, label,
grey line and help. A plain switch (`kind="onoff"`) or a list to cycle
(`kind="choice"`, with `choices`) needs nothing more than its place in
`SettingsScreen.items()`, under its section's `§` header (`SettingsScreen.SECTIONS`
names each section's row on the hub); `SettingsScreen.SHOW`, `NEEDS` and `EFFECTS` hold a
choice's value text, what the box must have, and what a change re-wires. Any
other row is written by hand in `items()` and `action()`. Add the key to the
table in [Settings](settings.md) too (a test checks). `tests/settings_golden.json`
records the whole Settings screen, so a new or changed row fails
`tests/test_settings_schema.py` until you rewrite it on purpose with
`ROMM_GOLDEN=force` and check the diff. Renaming a key: add
`old: new` to `rommlib.RENAMED`, so the user's value moves over.

## The romm package

The engine is the `romm/` package; `rommlib.py` is its front, and the UI,
the workers, the tests and the screenshot harness use `rommlib.X` only.
rommlib imports every module at once, and they reach each other as siblings.
The modules:

| Module | Holds |
|---|---|
| `romm/core.py` | data paths, platform constants, errors, log, atomic writes, queue locking, `try_lock` (a lock file taken only if free), small helpers (sizes, names, a rom's download path `rom_dest`, free space, spawning) |
| `romm/config.py` | `config.json`: the `Setting` table, load/save/migrate, URL and verify helpers, download hours, conversion threads, keep-free space |
| `romm/discs.py` | incomplete-image checks, XISO, .cso, cue/gdi sheets |
| `romm/es.py` | EmulationStation: its API client (`EsClient`), notify, the waiter that has ES start a game once the app has quit (`launch_when_closed`) and is the net under that hand-back (it restarts an ES whose window the compositor dropped, read from `COMPOSITOR_LOG`; `watch_es_when_closed` is that net alone, for a plain exit), m3u, game files, delete, systems, hashes and counts |
| `romm/covers.py` | the cover cache |
| `romm/net.py` | the HTTP session every request goes through: shared connections, a per-server limit that backs off when the server is busy, retries |
| `romm/api.py` | the RomM API client and pairing. Several games asked for by id go through `Api.roms_by_id()` (or `Api.rom_batch()` where the caller keeps its own one-by-one path), never a loop over `Api.rom()`: one request for up to `ROM_IDS_MAX` (500) of them with RomM 5.5's `rom_ids` and `with_files`, in the order asked, a game RomM has lost absent. The record is RomM's list record with its files: `Api.rom()`'s less what is yours alone (`all_user_notes`, `user_saves`, `user_states`, `user_screenshots`, `user_collections`), so a caller that reads those stays on `Api.rom()`. A RomM older than 5.5 ignores `rom_ids` and answers an ordinary page; `rom_batch()` sends `limit=1` with it, so such an answer is one game, tells that from the games asked for, and keeps what it found per server for the session (`ROM_IDS_OK`): one request a game from then on, as before. A request for many that fails (RomM too slow over games of thousands of files) makes `rom_batch()` answer None that once, nothing kept about the server, so the caller's one-by-one path runs and what one request a game could fetch still comes; only a refused token or certificate is raised. `roms_by_id(ids, some=True)` is for a caller that takes what there is (a disc set's other discs): asked one each, it stops at the first game RomM fails on and returns those before it. `Prefetch(..., many=)` is the same for a loop that reads records in order (Check games) |
| `romm/tools.py` | the tools a converter downloads (dolphin-tool, the Xbox 360 tools, wuatool, Orbis), each described once as a `ToolSpec` (pinned archives, Settings row state, credits' commits) that its Converter names (`Converter.tool`), and their one installer |
| `romm/bios.py` | BIOS checks and fetching |
| `romm/savebackup.py` | saves made on the box, sent to RomM as versions in the box's own slot (Back up my saves to RomM): `backup_round()`, run after `play_sync_round()` by the app at each connect and by `rb_watch.py` after a game; what was sent is in `save-backup.json`. Upload only, by the rules and file checks of `romm/saves.py` |
| `romm/shots.py` | screenshots taken on the box, sent to the game they show in RomM (Send my screenshots to RomM): `shots_round()`, run after the plays and saves by the app at each connect and by `rb_watch.py` after a game; a screenshot is matched by its time to a play whose times are certain (ES's playcount up by exactly one since the last look), else left alone. State: `screenshots.json` |
| `romm/saves.py` | the user's save from RomM for a game that has none on the box: with a download (`restore_save`, called once the download is recorded) or asked for from the game's page (`bring_save`, which also says why nothing came; `save_wanted` and `romm_saves` for the page's fact and action): the short table of systems whose save is the same file in RomM and on the box (`SAVE_SYSTEMS`, each checked on a Batocera 44), the check that the box starts the system with that core (Batocera's defaults file, `batocera.conf`), and a write that never lands on an existing file nor leaves part of one: the save is written whole under a name of the app's making, then given the emulator's name in one step (`core.publish_new`: a hard link, else a rename that refuses to replace; a drive that can do neither gets no save, the game's page saying one can't be brought) |
| `romm/patches.py` | patches RomM keeps with a game, played by RetroArch's soft-patching (see [Patches](#patches)): which of a game's files count (`romm_patches`: the `patch` category, `.ips`/`.bps`/`.ups`, not one lying beside the game, which comes down with it), the systems and cores it was checked with (`PATCH_SYSTEMS`; the box's emulator is asked as for saves, `saves.emulator_elsewhere`), what stands for a game on the box (`patch_state`: the one that's on, one the game came down with (one of its own recorded files), another's patch in the way, a save the game has), and `apply_patch` / `remove_patch`: the file goes beside the one EmulationStation starts, under its name, never over a file. The module's header lists what holds at every step and after a stop at any of them (never a file the app didn't make, known by what `file_sig` told of it once written and never by its name; no patch under the game's name the record doesn't already note; never part of one there; a stop leaves the patch that was on or the new one; a change that fails keeps the one that was on). The bytes are staged whole and durable as a new file, in the app's own `patch-stage` folder when the game is on the same drive (so nothing unfinished is in the owner's folders), else in the game's folder as `.romm-patch-<id>-<random>.tmp`; then the record notes the change (`"next"`: the name the file will have, where it's staged, its `file_sig`, which a file keeps when it's given a name); then the file gets the game's name by a hard link (or, on a drive without them, a rename that refuses to replace: `core.publish_new`, which says which it was; a drive that can do neither gets no patch, since the patch is never written straight under the game's name), or, when the app's own earlier patch has the very name, by swapping names with it in one step (`core.exchange_files`) and only then telling what came out: the earlier patch goes, another program's file gets its name back and the change answers as for a patch in the way (a drive with no such swap: the earlier one is moved out first, the new one named only if nothing has the name; what a drive answers is never taken for what it did: both names are looked at before and after, and exFAT as Batocera mounts it, exfat-fuse, which answers "swapped" and has written the new file over the other, gets the change recorded as done and is asked for no swap again); last (`_settle`, which is also what runs before every change to finish or drop what a stop left) the earlier patch under another name goes, `"next"` becomes the note and the staged name is cleared. Only files the note tells as the app's are removed (`library.noted_file`, `library.patch_files`), and none by its name after a look at it, since another program could put its own file there in between: `library.remove_own` moves it out to a hidden name first (`core.take_file`, never over a file; into `patch-stage` or beside the game), tells it there by its `file_sig`, and deletes it there or puts it back without replacing anything (should the name be taken by then, it stays under the hidden name, noted by no record, and the removal fails). One rule tells a patch as the app's wherever that's asked (`library.same_patch_file`, which also tells whether a file is still the one a confirm named, `still_pinned`): size, inode and modification time as `file_sig` noted them, and on a drive that gives a file another inode number after a restart (`core.renumbers_files`, read from the mount table: FAT and exFAT by the kernel's drivers, and exFAT by exfat-fuse, which is `fuseblk` there as NTFS by ntfs-3g is, so the drive's own name at its start is read to tell the two; ntfs-3g and every other or unknown drive keep the inode) size and modification time alone, which were seen on Batocera 44 to read the same before and after the caches are dropped and the drive is mounted again (whole seconds with exfat-fuse, 2 s with FAT, 10 ms with the kernel's exFAT, from the moment the file is written); by the same rule, and for patches only, a game the app downloaded to such a drive still gets them after a restart (`patches._game_as_recorded`), while what the app may delete of the game itself keeps the rule for games. A stop between the two steps leaves the file under that hidden name. One that won't go keeps its note: the change asked for fails instead of noting another over it. A record that can't be read for the last note once the new patch has its name doesn't fail the change (the patch is on; `"next"` still notes it). A staged file whose writing a power cut stopped before the record was written is noted nowhere and stays where it is. One change at a time a game (`patch_busy`). The record notes it (`"patch"`: path, `file_sig`, RomM's name and file id; `library.own_patch`), `Library.take_patches` deletes it with the game on every path that deletes or replaces a game's files (`uninstall`, `es.delete_game`, `delete_theirs`, `delete_unseen`, the Downloader's replacing of an old copy), `Library.update` deletes the patch of a record dropped any other way (a patch that won't go keeps its record, as one of no game file, so it's never taken for the owner's: `take_patches(failed=)` hands the caller what stayed, to say the delete was incomplete), and `mark` keeps the note when the game is downloaded again under the same name (a patch named after a file the record no longer holds goes, and so does one a record of no file left where the game's file now is: the file first, its note only once it's gone, and `mark` returns what wouldn't go, still noted) |
| `romm/ps3.py` | PS3 discs |
| `romm/wiiu.py` | Wii U discs: disc keys (Cemu's keys.txt, bios/wiiukeys, RomM's firmware) and the check before a .wua |
| `romm/switch.py` | Switch `.nsz` and `.xcz`: a solid one rewritten block-compressed, the only kind Eden plays |
| `romm/switchkeys.py` | the user's own Switch keys, copied from RomM's Switch firmware to where Eden reads them |
| `romm/ps4.py` | the user's own PS4 system modules, from a zip in RomM's PS4 firmware to shadPS4's folder |
| `romm/pkg.py` | PS4 packages: what one is, from its header, which update and DLC go with it, where they land, and the check of the `.ps4game` folder it becomes; and the folder a PS3 package's header names (`ps3_pkg_folders`), checked before RPCS3 is started on it. Orbis, which unpacks them, is another project's program, downloaded from its own release when the switch is turned on; never bundle or mirror it |
| `romm/azahar.py` | 3DS: a decrypted `.cia` installed by Azahar itself (`azahar -i`, no window), the `.app` hard link ES starts it by, and the record of exactly what each install made (`azahar.json`: written before Azahar starts, so what an install left when the app was killed is known as the app's and cleared before the next try). The installer goes once it's in: `Downloader._drop_installers`, the one rule for a game an emulator installs (a `.cia`, a PSN package), which keeps a game from taking its space twice; the record then names what starts it, and lists what went under `installers`. A game's update and DLC `.cia` files are titles of their own (`0004000e…`, `0004008c…`), each with a record of its own (`"<rom id>:<title id>"`, with the `.cia` paths it stands for under `from`); `cia_info` reads a `.cia`'s title id, version and whether it's encrypted from its TMD, `n3ds_title` a game file's title id (a `.cia`, a cartridge image, a `.zcci`) |
| `romm/cemu.py` | Wii U: a game's update and DLC as Cemu keeps installed titles (`saves/wiiu/usr/title/0005000e/<id>`, `0005000c/<id>`: `code`, `content`, `meta`, decrypted). What a folder holds (`title_info`: a decrypted title by its `code/app.xml`, read as Cemu reads it, or eShop packages by their `title.tmd`), a game's own title id (`wiiu_game_title`: a `.wua`'s folder name, a disc's partition table with its key, a game folder's `app.xml`), and `title_build`, which writes one into a new folder: a decrypted title copied, packages decrypted the way Cemu's `FST.cpp` reads them (title key from the ticket with the owner's own common key, each of their keys tried on the title; plain contents against the TMD's hash, hashed blocks against their SHA-1; links to the game's own files left out). Cemu has no command to install a title, so nothing here starts it. Tests build titles and packages with made-up keys (`tools/wiiu-tools/mkdisc.py`) |
| `romm/rpcs3.py` | PS3 packages through RPCS3 on Batocera 44: where its storage is, whether packages can be installed here, one package installed by RPCS3 into an empty folder of the app's with settings of the app's, and its log read for the result |
| `romm/extras.py` | a game's update and DLC from RomM (Switch, Xbox 360, PS3, 3DS, Wii U, and a PS4 game's DLC): which files, where they go (an Xbox 360 one unpacked into xenia's content folder; a PS3 one, and a PSN game, moved into RPCS3's storage file by file, `install_ps3`; a 3DS one installed by Azahar, `install_3ds`: only this game's, the newest of several for one title, never over a newer one or a title the app didn't install; a Wii U one written into Cemu's storage, `install_wiiu`, under the same rules: built beside its place, recorded file by file just before the one rename that puts it there), what's here, and Eden's External Content |
| `romm/stfs.py` | Xbox 360 packages (STFS): what one holds, and its files unpacked with every block checked against the package's SHA-1; the digital games (arcade titles, games on demand) in a folder, which get a `.xbox360` file |
| `romm/convert.py` | conversions: the Converter table, Z3DS, .zar checks, the conversion queue (the screens read what the worker publishes through `conversions_state()`, never its files) |
| `romm/library.py` | installed.json (`Library`: everything outside reads its records through `snapshot()`, never its lock or fields; a damaged file is kept as `.bad-<date>` and carries on from what `salvage_records` gets out of it, filled in from `installed.json.bak` (a copy of the file as of a good write, at most a minute old; never a hard link, which damage in place would take too); `LibraryUnreadable` only when it can't be read right now or that copy couldn't be kept), what counts as a game file in roms/ (`is_game_name`: never a `.part`, save, state or image), deleting a game (`uninstall`: `GameBusy` while it converts), multi-disc sets (`disc_info`), what ES starts (`play_target`, `primary_path`), gamelist entries (`gamelist_entry`; what of RomM's record becomes which ES field and media tag: `es_media`, `es_region`, `es_lang`), RomM resource paths (`resource_path`, `manual_path`), the media-skip notes (`media-skipped.json`: `record_media_skip`, `skipped_tags`), and a game under a new file name (`migrate_saves`, `fix_m3us`) |
| `romm/leftovers.py` | files a download or conversion left behind |
| `romm/update.py` | release checks and the in-app updater |
| `romm/downloader.py` | downloads: the queue, the workers, space planning; and the emulator installs that wait (`installs-pending.json`: a 3DS `.cia` (a game, or its fetched update and DLC) or PS3 package is recorded as downloaded first, its install noted before it's tried and never waited for in a download's thread; `Downloader.install_pending()`, run by the app at its start and every `INSTALL_EVERY` seconds, does the ones a game, the app closing or a power cut held up; a Wii U game's fetched update and DLC wait the same way, `WAITING_SYSTEMS`) |
| `romm/audit.py` | Check games, and game info for games already here |
| `romm/unseen.py` | games EmulationStation can't see |
| `romm/qr.py` | a small QR code encoder (byte mode, versions 1-6) for the Documentation row |
| `romm/remote.py` | games sent to the box from RomM's web page ("Install on device"): `remote_plan()` and `remote_first()` decide what to queue, report or cancel from what RomM says the box holds and the downloads here; the small store of what the box queued (`remote-installs.json`). The calls are in `romm/api.py` (`device_pair_start/poll`, `Api.installs_claim`, `Api.install_report`). `remote_round()` is one whole round, run by the app (`App.remote_tick`) and, while the app is closed, by `rb_dl.py` beside its queue (`remote_hook()`); `rb_watch.py` only asks whether there is something (`remote_waiting()`), and `remote_service_set()` writes the Batocera service that starts it. RomM is told "done" for a request that named update or DLC files only once those are on the box: `remote_account()` accounts for every file the request named, for what is asked of the downloader (`remote_ask()`: those files and no others, `_extras_named` on the job's record makes its `_extras_want` the whole of what it fetches, `extras_named()`; `Downloader._ask()` joins an ask to the download a game already has without ever making that less) and for what RomM is told (`remote_first()`, `remote_settle()`; `remote_unlisted()` when the game is gone from RomM). The whole table is under [A game sent from RomM with update or DLC files](#a-game-sent-from-romm-with-update-or-dlc-files). A round asks `hold()` (a game is being played) again right before it queues, after its requests, and notes a request as queued (and a kept collection's games as seen, `kept_round()`) only once `Downloader.saved()` says the queue holding them is on disk |
| `romm/push.py` | hearing from RomM at once that a game was sent to the box or cancelled: `Push`, a thread holding a long-poll connection to RomM's Socket.IO namespace for devices (`/devices` at `/ws/socket.io`, Engine.IO 4 polling over its own `requests.Session`, so a held request never counts as RomM being busy for the shared one). `App.push_sync` starts and stops it; an event only brings the next `App.remote_tick` round forward |
| `romm/tracked.py` | collections kept on this box: the store (`kept-collections.json`: per collection, the game ids it held when last looked at) and `tracked_plan()`, which finds the games added since from RomM's collection lists. `App.track_tick` runs a round every `TRACK_EVERY` seconds and queues them with `queue_bulk`; `App.keep_collection`/`App.kept` and the Keep on this box row are the UI's side (`rbui/screens/collection.py`). The app and the background downloader both write the store: every change goes through `tracked_update()` (read, change and save under a lock; `App.track_save` for the app, which then takes the file's records for the ones it keeps, and keeps a change that couldn't be saved to save it with the next one, by itself every `REMOTE_EVERY` seconds and as the app exits), never a save of a copy read earlier, and the app reads it again when it takes the queue over |
| `romm/onbox.py` | which RomM games are on this box, known ahead of the screens that count them: `OnBox` (per platform, the ids here by `Library.is_installed`'s rule, saved per server in `on-this-box.json`) and `onbox_pass()`, which lists a platform from RomM again only when its signature changed (the box's: the folder's game names no install record owns, and the live records' ids; RomM's: the platform's count, size and date). An install record in a folder that isn't its platform's (the platform map changed since) is asked about once (all of them in one request, `Api.rom_batch`; `Api.rom` each from a RomM that can't) and counted for its platform (`OnBox.owners`). `App.onbox_tick` runs it off the UI thread (`onbox_soon` asks for a look, `onbox_note` follows a download or a delete at once) and `App.here_ids` is what Collections and Home intersect with a collection's `rom_ids`; Platforms and a platform's list read `OnBox.count` |
| `romm/mine.py` | your side of RomM, read-only: statuses and lists (`USER_LISTS`), notes, RetroAchievements progress, screenshot paths; a game's text walkthroughs (`walkthroughs()`, `walkthrough_lines()`) and the place a text read in the app was left at (`reader.json`) |
| `romm/elsewhere.py` | games from elsewhere, the ones with no install record: which they are (`elsewhere_games`), RomM's game for one (`find_copy`: its name, then its bytes, then its title) and whether it's RomM's copy byte for byte, whatever either is packed in (`same_copy`); `Downloader.take_in` then puts it on record |
| `romm/compare.py` | Compare with RomM per platform or collection, which backlog games fit now, plays here (from ES) |
| `romm/plays.py` | what was played on the box, told to RomM (Tell RomM what I play): `play_sync_round()` compares ES's play time of the app's games with the last look (`play-sync.json`) and sends RomM a play session for the growth; a game seen first only sets where it starts from. Run by the app at each connect (`App.play_sync_now`) and by `rb_watch.py` while the app is closed and no game runs, when a gamelist changed (`gamelists_signature()`) |
| `romm/music.py` | menu music: the sources that pick RomM jukebox tracks (`MUSIC_SOURCES`), the plan under the space cap, and `sync_music()`, which keeps the app's folder in EmulationStation's music folder in step and removes only what it placed; `fetch_music()` and the listening cache for tracks played in the app; `build_music_index()`, `music_groups()`, `music_sorted()` and `music_find()` behind Music's shelves, sort orders and search |
| `romm/i18n.py` | the app's text in other languages: gettext catalogs in `locale/`, `tr()`, `trn()`, `trc()`, `trv()` and `N_()` (see [Translating](translating.md)) |

The rules (`tests/test_package.py` checks them):

- A module reaches its siblings only as `from . import core as _core, ...` at
  the top, and names theirs qualified: `_config.load_config()`,
  `_core.DATA_DIR`. Its own names stay bare.
- No `from .x import name` (nor `from romm.x import ...`) of romm names: a copy
  would not see a value set through rommlib. Each name is defined in one module.
- rommlib's owner table forwards gets and sets: `rommlib.X` reads, and
  `rommlib.X = v` (or `monkeypatch.setattr(rommlib, "X", v)`) sets, the name in
  the module that defines it, which is where that module's code looks it up.
  A new name needs nothing more than its place in the right module; a new
  module goes into rommlib's import and `_MODULES`.
- Everything is imported at startup, through `import rommlib`: no romm import
  inside a function, and no worker (rb_*) import at all: workers import the
  package, never the other way round. VERSION,
  BUILD, VERSION_LABEL, APP_DIR, RELEASE_DATE, AUTHOR and PROJECT_URL stay as
  literals in `rommlib.py`, and romm modules read them as `rommlib.VERSION`:
  every shipped updater reads `VERSION = "..."` from rommlib.py's text,
  deploy.sh stamps `BUILD = ""` there, and APP_DIR is that file's folder.

Worker files an OLD process loads lazily after an in-app update swapped the
folder must only use rommlib names the previous release has: a UI left open
imports rb_chd_plan on the Compress screen (and with it rb_chd) and rb_dl
to take over downloads (and with it rb_finalize). A name new in this release
reaches the workers in the next one. Read settings there as
`cfg.get(key, rommlib.DEFAULT_CONFIG[key])`, not `config_value`.
`tests/test_package.py` pins the names they may use (`PREVIOUS_RELEASE_NAMES`,
checked against the previous release's tag; bump it with each release).
`romm` is a generic name: it is found first because every entry point is a
script in the app folder (sys.path[0]), and install.sh's version check puts
the app folder first too.

### A game sent from RomM with update or DLC files

A request names files by id. What is fetched and what RomM is told both come
from one accounting, `remote_account()` in `romm/remote.py`, and
`tests/test_remote_table.py` has a row for each line below. Change the rule
there and in the table, not at one of its callers.

Each file named, by what RomM says of it now (the record kept for a queued
request notes each file's category and name beside its id):

| The file named | Counts as |
|---|---|
| listed under its id, or (a kept request) under its category and name with a new id | that file |
| an update RomM lists that is not the one the box takes (an older one) | the update the box takes of those RomM still has on disk |
| listed, of a kind the box does not fetch (the game's own file, a manual, a system without update and DLC) | nothing: the game alone answers |
| marked missing from RomM's disk | here if it is on the box, else it can't come |
| listed no more, its name noted | here if it is on the box under that name, else it can't come. No other file stands for it: an update removed with only others left is not replaced |
| listed no more, no name (a request first seen, a record of ids alone) | it can't come |

Then the request:

| When | State | Outcome |
|---|---|---|
| first seen | RomM has no such game, or the box no system for it | failed, with that reason |
| first seen | a file can't come | failed at once with the file's name (or "RomM no longer lists a file that was asked for with it"); nothing is queued |
| first seen | the game has a download queued, running or paused | taken as it is; the files named are noted for later |
| first seen | the game is on the box | the files not here are fetched alone; none: "already installed" |
| first seen | otherwise | the game is queued with the files named (failed if RomM has lost the game's own file) |
| first seen | the game's downloads are no longer as the round's look found them when it comes to queue (one queued, or queued and cancelled, on the box in between) | nothing is queued or noted; the next round sees the request as new |
| later | its download is queued, running or paused (also one started after the round's first look, while RomM was asked); or its files wait to be installed; or RomM can't be asked | wait |
| later | the game is not on the box | failed: the download's message, "isn't on the box" after one that ended well, else "Cancelled on the box" |
| later, game on the box | every file named is here | done |
| later, game on the box | a file can't come | failed with the file's name, before anything the download said |
| later, game on the box | files still to come, download cancelled | failed, "Cancelled on the box" |
| later, game on the box | files still to come, download failed or ended with a warning | failed with what it said |
| later, game on the box | files still to come, never asked for (the request joined a download of the game alone), that download ended well or is listed no more | fetched alone, as a download of the request's own; noted as asked only when that download carries them (`remote_carried()`) |
| later, game on the box | the same, but the game's downloads are no longer as that look found them (the player queued the game again since, cancelled or not) | nothing is queued or changed: the next round decides from what is there (a download under way: wait; one cancelled: failed, "Cancelled on the box") |
| later, game on the box | files still to come, asked for already | failed, "… isn't on the box" |
| later, game gone from RomM | every name noted is a file on the box | done |
| later, game gone from RomM | otherwise | failed: what the download said, else the file that isn't here, else (nothing says which files) "RomM has no such game" |

Does a download carry the files asked for (`remote_carried()`)? By what it set out
for, its `_extras_want`, noted when it was queued or when it started and kept from then on:

| The download | Carries them |
|---|---|
| the game alone | no |
| with named files, or with all the game's update and DLC, noted | when every file asked for is among those noted, by id or by name and category; an update noted stands for the update asked for (the box takes the newest) |
| with all the game's update and DLC, noted before a DLC asked for was listed | no |
| with all the game's update and DLC, none noted yet | yes: it notes what RomM lists when it starts |

A request RomM no longer lists (cancelled there when its record is younger than
`REMOTE_CANCEL_WITHIN`, else run out) is forgotten, and:

| The game's latest download | Outcome |
|---|---|
| the one the box queued for the request (its record's `job`), queued, running or paused | cancelled |
| that one, ended; or the record is a day old | left as it is |
| one the request found there ("taken as it is": no `job` noted) | left as it is: the player's |
| another download of the game (started on the box since) | left as it is |
| the one the box queued, joined since by an ask on the box (the game wanted there too, more of its DLC) | left as it is, whole: it is the player's as well now |

Every one of these acts only on the download the round looked at. A job says which
download it is with `Job.uid`, kept in the queue file (`download-queue.json` and its
history; a file of an earlier version has none and each job gets one as it loads): a
new one when the job starts over after it ended (`Job.requeue()`) and when a plain ask
joins it (`Downloader.enqueue()`). A round's own asks go through `enqueue(..., seen=)`
with what its look found (`Downloader.seen_as()`), which changes nothing and returns
None when the game's latest download is another by then or one is queued, running or
paused; a cancel goes through `cancel_job(job, only=uid)`.

### Patches

`romm/patches.py` relies on RetroArch's soft-patching: when content is loaded by the
frontend, a patch beside it named after it is applied in memory. What it rests on was
checked on Batocera 44 (RetroArch as EmulationStation starts it, nothing set) with a
homebrew cart for each system and a hand-made patch that stops the game from starting,
judged by a screenshot and RetroArch's `[Patch]` log lines:

| System (core) | Cart as it is | In a `.zip` | In a `.7z` |
|---|---|---|---|
| nes (fceumm) | applied | applied | applied |
| snes (snes9x) | applied | applied | applied |
| gb, gbc (gambatte) | applied | applied | applied |
| gba (mgba) | applied | applied | applied |
| megadrive, mastersystem (genesisplusgx) | applied | applied | applied |

- The patch is named after the file EmulationStation starts, less its last extension:
  `Game.zip` takes `Game.ips`, whatever the cart inside is called. `Game.sfc.ips` is not
  looked at.
- `.ips`, `.bps` and `.ups` were each seen applied. With an `.ips` and a `.bps` beside one
  game only the `.ips` is applied, so the app puts one file and refuses while another
  patch is there.
- A patch RetroArch can't apply (seen with a malformed `.ups`) is logged as failed and the
  game starts unpatched.
- The save and state names come from the content file's name alone, so a patched game
  and the unpatched one share them. The app touches no save: the page asks first.
- n64 isn't in the table: Batocera 44 starts it with standalone mupen64plus, which isn't
  RetroArch. A system or core joins `PATCH_SYSTEMS` only after the same check.
- EmulationStation's extension lists for these systems have no patch extension, so the
  file is never listed as a game.

RomM 5.5.2 lists every file of a game's `patch/` folder in the `patch` category (a readme
too, hence the extension filter), and a patch file anywhere else in the game's folder as
well (`hack/Name.ips`). A game with such a folder is always a folder game there. The file
comes from `GET /api/roms/{file id}/files/content/{name}` (`Api.rom_file`, the route the
walkthrough reader uses), with the app's token scopes, and its `md5_hash` is checked.

### Memory

At 4K one rendered line of text is ~180 KB and a cover several MB, so what
the app keeps is bounded by size, never by count. Rendered text
(`TEXT_BUDGET`) and decoded covers (`COVER_BUDGET`) are least-recently-drawn
caches; each budget is halved on a box with under 3 GB of RAM. A cover is
scaled once, when it loads, to the game panel's box (`COVER_BOX`, the largest
any screen draws), so no full-size copy and no second copy for the panel is
kept. At most two covers decode at once. glibc gets two heaps instead of one
per thread, and freed memory goes back to the system every 30 s. Whole-platform
listings (Check games, Fill in game info) keep only the games on the box,
filtered page by page (`roms_all(keep=…)`). Measured at 4K on a 2 GB VM
against a 64,000-game RomM: 48 pages of search results peak at ~480 MB
(v0.8.0: 1.17 GB, leaving the box 25 MB).

### HTTP

Every request to RomM goes through `Api.s`, and every request to GitHub
through `plain_get()`; both are `net.http_session()`s. Don't make a new
`requests.get` or `Session`. The session:

- keeps connections open and shares them across threads, so a TLS
  handshake is paid once per connection, not per request. Read a response
  you're done with off with `discard(r)` rather than `r.close()`: closing an
  unread body closes its connection too;
- gives each server a `HostGate`: starts at `HTTP_POOL` requests at once,
  halves what was in flight on a 429/502/503/504 or a timeout (once per
  round of requests, never below `GATE_FLOOR`), pauses everyone for a
  `Retry-After`, and grows back by one per round of answers;
- sends a GET (never a POST) up to `NET_TRIES` times after a busy answer,
  waiting what the server asked for, else 0.5 s, 1 s, 2 s (at most
  `NET_WAIT_MAX` each), and once more after a refused or dropped
  connection. A timeout isn't repeated (a wrong address would make the
  user wait it out four times), and a `Retry-After` longer than
  `NET_WAIT_MAX` goes back to the caller.

rb_finalize fetches RomM's media for the games coming up ahead of the one ES is
being given (`AdaptiveFetcher` in `rb_finalize.py`): it starts 2 at a time and
finds its own width, up to 16. It adds one while files come about as fast as
the quickest seen and the box has CPU to spare (over 15% idle in
`/proc/stat`). It cuts back by a third when they slow down, when its own
process nearly fills a core (Python runs one thread at a time), or when the
box has under 5% idle. Videos come one at a time, and what's fetched but not
yet handed to ES stays under 64 MB. ES still gets the games one after another,
in order. `ROMM_BROWSER_FETCH_TRACE=1` logs each width decision.

Only the request and the response head hold a place at the gate: a long
download's body doesn't. A cover that couldn't be fetched (`CoverError`)
shows "…" and is asked for again when drawn, after 5 s, 15 s, then every
minute (logged once); one RomM has no file for, or refuses this token or
certificate for, is "no cover". The ES API on localhost and
the single-use pairing POST don't go through it.

### Logs

`rommlib.log()` appends to `romm-browser.log` in the data folder; the app and
every worker (rb_dl, rb_chd, rb_chd_plan, rb_finalize) write it at once. Each
line is one `O_APPEND` write, so lines never mix. The write that takes the
file past `LOG_MAX` (10 MB) rotates it under `romm-browser.log.lock`:
`.1` is the newest old log, `.9` the oldest (`LOG_KEEP`), so the logs never
take more than about 100 MB. A writer that finds a fresh file once it has the
lock leaves it, so it's rotated once. Every other file the data folder keeps
is bounded too: `chd-results.jsonl` keeps its last entries, the cover cache
its size limit, and queue lines rb_finalize can't read (`*.bad`) their
newest 1 MB.

## The rbui package

The UI is the `rbui/` package; `rommbrowser.pygame` only puts the app folder
on `sys.path`, imports it and runs `main()`. The modules (each imports only
ones above it):

| Module | Holds |
|---|---|
| `rbui/__init__.py` | `APP_DIR` (the app folder) and `APP_NAME` |
| `rbui/theme.py` | scaling (`W`, `H`, `K`, `S()`, `SR()`, `LR()`), the palette, `THEMES` and `apply_theme()`, the theme picker's groups and descriptions, the Custom theme (`custom_palette()`), the space bar's derived colours |
| `rbui/pads.py` | controller styles: the glyph and label each hint token shows, `PAD_STYLE`, `INPUT_MODE` |
| `rbui/draw.py` | fonts, drawing primitives, text (glyph fallback, the rendered-text cache and its budget), wrapping, prose with controller glyphs (a `{A}` in the app's own words is the A button's glyph; what RomM or a file says goes through `literal()` first so its braces stay text: a walkthrough's lines, a note, a summary, `rom_title`), text that scrolls in its box (`scroll_text`, `marquee`, and `scroll_box` for any content), bars (`progress_bar`, `meter`, `state_stripe`), covers' scaling |
| `rbui/gpu.py` | drawing on the GPU: `GpuCanvas` (what the screens draw on in place of a Surface; it keeps the frame as a list), `Textures` (the Surfaces' copies on the GPU), `GpuScreen` (the window; `present()` shows the frame) and `open_gpu()` |
| `rbui/perf.py` | `Perf`: the frame counter and Settings' Record a profile |
| `rbui/sfx.py` | the UI's sounds |
| `rbui/player.py` | `Player`: the queue of jukebox tracks playing in the app through the mixer's music stream (fetch, play, pause, skip, shuffle); `App.player`, ticked every frame; its screens are in `rbui/screens/jukebox.py` (`JukeboxScreen`, Music's shelves and Browse by; `AlbumWallScreen`, one shelf as a wall; `MusicSearchScreen`; `TracksScreen`, a list with what's playing), menu music's in `rbui/screens/music.py` |
| `rbui/input.py` | keyboard, game controllers and raw joysticks to actions; Batocera's pad mappings (`es_input.cfg`) handed to SDL before the controllers open |
| `rbui/widgets/` | what screens compose instead of drawing it themselves: `tiles.py` (the scaled-cover cache `cover_variant`, `cover`, `art`, `cover_tile`, `Shelf`, `mosaic`, `collection_card`), `hero.py` (`game_verb`, `press_verb`: what A does for a game and doing it; `time_ago`, `meta_line`), `chips.py` (`pill_row`, `fill_widths`, `status_chip`, `tag`, `stars`), `factsheet.py` (`facts`, `facts_layout`), `keyboard.py` (the one on-screen `Keyboard` and `text_field`), `layout.py` (a list and its `Panel`: `split`, `list_row`), `spotlight.py` (the Spotlight language: `hero_rect`, `hero_words`, `game_art`, `tab_row`, `SpotShelf`, `places_row`), `rows.py` (the List look of screens without a hero: `spot_row`, `side_title`, `lead_help`), `spotlist.py` (the List look under a compact hero: `spot_row`, `door_row`, `list_message`), `toolpage.py` (the frame of the tool screens: `split`, `head`, `row`, `Side`, `message`), `gamegrid.py` (a list of games' parts: `game_tile`, `game_row`, `letter_rail`, `count_meter`, `search_pill`), `gamesort.py` (the orders a list of games can be in: `FIELDS`, `ordered`, the `SortMenu` chooser and the `Sorted` mix-in), `grid.py` (the Collections and Platforms grids under a compact spotlight: `frame`, `layout`, the three looks `set_card`, `set_cover`, `set_row`, `letter_rail`, `door_tile`) |
| `rbui/modals.py` | menus and dialogs: `ActionMenu` (a `menu_tab(label, title)` among its entries starts a tab, stepped with L/R; `fold=True` keeps it one list while it fits the screen; `entries` stays every row of every tab), `ManageMenu`, `Confirm`, `InfoDialog`, `DownloadConfirm` |
| `rbui/server.py` | connecting to RomM, shared by Settings and Welcome: the server address, the token, Verify TLS certificate, pairing and the connection check |
| `rbui/screens/` | the screens, a module per family: `base.py` (`Screen`, `ListScreen`; `Screen.plan()` works out what a confirmation needs, a walk of the disk or files pinned as they are, in the background and then opens it; a game's menu is read the same way, `manage_plan()` in `modals.py`, and a screen with no line of its own for "Looking through roms/…" sets `PLAN_PILL`), `home.py` (Home), `platforms.py` (Platforms), `collection.py` (Collections), `gamebrowse.py` (`GameBrowse`, what every list of games shares: the compact hero, the All / On this box / Not here tabs, the letter rail), `games.py` (`GameListScreen`, a platform's games, a collection or search results), `search.py` (Search: the query as the title over the shared keyboard with RomM's top matches beside it), `game.py` (a game's page and its RetroAchievements), `viewer.py` (`ScreenshotViewer`: a game's screenshots full screen), `reader.py` (`ReaderScreen`: a long text scrolled by hand, a game's walkthrough), `versions.py` (RomM's other versions of a game), `compare.py` (Compare with RomM), `gamenight.py` (Game night), `backlog.py` (your RomM lists: Backlog, Now playing, Your status), `jukebox.py` (Music's shelves and the tracks playing), `music.py` (menu music), `downloads.py` (Activity), `box.py` (On this box; `box_data.py`: what its screens share), `installed.py` (Games from RomM, Conversions), `elsewhere.py` (Games from elsewhere, on the same screen class), `space.py` (Free up space, Clean up leftovers), `compress.py`, `bios.py`, `check.py` (Check games), `unseen.py` (games ES can't see), `settings.py`, `themes.py` (the theme picker, Custom), `text_input.py` (a text setting on the shared keyboard), `devicepair.py` (Pair by scanning a code), `welcome.py` (the first-run Welcome), `about.py` (Documentation, Credits), `whatsnew.py` (What's new) |
| `rbui/startup.py` | start-up chores: the window (`open_display()`: on the GPU, or not), markers, registering with ES, memory budgets, malloc tuning; and `restart_in_place()`, which the entry point calls last after an update or going back: the closed app's own process becomes the version now in the folder (exec with the command, environment and folder Batocera started it with, so ES never sees its game end), and only when that can't be made is ES asked to open the app again (`rommlib.relaunch_when_closed`) |
| `rbui/app.py` | the `App` (screen stack, modal, toasts, main loop, background work) and the cover loader |

The rules (`tests/test_ui_package.py` checks them):

- Names that change while the app runs live in one module and the others read
  them through it: `theme.BG` (every palette colour: `apply_theme()` rebinds
  them), `theme.K`, `draw.TEXT_BUDGET` / `draw.COVER_BUDGET`, `draw.FONTS`,
  `pads.INPUT_MODE` / `pads.PAD_STYLE`, `draw.NOW` (the frame clock the
  scrolling texts run on: `App.draw` sets it to `app.t`). A `from rbui.theme import BG` would
  keep the colour of the theme at import. Everything else (functions,
  classes, constants) is imported by name.
- Screens draw on either kind of canvas (a pygame Surface, or `gpu.GpuCanvas`),
  so they never call `pygame.draw` on it: the helpers in `rbui/draw.py` do
  (`rrect`, `circle`, `polyline`, `polygon`, `rect_px` and `veil`; a new shape goes
  through `shape()`). An image drawn every frame is made once and kept: a Surface
  made anew each frame is sent to the GPU each time. A Surface that was drawn isn't
  changed afterwards. `tools/shots.py --gpu` draws every scene both ways and fails
  on a difference; the suite runs it for one controller style.
- Drawing never waits for the disk (a slow card, a sleeping drive, a share that's gone).
  What's drawn from it goes through `app.look(key, fn)` (`rbui/look.py`): while drawing,
  `fn()`'s last answer, asked for again in the background once it's a second old or its
  `stamp` changed; anywhere else `fn()` itself, so what a button acts on is always the
  truth. The key holds all the answer depends on. An answer is read as it's drawn, never
  kept on the screen. `app.once(key, fn)` is for what's only worked out: once a frame.
  `app.rom_status`, `app.free_space`, `app.here_now` (many games at once) and
  `downloader.board()` (the queue sorted by state) are made this way already.
- A button's action never waits for a write: `app.save_config()` and the queue
  (`Downloader.save_aside`) are written by threads of their own. This process reads the
  new settings at once; `rommlib.config_settle()` before starting a helper process.
  Any other small write goes through `app.aside(fn, done, err)` (`rbui/aside.py`): one
  after another in the order asked, each on disk before the app closes. A background look
  at what such a write changed calls `app.asides.settle()` first.
- What the conversion worker publishes is read by `app.convs` (`rbui/convs.py`), once a
  second and only what changed: a screen draws `app.convs.now()` and calls
  `app.convs.again()` when it changed the queue.
- Which of RomM's games one from elsewhere is, a screen draws from `app.found.of(game)`
  (`rbui/found.py`), asked in the background one at a time. Replace with RomM's copy is one
  flow for every screen, `replace_with_romm()` in `rbui/replace.py`: the comparison and the
  queueing are background work, and it ends in the ordinary `DownloadConfirm`.
- `app.ahead` (`rbui/ahead.py`) fetches the artwork a next press shows into the cover
  cache: one at a time, once the focus rests, and only while nothing on screen waits for
  a picture. A screen says what's next to its focus with `app.ahead.want(sig, make)`.
- What moves by itself says so with `draw.moving()` (`scroll_text` and `marquee` do): the
  main loop (`App.Rest`) draws a screen that doesn't 8 times a second. Nothing counts
  frames: use the clock.
- Text that may not fit its box is never cut with a line cap: prose goes
  through `scroll_text(c, font, text, rect, colour, key=…)`, which scrolls it
  up by itself when it's taller than `rect` (a pause at the top, a calm glide,
  a pause at the end, back to the top; a fade at the cut edges and a thin
  position bar), and a focused row's one-line label through
  `marquee(c, font, text, pos, colour, maxw=…, focused=on)` (unfocused rows
  keep their "…"). Both start over when the text or `key` changes and stay
  still when it fits. `tests/test_scroll_text.py` and the help-fits tests in
  `tests/test_text_fits.py` check them.
- Everything is imported at start-up: no rbui import inside a function, so
  nothing loads later from a folder an update swapped in. The workers
  (rb_*) never import rbui.

In tests, the `rb` fixture loads `rommbrowser.pygame` and reads every UI name
as `rb.X` from the module that defines it (`tests/uifacade.py`; the
screenshot harness uses it too). It is read-only: patch the defining module
(`monkeypatch.setattr(rb.theme, "K", 3)`), or for a function or class other
modules import by name, `rb.patch(monkeypatch, "text", fake)`, which replaces
it in every module that holds it.

## Files

| File | Role |
|---|---|
| `rommbrowser.pygame` | the entry point Batocera's pygame system runs: starts the UI |
| `rbui/` | the UI (see [The rbui package](#the-rbui-package)) |
| `rommbrowser.pygame.keys` | evmapy override: only Hotkey+Start (exit) |
| `rommlib.py` | the engine's front: VERSION, BUILD and APP_DIR, then imports the `romm/` package and makes every name in it readable and settable as `rommlib.X` |
| `romm/` | the engine (see [The romm package](#the-romm-package)) |
| `rb_finalize.py` | hands game info to EmulationStation through its API once ES is idle: text with `POST /systems/<sys>/games/<id>`, each media file RomM has that ES lacks with `POST .../media/<tag>` (fetched from RomM's assets only, video capped) |
| `rb_watch.py` | while the app is closed: asks RomM every 30 s for games sent to the box and starts `rb_dl.py` when there is one (and every 15 min for a game added to a collection kept on this box: `kept_waiting()`, the worker's `kept_round()` in `romm/remote.py`) (Settings: Receive games with the app closed; a Batocera service starts it at boot). It downloads nothing itself |
| `rb_repair.py` | one-time restore of game info lost after CHD conversion (≤ v0.6.3) |
| `rb_chd.py` | background conversion worker (every converter in `rommlib.CONVERTERS`: CHD, RVZ, squashfs, .zcci, .zar and the Xbox 360 launcher, .wux, .wua, PS3 and PS4 folders, block .nsz/.xcz) |
| `rb_chd_plan.py` | finds games already on the box that could be compressed and queues them (On this box → Compress games already here, or its command line); makes Xbox images bootable |
| `rb_dl.py` | background downloader (finishes the queue after exit) |
| `fonts/` | Rubik (SIL Open Font License) |
| `deploy.sh` | install a checkout on a box over SSH + write config: stages the release's file set with BUILD stamped, then `tools/deploy_swap.py` checks and swaps it in on the box (the in-app updater's one-step swap; the old app becomes `app-backup`) |
| `tools/app-files.sh` | the app's file set, shared by `deploy.sh` and `tools/build-release.sh` |
| `tools/deploy_swap.py` | deploy.sh's on-box step (stdlib only, run as `python3 -` over ssh); `tests/test_deploy.py` runs it and deploy.sh locally |
| `tools/mock_romm.py` | fake RomM API with a demo library, for development |
| `tools/shoot.py` | headless screenshot driver (one scripted path) |
| `tools/shots.py` | screenshot harness: every screen and dialog in every control style + contact sheet; `--gpu` compares the two ways of drawing; `ROMM_BROWSER_FIT=1` checks that text fits |
| `tools/fit_report.py` | the fit check's runs (one per language) as one list of translations too long for their place |
| `tools/bench.py` | how long the frames of the main screens take on a real screen (a GPU, `--cpu`, `--no-vsync` for how fast it could go, `--profile`, `--limit` and `--rest` for the Frame rate limit and the slowdown of a still screen) |
| `tools/dolphin-tool/` | builds and packages dolphin-tool for Batocera x86_64 and aarch64 (`make.sh`, `package.sh`) |
| `tools/xbox360-tools/` | builds and packages extract-xiso and zarchive for Batocera x86_64 (`make.sh`, `package.sh`) |
| `tools/wiiu-tools/` | builds wuatool (Cemu's disc code + ZArchive; also the .wud ↔ .wux container) for x86_64 and, cross-compiled, aarch64, self-tests it on synthetic discs (`mkdisc.py`, `selftest.py`) and packages it (`make.sh <arch>`, `package.sh`) |
| `tools/i18n.py`, `locale/` | the translations: extract, update, check and compile the gettext catalogs ([Translating](translating.md)) |
| `tools/formats/` | the format tests on a test box ([Format tests on a test box](#format-tests-on-a-test-box)) |
| `tools/mock_assets/` | the mock library's art and its credits (`CREDITS.md`) |
| `tools/settle.py` | tells the screenshot drivers when the app has settled (`SHOOT_SETTLE`) |
| `tools/build-release.sh`, `tools/install.sh` | build the release zip (`NIGHTLY=…` for a nightly) / the on-box installer |
| `tools/release.py` | push, nightly and stable releases, screenshots, docs ([Releasing](#releasing)) |
| `tools/docs_site.py`, `mkdocs.yml`, `tools/docs-requirements.txt` | the documentation site ([The documentation site](#the-documentation-site)) |
| `tests/` | the test suite, its mock EmulationStation (`fake_es.py`), the UI facade (`uifacade.py`) and its Docker image (`Dockerfile`) |
| `tools/check_public.py`, `tools/hooks/` | keep private details out of public commits (git hooks) |
| `CHANGELOG.md` | every stable release's notes (the GitHub release shows its section) |
| `docs/` | these pages |
