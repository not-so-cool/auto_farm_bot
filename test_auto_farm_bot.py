from openpyxl import load_workbook
import time
"""Offline check of auto_farm_bot's screen recognition: python test_auto_farm_bot.py"""
import os
import runpy
import tempfile

import cv2
import numpy as np

import auto_farm_bot

rng = np.random.default_rng(0)
fake = {n: rng.integers(0, 255, (1440, 3200), np.uint8) for n in auto_farm_bot.SCREENS}

with tempfile.TemporaryDirectory() as d:
    for n, img in fake.items():
        cv2.imwrite(os.path.join(d, f"{n}.png"), img)
    templates = auto_farm_bot.load_templates(d)

assert set(templates) == set(auto_farm_bot.SCREENS)
for n, img in fake.items():
    assert auto_farm_bot.detect(img, templates) == n, n
    shifted = np.roll(img, (12, -15), axis=(0, 1))  # small drift is still recognised
    assert auto_farm_bot.detect(shifted, templates) == n, f"{n} shifted"
assert auto_farm_bot.detect(rng.integers(0, 255, (1440, 3200), np.uint8), templates) is None

# reward banner: found where bot1's ROI puts it, not found on the normal screens
reward = auto_farm_bot.load_reward()
battle = cv2.imread(os.path.join(auto_farm_bot.SCREENS_DIR, "battle.png"), cv2.IMREAD_GRAYSCALE)
trigger = cv2.imread(os.path.join(auto_farm_bot.HERE, "..", "trigger.png"), cv2.IMREAD_GRAYSCALE)  # bot1's file; test skipped if the folder moved
if reward is not None and battle is not None and trigger is not None:
    with_banner = battle.copy()
    with_banner[150:150 + trigger.shape[0], 1005:1005 + trigger.shape[1]] = trigger  # bot1's ROI
    assert auto_farm_bot.reward_score(with_banner, reward) >= auto_farm_bot.REWARD_THRESHOLD
    for n in auto_farm_bot.SCREENS:
        img = cv2.imread(os.path.join(auto_farm_bot.SCREENS_DIR, f"{n}.png"), cv2.IMREAD_GRAYSCALE)
        assert auto_farm_bot.reward_score(img, reward) < auto_farm_bot.REWARD_THRESHOLD, n

    # second banner (60%) showing up during a timed wait gets picked exactly once
    frames = iter([battle, with_banner] + [battle] * 1000)
    taps = []
    auto_farm_bot.screenshot = lambda: next(frames)
    auto_farm_bot.tap = lambda x, y: taps.append((x, y))
    real_sleep, auto_farm_bot.time.sleep = auto_farm_bot.time.sleep, lambda s: None
    auto_farm_bot.sleep_watching(0.3)
    auto_farm_bot.time.sleep = real_sleep
    assert taps == [auto_farm_bot.REWARD_TAP], taps

# loot on the results screenshot
results = cv2.imread(os.path.join(auto_farm_bot.SCREENS_DIR, "results.png"), cv2.IMREAD_GRAYSCALE)
if results is not None and os.path.isdir(auto_farm_bot.DIGITS_DIR):
    loot = {k: auto_farm_bot.read_number(results, y) for k, y in auto_farm_bot.LOOT_ROWS.items()}
    assert loot == {"gold": 361435, "elixir": 382862, "dark": 15233}, loot
print("ok")

# league bonus: your screenshot pasted where the panel is; the empty panel reads as no bonus
sample = cv2.imread(os.path.join(auto_farm_bot.SCREENS_DIR, "bonus_sample.jpg"), cv2.IMREAD_GRAYSCALE)
empty = cv2.imread(os.path.join(auto_farm_bot.SCREENS_DIR, "results_empty_bonus.png"), cv2.IMREAD_GRAYSCALE)
if sample is not None and empty is not None:
    assert auto_farm_bot.read_bonus(empty) == [], auto_farm_bot.read_bonus(empty)
    frame = empty.copy()
    frame[330:330 + sample.shape[0], 1975:1975 + sample.shape[1]] = sample
    assert auto_farm_bot.read_bonus(frame) == [401800, 401800, 2940], auto_farm_bot.read_bonus(frame)
    # a shine on the coin that looks like a digit is not added to the number
    x0, y0, x1, y1 = auto_farm_bot.BONUS_AREA
    plus = next(b for b in sorted(auto_farm_bot.white_blobs(frame[y0:y1, x0:x1]), key=lambda b: b[1]) if 10 <= b[3] < 20 and abs(b[2] - b[3]) <= 6 and b[1] > 120)
    x, y = x0 + plus[0] + plus[2], y0 + plus[1] - 8
    digit = frame[y:y + 32, x:x + 27].copy()
    frame[y:y + 32, x0 + 305:x0 + 332] = digit
    assert auto_farm_bot.read_bonus(frame) == [401800, 401800, 2940], auto_farm_bot.read_bonus(frame)
    print("bonus ok")

# skip poor bases: Available Loot and Next cost on the scouting screenshot, and the all/any rule
if battle is not None:
    avail = auto_farm_bot.available_loot(battle)
    assert avail == {"gold": 590236, "elixir": 543074, "dark": 10628}, avail
    assert auto_farm_bot.next_cost(battle) == 1800, auto_farm_bot.next_cost(battle)
    auto_farm_bot.MIN_GOLD, auto_farm_bot.MIN_ELIXIR, auto_farm_bot.MIN_DARK = 600_000, 500_000, 5_000  # gold too low, others fine
    auto_farm_bot.LOOT_RULE = "all"
    assert not auto_farm_bot.worth_attacking(avail)
    auto_farm_bot.LOOT_RULE = "any"
    assert auto_farm_bot.worth_attacking(avail)
    auto_farm_bot.MIN_GOLD = 0  # 0 = ignore gold
    auto_farm_bot.LOOT_RULE = "all"
    assert auto_farm_bot.worth_attacking(avail)
    print("skip ok")

# settings.ini: the real file loads; a changed file is re-read; a broken one keeps the previous values
assert auto_farm_bot.load_settings(), "settings.ini did not load"
assert not auto_farm_bot.load_settings(), "unchanged file should not reload"
with tempfile.TemporaryDirectory() as d:
    path = os.path.join(d, "settings.ini")
    ini = ("[auto_farm_bot]\npick_reward = off\nskip_poor_bases = yes\nloot_rule = all\n"
           "min_gold = 750,000\nmin_elixir = 0\nmin_dark = 3_000\nmax_skips = 10\n")
    with open(path, "w") as f:
        f.write(ini)
    assert auto_farm_bot.load_settings(path)
    assert (auto_farm_bot.PICK_REWARD, auto_farm_bot.SKIP_POOR_BASES, auto_farm_bot.LOOT_RULE, auto_farm_bot.MIN_GOLD, auto_farm_bot.MIN_ELIXIR,
            auto_farm_bot.MIN_DARK, auto_farm_bot.MAX_SKIPS) == (False, True, "all", 750000, 0, 3000, 10)
    with open(path, "w") as f:
        f.write(ini.replace("loot_rule = all", "loot_rule = most"))
    os.utime(path, (1, 1))  # make sure the change is noticed even within the same second
    assert not auto_farm_bot.load_settings(path)
    assert auto_farm_bot.LOOT_RULE == "all" and auto_farm_bot.MIN_GOLD == 750000  # previous values kept
print("settings ok")

# loot_log.xlsx: rows added above one Total row; a failed save keeps the attack for next time
from datetime import datetime
from openpyxl import load_workbook
with tempfile.TemporaryDirectory() as d:
    path = os.path.join(d, "loot_log.xlsx")
    g = {"gold": 1, "elixir": 2, "dark": 3}
    auto_farm_bot.log_attack(datetime(2026, 1, 1, 10), "bellcell", 40, g, 0, path)
    auto_farm_bot.log_attack(datetime(2026, 1, 1, 11), "", 41, g, 2, os.path.join(d, "missing_dir", "x.xlsx"))  # fails
    assert len(auto_farm_bot._unsaved_rows) == 1
    auto_farm_bot.log_attack(datetime(2026, 1, 1, 12), "x", 42, g, 0, path)
    rows = list(load_workbook(path).active.iter_rows(values_only=True))
    assert rows[0][0] == "Date" and [r[1].hour for r in rows[1:4]] == [10, 11, 12], rows
    assert rows[1][2] == "bellcell" and rows[4][0] == "Day total" and rows[5][0] == "Total" and len(rows) == 6, rows
    assert rows[4][4] == "=SUBTOTAL(9,E2:E4)" and rows[5][4] == "=SUBTOTAL(9,E2:E5)", rows
    assert not auto_farm_bot._unsaved_rows
print("log ok")

# enemy name OCR (Windows OCR; skipped if it isn't installed)
if auto_farm_bot._ocr and results is not None:
    assert auto_farm_bot.read_name(results) == "bellcell", auto_farm_bot.read_name(results)
    empty_bonus = cv2.imread(os.path.join(auto_farm_bot.SCREENS_DIR, "results_empty_bonus.png"), cv2.IMREAD_GRAYSCALE)
    assert auto_farm_bot.read_name(empty_bonus).lower().replace("0", "o") == "tomen", auto_farm_bot.read_name(empty_bonus)
    print("name ok")

# with several OCR languages, the reading in each engine's own alphabet wins; ties go to Latin
assert auto_farm_bot.best_reading({"latin": "bellcell", "arabic": "bellcell"}) == "bellcell"
assert auto_farm_bot.best_reading({"latin": "jlL", "arabic": "\u0627\u0644\u0641\u064a\u0635\u0631"}) == "\u0627\u0644\u0641\u064a\u0635\u0631"
assert auto_farm_bot.best_reading({"latin": "Lin naing", "chinese": "L\u4e28n"}) == "Lin naing"
assert auto_farm_bot.best_reading({"latin": ""}) == ""
print("languages ok")

# end_on_damage: Overall Damage read from real battle crops; ends only on two reads in a row at/over the target
for v in (19, 51):
    crop = cv2.imread(os.path.join(auto_farm_bot.SCREENS_DIR, f"damage_{v}.png"), cv2.IMREAD_GRAYSCALE)
    frame = cv2.imread(os.path.join(auto_farm_bot.SCREENS_DIR, "damage_label.png"), cv2.IMREAD_GRAYSCALE)  # label only
    x0, y0, x1, y1 = auto_farm_bot.DAMAGE_AREA
    frame[y0:y1, x0:x1] = crop
    assert auto_farm_bot.overall_damage(frame) == v, (v, auto_farm_bot.overall_damage(frame))
assert auto_farm_bot.overall_damage(np.zeros((1440, 3216), np.uint8)) is None
saved = (auto_farm_bot.overall_damage, auto_farm_bot.END_ON_DAMAGE, auto_farm_bot.END_AT_DAMAGE, auto_farm_bot.SCREENS_DIR)
auto_farm_bot.END_ON_DAMAGE, auto_farm_bot.END_AT_DAMAGE = True, 50
auto_farm_bot.SCREENS_DIR = tempfile.mkdtemp()  # last_end.png goes here, not into screens/
reads = iter([30, 60, 40, 55, 58])  # 60 alone (a misread) must not end it; 55 then 58 does
auto_farm_bot.overall_damage = lambda img: next(reads)
auto_farm_bot._damage_hits = 0
assert [auto_farm_bot.damage_reached(battle) for _ in range(5)] == [None, None, None, None, 58]
auto_farm_bot.END_ON_DAMAGE = False
assert auto_farm_bot.damage_reached(battle) is None  # off: never ends early
(auto_farm_bot.overall_damage, auto_farm_bot.END_ON_DAMAGE, auto_farm_bot.END_AT_DAMAGE, auto_farm_bot.SCREENS_DIR) = saved
print("end on damage ok")

# run_helper keeps reading the damage while a tap script runs, and stops the script once the target is reached
saved = (auto_farm_bot.damage_reached, auto_farm_bot.HERE, auto_farm_bot.screenshot)
auto_farm_bot.HERE = tempfile.mkdtemp()
auto_farm_bot.screenshot = lambda: None
open(os.path.join(auto_farm_bot.HERE, "slow.py"), "w").write("import time; time.sleep(30)")
open(os.path.join(auto_farm_bot.HERE, "quick.py"), "w").write("")
reads = iter([None, None, 41])
auto_farm_bot.damage_reached = lambda img: next(reads, None)
t = time.time()
assert auto_farm_bot.run_helper("slow.py") == 41 and time.time() - t < 5
auto_farm_bot.damage_reached = lambda img: None
assert auto_farm_bot.run_helper("quick.py") is None
auto_farm_bot.damage_reached, auto_farm_bot.HERE, auto_farm_bot.screenshot = saved
print("damage during helpers ok")

# sessions alternate shading: a new run starts with the opposite of the log's last row
d = tempfile.mkdtemp(); path = os.path.join(d, "s.xlsx"); g = {"gold": 1, "elixir": 1, "dark": 1}
auto_farm_bot._unsaved_rows.clear()
for run in range(3):
    auto_farm_bot._shade_session = None  # a new run of the bot
    for _ in range(2):
        auto_farm_bot.log_attack(datetime(2026, 1, 1, 10), "x", 40, g, 0, path)
ws = load_workbook(path).active
shaded = [ws.cell(r, 1).fill.fgColor.rgb == auto_farm_bot.SESSION_SHADE for r in range(2, 8)]
assert shaded == [False, False, True, True, False, False], shaded
assert ws.cell(8, 1).value == "Day total" and ws.cell(9, 1).value == "Total"
auto_farm_bot._shade_session = None
print("session shading ok")

# read_stable saves only the frame its result came from, once
saved = (auto_farm_bot.screenshot, auto_farm_bot.SCREENS_DIR)
auto_farm_bot.SCREENS_DIR = tempfile.mkdtemp()
frames = iter([np.full((4, 4), v, np.uint8) for v in (1, 2, 2, 9)])
auto_farm_bot.screenshot = lambda: next(frames)
assert auto_farm_bot.read_stable(lambda img: int(img[0, 0]), 5, "x.png") == 2
assert os.listdir(auto_farm_bot.SCREENS_DIR) == ["x.png"]
assert cv2.imread(os.path.join(auto_farm_bot.SCREENS_DIR, "x.png"), 0)[0, 0] == 2
auto_farm_bot.screenshot, auto_farm_bot.SCREENS_DIR = saved
print("read_stable save ok")

# a "Day total" row under each day; the grand Total's SUBTOTAL skips them (no double counting)
d = tempfile.mkdtemp(); path = os.path.join(d, "days.xlsx"); g = {"gold": 1, "elixir": 1, "dark": 1}
auto_farm_bot._unsaved_rows.clear()
for when in (datetime(2026, 1, 1, 22), datetime(2026, 1, 1, 23), datetime(2026, 1, 2, 9), datetime(2026, 1, 3, 9), datetime(2026, 1, 3, 10)):
    auto_farm_bot.log_attack(when, "x", 40, g, 0, path)
col = [r[0] if isinstance(r[0], str) else r[0].day for r in load_workbook(path).active.iter_rows(min_row=2, values_only=True)]
assert col == [1, 1, "Day total", 2, "Day total", 3, 3, "Day total", "Total"], col
ws = load_workbook(path).active
assert [ws.cell(r, 5).value for r in (4, 6, 9, 10)] == ["=SUBTOTAL(9,E2:E3)", "=SUBTOTAL(9,E5:E5)", "=SUBTOTAL(9,E7:E8)", "=SUBTOTAL(9,E2:E9)"]
assert ws.cell(4, 3).value == "2 attacks"
auto_farm_bot._shade_session = None
print("day totals ok")

# the daily bonus chest is recognised, and its "Tap!" check doesn't fire on any other reference screen
tpl = auto_farm_bot.load_templates()
for n in auto_farm_bot.SCREENS:
    img = cv2.imread(os.path.join(auto_farm_bot.SCREENS_DIR, f"{n}.png"), cv2.IMREAD_GRAYSCALE)
    if img is not None:
        assert auto_farm_bot.detect(img, tpl) == n, (n, auto_farm_bot.scores(img, tpl))
print("daily bonus ok")

# a loss is told apart from a win, so the bot doesn't wait for a league bonus that never comes
for f, want in (("results_defeat", True), ("results", False), ("results_empty_bonus", False)):
    assert auto_farm_bot.is_defeat(cv2.imread(os.path.join(auto_farm_bot.SCREENS_DIR, f"{f}.png"), cv2.IMREAD_GRAYSCALE)) == want, f
print("defeat ok")

# the scouting screen's Next button ("1800" gold, same spot as the damage %) is not read as damage
frame = np.zeros((1440, 3216), np.uint8)
frame[900:1200, 2500:3216] = cv2.imread(os.path.join(auto_farm_bot.SCREENS_DIR, "next_button.png"), cv2.IMREAD_GRAYSCALE)
assert auto_farm_bot.overall_damage(frame) is None
print("next button not damage ok")

# storages: read from the village screen; all/any rule; 0 = ignored; no limits at all never counts as full
frame = np.zeros((1440, 3216), np.uint8)
assert auto_farm_bot.storages(frame) is None
frame[20:320, 2480:3080] = cv2.imread(os.path.join(auto_farm_bot.SCREENS_DIR, "storages.png"), cv2.IMREAD_GRAYSCALE)
held = auto_farm_bot.storages(frame)
assert held == {"gold": 21174811, "elixir": 1821660, "dark": 167798}, held
saved = (auto_farm_bot.FULL, auto_farm_bot.FULL_RULE)
for limits, on_all, on_any in (((21174811, 1821660, 167798), True, True), ((21174812, 1, 1), False, True),
                               ((0, 0, 100), True, True), ((0, 0, 500000), False, False), ((0, 0, 0), False, False)):
    auto_farm_bot.FULL = dict(zip(("gold", "elixir", "dark"), limits))
    for auto_farm_bot.FULL_RULE, want in (("all", on_all), ("any", on_any)):
        assert auto_farm_bot.storages_full(held) == want, (limits, auto_farm_bot.FULL_RULE)
auto_farm_bot.FULL, auto_farm_bot.FULL_RULE = saved
with tempfile.TemporaryDirectory() as d:
    path = os.path.join(d, "settings.ini")
    with open(path, "w") as f:
        f.write(ini + "stop_when_full = on\nfull_rule = any\nfull_gold = 31,000,000\nlock_when_full = on\n")
    assert auto_farm_bot.load_settings(path)
    assert (auto_farm_bot.STOP_WHEN_FULL, auto_farm_bot.FULL_RULE, auto_farm_bot.FULL, auto_farm_bot.LOCK_WHEN_FULL) == (
        True, "any", {"gold": 31000000, "elixir": 0, "dark": 0}, True)
    with open(path, "w") as f:
        f.write(ini)
    os.utime(path, (1, 1))
    assert auto_farm_bot.load_settings(path) and not auto_farm_bot.STOP_WHEN_FULL  # older file without the settings: off
print("stop when full ok")

# the bonus chest is still recognised when only 3 of the 4 taps counted (the bot once got stuck there)
img = cv2.imread(os.path.join(auto_farm_bot.SCREENS_DIR, "daily_bonus_tapped.jpg"), cv2.IMREAD_GRAYSCALE)
assert auto_farm_bot.detect(img, auto_farm_bot.load_templates()) == "daily_bonus"
print("half-tapped chest ok")

# village zoom: measured against the fully zoomed-out view; None when it can't tell
blobs = cv2.GaussianBlur(np.random.default_rng(1).integers(0, 256, (1440, 3216), np.uint8), (0, 0), 6)
village = cv2.normalize(blobs, None, 0, 255, cv2.NORM_MINMAX)
ref = auto_farm_bot.village_features(village)
for zoom in (1.0, 2.0, 3.0):
    img = cv2.warpAffine(village, cv2.getRotationMatrix2D((1608, 650), 0, zoom), (3216, 1440))
    got = auto_farm_bot.village_zoom(img, ref)
    assert got and abs(got - zoom) < 0.05, (zoom, got)
assert auto_farm_bot.village_zoom(np.zeros((1440, 3216), np.uint8), ref) is None

# fix_zoom: the first call sets the reference; after that it only pinches when the zoom is off
saved = [(n, getattr(auto_farm_bot, n)) for n in ("pinch_out", "screenshot", "village_zoom", "_zoomed_out")]
pinches, zooms = [], []
auto_farm_bot.pinch_out = lambda: pinches.append(1)
auto_farm_bot.screenshot = lambda: village
auto_farm_bot.village_zoom = lambda img, ref: zooms.pop(0)
auto_farm_bot._zoomed_out = None
for seen, want in (([], 3), ([1.0], 0), ([1.2, 1.0], 1), ([3.0, 1.0], 1), ([None, 1.5, 1.0], 2), ([None] * 4, 3)):
    pinches.clear()
    zooms[:] = seen
    auto_farm_bot.fix_zoom()
    assert len(pinches) == want and not zooms, (seen, len(pinches))
pinches.clear()
zooms[:], before = [1.09] * 4, auto_farm_bot._zoomed_out  # as far out as the game goes: the new reference
auto_farm_bot.fix_zoom()
assert len(pinches) == 3 and not zooms and auto_farm_bot._zoomed_out is not before
for n, v in saved:
    setattr(auto_farm_bot, n, v)
print("village zoom ok")

# troop bar: kinds, counts and tap positions, for a small and a big army; None while the clouds clear
def bar_frame(name):
    img = np.zeros((1440, 3216), np.uint8)
    img[1180:] = cv2.imread(os.path.join(auto_farm_bot.SCREENS_DIR, name), cv2.IMREAD_GRAYSCALE)
    return img
near = lambda got, want: len(got) == len(want) and all(abs(a - b) <= 20 for a, b in zip(got, want))
one, many = auto_farm_bot.troop_bar(bar_frame("bar_one.png")), auto_farm_bot.troop_bar(bar_frame("bar_many.png"))
assert [c for _, c in one["troops"]] == [23] and [c for _, c in one["spells"]] == [11] and [c for _, c in one["extra"]] == [2], one
assert near([one["troops"][0][0]] + one["siege"] + one["heroes"] + [one["spells"][0][0]], [590, 819, 1021, 1215, 1408, 1602, 1819]), one
assert [c for _, c in many["troops"]] == [6, 6, 2, 2, 2, 2] and [c for _, c in many["spells"]] == [3, 1, 3], many
assert near(many["siege"], [1445]) and near(many["heroes"], [1660, 1854, 2047, 2242]), many
assert auto_farm_bot.troop_bar(bar_frame("bar_fading.png")) is None
no_heroes = bar_frame("bar_one.png")  # heroes and siege missing: the gap still separates troops from spells
no_heroes[1100:, 700:2196] = no_heroes[1100:, 1720:].copy()  # the cards close up
no_heroes[1100:, 2196:] = 0
missed = bar_frame("bar_one.png")  # the spell card's level number not seen: read again, don't skip the spells
missed[1355:1400, 1740:1790] = 0
assert auto_farm_bot.troop_bar(missed) is None
only = auto_farm_bot.troop_bar(no_heroes)
assert ([c for _, c in only["troops"]], only["siege"], only["heroes"], [c for _, c in only["spells"]]) == ([23], [], [], [11]), only

# attack: taps every card found, waits for the clouds, and falls back to the old slots if the bar can't be read
saved = [(n, getattr(auto_farm_bot, n)) for n in ("screenshot", "tap", "run_helper", "sleep_watching", "PICK_REWARD", "check_keys", "not_dropped")]
auto_farm_bot.not_dropped = lambda img, cards: []
frames, did = [], []
grey = lambda: frames.pop(0) if len(frames) > 1 else frames[0]
auto_farm_bot.screenshot = lambda fmt="gray": grey() if fmt == "gray" else cv2.cvtColor(grey(), cv2.COLOR_GRAY2BGR)
auto_farm_bot.tap = lambda x, y: did.append(x)
auto_farm_bot.run_helper = lambda name, *args: did.append((name, len(args)))
auto_farm_bot.sleep_watching = lambda s: None
auto_farm_bot.check_keys = lambda: None
auto_farm_bot.PICK_REWARD = False
taps = len(auto_farm_bot.drop_points("rapid_taps.py", None))
frames[:] = [bar_frame("bar_fading.png"), bar_frame("bar_one.png"), bar_frame("bar_one.png")]
auto_farm_bot.attack()
assert [d for d in did if isinstance(d, tuple)] == [("rapid_taps.py", taps + 1), ("heroes.py", 2), ("heroes.py", 5), ("spell.py", 0), ("abilities.py", 4)], did
assert near([d for d in did if isinstance(d, int)], [590, 1819]), did
did.clear()
frames[:] = [bar_frame("bar_many.png")]
auto_farm_bot.attack()
assert [d[0] for d in did if isinstance(d, tuple)] == ["rapid_taps.py"] * 6 + ["heroes.py"] * 2 + ["spell.py"] * 3 + ["abilities.py"], did
frames[:] = [bar_frame("bar_fading.png")]
for smart, heroes in ((True, [1022, 1216, 1408, 1602]), (False, [1045, 1245, 1445, 1616])):  # level numbers unreadable: recognised, or the fixed slots
    auto_farm_bot.SMART_HERO_DROP = smart
    bar = auto_farm_bot.read_troop_bar(0.3)
    assert bar["troops"] == [(671, None)] and near(bar["heroes"], heroes) and bar["siege"] == ([] if smart else [864]), bar

# heroes and siege machine by their pictures, wherever they are on the bar; cards without a picture keep their place
known = auto_farm_bot.known_cards(bar_frame("bar_many.png"))
assert near(sorted(known["heroes"]), [1661, 1855, 2047, 2241]) and near(known["siege"], [1444]), known
known = auto_farm_bot.known_cards(bar_frame("bar_new_heroes.png"))  # king, queen, minion prince, royal champion
assert near(sorted(known["heroes"]), [1022, 1216, 1408, 1602]) and near(known["siege"], [806]), known
one = bar_frame("bar_one.png")
swapped = one.copy()
swapped[1180:, 930:1115], swapped[1180:, 1510:1695] = one[1180:, 1510:1695], one[1180:, 930:1115]
assert near(sorted(auto_farm_bot.known_cards(swapped)["heroes"]), [1022, 1216, 1408, 1602])
assert auto_farm_bot.known_cards(np.zeros((1440, 3216), np.uint8)) == {"heroes": [], "siege": []}
new_hero = one.copy()
new_hero[1225:1320, 1191:1286] = 90  # a hero or skin without a picture
assert len(auto_farm_bot.known_cards(new_hero)["heroes"]) == 3
bar = auto_farm_bot.with_known_cards(auto_farm_bot.troop_bar(new_hero), new_hero)
assert near(bar["heroes"], [1022, 1216, 1408, 1602]) and near(bar["siege"], [819]), bar
for n, v in saved:
    setattr(auto_farm_bot, n, v)
print("troop bar ok")

# red area: points inside the red line move just outside it, good points and unknown directions stay
for name, inside, fine in (("red_grass.jpg", [(2521, 322), (2620, 937), (595, 937)], [(260, 652)]),
                           ("red_stone.jpg", [(2620, 937), (260, 652), (595, 937)], [(707, 310)])):
    edge = auto_farm_bot.red_edge(cv2.imread(os.path.join(auto_farm_bot.SCREENS_DIR, name)))
    assert edge is not None, name
    for p, q in zip(inside, auto_farm_bot.move_out(inside, edge)):
        assert q != p and np.hypot(q[0] - p[0], q[1] - p[1]) < 250, (name, p, q)
        deg, dist = auto_farm_bot.map_polar(*q)
        assert dist > edge[deg], (name, p, q)  # really outside
        assert auto_farm_bot.move_out([q], edge) == [q], (name, q)  # and stays put when checked again
    assert auto_farm_bot.move_out(fine, edge) == fine, name
assert auto_farm_bot.red_edge(np.zeros((1440, 3216, 3), np.uint8)) is None
assert auto_farm_bot.move_out([(1, 2)], None) == [(1, 2)]
print("red area ok")

# loot side: finds the loot buildings, and the heroes' spot is free, outside the red line and nearer the loot
for name, least, side in (("red_grass.jpg", 14, lambda x, y: x > 1608 and y > 662), ("red_stone.jpg", 13, lambda x, y: x > 1608 and y > 662)):
    img = cv2.imread(os.path.join(auto_farm_bot.SCREENS_DIR, name))
    edge, found = auto_farm_bot.red_edge(img), auto_farm_bot.loot_buildings(img)
    assert len(found) >= least and {"gold", "elixir", "collector", "mine"} <= {k for k, _, _ in found}, (name, found)
    assert sum(k == "gold" for k, _, _ in found) == 4, (name, found)  # two different levels on red_stone
    troop_points = [(1020, 77), (595, 937), (2323, 1140)]
    spot, *others = auto_farm_bot.loot_spots(img, edge, troop_points)
    assert spot in auto_farm_bot.free_spots(edge) and side(*spot), (name, spot)
    assert sorted(others) == sorted(troop_points) and others[0] == (2323, 1140), (name, others)  # then the troops' points by loot
    assert auto_farm_bot.loot_spots(img, None, troop_points) == others  # red line not found
empty = np.zeros((1440, 3216, 3), np.uint8)
assert auto_farm_bot.loot_buildings(empty) == [] and auto_farm_bot.loot_spots(empty, edge, troop_points) == troop_points

# attack: heroes and siege machine go to the loot side, troops and spells do not
saved = [(n, getattr(auto_farm_bot, n)) for n in ("screenshot", "tap", "run_helper", "sleep_watching", "PICK_REWARD", "check_keys", "red_edge", "loot_spots", "not_dropped", "SMART_HERO_DROP", "known_cards")]
auto_farm_bot.not_dropped = lambda img, cards: []
did = {}
auto_farm_bot.screenshot = lambda fmt="gray": bar_frame("bar_one.png")
auto_farm_bot.tap = lambda x, y: None
auto_farm_bot.run_helper = lambda name, *args: did.setdefault(name, []).append(args) and None
auto_farm_bot.sleep_watching = lambda s: None
auto_farm_bot.check_keys = lambda: None
auto_farm_bot.PICK_REWARD = False
auto_farm_bot.red_edge = lambda img: None
auto_farm_bot.SMART_HERO_DROP = True
first = auto_farm_bot.drop_points("rapid_taps.py", None)
auto_farm_bot.loot_spots = lambda *a: [(2215, 1101), (1, 2)]
auto_farm_bot.attack()
(siege_at, siege), (hero_at, *heroes) = did["heroes.py"]
assert siege_at == hero_at == "2215,1101" and near([siege, *heroes], [819, 1022, 1216, 1408, 1602]) and did["spell.py"] == [()], did
assert did["rapid_taps.py"] == [(auto_farm_bot.tap_loops(23, len(first)), *first)], did
did.clear()
auto_farm_bot.SMART_HERO_DROP = False  # setting off: no pictures, no loot, the fixed points
auto_farm_bot.known_cards = lambda img: 1 / 0
auto_farm_bot.loot_spots = lambda *a: 1 / 0
auto_farm_bot.attack()
(siege_at, siege), (hero_at, *heroes) = did["heroes.py"]
assert (siege_at, hero_at) == ("2323,1140", "595,937") and near([siege, *heroes], [819, 1021, 1215, 1408, 1602]), did
for n, v in saved:
    setattr(auto_farm_bot, n, v)
print("loot side ok")

# no drop spot closer in than the red line is on that side, even where the line is hidden (heroes once stayed on the bar)
edge = np.full(360, 1300.0)
edge[100:140] = 0      # hidden
edge[200:230] = 1150   # a wall inside the base seen through a gap
spots = auto_farm_bot.free_spots(edge)
assert len(spots) > 100 and all(auto_farm_bot.map_polar(*s)[1] > 1330 for s in spots)

# one side's line completely hidden, so only a wall was found there: no drop spots on that side
edge = np.full(360, 1300.0)
edge[90:180] = 990
assert not any(110 < auto_farm_bot.map_polar(*s)[0] < 160 for s in auto_farm_bot.free_spots(edge))
assert len(auto_farm_bot.free_spots(edge)) > 80

# cards still on the bar are recognised by their missing health bar, and retried at the next spots
cards = [819, 1021, 1215, 1408, 1602]
def card_frame(name):
    img = np.zeros((1440, 3216, 3), np.uint8)
    img[1130:1180, 740:1680] = cv2.imread(os.path.join(auto_farm_bot.SCREENS_DIR, name))
    return img
assert auto_farm_bot.not_dropped(card_frame("cards_dropped.png"), cards) == []
assert auto_farm_bot.not_dropped(card_frame("cards_left.png"), cards) == cards
saved = [(n, getattr(auto_farm_bot, n)) for n in ("screenshot", "tap", "run_helper", "sleep_watching", "PICK_REWARD", "check_keys", "red_edge", "loot_spots", "not_dropped", "SMART_HERO_DROP")]
auto_farm_bot.screenshot = lambda fmt="gray": bar_frame("bar_one.png")
auto_farm_bot.tap = lambda x, y: None
auto_farm_bot.run_helper = lambda name, *args: did.append(args) if name == "heroes.py" else None
auto_farm_bot.sleep_watching = lambda s: None
auto_farm_bot.check_keys = lambda: None
auto_farm_bot.PICK_REWARD = False
auto_farm_bot.red_edge = lambda img: None
auto_farm_bot.SMART_HERO_DROP = True
auto_farm_bot.loot_spots = lambda *a: [(1312, 163), (595, 937), (2323, 1140), (1, 2)]
for left, retries in (([[]], []), ([[819, 1021], []], [("595,937", 819, 1021)]),
                      ([[1021], [1021], [1021]], [("595,937", 1021), ("2323,1140", 1021)])):
    did = []
    auto_farm_bot.not_dropped = lambda img, cards: left.pop(0)
    auto_farm_bot.attack()
    assert did[0][0] == did[1][0] == "1312,163" and did[2:] == retries, did
for n, v in saved:
    setattr(auto_farm_bot, n, v)
print("hero retry ok")

# your own full dark elixir bar and rocks beside the base are not loot buildings
scene = np.zeros((1440, 3216, 3), np.uint8)
scene[200:330, 2560:2740] = cv2.imread(os.path.join(auto_farm_bot.SCREENS_DIR, "storage_bar_full.png"))
scene[560:900, 0:420] = cv2.imread(os.path.join(auto_farm_bot.SCREENS_DIR, "rocks.jpg"))
assert auto_farm_bot.loot_buildings(scene) == [], auto_farm_bot.loot_buildings(scene)
print("no false loot ok")

# open_game: on opens the game at the start; off waits for you, and never opens it before the game was seen once
with tempfile.TemporaryDirectory() as d:
    path = os.path.join(d, "settings.ini")
    for extra, want in (("open_game = off\n", False), ("open_game = on\n", True), ("", True)):  # older file without it: on
        with open(path, "w") as f:
            f.write(ini + extra)
        auto_farm_bot._settings_mtime = None
        assert auto_farm_bot.load_settings(path) and auto_farm_bot.OPEN_GAME is want, extra
import contextlib
import io
names = ("start_game", "restart_game", "game_running", "load_settings", "stable_screen", "reward_visible", "time", "cv2", "OPEN_GAME", "MAX_RESTARTS")
saved = [(n, getattr(auto_farm_bot, n)) for n in names]
clock = iter(range(0, 100000, 10))
auto_farm_bot.time = type("T", (), {"time": staticmethod(lambda: next(clock)), "sleep": staticmethod(lambda s: None)})
auto_farm_bot.start_game = lambda: opened.append("start")
auto_farm_bot.restart_game = lambda: opened.append("restart")
auto_farm_bot.game_running = lambda: False
auto_farm_bot.reward_visible = lambda img: False
auto_farm_bot.load_settings = lambda: False
auto_farm_bot.MAX_RESTARTS = 1


def screens_then_stop(screens):
    left = iter(screens)

    def next_screen(templates):
        name = next(left, "stop")
        if name == "stop":
            raise KeyboardInterrupt
        return name, None
    return next_screen


for on, screens, want in ((True, [], ["start"]), (True, [None] * 4, ["start", "restart"]),
                          (False, [None] * 20, []), (False, [None, "battle", None, None, None], ["restart"])):
    opened = []
    auto_farm_bot.OPEN_GAME = on
    auto_farm_bot.stable_screen = screens_then_stop(screens)
    tapped, auto_farm_bot.tap = auto_farm_bot.tap, lambda *a: None
    attacked, auto_farm_bot.attack = auto_farm_bot.attack, lambda: None
    waited, auto_farm_bot.wait_until_left = auto_farm_bot.wait_until_left, lambda *a, **k: None
    with contextlib.redirect_stdout(io.StringIO()) as shown:
        auto_farm_bot.run()
    auto_farm_bot.tap, auto_farm_bot.attack, auto_farm_bot.wait_until_left = tapped, attacked, waited
    assert opened == want, (on, screens, opened)
    assert ("Waiting for you to open" in shown.getvalue()) is not on
for n, v in saved:
    setattr(auto_farm_bot, n, v)
print("open game ok")

# troop taps: as many loops as the troop count needs
assert [auto_farm_bot.tap_loops(c, 11) for c in (2, 10, 11, 23, 64, None)] == [1, 1, 2, 3, 7, 2]
sent = []
import sys
real_run, auto_farm_bot.subprocess.run = auto_farm_bot.subprocess.run, lambda cmd, **k: sent.append(cmd)
real_argv = sys.argv
for argv, want in ((["3", "10,20", "30,40"], ["input tap 10 20", "input tap 30 40"] * 3), ([], None)):
    sys.argv = ["rapid_taps.py", *argv]
    runpy.run_path(os.path.join(auto_farm_bot.HERE, "rapid_taps.py"), run_name="__main__")
    taps = sent.pop()[2].split(" ; ")
    assert taps == want if want else len(taps) == 2 * len(auto_farm_bot.drop_points("rapid_taps.py", None)), taps
sys.argv, auto_farm_bot.subprocess.run = real_argv, real_run
print("troop loops ok")

# smart_hero_drop: read from the settings; off when an older settings.ini doesn't have it
with tempfile.TemporaryDirectory() as d:
    path = os.path.join(d, "settings.ini")
    for extra, want in (("smart_hero_drop = on\n", True), ("smart_hero_drop = off\n", False), ("", False)):
        with open(path, "w") as f:
            f.write(ini + extra)
        auto_farm_bot._settings_mtime = None
        assert auto_farm_bot.load_settings(path) and auto_farm_bot.SMART_HERO_DROP is want, extra
print("loot side setting ok")
