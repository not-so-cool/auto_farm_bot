"""Screen-aware version of bot.py.

Instead of fixed sleeps between menu taps, it watches the phone's screen live
(scrcpy video stream decoded in Python, no window), works out which screen
the game is on, and taps that screen's button.

  python auto_farm_bot.py capture          # save one reference screenshot per screen (do this once)
  python auto_farm_bot.py capture results  # re-capture just one screen
  python auto_farm_bot.py check            # live view of what the bot thinks it sees (for tuning)
  python auto_farm_bot.py                  # run the bot  (S = stop after this attack, Q = quit now)
"""
import asyncio
import atexit
import configparser
import msvcrt
import math
import os
import re
import runpy
import socket
import struct
import subprocess
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime

import av
import cv2
import numpy as np
from openpyxl import Workbook, load_workbook
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter
try:  # Windows' built-in OCR, for enemy names; the bot works without it (names are left blank)
    from winrt.windows.graphics.imaging import BitmapPixelFormat, SoftwareBitmap
    from winrt.windows.globalization import Language
    from winrt.windows.media.ocr import OcrEngine
    from winrt.windows.storage.streams import DataWriter
    _ocr_langs = [lang.language_tag for lang in OcrEngine.available_recognizer_languages]
except ImportError:
    _ocr_langs = []
from colorama import Fore, Style, just_fix_windows_console

just_fix_windows_console()
DIM, BOLD, RESET = Style.DIM, Style.BRIGHT, Style.RESET_ALL
GOLD, ELIXIR, DARK = Fore.YELLOW, Fore.LIGHTMAGENTA_EX, Fore.BLUE


def say(msg, color=""):
    print(f"{color}{msg}{RESET}", flush=True)

HERE = os.path.dirname(os.path.abspath(__file__))
SCREENS_DIR = os.path.join(HERE, "screens")
ADB = os.path.join(HERE, "adb.exe")

MATCH_THRESHOLD = 0.8   # raise if it confuses screens, lower if it misses them
BOX_W, BOX_H = 300, 180  # area around each button used to recognise the screen
SEARCH_PAD = 40          # how far (px) the button may drift and still be found
UNKNOWN_SAVE_AFTER = 30  # seconds on an unknown screen before saving a screenshot
STABLE_FOR = 0.3         # a screen must hold this long before the bot acts on it
GAME = "com.supercell.clashofclans"
RESTART_AFTER = 90      # seconds on unknown screens before the game is restarted
MAX_RESTARTS = 3        # restarts in a row that don't get back to a known screen, then the bot stops
LOG_FILE = os.path.join(HERE, "loot_log.xlsx")  # one row per attack
END_GRACE = 5            # seconds after tapping Okay on End Battle during which the battle screen is ignored

#///////////////////////////////////# PICK A REWARD (in-game event, from bot1.py)

PICK_REWARD = True       # set in settings.ini (these values are only used if it is missing)
REWARD_LOOK = (1605, 246)  # center of the "Pick a Reward!" banner text (screens/reward.png)
REWARD_TAP = (1676, 900)   # the reward to pick (same as bot1's temp.py)
REWARD_THRESHOLD = 0.7     # same as bot1
REWARD_TIMEOUT = 60        # give up waiting for the banner after this many seconds

#///////////////////////////////////# SKIP POOR BASES

# set in settings.ini (these values are only used if it is missing)
SKIP_POOR_BASES = True
LOOT_RULE = "any"
MIN_GOLD = 0
MIN_ELIXIR = 0
MIN_DARK = 2_000
MAX_SKIPS = 15
END_ON_DAMAGE = False
END_AT_DAMAGE = 50
STOP_WHEN_FULL = False
FULL_RULE = "all"
FULL = {"gold": 0, "elixir": 0, "dark": 0}
LOCK_WHEN_FULL = False
OPEN_GAME = True
SMART_HERO_DROP = False

SETTINGS_FILE = os.path.join(HERE, "settings.ini")
_settings_mtime = None


def load_settings(path=None):
    """Re-read settings.ini if it changed since the last read. True if new settings were applied;
    a broken file is reported and the previous settings are kept."""
    global _settings_mtime, PICK_REWARD, SKIP_POOR_BASES, LOOT_RULE, MIN_GOLD, MIN_ELIXIR, MIN_DARK, MAX_SKIPS
    global END_ON_DAMAGE, END_AT_DAMAGE, STOP_WHEN_FULL, FULL_RULE, FULL, LOCK_WHEN_FULL, OPEN_GAME, SMART_HERO_DROP
    path = path or SETTINGS_FILE
    try:
        mtime = os.path.getmtime(path)
    except OSError:
        return False
    if mtime == _settings_mtime:
        return False
    _settings_mtime = mtime
    try:
        cfg = configparser.ConfigParser()
        cfg.read(path, encoding="utf-8")
        num = lambda key, **kw: int(cfg.get("auto_farm_bot", key, **kw).replace(",", "").replace("_", ""))
        new = (cfg.getboolean("auto_farm_bot", "pick_reward"), cfg.getboolean("auto_farm_bot", "skip_poor_bases"),
               cfg.get("auto_farm_bot", "loot_rule").strip().lower(),
               num("min_gold"), num("min_elixir"), num("min_dark"), num("max_skips"))
        if new[2] not in ("all", "any"):
            raise ValueError("loot_rule must be all or any")
        if min(new[3:]) < 0:
            raise ValueError("numbers can't be negative")
        # newer settings: older settings.ini files don't have them yet
        damage = (cfg.getboolean("auto_farm_bot", "end_on_damage", fallback=False),
                  int(cfg.get("auto_farm_bot", "end_at_damage", fallback="50").strip().rstrip("%")))
        if not 1 <= damage[1] <= 100:
            raise ValueError("end_at_damage must be 1-100")
        full = (cfg.getboolean("auto_farm_bot", "stop_when_full", fallback=False),
                cfg.get("auto_farm_bot", "full_rule", fallback="all").strip().lower(),
                {k: num(f"full_{k}", fallback="0") for k in ("gold", "elixir", "dark")},
                cfg.getboolean("auto_farm_bot", "lock_when_full", fallback=False))
        open_game = cfg.getboolean("auto_farm_bot", "open_game", fallback=True)
        smart_drop = cfg.getboolean("auto_farm_bot", "smart_hero_drop", fallback=False)
        if full[1] not in ("all", "any"):
            raise ValueError("full_rule must be all or any")
        if min(full[2].values()) < 0:
            raise ValueError("numbers can't be negative")
    except (ValueError, configparser.Error) as e:
        say(f"     ! settings.ini not applied ({e}), keeping the previous settings", Fore.YELLOW)
        return False
    PICK_REWARD, SKIP_POOR_BASES, LOOT_RULE, MIN_GOLD, MIN_ELIXIR, MIN_DARK, MAX_SKIPS = new
    END_ON_DAMAGE, END_AT_DAMAGE = damage
    STOP_WHEN_FULL, FULL_RULE, FULL, LOCK_WHEN_FULL = full
    OPEN_GAME, SMART_HERO_DROP = open_game, smart_drop
    return True

NEXT_TAP = (2840, 1000)                      # Next button on the scouting screen
NEXT_COST_AREA = (2800, 1035, 2960, 1085)    # x0, y0, x1, y1 of the "1800" under Next
AVAIL_ROWS = {"gold": 202, "elixir": 282, "dark": 366}  # y center of each "Available Loot" number
AVAIL_X = (272, 720)                         # the numbers start just right of the icons
STORAGE_ROWS = {"gold": 77, "elixir": 174, "dark": 273}  # y center of each storage number on the village screen
STORAGE_X = (2700, 2960)                     # the numbers end just left of the icons

# screen name -> (button to tap on that screen, description for capture)
# The area around that button is what identifies the screen.
# Order matters: the first screen that matches wins, so popups go before the screen behind them.
SCREENS = {
    "star_bonus":  ((1608, 1134), "STAR BONUS RECEIVED popup (5-star daily bonus, Claim visible)"),
    "daily_bonus": ((1576, 720),  "DAILY BONUS chest (on the table, next to a bowl)"),
    "reward_continue": ((1579, 1275), "DAILY BONUS reward (Continue visible)"),
    "home":        ((305, 1302),  "HOME village (Battle button visible)"),
    "battle_menu": ((554, 1026),  "BATTLE MENU (Find a Match button visible)"),
    "army":        ((2697, 1294), "ARMY screen (Attack button visible)"),
    "end_confirm": ((1809, 882),  "END BATTLE confirm popup (Okay visible)"),
    "battle":      ((403, 1087),  "ENEMY BASE loaded, before deploying (End Battle visible)"),
    "results":     ((1646, 1260), "RESULTS screen (Return Home visible)"),
}

# Screens recognised by a tighter box than BOX_W x BOX_H around the tap point: (center x, center y, w, h).
# battle: just the End Battle button, so the enemy base behind it doesn't change the score.
LOOK = {
    "battle": (325, 1075, 280, 80),
    "star_bonus": (1608, 1134, 380, 120),       # the Claim button
    "daily_bonus": (2770, 650, 440, 260),       # the bowl on the table: the chest and the rolling pins change with every tap
    "reward_continue": (1579, 1275, 440, 130),  # the Continue button
}


#///////////////////////////////////# LOOT (read off the results screen)

LOOT_ROWS = {"gold": 662, "elixir": 757, "dark": 852}  # y center of each "You got" number
LOOT_X = (1250, 1668)     # the numbers are right-aligned just left of the resource icons
BONUS_AREA = (2050, 560, 2470, 1000)  # x0, y0, x1, y1: league bonus panel right of "You got"
BONUS_WAIT = 3            # the bonus appears after "You got" finishes counting; give up after this long
DEFEAT_LOOK = (1605, 415, 320, 80)  # the "Defeat" word on the results banner (a loss gets no league bonus)
DIGITS_DIR = os.path.join(SCREENS_DIR, "digits")  # labelled digit shapes, file name starts with the digit
DIGIT_SIZE = (20, 28)


def region(name):
    x, y = SCREENS[name][0]
    return LOOK.get(name, (x, y, BOX_W, BOX_H))


#///////////////////////////////////# ADB

def tap(x, y):
    subprocess.run([ADB, "shell", "input", "tap", str(x), str(y)], stdin=subprocess.DEVNULL)


def game_running():
    # pidof exits non-zero when the game isn't running (or the phone is gone)
    return subprocess.run([ADB, "shell", "pidof", GAME], capture_output=True, stdin=subprocess.DEVNULL).returncode == 0


def close_game():
    subprocess.run([ADB, "shell", "am", "force-stop", GAME], capture_output=True, stdin=subprocess.DEVNULL)


def lock_phone():
    # SLEEP, not POWER: POWER would turn a dark screen back on
    subprocess.run([ADB, "shell", "input", "keyevent", "KEYCODE_SLEEP"], capture_output=True, stdin=subprocess.DEVNULL)


def start_game():
    """Open the game, or bring it to the front if it is already open."""
    subprocess.run([ADB, "shell", "monkey", "-p", GAME, "-c", "android.intent.category.LAUNCHER", "1"],
                   capture_output=True, stdin=subprocess.DEVNULL)


def restart_game():
    close_game()
    start_game()


_unsaved_rows = []  # attacks kept while loot_log.xlsx can't be saved (e.g. open in Excel)
DAY_SHADE = "FFE2EFDA"  # "Day total" rows
SESSION_SHADE = "FFE7E6E6"  # every other session's rows get this fill, so sessions are easy to tell apart
_shade_session = None  # this run's rows shaded? Decided at the first save: the opposite of the last row

# numbers with spaces like in game (1 307 384), whatever the Windows region setting
SPACED = r"[>=1000000]#\ ###\ ###\ ###;[>=1000]#\ ###;0"
# header, column width, number format, header colour
LOG_COLUMNS = [
    ("Date", 12, "yyyy-mm-dd", "D9D9D9"), ("Time", 10, "hh:mm:ss", "D9D9D9"), ("Enemy", 20, "@", "D9D9D9"),
    ("Duration", 10, "m:ss", "D9D9D9"),
    ("Gold", 13, SPACED, "FFE699"), ("Elixir", 13, SPACED, "F4B6E4"), ("Dark", 11, SPACED, "B4C6E7"),
    ("Bases skipped", 14, "0", "D9D9D9"),
]


def _new_log():
    wb = Workbook()
    ws = wb.active
    ws.title = "Attacks"
    ws.append([c[0] for c in LOG_COLUMNS])
    for i, (_, width, _, color) in enumerate(LOG_COLUMNS, 1):
        cell = ws.cell(1, i)
        cell.font = Font(bold=True)
        cell.fill = PatternFill("solid", fgColor=color)
        cell.alignment = Alignment(horizontal="center")
        ws.column_dimensions[get_column_letter(i)].width = width
    ws.freeze_panes = "A2"
    return wb


def _day(v):
    return v.date() if isinstance(v, datetime) else v  # dates read back from the file come as datetimes


def _summary_row(ws, row, label, first, last, note=None, shade=None):
    """Bold row of SUBTOTALs over rows first..last (Time and Enemy are left out; Enemy gets note)."""
    ws.cell(row, 1, label)
    for i, (head, _, fmt, _) in enumerate(LOG_COLUMNS, 1):
        cell = ws.cell(row, i)
        if head == "Enemy":
            cell.value = note
        elif i > 1 and head != "Time":
            col = get_column_letter(i)
            cell.value = f"=SUBTOTAL(9,{col}{first}:{col}{last})"
        cell.font = Font(bold=True)
        cell.number_format = "[h]:mm:ss" if head == "Duration" else fmt
        cell.fill = PatternFill("solid", fgColor=shade) if shade else PatternFill()


def log_attack(when, enemy, seconds, loot, skipped, path=None):
    """Add one attack (loot + league bonus) to loot_log.xlsx, above the Total row."""
    path = path or LOG_FILE
    _unsaved_rows.append([when.date(), when.time().replace(microsecond=0), enemy, seconds / 86400,
                          *(loot[k] for k in LOOT_ROWS), skipped])
    try:
        wb = load_workbook(path) if os.path.exists(path) else _new_log()
        ws = wb.active
        global _shade_session
        for r in range(ws.max_row, 1, -1):  # summary rows are rebuilt below
            if ws.cell(r, 1).value in ("Total", "Day total"):
                ws.delete_rows(r)
        if _shade_session is None:
            _shade_session = ws.max_row > 1 and ws.cell(ws.max_row, 1).fill.fgColor.rgb != SESSION_SHADE
        for row in _unsaved_rows:
            ws.append(row)
            for i, (_, _, fmt, _) in enumerate(LOG_COLUMNS, 1):
                ws.cell(ws.max_row, i).number_format = fmt
                if _shade_session:
                    ws.cell(ws.max_row, i).fill = PatternFill("solid", fgColor=SESSION_SHADE)
        # a "Day total" row under each day's attacks, top down: inserting a row moves the rows below
        # but not their formulas, so each one is written only once nothing above it will move again.
        # SUBTOTAL, not SUM: the grand Total's SUBTOTAL then skips the day totals instead of counting them twice.
        first = 2
        while first <= ws.max_row:
            last = first
            while last < ws.max_row and _day(ws.cell(last + 1, 1).value) == _day(ws.cell(first, 1).value):
                last += 1
            ws.insert_rows(last + 1)
            _summary_row(ws, last + 1, "Day total", first, last, f"{last - first + 1} attacks", DAY_SHADE)
            first = last + 2
        _summary_row(ws, ws.max_row + 1, "Total", 2, ws.max_row)
        wb.save(path + ".tmp")  # write a copy, then swap it in: a stop mid-save can't break the log
        os.replace(path + ".tmp", path)
        _unsaved_rows.clear()
    except Exception as e:  # locked by Excel, or a damaged file: keep the rows, never overwrite
        reason = e.strerror if isinstance(e, OSError) and e.strerror else str(e) or type(e).__name__
        say(f"     ! loot_log.xlsx not updated ({reason}). Close it if it's open in Excel; "
            f"{len(_unsaved_rows)} attack(s) will be added next time", Fore.YELLOW)


def run_helper(name, *args):
    """Run a tap script (args: drop points as x,y and/or the x of cards to tap); keeps reading the damage meanwhile. Returns the damage % (and stops the
    script) if end_on_damage's target is reached while it runs, else None."""
    # helpers call plain "adb"; put this folder first on PATH so they find our adb.exe
    env = {**os.environ, "PATH": HERE + os.pathsep + os.environ.get("PATH", "")}
    proc = subprocess.Popen([sys.executable, os.path.join(HERE, name), *map(str, args)], cwd=HERE, env=env, stdin=subprocess.DEVNULL)
    while proc.poll() is None:
        if damage := damage_reached(screenshot()):
            proc.kill()
            proc.wait()
            return damage
        time.sleep(0.1)  # next read on a newer frame, so two reads in a row aren't the same frame
    return None


#///////////////////////////////////# LIVE SCREEN (scrcpy video stream, no window)

SCRCPY_VERSION = "3.3.1"   # must match the scrcpy-server file in this folder
STREAM_PORT = 27199
PHONE_JAR = "/data/local/tmp/auto_farm_bot-scrcpy-server.jar"

_latest = None   # newest decoded frame
_server = None   # adb shell process running scrcpy-server on the phone
_control = None  # socket for multi-finger touches (adb input can only do one finger)
_alive = False   # False until connected, and again if the stream drops (then screenshot() reconnects)


def _decode(sock, data):
    global _latest, _alive
    codec = av.CodecContext.create("h264", "r")
    try:
        while data:
            try:
                for packet in codec.parse(data):
                    for frame in codec.decode(packet):
                        _latest = frame
            except av.error.InvalidDataError:
                pass  # a damaged packet only costs one frame
            data = sock.recv(1 << 16)
    except OSError:
        pass
    # never let the bot act on the last frozen frame
    _latest, _alive = None, False
    say("     ! Phone screen stream dropped, reconnecting...", Fore.YELLOW)


def _stop_stream():
    if _server is None:
        return  # never started here: leave the port alone, another copy of the bot may be using it
    if _server.poll() is None:
        _server.kill()
    subprocess.run([ADB, "forward", "--remove", f"tcp:{STREAM_PORT}"], capture_output=True, stdin=subprocess.DEVNULL)


atexit.register(_stop_stream)


def start_stream():
    global _server, _alive, _control
    _stop_stream()  # clear a dropped stream's leftovers
    subprocess.run([ADB, "push", os.path.join(HERE, "scrcpy-server"), PHONE_JAR], capture_output=True, check=True, stdin=subprocess.DEVNULL)
    subprocess.run([ADB, "forward", f"tcp:{STREAM_PORT}", "localabstract:scrcpy"], capture_output=True, check=True, stdin=subprocess.DEVNULL)
    _server = subprocess.Popen(
        [ADB, "shell", f"CLASSPATH={PHONE_JAR}", "app_process", "/", "com.genymobile.scrcpy.Server", SCRCPY_VERSION,
         "tunnel_forward=true", "audio=false", "control=true", "clipboard_autosync=false", "power_on=false", "cleanup=false",
         "raw_stream=true", "send_dummy_byte=true", "video_codec=h264", "max_size=0", "max_fps=30"],
        stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)

    # adb accepts the connection before the server is listening, so retry until the server's first (dummy) byte
    for _ in range(50):
        time.sleep(0.1)
        sock = socket.create_connection(("127.0.0.1", STREAM_PORT))
        if sock.recv(1):
            _control = socket.create_connection(("127.0.0.1", STREAM_PORT))  # video starts once this is open too
            first = sock.recv(1 << 16)
            _alive = True
            threading.Thread(target=_decode, args=(sock, first), daemon=True).start()
            say("  Phone screen connected", Fore.GREEN)
            return
        sock.close()
    sys.exit("[STREAM] Could not start the scrcpy video stream. Is the phone connected? (adb devices)")


def screenshot(fmt="gray"):
    """Newest frame of the phone screen, at the phone's full resolution; fmt "bgr24" for colour."""
    if not _alive:
        start_stream()
    end = time.time() + 5
    while _latest is None and time.time() < end:
        time.sleep(0.01)
    if _latest is None:
        say("  ! No video frames yet", Fore.RED)
        return None
    return _latest.to_ndarray(format=fmt)


#///////////////////////////////////# VILLAGE ZOOM

# The enemy base opens zoomed in when the village was, and the taps then land on the red area.
# How far out a village goes depends on its scenery (3x further on one than on another), so only fully zoomed out is safe.
MAX_ZOOM = 1.03  # fully zoomed out again measures 1.000
_sift = cv2.SIFT_create(3000)
_zoomed_out = None  # features of the village fully zoomed out, taken at the first village screen of each run


def pinch_out():
    """Two fingers moving together, on the village."""
    def touch(action, gap):
        for finger, x in enumerate((1608 - gap, 1608 + gap)):
            _control.sendall(struct.pack(">BBqiiHHHii", 2, action, finger, x, 650, 3216, 1440, 0 if action == 1 else 0xFFFF, 0, 0))
    try:
        touch(0, 700)                      # 0 = down, 2 = move, 1 = up
        for gap in range(660, 119, -36):
            touch(2, gap)
            time.sleep(0.016)
        touch(1, 120)
    except OSError:
        pass  # connection dropped: screenshot() reconnects, and the zoom is checked again before the next attack
    time.sleep(0.6)  # the zoom settles


def village_features(img):
    return _sift.detectAndCompute(cv2.resize(img[180:1060, 480:2480], None, fx=0.5, fy=0.5, interpolation=cv2.INTER_AREA), None)


def village_zoom(img, ref):
    """How zoomed in the village is compared to ref (fully zoomed out = 1.0); None if too close to tell."""
    (ref_pts, ref_desc), (pts, desc) = ref, village_features(img)
    if ref_desc is None or desc is None:
        return None
    pairs = [m for m in cv2.BFMatcher().knnMatch(desc, ref_desc, k=2) if len(m) == 2]
    good = [a for a, b in pairs if a.distance < 0.75 * b.distance]
    if len(good) < 20:
        return None
    M, inliers = cv2.estimateAffinePartial2D(np.float32([ref_pts[m.trainIdx].pt for m in good]),
                                             np.float32([pts[m.queryIdx].pt for m in good]), ransacReprojThreshold=4)
    return float(np.hypot(M[0, 0], M[1, 0])) if M is not None and inliers.sum() >= 20 else None


def zoom_ok():
    img = screenshot()
    zoom = village_zoom(img, _zoomed_out) if img is not None else None
    return zoom is not None and zoom <= MAX_ZOOM


def zoom_all_out():
    for _ in range(3):  # enough from the closest zoom
        pinch_out()


def fix_zoom():
    """If the village is zoomed in too far, zoom it all the way out. Call on the village screen."""
    global _zoomed_out
    if _zoomed_out is None:
        zoom_all_out()
        img = screenshot()
        if img is not None:
            _zoomed_out = village_features(img)
        return
    for _ in range(3):
        if zoom_ok():
            return
        pinch_out()
    img = screenshot()
    if img is None or village_zoom(img, _zoomed_out) is None:
        say("  ! Could not confirm the village zoom, attacking anyway", Fore.RED)
    else:
        _zoomed_out = village_features(img)  # after a battle the game stops a bit closer (1.09): from now on that is fully out


#///////////////////////////////////# SCREEN RECOGNITION

def crop(img, x, y, bw, bh, pad=0):
    h, w = img.shape[:2]
    x0, y0 = max(0, x - bw // 2 - pad), max(0, y - bh // 2 - pad)
    x1, y1 = min(w, x + bw // 2 + pad), min(h, y + bh // 2 + pad)
    return img[y0:y1, x0:x1]


def load_templates(folder=SCREENS_DIR):
    templates = {}
    for name in SCREENS:
        path = os.path.join(folder, f"{name}.png")
        img = cv2.imread(path, cv2.IMREAD_GRAYSCALE) if os.path.exists(path) else None
        if img is not None:
            templates[name] = crop(img, *region(name))
    return templates


def scores(img, templates):
    result = {}
    for name, tpl in templates.items():
        area = crop(img, *region(name), SEARCH_PAD)
        if area.shape[0] < tpl.shape[0] or area.shape[1] < tpl.shape[1]:
            result[name] = -1.0
            continue
        result[name] = float(cv2.matchTemplate(area, tpl, cv2.TM_CCOEFF_NORMED).max())
    return result


def detect(img, templates):
    """First screen (in SCREENS order) that passes the threshold, or None."""
    s = scores(img, templates)
    return next((n for n in SCREENS if s.get(n, -1) >= MATCH_THRESHOLD), None)


def current_screen(templates):
    img = screenshot()
    return (detect(img, templates), img) if img is not None else (None, None)


def stable_screen(templates):
    """Screen that has stayed the same for STABLE_FOR seconds, so flashes during transitions
    (e.g. the village showing for a moment after tapping Attack) are ignored."""
    name, img = current_screen(templates)
    since = time.time()
    while time.time() - since < STABLE_FOR:
        check_keys()
        now, img = current_screen(templates)
        if now != name:
            name, since = now, time.time()
    return name, img


def wait_until_left(name, templates, timeout=2):
    """After a tap, wait for the screen to change so the same button isn't tapped twice."""
    end = time.time() + timeout
    while time.time() < end:
        if current_screen(templates)[0] != name:
            return


#///////////////////////////////////# TROOP BAR

CARD_W, CARD_TAP_Y = 177, 1307
CARD_GAP = 198  # cards of one kind are 194 px apart, the next kind starts 202-229 px on


def troop_bar(img):
    """Cards on the troop bar before deploying: {"troops": [(x, count)], "siege": [x], "heroes": [x],
    "spells": [(x, count)], "extra": [(x, count)]}, x = where to tap; extra = donated clan spells/troops.
    None if no troops can be read (clouds still clearing). Used up (greyed out) cards are not listed."""
    levels = []  # [left, right, digits] of the level number, bottom left on every card
    for x, y, w, h, _ in white_blobs(img[1355:1400]):
        if 21 <= h <= 26 and 6 <= w <= 21 and 8 <= y <= 15:
            if levels and x - levels[-1][1] <= 8:
                levels[-1][1:] = x + w, levels[-1][2] + 1
            else:
                levels.append([x, x + w, 1])
    cards = []  # (left, count or None, digits in the level, donated)
    for x0, x1, digits in levels:
        left = int(x0 + x1) // 2 - 34
        if left < 0 or left + CARD_W > img.shape[1]:
            continue  # cut off by the screen edge
        top = white_blobs(img[1190:1235, left + 60:left + CARD_W + 8])
        at = next((i for i, (x, y, w, h, _) in enumerate(top) if 24 <= w <= 29 and 24 <= h <= 28 and 9 <= y <= 17), None)
        count = "" if at is None else "".join(classify(m) for x, y, w, h, m in top[at + 1:] if 29 <= h <= 35 and w <= 28)
        donated = (img[1196:1236, left + 12:left + 52] > 200).mean() > 0.1  # the wave symbol, top left
        cards.append((left, int(count) if count else None, digits, donated))
    # a hole means a card was missed (spells once went unused); cards are at most 229 apart
    if any(b[0] - a[0] > 300 for a, b in zip(cards, cards[1:])):
        return None

    plain = [i for i, c in enumerate(cards) if c[1] is None]  # siege and heroes have no count
    if plain:
        first, last = plain[0], plain[-1] + 1
    else:
        first = last = next((i for i in range(1, len(cards)) if cards[i][0] - cards[i - 1][0] > CARD_GAP), len(cards))
    x = lambda c: c[0] + CARD_W // 2
    bar = {"troops": [(x(c), c[1]) for c in cards[:first] if not c[3]],
           "siege": [], "heroes": [x(c) for c in cards[first:last] if c[1] is None],
           "spells": [(x(c), c[1]) for c in cards[last:] if not c[3]],
           "extra": [(x(c), c[1]) for c in cards if c[1] is not None and c[3]]}
    # the siege machine comes before the heroes, set apart from them; its level has one digit
    if plain and cards[first][2] == 1 and (len(plain) == 1 or cards[plain[1]][0] - cards[first][0] > CARD_GAP):
        bar["siege"].append(bar["heroes"].pop(0))
    return bar if bar["troops"] else None


def known_cards(img):
    """{"heroes": [x], "siege": [x]} of the cards that match a picture screens/cards/<hero or siege>_<name>.png."""
    folder = os.path.join(SCREENS_DIR, "cards")
    found = {"heroes": [], "siege": []}
    for f in sorted(os.listdir(folder)):
        score = cv2.matchTemplate(img[1190:1360], cv2.imread(os.path.join(folder, f), cv2.IMREAD_GRAYSCALE), cv2.TM_CCOEFF_NORMED)
        _, best, _, (x, _) = cv2.minMaxLoc(score)
        if best >= 0.8:  # on 66 saved screens the right card scores 0.87 or more, any other 0.57 or less
            found["heroes" if f.startswith("hero_") else "siege"].append(x + 25)  # the pictures start 25 px left of the middle
    return found


def with_known_cards(bar, img):
    """The troop bar with every hero and siege machine that is recognised by its picture; cards without a picture
    (a new hero, skin or machine) stay where their place on the bar put them."""
    known = known_cards(img)
    new = lambda x, others: all(abs(x - o) > 60 for o in others)
    everyone = known["heroes"] + known["siege"]
    for kind, cards in known.items():
        bar[kind] = sorted(cards + [x for x in bar[kind] if new(x, everyone)])
    return bar


def read_troop_bar(timeout=3):
    """The troop bar once two reads in a row agree (the clouds clear first). If it can't be read: the old fixed slots
    (smart_hero_drop on: the heroes and siege machine that are recognised instead of theirs)."""
    kinds = lambda bar: {k: [c[1] if isinstance(c, tuple) else 0 for c in v] for k, v in bar.items()}  # x wobbles a little
    last, end = None, time.time() + timeout
    while time.time() < end:
        check_keys()
        img = screenshot()
        bar = troop_bar(img) if img is not None else None
        if bar and last and kinds(bar) == kinds(last):
            return with_known_cards(bar, img) if SMART_HERO_DROP else bar
        last = bar
        time.sleep(0.15)
    say("  ! Could not read the troop bar, using the usual slots", Fore.RED)
    bar = {"troops": [(671, None)], "siege": [864], "heroes": [1045, 1245, 1445, 1616], "spells": [(1816, None)], "extra": []}
    return with_known_cards({**bar, "siege": [], "heroes": []}, img) if SMART_HERO_DROP and img is not None else bar


#///////////////////////////////////# RED AREA (troops can't be dropped inside the thin red line around the base)

# The map is a diamond seen from the side: distances from its centre are |x| + |y| / MAP_SLOPE, so its edge is at one radius.
MAP_CENTER, MAP_SLOPE, MAP_RADIUS = (1608, 662), 0.75, 1540
RED_MARGIN = 50  # how far outside the line to drop
DROP_LIMIT = 1480  # the furthest out the usual points are; beyond the map's edge nothing can be dropped
NO_DROP = [(0, 0, 560, 440), (2480, 0, 3216, 350), (150, 1000, 920, 1180), (2600, 910, 3090, 1180)]  # name, storages, buttons


def map_polar(x, y):
    """(direction in whole degrees, distance) from the centre of the map."""
    u, v = x - MAP_CENTER[0], (y - MAP_CENTER[1]) / MAP_SLOPE
    return (np.degrees(np.arctan2(v, u)) % 360).astype(int), np.abs(u) + np.abs(v)


def red_lines(img):
    """Mask of thin red lines running along the map's diagonals (colour frame)."""
    f = img.astype(np.float32)
    red = np.clip(f[:, :, 2] - (f[:, :, 1] + f[:, :, 0]) / 2, -120, 120)
    thin = np.clip(red - np.maximum(np.roll(red, 7, 0), np.roll(red, -7, 0)), -15, 40)  # redder than both sides
    line = np.zeros((45, 61), np.float32)
    cv2.line(line, (0, 0), (60, 44), 1, 1)
    mask = np.zeros(red.shape, bool)
    for kernel in (line, line[::-1]):
        _, labels, stats, _ = cv2.connectedComponentsWithStats((cv2.filter2D(thin, -1, kernel / line.sum()) > 9).astype(np.uint8))
        mask |= np.isin(labels, 1 + np.flatnonzero(stats[1:, 2] >= 70))  # shorter ones are decorations
    return mask


def red_edge(img):
    """Distance of the outermost red line in each of 360 directions, 0 where the real line can't be seen
    (off screen or behind a button: only walls inside the base are found there). None if it isn't found at all."""
    ys, xs = np.nonzero(red_lines(img[:1165]))
    deg, dist = map_polar(xs, ys)
    ok = (dist > 300) & (dist < MAP_RADIUS)
    edge = np.zeros(360)
    np.maximum.at(edge, deg[ok], dist[ok])
    edge = np.max([np.roll(edge, s) for s in range(-3, 4)], axis=0)  # bridge small gaps
    if (edge > 0).sum() < 180:
        return None
    edge[edge < np.median(edge[edge > 0]) * 0.85] = 0
    return edge if (edge > 0).sum() >= 90 else None


def free_spots(edge):
    """Spots just outside the red line, all around the base, that aren't under a button."""
    # Decorations and the screen edge hide parts of the line, and then a wall inside the base is found instead
    # (heroes once failed to drop in such gaps). So on each of the 4 sides use the outermost line found on it.
    sides = edge.reshape(4, 90).max(axis=1)
    sides[sides < np.median(sides) * 0.8] = 0  # the line is hidden along this whole side: don't drop there
    edge = np.repeat(sides, 90)
    edge = np.max([np.roll(edge, s) for s in range(-15, 16)], axis=0)  # around a corner: the further of the two sides
    spots = []
    for deg in np.flatnonzero(edge):
        a = np.radians(deg)
        r = min(edge[deg] + RED_MARGIN, max(DROP_LIMIT, edge[deg] + RED_MARGIN * 0.7)) / (abs(np.cos(a)) + abs(np.sin(a)))
        x, y = int(MAP_CENTER[0] + r * np.cos(a)), int(MAP_CENTER[1] + r * np.sin(a) * MAP_SLOPE)
        if 15 <= x <= 3200 and 15 <= y <= 1150 and not any(x0 <= x <= x1 and y0 <= y <= y1 for x0, y0, x1, y1 in NO_DROP):
            spots.append((x, y))
    return spots


def move_out(points, edge):
    """The same drop points, with those inside (or almost on) the red line moved to the nearest spot just outside it."""
    if edge is None:
        return points
    spots = free_spots(edge)
    moved = []
    for x, y in points:
        deg, dist = map_polar(x, y)
        further = [s for s in spots if map_polar(*s)[1] > dist]  # never inwards
        if further and dist < edge[deg] + RED_MARGIN * 0.6:
            x, y = min(further, key=lambda s: (s[0] - x) ** 2 + (s[1] - y) ** 2)
        moved.append((x, y))
    return moved


def drop_points(name, edge):
    """The points listed in a tap script, outside the red area, as arguments for that script."""
    points = runpy.run_path(os.path.join(HERE, name))["points"]  # read every time: edits count from the next attack
    return [f"{x},{y}" for x, y in move_out(points, edge)]


def tap_loops(count, points):
    """How often to tap all the points to drop this many troops, with 10% spare taps for any that don't register.
    2 if the count couldn't be read."""
    return math.ceil(count * 1.1 / points) if count else 2


#///////////////////////////////////# LOOT SIDE (heroes and siege machine drop near the most loot buildings)

# (lowest match score, weight) per kind; the pictures are screens/loot/<kind>_<n>.png, at half size.
# On 41 saved pictures every find above these was real; lower elixir, gold or collector limits match rocks and icons. New building levels need a new picture.
LOOT_BUILDINGS = {"gold": (0.72, 2), "elixir": (0.6, 2), "dark": (0.75, 2),
                  "mine": (0.5, 1), "collector": (0.58, 1), "drill": (0.63, 1)}
LOOT_REACH = 500    # a building this far from the drop counts about a third of one right next to it
_loot_pictures = []


def half(img):
    return cv2.resize(img, None, fx=0.5, fy=0.5, interpolation=cv2.INTER_AREA)


def loot_buildings(img):
    """[(kind, x, y)] of the storages, mines, collectors and drills in a colour frame."""
    if not _loot_pictures:
        folder = os.path.join(SCREENS_DIR, "loot")
        for f in sorted(os.listdir(folder)):
            pic = cv2.imread(os.path.join(folder, f))
            _loot_pictures.append((f.split("_")[0], pic, half(pic)))
    small = half(img[:1170])
    tiny = half(small)

    def search(item):
        kind, pic, tiny_pic = item
        need = LOOT_BUILDINGS[kind][0]
        h, w = pic.shape[:2]
        # a rough search first, then an exact one only around the possible places: same finds, 3 times faster
        score = cv2.matchTemplate(tiny, tiny_pic, cv2.TM_CCOEFF_NORMED)
        maybe = (score >= need - 0.25) & (score == cv2.dilate(score, np.ones((9, 9))))
        hits = []
        for y, x in zip(*np.nonzero(maybe)):
            x0, y0 = max(0, 2 * int(x) - 4), max(0, 2 * int(y) - 4)
            part = small[y0:y0 + h + 8, x0:x0 + w + 8]
            if part.shape[0] < h or part.shape[1] < w:
                continue
            _, best, _, (dx, dy) = cv2.minMaxLoc(cv2.matchTemplate(part, pic, cv2.TM_CCOEFF_NORMED))
            if best >= need:
                hits.append((best, kind, (x0 + dx) * 2 + w, (y0 + dy) * 2 + h))
        return hits

    with ThreadPoolExecutor(6) as pool:
        hits = sorted((h for found in pool.map(search, _loot_pictures) for h in found), reverse=True)
    found = []
    for _, kind, x, y in hits:  # best score first; one building can match several pictures
        if x > 2520 and y < 350:
            continue  # your own full dark elixir bar looks like a dark elixir storage
        if all(abs(x - fx) > 50 or abs(y - fy) > 50 for _, fx, fy in found):
            found.append((kind, x, y))
    return found


def loot_spots(img, edge, troop_points):
    """Where to drop the heroes and siege machine, best first: the free spot with the most loot around it, then the troops'
    drop points by loot (in case the first one was refused, or the red line isn't found)."""
    found = loot_buildings(img) if img is not None else []

    def loot_near(spot):
        return sum(LOOT_BUILDINGS[k][1] * np.exp(-np.hypot(x - spot[0], (y - spot[1]) / MAP_SLOPE) / LOOT_REACH) for k, x, y in found)

    free = free_spots(edge) if edge is not None and found else []
    return sorted(free, key=loot_near, reverse=True)[:1] + sorted(troop_points, key=loot_near, reverse=True)


def not_dropped(img, cards):
    """The hero and siege cards (x) without the green health bar a card gets once it is on the field."""
    def green(x):
        part = img[1135:1175, x - 60:x + 60].astype(int)
        b, g, r = part[:, :, 0], part[:, :, 1], part[:, :, 2]
        return ((g > 150) & (g - r > 60) & (g - b > 60)).mean(axis=1).max()  # the fullest row
    return [x for x in cards if green(x) < 0.3]


#///////////////////////////////////# ATTACK (same taps and in-battle timings as bot.py)

def attack():
    """Deploy the army and fight with the usual timing. With end_on_damage on, stops early once the
    Overall Damage reaches END_AT_DAMAGE and returns that %; otherwise returns None."""
    global _damage_hits
    _damage_hits = 0
    bar = read_troop_bar()
    tap(bar["troops"][0][0], CARD_TAP_Y)
    time.sleep(0.15)          # the red line gets brighter once a troop is selected
    base = screenshot("bgr24")
    edge = red_edge(base) if base is not None else None
    troop_drops = drop_points("rapid_taps.py", edge)
    points = [tuple(map(int, p.split(","))) for p in dict.fromkeys(troop_drops)]  # each one once
    looking = SMART_HERO_DROP and ThreadPoolExecutor(1).submit(loot_spots, base, edge, points)  # while the troops drop
    for i, (x, count) in enumerate(bar["troops"]):
        if i:
            tap(x, CARD_TAP_Y)
        if damage := run_helper("rapid_taps.py", tap_loops(count, len(troop_drops)), *troop_drops):
            return damage
    if looking:
        siege_drop = hero_drop = [f"{x},{y}" for x, y in looking.result()[:3]]
        again = hero_drop[1:]
    else:
        siege_drop, hero_drop = drop_points("rapid_taps2.py", edge), drop_points("heroes.py", edge)
        again = hero_drop + siege_drop
    if bar["siege"] and (damage := run_helper("heroes.py", siege_drop[0], *bar["siege"])):
        return damage
    if bar["heroes"] and (damage := run_helper("heroes.py", hero_drop[0], *bar["heroes"])):
        return damage
    time.sleep(1)
    for point in again:  # anything still on the bar (tapped inside the red area) goes to the next spot
        img = screenshot("bgr24")
        left = not_dropped(img, bar["siege"] + bar["heroes"]) if img is not None else []
        if not left:
            break
        if damage := run_helper("heroes.py", point, *left):
            return damage
        time.sleep(1)

    for x, _ in bar["spells"]:
        tap(x, CARD_TAP_Y)
        time.sleep(0.2)
        if damage := run_helper("spell.py"):
            return damage
    #tap(3016, 900)            # 4x speed

    if PICK_REWARD and (damage := pick_reward()):
        return damage
    if damage := sleep_watching(2):  # in-battle timing: let troops reach the base
        return damage
    if bar["heroes"] and (damage := run_helper("abilities.py", *bar["heroes"])):
        return damage
    return sleep_watching(10)


def end_battle_now(templates):
    """End the battle right away: tap End Battle / Surrender, then Okay as soon as the popup shows,
    skipping the usual settle waits (at 4x speed every second adds damage). False if the popup never showed."""
    tap(*SCREENS["battle"][0])  # same spot reads "Surrender" below 50% damage
    end = time.time() + 3
    while time.time() < end:
        img = screenshot()
        if img is not None and detect(img, templates) == "end_confirm":
            tap(*SCREENS["end_confirm"][0])
            return True
    return False


DAMAGE_AREA = (2860, 1040, 3060, 1115)  # x0, y0, x1, y1 of the "Overall Damage" number (bottom right in battle)
DAMAGE_LABEL = (2847, 1023, 320, 44)    # the "Overall Damage" text above it: the scouting screen's Next cost sits in the same spot
_damage_label = None
_damage_hits = 0  # reads in a row at/over END_AT_DAMAGE


def overall_damage(img):
    """Overall Damage % in battle, None if it can't be read (e.g. dimmed behind a reward popup)."""
    global _damage_label
    if _damage_label is None:
        _damage_label = crop(cv2.imread(os.path.join(SCREENS_DIR, "damage_label.png"), cv2.IMREAD_GRAYSCALE), *DAMAGE_LABEL)
    if cv2.matchTemplate(crop(img, *DAMAGE_LABEL, SEARCH_PAD), _damage_label, cv2.TM_CCOEFF_NORMED).max() < MATCH_THRESHOLD:
        return None  # not in battle (e.g. the Next button's "1800" would read as 100%)
    x0, y0, x1, y1 = DAMAGE_AREA
    shapes = [b for b in white_blobs(img[y0:y1, x0:x1]) if 30 <= b[3] <= 55]
    if len(shapes) < 2:
        return None
    text = "".join(classify(mask) for *_, mask in shapes[:-1])  # the last shape is the % sign
    return int(text) if text.isdigit() and int(text) <= 100 else None


def damage_reached(img):
    """With end_on_damage on: the damage % once it has been read at/over END_AT_DAMAGE twice in a row
    (so one misread doesn't end the battle), else None."""
    global _damage_hits
    if not END_ON_DAMAGE or img is None:
        return None
    damage = overall_damage(img)
    _damage_hits = _damage_hits + 1 if damage is not None and damage >= END_AT_DAMAGE else 0
    if _damage_hits >= 2:
        cv2.imwrite(os.path.join(SCREENS_DIR, "last_end.png"), img)  # to check the decision by eye
        return damage
    return None


def reward_score(img, tpl):
    area = crop(img, *REWARD_LOOK, tpl.shape[1], tpl.shape[0], SEARCH_PAD)
    return float(cv2.matchTemplate(area, tpl, cv2.TM_CCOEFF_NORMED).max())


def load_reward():
    path = os.path.join(SCREENS_DIR, "reward.png")
    return cv2.imread(path, cv2.IMREAD_GRAYSCALE) if os.path.exists(path) else None


def reward_visible(img):
    return PICK_REWARD and img is not None and reward_score(img, load_reward()) >= REWARD_THRESHOLD


def take_reward():
    time.sleep(1.5)   # same delays as temp.py
    tap(*REWARD_TAP)
    time.sleep(1.5)   # the banner stays up ~1.5 s after the pick: shorter and it gets tapped again (measured)


def pick_reward():
    """Wait for the first "Pick a Reward!" banner (30% damage), then pick the reward (bot1.py + temp.py)."""
    end = time.time() + REWARD_TIMEOUT
    while time.time() < end:
        check_keys()
        img = screenshot()
        if reward_visible(img):
            take_reward()
            return None
        if damage := damage_reached(img):
            return damage
    return None


def sleep_watching(seconds):
    """Sleep, but pick any reward banner that pops up meanwhile (the second one comes at 65% damage)."""
    end = time.time() + seconds
    while time.time() < end:
        check_keys()
        img = screenshot()
        if reward_visible(img):
            take_reward()
        elif damage := damage_reached(img):
            return damage
    return None


#///////////////////////////////////# LOOT READING

_digits = None


def load_digits():
    global _digits
    if _digits is None:
        _digits = [(f[0], cv2.resize((cv2.imread(os.path.join(DIGITS_DIR, f), cv2.IMREAD_GRAYSCALE) > 127)
                                     .astype(np.float32), DIGIT_SIZE, interpolation=cv2.INTER_AREA))
                   for f in os.listdir(DIGITS_DIR) if f.endswith(".png")]
    return _digits


def classify(mask):
    h, w = mask.shape
    if w / h < 0.5:
        return "1"  # the only narrow digit
    shape = cv2.resize(mask.astype(np.float32), DIGIT_SIZE, interpolation=cv2.INTER_AREA)
    return min((np.abs(shape - t).mean(), d) for d, t in load_digits() if d != "1")[1]


def white_blobs(roi):
    """(x, y, w, h, mask) of each bright white shape, left to right."""
    count, labels, stats, _ = cv2.connectedComponentsWithStats((roi > 225).astype(np.uint8))
    return sorted(((x, y, w, h, labels[y:y + h, x:x + w] == i)
                   for i, (x, y, w, h, area) in enumerate(stats) if i and area > 30), key=lambda b: b[0])


def read_number(img, y):
    """Read one white "You got" number on the results screen (0 if there is none)."""
    text = "".join(classify(m) for x, top, w, h, m in white_blobs(img[y - 45:y + 45, LOOT_X[0]:LOOT_X[1]])
                   if 30 <= h <= 60 and w < h * 1.2)  # skip icon edges and specks
    return int(text) if text else 0


def read_row(roi, threshold, max_gap=60):
    """Left-aligned number of 20-40 px digits; stops at a gap wider than max_gap (clouds, icons after it)."""
    count, labels, stats, _ = cv2.connectedComponentsWithStats((roi > threshold).astype(np.uint8))
    digits = sorted((i for i in range(1, count)
                     if 20 <= stats[i][3] <= 40 and stats[i][2] < stats[i][3] * 1.2 and stats[i][4] > 40),
                    key=lambda i: stats[i][0])
    text, right = "", None
    for i in digits:
        x, y, w, h, _ = stats[i]
        if right is not None and x - right > max_gap:
            break
        text += classify(labels[y:y + h, x:x + w] == i)
        right = x + w
    return int(text) if text else 0


def available_loot(img):
    """"Available Loot" on the scouting screen; None until it shows. The digits are tinted, hence 205."""
    v = {k: read_row(img[y - 30:y + 30, AVAIL_X[0]:AVAIL_X[1]], 205) for k, y in AVAIL_ROWS.items()}
    return v if any(v.values()) else None


def next_cost(img):
    x0, y0, x1, y1 = NEXT_COST_AREA
    return read_row(img[y0:y1, x0:x1], 225)


def storages(img):
    """Resources held, from the village screen; None if they can't be read (e.g. dimmed behind a popup)."""
    v = {k: read_row(img[y - 32:y + 32, STORAGE_X[0]:STORAGE_X[1]], 225) for k, y in STORAGE_ROWS.items()}
    return v if any(v.values()) else None


def storages_full(held):
    checks = [held[k] >= limit for k, limit in FULL.items() if limit > 0]
    return bool(checks) and (all(checks) if FULL_RULE == "all" else any(checks))


def worth_attacking(avail):
    mins = {"gold": MIN_GOLD, "elixir": MIN_ELIXIR, "dark": MIN_DARK}
    checks = [avail[k] >= m for k, m in mins.items() if m > 0]
    if not checks:
        return True
    return all(checks) if LOOT_RULE == "all" else any(checks)


def read_bonus(img):
    """League bonus rows ("+401800" next to each icon), top to bottom; [] while the panel is empty."""
    x0, y0, x1, y1 = BONUS_AREA
    rows, last_center = [], None  # a blob within 6 px (vertically) of the previous one joins its row
    for b in sorted(white_blobs(img[y0:y1, x0:x1]), key=lambda b: b[1] + b[3] / 2):
        center = b[1] + b[3] / 2
        if last_center is not None and center - last_center <= 6:
            rows[-1].append(b)
        else:
            rows.append([b])
        last_center = center
    values = []
    for row in rows:
        row.sort(key=lambda b: b[0])
        x, y, w, h, m = row[0]
        if not (10 <= h < 20 and abs(w - h) <= 6):
            continue  # a bonus row starts with "+"; this skips the "98% Bonus:" heading and icon glints
        digits, right = [], x + w
        for x, y, w, h, m in row[1:]:
            if x - right > 15:
                break  # the icon: the shine on the gold coin was once read as an extra digit
            if 20 <= h <= 34 and w < h * 1.2:
                digits.append(classify(m))
            right = x + w
        if digits:
            values.append(int("".join(digits)))
    return values


def read_stable(reader, timeout, save=None):
    """Keep reading until two reads 0.4 s apart agree (the numbers count up on screen).
    save: file name in screens/ for the frame the result came from, to check the reading by eye."""
    last, frame, end = None, None, time.time() + timeout
    while time.time() < end:
        check_keys()
        img = screenshot()
        value = reader(img) if img is not None else None
        frame = img if img is not None else frame
        if value and value == last:
            break
        last = value
        time.sleep(0.4)
    if save and frame is not None:
        cv2.imwrite(os.path.join(SCREENS_DIR, save), frame)
    return last


NAME_AREA = (260, 20, 1000, 88)  # x0, y0, x1, y1 of the enemy's name on the results screen (clan name is below)


# letters of each writing system, to tell which OCR language read a name properly
SCRIPTS = {
    "latin": "A-Za-z0-9\u00C0-\u024F", "arabic": "\u0600-\u06FF\u0750-\u077F", "cyrillic": "\u0400-\u04FF",
    "greek": "\u0370-\u03FF", "japanese": "\u3040-\u30FF\u4E00-\u9FFF", "chinese": "\u4E00-\u9FFF",
    "korean": "\uAC00-\uD7AF\u1100-\u11FF",
}


def _script(tag):
    tag = tag.lower()
    for prefixes, script in ((("ar",), "arabic"), (("ru", "uk", "bg", "sr-cyrl"), "cyrillic"), (("el",), "greek"),
                             (("ja",), "japanese"), (("zh",), "chinese"), (("ko",), "korean")):
        if tag.startswith(prefixes):
            return script
    return "latin"


def _ocr_engines():
    """One OCR engine per writing system installed in Windows, Latin first (it wins ties)."""
    engines = {}
    for tag in sorted(_ocr_langs, key=lambda t: _script(t) != "latin"):
        if _script(tag) not in engines:
            engine = OcrEngine.try_create_from_language(Language(tag))
            if engine:
                engines[_script(tag)] = engine
    return engines


_ocr = _ocr_engines() if _ocr_langs else {}


def best_reading(readings):
    """readings: {script: text}. The text with the most letters of its own engine's script, e.g. an Arabic name
    read by the Arabic engine beats the English engine's guess at it; ties go to the first (Latin)."""
    best, score = "", 0
    for script, text in readings.items():
        n = len(re.findall(f"[{SCRIPTS[script]}]", text))
        if n > score:
            best, score = text, n
    return best


def read_name(img):
    """Enemy player name from the results screen, as OCR reads it ("" if it can't be read).
    shortcut: the game font makes OCR mix up some letters (o/0, upper/lower case); fine for a log, not for exact matching."""
    if not _ocr:
        return ""
    x0, y0, x1, y1 = NAME_AREA
    text = 255 - cv2.threshold(img[y0:y1, x0:x1], 180, 255, cv2.THRESH_BINARY)[1]  # black letters on white
    bgra = cv2.cvtColor(cv2.copyMakeBorder(text, 30, 30, 30, 30, cv2.BORDER_CONSTANT, value=255), cv2.COLOR_GRAY2BGRA)
    writer = DataWriter()
    writer.write_bytes(bgra.tobytes())
    bitmap = SoftwareBitmap.create_copy_from_buffer(writer.detach_buffer(), BitmapPixelFormat.BGRA8,
                                                    bgra.shape[1], bgra.shape[0])

    async def recognize(engine):
        lines = (await engine.recognize_async(bitmap)).lines
        return lines[0].text if lines else ""
    readings = {}
    for script, engine in _ocr.items():
        try:
            readings[script] = asyncio.run(recognize(engine))
        except Exception:
            pass
    return best_reading(readings)


_defeat = None


def is_defeat(img):
    """True if the results banner says Defeat."""
    global _defeat
    if _defeat is None:
        _defeat = crop(cv2.imread(os.path.join(SCREENS_DIR, "defeat.png"), cv2.IMREAD_GRAYSCALE), *DEFEAT_LOOK)
    return img is not None and float(cv2.matchTemplate(crop(img, *DEFEAT_LOOK, SEARCH_PAD), _defeat,
                                                       cv2.TM_CCOEFF_NORMED).max()) >= MATCH_THRESHOLD


def read_loot(timeout=6):
    """(loot, bonus) from the results screen, as {"gold", "elixir", "dark"} dicts."""
    def you_got(img):
        v = {k: read_number(img, y) for k, y in LOOT_ROWS.items()}
        return v if any(v.values()) else None

    loot = read_stable(you_got, timeout, "last_results.png") or {k: 0 for k in LOOT_ROWS}
    if is_defeat(screenshot()):  # no league bonus on a loss: don't wait for one
        return loot, {k: 0 for k in LOOT_ROWS}
    rows = read_stable(read_bonus, BONUS_WAIT, "last_results.png") or []
    bonus = dict(zip(LOOT_ROWS, rows + [0] * (3 - len(rows))))
    return loot, bonus


def loot_line(label, loot, sign=""):
    return (f"     {label:<6} {GOLD}Gold {sign}{loot['gold']:>11,}{RESET}   "
            f"{ELIXIR}Elixir {sign}{loot['elixir']:>11,}{RESET}   "
            f"{DARK}{BOLD}Dark {sign}{loot['dark']:>9,}{RESET}")


#///////////////////////////////////# KEYS (S = stop after this attack, Q = quit now)

stop_after = False


def check_keys():
    global stop_after
    while msvcrt.kbhit():
        key = msvcrt.getwch().lower()
        if key == "q":
            raise KeyboardInterrupt
        if key == "s":
            stop_after = not stop_after
            say("     >> Will stop after this attack" if stop_after else "     >> Carrying on (stop cancelled)",
                Fore.YELLOW + BOLD)


#///////////////////////////////////# MODES

def capture(only=None):
    os.makedirs(SCREENS_DIR, exist_ok=True)
    for name, (_, desc) in SCREENS.items():
        if only and name != only:
            continue
        if input(f"Open the {desc} on the phone, then press Enter (s = skip): ").strip().lower() == "s":
            continue
        img = screenshot()
        if img is not None:
            cv2.imwrite(os.path.join(SCREENS_DIR, f"{name}.png"), img)
            print(f"  saved screens/{name}.png")


def check():
    templates = load_templates()
    reward = load_reward()
    while True:
        img = screenshot()
        if img is None:
            continue
        s = scores(img, templates)
        if reward is not None:
            s["reward"] = reward_score(img, reward)
        line = " | ".join(f"{n}: {v:.2f}" for n, v in s.items())
        print(f"\r[{detect(img, templates) or 'UNKNOWN':>11}] {line}   ", end="", flush=True)


def show_settings():
    say(f"  Open game       {Fore.GREEN + 'ON' if OPEN_GAME else Fore.RED + 'OFF'}")
    say(f"  Pick a Reward   {Fore.GREEN + 'ON' if PICK_REWARD else Fore.RED + 'OFF'}")
    if SKIP_POOR_BASES:
        rule = "all of" if LOOT_RULE == "all" else "any of"
        say(f"  Skip bases      {Fore.GREEN}ON{RESET}  attack if {rule}: {GOLD}gold {MIN_GOLD:,}{RESET}  "
            f"{ELIXIR}elixir {MIN_ELIXIR:,}{RESET}  {DARK}{BOLD}dark {MIN_DARK:,}{RESET}  "
            f"{DIM}(max {MAX_SKIPS} skips){RESET}")
    else:
        say(f"  Skip bases      {Fore.RED}OFF")
    if END_ON_DAMAGE:
        say(f"  End battle      {Fore.GREEN}ON{RESET}  at {END_AT_DAMAGE}% damage (or the usual timing)")
    else:
        say(f"  End battle      {Fore.RED}OFF{RESET}  {DIM}(usual timing){RESET}")
    say(f"  Smart hero drop {Fore.GREEN + 'ON' if SMART_HERO_DROP else Fore.RED + 'OFF'}")
    if STOP_WHEN_FULL:
        say(f"  Stop when full  {Fore.GREEN}ON{RESET}  at {FULL_RULE} of: {GOLD}gold {FULL['gold']:,}{RESET}  "
            f"{ELIXIR}elixir {FULL['elixir']:,}{RESET}  {DARK}{BOLD}dark {FULL['dark']:,}{RESET}  "
            f"{DIM}({'then lock the phone' if LOCK_WHEN_FULL else 'no lock'}){RESET}")
    else:
        say(f"  Stop when full  {Fore.RED}OFF")


def run():
    templates = load_templates()
    missing = [n for n in SCREENS if n not in templates]
    if missing:
        sys.exit(f"Missing reference screenshots: {missing}. Run: python auto_farm_bot.py capture")
    if load_reward() is None:
        sys.exit("screens/reward.png is missing")
    load_settings()
    if OPEN_GAME:
        start_game()

    say(f"\n  {BOLD}auto_farm_bot{RESET}")
    say(f"  {'─' * 40}", DIM)
    show_settings()
    say(f"  Keys           {BOLD}S{RESET} stop after this attack   {BOLD}Q{RESET} quit now")
    say(f"  {'─' * 40}", DIM)

    turn = 1
    deployed = False          # True once troops are down in the current battle
    ended_at = 0              # when Okay on the End Battle popup was tapped
    header_shown = False
    loop_start = start = time.time()
    unknown_since = None
    seen_game = asked = False  # with open_game off: wait for you to open the game
    stuck_since = None        # unknown screens in a row; not reset by the End Battle retries
    restarts = 0              # game restarts since the last known screen
    attack_skips = 0
    ended_at_damage = None    # damage % when end_on_damage ended the battle early
    total = {k: 0 for k in LOOT_ROWS}
    done = 0
    skips = 0                 # Nexts in a row for the current search
    skipped = spent = 0       # whole session: bases skipped, gold spent on Next

    try:
        while True:
            name, img = stable_screen(templates)

            if load_settings():
                say(f"\n  {BOLD}Settings updated{RESET}")
                show_settings()

            # a reward banner blocks End Battle, so pick it first (it can show up any time in the battle)
            if deployed and reward_visible(img):
                take_reward()
                continue
            # after Okay, the battle screen can linger before results: don't tap End Battle again
            ending = time.time() - ended_at < END_GRACE

            if name is None and not OPEN_GAME and not seen_game:
                if not asked:
                    say("\n  Waiting for you to open Clash of Clans (open_game is off)", Fore.YELLOW)
                    asked = True
                loop_start = time.time()
                continue
            seen_game = True

            if name is None:
                stuck_since = stuck_since or time.time()
                stuck = time.time() - stuck_since
                crashed = stuck > 5 and not game_running()
                if crashed or stuck > RESTART_AFTER:
                    if restarts >= MAX_RESTARTS:
                        say(f"\n  ! Still stuck after {MAX_RESTARTS} game restarts - is the phone connected and unlocked? Stopping.", Fore.RED)
                        break
                    why = "game was closed" if crashed else f"stuck on an unknown screen for {RESTART_AFTER}s"
                    say(f"     ! Restarting the game ({why})", Fore.YELLOW)
                    restart_game()
                    restarts += 1
                    stuck_since = unknown_since = None
                    deployed, ended_at, skips = False, 0, 0  # a battle in progress is lost
                    loop_start = time.time()
                    continue
                unknown_since = unknown_since or time.time()
                if deployed and not ending and time.time() - unknown_since > 3:
                    # mid-battle the button reads "Surrender", so it may not match "battle": retry the end tap
                    tap(*SCREENS["battle"][0])
                    unknown_since = None
                elif time.time() - unknown_since > UNKNOWN_SAVE_AFTER:
                    path = os.path.join(SCREENS_DIR, f"unknown_{int(time.time())}.png")
                    cv2.imwrite(path, img)
                    say(f"     ! unknown screen for {UNKNOWN_SAVE_AFTER}s, saved {path}", Fore.YELLOW)
                    unknown_since = None
                continue
            unknown_since = stuck_since = None
            restarts = 0

            if name == "battle" and ending:
                continue

            if name in ("home", "battle_menu", "army"):
                # no battle can be running here, even if its results screen was missed
                deployed, ended_at, skips = False, 0, 0

            if name == "home" and STOP_WHEN_FULL:
                held = read_stable(storages, 3)  # stable read: the numbers count up after a battle
                if held and storages_full(held):
                    say(f"\n  Storages full (gold {held['gold']:,}  elixir {held['elixir']:,}  dark {held['dark']:,}). "
                        f"Closing the game{' and locking the phone' if LOCK_WHEN_FULL else ''}.", Fore.GREEN)
                    close_game()
                    if LOCK_WHEN_FULL:
                        lock_phone()
                    break

            if not header_shown:
                say(f"\n  {BOLD}Attack {turn}{RESET} {DIM}{'─' * 33}{RESET}")
                header_shown = True

            if name == "home":
                fix_zoom()

            if name == "end_confirm":
                ended_at = time.time()

            if name == "battle" and not deployed:
                if SKIP_POOR_BASES and skips < MAX_SKIPS:
                    avail = read_stable(available_loot, 3, "last_scout.png")  # stable read waits out the clearing clouds
                    if avail and not worth_attacking(avail):
                        cost = next_cost(screenshot())  # fresh frame: clouds are gone by now
                        tap(*NEXT_TAP)
                        skips += 1
                        skipped += 1
                        spent += cost
                        wait_until_left("battle", templates)
                        continue
                note = f" (skipped {skips} bases{', attacking anyway' if skips >= MAX_SKIPS else ''})" if skips else ""
                say(f"     Attack started{note}")
                attack_skips, skips = skips, 0
                ended_at_damage = attack()
                deployed = True
                if ended_at_damage and end_battle_now(templates):
                    ended_at = time.time()  # Okay is tapped: don't tap End Battle again while the screen changes
                    continue

            if name == "daily_bonus":  # the chest opens after 4 taps; if one got lost it is still here, and is tapped again
                for _ in range(4):
                    tap(*SCREENS[name][0])
                    time.sleep(0.3)
                continue

            if name == "results" and not deployed:
                pass  # no battle of ours (e.g. a popup whose button sits where Return Home is): just tap, don't log it
            elif name == "results":
                got, bonus = read_loot()
                enemy = read_name(screenshot())  # after the loot: the name shows up a moment after the screen
                loot = {k: got[k] + bonus[k] for k in got}
                d = time.time() - loop_start
                done += 1
                total = {k: total[k] + loot[k] for k in total}
                log_attack(datetime.now(), enemy, round(d), loot, attack_skips)
                say("     Battle ended" + (f" at {ended_at_damage}% damage" if ended_at_damage else ""))
                say(f"     Done in {d:.1f}s", Fore.GREEN)
                say(loot_line("Loot", got, "+"))
                if any(bonus.values()):
                    say(loot_line("Bonus", bonus, "+"))
                    say(loot_line("Total", loot, "+"))  # this attack's loot + bonus; session total is shown at the end
                turn += 1
                deployed = False
                ended_at = 0
                header_shown = False
                ended_at_damage = None
                loop_start = time.time()

            tap(*SCREENS[name][0])
            wait_until_left(name, templates)

            if name == "results" and stop_after:
                say("\n  Stopped after the attack, as asked.", Fore.YELLOW)
                break

    except KeyboardInterrupt:
        say("\n  Stopped.", Fore.YELLOW)

    t = time.time() - start
    say(f"\n  {BOLD}Session summary{RESET} {DIM}{'─' * 24}{RESET}")
    say(f"     Attacks  {done}")
    say(f"     Runtime  {int(t // 60)} min {int(t % 60)} sec" + (f"   ({t / done:.1f}s per attack)" if done else ""))
    if skipped:
        say(f"     Skipped  {skipped} bases   ({spent:,} gold spent on Next)")
    say(f"     {GOLD}Gold     {total['gold']:>12,}")
    say(f"     {ELIXIR}Elixir   {total['elixir']:>12,}")
    say(f"     {DARK}{BOLD}Dark     {total['dark']:>12,}")
    say("")


if __name__ == "__main__":
    mode = sys.argv[1] if len(sys.argv) > 1 else "run"
    if mode == "capture":
        capture(sys.argv[2] if len(sys.argv) > 2 else None)
    elif mode == "check":
        check()
    else:
        run()
