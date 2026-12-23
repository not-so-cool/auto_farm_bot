# auto_farm_bot

A screen-aware auto-farming bot for **Clash of Clans** on an Android phone, controlled from a Windows PC over ADB.

The bot watches the phone's screen in real time and recognises which game screen is showing: the home village, the battle menu, the army screen, an enemy base or the results screen. It then taps the right button for that screen, so it reacts as soon as something appears and adapts when loading takes longer or a popup shows up. In battle it deploys your army, picks event rewards, can skip bases with too little loot, and keeps track of the loot and league bonus from every attack.

> **Note:** the tap coordinates, the army deploy scripts and the reference screenshots in this repo were made for one specific phone (1440 x 3216 screen) and one army. On your setup you will most likely need to capture your own screenshots and adjust the coordinates. See [Setting it up for your phone](#setting-it-up-for-your-phone).

> **Warning: read before using**
> Automating Clash of Clans breaks Supercell's [Terms of Service](https://supercell.com/en/terms-of-service/). Using this bot can get your account **banned**. Use it at your own risk, ideally on an account you can afford to lose.
> This project is not affiliated with, endorsed or sponsored by Supercell.

---

## Features

- **Screen recognition**: matches small areas around each button against reference screenshots (OpenCV template matching), so it reacts as soon as a screen appears instead of using timed waits.
- **Fast live view of the phone**: decodes the scrcpy video stream in Python (no window), so a screen check is near-instant instead of waiting for a slow `adb screencap`. Reconnects by itself if the stream drops.
- **Works over USB or Wi-Fi** (wireless ADB).
- **Pick a Reward**: picks the in-game "Pick a Reward!" event rewards at 30% and 60% damage (can be turned off).
- **Skip poor bases** (optional): reads the enemy's Available Loot and taps *Next* until a base meets your minimums.
- **End battle at n% damage** (optional): reads the Overall Damage % during the battle and ends it as soon as it reaches your target; if it doesn't, the battle runs the usual timing.
- **Stop when storages are full** (optional): reads your gold, elixir and dark elixir on the village screen; once all (or any) of your limits are reached, it closes the game, can lock the phone, and stops.
- **Reads your army**: finds the troops, siege machine, heroes and spells on the troop bar, and repeats the troop taps as often as the troop count needs.
- **Stays out of the red area**: finds the red line around the enemy base and moves drop points outside it. Heroes or a siege machine that still didn't drop are tried again at the next best spot.
- **Smart hero drop** (optional): recognises each hero and siege machine by its picture (`screens/cards/`), finds the storages, mines, collectors and drills, and drops the heroes and siege machine on the side with the most of them. Off: they drop at the fixed points in `heroes.py` and `rapid_taps2.py`.
- **Fixes the zoom**: if your village is zoomed in, the enemy base opens zoomed in too and troops land on the red area. The bot checks the village before each attack and zooms it all the way out when needed.
- **Daily star bonus**: claims the 2-star and 5-star daily bonus chests (Claim, 4 taps on the chest, Continue).
- **Loot tracking**: reads each attack's loot and league bonus from the results screen (built-in digit recognition, no OCR library needed), and prints a session summary when you stop.
- **Auto-recovery**: if the game crashes or closes, the bot starts it again; if it is stuck on an unknown screen (a popup, "Connection lost"…) for 90 s, it restarts the game. After 3 restarts in a row without success it stops.
- **Loot log**: every attack is added as a row to `loot_log.xlsx` (date, time, enemy name, duration, gold, elixir and dark gained including the league bonus, bases skipped), with numbers spaced like in the game (`1 307 384`) and a running Total row, ready to open in Excel or Google Sheets.
- **Live settings**: edit `settings.ini` while the bot runs; changes apply without a restart.
- **Keyboard control**: `S` = stop after the current attack, `Q` = quit now.

## How it works

```
 ┌─────────┐  scrcpy video stream (H.264)  ┌───────────────────────┐
 │  Phone  │ ─────────────────────────────►│ decode frames (PyAV)  │
 │ (game)  │                               │ match screen (OpenCV) │
 │         │ ◄─────────────────────────────│ decide what to tap    │
 └─────────┘     adb shell input tap        └───────────────────────┘
```

1. **Live screen:** `scrcpy-server` is pushed to the phone and started over ADB. Its raw H.264 stream is decoded with PyAV in a background thread, so the bot always has the newest frame.
2. **Recognise the screen:** for each known screen, the area around its button is compared with the same area of a reference screenshot in `screens/` using `cv2.matchTemplate`. The first match above the threshold wins. A screen must stay the same for 0.3 s before the bot acts, so transition flashes are ignored.
3. **Act:** the bot taps that screen's button with `adb shell input tap`, then waits for the screen to change.

| Screen        | Recognised by                    | Bot taps        |
|---------------|----------------------------------|-----------------|
| Home village  | Battle button                    | Battle          |
| Battle menu   | Find a Match button              | Find a Match    |
| Army          | Attack button                    | Attack          |
| Enemy base    | End Battle button                | deploys the army (or *Next* to skip) |
| End battle    | Okay popup                       | Okay            |
| Results       | Return Home button               | Return Home (after reading the loot) |

4. **Attack:** on the enemy base, the bot runs the deploy scripts in order:
   - `rapid_taps.py`: each troop card, dropped around the base in as many loops as its count needs
   - `heroes.py`: the siege machine and heroes, on the loot side (`smart_hero_drop` off: at the points in `rapid_taps2.py` and `heroes.py`)
   - `spell.py`: each spell card
   - 4x speed, waits for the troops to reach the base (picking rewards meanwhile), then `abilities.py` (hero abilities), then ends the battle.
5. **Loot:** on the results screen it reads the "You got" numbers and the league bonus by splitting the digits into shapes and comparing them with the labelled digit images in `screens/digits/`.

## Coordinates and taps

Every button, troop slot and drop point is stored as an **(x, y) pixel coordinate** on the phone's screen. The game runs in landscape, so on a 1440 x 3216 phone the screen is 3216 wide and 1440 tall, with (0, 0) at the top-left corner.

```
(0,0) ───────────────────────────── x ──► (3216,0)
  │
  │        
  y
  ▼
(0,1440)
```

The same coordinates are used for both seeing and tapping:

- **Seeing:** each frame from the video stream is an image of exactly the screen's size (3216 x 1440 pixels), so a screen coordinate is also a pixel position in the frame. To recognise a screen, the bot cuts out the area around a button's coordinate and compares it with the same area of the reference screenshot. Loot numbers are read from fixed areas the same way.
- **Tapping:** a coordinate is turned into an ADB command that the phone runs as a touch:
  ```python
  tap(1646, 1260)                        # Return Home
  # becomes:  adb shell input tap 1646 1260
  ```
  The deploy scripts have many points (one troop is dropped on 11 points, 7 times over). Starting `adb` once per tap would be slow, so they join all taps into **one** command that the phone runs back to back:
  ```python
  points = [(1020, 77), (707, 310), (260, 652)]
  command = " ; ".join(f"input tap {x} {y}" for x, y in points)
  # adb shell "input tap 1020 77 ; input tap 707 310 ; input tap 260 652"
  ```

**Finding coordinates on your phone:** turn on *Developer options → Pointer location*. The phone then shows the x/y of your finger at the top of the screen. Hold the phone in landscape with the game open, touch the button or drop point and note the numbers. Alternatively, take a screenshot and read the pixel position in any image editor.

## Requirements

### Hardware
- A **Windows** PC (the bot uses `msvcrt` for keys and `adb.exe`).
- An **Android** phone with Clash of Clans, connected by USB or Wi-Fi.
- The included coordinates are for a **1440 x 3216** screen (game in landscape). Other resolutions need new coordinates and new reference screenshots (see [Setting it up for your phone](#setting-it-up-for-your-phone)).

### Software

| What | Why | Get it |
|------|-----|--------|
| Python 3.10+ | runs the bot | [python.org/downloads](https://www.python.org/downloads/) (tick **"Add python.exe to PATH"** when installing) |
| opencv-python | screen recognition | `pip install opencv-python` |
| numpy | image arrays | `pip install numpy` |
| av (PyAV) | decodes the phone's video stream | `pip install av` |
| colorama | coloured console output | `pip install colorama` |
| openpyxl | writes the Excel loot log | `pip install openpyxl` |
| winrt-Windows.Media.Ocr (+ 5 helper packages, see `requirements.txt`) | reads enemy names with Windows' built-in OCR (optional) | `pip install -r requirements.txt` |
| scrcpy **v3.3.1** (only `adb.exe`, `AdbWinApi.dll`, `AdbWinUsbApi.dll`, `scrcpy-server`) | ADB and the screen stream | [scrcpy v3.3.1 release](https://github.com/Genymobile/scrcpy/releases/tag/v3.3.1) (download `scrcpy-win64-v3.3.1.zip`) |

> The `scrcpy-server` version must be exactly **3.3.1**: it has to match `SCRCPY_VERSION` in `auto_farm_bot.py`.

## Installation

1. **Clone the repo**
   ```powershell
   git clone https://github.com/not-so-cool/auto_farm_bot.git
   cd auto_farm_bot
   ```

2. **Install the Python libraries**
   ```powershell
   pip install -r requirements.txt
   ```

3. **Add the scrcpy files.** Download `scrcpy-win64-v3.3.1.zip` from the [scrcpy release page](https://github.com/Genymobile/scrcpy/releases/tag/v3.3.1), unzip it, and copy these four files into the `auto_farm_bot` folder:
   ```
   adb.exe
   AdbWinApi.dll
   AdbWinUsbApi.dll
   scrcpy-server
   ```

4. **Enable USB debugging on the phone:** Settings → About phone → tap *Build number* 7 times → back to Settings → Developer options → turn on **USB debugging**. ([Android guide](https://developer.android.com/studio/debug/dev-options))

5. **Connect the phone** and check that ADB sees it:
   ```powershell
   .\adb.exe devices
   ```
   Accept the "Allow USB debugging?" prompt on the phone. The phone should be listed as `device`.

6. **Capture your home screen.** The repo does not include a home-village screenshot (it would show the author's player name). Open Clash of Clans on your home village (landscape) and run:
   ```powershell
   python auto_farm_bot.py capture home
   ```
   If your phone's resolution or game layout differs, capture all screens instead with `python auto_farm_bot.py capture` (see [Setting it up for your phone](#setting-it-up-for-your-phone)).

### Wireless (optional)

Android 11+ can use **Wireless debugging** (Developer options → Wireless debugging). Pair once, then connect:
```powershell
.\adb.exe pair <phone-ip>:<pairing-port>
.\adb.exe connect <phone-ip>:<port>
```
Use **either** USB **or** Wi-Fi, not both at once: with two connections ADB sees two devices and the bot's commands fail.

## Usage

Open Clash of Clans on the phone (home village, landscape), then start the bot:

```powershell
.\run_auto_farm_bot.bat
```
or
```powershell
python auto_farm_bot.py
```

The `.bat` checks the phone connection first, and when the bot stops it asks **R** to run again or **Q** to quit.

| Key | Action |
|-----|--------|
| `S` | stop after the current attack (press again to cancel) |
| `Q` | quit immediately |

Example output:
```
  Attack 2 ─────────────────────────────────
     Attack started
     Reward picked
     Battle ended
     Done in 43.8s
     Loot   Gold +    482,944   Elixir +    383,656   Dark +    4,613
     Bonus  Gold +    401,800   Elixir +    401,800   Dark +    2,940
     Total  Gold +    884,744   Elixir +    785,456   Dark +    7,553
```

### Other commands

```powershell
python auto_farm_bot.py check            # live view of which screen the bot thinks it is on (for tuning)
python auto_farm_bot.py capture          # take new reference screenshots, one per screen
python auto_farm_bot.py capture results  # re-take just one screen
python test_auto_farm_bot.py             # offline tests (no phone needed)
```

## Settings

All everyday settings are in `settings.ini`. You can edit and save it **while the bot is running**; it prints `Settings updated` and uses the new values from its next step.

```ini
[auto_farm_bot]
open_game = on          ; open the game when the bot starts (off = wait until you open it)
pick_reward = on        ; pick "Pick a Reward!" event rewards (turn off when the event ends)
skip_poor_bases = off   ; skip bases with too little Available Loot (each Next costs gold)
loot_rule = any         ; all = every minimum must be met, any = one is enough
min_gold = 0            ; 0 = ignore this resource
min_elixir = 0
min_dark = 8,000
max_skips = 15          ; after this many Nexts in a row, attack anyway
end_on_damage = on      ; end the battle early once Overall Damage reaches end_at_damage %
end_at_damage = 50
smart_hero_drop = on    ; recognise the heroes and siege machine and drop them on the loot side (off = fixed points)
stop_when_full = on     ; stop and close the game once the storages reach these limits
full_rule = all         ; all = every limit must be reached, any = one is enough
full_gold = 31,000,000  ; your storage limits, raise them after an upgrade (0 = ignore)
full_elixir = 31,000,000
full_dark = 500,000
lock_when_full = on     ; also lock the phone when that happens
```

If a value is invalid, the bot prints a warning and keeps the previous settings.

Technical values (tap coordinates, screen areas, recognition thresholds, timings) are constants at the top of `auto_farm_bot.py`. Changing those needs a restart.

## Project structure

```
auto_farm_bot/
├── auto_farm_bot.py        main bot: screen stream, recognition, attack loop, loot reading
├── run_auto_farm_bot.bat   launcher (checks the phone, then R to run again / Q to quit)
├── settings.ini            your settings (live reload)
├── loot_log.xlsx           your attack history (created on the first attack, not in the repo)
├── requirements.txt        Python libraries
├── test_auto_farm_bot.py   offline tests
├── install_ocr_languages.ps1  optional: Windows OCR languages for non-Latin enemy names
├── rapid_taps.py           deploy the troops
├── rapid_taps2.py          the siege machine's fixed drop point
├── heroes.py               deploy the siege machine and heroes
├── spell.py                drop spells
├── abilities.py            activate hero abilities
├── screens/                reference screenshots for each screen (capture home.png yourself), reward banner, digit images, test images
│   ├── cards/              pictures of the hero (hero_*) and siege machine (siege_*) cards
│   ├── digits/             labelled digit shapes for reading loot numbers
│   └── loot/               pictures of storages, mines, collectors and drills, at half size
└── (adb.exe, AdbWinApi.dll, AdbWinUsbApi.dll, scrcpy-server: from the scrcpy release, not in the repo)
```

## Setting it up for your phone

The bot taps fixed screen positions, so everything below must match your phone and army.

- **Check recognition:** run `python auto_farm_bot.py check` and open each game screen. If a screen isn't recognised, capture it with `python auto_farm_bot.py capture <screen>` (`home`, `battle_menu`, `army`, `end_confirm`, `battle`, `results`).
- **Different screen resolution:** take new reference screenshots with `python auto_farm_bot.py capture`, and update the tap coordinates in `auto_farm_bot.py` (`SCREENS`, `NEXT_TAP`, `REWARD_TAP`, …) and in the deploy scripts. The loot-reading areas (`LOOT_ROWS`, `AVAIL_ROWS`, `BONUS_AREA`) also need adjusting.
- **Different army:** the cards are found by themselves. To change where things drop, edit the points in `rapid_taps.py`, `spell.py` and, with `smart_hero_drop` off, `heroes.py` and `rapid_taps2.py`.

## Troubleshooting

| Problem | Fix |
|---------|-----|
| `No phone found` | Check the cable / Wi-Fi connection and run `.\adb.exe devices`. Accept the debugging prompt on the phone. |
| `more than one device` | Disconnect either USB or Wi-Fi. |
| `Could not start the scrcpy video stream` | Make sure `scrcpy-server` is version 3.3.1 and is in the bot folder. |
| Bot stays on a screen and does nothing | Run `python auto_farm_bot.py check` to see the match scores. After 30 s on an unknown screen the bot saves `unknown_*.png` so you can see what it was looking at. |
| Enemy names blank or slightly wrong | Names are read with Windows OCR, which needs an OCR language installed (English comes with English Windows). The game font makes some letters ambiguous (`o`/`0`, upper/lower case), and names in other alphabets need that OCR language installed: run `install_ocr_languages.ps1` (Arabic, Russian, Chinese, Japanese, Korean; asks for admin rights) or add the language in Windows Settings → Time & language → Language. The bot uses every installed OCR language and keeps the reading in the matching alphabet. |
| `loot_log.xlsx not updated` | The file is open in Excel, which locks it. Close it; the missed rows are written after the next attack. |
| Bot keeps restarting the game | Something the bot doesn't recognise stays on screen. Check the saved `unknown_*.png` in `screens/`. Note: if you log in on another device, the restart takes the session back from it, so stop the bot first. |
| Smart hero drop misses a building | It doesn't know that level yet: cut out the middle of the building (60x68 px), shrink it to 30x34 and save it as `screens/loot/<kind>_<number>.png` (`gold`, `elixir`, `dark`, `mine`, `collector`, `drill`). |
| Loot numbers look wrong | Compare with `screens/last_results.png`, which the bot saves on every results screen. |

## Credits

- [scrcpy](https://github.com/Genymobile/scrcpy) by Genymobile (Apache 2.0): screen streaming server
- [Android SDK Platform-Tools](https://developer.android.com/tools/releases/platform-tools) (ADB)
- [OpenCV](https://opencv.org/), [NumPy](https://numpy.org/), [PyAV](https://github.com/PyAV-Org/PyAV), [colorama](https://github.com/tartley/colorama)
