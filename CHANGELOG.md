# Changelog

Every stable release. Nightly builds: the commits on main since the last one.
Releases up to v0.8.0: [GitHub Releases](https://github.com/fraygox/romm-o-cera/releases).

## v0.24.0 (2026-12-23)

Every game on the box in one place

### New
- **feat:** On this box has a tab for the games the app didn't download, Elsewhere: every game copied over by hand or there before the app, on every system, with RomM's cover and details for the ones RomM has too. Play, delete or replace one, or pick several.
- **feat:** Replace with RomM's copy compares the game with RomM's first, whatever either is packed in (a cartridge game in a zip or not, a disc as CHD, RVZ or its tracks). The same game isn't downloaded again: it moves to Games from RomM as it is. A different one is an ordinary download, and the question before it names the files that go. It takes the place of Download again for a game the app didn't download, in every menu.

### Performance
- **perf:** Smoother on handhelds and slow cards: lists, menus and Settings no longer pause while the card is read or written, and every screen takes about half the processor time to draw.
- **perf:** While games download and you only watch, the app uses about a fifth of the processor it did.
- **perf:** Moving through a list stays smooth with hundreds of games on the box or thousands in the queue, and Activity and On this box with hundreds of games waiting to be compressed.
- **perf:** The covers and big pictures next to the game in focus are fetched ahead, so over Wi-Fi the next one shows about as fast as one already on the box.

### Fixes
- **fix:** Downloading a game again that RomM keeps as a folder of files never writes over one of yours in it, or one the game changed since (its settings, a save): it stays, the rest comes, and Activity names it. What Check games or Replace with RomM's copy lists before you confirm is still replaced, and stays whole until all of the new copy is in.
- **fix:** Replacing a game never deletes a file its question didn't list, or a track another game on the box uses too, and never writes through a linked folder inside the game's folder.
- **fix:** A folder game's download goes on after a power cut, and cancelling one removes only what it brought.
- **fix:** When a game's saves can't be copied to its new copy's name (a full disk), the old copy stays.
- **fix:** In Activity's Compressing tab and in Conversions, the highlight stays on its game when another one finishes, so Take out never hits the one below.
- **fix:** A game RomM keeps in a folder with its soundtrack says how much room it needs unpacked.
- **fix:** After switching to another RomM, a game never shows a screenshot kept from the one before.
- **fix:** On a 4K screen with little memory, covers on screen are never dropped and loaded again.

## v0.23.1 (2026-12-22)

A screenshot sent to RomM never replaces another one there.

### Fixes
- **fix:** A screenshot sent to RomM never replaces another one there. RomM writes over a screenshot of the same name without saying so, and some emulators only number theirs, so each now goes under a name made from when it was taken and what the picture holds. Screenshots already sent keep their names. One that can't be read for a moment is sent later instead of never.
- **fix:** Deleting games that left a kept collection asks RomM once more after you confirm: a game put back into the collection meanwhile stays. One deleted this way downloads again when you put it back, even if the app closed midway, and with the app closed too.
- **fix:** Saves and screenshots check that no game is running right before each one is sent, not only between them.
- **fix:** Turning Back up my saves or Send my screenshots off and on again while they are being sent starts anew, so nothing from while it was off is sent.
- **fix:** A game's page shows its new backup date as soon as the save is sent, and a save counts as backed up only once RomM confirms it.
- **fix:** With One entry per game on, a list sorted by date or time to beat shows the value it was sorted by when the copy on this box is another version.

## v0.23.0 (2026-12-21)

Your saves and screenshots go to RomM, and every list sorts

### What moved
- **Your saves are backed up to RomM.** After you play a game the app downloaded, its save goes to your RomM as a new version, in a slot of this box's own. Nothing in RomM is replaced, and the save on the box is only read. Settings › Downloads › **Back up my saves to RomM** turns it off.
- **Your screenshots go to RomM.** A screenshot you take while playing a game the app downloaded lands on that game in RomM, where only you see it unless you share it. Settings › Downloads › **Send my screenshots to RomM** turns it off.
- **Pair again once for both.** They need a permission a box paired before this version doesn't have. The app says so once: pair again by scanning a code, under Settings › RomM server. Until then nothing is sent, and what waits is sent afterwards.
- **Every list of games can be sorted by any field RomM sorts by**, both ways: name, platform, release date, rating, time to beat, last played, size, date added or updated, and file name. It is under **X** › View › **Sort by** and **Order**.

### Features
- **feat:** Save backup covers the systems and emulators **Bring my save from RomM** does (NES, SNES, Game Boy, Game Boy Color, Game Boy Advance, Mega Drive, PlayStation and Nintendo DS, with Batocera's default emulator), so what is backed up can come back to this box or another one. **Back up all saves now** also sends the saves from before this version. It needs RomM 5.1 or newer. Save states aren't sent.
- **feat:** Screenshots are matched to a game by when it was played, so one taken in a menu, or in a game the app didn't download, stays on the box. With **Receive games with the app closed** on, saves and screenshots are sent a few minutes after you stop playing; otherwise the next time the app opens. Nothing is sent while a game is being played.
- **feat:** Sorting works in platforms, Recently added, search results, collections, More like this, Recommended for you, and your Backlog, Now Playing and status lists. The rows show what the list is sorted by, such as the year or the time to beat. Games RomM has no value for go last, the letter jump works from Z to A too, and downloading a whole list queues it in the order shown.
- **feat:** When you take games out of a collection kept on this box, the collection says how many of them are still here, and **X** › **Delete … games that left it** removes them after you confirm. It names each game, keeps the saves, and never offers a game another kept collection still holds. Leave it alone and the games stay.

### Fixes
- **fix:** Menus stay clear of the button bar at the larger text sizes.

## v0.22.1 (2026-12-21)

Updates restart the app in place, and a black screen left as the app closes is repaired

### Fixes
- **fix:** After an update, or going back to the previous version, the app starts again as the new version by itself, without handing the screen back to EmulationStation. On some boxes that hand-back could leave a black screen.
- **fix:** When EmulationStation loses its window as the app closes (seen on Batocera 44 with an NVIDIA card), the black screen it left is repaired: EmulationStation is restarted, and a game started with Play now, or the app after an update, still opens. The app watches for this for half a minute after it closes, and never restarts EmulationStation while a game is running, or while it is scraping, installing content or updating Batocera. Downloads carry on through it.

### Good to know
- The version you update from does the restarting. Updating to v0.22.1 from v0.22.0 or older still goes through EmulationStation, so a black screen is still possible this once: restarting EmulationStation or the box brings it back, and the update itself is already installed. Updates from v0.22.1 on restart the new way.
- Both fixes were run on a Batocera 44 virtual machine. The black screen itself couldn't be reproduced there, so if you still get one after updating from v0.22.1 or closing it, please open an issue with your `romm-browser.log`.

## v0.22.0 (2026-12-21)

One entry per game across regions, saves and patches from RomM, a walkthrough reader, and kept collections that update with the app closed

### What moved
- **A game RomM has in several regions or versions is one entry** in a platform's list, the whole Recently added list and search, marked "+2" for the others. It is RomM's own grouping, so a revision, a beta, a hack matched to the game and the other discs of a set fold in too. The entry is the copy on this box when one is, otherwise RomM's pick. The others are under **Other versions** and on the game's page. Collections, On this box, Home's shelves and your RomM lists still list every copy. Settings › Appearance › **One entry per game** turns it off.
- **A game list's Actions menu is three tabs**, stepped with L/R: **This game**, **This list** and **View**. The game's Download again and Delete are at the foot of its own tab.
- **Your save can come from RomM.** A downloaded game with no save or save state on the box gets your newest RomM save for it, when that save is the very file this box's emulator reads. Nothing already on the box is ever replaced. Settings › Downloads › **Bring my save from RomM** turns it off.

### Features
- **feat:** Saves from RomM, for NES, SNES, Game Boy, Game Boy Color, Game Boy Advance, Mega Drive, PlayStation and Nintendo DS games played with Batocera's default emulator for them. A game already on the box gets its save from **Bring my save from RomM** in its page's Actions, and the page's About tab says how many saves RomM holds for it. A Nintendo DS save comes only when it was uploaded as a melonDS `.sav`; RomM's web player names its DS saves differently and those stay in RomM. A save is written only when RomM lists a checksum for it and what came matches.
- **feat:** A game on the box can be played with a patch RomM keeps for it (`.ips`, `.bps`, `.ups` in the game's `patch` folder): **Patches** in the game's Actions puts one on, and **Play without a patch** takes it off. The game's own file isn't changed, and the patch goes when the game is deleted. For NES, SNES, Game Boy, Game Boy Color, Game Boy Advance, Mega Drive and Master System games. A patched game shares the game's saves; the app says so before a patch goes on. A patch is put on only when RomM lists a checksum for it and what came matches.
- **feat:** A game's text walkthrough in RomM can be read in the app: **Read walkthrough** in the game's Actions, scrolled by hand, in a fixed-width font so its tables and maps line up. The place is remembered.
- **feat:** A game added in RomM to a collection kept on this box downloads with the app closed too, when **Receive games with the app closed** is on.

### Fixes
- **fix:** The app stays responsive while it works out what a delete or a Download again takes, however many games are picked, and while a game's menu adds up a big folder game. A delete of thousands of picked files under Games ES can't see is worked out several times quicker.
- **fix:** Download again in Check games replaces exactly the files its question named.
- **fix:** A queued download says when RomM has lost the update it was queued for, instead of quietly fetching an older one.
- **fix:** A game sent from RomM with an update or DLC is reported as installed only once those are on the box too, and as failed when RomM has lost one. It gets the files that were named, not every update and DLC the game has; an older update named still gets the game's newest. Files sent for a game already on the box, or already downloading, are fetched too.
- **fix:** Cancelling in RomM a game that was sent only stops the download that request queued, never one you started on the box.
- **fix:** A paused download asked for again keeps the update and DLC it was to fetch.

### Under the hood
- **perf:** Check games, a game's versions, games added to a kept collection and the copies on this box in a list are asked of RomM in one request, not one a game: much quicker with a RomM far away. A RomM older than 5.5 is asked one game at a time as before.
- **perf:** Check games no longer looks at every file the app wrote on each frame while a finding is shown.

## v0.21.4 (2026-12-20)

Safer deletes under Games ES can't see, eleven more platforms, and a live link that reconnects in seconds.

### What moved
- **Deleting a playlist under Games ES can't see no longer deletes the discs it lists.** A playlist (`.m3u`) goes alone. A `.cue` or `.gdi` still takes its tracks, except one another sheet or playlist also names. The question for one file lists every track it takes, one a line, and exactly those go, as they were when it asked.

### Features
- **feat:** Eleven more RomM platforms show up where Batocera has a system for them, among them Naomi GD-ROM (as Naomi) and ST-V (as MAME).

### Fixes
- **fix:** A box whose live link to RomM drops listens again after 5 seconds, not 5 minutes. With several web workers, RomM drops that link about once an hour.
- **fix:** A game with a track or disc that RomM has lost from its disk says RomM has no file for it, instead of downloading incomplete. An update or DLC with a file RomM has lost is left out whole, not offered with its game. A translation or hack kept in the game's folder is still offered when only the game's own file is lost.
- **fix:** A game's update and DLC can't be removed while a game is running, as the game itself can't be deleted then.
- **fix:** Deleting a file that is a track of another game says so, and leaves it.
- **fix:** A game named with "(CD 32)" or "(DVD 9)", the disc type written with a space, is no longer taken for a disc of a set.
- **fix:** The installer downloads over HTTPS only, through GitHub's redirects too.
- **fix:** The background service that receives games with the app closed removes itself once the app's folder has been gone for a day, so it doesn't stay listed after the app is deleted.

### Under the hood
- **refactor:** The converter tells discs of a set apart by the app's own rule instead of its copy of it.
- The code is linted with ruff, and each stable release now goes through a pull request reviewed by CodeRabbit and SonarQube Cloud.

## v0.21.3 (2026-12-20)

Wii U updates and DLC installed for Cemu

### What moved
- **A game's size in Free up space and On this box now includes its update and DLC.** It is the space deleting the game frees, so a game with a big update shows larger than before.
- **The question before deleting a game says when its update and DLC go too**, and from which folder.

### Features
- **feat:** A Wii U game's update and DLC in RomM are fetched and installed for Cemu. The game's page lists them, the download prompt asks whether to bring them along, and a game already on the box has **Get its update and DLC** and **Remove its update and DLC** in its Actions. Keep each one in the game's `update/` or `dlc/` folder in RomM as a decrypted folder (`code`, `content`, `meta`), as eShop packages (`title.tmd`, `title.tik`, `.app`), or as a zip of either, which is the quickest to fetch. [Wii U games](https://fraygox.github.io/romm-o-cera/wiiu/#from-your-romm) has the details.

### Fixes
- **fix:** **Get its update and DLC** names and sizes only what isn't on the box yet.
- **perf:** A game's menu, the Space list and Remove stay quick for a game whose update or DLC is thousands of files.

### Good to know
- Wii U: eShop packages need the Wii U common key. The app comes with none: put yours in `/userdata/bios/cemu/keys.txt` or `/userdata/bios/wiiukeys/`, or keep it in your RomM's Wii U firmware. Without one the packages are kept as they came and Activity says why. Decrypted folders need no key.
- Wii U: only the newest update is installed, and one DLC title per game, as Cemu uses them. A game kept as `.wua`, `.wud`, `.wux` or a folder can all take them; an update that is itself a `.wua` is only shown.
- Nothing is installed while a game is running or Cemu is open: the files wait and are installed once the game has ended and the app is open. A title goes in whole or not at all, also when the box loses power halfway.
- The app never writes over an update or DLC you installed through Cemu yourself, and removing or deleting takes only the files the app wrote. Saves are kept.
- The package form was tested with packages we built ourselves, not with ones from the eShop. If one of yours doesn't install, please open an issue with what Activity says.

### Under the hood
- **refactor:** The download, game info and converter helpers use the app's own checks, names and package reader instead of their own copies.

## v0.21.2 (2026-12-19)

Best rated first, and 3DS and PS3 games installed into their emulators

### What moved
- **A PSN game or a 3DS `.cia` the app installs no longer keeps its installer.** Once the game is installed and checked, the package or `.cia` the app downloaded is deleted, so the game takes its space once. **Download again** fetches it anew.

### Features
- **feat:** A platform's list and Recently added can be sorted **Best rated first**, by RomM's rating, with games that have no rating at the end.
- **feat:** A 3DS game kept as a decrypted `.cia` is installed by Azahar as soon as it's downloaded, with no window and nothing to press, and starts from EmulationStation. Its update and DLC `.cia` files in RomM can come with it, or later from the game's Actions (**Get its update and DLC**), also for a game kept as a cartridge image. Settings › Downloads › Install 3DS .cia games turns it off.
- **feat:** On Batocera 44, a PSN game kept as a package is installed into RPCS3 when it's downloaded and gets the file EmulationStation starts it by. A PS3 game's update and DLC in RomM can come with it or later from its Actions: updates oldest first, then the DLC. Settings › Downloads › Install PS3 packages turns it off; on Batocera 43.1 they are shown on the game's page as before.

### Fixes
- **fix:** A `.psn` or `.xbox360` file you made yourself for a game is used to start it and is no longer deleted with the game.
- **fix:** A game can't be deleted while another is being played: the app says to try again once it's closed.

### Good to know
- Nothing is installed while a game is running. A game that arrives then, or whose install was stopped, is installed once the app is open and no game is running; until then Activity shows it as not playable yet, and other downloads carry on.
- The app never installs over a game, update or DLC you installed in Azahar or RPCS3 yourself, never puts an older update over a newer one, and deleting a game removes only what the app's install made. Saves are kept.
- An installed PSN game shows the size RPCS3 holds of it, on its page, in the delete prompt and in the lists of what's on the box.
- Installing needs room for the installer and the installed game for a moment. A game installed by an earlier nightly has its leftover installer deleted the next time the app starts.
- 3DS: only the newest update is installed. A game's DLC is expected as one `.cia`; if RomM has several `.cia` files for the same DLC, only one of them is installed.
- An encrypted `.cia` can't be installed: Azahar takes decrypted ones only.

## v0.21.1 (2026-12-18)

Game ratings from RomM, and what's on this box counted ahead

### Features
- **feat:** Every game shows RomM's rating: a number out of 100 in a small box after its name, on Home, in every list of games, on Game night and on its page, and as a number on each row of a list. It is the average of the scores your RomM has for the game, and a game RomM has no score for shows nothing. A game's About tab has a Rating row with each source's score, in the order your RomM prefers its sources. Your own rating stays the stars on the game's page. Settings › Appearance › Game ratings turns it off.
- **feat:** How much of a platform or collection is on this box is counted ahead and remembered. Platforms, Collections, Home's Collections tab and the count beside a list's tabs show the exact "4 of 12 here" without waiting for the focus, games you copied over by hand included. The app counts in the background a few seconds after it connects, one platform at a time, and keeps the answer: the next start shows the counts at once, and a platform is asked about again only when its folder on the box or its games in RomM changed. A download or a delete in the app changes the counts straight away.

### Good to know
- The first count after updating asks your RomM for the games of each platform that has games on the box, once. Until a platform has been counted, its cards show what they showed before.
- Backlog, Now playing and Your status are as they were: they count once opened.

## v0.21.0 (2026-12-18)

A rebuilt look on every screen, honest "Not playable" for games that need a step, and Xbox 360 updates and DLC

### What moved, if you're updating from v0.20.0
- **A** on a Home shelf or in a list of games plays a game that is on this box, and opens the page of one that isn't. A game's page has no Download button: A downloads, plays, pauses or resumes, as the line under the title and the hint bar say.
- **Y** is Search in every list of games (a platform's, a collection, Backlog), and on Platforms and Collections. On Home, Y is still Game night.
- How a list looks is under **X Actions › View** in the list itself, and in Settings › Appearance: **Game lists look** (List, Compact or Covers) and **Collections look** (Cards, Covers or List).
- **Game night**: LB and RB change how many are playing (the tabs); Y rolls again.
- A question that deletes or replaces something opens on **Keep**: move to the red choice, then press A. B always keeps.
- **B on Home** asks before closing the app, with Quit focused: A leaves, B stays.
- Activity's **Conversions** is under **X Actions**.
- In Collections, each kind (Top lists, Themes, Series, your own) is a tab, and RomM's own groupings and your RomM lists (Backlog, Now Playing, Your status) are the last tab, **RomM's lists**.
- Text is a little larger at the default size, and Settings › Appearance › **Text size** makes it larger still (Large, Extra large).

### Features
- **feat:** Every screen is rebuilt around a spotlight. Home shows the game, collection or place under the focus as a large hero over tabs for Playing, For you, New in RomM, Backlog and Collections (LB/RB), with the places row under the shelf. A game's page, lists of games, Collections, Platforms, On this box, Search, Activity, Settings, Game night, Music, Welcome and the tool screens take the same look: the focused thing shown large, sections as tabs, the same rows, marks and hints everywhere.
- **feat:** A game's page says first what A does, then the facts: "Download · 512 KB, fits (599.8 GB free)", "Play now · on this box, in roms/nes", "Pause · downloading 42%, 1 min left". Its screenshot fills the right of the screen, and tabs (About, Screenshots, Achievements, Notes) hold the rest.
- **feat:** Lists of games show the focused game on top, with All / On this box / Not here tabs, a letter rail and Search on Y. They come in three looks: List, Compact (twelve rows at a time) and Covers.
- **feat:** A game's screenshots can be seen full screen, from View screenshots in its Actions or a second tap on the one shown: left and right step through them, B goes back, and the small strip of hints fades away so the picture is clean.
- **feat:** A game's page lists its RetroAchievements, the ones you earned first, ticked and dated, with points and descriptions, and All, Earned and To earn tabs. With no RetroAchievements account linked in RomM the page shows no progress at all.
- **feat:** RomM shows what you play on the box: after a game the app downloaded is played, the box sends your RomM a play session (which game, when, how long) and its last played. Settings › Tell RomM what I play turns it off.
- **feat:** Collections' Browse by has Now playing beside Backlog, and Your status, which opens a list for each status you give games in RomM (Incomplete, Finished, Completed 100%, Retired, Never Playing). Each list downloads all of itself like Backlog, and Home's Playing shelf opens the whole Now playing list.
- **feat:** A game sent from RomM with the app closed starts within a second or two: the background helper keeps the same connection open to RomM that the app does. Turning Receive games with the app closed on starts the helper at once, not at the next restart.
- **feat:** A game sent from RomM that is not downloaded says why on the box too (already here, or no system that plays it): a popup in EmulationStation, a message in the app, and a line in the log.
- **feat:** Settings › Appearance has Text size: Large and Extra large make the app's text bigger for reading from the couch.
- **feat:** An Xbox 360 game's update and DLC in RomM can come with it, or later from its Actions: each is unpacked where xenia reads it, and Remove or deleting the game takes away only what the app put there.
- **feat:** BIOS files that Batocera lists as a zip are checked by the files inside, and fetched from RomM when it has the zip.
- **feat:** RomM's Windows, Nintendo DSi, Amstrad PCW, TRS-80, MC-10, Dragon, PC-6001, PC-8000, C16 and APF platforms go to their Batocera 44 systems.
- **feat:** Everything new is translated into all ten languages.

### Fixes
Games that need a step before they play now say so, instead of "Ready to play":
- **fix:** A Wii U disc kept as .wud or .wux gets its key into Cemu's keys.txt, fetched from your RomM when the box has none, and shows as not playable while Cemu has no key for it.
- **fix:** A 3DS game downloaded as a .cia or as an encrypted dump, a PS Vita game Vita3K hasn't installed, a PSN game downloaded as a .pkg, and an Xbox 360 download with nothing xenia can start each show as Not playable in Activity, with what to do.
- **fix:** A Wii U, 3DS or PS3 game's page says when RomM has its update or DLC, and which emulator installs them (Cemu, Azahar, RPCS3).

Games that EmulationStation didn't list now are:
- **fix:** DOS, Windows, ScummVM and EasyRPG games that RomM keeps as a folder are named so EmulationStation lists them, and the download says what the folder still needs.
- **fix:** A PS3 disc that RomM keeps as a folder is named Game.ps3 when downloaded.
- **fix:** An Xbox 360 arcade title or game on demand gets the .xbox360 file Batocera starts it by.
- **fix:** A disc game whose archive holds only archives (a zip of each disc's zip), or that RomM keeps as a folder of one zip per disc, is unpacked to its discs.
- **fix:** A game's Side A and Side B count as the parts of one playlist, like its discs.
- **fix:** Compressing a folder that holds two editions of a multi-disc game as disc folders makes a playlist for each edition.
- **fix:** A .rar game on a box whose only 7z can't open one says so, instead of calling the archive empty and downloading it again.

Elsewhere:
- **fix:** A confirmation that deletes or replaces something starts on Keep, so a stray press of A deletes nothing.
- **fix:** A box paired by scanning a code is offered in RomM for Install on device even if the app was not opened since.
- **fix:** After Update and restart, and for Play now, the app waits until EmulationStation has settled in its menus for a few seconds before starting anything, and says so in EmulationStation when the app did not reopen by itself. This eases a black screen seen once on Batocera 44 with an NVIDIA card; it takes effect from the update after this one.
- **fix:** Play now doesn't warn that a system has no BIOS when its BIOS zip is there but its files don't all match Batocera's list.
- **fix:** Korean, Japanese and Chinese text draws and wraps correctly, and with larger text and longer languages nothing is cut short.
- **fix:** Music's shelves are sized so three whole shelves fill the screen at every text size.
- **fix:** Installing over an app that is already set up says your settings, games and saves are as they were, instead of telling you to set it up again.

### Good to know
- **Collections look** replaces the Collections tile size setting. A tile size you had set is ignored, and Collections opens as Cards; pick another look in Settings › Appearance or X Actions › View.
- **Tell RomM what I play** is on by default, but it needs RomM 5.5 or newer and a token allowed to write your game data. A box paired before this version doesn't have that permission: nothing is sent until you pair again by scanning a code (Settings › RomM server › Pair by scanning a code), and the Tell RomM what I play row says so meanwhile. A typed token needs the `roms.user.write` scope.
- **Wii U keys:** the app adds a disc's key to Cemu's `keys.txt` (in `bios/cemu`) by itself, each on a line marked `# added by RomM-o-Cera`. It takes its own lines out again when the disc is gone, and never changes or removes a line it didn't add.
- **Xbox 360 updates and DLC** are new and have been checked by tests only, not yet with a game running in xenia. Say so in an issue if one doesn't show up in a game.
- **Not installed by the app:** 3DS .cia files, PS Vita games, PSN packages, and Wii U, 3DS and PS3 updates and DLC. The app downloads them and says which emulator's menu installs them.

### What moved, if you're updating from v0.20.0
- **A** on a Home shelf or in a list of games plays a game that is on this box, and opens the page of one that isn't. A game's page has no Download button: A downloads, plays, pauses or resumes, as the line under the title and the hint bar say.
- **Y** is Search in every list of games (a platform's, a collection, Backlog), and on Platforms and Collections. On Home, Y is still Game night.
- How a list looks is under **X Actions › View** in the list itself, and in Settings › Appearance: **Game lists look** (List, Compact or Covers) and **Collections look** (Cards, Covers or List).
- **Game night**: LB and RB change how many are playing (the tabs); Y rolls again.
- A question that deletes or replaces something opens on **Keep**: move to the red choice, then press A. B always keeps.
- Activity's **Conversions** is under **X Actions**.
- In Collections, each kind (Top lists, Themes, Series, your own) is a tab, and RomM's own groupings and your RomM lists (Backlog, Now Playing, Your status) are the last tab, **RomM's lists**.
- Text is a little larger at the default size, and Settings › Appearance › **Text size** makes it larger still (Large, Extra large).

### Good to know
- **Collections look** replaces the Collections tile size setting. A tile size you had set is ignored, and Collections opens as Cards; pick another look in Settings › Appearance or X Actions › View.
- **Tell RomM what I play** is on by default, but it needs RomM 5.5 or newer and a token allowed to write your game data. A box paired before this version doesn't have that permission: nothing is sent until you pair again by scanning a code (Settings › RomM server › Pair by scanning a code), and the Tell RomM what I play row says so meanwhile. A typed token needs the `roms.user.write` scope.

## v0.20.0 (2026-12-16)

Ten languages, games sent from RomM arrive with the app closed, collections kept on the box, and multi-disc sets told apart properly

### Features
- **feat:** The app in ten more languages: French, Spanish, Brazilian Portuguese, German, Italian, Polish, Russian, Japanese, Simplified Chinese and Korean. Welcome asks for the language first, and Settings › Appearance › Language changes it later. Game names, descriptions and platform names stay as RomM has them. The translations are new and have not been read through by native speakers yet: corrections are welcome, see [Translating](https://fraygox.github.io/romm-o-cera/translating/).
- **feat:** A game sent from RomM's web page arrives with the app closed, after a restart of the box too. A small helper asks RomM every 30 seconds and starts the same background downloader that finishes your queue after you leave the app, so the game is downloaded, checked, compressed and listed in EmulationStation as usual. A game sent while a game is being played waits until that game ends. Settings › RomM server › Receive games with the app closed turns it off; it needs Keep downloading after exit. See [With the app closed](https://fraygox.github.io/romm-o-cera/connecting/#with-the-app-closed).
- **feat:** A game sent from RomM's web page starts within a second or two while the app is open: the box keeps one connection open to RomM and hears of it at once. The box makes that connection itself, so nothing has to reach it. Settings › RomM server › Hear from RomM at once turns it off, and the box then asks every 30 seconds as before.
- **feat:** Keep a collection on this box: the games you add to it in RomM later download by themselves. It is in a collection's Actions, Keep on this box, and the box looks every 15 minutes while the app is open.
- **feat:** One disc of a multi-disc game sent from RomM's web page brings the whole game: every disc and their playlist.
- **feat:** Many games at once (a list, a collection, Backlog, a collection kept on this box) bring each Switch game's newest update and its DLC, and a PS4 .zar game's DLC. Settings › Updates and DLC with many games turns it off.
- **feat:** Welcome pairs the box by a code to scan: point your phone at it, approve the box in RomM, and it is ready to receive games sent from RomM's web page.

### Fixes
- **fix:** Discs that each carry a name of their own ("(Disc 1) (Spring)", "(Disc 2) (Summer)") are one multi-disc game with one playlist: from the game page, a bulk download, a game sent from RomM and a folder being compressed. A disc RomM has in one revision only is shared with the revised set. Two editions of a game (a plain one beside "(Disc 1) (Limited Edition)") are a set each, and a prototype, kiosk or promo disc is never taken for a disc of the released game.
- **fix:** A multi-disc game is found as a set even when RomM's search misses some of its discs.
- **fix:** A game with a very long file name, a name an exFAT drive can't hold, or a copy from a Mac on the box now downloads and is seen as already here. A game whose name holds a zero-width, control or broken character no longer stops the app.
- **fix:** Every screen makes room for longer text: a focused row slides its text, and panel titles and footers take two lines.
- **fix:** The pairing and token steps use RomM's own names (Client API Tokens, Pair device, Backlogged).
- **fix:** The line under a game's Download button says where it will be saved ("Saves to roms/psx"), not that it already was.
- **fix:** A collection with one game says "Roll its only game for tonight" on its Game night line.

### Good to know
- A box that is already paired by scanning a code gets a Batocera service named `romm_o_cera` the first time this version connects: it starts the small helper that takes games sent from RomM while the app is closed. Waiting, the helper takes about 40 MB of memory and next to no processor time, and it asks RomM nothing while a game is being played. It is listed under EmulationStation's System Settings › Services. Settings › RomM server › Receive games with the app closed turns it off and removes the service.
- The background helper was run on Batocera 43.1 and 44 test boxes.

## v0.19.0 (2026-12-16)

Send games to the box from RomM's web page, sign in by scanning a code, and sound styles

### Features
- **feat:** A game sent from RomM's web page downloads on the box. In RomM (5.4 or newer), a game's menu has Install on device: pick the box there and the game arrives as an ordinary download, and RomM is told how it ended (done, already installed, or failed with the reason). Cancelling it in RomM stops the download on the box. The box asks RomM for what was sent every 30 seconds while RomM-o-Cera is open; a game sent while it's closed waits at RomM and is picked up the next time the app opens. Nothing on your network has to reach the box. Settings › RomM server › Install from RomM's web page turns it off. See [Sending a game from RomM](https://fraygox.github.io/romm-o-cera/connecting/#sending-a-game-from-romm).
- **feat:** Sign the box in by scanning a code. Settings › RomM server › Pair by scanning a code shows a QR code and a short code; scan it with your phone, sign in to RomM and approve the box. Nothing is typed, and RomM gives the box a token of its own. This is the sign-in that Install on device needs.
- **feat:** Five sound styles beside the original: Arcade, Wood, Glass, Deep and Laser, in Settings › Sounds › Sound style. Each covers the clicks as you browse and the chimes of a popup, and is as loud as Classic. Classic is the sounds the app always had, unchanged, and stays the default.
- **feat:** Settings' This app section is now four: Appearance (theme, tile size), Sounds, Performance (GPU, frame rate, frame counter, profile, cover cache) and Help (documentation, BIOS files, credits, reset). No setting was removed. The row for the clicks is now called Browsing sounds.

### Good to know
- To get Install on device on a box that's already set up, pair it again with Pair by scanning a code. A token you typed in, or one from RomM's Pair button, keeps working as before, without it.
- First-run Welcome still pairs with the 8-character code. After it, pair once more by scanning a code in Settings to receive games from RomM.
- RomM-o-Cera now writes to RomM for the first time, and only this: the box's own device record, and the outcome of each install sent to it. Everything else is still read-only.
- A disc of a multi-disc game sent from RomM arrives as that one disc. Send each disc, or download the game on the box, where it comes as a set.
- Runs on Batocera 43 and 44.

## v0.18.0 (2026-12-15)

A PS4 .zar game's DLC from RomM, and RomM 5.5

### Features
- **feat:** A PS4 game kept as `.zar` gets its DLC from RomM. The game's page lists the DLC, the download prompt asks whether to bring it along, and a game already here has Get its DLC and Remove its DLC. Each add-on is checked and unpacked to `roms/ps4/DLC`, where shadPS4 looks, and its package is deleted. It needs Settings › Disc compression › Unpack PS4 packages; until that's on, the packages wait and the download says so. An add-on folder the app didn't make is never replaced. See [PS4 packages](https://fraygox.github.io/romm-o-cera/on-this-box/#ps4-packages).
- **feat:** RomM 5.5's arcade platforms by emulator show up: `fba` goes to `roms/fbneo` and `mame-advmame` to `roms/mame`, as `mame` and `fbneo` already went to the Batocera folders of the same name.

### Fixes
- **fix:** Hide prototypes, demos & hacks works with RomM 5.5, where it hid nothing.
- **fix:** With several games in one folder, Play starts the same one whatever order the drive lists them in.

### Good to know
- Checked with RomM 5.5.2. RomM 5.3 and 5.4 still work.
- Arcade games go to in Settings still moves only RomM's own `arcade` platform.

## v0.17.0 (2026-12-04)

Game versions told apart, drawing on the graphics card, and PS4 packages, modules and Switch keys of your own

Thanks to @gorucci for suggesting the work on game versions (#17) and trying it in the nightlies.

### Features
- **feat:** Versions of one game are easy to tell apart. A rom hack, translation or revision that shares its title with others says which it is, in the app and in EmulationStation, and a game's page names its other versions: Y lists them. Hacks and translations kept in a game's own folder in RomM (`hack/`, `translation/`) are listed too, and each downloads as a game of its own. Games you already have keep their name in EmulationStation until you download them again. See [Other versions of a game](https://fraygox.github.io/romm-o-cera/browsing-and-downloading/#other-versions-of-a-game) (#17).
- **feat:** The graphics card draws the app, as often as the screen refreshes: up to 120 frames a second where Batocera runs it at 120 Hz. A box without a graphics card it can use draws as before. Settings › This app has Draw with the GPU (turn it off if the picture is wrong), a Frame rate limit and a Frame counter.
- **feat:** Your own Switch keys (`prod.keys`, `title.keys`), kept in RomM as Switch firmware, are copied to Eden by themselves. None come with the app, and key files you put there yourself are never replaced. See [Switch games](https://fraygox.github.io/romm-o-cera/switch/).
- **feat:** Your own PS4 system modules, kept in RomM as a zip in the PS4 firmware, can be installed for shadPS4 from On this box › BIOS files. None come with the app. See [PS4 system modules](https://fraygox.github.io/romm-o-cera/on-this-box/#ps4-system-modules).
- **feat:** PS4 packages (`.pkg`) of homebrew and your own unlocked dumps can be unpacked into game folders shadPS4 starts, with their update merged in and their DLC where shadPS4 looks for it. Off by default: Settings › Disc compression › Unpack PS4 packages downloads a separate tool from its own GitHub page (it's in Settings › Credits and licenses). PlayStation Store packages can't be unpacked. See [PS4 packages](https://fraygox.github.io/romm-o-cera/on-this-box/#ps4-packages).

### Fixes
- **fix:** A disc game RomM keeps as a zip in a folder of its own is unpacked after download, so EmulationStation lists it.
- **fix:** A PS4 package that can't start no longer says "Ready to play": Activity says what's in the way.
- **fix:** After background downloads, EmulationStation's popup no longer calls a game ready while it still has to be converted to play (a solid Switch .nsz, say): it says it's being set up.
- **fix:** A failed conversion shows its reason under Lately and in Conversions, not the file's path.

## v0.16.0 (2026-12-02)

Switch updates and DLC for Eden, and box art back with "Show filenames" on

Thanks to @gorucci for reporting the missing box art and videos (#15), sending the full log that showed why, and testing the fix.

If games lost their box art or videos to #15 and the app had already given up on them, run Settings › Metadata › Fill in game info once after updating, then exit the app. There's nothing to download again.

### Features
- **feat:** A Switch game's update and DLC from RomM can come with it, or later with Get its update and DLC in its Actions, and Eden loads them with nothing to install. It works with an Eden you added yourself (the app offers to add its folder to Eden's settings) and with the New-batocera-switch add-on (nothing to set). Remove its update and DLC takes off only those. See [Switch games](https://fraygox.github.io/romm-o-cera/switch/).
- **feat:** Switch games that come as a solid .nsz or .xcz, the kind Eden can't start, are rewritten block-compressed so it can: lossless, no keys needed, and checked before the original is replaced. They get about 15% bigger. On by default (Settings › Disc compression › Switch .nsz/.xcz for Eden); games already on the box are under On this box › Compress games already here.

### Fixes
- **fix:** With EmulationStation's "Show filenames instead" on, games get their box art, videos and other media again (#15).
- **fix:** Box art, videos and other media RomM couldn't send are fetched again the next time the app hands games to EmulationStation, instead of up to six hours later (#15).
- **fix:** Game titles and descriptions no longer show empty boxes in EmulationStation for emoji and other symbols its fonts don't have.
- **fix:** New games whose RomM description has Windows line breaks are no longer sent to EmulationStation twice, which slowed big runs on Batocera 44.
- **fix:** A game RomM keeps in its own folder goes on after a pause or a dropped connection, instead of failing as "already on the box".
- **fix:** A PS3 game RomM keeps in its own folder, beside update/ and dlc/, is unpacked after download instead of staying a zip EmulationStation can't list.
- **fix:** Game night's "Only what's on this box" no longer makes a big library wait: it rolls at once from a folder holding only games the app downloaded, and lists any other platform from RomM once a session.

## v0.15.5 (2026-11-24)

Popup sounds on their own, and RomM libraries named like Batocera's

Thanks to @plasmadice for the follow-up on sounds (#14): the clicks and a popup's chime are now set apart.

### Features
- **feat:** Settings › This app has Popup sounds beside Sounds. Sounds sets the clicks as you browse, and Popup sounds the chime when a download is ready, queued or failed, each On, Quiet or Off on its own, so the clicks can be Quiet while popups still chime, or popups can be silent (#14). Clicks only from v0.15.4 carries over as Sounds On and Popup sounds Off.

### Fixes
- **fix:** A RomM library whose folders are named like Batocera's (psx, megadrive, fbneo...), by RomM's short names (ngc, tg16, acpc...) or bound in RomM's config.yml no longer has those platforms missing from the app.
- **fix:** A game RomM still lists after its file left RomM's library says so when you download it, and downloading a platform or a disc set skips it instead of failing on it.
- **fix:** Check games no longer calls a trimmed DS or 3DS image "damaged", nor offers to download every one of them again.
- **fix:** A playlist linked to a drive that isn't mounted no longer stops Games ES can't see, and Check games says it couldn't look instead of "Looking…" for good.
- **fix:** Game night's "Only what's on this box" counts games you copied over yourself, and from a platform rolls only that platform's games.
- **fix:** Compare with RomM says a compressed copy that isn't whole may be damaged and not start, instead of that it "isn't the size of RomM's file".
- **fix:** EmulationStation's popup after background downloads counts a big run as "1,243 games ready", as the app does, not "1243".

## v0.15.4 (2026-11-23)

Clicks only for sounds, and smoother deleting and big runs

Thanks to @plasmadice for suggesting Clicks only (#14) and for the report on deleting and freeing up space (#13) that led to most of the fixes below.

### Features
- **feat:** Settings › This app › Sounds has a Clicks only choice. The clicks as you browse stay, and popups show without a chime when a download is ready, queued or failed, so a big run no longer rings every few seconds (#14).

### Fixes
- **fix:** Quitting or Play now while many games are being deleted asks first, then stops after the game it's on, so none is left half deleted (#13).
- **fix:** While many games are being deleted, Activity's empty list says the card on top follows them instead of "No downloads yet" (#13).
- **fix:** A game Activity downloaded and you deleted since says "Deleted" (#13).
- **fix:** On this box › Space no longer lists hidden folders in roms (a copy's leftovers) as systems with nothing to free in them; the bar still counts their space (#13).
- **fix:** Space › a folder with no games EmulationStation lists (one that isn't a Batocera system, say) says why there's nothing to delete and where to reach it from a PC, instead of only "No games found" (#13).
- **fix:** Free up space no longer freezes for seconds when you delete hundreds of picked games, and its list loads faster on a box with many games.
- **fix:** Deleting a game copied from a Mac also deletes the "._" file the Mac wrote beside it, and Clean up leftovers offers the ones left beside games deleted before, as Leftover Mac file.
- **fix:** On this box and Space say how much there is to clean up, not that it's all "from interrupted downloads" (copies of converted games and a Mac's leftover files aren't).
- **fix:** In a big run, failed downloads are told together every few seconds ("12 downloads failed"), as finished ones are, not as a red popup and sound each.
- **fix:** Activity's "12 of 4,411 done" counts only this run's games, so a platform queued after another finished no longer starts at "1,600 of 3,600 done" with the bar at 0%.
- **fix:** Queueing games while Pause all is on says they wait paused, in amber, instead of "Queued" in green while nothing starts.
- **fix:** Downloading a platform again whose games are paused no longer counts their space twice and asks you to free up space it doesn't need.
- **fix:** Cancelling thousands of downloads at once while Pause all is on no longer freezes the screen for seconds.
- **fix:** Counts of a thousand or more read "2,259" everywhere, as the line on top does, not "2259" in the questions, picks and popups.

### Performance
- **perf:** Deleting many games at once no longer slows down the more games RomM-o-Cera has downloaded.
- **perf:** Closing the app after deleting hundreds of games you downloaded in the same session no longer keeps EmulationStation's game info update busy for a minute or more.
- **perf:** A PS3 platform waiting for its conversions no longer keeps EmulationStation's game info update busy re-reading the conversion queue for every game.

### Documentation
- **docs:** Reporting a problem has a form on GitHub that asks for the version, Batocera's version, what happened, the log and screenshots, and the page says what to send about deleting and freeing up space.

## v0.15.3 (2026-11-22)

Activity's time on top reads as one steady line

Thanks to @plasmadice for reporting this (#12).

### Fixes
- **fix:** Activity's time on top is one line in one colour: "Done in 40 s", "Done in 6 min", "Done in 1 h 20 min". It no longer switches between "Everything's done in" and "Downloads done in" while small files are checked, and it no longer disappears for a moment when a conversion starts: it keeps counting down. While compressing is paused, it counts only the downloads (#12).

## v0.15.2 (2026-11-21)

EmulationStation keeps up after a big download

Thanks to @plasmadice for reporting this, with a video and a log that showed what was going on (#11).

### Fixes
- **fix:** After a big download, EmulationStation no longer lags while RomM-o-Cera hands it the new games' info and images, on Batocera 44 and later. EmulationStation redraws the list on screen each time a game's info or one of its images changes; new games now go to it all at once (a few hundred a time) instead of one game and one image at a time. On a test box with Batocera 44, a whole platform of 1,240 games was in EmulationStation with its info and images 47 seconds after leaving RomM-o-Cera (#11).
- **fix:** A batch of 20 games or more handed to EmulationStation pops up there when it starts ("Game lists may redraw and menus may be slow until it's done") and when it's done, on every Batocera (#11).

### Known limits
- Batocera 43.1's EmulationStation can't take game info all at once (a bug fixed in Batocera 44), so there it still goes one game and one image at a time: after a big download, lists can redraw over and over and menus feel slow until it's done, which can take several minutes for a thousand games. The popup says when it's done.

## v0.15.1 (2026-11-21)

Activity's bar fills up over the whole run

Thanks to @plasmadice for reporting these (#12).

### Fixes
- **fix:** Activity's bar on top fills up over the whole run instead of following the one file downloading, and says how far along it is in % at its end. Games the run already finished stay counted until nothing is left to download, so **Clear finished** doesn't set it back (#12).
- **fix:** Activity's time on top is one size ("Everything's done in about 6 min") and no longer shifts as it ticks down (#12).

## v0.15.0 (2026-11-21)

Download whole platforms and any number of games at once, with an Activity that keeps up

Thanks to @plasmadice, who asked for downloads of any size and whole platforms at once (#1, #2), then tested them and reported most of the fixes and changes below (#3–#11).

### Features
- **feat:** Download any number of games at once. **Download every game in this list**, a collection's **Download the rest** and **Download my backlog** no longer stop at 1,000. RomM-o-Cera lists them first, with how far it has got (B stops it), then one dialog shows how many games, the download size, the room disc games need while they unpack, and a bar of the space on this box: the queue already waiting, these games and the keep-free space. It counts space the way Activity does.
- **feat:** Download whole platforms. On Platforms, **X › Pick several platforms**: each card shows RomM's size for it, A picks, Y picks all, and X downloads the selected platforms, one after another. Multi-disc games stay together, and discs already here join their set.
- **feat:** Whole platforms download only when every game fits. When they don't, the dialog offers **Free up space**, opened with enough games already picked to make the room, and counts again when you come back. Any other list that doesn't fit offers the games that fit, all of them (the rest wait for room), or Free up space.
- **feat:** Activity during a big download says how far along it is ("12 of 4,411 done") and what's left by platform, and tells you about finished games together every few seconds instead of one toast per game. Its X menu retries every failed download at once and runs a full check of the platforms the downloads went to.
- **feat:** Activity's card on top shows what's going on at the left and when everything is done at the right ("Everything's done in about 12 min"), with the counts under them (#6).
- **feat:** **Popups in the app** (Settings › Downloads, on by default): turn it off and the app no longer pops up as downloads finish. Activity and the top bar still show them, and problems still pop up (#9).
- **feat:** Deleting many games at once (from **Games from RomM**, **Free up space** or **Games ES can't see**) shows how far along it is in the top bar ("Deleting 12 of 40 games") and on Activity's card, from any screen. One batch runs at a time (#10).

### Fixes
- **fix:** Activity's time left follows the pace the queue really keeps over the last minute, so with many small downloads it shows up after a few seconds and holds steady instead of jumping with each file. The pace is measured while Activity is closed too, so the time is there as soon as you open it (#4, #7).
- **fix:** Activity's line on top holds steady while fast downloads change state, instead of flickering between them (#5).
- **fix:** **Pause all** ends once nothing is left to download, so games you queue after cancelling or clearing the rest start downloading. One an earlier version left on with nothing queued ends when the app starts (#8).
- **fix:** Check games forgets a missing file once its game is deleted, and a check with no games left on the box clears the last result (#3).
- **fix:** Check games lists a disc's missing track once, under its cue or gdi, instead of twice.
- **fix:** Check games lets a game be downloaded again when a later check finds it broken again after its last download.
- **fix:** Check games no longer lists a game as broken when its download again replaced it while the check ran.

### Under the hood
- **perf:** Queueing thousands of games takes under a second (4,000 games: from 12 minutes and 11 GB of writes to 0.3 s and 4 MB).
- **perf:** The download queue and the list of games RomM-o-Cera downloaded (`installed.json`) are saved as small changes beside each file, instead of rewriting the whole file for every game. On a big download that is a few MB written instead of gigabytes.
- **perf:** Activity and game lists stay smooth with thousands of downloads queued, and a big queue no longer grows the app's memory as games finish.
- **perf:** Background work after you leave the app (downloads, unpacking, compressing, and handing game info to EmulationStation) runs at low priority, so EmulationStation's menus and your games come first (#11).

### Upgrading
- Nothing to do. The first change after updating saves both files as before, then keeps a small change log beside each (`installed.json.changes`, `download-queue.json.changes`).
- **Going back to v0.14.0 or earlier:** use **Settings › Updates › Go back to the previous version**, which saves both files whole first. If you install an older version by hand after RomM-o-Cera or a background download was stopped abruptly (a power cut, a crash), that version can miss the latest changes. Games downloaded since then still play and show as on this box, but it no longer knows it downloaded them, so it won't delete them for you. Downloads that had finished may also queue again. Going back to an older version any other way isn't supported.
- On Platforms, **X** opens Actions; **Game night** is its first entry.

### Known limits
- Platform sizes on the Platforms cards come from RomM 5.4 and later; with an older RomM the cards show the game count only.
- Before a queued disc game downloads, RomM-o-Cera reads its zip's contents from RomM in the background, one game at a time, so the space it needs is exact. Queueing a whole disc platform makes that a few small requests per game.
- Deleting thousands of games takes a while, longest on an SD card: each game is written to disk before the next, so a power cut mid-way never leaves EmulationStation listing a game that's gone.

## v0.14.0 (2026-11-12)

Music: your RomM soundtracks, played in the app or as EmulationStation's menu music

### Features
- **feat:** **Music** on Home, once your RomM has soundtracks (RomM's jukebox: the audio files in a game's `soundtrack/` folder; checked with RomM 5.4). Soundtracks sit on shelves of covers you can group by system, game genre, composer, decade or name, with your RomM favourites, playlists and saved mixes above them, and shelves for what's new and what's on this box.
- **feat:** Play soundtracks in the app. A opens what's focused and X plays it at once; **Shuffle everything** plays the whole jukebox in a new order each time. In a list of tracks A plays from the selected track, X pauses, Y shuffles and L2/R2 skip. The music carries on while you browse, the top bar names the track and its soundtrack, and it stops when the app closes or a game starts.
- **feat:** **Search** finds soundtracks by the game's name, composers, and tracks by title, artist or album. Y on a shelf of soundtracks shows all of it as a wall, sorted by name, newest in RomM, longest or oldest game.
- **feat:** **Menu music**: EmulationStation plays the soundtracks you choose in its menus. Each source is a switch and they add up: your RomM favourites, a RomM playlist, the games on this box, single games, and mixes you build by game genre, music genre, artist, platform, decade and length. The app keeps the tracks in `music/romm-o-cera/` in step with RomM, under a space limit you set (10 GB by default), and removes only files it placed.
- **feat:** A game's page shows its soundtrack (tracks and length), and its Actions play it or add it to the menu music.

### Fixes
- **fix:** A game installed before it gained a soundtrack in RomM is no longer listed as **Newer in RomM** in Compare. RomM counts the music in the game's size; the game's own checksums now decide.

### Upgrading
- Nothing to do. Music appears by itself when your RomM has soundtracks, and menu music is off until you switch it on.
- Favourites and playlists belong to a RomM account, and a token reads them only if it was made with the `playlists.read` scope. Without it those rows say **Not available with this token**; everything else works. Pair again, or make a token with that scope, to use them.

### Known limits
- With EmulationStation's **Only play system-specific music** on, it skips the app's folder: leave that setting off for menu music.
- Music of your own in the box's music folder plays alongside the soundtracks; it is never touched.
- The first time Music opens, groupings other than by system wait a moment while the app reads RomM's track list. It keeps what it learned until RomM's soundtracks change.
- A game with a soundtrack shows RomM's size for it, which includes the music. Only the game is downloaded.
- Starring tracks and making playlists is done in RomM; the app reads them.
- The app plays `.mp3`, `.ogg`, `.flac`, `.wav` and `.opus`. EmulationStation plays the same formats as menu music.

## v0.13.3 (2026-11-11)

Xbox 360 discs that only start a package now start on Batocera, and patch files still download on RomM 5.5

### Features
- **feat:** An Xbox 360 disc that only starts a package stored on it now starts on Batocera. A few retail discs are built this way, and xenia-canary asked to be closed and started again every time, from the `.iso` and from a `.zar` alike. Such a disc becomes a `Game.xbox360` launcher, which EmulationStation lists as the game, and a `Game.packages` folder beside it.
- **feat:** The add-ons and the update on such a disc are unpacked and linked where xenia-canary looks for them, so it finds them with nothing to install by hand. Every block is checked against the checksum its package carries before the image is deleted.
- **feat:** This happens whether **Xbox 360 to .zar** is on or off, since the game can't start otherwise. The two small Xbox 360 tools are downloaded the first time there is an Xbox 360 image on the box.
- **feat:** On this box › Compress games already here offers such discs that are already on the box, as an image or as a `.zar` made earlier, as becoming a "xenia launcher".
- **feat:** Activity shows **Getting it ready** for such a game until it has been set up, instead of Ready to play.

### Fixes
- **fix:** An Xbox 360 game is kept as a `.zar` only when that is smaller than its image; otherwise the image stays.
- **fix:** A patch file kept beside a game in RomM (`.ips`, `.bps`, `.ppf` and the like) still downloads with the game on RomM 5.5, which lists it as a patch instead of a game file. Nothing changes on RomM 5.4.
- **fix:** Activity's top line says Unpacking or Checking downloads while a finished download is unpacked or checked, not "Everything's done in 1 s".

### Upgrading
- A disc of this kind that an earlier version turned into a `.zar` still can't start. Open On this box › Compress games already here and convert it there, or delete it and download it again.
- To leave such discs as they are, set `"x360_packages": false` in config.json. There is no Settings row for it.

### Known limits
- Only a disc that is plainly of this kind is set up: a small `default.xex`, no other program on the disc, and exactly one title package. Any other disc is handled as before.
- EmulationStation can list the downloaded `.iso` for the short time before the launcher is made. It can't start; the launcher takes its place.
- Deleting the game removes the launcher and its folder. The links it had in `saves/xbox360` then lead nowhere; they take no space and are replaced if the game is downloaded again.
- An add-on already in xenia-canary's content folder, installed from its own menu or linked there by you, is left as it is.
- Xbox 360 on Batocera is x86_64 only.

## v0.13.2 (2026-11-11)

Stalled and on-hold downloads say why, a download speed limit, and a BIOS fix for Batocera 44

### Features
- **feat:** A download that gets nothing from RomM for ten seconds says **Stalled** instead of a speed.
- **feat:** When RomM turns the token away, the whole queue goes on hold with one line saying so, instead of each game failing. Pair again in Settings, then resume.
- **feat:** Settings has a **Download speed limit** for every download, beside the one that applies while a game runs.
- **feat:** Play now asks first when a system has none of the BIOS files Batocera lists for it, since the game would most likely close again at once.
- **feat:** A game downloaded again takes the place of its earlier finished row in Activity.

### Fixes
- **fix:** Play now for PlayStation games and the BIOS files screen work on Batocera 44, which lists two good checksums for one PlayStation BIOS file. Either copy counts as right.

### Docs
- **docs:** Disc compression says why `.cia` files are left as they are.

## v0.13.1 (2026-11-11)

More systems compress: 32X CD, SuperGrafx CD and Triforce, with Dolphin's current tool

### Features
- **feat:** 32X CD and SuperGrafx CD games are compressed to CHD, and Triforce images to RVZ, like the other disc systems.
- **feat:** GameCube and Wii to RVZ uses dolphin-tool 2609b, Dolphin's current release. A box with it turned on fetches the new one by itself; the RVZ files it writes are the same.

## v0.13.0 (2026-11-11)

A sweep: safer deletes and taps, clearer connection errors, and a quieter idle

### Features
- **feat:** A still screen redraws a few times a second instead of sixty, so the app uses far less battery while you're not touching it. Any input wakes it at once.
- **feat:** Dates read the same on every screen: "3 Oct 2026", with the time where it matters.
- **feat:** On a keyboard, F2 stands in for Y while a text field is open, so Welcome's Advanced can be reached without a controller.
- **feat:** Tapping the last cover in view on a shelf brings the next one into view, so a finger reaches a whole shelf.
- **feat:** Compress disc games to CHD says "Not available" on a box whose chdman is missing or won't run, and disc games there stay as they downloaded and play.

### Fixes
- **fix:** Free up space, Download again and Games ES can't see no longer delete a game's art, video and manual.
- **fix:** Starting RomM-o-Cera a second time while it's running no longer wrecks the download in progress.
- **fix:** A double tap never confirms a delete or changes a setting on the screen the first tap opened.
- **fix:** A game converted under a new name no longer writes its art over a file already there under that name.
- **fix:** The delete confirm in Games from RomM no longer says art and video will be removed.
- **fix:** A server address that answers something other than RomM no longer crashes the app at every start.
- **fix:** Updates says it couldn't ask GitHub when it couldn't, instead of "You have the latest version".
- **fix:** A plain-http RomM typed as https is told to use `http://`, and the `http://` key replaces the `https://` already typed.
- **fix:** A RomM that has moved to another address or wants https says so, instead of blaming the token.
- **fix:** Welcome says why it came back when RomM turned the saved token away.
- **fix:** The header stops saying Online once RomM can't be reached or rejects the token, and Test connection brings it back.
- **fix:** A search that fails says so instead of showing "Searching…" forever, and a game list that fails shows the whole reason.
- **fix:** A library that grows while it's being listed no longer shows a game twice.
- **fix:** Delete and other coloured buttons have readable labels in every theme.
- **fix:** Activity no longer gives a finish time while a download is paused or waiting for space.
- **fix:** Conversions and On this box count the queue the same way.
- **fix:** An empty leftover folder is no longer shown as "0 B of leftovers", and the Space panel's rule no longer runs through a row.
- **fix:** Tapping the logo on a text field no longer saves what's typed.
- **fix:** Home, PgUp and PgDn work while typing, and a held Backspace keeps deleting.
- **fix:** What's new shows a command from the release notes as written.
- **fix:** An interrupted tool download no longer leaves a partial file behind.
- **fix:** A CA bundle that isn't there is named in the error.

### Docs
- **docs:** First-launch steps in the README and installer describe Welcome.
- **docs:** [Controls](https://github.com/fraygox/romm-o-cera/blob/main/docs/controls.md), Browsing and [Settings](https://github.com/fraygox/romm-o-cera/blob/main/docs/settings.md) match the app: Activity's name, Backlog's place, the Pair button, the picking menu, and the settings rows that had no description.

## v0.12.3 (2026-11-10)

Clearer touch and reporting steps, and a log that says its version

### Fixes
- **fix:** The log's start line says the app's version, so a log sent with a report says which build wrote it.
- **fix:** What's new shows a command from the release notes without its code-fence line.

### Docs
- **docs:** [Reporting a problem](https://github.com/fraygox/romm-o-cera/blob/main/docs/reporting-a-problem.md) points at where the app's version and Batocera's are shown, and [Controls](https://github.com/fraygox/romm-o-cera/blob/main/docs/controls.md) says which things open on one tap and which on two.

### Upgrading
v0.12.1 made controllers use Batocera's own mapping (the Steam Deck and other handhelds). If your controller can't drive the app, you can't reach Settings → Updates with it. Any of these gets you this version; your settings, queue and downloaded games are kept.

- **Touch screen or keyboard** (a Steam Deck's screen works): open the app and tap **Settings** on Home, then **Updates**, then the **Updates** row that names the new version, then **Update and restart**. One tap each. If the app opens on Welcome because no RomM server is set yet, tap **Later** in the bar at the bottom first. On a keyboard: arrows, Enter, and Esc to go back.
- **Over SSH** (user `root`, password `linux` unless you changed it): run the installer again.
  ```
  curl -fsSL https://github.com/fraygox/romm-o-cera/releases/latest/download/install.sh | sh
  ```
- **No SSH:** download `romm-o-cera.zip` from this release and copy its `rommbrowser` folder over the one in `\\BATOCERA\share\roms\pygame\`, replacing the files.

Then start RomM-o-Cera again. If a button still does the wrong thing, copy `romm-browser.log` from `\\BATOCERA\share\system\romm-browser\` and attach it to an issue: its `pad:` lines say how the app reads your controller.

## v0.12.2 (2026-11-10)

The log says how each controller is read, and the docs say how to report a problem

### Fixes
- **fix:** The log names each controller, its ID and whether Batocera had a mapping for it, so a report about buttons can be answered from one file.

### Docs
- **docs:** [Reporting a problem](https://github.com/fraygox/romm-o-cera/blob/main/docs/reporting-a-problem.md) says what to send with a report: the version, how to get the log off the box, and what the controller lines in it mean.

### Upgrading
v0.12.1 made controllers use Batocera's own mapping (the Steam Deck and other handhelds). If your controller can't drive the app, you can't reach Settings → Updates with it. Any of these gets you this version; your settings, queue and downloaded games are kept.

- **Touch screen or keyboard** (a Steam Deck's screen works): open the app and tap **Settings** on Home, then **Updates**, then the **Updates** row that names the new version, then **Update and restart**. One tap each. On a keyboard: arrows, Enter, and Esc to go back.
- **Over SSH** (user `root`, password `linux` unless you changed it): run the installer again.
  ```
  curl -fsSL https://github.com/fraygox/romm-o-cera/releases/latest/download/install.sh | sh
  ```
- **No SSH:** download `romm-o-cera.zip` from this release and copy its `rommbrowser` folder over the one in `\\BATOCERA\share\roms\pygame\`, replacing the files.

Then start RomM-o-Cera again. If a button still does the wrong thing, copy `romm-browser.log` from `\\BATOCERA\share\system\romm-browser\` and attach it to an issue: its `pad:` lines say how the app reads your controller.

## v0.12.1 (2026-11-10)

Controllers use Batocera's own mapping, so the Steam Deck and other handhelds work

### Fixes
- **fix:** Controllers use the mapping Batocera has for them: the one EmulationStation ships for the pad, or the one you made in Controller & Bluetooth settings → Controller mapping. Before this the app guessed a pad's buttons by number, which only suited Xbox-style and plain USB pads. On a Steam Deck the buttons did the wrong things and the D-pad did nothing, and other handhelds and pads with their own button order were off too. There's nothing to map in the app.

### Upgrading
If your controller can't drive the app, you can't reach Settings → Updates with it. Any of these gets you this version; your settings, queue and downloaded games are kept.

- **Touch screen or keyboard** (a Steam Deck's screen works): open the app and tap **Settings** on Home, then **Updates**, then the **Updates** row that names the new version, then **Update and restart**. One tap each. On a keyboard: arrows, Enter, and Esc to go back.
- **Over SSH** (user `root`, password `linux` unless you changed it): run the installer again.
  ```
  curl -fsSL https://github.com/fraygox/romm-o-cera/releases/latest/download/install.sh | sh
  ```
- **No SSH:** download `romm-o-cera.zip` from this release and copy its `rommbrowser` folder over the one in `\\BATOCERA\share\roms\pygame\`, replacing the files.

Then start RomM-o-Cera again. If a button still does the wrong thing, it's wrong in Batocera's mapping for the pad: map it again in EmulationStation (Main menu → Controller & Bluetooth settings → Controller mapping) and start the app again.

## v0.12.0 (2026-11-06)

Your games and files are safe: the app changes only what it downloaded or what a confirm lists, and Check games and On this box show what needs a look at a glance

### Features
- **feat:** Check games lists the last check's findings beside a panel that says what's wrong and what downloading again does. Y checks again, X Actions has a quick and a full check, and Games ES can't see sits under the findings.
- **feat:** On this box opens with one line about the whole box over its space bar. Each section shows its state at a glance: a value on the right, and a coloured line and edge when it needs a look.
- **feat:** Y searches in every list of games (a collection's filter moved to the pills and X Actions). Home's and Game night's panels say where a game stands; A opens its page, where Play now or Download is. Section labels are in sentence case.

### Your files are safe
- **fix:** Each download records the files it wrote, so deleting one of RomM-o-Cera's games takes only those. A patch, cheat, translation, save or note you add to its folder stays. A file of the app's that something else changed or replaced since is treated like one you put there.
- **fix:** Games you put on the box yourself can still be deleted, freed up, downloaded again, repaired by Check games and compressed. The confirm says the game wasn't downloaded by RomM-o-Cera and lists exactly the files that go or get replaced: the game file and the tracks its sheet names (in a folder named like the game, the files named like it), or a playlist of yours alone. Your notes, saves, patches, cheats, other games beside it, and tracks or discs another sheet or playlist uses are never touched. Download all damaged again says how many weren't downloaded by RomM-o-Cera.
- **fix:** A confirm acts only on the files it showed: a file swapped while it's open, or before a queued download runs, is left alone.
- **fix:** Nothing automatic writes over a file the app didn't write. A download unpacks beside your files in a game's folder, never over them, and compresses only what it brought.
- **fix:** Art, videos and manuals are never deleted or written over. Deleting a game leaves them. Downloads and Fill in game info add art only where nothing is there yet under EmulationStation's name for it, and never write through a link.
- **fix:** A folder you made that's named like a RomM game is that game only when a game file in it is named like it too, so Delete, Check games and Compare never take your cheats, patches, saves or other games in it for RomM's. Patches and cheats (`.ips`, `.bps`, `.ppf`, `.cht`…) are never taken for a game.
- **fix:** Compressing never replaces or deletes a file it didn't make (unless that file is certainly cut short and a fresh copy of the game came down beside it). A game whose compressed name is already taken is listed under "can't convert" with what to do. A game in its own folder keeps the folder when it holds anything of yours, and a playlist of yours moves beside the compressed discs. A disc still being unpacked or copied isn't offered yet.
- **fix:** Clean up leftovers offers a converted game's originals only when the converted file checks out and nothing still uses them. It never offers a zip holding anything besides the disc, a `.7z` kept beside a CHD, another program's partial download, or a partial or temporary file changed in the last hour.
- **fix:** Games ES can't see › Unpack keeps the Keep free on disk reserve, and refuses an archive named like a game ES already lists beside it. Memory cards and other saves are no longer listed there.

### Fixes
- **fix:** Cancelled, interrupted and repaired downloads, disc compression, updates and background hand-overs no longer leave a broken or half-deleted game or app behind. Closing the app or updating stops an unpack in progress; it starts again later, with nothing half-unpacked left behind.
- **fix:** A disc image missing a quarter or more of its disc counts as cut short: Check games marks it damaged and it's never compressed (and its original deleted) as if it were whole.
- **fix:** Compare says "Differs from RomM's" for a copy that isn't the same as RomM's (a CHD cut short included), and "Newer in RomM" only when RomM's file changed since the app downloaded it. A compressed copy the app didn't make matches by name only (Check games' Full check catches a damaged one), and a folder holding only your own files is no longer a match.
- **fix:** A game whose file was changed since it was downloaded says so, a game whose later download failed still shows as on the box with Play now and Delete, and a retried download is compressed as soon as it's in.
- **fix:** Fill in game info no longer lists a game again and again for art it won't write over, and its confirm says plainly what it adds.
- **fix:** Game night starts over when you change who's playing or Only what's on this box, so a roll that finds nothing no longer leaves a game that doesn't fit on screen.
- **fix:** Changing a setting when the disk is full says it couldn't be saved instead of closing the app.

### Upgrading
- A game downloaded before this version has no list of its files, so deleting it still takes the game files in its folder (never your notes, saves, patches or cheats). Games downloaded from now on are deleted file by file.
- If you downloaded a game again with v0.11.2 or earlier and got "already on the box under that name", delete the leftover `.zip` beside its CHD.

### Known limits
- Your art under the names EmulationStation gives a game's art (`images/<game>-image.png`…) that no gamelist entry links stays on disk but isn't linked, so that game shows no picture of that kind; link it in EmulationStation's metadata editor. Older downloads whose image is only the box art again keep it.
- Downloading again over a game you copied in yourself gives it RomM's name and art, not the name and art links you had set (your files stay). Downloading into a folder that also holds a near-same-named sheet of yours (a translation) can still give RomM's name to your sheet.
- A converted disc is checked against its own checksums and RomM's size, not RomM's contents: a different disc of exactly the same size put in place of a game's CHD passes Full check, and Compare goes by names.
- Compare can show a folder named like a game, holding only a sheet of yours whose tracks are missing, as a match (Check games flags it).
- A PS3 disc left partly decrypted by another tool is caught in most layouts but not all (see the PS3 page).

## v0.11.2 (2026-10-17)

Faster game info away from home, and clearer words, counts and buttons on every screen

### Performance
- **perf:** Game info and media reach EmulationStation up to 7 times faster when RomM is far away: they're fetched several at a time, as many as the box's CPU and the connection allow. A small box stays at two at a time.

### Fixes
- **fix:** Compressing shows what happened in words: "to CHD · 22.0 MB, now 147 KB", or the reason it was skipped, never the worker's log line; a queued disc shows its real size, tracks included.
- **fix:** Activity counts the queue the way the header does, says how many are paused, and downloads held by Pause all say On hold.
- **fix:** Counts of one read as one ("Delete 1 game?"), a one-game collection on the box says On this box, platform tiles always say games, and a shelf's position reads 4 / 46 so it isn't mistaken for what's on the box.
- **fix:** Deleting asks Keep or Delete; Leftovers, Free up space and Conversions show where they are (On this box › Space › …); the address and token editors are named as their Settings rows; Settings only shows "Now:" for rows that hold a setting.
- **fix:** Picking several labels X with what it does (Act on 2), Game night only offers another roll when one could find a game, the Search keyboard has no keys twice, game facts have room between them, and no screen draws a character the font lacks.

## v0.11.1 (2026-10-16)

Safer disc compression (multi-disc playlists, LibCrypt .sbi files, exFAT drives), update checks that retry, and systems called by their names

### Fixes
- **fix:** Compressing games already here is safer with disc games: two different games in one folder are no longer joined into one playlist, a conversion that fails on a later disc removes the discs it had already made (so EmulationStation doesn't list the game twice), and a multi-disc game lying straight in the system folder gets its playlist under its full name.
- **fix:** A PS1 game with a LibCrypt .sbi file keeps working after CHD compression: the .sbi moves beside the CHD.
- **fix:** Compression that waits for space no longer keeps the box busy retrying; it starts again once space is freed.
- **fix:** Compress games already here works on a box whose userdata drive is exFAT or FAT32, and one game whose cue sheet can't be read is listed with the reason instead of emptying the list.
- **fix:** A compressed disc game's art and info go to EmulationStation once, not once for every track file, and Fill in game info's first big run is quicker on SD cards.
- **fix:** A daily update check that couldn't reach GitHub tries again within the hour instead of the next day, and Updates says GitHub can't be reached after 6 seconds, not 20.
- **fix:** Compress, Space, Free up space and Games from RomM call each system by its name (PlayStation 2, not ps2); the breadcrumb at the top no longer runs into the download count, and Space no longer draws over its bars.
- **fix:** Game night's Y is called Roll again everywhere, and Leftovers shows its buttons in its panel like the other lists.

## v0.11.0 (2026-10-14)

Settings in sections, and a Metadata section: EmulationStation gets RomM's screenshots, logos, videos and more

### Features
- **feat:** Settings opens on a list of its sections, each showing its current state; A opens one and L/R jump between them.
- **feat:** A new Metadata section in Settings picks what EmulationStation gets for a game: its screenshot or box art as the image, videos up to a size or none, extra art, region, language and series, and manuals; Fill in game info is one press away.
- **feat:** Downloads and Fill in game info give EmulationStation everything RomM has stored for a game: its screenshot as the image, the box art, logo, title screen, 3D box, box back, fan art, cartridge and video, and its region, language and series. Games downloaded with an earlier version get their screenshot with Fill in game info; a picture of your own is never replaced.

### Fixes
- **fix:** Fill in game info no longer lists games it has just filled in, also when run again before leaving RomM-o-Cera.
- **fix:** A game deleted and downloaded again gets its box art and the rest of its media again.
- **fix:** A disc game converted to CHD keeps its media, also when EmulationStation hadn't saved it yet, and its alternative box art follows it.

### Documentation
- **docs:** The README asks you to use RomM-o-Cera with care, and says it provides no games, BIOS, firmware or keys: you bring your own.

## v0.10.0 (2026-10-13)

a new Home with shelves, Collections as shelves of covers, a game page, Activity for downloads and compressing, a first-run Welcome, Game night, your RomM backlog, a live theme picker with 26 themes, and Wii U compression

### Features
- **feat:** Home shows shelves of what you're playing, recommended, new in RomM, your backlog and collections beside a rail of destinations, with the focused game's cover and Play now or Download.
- **feat:** A game page shows a game's facts, your RomM status, rating, note and achievements, screenshots and a QR code to open it in RomM; for a game on the box it compares this box with RomM.
- **feat:** Activity shows downloads and on-box compressing side by side, says when everything is done, and pauses, resumes or stops the running conversion.
- **feat:** A first-run Welcome walks a new box through the server address (TLS options under Advanced), pairing with RomM and its first platform.
- **feat:** Collections are shelves of cover mosaics by kind, each tile showing how much of it is on this box; Y shows a whole kind as a wall, and a collection's games filter by what's here.
- **feat:** Settings, Collections tile size shows more or fewer collections at once (Small, Medium, Large).
- **feat:** A on any game opens its page, Home's shelves included; Play now or Download is the page's big button.
- **feat:** Game night rolls a game for tonight's players, from your whole library or only what's on this box, and keeps the rolls you passed on.
- **feat:** Backlog lists your RomM backlog and downloads it in one go, what fits first.
- **feat:** Compare with RomM, inside a platform or collection, shows which games match RomM, are newer in RomM or aren't in RomM, and gets the newer copy.
- **feat:** What's new shows the release notes once after an update.
- **feat:** One on-screen keyboard everywhere, with a digit row, a symbols layer and keys made for each field.
- **feat:** Compress, Leftovers, Conversions, Credits, BIOS, Free up space and Games ES can't see show a list with a detail panel; Compress says how much smaller each system gets.
- **feat:** Settings → Theme opens a picker with every theme as a card: moving previews it across the whole app, A keeps it, Y switches a card to OLED.
- **feat:** Twenty new themes, from Brick and Red Visor OLED to Synthwave, Nord and Paper; the Nintendo themes are now called Kyoto.
- **feat:** A Custom theme lets you pick your own colours (accent, background tint, tint strength and dark, OLED or light), and it always stays easy to read.
- **feat:** Match theme to controller (off by default) picks PlayStation, Xbox or Kyoto colours to match your pad.
- **feat:** Wii U compression: Wii U to .wux (on by default) shrinks disc images losslessly with no keys, often by 90%; Decrypt Wii U discs makes .wua for the games whose disc key you have, with the disc's own update and DLC inside, so Cemu starts them updated and needs no key to play. The tool installs itself when there are Wii U games to compress.
- **feat:** Online in the header and Settings says which RomM version the server runs, and Test connection names it.
- **feat:** Play now starts a game you just downloaded: RomM-o-Cera closes and EmulationStation starts it as soon as it's listed.
- **feat:** The Players filter (2+, 3+, 4+) shows only games for that many players, for a game night.
- **feat:** Recommended for you on the home screen lists the games RomM picks from what you play, each with why.
- **feat:** X on a theme in the picker starts your Custom theme from it.
- **feat:** Updating or going back restarts RomM-o-Cera by itself: downloads pause and carry on when it's back, and nothing of the old version keeps running.
- **feat:** Every list picks several rows the same way, jumps with L2/R2 and pages with left/right, and Games from RomM gets covers, details, a sort and the game's menu.
- **feat:** Search's top matches work with the controller and keyboard, and open a game's menu if it's here.
- **feat:** Check games checks RVZ, squashfs and PS3 game folders too, and names any tool it's missing.
- **feat:** Compress lists the games it can't convert (an encrypted dump, a disc without its key, a damaged .cso) with the reason.
- **feat:** Disc compression also waits while EmulationStation scrapes, installs, hashes or updates.
- **feat:** EmulationStation shows a message box when background downloads are stuck on a full drive or a refused token.
- **feat:** Settings, Documentation shows a QR code that opens the documentation on your phone.
- **feat:** Settings can turn off the daily update check; Updates still checks when you select it, and turning it back on checks straight away.
- **feat:** Controllers without an SDL mapping get L2 and R2.
- **feat:** A tap left of a choice's value steps back, in Settings, menus and the hint bar.

### Performance
- **perf:** New downloads show up in EmulationStation without it reloading every system.

### Fixes
- **fix:** A zipped game is unpacked when the system's emulator can't open zips, so N64 games start with Batocera's default emulator.
- **fix:** X is labelled Actions on every pad, so Xbox no longer shows two Menu buttons.
- **fix:** The smallest text is a little bigger, and tags, counts and never-played lines use the readable grey.
- **fix:** Saving settings on a box configured by ROMM_URL/ROMM_TOKEN no longer writes them into config.json.
- **fix:** A click or tap acts on exactly the row under it, on scrolled lists too.
- **fix:** A menu taller than the screen scrolls to the selected row, and Reset settings' hint no longer offers left/right.
- **fix:** Resume all right after Pause all no longer leaves a download paused.
- **fix:** Cancelling a paused download asks first, and says how much of it is deleted.
- **fix:** A key tapped after a tapped search match types instead of reopening the match.
- **fix:** The same message shown again renews its toast with a count instead of stacking copies.
- **fix:** Low-memory mode can go back to Auto in Settings, and the Settings page documents every row.
- **fix:** Compress's can't-convert list names the fix for that system only.
- **fix:** A finished conversion and the compress command line show sizes in the app's units.
- **fix:** A stopped disc compression leaves no half-written file behind.
- **fix:** romm-browser.log starts a new file every 10 MB and keeps the last nine.
- **fix:** Space estimates read what a zip really holds from RomM, and a queue counts each zip only until it's unpacked, so Downloads and "the N that fit" ask for the room they really need.
- **fix:** A setting's help uses the panel's room, so the longer ones (Xbox 360 to .zar, Decrypt PS3 discs) show whole.

### Under the hood
- **refactor:** The app's screens, drawing, input and theme live in their own modules instead of one 7,600-line file.
- **refactor:** Every call to EmulationStation, from the app and the background helpers, goes through one small client with the same timeouts and errors.
- **refactor:** The background workers share one lock helper, and the library planner takes its system order from the converter table.
- **refactor:** The library hands out a snapshot of its records; the conversion screens read the worker's state through one function.
- **refactor:** dolphin-tool and the Xbox 360 tools are described once, and installed and offered by one path.
- **refactor:** deploy.sh swaps the whole app folder in one step, as the in-app updater does.

### Upgrading
- **Close RomM-o-Cera and open it again once this update is installed**, before compressing or downloading
  anything (the update's last screen has the button). Until you do, the old version still running can
  stop with an error on the Compress screen, and from v0.7.x it can't copy a game's saves to its new file
  name when a download replaces a differently named copy (the saves stay under the old name). From this
  version on, updating closes the app by itself.

## v0.9.0 (2026-10-12)

update channels, half the memory at 4K, and a busy RomM no longer breaks covers or downloads

### Features
- **feat:** *Update channel* (Settings → Updates): **Stable** gets releases; **Nightly** also gets builds of the newest changes as they land: fixes sooner, less tested. Updates finds the newest one straight away, and back on Stable you keep the nightly until a release is newer. From the shell: `curl -fsSL https://github.com/fraygox/romm-o-cera/releases/latest/download/install.sh | VERSION=nightly sh`.

### Performance
- **perf:** Memory stays bounded however long you browse. Scrolling a long list at 4K used to grow the app past 1.1 GB; it now levels off around 450 MB, and boxes with under 3 GB of RAM keep half as much again. Covers are kept at the size they're drawn, and long lists keep only the pages near the cursor.
- **perf:** Check games, BIOS lookups and long game lists ask RomM several things at once: a full check of a large library takes about 40% less time, and keeps only the games on the box in memory.
- **perf:** Covers load on a fixed set of threads, newest first, so the screen you're looking at fills before the rows you scrolled past.

### Fixes
- **fix:** When RomM (or the proxy in front of it) is busy, the app sends it fewer requests at once and tries again after the wait it asks for, for covers, lists and downloads alike, instead of every request failing. Connections are kept open and shared, including after an error.
- **fix:** A cover that didn't load is fetched again a little later, instead of showing "no cover" for the rest of the session.
- **fix:** Korean titles, Greek letters and symbols such as Ⅱ and ‼ draw instead of showing as boxes.
- **fix:** Batocera's screenshot hotkey no longer hides the app behind a white screen.
- **fix:** A quick keyboard tap moves the selection once instead of running on by itself.
- **fix:** A screen that can't reach RomM says so in red, instead of showing an empty or all-clear list.
- **fix:** Compress can make Xbox images bootable even when Xbox to squashfs is off.
- **fix:** "Convert next" and "Remove from the queue" leave alone a conversion that has already started or finished.
- **fix:** Deleting a multi-disc set frees its space for conversions waiting on it.
- **fix:** Multi-disc playlists are written all at once, so a crash can't leave half of one.
- **fix:** Without chdman, Check games reports the CHDs it couldn't verify, instead of calling them damaged.
- **fix:** The app starts on a full disk instead of crashing.
- **fix:** BIOS and PS3 key downloads are written to disk in full before they're put in place.

### Under the hood
- **ci:** Every change is now published to GitHub as it's made; GitHub Actions test each one, build the nightly, and publish releases and the docs site.

