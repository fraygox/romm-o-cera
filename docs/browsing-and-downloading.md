# Browsing and downloading

## Finding games

- **Platforms**: only those with a Batocera system (RomM's Windows platform
  `win` goes to `windows`; Nintendo DSi to `nds`; all Amiga games go to
  `amiga500`, so a library of AGA games wants `{"amiga": "amiga1200"}` in
  `platform_map`, or the Amiga model set per game in Batocera). RomM's own folder names
  (`ps1`, `genesis`, `arcade`, or its short ones: `ngc`, `tg16`, `acpc`...) and
  Batocera's (`psx`, `megadrive`, `fbneo`...)
  both work, as does a folder bound to a platform in RomM's `config.yml`. A
  platform no Batocera system plays isn't listed; the log names it, and
  `platform_map` ([Settings](settings.md#configjson)) can send it to a system. The
  platforms are cards, A to Z, three across under a spotlight for the focused one: three
  of its covers, the folder its games go to (`roms/psx`), its size in RomM, and how many of
  its games are on this box with the space free. Each card has a mosaic of the platform's
  covers, its name, and how many games RomM has or how many of them are on the box ("26 of
  1,240 here", green with a tick when all are: the games its list ticks ✓, one you copied over
  by hand too). The app works these counts out ahead, in the background, a few seconds after it
  connects, and remembers them, so they are there the next time it opens; see
  [How the counts are kept](#how-the-counts-are-kept). **Y** searches the
  platform under the cursor, **L/R** move a page; **X Actions** has Game night from it and
  **Pick several platforms**, to download whole platforms at once (see
  [Downloading many games](#downloading-many-games)).
- **Collections**: your collections under a spotlight for the focused one, with their
  kinds as tabs (All, Top lists, Themes, Series, your own kinds, Your collections, Smart)
  and, as the last tab, **RomM's lists**: RomM's own groupings and your RomM lists. See
  [Collections](#collections).
- **Home** has a large spotlight at the top that shows whatever has the focus. Under it
  are five tabs, each with one shelf of covers: **Playing** and **Backlog** (your RomM
  statuses, RomM 5 and newer), **For you** (Recommended for you), **New in RomM** and
  **Collections**. Under the shelf is a row of places: Search, Platforms, Game night,
  Activity, On this box, Settings, and Music once your RomM has soundtracks.
  - **Moving around**: **L/R** switch tabs, left/right move along the shelf, and down
    goes to the places row (up comes back).
  - **The first tab**: Home opens on the first tab that has something in it.
  - **Long shelves**: a shelf with more games than fit ends in a **See all** tile that
    opens the whole list.
  - **Short Playing shelf**: when only a few games are marked Playing, the shelf goes on
    into your backlog after a thin divider ("3 playing, then your backlog").
  - **Empty tabs**: a tab with nothing in it says why and what to do (for example,
    mark a game Now Playing in RomM). A tab that failed to load says so; it is asked
    again when you come back to Home.
  - **On a game**, the spotlight shows its screenshot (or its cover) and its
    platform, year and developer. Under those come your newest RomM note (or why RomM
    recommends it) and its description, cut only after a whole sentence. Last come
    your status, its genres, how many play, your RetroAchievements and how far you've
    got, then what **A** does and where the game stands, led by the A button: "Play now
    · On this box, in roms/nes" (and when it was last played here), "Open to download ·
    512 KB", or "Open · Downloading 31%" (with a bar). Its
    other screenshots sit at the corner, and a tap shows one.
  - **On a place**, the spotlight shows what's behind it.
  - **On a collection**, it shows the collection's description and how much of it
    is here ("4 of 12 on this box, the rest is 4.1 GB, it fits").
  - **A** plays a game that's on the box and opens [the page](#the-game-page) of one
    that isn't (left/right there step along the shelf). On a collection, a See all
    tile or a place, A opens it.
  - **X** on a game opens its Actions, including more like this and the whole shelf
    as a list. New in RomM is the full **Recently added** list, Playing opens
    [Now Playing](#your-romm-lists) and Backlog opens [Backlog](#backlog).
  - **The Collections tab** shows three collections and a card that opens all of
    them. By default the ones you opened lately on this box come first (your RomM
    favourites until you've opened some); with
    [Home collections](settings.md) set to Favourites first, your RomM favourites
    come first instead.
  - **Offline**: when RomM can't be reached, Home says so and the places still
    work.
  - **Touch**: a tap on a tab shows it, a tap on a cover focuses it and a second tap
    acts on it, and a tap on a place opens it.
- **Recommended for you** (RomM 5.4 and newer): games RomM picks from what
  you play, ranked from its similarity graph and your play history. Its
  list says why for each game ("Because you played …", a series, genre or
  decade, "Highly rated"). Until you've played a few, RomM suggests the
  library's best-rated games. When RomM has nothing to suggest yet (or is
  older than 5.4), the For you tab says so.

  ![Recommended for you on the home screen](../screenshots/recommended.png)

- **Search** (on the home screen) looks through every platform. What you
  type is the page's title, with what is searched under it; the on-screen
  keyboard is below (or just type on a keyboard), and the top matches show
  beside it as you type: each with its cover, platform and size, and a tick
  when it's on this box. When nothing matches, it says what it looked for
  and what to try. Move right past the keyboard to open a match straight
  away with the pad or arrow keys, or press Start for the full list of
  results ([Controls](controls.md#on-each-screen)). **Y** in a game list
  searches just that list's platform or collection.
- In a list in name order, **L2/R2** jump letter by letter, and left/right
  page through a long list; in a list of games **L/R** switch its tabs
  ([Controls](controls.md#lists)).

### A list of games

A platform's games, an opened collection, search results, Backlog and your
other RomM lists all look the same:

- Across the top, the focused game: its name, platform, year and maker, its
  description, and where it stands ("On this box, in roms/nes", "Not on this
  box: 32 KB to download, 599.8 GB free", or the download's progress), over its
  screenshot. A note of yours in RomM, RomM's reason for recommending it, or
  another version of it already on the box shows beside a thin rule.
- Under it, the tabs **All**, **On this box** and **Not here** (**L/R**, or
  tap one), and at the right how many of the list are on this box ("26 of
  1,240 on this box") with a thin meter, then **Search** (**Y**: this
  platform, this collection, or this list).
- Then the games, one entry a game ([below](#one-entry-per-game)), in one of
  three looks: **List** (six rows: a small cover,
  the name, its region, or its platform in a list from many, and its size),
  **Compact** (the same rows, twelve at a time, under a short strip with just
  the focused game's name and where it stands) or **Covers** (ten across, two
  rows). Step through them with **X Actions › View**, or choose in Settings ›
  **Game lists look**; List is the default, since names, regions and sizes are
  what you go through a long list by. Every game has a mark that differs by
  its shape: a tick on a game that's here, an empty ring on one that isn't, a
  bar on one downloading, a red triangle on a failed download.
- Down the right, the letters (when the list is in name order): **L2/R2**
  jumps to the next or previous one, or tap a letter.
- **A** plays a game that's on this box and opens the page of one that
  isn't. **X Actions** opens in three tabs (**L/R** steps through them): **This
  game** has the game's own rows (Download, or Play now, Download again and
  Delete for one on the box, its page, More like this, other versions),
  **This list** the whole list's, and **View** the look, sort and filters.

On this box and Not here in a platform's list (or any list RomM pages): RomM
can't filter by what's on your box, so the app lists the whole list from
RomM in the background once, keeping only the games this box has (by the
same rule as the ticks), and counts those. When no folder of the list's
systems holds a game, it doesn't need to ask. Not here is RomM's list with
those left out, read as you scroll (no letter jumps there).

### Game night

![Game night: a random game, shown big](../screenshots/game-night.png)

Can't decide? Game night rolls a random game and shows it big across the top:
a screenshot, name, platform, year, genre, how many can play, its description
and whether it's on the box. **A** (or a tap on the picture) opens its page,
where A plays or downloads it; **Y** rolls another, **B** goes
back. The rolls you pass on stay on the shelf under it, left of the newest
(the last four, until you leave): **left/right** brings one back.

Above the shelf: who's playing tonight, as tabs (**Anyone, 2, 3 or 4
players**, changed with **L/R** or a tap), and at their right **Only what's on
this box**, a switch (also in **X Actions**). Both roll again when they change
and stay set until you exit. Only what's on this box counts every game its list
ticks as on the box, the ones you copied over yourself (named as in RomM) too.
Beside the shelf, a line says what it's rolling from ("Rolling from 1,234
games in PlayStation, for 2+ players").

Where to find it:

- **Home: Y.** From your whole library.
- **Platforms: X › Game night** on a platform: from that platform.
- **Collections: X › Game night** on a collection.
- **A game list: X › Game night.** From the list as it's filtered right now
  (region, hidden prototypes...); Game night's own players and on-the-box
  choices replace the list's.

Only games with a Batocera system come up. RomM 5.4 picks the game itself;
with an older RomM the app picks from the list's pages.

### Backlog

**Collections › RomM's lists › Backlog** lists the games you marked
Backlogged in RomM, in RomM's order, as [a list of games](#a-list-of-games):
**Waits for space** in amber on those that won't fit yet. **X Actions ›
Download my backlog** says the total, how many aren't here yet and what
waits for space (against the space left once the queue has landed, keeping
Settings' keep-free space). Everything is queued in that order, however
many there are; the ones that don't fit wait for room. **X Actions** also
has Free up space and Reload from RomM. **Y** finds a game in the list by
its name.

### Your RomM lists

Beside Backlog, **Your lists** has **Now Playing** (the games
you marked Now Playing in RomM, last played first) and **Your status**,
which offers RomM's statuses: Incomplete, Finished, Completed 100%, Retired
and Never Playing. Each opens a list that works like Backlog: the same rows,
**Download all** under **X Actions** with what waits for room, Free
up space, and **A** for a game's page (Play now when it's on this box). A status you gave
no game says so ("No games marked Retired"); a list RomM couldn't send says
why, and opening it again tries once more.

## Collections

![Collections: the spotlight over the tabs and cards](../screenshots/collections.png)

Your RomM collections under a spotlight for the focused one: its name, its kind
("Series, 64 games, 12 platforms"), its description from RomM, a Favourite chip, and how
many of its games are on this box with the size of the rest and whether it fits ("5 of 83
on this box, the rest is 27.1 GB, it fits"; the size and platforms appear a moment after a
collection gets the focus, once its games have been read).

- **Tabs** (**L/R**): **All** (every collection once), **Kept** (see below), **Top
  lists**, **Themes**, **Series**, any kind of your own, **Your collections** (the ones
  without a kind) and **Smart** (RomM's smart collections), each with its count. With
  more kinds than fit, the ones after Series share an **Others** tab. In every tab your
  RomM favourites come first, then A to Z (Top lists by their number).
- **Looks**: **Cards** (a mosaic beside the whole name, six to a screen at the Default text size), **Covers**
  (three covers each, ten to a screen) or **List** (a row each, with a bar for how much is
  here). Change it in **X Actions › View** on this screen, or in
  Settings (Appearance) as **Collections look**. Every look says how much is
  on this box ("4 of 12 here", green with a tick when all of it is). A game counts when its
  list would tick it ✓: one the app downloaded, or one copied over by hand under RomM's file
  name ([How the counts are kept](#how-the-counts-are-kept)).
- **L2/R2** jump to the previous or next letter, shown on the rail at the right (a star
  for the favourites before A).
- **A** opens the collection as [a list of games](#a-list-of-games), its
  name the last step at the top: **All / On this box / Not here** (**L/R**,
  a tap, or **X** › Show), "3 of 68 on this box" at the right, and **Y**
  searches in it. **X Actions › Download the rest** comes first.
- **Y** searches the focused collection's games.
- **X Actions**: Open, [Compare with RomM](#compare-with-romm), Game night
  from this collection, **Download the rest** (how many and how big,
  skipping what's here already), **Keep on this box** (see
  [Keeping a collection on this box](#keeping-a-collection-on-this-box)) and **View**.
- **RomM's lists**, the last tab (**R** to it like any tab), holds RomM's own groupings,
  **Genre**, **Franchise**, **Series**, **Company** and **Game mode**, and your RomM lists,
  **Backlog**, **Now Playing** and **Your status**. A grouping opens **Browse by RomM**, the
  groupings in the same layout, a tab each, then **Your lists**. Each group opens like any collection; a grouping RomM has
  nothing under says so, and one RomM couldn't send says why.

### Keeping a collection on this box

![Collections: the Kept tab](../screenshots/collections-kept.png)

**X** › **Keep on this box** on a collection makes the box follow it: a game
you add to that collection in RomM is downloaded here by itself. It works for
your collections and RomM's smart collections (a smart collection of, say,
your backlog fills the box as the list changes), not for RomM's own
groupings on the RomM's lists tab.

- Turning it on offers the games that aren't here yet, as **Download the
  rest** does. Say no and only games added from now on are fetched.
- The box looks at RomM shortly after the app connects and every 15 minutes
  while RomM-o-Cera is open. What it finds is queued like any download:
  download hours, the space kept free, compression and the rest all apply,
  and a message says how many games were queued.
- With the app closed it looks every 15 minutes too, when **Receive games
  with the app closed** is on (see [Connecting](connecting.md)): the same
  helper that takes the games sent from RomM starts the download. Nothing
  is looked for while a game is being played, and the app's log says what
  was queued. A collection RomM no longer has is said the next time the app
  is open.
- A game is fetched once, when it first appears in the collection. Delete it
  on the box, or cancel its download, and it stays away.
- Nothing is ever deleted by itself: a game taken out of the collection in
  RomM stays on the box. The collection then says how many that left it are
  still here, and **X** › **Delete … games that left it** removes them after
  you confirm, naming each one; saves stay. Leave it alone and they stay.
  It offers only games RomM-o-Cera downloaded that RomM still has, never one
  another kept collection holds, nor a file that is also a game still kept
  (the same game under two platforms in RomM). A game deleted this way and put
  back in the collection later downloads again.
- Kept collections carry a small arrow mark on their mosaic and are gathered
  on a **Kept** tab after All (they stay on their own tab too). **X** › **Stop keeping it on this box** ends it; the games stay.
- A kept collection deleted in RomM stops being kept, and the app says so.

### Naming collections for the tabs

The tab a collection lands on comes from its name in RomM. A name of the
form `Kind: Name` puts it on the tab for that kind, and the collection shows
just the name after the colon:

| Name in RomM | Tab | Shown as |
|---|---|---|
| `Top 10: Platformers`, `Top 100: PlayStation` | Top lists (sorted by the number, then the name) | the whole name, the number matters |
| `Theme: Hidden Gems` | Themes | Hidden Gems |
| `Series: Dolor` | Series | Dolor |
| `Picks: Rainy Day`, `Picks: Sunday`, `Picks: Late` | Picks, a tab of its own | Rainy Day, Sunday, Late |
| `Weekend Favourites` | Your collections | Weekend Favourites |
| `Lorem: Best Of` (only one with that prefix) | Your collections | Lorem: Best Of |

The rules:

- `Top N` (any number, `Top10` and `Top 10` alike), `Theme` and `Series`
  always count as kinds. Any other prefix becomes a kind of its own once
  **three or more** collections share it; those tabs come after Series,
  A–Z, named after the prefix as you first spelled it. With fewer, the colon
  is just part of the name and the collection stays in Your collections.
- Case and spaces around the colon don't matter: `theme : Cosy Nights`,
  `THEME:Cosy Nights` and `Theme: Cosy Nights` all land on Themes, as
  "Cosy Nights".
- Within a tab, your favourites come first, then the rest by name (Top lists by
  their number first). An empty collection shows nowhere.
- Smart collections (RomM 5 and newer) go on the Smart tab as named;
  RomM's virtual collections are on the last tab, RomM's lists.


### How the counts are kept

"26 of 1,240 here" on a platform and "4 of 12 here" on a collection (in Collections and on
Home's Collections tab) come from one index the app keeps of which RomM games are on this box.
The count beside a list's tabs does too, until the list has counted its own games.

- It is worked out in the background, starting a few seconds after the app connects: one
  platform at a time, one request at a time, and only for a platform whose folder holds a game.
  Covers the screen is waiting for go first.
- It is saved in the app's data folder (`on-this-box.json`, per RomM server), so the counts are
  on screen as soon as the app connects the next time. A platform is asked about again only
  when something changed: a game file appeared in or left its folder, a download landed while
  the app was closed, RomM's count or size for the platform changed, or a week went by.
- A download that finishes or a game you delete in the app changes the counts at once.
- Until a platform has been looked at (the very first start, or RomM didn't answer), its card
  shows only how many games RomM has, and a collection counts the games the app itself
  installed there. A count is never shown as 0 because RomM couldn't be asked.
- A collection that keeps the focus a moment still has its own games listed, for the size of
  the rest.

## The game page

**A** on a game anywhere (a list, a Home shelf, Game night, Backlog, Games
from RomM) opens its page (on Home, A on a game that's already on the box plays it).
The top is the same hero as Home's: a screenshot fills the right of the screen,
and at the left are the title, the platform, year and developer, the
description, your status (Playing, On your backlog, Finished…), genres, how many
play, how far you've got, your rating in stars, and one line saying where the
game stands. Anything RomM doesn't have is left out.

A number in a small box after a game's name is **RomM's rating** of it, out of
100: the average of the scores your RomM scraped for it (IGDB, MobyGames,
ScreenScraper, LaunchBox, a gamelist.xml), the number RomM itself sorts by.
It's by the name wherever a game has the focus (Home, a list in any look, Game
night, the game's page), and the List and Compact looks show it on every row,
before the mark. The page's **About** tab has a **Rating** row with each
source's own score, brought to the same scale, in the order of metadata
sources set in your RomM (the one it prefers first): "IGDB 85 · ScreenScraper
80". A game nobody scored shows nothing. It is not your own rating (the stars).
Settings › Appearance › **Game ratings** turns it off.

The state line starts with what **A** does, the A button and its word, then the
facts behind it (the hint bar names it too); there is no button for it on the page:

| The state line says | A |
|---|---|
| (A) Download · 512 KB, fits (599.8 GB free) (or "…, becomes CHD" for a game converted after the download, or "…, more than the 2.0 GB free here") | **Download** (A again in the prompt downloads it) |
| (A) Pause · In the download queue, 2 ahead of it (or why it waits: on hold, the download hours, space, a retry) | **Pause** |
| (A) Pause · downloading 42%, 1 min left, with its bar | **Pause** |
| (A) Pause · Unpacking, or Checking the file… | **Pause** |
| (A) Resume · Paused at 42% | **Resume** |
| (A) Retry download · Download failed: and RomM's reason | **Retry download** |
| (A) Play now · on this box, in roms/nes, played 3 days ago (and "compressing to CHD…" while that runs) | **Play now** |
| No Batocera system for this platform | nothing |

Under it, tabs (**LB/RB**, or tap one), each shown only when there's
something in it:

- **About**: the facts: size (with what it takes unpacked: exact when RomM
  lists the archive's contents, "~" when estimated) and format (for a disc
  game, its discs and what it becomes here: "2 discs, CUE/BIN (becomes CHD)"),
  or for a game on the box its copy beside RomM's ("On this box: CHD · 257.0
  MB", "In RomM: ZIP · 300.0 MB"); region, release year, genre, players,
  developer, manual, the folder it goes to, update and DLC, soundtrack, and
  its other versions. A QR code at the right opens the
  game's page in RomM on your phone. When the description is too long for the
  top (or the text size is Large or Extra large), the rest of it starts the
  About tab, and **up/down** scroll it.
- **Screenshots**: up to five; the one shown fills the right of the screen.
  **Y** shows the next one, or tap one; tap the one shown again to see them
  full screen.
- **Achievements** (when your RomM profile has a RetroAchievements account
  linked): how many you've earned and your points, your newest three, and the
  way to the whole list (**Y**, or tap it). The list shows the selected one in
  full at the top, its description and when you earned it, with tabs for All,
  Earned and To earn.
- **Notes**: your newest note on the game in RomM.

The other buttons:

- **X** opens the game's Actions: More like this, **View screenshots** (when
  it has any), Game night (from the list it came from), **Read walkthrough** (when RomM has a
  text guide for it: see [Walkthroughs](#walkthroughs)), **Patches** (for a game on the box that
  RomM keeps patches for: see [Patches](#patches)), **Achievements**, **Play soundtrack** and
  **Add soundtrack to menu music** (when RomM has its soundtrack: see
  [Music](music.md#from-a-games-page)), and for a game on the box Delete and
  Download again (for one put here another way,
  [Replace with RomM's copy](on-this-box.md#replace-with-romms-copy): one that's the same is just
  taken in, with no download and nothing to confirm; else, and for Delete, the confirm says it wasn't
  downloaded by RomM-o-Cera and lists the files that go or get replaced). A
  Switch, Xbox 360, PS3, 3DS or Wii U game on the box whose update and DLC RomM has (or a PS4
  `.zar` game whose DLC it has) also gets **Get its update and DLC** and, once
  they're here, **Remove its update and DLC** (see
  [Switch updates and DLC](#switch-updates-and-dlc),
  [Xbox 360 games](#xbox-360-games),
  [PS3 games](ps3.md#game-folders-psn-games-updates-and-dlc),
  [3DS games](#3ds-games) and [Wii U games](wiiu.md#from-your-romm); for a PS4 game,
  **Get its DLC** and **Remove its DLC**).
- **Y** opens the game's other versions, when RomM has any (see below), on
  About and Notes.
- **Left/right** go to the previous or next game of the list; **B** goes back.

While picking several games, A still picks.

### Walkthroughs

RomM 5.5 can keep walkthroughs with a game: a text guide it fetched from
GameFAQs, or a file you uploaded. When a game has one that is text (`.txt`
or `.md`), its Actions get **Read walkthrough**, which opens it in the app.
Of several, you pick one by name. A PDF or a picture isn't offered: read
those in RomM.

The guide is shown as it was written, in a fixed-width font sized so its 80
columns fit the screen, because guides draw their tables and maps with
characters. A longer line is folded at a space. You move through it
yourself:

- **Up/down** scroll three lines; **left/right** turn a page; **LB/RB** move
  ten pages. Held, each repeats. A tap on the left or right third of the
  text turns a page.
- The page you're on and how many there are is beside the guide's name.
- **B** goes back to the game. The place you left a guide at is remembered
  (for the last 100 guides), so opening it again carries on there, also
  when you went Home or quit the app with the guide open.

Nothing is saved to the box: the text is fetched from RomM each time, so it
needs RomM to be reachable. Guides larger than 4 MB aren't offered.

### Patches

RomM 5.5 can keep patch files with a game: a bug fix, a rom hack or a
translation as an `.ips`, `.bps` or `.ups` file, in a `patch/` folder inside
the game's folder (or among its `hack/` and `translation/` files). A game on
this box that RomM keeps such patches for gets **Patches** in its Actions. It
lists them by name; choose one and, after a question, the game is played with
it from then on. The game's own file is never changed: the app puts the small
patch file beside it, under the game's name, and RetroArch applies it each
time the game starts. So a hack or a translation costs a few kilobytes, not a
second copy of the game.

- One patch a game. Choosing another replaces the one that's on; **Play
  without a patch** in the same menu takes it off again, and the game plays as
  it is in RomM. RomM keeps the patches either way.
- While a patch is on, **Patch** among About's facts names it, and Actions
  says "On: (its name)".
- **Saves.** The patched game uses the same save and save states as the game
  without the patch, and a save from one may not work in the other. The app
  never touches saves, so the question says so before a patch goes on, and
  again before it comes off when the game has a save on this box. Copy the
  save somewhere first if it matters.
- Only for NES, SNES, Game Boy, Game Boy Color, Game Boy Advance, Mega Drive
  and Master System games that the app downloaded, as one cart file or a
  `.zip` or `.7z` of it, and only while the box plays the system with
  Batocera's default RetroArch core (FCEUmm, Snes9x, Gambatte, mGBA, Genesis
  Plus GX). Those are the ones it was checked with. With another emulator or
  core set in EmulationStation for the system, a folder or the game, Patches
  isn't offered.
- What RomM sends is checked before it's put beside the game: against the
  MD5 RomM lists for the file, its size, and the format's first bytes. A patch
  RomM lists no MD5 for isn't fetched or put on: choosing it says so (RomM's
  hash calculation may be turned off; with it on, rescan the game in RomM so
  the patch has one).
- The patch file is the app's own: deleting the game from the box deletes it
  too (from its page, from Free up space, or when a copy downloaded again
  under another file name replaces it), and EmulationStation never lists it.
  A patch you put beside the game
  yourself is never replaced or removed: while one is there, the app puts none
  and says so. Like a save, the patch is written whole somewhere else first
  (in the app's own data; when the games are on another drive, as a hidden
  `.romm-patch-….tmp` beside the game, for a moment) and gets the game's name
  in one step; a drive that has no such step gets no patch. Of such hidden
  files the app only ever removes the one it noted as its own, by more than
  its name. Before the app removes or replaces a patch of its own it moves the
  file out from under its name and checks it there, so a file another program
  puts under that name at that very moment is never deleted or written over:
  it gets its name back. Choosing another patch that then can't be put on (the drive is
  full, say) leaves the one that was on.
- With an `.ips` and a `.bps` beside the same game, RetroArch applies only
  the `.ips`. That is why the app keeps to one patch file a game.
- Putting a patch on needs RomM to be reachable (the file is fetched then),
  and no game running. A patch larger than 32 MB, or in another format
  (`.xdelta`, `.ppf`), isn't offered: apply those in RomM with its patcher.
- A patch file that lies right beside the game in RomM (same folder, not in
  `patch/`) has always come down with the game; it isn't listed here. A game
  that came with one named after it is played with it: **Patch** in About
  shows its file name, and Patches offers no other, since RetroArch would
  apply only one of the two.

### Screenshots full screen

**View screenshots** in a game's Actions (or a second tap on the screenshot
shown on its Screenshots tab) shows its screenshots one at a time over the
whole screen, from the one on the page: the whole picture on black, never
cropped or stretched. A small screenshot (an 8- or 16-bit game's) is blown up
by whole pixels, so it stays sharp. **Left/right** (the d-pad or the stick)
go to the previous or next one, round; **B** goes back to the page, which
then shows the one you were on. A small strip at the foot says the buttons and
which one this is ("2 of 3"); it fades away after a few seconds so the picture
is clean, and any button brings it back (**A** hides it at once). On a touch
screen, tap the left or right of the screen to step, and the middle to show or
hide the strip.

### One entry per game

RomM often holds a game several times: a USA, a Europe and a Japan copy, a
revision, a beta, a rom hack. A platform's list, the whole Recently added list
and search results show such a game once, and the count, the letters and "Download every game in this list"
go by those entries. It's on unless you turn it off in Settings › Appearance ›
**One entry per game**; off, every file is a row, as before.

- **What counts as one game** is RomM's own grouping: the files of a platform
  it matched to the same game (the ones a game's page lists as its other
  versions). The app never groups by comparing names, so two files RomM hasn't
  matched to one game stay two rows. RomM groups everything it files under
  the game, not only regions: a revision, a prototype, a hack matched to the
  original, and the discs of a set are under the one entry too.
- **Which copy you see:** the one that's on this box when one is (so the tick
  and **A** go by what you have). Otherwise RomM's pick: the version you made
  the main one in RomM, then a full release before a prototype, beta or demo,
  then RomM's region order (USA, World, Europe, Japan unless its
  `config.yml` says otherwise under `scan.priority.region`), then the file
  name. RomM 5.5 picks this way; an older RomM groups too but may pick another
  copy.
- **The mark:** an entry that stands for more says how many, "+2" after its
  region in the List and Compact looks (alone when every row is the same
  region, where the region itself is left out) and on the cover's corner in
  Covers.
  **X Actions › Other versions** lists them, and so does **Y** on the game's
  page, with which of them are on this box.
- **Filters come first.** With the region filter on Japan, a game's Japan copy
  is its entry; a search, Only checksum-verified dumps and the rest work the
  same way. The copy on this box stands for its entry only when the filters
  keep it too: with Japan chosen and only the Europe copy here, the entry is
  still the Japan one, and in a search (its results and the Top matches
  beside the keyboard) the copy here stands for a result only when the words
  typed are in its own name or file name. With Only checksum-verified dumps on, the entries are
  RomM's picks (only RomM knows which copies are verified).
- **An open list follows the box.** Download another version from a game's
  page, or delete the one you had, and its entry is the right copy when you
  come back, without the list loading again.
- **On this box** lists the files this box holds, every copy. **Not here**
  leaves out a game any copy of which is here. The "on this box" count at the
  top is in entries like the list: three copies of one game here count once.
- **Disc sets:** a set is one entry, shown by one of its discs. With some of
  its discs here and some not, "Download every game in this list" on a
  platform's whole list fetches the missing discs.
- **Collections** and fixed lists (More like this, Recommended for you) list
  exactly the copies in them, and so do Home's shelves, Backlog and your other
  RomM lists. Compare with RomM, Check games and a download of whole platforms
  from the Platforms screen go by every file RomM has.

### Other versions of a game

When RomM has other versions of a game (rom hacks, translations, revisions, other
regions), its page's About tab names them: "Versions: French v1.2, Hard
Mode v2.0". **Y** lists them over the page, with what each is, its size and whether it's
on this box. **A** on one shows it on the same page, and Y there leads back. In
a list, the top of the screen says when another version of the selected game
is already on this box ("Already here").

- Versions kept in the game's own folder in RomM, under `hack/` or `translation/`,
  count too: each downloads as a game of its own, next to the original. The app
  learns of those once it has read the game's details, a moment after you select it.
  The size shown for the original is then its own, without them.
- A patch file alone (`.ips`, `.bps`...) in those folders isn't a version of its own: it
  is offered under [Patches](#patches) for the game on the box, where RetroArch can apply
  it. Otherwise apply it in RomM first, with its patcher, and keep the patched game.
- A disc game that is one zip in a folder of its own (`Game/Game.zip`) is unpacked
  like any other zipped disc game. A folder with several zips is kept as it is.
- Versions with the same title say which one they are, like "Title (English v1.0)",
  here and in EmulationStation. A game downloaded before that keeps its old name in
  EmulationStation until you download it again.

## The Actions menu (X)

Press **X** in a game list for its Actions menu. Filters change the list in place
and the menu stays open; the actions close it.

- **More like this**: games similar to the selected one.
- **Other versions**: rom hacks, translations, revisions and other regions of the
  selected game, when RomM has any (see [Other versions](#other-versions-of-a-game)).
- **Game night**: roll a game from the list (see [Game night](#game-night)).
- **View**: List, Compact or Covers (Settings › Game lists look keeps the same).
- **Show**: All, On this box or Not here (the tabs, **L/R**).
- **Filters**: pick a region (USA + World,
  Europe + World, Japan), hide prototypes/demos/hacks, show only
  checksum-verified dumps.
- **Sort by** and **Order**: put the list in another order, by any field RomM
  sorts by (see [Sorting a list](#sorting-a-list)).
- **Players** (the party filter): only games for 2+, 3+ or 4+ players, going
  by the player counts in RomM's game info (games without one are left out).
  The tab row says it while it's on ("2+ players"), next to the region. Like the other filters it applies to that list until you
  leave it.
- **Pick several games**: **A** then picks games, and **Download … picked**
  in this menu downloads them together (see
  [Controls](controls.md#picking-several)).
- **Download every game in this list**, however many (see
  [Downloading many games](#downloading-many-games)).
- **Compare with RomM** (a platform's or a collection's list): see
  [Compare with RomM](#compare-with-romm).
- **Fill in game info** for this system's games already on the box (see
  [On this box](on-this-box.md#fill-in-game-info)).
- **Get BIOS for** the platform, when the box is missing BIOS files that
  your RomM has (checksum-verified; all systems: [On this box](on-this-box.md#bios-files)).
- **Install PS4 system modules** in the PS4 list, when your RomM has them (see
  [PS4 system modules](on-this-box.md#ps4-system-modules)).

**Download a whole collection** straight from Collections: X on a collection,
then Download the rest. Inside a collection the same entry is in its Actions menu.

### Sorting a list

**X › View › Sort by** opens the fields, and **Order** under it turns the one
in use around (A to Z or Z to A, newest or oldest first...). It works in every
list of games: a platform's, Recently added, search results, a collection,
More like this, Recommended for you, and your Backlog, Now Playing and status
lists.

| Sort by | Goes by |
|---|---|
| Name | the title, without "The" and the like, as RomM files it |
| Platform | RomM's own order of its platforms (in lists of more than one) |
| Release date | when the game came out |
| Rating | RomM's average rating (not offered with Settings › Game ratings off) |
| Time to beat | the main story's length, from HowLongToBeat, when RomM has it |
| Last played | when you last played it, as RomM knows it |
| Size | the size of the game's files in RomM |
| Added to RomM, Updated in RomM | when RomM first had it, or last changed its record |
| File name | the file's name in RomM |

Games RomM has no value for go last, whichever way the list runs. In the List
and Compact looks the rows show what you sorted by (the year, the date, the
time to beat). Search results start at **Best match**, and lists such as More
like this at **As listed**: pick those to go back. The letter jump (**L2/R2**)
works by Name and File name, both ways. Downloading a whole list queues it in
the order shown.

The order applies to that list until you leave it, as the filters do.

### Downloading many games

![Five platforms picked on Platforms, each card with its size](../screenshots/platforms-picking.png)

A whole list, a collection, your backlog or whole platforms download in one
go, however many games that is. When the games aren't listed yet, RomM-o-Cera
lists them first, with how far it has got (**B** stops it, and nothing is
queued). Games already on this box are left out.

Then one dialog says what it takes: how many games, the download size, the
room they need while disc games unpack (when that's more), and what's free
afterwards or how much room is short. A bar shows the space on this box: the
queue already waiting, these games, and the keep-free space (Settings). It
counts space as Activity does, so the two never disagree.

![Download 5 platforms? A line per platform, the space bar, Download](../screenshots/bulk-download.png)

- **It fits:** Download.
- **Whole platforms** (a platform's list with no filters on, or platforms
  picked on Platforms) download only when every game fits. When they don't,
  the dialog offers **Free up space**: the games on this box, least played and
  biggest first, with enough already picked to make the room. Back from there,
  the dialog counts again.

  ![A whole platform 193 GB short of room: Free up space or Back](../screenshots/bulk-no-room.png)

- **Any other list** that doesn't fit offers the ones that fit, all of them
  (the rest wait for room), or Free up space.

**Several platforms at once:** on Platforms, **X › Pick several platforms**.
Each card then shows RomM's size for the platform (RomM 5.4 and later), **A**
picks, **Y** picks all, and **X** downloads the selected platforms, one after
another, with a line per platform in the dialog. **B** stops picking.
Multi-disc games are kept together, and discs already here join their set.

### Compare with RomM

**Compare with RomM** (X in a platform's or a collection's game list, or X on
a collection) lists the games of that platform or collection that are on the
box, each against RomM's copy. It works per platform or collection on
purpose: on a big library one list of everything would be too long to use.
The tabs on top (**Y** steps along them, or tap one) filter by state, each
with its count; on the All tab each row names its state, and on the others
the tab says it:

- **Matches RomM**: the same file RomM has, or *Matches RomM (compressed)*:
  RomM's game, compressed here by the app (a .chd from RomM's .zip). Nothing
  to do. A compressed copy the app didn't make matches by its name only:
  Compare can't tell what's in it (Check games' Full check catches a damaged
  one). A file you renamed by hand still matches when it's the same size as
  one of RomM's games and RomM's checksum agrees; the panel says it's under
  another name, and the file keeps yours.
- **Newer in RomM**: the app downloaded this game and RomM's file has changed
  since. **A** (*Get the newer one*) downloads it again through the usual
  download dialog and replaces the copy here; saves are kept. On a disc of a
  set it replaces only that disc's own files and keeps the set's playlist. A
  game whose files are all shared with another RomM entry can't be replaced
  from here: its files here are shared with another game, so there's nothing
  of its own to replace.
- **Differs from RomM's**: a file in RomM's format at another size than
  RomM's: one the app downloaded that was cut short or changed since, or one
  with RomM's name that the app didn't install (copied over by hand, say); or
  a CHD under RomM's game's name that isn't a whole one (cut short, or not a
  CHD at all).
  Compare goes by the file as it is now, so a damaged download never shows
  as a match. **A** (*Get RomM's copy*) downloads RomM's one; for a copy the app
  didn't download, the confirm says so and lists the files RomM's copy
  replaces.
- **Not in RomM** (platforms only): a game put on the box another way. It
  still plays.

The panel shows both copies (format, size, folder, when it came here and when
RomM last changed it) and says in one sentence what it means. RomM's list is
read in the background; **B** stops it. **Compare again** is in the X menu.

## Downloading

- The download prompt says what you're getting: the download size, the size
  once unpacked ("about" when it's an estimate, "up to" for a Wii U zip whose
  contents aren't known yet), whether it'll be compressed in the background, and the free
  space left afterwards.
- **Multi-disc games** download as a set: one entry in EmulationStation (an
  `.m3u` playlist, the single discs hidden), and discs you already have are
  reused. "Only disc N" is there too. Discs are one set when their names match
  apart from the disc number and whatever each disc is itself called:
  `(Disc 1) (Spring)` and `(Disc 2) (Summer)` are one game, the playlist named
  for the game. A tag that tells releases apart (`(Rev 1)`, `(v1.1)`, `(Demo)`,
  `(Prototype)`, a region or languages) keeps sets separate, except that a
  disc RomM has in one revision only is shared: `(Disc 1) (Rev 1)` plays with
  the one `(Disc 2)`. Two editions of a game in RomM (a plain one beside
  `(Disc 1) (Limited Edition)`, `(Disc 2) (Limited Edition)`) are a set each,
  also when compressing a folder that holds both, as files or as disc folders.
  The sides of a disk or tape count as discs when the name has only the side:
  `Game (Side A)` and `Game (Side B)` are one playlist, A first. A disk number
  with a side (`(Disk 1) (Side A)`, `(Disk 1 Side B)`) isn't told apart by side
  yet: the second side of a disk isn't in the playlist (and `(Disk 1 Side A)`,
  with the side inside the brackets, isn't a disc tag at all, so each side
  downloads as a game of its own). Only systems whose EmulationStation list
  takes `.m3u` get a playlist (Amiga, C64, MSX, Atari ST and 8-bit, Amstrad CPC,
  PC-88/98, X68000, FM Towns, DOS...); on the others the discs stay separate.
- **Games RomM keeps as a folder** (a DOS, Windows, ScummVM, EasyRPG or PS3
  game) are named so EmulationStation lists them: `Game.pc` for DOS and Windows,
  `Game.scummvm`, `Game.easyrpg` (EasyRPG only for a folder that holds
  `RPG_RT.ldb`), `Game.ps3` (PS3 only for a disc's folder, one that holds
  `PS3_GAME/USRDIR/EBOOT.BIN`; see [PS3 games](ps3.md#game-folders-psn-games-updates-and-dlc)). The rename is of the folder the download made, and only when
  every file in it is one the download wrote; with your own files in it, or the
  new name taken, it stays as it is and the finished download says so. The game
  is found, checked and deleted under the new name; folders downloaded before
  this keep their names (rename them by hand to list them). What the app can't
  know is the program to start: a DOS folder without a `dosbox.bat` (or
  `dosbox.cfg`) opens at a DOS prompt in its folder, and a Windows `.pc` folder
  without an `autorun.cmd` (`CMD=program.exe`) opens Wine's file browser; the
  download says so, and the file is yours to add. ScummVM and EasyRPG find the
  game by themselves. A DOS game that is one `.zip` stays a `.zip` (DOSBox Pure
  plays it). Windows games that are a `.zip` or `.7z` are unpacked into a folder
  (then named as above); a lone `.exe` is listed as it is, and a `.iso` or
  installer is not played from the `windows` system (Batocera keeps those in
  `windows_installers`).
- **Switch, Xbox 360 and PS3 games with an update or DLC in RomM** offer **Download
  with its update and DLC** or **Only the game** (see
  [Switch updates and DLC](#switch-updates-and-dlc),
  [Xbox 360 games](#xbox-360-games) and, for PS3 on Batocera 44,
  [PS3 games](ps3.md#game-folders-psn-games-updates-and-dlc)). So do 3DS games
  ([3DS games](#3ds-games)) and Wii U games, whose update and DLC are installed
  for Cemu ([Wii U games](wiiu.md#from-your-romm)).
- Downloads are **resumable**, **checked against RomM's checksums** (zips
  member by member) and retried on network errors. When RomM (or the proxy
  in front of it) says it's busy, the app sends it fewer requests at once
  and tries again after the wait it asks for, for covers, lists and
  downloads alike. A cover that didn't come is asked for again a little
  later, so a hiccup doesn't leave "no cover" for the rest of the session. One that grows past the
  file's size RomM gave stops at once ("The server sent more than the file's
  size"), so a broken server can't fill the drive.
- They **keep going after you exit** and while you play (optionally
  speed-capped while a game runs), with a popup in EmulationStation when
  they're done. That background work (downloads, unpacking, compressing, and
  handing game info to EmulationStation) runs at low priority, so
  EmulationStation's menus and your games come first. If they're stuck on something only you can fix (the drive
  is full, or RomM no longer accepts the box's token), EmulationStation
  shows a message box once you're back in its menus.
- Closing the app, or updating it, stops an unpack in progress: it's picked up
  again later and nothing half-unpacked is left behind. Only putting a game in
  place is waited for: usually a few seconds, at most about half a minute.
- **Download while extracting** (Settings, on by default): the next game
  downloads while the last one unpacks. Turn it off for slow storage (SD
  cards, USB sticks).
- Cartridge zips stay zipped when the system's emulator reads them (the one
  chosen in Batocera for that system, else its default: N64's default,
  mupen64plus, can't, so N64 games are unzipped); disc archives are
  extracted, and disc games can be compressed in the background (see
  [Disc compression](disc-compression.md)).
- `.zip`, `.7z` and `.rar` (RAR4 and RAR5) are unpacked; `.7z` and `.rar`
  with Batocera's own 7z. A box that has only `7zr` (7-Zip's build for `.7z`
  alone) can't open a `.rar`: that download fails and says so. Keep such a
  game unpacked, or as a `.zip` or `.7z`, in RomM.
- **Archives in an archive.** When a download's archive holds nothing but
  archives (a `.zip` of each disc's `.zip`, a `.zip` holding the disc's
  `.7z`), those are unpacked too, by the same rules: kept when the system
  plays them as they are, never more than one level deeper. One that doesn't
  fit with **Keep free on disk** stays packed, and the download says so.
- **A disc game RomM keeps as a folder of archives** (`Game/Game.zip`, or one
  per disc: `Game/Game (Disc 1).zip`, `Game/Game (Disc 2).zip`) is unpacked
  in its folder, disc by disc, on systems that don't play zips, and from
  there goes on as a folder of loose discs would; Check games then checks
  what was in the archives. Two archives holding a file of the same name stay
  packed (one disc would land on the other), and the download says so.
- An archive never unpacks over anything already there. If its name is
  already taken by a file, a link or a folder game (a `.ps3` folder, say)
  that isn't this download's, the download stops with "… is already on the
  box under that name" instead of mixing the two. A plain folder of that name
  the app didn't make (your manual or notes, a translation, another release)
  takes the game's files beside what's there, never over one of them, and
  only the files the download wrote are compressed or deleted later as the
  game's. In a game RomM keeps as a folder of files, one of yours where one of
  RomM's goes (or one the game changed since it was downloaded: its settings, a
  save) stays as it is; the rest comes, and Activity says which file isn't RomM's
  copy. Archives that would
  unpack over EmulationStation's files, and 7z/rar archives that contain
  links, are refused. A download refused like this deletes the archive it
  fetched, so none is left in the system's folder.
- Manuals (PDF) come along from RomM and open from the game's menu in
  EmulationStation.
- **Names in any language.** A name is drawn in the first font on the box
  that has its letters: the app's own font for Latin, Cyrillic, Hebrew and
  Arabic, Batocera's DejaVu for Greek and many symbols, and
  EmulationStation's fonts for Chinese, Japanese and Korean. A character no
  font on the box has (many emoji) shows as an empty box, never as nothing.
  Right-to-left text (Hebrew, Arabic) is drawn left to right, so it reads
  backwards. Invisible and control characters are left out, and a very
  long name ends in "…". Files keep the name RomM gives them, with three
  exceptions: one too long for the drive (over about 250 bytes: a hundred
  Chinese or Japanese characters) is shortened, keeping its extension; on an
  exFAT or FAT32 drive, characters it can't hold (`: * ? " < > |`) become
  `_`; and a game copied from a Mac (accents stored apart) counts as the
  game RomM has under the same name. Files already on the box are never
  renamed.

### Your save from RomM

When a game has downloaded and the box has no save for it, the app asks RomM
for your saves of that game and puts the newest one it can use where the
emulator looks, so the game carries on from where you left it (in RomM's web
player, for one). The popup then says "Ready, with your save from RomM", and
Activity's line for the game ends "with your save from RomM".

It is careful on purpose:

- It only writes where the game has nothing: with a save or a save state
  already on the box (in `saves/<system>`, or beside the game), it does
  nothing. It never replaces, renames or moves a file.
- Only for NES, SNES, Game Boy, Game Boy Color, Game Boy Advance, Mega Drive,
  PlayStation and Nintendo DS games, the systems where the file RomM holds is
  exactly the file Batocera's emulator reads: a battery save (`.srm`) made by
  the same core (FCEUmm, Snes9x, Gambatte, mGBA, Genesis Plus GX, PCSX
  ReARMed). It lands as `saves/<system>/<the game file's name>.srm`.
- A cartridge game RomM keeps as a folder (one with patches is) gets its save
  too, named after the one file in the folder that starts. A folder with two
  files that would start gets nothing.
- A Nintendo DS save is the `.sav` melonDS keeps (`saves/nds/<the game
  file's name>.sav`), and only a save RomM lists as a `.sav` from melonDS
  comes. One RomM lists as a `.srm`, as its web player names every save, stays
  in RomM: the box's melonDS doesn't read a `.srm`, and the app renames
  nothing.
- A PlayStation game's `.srm` is its own memory card (card 1, one a game, as
  PCSX ReARMed keeps it). It is named after the playlist when the game starts
  from a `.m3u`. The second card, which every PlayStation game shares
  (`saves/psx/pcsx-card2.mcd`), is never touched. A disc of a set the app
  joined under one playlist gets nothing: RomM keeps a save for each disc, the
  box one card for the set. RomM's own memory cards (the ones its streaming
  keeps for PCSX2 and Dolphin) are not used: each is one card for all of an
  emulator's games, in another format than Batocera's.
- A save from another emulator stays in RomM: saves are never converted. So
  does one RomM doesn't name the emulator of.
- The bytes must be the save RomM lists, by its size and its checksum. A save
  RomM lists no checksum for is not fetched or written, and no older save is
  taken in its place.
- When the box plays the system with another emulator or core than Batocera's
  default (set in EmulationStation for the system, a folder or the game), or
  keeps RetroArch's saves somewhere else, nothing is fetched.
- The save is written whole under a name of the app's own first, and gets the
  emulator's name in one step, so a power cut never leaves part of a save
  where the emulator looks. A drive that has no such step (it keeps neither
  hard links nor a rename that refuses to replace a file) gets no save.
- Save states, and the other systems, are left alone.

If RomM can't be reached or has no save, the game is ready all the same; the
app's log says why a save didn't come. Deleting the game from the box leaves
the save, like every save. **Bring my save from RomM** under Settings →
Downloads turns it off.

For a game that's already on the box, its page shows what RomM holds: **Saves**
among About's facts counts your saves of it in RomM ("2 in RomM"), and adds
"none here" when the box has no save for it and one could be brought. Then the
page's Actions offer **Bring my save from RomM**. It follows the same rules as
above, so it asks nothing first (nothing is ever replaced), and it works
whatever the setting says. A message tells you how it went: the save is on the
box, RomM has none of yours for the game, RomM's saves are from another
emulator than the box plays it with, the box plays the system another way or
keeps saves elsewhere, RomM lists no checksum for the save, or the box already
has a save for it.

### Your saves, backed up to RomM

After you play a game the app downloaded, its save goes to your RomM as a new
version. It covers the systems and emulators [Your save from
RomM](#your-save-from-romm) does, by the same rules, so what is backed up can
come back to this box or another one.

- Each box has a slot of its own in RomM ("Batocera" and six characters). The
  saves RomM's web player or another device made are not touched, and nothing
  in RomM is replaced. RomM itself keeps the newest 50 versions in a slot,
  unless its owner set another number.
- The box's own save is only read.
- Only saves that change after this was turned on are sent. A save left from
  a copy of the game you had before isn't, until you play. **Settings →
  Downloads → Back up all saves now** sends the ones from before too, after
  saying how many.
- RomM takes a save it receives for a play: it shows the game as last played
  at that moment. After **Back up all saves now**, all of those games show as
  played today.
- Saves are sent when the app connects. With **Receive games with the app
  closed** on, the helper also sends them a few minutes after a game ends.
  Nothing is sent while a game is being played, and what couldn't be sent
  goes the next time.
- Save states, blank saves, and games of several discs under one playlist are
  not sent. A game played with a patch shares the game's save, so that save is
  the one sent.
- A save goes only to the game it belongs to: when RomM no longer has a game
  of that file name, it stays on the box, and **Back up all saves now** says
  how many did. After a move to another address, what wasn't sent yet still is.
- It needs RomM 5.1 or newer and a token with the `assets.write` scope, which
  pairing by scanning a code asks for. A box paired before this version
  doesn't have it: the app says so once, the row in Settings says so too, and
  pairing again by scanning a code turns it on. Saves that changed in the
  meantime are sent then.

The game's page says when: **Saves** among About's facts reads "3 in RomM ·
backed up 3 Oct 2026". **Back up my saves to RomM** under Settings → Downloads
turns it off.

### Your screenshots, sent to RomM

A screenshot you take while playing a game the app downloaded goes to that
game in your RomM, among your own screenshots. Only you see it there, unless
you share it in RomM.

- The screenshots are the pictures in the box's `screenshots` folder. They
  are only read, and stay where they are.
- Batocera names a screenshot by its time, not its game, so the app compares
  that time with when EmulationStation says each game was played. One taken
  in a menu, or in a game the app didn't download, isn't sent.
- In RomM each is named by when it was taken and a code made from the picture
  (`screenshot-2026.12.22-05h02.03-57cda64cead0869c.png`), whatever the box or
  the emulator called it. RomM writes over a screenshot of the same name, so
  this keeps one box's pictures, or an emulator's that just counts them, from
  replacing others.
- When a game was played more than once since the app last looked, the times
  of each play aren't known, and its screenshots from then stay on the box.
  With **Receive games with the app closed** on, the box looks a few minutes
  after each game, so this is rare. Without it, it looks when the app opens.
- Only screenshots taken after this was turned on are sent, never while a
  game is being played, and what couldn't be sent goes the next time. One that
  RomM refuses, or keeps failing on, or whose game RomM no longer has, stays
  on the box only.
- It needs a token with the `assets.write` scope, the same one backing up
  saves does. Screenshots taken before the box is paired again wait for it.

**Send my screenshots to RomM** under Settings → Downloads turns it off.

### Switch updates and DLC

RomM keeps a Switch game's update and DLC in `update/` and `dlc/` folders
beside the game. The game's page lists them ("Update & DLC: Update and 3 DLC
· 1.4 GB"), and its download prompt asks whether to bring them along. Where
they go, and how Eden loads them, is under
[Switch games](switch.md#updates-and-dlc). A PS4 game kept as `.zar` gets its
DLC the same way, unpacked for shadPS4 (see
[PS4 packages](on-this-box.md#ps4-packages)).

### 3DS games

A 3DS game kept as a decrypted `.3ds`, `.cci` or `.cxi` plays as it is (and is
compressed to `.zcci`, see [3DS to .zcci](disc-compression.md#3ds-to-zcci-on-by-default)).

**A `.cia`** is an installer, not a game. With **Install 3DS .cia games** on
(Settings → Downloads, the default), a decrypted one is installed by Azahar
itself as soon as it's downloaded, with no window and nothing to press:

- The game is installed where Azahar keeps its titles
  (`/userdata/saves/3ds/azahar-emu/sdmc`), and `roms/3ds` gets a `Game.app`
  named after `Game.cia`. EmulationStation lists and starts the `.app`; it is the
  installed game's own file under a second name (a hard link), not another
  copy. Once it's installed, the `.cia` is deleted, so the game takes its
  space once (installing needs room for both for a moment). Only a `.cia`
  RomM-o-Cera downloaded, still as it wrote it, is deleted this way; one
  installed by an earlier version, which kept it, goes the next time
  RomM-o-Cera starts. The game still counts as on this box, and **Download
  again** fetches the `.cia` and installs it anew.
- Nothing is installed while a game is running or Azahar is open. A `.cia`
  that arrives then is kept as downloaded (Activity shows it as **Not
  playable** for now) and is installed once the game has ended and
  RomM-o-Cera is open: when it starts, and about every 20 seconds while it's
  open. The same goes for an install the app was closed during.
- A game that's in Azahar already (you installed it there yourself) is never
  installed over. Its download says "it's in Azahar already: open it from
  Azahar's list".
- Deleting the game in the app removes the `.app` and exactly the files the
  install made (and the `.cia`, if it's still there). Its saves stay, and so does anything you installed
  in Azahar yourself.
- It needs `roms` and `saves` on the same drive, and a drive that can hold
  hard links (Batocera's own ext4 or btrfs can; exFAT can't). Elsewhere
  nothing is installed and the download says so.

When it isn't installed for you (the setting is off, the drive can't hold the
link, there's no room for the installed copy beside **Keep free on disk**,
Azahar refused the file, or the game is more than one `.cia`), Activity shows the download as **Not playable**
with the reason, and you can install it by hand: start the `.cia` from
EmulationStation (or with **Play now**), say Yes when Azahar asks, and open the
game from Azahar's own list, under Installed Titles (the right stick moves the
pointer and R3 clicks). A copy installed by hand is Azahar's to remove.

Two kinds never play, and Activity shows their download as **Not playable**:

- **An encrypted `.cia`** can't be installed at all: Azahar installs decrypted
  ones only.
- **An encrypted dump** doesn't start: Azahar runs decrypted ones only and
  takes no keys for them. Decrypt it on your own 3DS first.

**A game's update and DLC** that RomM keeps as `.cia` files in its `update/`
and `dlc/` folders are installed through Azahar too, with the same setting
(**Install 3DS .cia games**), whether the game itself is a `.cia` or a
cartridge image (`.3ds`, `.cci`, `.zcci`): Azahar finds a game's installed
update and DLC by its title id, however the game was started. The game's
page lists them ("Update & DLC: Update and 2 DLC · 300.0 MB"), the download
prompt asks whether to bring them along, a game already here has **Get its
update and DLC** in its Actions, and **Updates and DLC with many games**
(Settings) decides for games downloaded as one of many.

- Each `.cia` is fetched to `saves/3ds/dlc-packages`, installed by Azahar
  (after the game: the update, then the DLC) and deleted once it's in. The
  update lands in Azahar's `title/0004000e/<id>` and the DLC in
  `title/0004008c/<id>`, under `saves/3ds/azahar-emu/sdmc`.
- Which update: an update holds everything the ones before it did, so only
  the newest is installed. When every update's file name gives a version of
  its own ("(v1.2.0)", "[v2080]"), only the newest is fetched; otherwise all
  are fetched, the newest by the version inside each `.cia` is installed, and
  the others are deleted. An older update is never installed over a newer one
  the app installed earlier. Azahar keeps one DLC title per game, and a
  second `.cia` for it would replace the first, so of several DLC files with
  the same title id only the newest (then the biggest) is installed; RomM
  should hold one DLC `.cia` with all of a game's DLC in it.
- Only an update or DLC of that very game is installed. A `.cia` whose title
  id belongs to another game, or that is a game itself, stays where it was
  fetched and the download says "stays packed: isn't an update or an
  add-on".
- An update or DLC that's in Azahar already and wasn't installed by the app
  (you installed it by hand, whatever its version) is never installed over:
  "stays packed: is in Azahar already (title/0004000e/…)". An encrypted
  `.cia`, one Azahar refuses, or one there's no room to install is kept the
  same way, with the reason; **Get its update and DLC** tries again.
- Nothing is installed while a game is running or Azahar is open: the `.cia`
  files wait and are installed once the game has ended and RomM-o-Cera is
  open, like a game's own `.cia`.
- **Remove its update and DLC**, and deleting the game, remove exactly the
  files those installs made (and any `.cia` still waiting). The game's saves
  and extra data stay, and so does anything you installed in Azahar yourself.

Where they aren't installed for you (the setting is off, or a Batocera
before 44), the page only lists them ("in RomM: install them through
Azahar"), and they are installed through Azahar by hand, the way a `.cia`
game is.

### Xbox 360 games

Batocera 44 plays Xbox 360 games with xenia-edge (its default), xenia-canary
or xenia. EmulationStation lists a disc as `.iso`, `.zar` or an unpacked game
folder's `default.xex`, and a digital game through a `.xbox360` file.

- **Digital games** (an arcade title, or a game on demand) are a package with
  no file ending, kept as the console keeps it: `<title id>/000D0000/<name>`,
  or `<title id>/00007000/<name>` beside its `<name>.data` folder. RomM keeps
  one as a folder (or a zip of that tree). Once it's downloaded, the app writes
  `Game.xbox360` beside the game's folder, one line naming the package, which
  is how Batocera starts one. It is checked and deleted with the game. When the
  folder holds several digital games, or that name is taken already, nothing
  is written and Activity shows the download as **Not playable** with the
  reason: write a `.xbox360` file yourself, whose first line is the package's
  path from the file's own folder (`Game/4D2A0001/000D0000/0123ABCD`). A
  game's add-ons inside that same folder are not installed for xenia; the
  ones RomM keeps in `dlc/` are (below).
- **A game's update and DLC** in RomM's `update/` and `dlc/` folders are
  packages that xenia reads only unpacked, from its content folder. The
  download prompt asks whether to bring them along (the newest update and
  every DLC), and the game's Actions has **Get its update and DLC**. Each is
  fetched to `saves/xbox360/dlc-packages`, checked to be an update or an
  add-on by its header, unpacked to
  `saves/xbox360/0000000000000000/<title id>/000B0000/<name>` (update) or
  `.../00000002/<name>` (add-on) with every block checked against the SHA-1
  the package keeps, and the package is deleted. One xenia has under that name
  already (installed from its own menu) is left as it is and the download
  says so. **Remove its update and DLC**, and deleting the game, remove only
  what the app unpacked.

### Play now

A game you've just downloaded can start straight away: **Play now** is in
the game's page (A on a game on the box), in its row's menu on the Activity
screen, and the "Ready" toast says so (tapping the toast plays it).
RomM-o-Cera closes and EmulationStation starts the game a few seconds later (up to about half a
minute if a game is being put in place at that moment).
If other downloads are still running it asks first: they keep going in the
background while you play, or, with **Keep downloading after exit** off,
pause and resume next time you open RomM-o-Cera.

It starts what EmulationStation lists for the game: the `.m3u` playlist of a
multi-disc game (once every disc is here), a PS3 `.ps3` folder, or the
converted file (CHD, RVZ, .zar, .wua…). A game that's waiting to be
compressed, or being compressed, can't start until that's done, and the menu
says so. A new download isn't in EmulationStation's lists until RomM-o-Cera
hands it over after closing, so the game starts once EmulationStation lists
it and its game info and images are written (up to 10 minutes on Batocera
43.1, which reloads every list for it); starting another game meanwhile
cancels it, and a popup says where to find the game if it isn't ready by
then. Where EmulationStation asks
before starting a game (a system with missing BIOS files), it asks then too.

### Activity: downloads and compressing

**Select** opens it from anywhere (Home's Activity pill too). Two tabs,
**Downloads** and **Compressing** (**LB**/**RB**; **left/right** page through
the list). On top, the game that has the focus: its picture, platform and
folder, and one line saying how it's going (Downloading 62%, 7 s left,
38.0 MB/s, with a bar; waiting, paused, done and where it went, or why it
failed). With nothing downloading it says how much room downloads have.

At the right of the tabs, one line: what needs you, on its own and in its
colour (Downloads are paused, Downloads wait for space, how many failed),
or else how many are in the queue, how much is left to download, paused,
compressing and picked, and when everything is done ("Done in 6 min").
Downloads at the pace the queue has kept over the last minute, the time
between small files included, or at their transfer speed for the first few
seconds; plus the running conversion and the ones queued behind it. A
change shows only once it has lasted a couple of seconds, so fast downloads
don't make it flicker; a pause or a wait for space shows at once. The pace
is measured from the start of the queue even while Activity is closed, so it
has a time as soon as you open it.

A download that gets nothing from RomM for ten seconds says **Stalled**
instead of a speed. If RomM turns the token away while the queue runs, the
whole queue goes on hold with one line saying so, and nothing is marked
failed: pair again in Settings, then resume from the **X** menu. A game
downloaded again takes the place of its earlier finished row.

Downloads lists the queue first, in the order it
runs, then finished downloads, newest first. Each row says only what's out of
the ordinary: progress while it downloads or unpacks, what it waits for,
paused, done and where it went, or failed and why; a queued one says
nothing. **A** on a download gives its
options: move it to the top, up or down, Download now (outside the download
hours), pause, resume, cancel, retry, or remove it from the list. The **X**
menu pauses or resumes everything (a pause of everything ends by itself once
nothing is left waiting or paused, so the next downloads you queue start), retries every failed download at once,
runs a full [check](on-this-box.md#check-games) of the platforms the downloads
went to (reading every file against RomM's checksums), clears finished
ones (so does **Y**) and opens **Conversions**. With 20 or more waiting, the line by the tabs also says how
far along the queue is ("12 of 4,411 done") and, when there's room, what's
left by platform.
Pick several (X › Pick several) to pause, resume, cancel, retry or remove
them at once; cancelling (one or several, active or paused) asks first, since it
deletes the partial files and any file the download had already finished
(only ones it created, never files that were there before). A repair or
replace cancelled halfway keeps the old copy whole. Each game shows what it's being compressed to (CHD,
RVZ, squashfs, .zcci, .zar, .wux, .wua, a `.ps3` folder) and when that's done. A
finished game's menu has [Play now](#play-now). A failed download says why
in its row (in a few words) and in full above the list when it has the
focus. The list, finished ones too (the last 50), is still there
after the app closes or the box restarts, until you clear it. A finished game
you've deleted since says **Deleted** instead of Ready to play. A PS4 package
nothing here unpacks, a PS Vita game Vita3K hasn't installed, a PSN game RPCS3
hasn't ([PS3 games](ps3.md#game-folders-psn-games-updates-and-dlc)), and an Xbox 360
game with nothing xenia starts (only an update or add-ons, or several digital
games in one folder) say **Not playable** ([PS4 packages](on-this-box.md#ps4-packages),
[PS Vita games](on-this-box.md#ps-vita-games), [Xbox 360 games](#xbox-360-games)). An Xbox
360 disc that only starts a package says **Getting it ready** until it has
been [set up for xenia](disc-compression.md#xbox-360-to-zar-off-by-default):
it can't start before.

**Compressing**: the running conversion with its progress and time
left (**A** pauses or resumes it, **X** stops it: what's made so far goes, the
original stays, and Conversions can queue it again), the queue (**A** converts
it next, **X** takes it out; one that waits for room says so), what finished
lately, and **Compress games already here** (**Y**) to pick games already on
the box (it says how many could be smaller). With nothing downloading,
Downloads has the same way in. A pause lasts until you resume, even
across restarts; conversions also pause by themselves while a game runs.
On the Downloads tab, **X Actions › Conversions** opens **Conversions**
([On this box](on-this-box.md#conversions)). A
conversion whose worker was killed or crashed halfway shows as queued again
and starts over within seconds while the app is open (when it's closed, the
next time the app starts or closes).

### Space

**Keep free on disk** (Settings, default 20 GB): downloads and conversions
never leave less than this free. A download that doesn't fit waits ("Waiting
for space") and starts once there's room; smaller ones behind it keep going.
Activity shows the space free for downloads when nothing downloads, and the
download that waits says "Waiting for … of space" in its row, and
adding a game the queue can't fit warns you. An archive counts what it
really unpacks to: RomM's list of its contents, or, when RomM has none (Wii U,
for one), the zip's own list, read from RomM in the background before the
download starts (a few small requests, not the download). Until it's read, or
when it can't be (a 7z, or a server that won't send part of a file), a zipped
Wii U game counts as a whole disc image ("up to 23.3 GB", the size of every
`.wud`) and anything else about 2.2 times the download. A zip is deleted
once it's unpacked, so the queue counts only the biggest zip beside its
contents, plus what every game unpacks to. Conversions waiting for room
start as soon as you free some (within about 30 seconds, however you free
it, with the app open or closed). Asking again for a game that's already
queued says where it stands (queued, waiting for space, downloading).

### Download hours

Settings, off by default: only download in a window, e.g. 1–7 am. A transfer
running when the window closes pauses and picks up the next night.

## Game info in EmulationStation

A downloaded game's info and media from RomM are handed to EmulationStation
through its own API once it's idle — never by editing `gamelist.xml` behind
its back, which EmulationStation could overwrite. What ES already has for a
game (your own scrapes, an image) is never replaced, and art is written only
where there's no file (or link, or folder) yet under the name EmulationStation
gives it ([Fill in game info](on-this-box.md#fill-in-game-info)).

| EmulationStation | From RomM |
|---|---|
| name, description, release date, genre, developer, publisher, players, rating | the game's info |
| region | its first region with a code ES knows: `us`, `eu`, `jp`, `wr` (World)… — ES shows its flag |
| language | its languages as `en`, `fr`, `jp`…, several joined: `en,it` |
| game family | its first franchise |
| image | its first screenshot; the cover when it has none (or the box art: Settings → Metadata → Game image in ES) |
| thumbnail (Box) | the cover (the box art), else ScreenScraper's 2D box |
| marquee (Logo) | the logo (wheel), else the marquee (Extra art) |
| title shot | the title screen (Extra art) |
| alt box art | the 3D box (Extra art) |
| box back, fan art, cartridge | the box back, fan art, physical media (Extra art) |
| video | the video clip (MP4 up to 50 MB by default; Settings → Metadata → Videos sets the size, or turns them off) |
| manual | the PDF manual (Settings → Metadata → Download manuals) |

Only files RomM keeps itself are used, through your RomM login like covers —
never the upstream links in RomM's records. Which of these RomM has depends on
its own settings: the screenshot, box art and manual by default, the logo,
title screen, 3D box, fan art and video when RomM's `config.yml` lists them
under `scan: media:` (`logo`, `title_screen`, `box3d`, `fanart`, `video`…)
and the game was scanned since. A game RomM has nothing more for gets what it
has, and [Fill in game info](on-this-box.md#fill-in-game-info) brings the rest
to games already here once RomM has it. Region, language and game family can
be turned off in [Settings → Metadata](settings.md).
New downloads are added to EmulationStation's lists on their own, so it
doesn't reload every system for them. Batocera 43.1's EmulationStation can't
add games this way (a bug fixed after it), so there it reloads its lists as
before, as it does everywhere after games are compressed or deleted.

EmulationStation redraws the list on screen each time a game's info or one of
its images changes. On Batocera 44 and later, new downloads go to it with
their info and images all at once (a few hundred games a time), so a whole
platform is a handful of redraws. Batocera 43.1 takes them one game and one
image at a time: after a big download, lists can redraw over and over and
menus feel slow until it's done, which can take several minutes for a
thousand games. Either way, a batch of 20 games or more pops up in
EmulationStation when it starts and when it's done.

RomM-o-Cera stays out of EmulationStation's way: game info waits until ES is
idle, and background compression pauses while a game runs and while ES
scrapes, installs, computes RetroAchievements hashes or updates Batocera
([Disc compression](disc-compression.md)).

## Updates

**Settings → Updates** checks GitHub, then downloads, verifies and installs a
new release in place, keeping the previous version for one-step rollback.
The app closes and starts again by itself as the new version, without
going back to EmulationStation's menus; downloads carry on where they were.
The swap is a single step where the drive allows it, so a power cut mid-update
never leaves the box without the app. **Update channel** picks what it
offers: *Stable* releases, or *Nightly* builds of the newest changes as they
land. A daily check flags a newer version on your channel (turn it off with
**Check for updates daily**; Updates still checks when you select it).
After an update, **What's new** shows the new version's release notes once at
start (A or B continues; X shows a QR code of the full notes on GitHub). Without
a connection it waits for the next start, and Settings → Updates → **What's new
in this version** shows them any time.
Details in the [main README](../README.md#updating).
