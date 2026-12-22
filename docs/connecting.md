# Connecting to RomM

## The first start: Welcome

A box without a server address or a token opens on **Welcome**: four steps on
the left (Language, Server address, Pair with RomM, Pick a platform), the
current one on the right.

1. **Language**: the app's eleven languages, each by its own name, English
   first. **A** picks one and the whole app, Welcome included, is in it at
   once; **Settings → Appearance → Language** changes it later. Only the app's
   own text changes: game and platform names stay as RomM has them.
2. **Server address**: type your RomM's address (`https://` is already there)
   and press Start (**Connect**). The app checks the server right away. **Y,
   Advanced** sets *Verify TLS certificate* (On, Off, or the CA bundle named in
   `config.json`, the same setting as in Settings) and has *Type an API token
   instead* for a RomM that can't pair. If the certificate doesn't verify,
   Welcome says which host, why, and offers Advanced, Try again or Edit the
   address.
3. **Pair with RomM**: the box shows a QR code and a short code. Point your
   phone's camera at it, sign in to RomM and approve the box; Welcome moves on
   by itself. The box is then one of your RomM devices, so games you send to
   it from RomM's web page download here. **Y, Type a code instead** takes the
   8-character code from RomM's **Pair device** button (it checks itself as
   soon as the eighth character is in), and a RomM older than 5.4 asks for
   that code straight away.
4. **Pick a platform**: the platform list opens once your library has loaded.

**B, Later** goes to Home and Welcome doesn't open by itself again
(`welcome_seen` in `config.json`); everything is in Settings too. Welcome also
opens when RomM turns the saved token away on the first platform fetch (a
revoked token), at the pairing step. A box whose `ROMM_URL` and `ROMM_TOKEN`
come from the environment never sees it.

## Signing in: pair with a code

Typing a 68-character token on a controller is no fun, so RomM 5 can hand it
over with a short code instead:

1. In the app: **Settings → Server address**, enter your RomM's address.
2. In RomM's web page: **Profile → Client API Tokens**, create a token for this
   box (scopes in the [README](../README.md#1-make-a-romm-token)) or pick an
   existing one, and press **Pair device**. RomM shows an 8-character code.
3. In the app: **Settings → Pair with RomM**, type the code (upper or lower
   case, dashes and spaces are ignored) and press **Pair** (or Start). The
   code works once and only for about a minute, so have the box ready first.

The app swaps the code for the token (`POST /api/client-tokens/exchange`,
which needs no login), saves it and reconnects. A wrong, used or expired code
says so and leaves the current token alone: make a new code in RomM. RomM
allows a handful of tries a minute.

Pairing gives the token a **new secret**: anything else still using that
token stops working. Give each box its own token.

Typing the token under **Settings → API token** still works, as does
`ROMM_TOKEN` with `deploy.sh`.

## Signing in: scan a code

With RomM 5.4 or newer the box can show the code instead, and nothing is typed
on either side. The first-run Welcome does this at its pairing step; for a box
that's already set up:

1. In the app: **Settings → RomM server → Server address**, enter your RomM's
   address.
2. **Settings → RomM server → Pair by scanning a code**. The box shows a QR
   code and a short code, good for ten minutes.
3. Point your phone's camera at the QR code, sign in to RomM and approve the
   box. (No camera: open RomM's web page, go to `/pair/device` and type the
   short code.) RomM shows what the box asks for before you approve.

The screen moves on by itself once you approve: RomM makes a token for this
box alone, the app stores it in place of the one it had and reconnects. The
QR code opens RomM at the address the box uses, so your phone must be able to
reach that address.

A box paired this way is one of your RomM **devices**. Deleting the device in
RomM signs the box out; the app then says to pair again. A token typed in, or one from RomM's Pair device button, is not a
device: with one of those the box works as before, without the part below.

## Sending a game from RomM

A box paired by scanning a code can be sent games from RomM's web page: open
a game there, choose **Install on device** in its menu and pick the box. The
game is queued on the box as if you had picked it there: it follows your
download hours, the space kept free, compression and the rest. RomM's web
page shows the request as waiting, taken, done, already on the device, or
failed with the reason the box gave.

- It starts within a second or two **while RomM-o-Cera is open**: the box
  keeps one connection open to RomM, and RomM says at once when a game is
  sent. The box makes that connection itself, to the same address as
  everything else it asks RomM, so nothing has to reach the box. It also asks
  RomM every 30 seconds, which is what's left when that connection can't be
  kept (a proxy in front of RomM that doesn't pass `/ws/socket.io`, say) or
  when **Settings → RomM server → Hear from RomM at once** is off.
- A game sent while the app is closed starts just as fast when the box
  receives games [with the app closed](#with-the-app-closed), which it does
  by default; with that off it waits at RomM (two days by default) and is
  picked up when you next open the app. A download already queued goes
  on in the background after you leave the app, as any download does; RomM
  hears that it finished the next time the app is open.
- Cancelling the request in RomM stops the download the box queued for it.
  It stops nothing else: a download of the game you started on the box
  yourself (before the request came, or after), and one you have since asked
  for on the box too (the game picked there while RomM's download of it or
  of its DLC waited), goes on as it is. Cancelling the
  download on the box tells RomM it failed ("Cancelled on the box"), and once
  the box has taken a request, that request never starts again a download of
  the game that you cancelled afterwards.
- A Switch or Xbox 360 game's update and DLC, and a PS4 `.zar` game's DLC,
  come along when RomM sends them with the game, and RomM hears "done" only
  once they are on the box too. Only the ones RomM names come: one DLC sent
  with a game brings that DLC, not every DLC the game has (downloading on
  the box with **its update and DLC** still brings them all). Sent for a game that's already on the box,
  they are fetched alone; sent for a game the box is already downloading,
  they are fetched alone once that download ends. When RomM has lost one of them from its disk
  (missing from its library), the request fails with that reason and nothing
  is downloaded.
  The box takes a game's newest update only: a request that names an older
  one RomM still lists gets the newest RomM still has, and is done once that
  is on the box. A file named that RomM no longer lists at all is never
  replaced by another: when RomM has removed the update that was named and
  only an older one is left, the request fails saying RomM has no file for
  the one named, unless that one is on the box already. A file RomM stopped
  listing before the box first saw the request fails it the same way, and
  nothing is downloaded.
  If the game is gone from RomM by the time its download ended, RomM hears
  "done" only when the files it named are on the box, and otherwise why not.
- A disc of a multi-disc game brings the whole game: the box downloads every
  disc of that set and makes their playlist, as it does when you download the
  game on the box. RomM hears about the disc it sent; cancelling that request
  in RomM stops that disc only.
- **Settings → RomM server → Install from RomM's web page** turns it off: RomM
  then stops offering the box.

### With the app closed

A game sent from RomM arrives without opening the app, once the box is paired
by scanning a code. **Settings → RomM server → Receive games with the app
closed** (on by default) turns that off.

- A small helper hears from RomM the moment a game is sent to the box, over
  the same kind of connection the app keeps open (**Hear from RomM at once**),
  and also asks every 30 seconds in case that connection can't be kept. When
  a game was sent, it starts the same background downloader that finishes
  your queue after you leave the app: the game is downloaded, checked,
  unpacked or compressed and listed in EmulationStation the same way, a disc
  comes as its whole set, and RomM hears how it went. Downloads keep to your
  download hours and speed limits, and a game being played slows them as
  usual. EmulationStation says when the game is ready.
- A Batocera service named `romm_o_cera` starts the helper with the box. The
  app adds it the first time it connects as a paired device, and it is listed
  under EmulationStation's **System Settings → Services**. Turning the
  setting off, or **Install from RomM's web page** or **Keep downloading
  after exit** off, removes it: with the last one off nothing downloads
  while the app is closed, a game sent from RomM included. If you remove
  the app by deleting its folder, the service removes itself at a start of
  the box a day or more later. On a
  system without services the helper runs from when you leave the app until
  the box restarts.
- A game sent while a game is being played waits at RomM until that game
  ends, so no download starts by itself in the middle of play (also when
  the game starts while the box is still asking RomM about what was sent).
  A download that was already running carries on.
- The helper also fetches what is added in RomM to a collection kept on
  this box (**Keep on this box**), looking every 15 minutes. It asks RomM
  about the box first each time: once RomM no longer takes the box as its
  device (unpaired there, or installs turned off), it queues nothing more.
- While the app is open the app does this itself, and the helper waits.
- The helper is small: waiting, it takes about 40 MB of memory and next to no
  processor time (one connection held open and one short request every 30
  seconds), and runs at low priority. While a game is being played it asks
  RomM nothing and holds no connection. A download
  it starts is the ordinary background download, with the same limits: if a
  game is started meanwhile, **Download speed while playing** caps it, and
  compression waits until the game ends.
- As with everything else, the box does the calling: nothing connects to it.
- With **Pause all** on, a game sent from RomM joins the queue and waits.
- A game that can't come says why on the box too, in a popup in
  EmulationStation and in the app's log: it is already on the box (a file of
  that name is there, whatever its extension), or the box has no system for it.

For this the app writes to RomM its own device record (the app's version,
and whether it takes installs) and the outcome of each install you sent. It
needs the `devices.read` and `devices.write` scopes, which the pairing asks
for.

## What the box tells RomM

Besides the installs above, the box sends RomM three more things: what you
played on it, [the saves you made](browsing-and-downloading.md#your-saves-backed-up-to-romm)
and [the screenshots you took](browsing-and-downloading.md#your-screenshots-sent-to-romm)
(the last two have a switch under Settings → Downloads). For what you
played, **Settings → RomM server → Tell RomM what I play** (on by
default) turns it off.

- After you play a game the app downloaded, RomM gets one play session for
  it: which game, when the play ended, and how long it lasted, from what
  EmulationStation counts. RomM then shows the game as last played, and the
  session among its play sessions. It goes only to your own RomM server.
- RomM itself then marks the game **Now Playing**, and a game you had marked
  Finished (or given no status) becomes Incomplete. Completed 100%, Retired
  and Never Playing are left as you set them.
- Only plays from when the setting is on count. The first time, the box only
  notes how long each game was played so far and sends nothing, so earlier
  play is never sent as one long session. Games put on the box another way
  than with this app are left out.
- The app tells RomM when it connects. With **Receive games with the app
  closed** on, the helper also tells it a few minutes after a game ends,
  without opening the app. Nothing is sent while a game is being played.
  Several plays between two looks come as one session. A multi-disc game is
  one game: its play is sent once, for its first disc.
- When RomM can't be reached, the plays wait and are sent the next time.
- It needs RomM 5.5 or newer and a token with the `roms.user.write` scope,
  which pairing by scanning a code asks for. A box paired before this version
  doesn't have it: Settings says so on the row, and pairing again by scanning
  a code turns it on. A typed token needs that scope too.

Everything else, your library, the saves already in RomM and your account, is
only ever read.

## Network and certificates

- **HTTPS** (recommended): certificates are verified by default.
- **Self-signed / private CA**: set `verify_tls` to the CA bundle's path on the
  box (best), or to `false` (encrypts, but doesn't check who you're talking to).
- **Plain HTTP** works — use an `http://` URL. The token then crosses the
  network unencrypted, which is fine on a trusted home LAN; Settings shows a
  warning so it's a conscious choice.
- **Batocera's SMB share** (`\\BATOCERA\share`, guest access by default)
  exposes all of `/userdata` — including `config.json` and this app's code —
  to anyone on your LAN. That's Batocera's design, not this app's; if your LAN
  isn't trusted, set a share password / disable the share, and keep the token
  read-only (it is, with the scopes in the [README](../README.md#1-make-a-romm-token);
  a box paired by scanning a code can also change its own device record and
  your play data: last played, play sessions, ratings and statuses) so a leak
  can't change your library.
- `user:password@` in the URL is refused: the token is the login.
- Behind an auth proxy (Authelia/Authentik forward-auth…)? The RomM API paths
  must be reachable with just the bearer token; the app reports "Not a RomM
  API response" otherwise.
