# Controls

Button labels follow your controller: Xbox, PlayStation (✕ ○ □ △) or
Nintendo, picked from the controller's name or set in **Settings → Button
labels**, and they switch to key names while you use a keyboard. Every
control on screen (hint bar, menus, dialogs, messages) is drawn the same
way, so what you see always matches the buttons in your hand. The hint bar
at the bottom always says what each button does on the screen you're on.

These pages name the buttons by position, the Xbox way: **A** is the bottom
face button (confirm), **B** the right one (back), **X** the left one and
**Y** the top one. **Settings → Confirm button** swaps confirm and back.

## Controller

**A** confirms · **B** goes back · **Select** opens Activity (downloads and compressing) · **Start**
goes Home · **Hotkey + Start exits**. What X, Y, L/R and L2/R2 do depends on
the screen ([below](#on-each-screen)).

**B** on Home asks **Quit RomM-o-Cera?** with **Quit** focused: **A** leaves, **B** stays, so one
press too many while backing out of a screen doesn't close the app. Hotkey + Start closes it
without asking. Either way, when closing would stop or pause something (a download with Keep
downloading after exit off, a batch still running), the question says what, with **Stay** focused.

There's nothing to map in the app. It uses the mapping Batocera has for your
controller: the one EmulationStation ships for it, or the one you made in
**Main menu → Controller & Bluetooth settings → Controller mapping**. That
covers handhelds like the Steam Deck too. If a button does the wrong thing
here, it's wrong in that mapping: map the controller again there and start
the app again.

If it's right in EmulationStation and wrong here, see
[Reporting a problem](reporting-a-problem.md#a-controller-that-does-the-wrong-thing).

`rommbrowser.pygame.keys` turns off Batocera's pad-to-keyboard mapping for
this app, so the buttons reach it directly. A pad neither Batocera nor SDL
has a mapping for is guessed at. An Xbox-style pad (its triggers are axes
that rest fully back, or it calls itself an X-Box pad) has Select/Start at
buttons 6 and 7 and its trigger axes as L2/R2; any other pad with 10 or more
buttons has L2/R2 at 6 and 7 and Select/Start at 8 and 9 (with fewer, 6 and 7
are Select/Start).

## Keyboard

Arrows move · **Enter** or **Space** confirm · **Esc** or **Backspace** back ·
**X** and **Y** as on a pad · **PgUp/PgDn** as L/R · `[` `]` as L2/R2 ·
**Tab** Activity · **Home** home · **Alt+F4** exits. In Search and text
fields you just type: Enter (or Home) runs the search or saves, Backspace
deletes (hold it to keep deleting), PgUp/PgDn switch the on-screen keys as
L/R do, Esc goes back. The letters type there, so **F2** stands in for Y
(Welcome's Advanced), and the hints say F2. A keyboard and a pad work side by side.

## Touch and mouse

- In a list of games or files, tap a row to select it, and tap it again to
  open it. While picking, one tap picks or unpicks it. A cover on a shelf
  (Home, Collections) or a platform card works the same way: the first tap
  shows the game, collection or platform in the spotlight at the top, the
  second opens it (picking platforms: picks it).
- Tapping the last cover in view on a shelf brings the next one into view
  (and the first one, the one before it), so a finger reaches a whole shelf.
- A second tap that lands on something the first tap only just opened (a
  dialog's button, a setting in the section you opened) is ignored for a
  moment, so a double tap never deletes or changes anything by itself.
- Everything else takes one tap: Home's pills (Search, Platforms, Settings…),
  On this box's tabs, Settings' sections and
  rows, menu entries, keyboard keys and dialog buttons.
- Tap a button in the hint bar to press it, including **Home** and
  **Activity** at its right end.
- Tap the logo for Home, and the breadcrumbs beside it to go back a screen.
- On a setting or menu row with a choice, a tap left of the value's middle
  (where ‹ is) steps back and anywhere else steps on. The hint bar's
  left/right and L2/R2 glyphs work both ways too.
- Drag a finger or turn the mouse wheel to move through a list. A mouse
  click never scrolls.
- A tap or click acts on what was under it when you pressed, if you let go
  on the same thing.
- Tap outside a dialog to close it.
- Tap a "Ready" message to play the game it names
  ([Play now](browsing-and-downloading.md#play-now)).
- In the theme picker, tap a card to try it and tap it again to keep it, and
  tap its OLED pill to switch it. On the Custom screen, tap a colour, a
  strength step or a mode.

## Lists

Every list moves the same way:

- **Up/down** move a row; **L/R** (PgUp/PgDn) and **left/right** move a
  page. In Collections, **L/R** switch tabs and the d-pad moves around the
  grid (RomM's own groupings are the last tab, RomM's lists); the platform
  cards and theme cards are grids, where left/right move one card. On a game's page they go to the previous or next game.
  In a list of games (a platform's, a collection, Backlog, search results)
  **L/R** switch the All / On this box / Not here tabs instead; in its Covers
  look left/right move one cover and up/down a row of ten.
- **L2/R2** (`[` `]`) jump to the previous or next letter in a list sorted
  by name, or to the previous or next system in a list grouped by system.
  Where you land goes to the top of the list. Lists you can sort (a platform's
  games, Free up space, Games from RomM, Games from elsewhere) jump only while sorted by name.
- The hint bar doesn't show L/R's paging (it keeps LB RB for tabs), and shows
  L2/R2 only when there's somewhere to jump.
- **X** opens the list's Actions menu: what you can do with the whole list, its
  sort and filters, and picking. A few lists have just one such action, and
  X does it straight away (the hint bar names it). On game lists and
  Collections the hint reads **Actions · View**: the menu's View row switches
  the list's look.
- A game list's menu is in three tabs, and **L/R** (or a tap on a tab) steps
  through them: **This game** (the game under the cursor, named in the
  menu's title: its download or Play now, its page, More like this, other
  versions, and for a game on the box Download again and Delete, last),
  **This list** (Game night, download every game, Compare with RomM, fill in
  game info, picking) and **View** (the look, sort, region, show, players and
  the two filters). It opens at This game; with games picked, at This list.
  Left and right still change the focused View row. A game's page puts its
  Actions in two tabs (**This game**, **On this box**) only when they
  wouldn't all fit the screen.

### Picking several

Every list where you might act on more than one row picks them the same
way: game lists, Games from RomM, Games from elsewhere, Free up space, Leftovers, a system's games
in Compress, Activity, Check games' findings and Games ES can't see.

1. **X** › **Pick several …** (or **Pick all**) starts picking.
2. While picking, **A** picks or unpicks the row and moves to the next one.
3. **X** (the hint says **Act on 3**) opens the menu with what you can do with the picks at the top
   ("Download 3 picked", "Delete 3 picked", "Cancel 2"…), then Stop picking,
   Pick all and Clear picks.
4. **B** stops picking. The picks stay ticked (and in the menu) until you
   use or clear them.

Deleting or cancelling picks always asks first. Free up space is only for
picking, so there A picks from the start and B goes back.

## Menus and dialogs

In a menu, **A** runs the selected entry. An entry with a switch or a
‹ choice › changes in place with A or left/right, and the menu stays open.
**B** (or X) closes the menu.

A question shows its two choices, what it offers ("Download", "Play now")
and the way out; **A** does the one with the focus ring, left/right moves
between them, **B** always goes back without doing anything. Most questions
open on what they offer. One that deletes or replaces something on the box,
or can't be undone ("Delete 3", "Download again", "Reset settings"), opens on
**Keep** with its action in red: a stray press of A deletes nothing; move to
the red choice, then press A. The hint bar names what A does right now.
With a keyboard, Enter is A and Esc is B; a tap or click does the choice
tapped.

## On each screen

| Screen | A | X | Y | L2/R2 |
|---|---|---|---|---|
| Home | A game on the box: Play now; another game: its page; a collection, See all or place: Open | A game's Actions: more like this, the whole shelf | Game night | |
| Platforms | Open (picking: pick) | Actions: Game night from this platform, pick several platforms (picking: download the selected platforms) | Search this platform (picking: pick all) | |
| Collections | Open the collection (or, on RomM's lists, a grouping or your list) | A collection's Actions: open, Compare with RomM, Game night, download the rest, keep on this box, View (Cards, Covers or List) | Search the collection | A–Z |
| Game lists | A game on the box: Play now; another: its page | Actions, in three tabs (L/R in the menu). This game: its download (or Play now, download again, delete), its page, more like this, other versions. This list: Game night, download all (a collection: the rest), Compare with RomM, pick several. View: view (List, Compact or Covers), sort, region, show, players, filters. L/R on the list: All / On this box / Not here | Search this platform, collection or list | A–Z |
| A game's page | Download / Play now / Pause / Resume / Retry download, as the hint bar says | Actions: more like this, other versions, view screenshots, Game night, achievements, its soundtrack, delete or download again (on the box) | The tab's own: other versions, next screenshot, all achievements | |
| A game's screenshots, full screen (left/right: previous / next; B: back) | Hide the hint strip (or show it again) | | | |
| Game night | The pick's page | Actions: players, only what's on this box | Roll again | |
| Compare with RomM | Get RomM's copy / the newer one | Actions | Filter | |
| Backlog | A game on the box: Play now; another: its page | Actions: download my backlog, the game's page, free up space, view, show. L/R: All / On this box / Not here | Find a game in the list | |
| Search keyboard | Type the key | Delete | Space | |
| Text fields | Type the key | Delete | Shift | |
| Activity (downloads; LB RB: the tabs) | That download's options (a finished game: Play now; nothing downloading: Compress games) | Actions: pause or resume all, retry the failed, check the platforms downloaded to, clear finished, Conversions, pick several | Clear finished | |
| Activity (compressing; LB RB: the tabs) | Pause or resume; a queued one: convert next; Compress games | Stop this one; a queued one: take it out | Compress games | |
| Conversions | Options: convert next, remove from the queue, try again | Start now | Clear finished | |
| On this box | Open the row in its section's screen (LB RB: the tabs) | | | |
| Games from RomM | The game's page (play now; X: delete, download again, more like this) | Actions: sort, pick several | Sort | A–Z (by name) |
| Games from elsewhere | Its menu: play now, its page, more like this, replace with RomM's copy, delete | Actions: sort, pick several, stop comparing | Sort | A–Z (by name) |
| Free up space | Pick | Actions: delete picked, pick enough to free 10–100 GB, sort | Sort | A–Z (by name) |
| Leftovers | Delete it | Actions: delete all, pick several | Delete all | System |
| Compress | That system's games (a can't-convert row: why) | Compress the whole system | | |
| Compress › a system | Compress this one | Actions: compress all, pick several | | A–Z |
| BIOS files | Get from RomM | Get all from RomM | | A–Z |
| Check games | Download again / open Games ES can't see (before the first check: Check now) | Actions: quick check, full check, download all damaged again, pick several | Quick check | System |
| Games ES can't see | Its options: unpack, move, delete | Actions: pick several, pick all | | System |
| Music | Open what's focused (Shuffle everything: play it) | Play it at once | The focused shelf as a wall | |
| Music › a shelf as a wall | Open | Play | Change the order | A–Z (in name order) |
| Music › a list of tracks | Play from this track; on the one that's playing, pause or resume | Pause or resume; nothing from the list playing: play all | Shuffle, or back to the list's order | Previous and next track |
| Music › search results | Open a soundtrack or a composer; play a track | | | |
| Menu music | Turn a source on or off, change the space, open | Sync now | Change or delete a mix | |
| Mix editor | Pick values, change, save | | | |
| Settings | Change / open | | | |
| Theme picker | Use this theme (Custom: open it) | Edit a copy | OLED on/off | |
| Custom theme | Keep and use it | | | |

While picking, A picks on every list that can, and X's menu starts with what
to do with the picks.

A few screens use more buttons:

- **The on-screen keyboard** is the same everywhere: a digit row always on
  top, letters, an action row (Shift, **#+=** for symbols, Space, Delete,
  Clear and the screen's own verb) and, beside it, a column of keys for
  that field (`https://` `:` `/` for an address, `rmm_` for a token,
  punctuation for a search). **L** switches to the symbols, **Start** (or
  R) does the screen's verb. A pairing code gets capitals and digits only.
  On a keyboard, just type, and Enter does the verb.
- **Search**: move right past the end of a keyboard row (or left past its
  start) to reach the top matches beside it; there up/down pick one, A
  opens its page, and B or left/right go back to the keyboard. A tap on a
  match opens it too.
- **Text fields** (server address, API token): Y is Shift, **Start** saves
  and B cancels. The pairing code has no Shift, and **Start** pairs.
- **Home**: **L** and **R** switch the tabs (Playing, For you, New in RomM,
  Backlog, Collections) from anywhere on the screen; left/right move along the
  shelf, and down goes to the places row (Search, Platforms, Game night...).
- **Game night**: **L** and **R** change who's playing (the tabs);
  left/right move along the shelf of the rolls you passed on.
- **Music**: **L** and **R** change how the shelves are grouped (Browse by)
  from anywhere on the screen; on the Browse by row, left and right do. On a
  wall, **L** and **R** go a screenful.
- **Settings**: A opens a section from the hub, B goes back to it;
  left/right step through a setting's choices, L/R go to the previous or
  next section (the tabs along the top).
- **Theme picker**: the D-pad moves round the cards, L/R go to the previous
  or next group. See [Themes](themes.md#the-theme-picker).
- **Custom theme**: up/down pick a choice, left/right change it, L/R take
  bigger steps. See [Themes](themes.md#custom).
