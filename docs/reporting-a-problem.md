# Reporting a problem

File it with the [problem form](https://github.com/fraygox/romm-o-cera/issues/new?template=problem.yml):
it asks for what this page describes. Three things make a report answerable:
what you did and what happened, the version, and the app's log. One problem
per report is easiest to follow and to close when it's fixed.

## The version

**Settings** shows it (`v0.12.3`; a nightly build adds its date and commit)
with its date at the foot of the column at the right, under the app's name;
the **Updates** row in Settings › Updates names it too. If you can't get that far, say which
release you installed.

## The log

The app and its download and compression workers write one file on the box:

```
/userdata/system/romm-browser/romm-browser.log
```

Older lines are in `romm-browser.log.1` … `.9` beside it (a new file starts
every 10 MB). To get it off the box, pick one:

- **Network share:** open `\\BATOCERA\share\system\romm-browser\` from a PC
  (on a Mac or Linux: `smb://batocera/share/system/romm-browser/`) and copy
  `romm-browser.log`.
- **SSH** (user `root`, password `linux` unless you changed it):
  ```sh
  scp root@batocera:/userdata/system/romm-browser/romm-browser.log .   # or the box's IP address
  ```

Make the problem happen first, then copy the file, so the log holds it. Read
it over before you post it: it names your games and the files they were
saved as. Remove what you don't want public.

**Never post `config.json`** from that folder: it holds your RomM token.

## A controller that does the wrong thing

Start the app with the controller connected, press the buttons that
misbehave, leave the app (or copy the log while it's open) and send the log.
Each start, and each time a controller is plugged in or taken away, writes
lines like these:

```
pads: Batocera has mappings for 257
pad: Steam Deck [03000000de2800000512000011010000] 24 buttons, 6 axes, 2 hats: mapped
```

The first line counts the controllers Batocera ships or holds a mapping for
(a few hundred), not the ones connected. Each `pad:` line is one connected
controller: its name, its ID, what it has, and how the app reads it.

- **`mapped`**: the app reads the pad through Batocera's mapping for it. A
  wrong button is wrong in that mapping: map the pad again in EmulationStation
  (**Main menu → Controller & Bluetooth settings → Controller mapping**) and
  start the app again. If it's right in EmulationStation and wrong here, say
  which buttons do what.
- **`no mapping, guessed as …`**: Batocera has no mapping under that ID, so
  the app guessed the buttons by number. Mapping the pad in EmulationStation
  gives it one.
- **`pads: Batocera has mappings for 0`**: the app couldn't read
  EmulationStation's `es_input.cfg` at all.

Say also what the pad is (make and model, USB or Bluetooth, or the handheld
it's built into) and your Batocera version (the last line of
EmulationStation's **Main menu**).
A keyboard and the touch screen keep working while a controller doesn't
([Controls](controls.md)).

## A download, a conversion or a game that won't start

Send the log from after it went wrong, with the game's system and file type
(`.zip`, `.chd`, `.iso`…), and what Activity or the game's page said. For a
game that downloads but won't start in its emulator, say whether it starts
when you copy the same file to the box by hand.

## Deleting games or freeing up space

Send the log, which system (folder) it was, and the list of the files in that
folder after it went wrong, so it's clear what was left and why. Over SSH:

```sh
ssh root@batocera 'ls -laR /userdata/roms/fbneo' > fbneo-files.txt   # the folder's name in place of fbneo
```

Or open `\\BATOCERA\share\roms\` from a PC and take a screenshot of the
folder. The file names name your games: remove what you don't want public.

## A screen that looks wrong

A photo or screenshot, your screen's resolution, and the theme
(**Settings → Appearance → Theme**). Say whether it also looks wrong with
**Draw with the GPU** (**Settings → Performance**) off, after starting the app again. If the
screen stays black, so you can't get to Settings, turn it off over SSH with the app closed:

```sh
ssh root@batocera "python3 -c \"import json; p='/userdata/system/romm-browser/config.json'; c=json.load(open(p)); c['gpu']=False; json.dump(c, open(p, 'w'), indent=1)\""
```

## The app is slow

Select **Settings → Performance → Record a profile**, go to the slow screen and use
it for ten seconds. Send the file it names: it holds times and the app's own
function names, nothing about your server or games.
