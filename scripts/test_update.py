"""Offline tests for update.py: python3 -I scripts/test_update.py"""
import importlib.util
import json
import os
import tempfile
from datetime import datetime, timedelta, timezone

spec = importlib.util.spec_from_file_location("update", os.path.join(os.path.dirname(os.path.abspath(__file__)), "update.py"))
U = importlib.util.module_from_spec(spec)
spec.loader.exec_module(U)
U.time.sleep = lambda s: None  # no waiting between fake requests

checks = 0
def eq(a, b, msg):
    global checks
    assert a == b, f"{msg}: expected {b!r}, got {a!r}"
    checks += 1


# --- Great-upgrade rules -------------------------------------------------------------------------
def item(slot, iid, q, req, name=None):
    return {"name": "X", "slot": slot, "item_id": iid, "item": name or f"item{iid}", "quality": q, "req_level": req}

def kinds(before, after):
    return sorted((u["slot"], u["kind"]) for u in U.find_upgrades("X", "t", before, after))

base = [item("HEAD", 1, "uncommon", 20), item("FINGER_1", 2, "uncommon", 18), item("FINGER_2", 3, "common", 10),
        item("CHEST", 4, "uncommon", 22), item("SHIRT", 5, "common", None)]
eq(kinds([], base), [], "first lookup gives no upgrades")
eq(kinds(base, base), [], "same gear gives no upgrades")
swapped = [item("HEAD", 1, "uncommon", 20), item("FINGER_1", 3, "common", 10), item("FINGER_2", 2, "uncommon", 18),
           item("CHEST", 4, "uncommon", 22), item("SHIRT", 5, "common", None)]
eq(kinds(base, swapped), [], "rings swapping slots is not an upgrade")
ring_moved = [item("HEAD", 1, "uncommon", 20), item("FINGER_1", 3, "common", 10), item("FINGER_2", 20, "rare", 18),
              item("CHEST", 4, "uncommon", 22), item("SHIRT", 5, "common", None)]
eq(kinds(base, ring_moved), [("FINGER_2", "rare")], "new blue ring compared with the green ring it pushed out, not the one that moved")
two_rings = base[:1] + [item("FINGER_1", 21, "uncommon", 26), item("FINGER_2", 22, "rare", 17)] + base[3:]
eq(kinds(base, two_rings), [("FINGER_1", "jump"), ("FINGER_2", "rare")], "two new rings each compared with the ring in their slot")
axe_tip = '<b>Whirlwind Axe</b><br>Item Level <!--ilvl-->40</td><td>Two-Hand</td><th>Axe</th><span>(35.56 damage per second)</span>'
eq(U.parse_tooltip(axe_tip), {"ilvl": 40, "dps": 35.56, "two_hand": True}, "tooltip: item level, dps, two-hand")
eq(U.parse_tooltip("<b>Ring</b> Item Level 22"), {"ilvl": 22, "dps": None, "two_hand": False}, "tooltip without damage")
eq(U.parse_tooltip(None), {"ilvl": None, "dps": None, "two_hand": False}, "missing tooltip")

def with_info(g, ilvl=None, dps=None, two_hand=False):
    return {**g, "ilvl": ilvl, "dps": dps, "two_hand": two_hand}
mace = with_info(item("MAIN_HAND", 30, "rare", None, "Defender of Dalaran"), 36, 31.21, True)
axe = with_info(item("MAIN_HAND", 31, "rare", None, "Whirlwind Axe"), 40, 35.56, True)
eq(U.upgrade_kind(mace, axe), "dps", "same-quality weapon with 14% more damage per second")
eq(U.upgrade_kind(axe, with_info(item("MAIN_HAND", 32, "rare", None), 41, 37.0, True)), None, "4% more damage is not great")
eq(U.upgrade_kind(axe, with_info(item("MAIN_HAND", 33, "common", None, "Fishing Pole"), 5, 2.0)), None, "a fishing pole is no upgrade")
green_chest = with_info(item("CHEST", 40, "uncommon", None), 20)
eq(U.upgrade_kind(green_chest, with_info(item("CHEST", 41, "uncommon", None), 34)), "score", "green chest 14 item levels higher")
eq(U.upgrade_kind(green_chest, with_info(item("CHEST", 42, "uncommon", None), 28)), None, "green chest 8 item levels higher is not great")
green_ring = with_info(item("FINGER_1", 43, "uncommon", None), 20)
eq(U.upgrade_kind(green_ring, with_info(item("FINGER_1", 44, "uncommon", None), 34)), None, "rings weigh less: 14 levels is not great")
eq(round(U.item_score(axe), 1), 81.2, "axe score: (40 - 0.75) / 1.8 * 2 * 1.8618")
eq(U.upgrade_kind(with_info(item("CHEST", 45, "uncommon", None), 40), with_info(item("CHEST", 46, "rare", None), 20)), None, "a much lower blue item is not an upgrade")
eq(U.upgrade_kind(with_info(item("CHEST", 47, "uncommon", None), 23), with_info(item("CHEST", 48, "rare", None), 20)), "rare", "a slightly lower blue item still beats the green")
eq(U.upgrade_kind(item("CHEST", 49, "uncommon", 20), item("CHEST", 50, "rare", 15)), "rare", "blue counts when item levels are unknown")
eq(kinds(base, base[:3] + [item("CHEST", 9, "rare", 24)] + base[4:]), [("CHEST", "rare")], "green to blue")
eq(kinds(base, base[:3] + [item("CHEST", 9, "epic", 24)] + base[4:]), [("CHEST", "epic")], "green to purple")
eq(kinds(base, base[:3] + [item("CHEST", 9, "uncommon", 30)] + base[4:]), [("CHEST", "jump")], "8+ levels higher")
eq(kinds(base, base[:3] + [item("CHEST", 9, "uncommon", 29)] + base[4:]), [], "7 levels higher is not enough")
eq(kinds(base, base[:3] + [item("CHEST", 9, "common", 40)] + base[4:]), [], "lower quality never counts as a jump")
tome = item("OFF_HAND", 60, "uncommon", None, "Dwarven Tome")
eq(U.upgrade_kind(tome, item("OFF_HAND", 61, "uncommon", 10, "Simple Branch")), None, "no level requirement on the old item is not level 0")
eq(U.upgrade_kind({**tome, "ilvl": 17}, {**item("OFF_HAND", 61, "uncommon", 10), "ilvl": 15}), None,
   "with item levels known, a lower item level is no upgrade whatever the required level")
eq(U.upgrade_kind({**item("CHEST", 62, "uncommon", 10), "ilvl": 20}, {**item("CHEST", 63, "uncommon", 30), "ilvl": 22}), None,
   "item levels decide over a big required-level jump")
eq(kinds(base, base + [item("LEGS", 10, "uncommon", 15)]), [("LEGS", "filled")], "empty slot filled with a green")
eq(kinds(base, base + [item("LEGS", 10, "common", 15)]), [], "empty slot filled with a white is not great")
eq(kinds(base, base[:4] + [item("SHIRT", 11, "epic", 1)]), [], "shirts never count")
eq(U.gear_score([axe, with_info(item("SHIRT", 12, "epic", 1), 60)]), 81, "gear score adds item scores, shirts left out")
eq(U.gear_score([item("HEAD", 13, "rare", 20)]), 0, "items without an item level add nothing")

# --- Enriching items -----------------------------------------------------------------------------
cache = {"7": {"ilvl": 30, "dps": None, "two_hand": False}}
new = U.enrich([{"item_id": 7, "blizzard_dps": None, "blizzard_two_hand": False},
                {"item_id": 8, "blizzard_dps": 20.5, "blizzard_two_hand": True}], cache)
eq(new, [{"item_id": 7, "ilvl": 30, "dps": None, "two_hand": False}, {"item_id": 8, "ilvl": None, "dps": 20.5, "two_hand": True}],
   "cache first; a weapon Wowhead doesn't know keeps Blizzard's damage per second")
eq(U.enrich([{"item_id": 9, "ilvl": 25, "dps": 10.0, "two_hand": True}], {}), [{"item_id": 9, "ilvl": 25, "dps": 10.0, "two_hand": True}],
   "stored values stay when the cache doesn't know the item")

# --- Blizzard's answers --------------------------------------------------------------------------
def b_item(slot, iid, name, q, req=None, dps=None, two=False):
    it = {"slot": {"type": slot}, "item": {"id": iid}, "name": name, "quality": {"type": q.upper()},
          "inventory_type": {"type": "TWOHWEAPON" if two else slot}}
    if req:
        it["requirements"] = {"level": {"value": req}}
    if dps:
        it["weapon"] = {"dps": {"value": dps}}
    return it

def ms(ts):
    return int(U.parse(ts).timestamp() * 1000)

def blizzard(cid, level, logout, items, guild="Crew", hks=3, spec_points=(("Arms", 11), ("Fury", 5))):
    return {
        "": (200, {"id": cid, "level": level, "last_login_timestamp": ms(logout), "race": {"name": "Human"},
                   "character_class": {"name": "Warrior"}, "faction": {"name": "Alliance"}, "ruleset": {"name": "PvP"},
                   "guild": {"name": guild} if guild else None}),
        "/equipment": (200, {"equipped_items": items}),
        "/specializations": (200, {"specialization_groups": [
            {"is_active": False, "specializations": [{"specialization": {"name": "Protection"}, "spent_points": 40}]},
            {"is_active": True, "specializations": [{"specialization": {"name": n}, "spent_points": p} for n, p in spec_points]}]}),
        "/pvp-summary": (200, {"honorable_kills": hks, "pvp_rank": 0}),
        "/character-media": (200, {"assets": [{"key": "avatar", "value": f"https://render.example/{cid}-avatar.jpg"}]}),
    }

snap = U.snapshot(*(blizzard(5, 21, "2026-12-08T21:17:53Z",
                             [b_item("MAIN_HAND", 31, "Axe", "rare", 35, 35.7412, True), b_item("NECK", 32, "Locket", "uncommon")],
                             guild=None)[k][1] for k in ("", "/equipment", "/specializations", "/pvp-summary")))
eq(snap["last_active"], "2026-12-08T21:17:53Z", "logout from Blizzard's timestamp, no clock fix needed")
eq((snap["spec"], snap["guild"], snap["honorable_kills"], snap["ruleset"]), ("Arms", "", 3, "PvP"),
   "spec with most points in the active group; no guild is empty text")
eq(snap["equipment"], [
    {"slot": "MAIN_HAND", "item_id": 31, "item": "Axe", "quality": "rare", "req_level": 35, "blizzard_dps": 35.74, "blizzard_two_hand": True},
    {"slot": "NECK", "item_id": 32, "item": "Locket", "quality": "uncommon", "req_level": None, "blizzard_dps": None, "blizzard_two_hand": False}],
   "items: slot, id, name, quality in lower case, required level or None, weapon damage")


class FakeAPI:
    def __init__(self):
        self.chars, self.calls = {}, []

    def character(self, region, name, sub=""):
        self.calls.append((name, sub))
        return self.chars.get(name, {}).get(sub, (404, {"code": 404}))


class FakeWeb:
    def __init__(self):
        self.tips, self.modified, self.downloads = {}, {}, []

    def __call__(self, url, data=None, headers=None, method=None, timeout=20):
        if "wowhead" in url:
            iid = url.rsplit("/", 1)[1]
            return (200, {}, json.dumps({"tooltip": self.tips[iid]}).encode()) if iid in self.tips else (503, {}, b"")
        if url.endswith("-avatar.jpg"):
            if method == "HEAD":
                return 200, {"Last-Modified": self.modified.get(url, "Mon, 30 Nov 2026 00:42:39 GMT")}, b""
            self.downloads.append(url)
            return 200, {}, b"\xff\xd8 jpeg"
        raise AssertionError("unexpected request " + url)


with tempfile.TemporaryDirectory() as repo:
    os.makedirs(os.path.join(repo, "data"))
    files = lambda: {n: open(os.path.join(repo, "data", n)).read() for n in sorted(os.listdir(os.path.join(repo, "data")))}
    data = lambda n: json.load(open(os.path.join(repo, "data", n)))
    log = []
    def go(api, web, when):
        log.clear()
        return U.run(repo, api, datetime.fromisoformat(when.replace("Z", "+00:00")), web, log.append)
    with open(os.path.join(repo, "crew.json"), "w") as f:
        json.dump([{"name": "Ann Axe", "region": "eu", "player": "Sam"}, {"name": "Bo Bow"}], f)
    api, web = FakeAPI(), FakeWeb()
    web.tips = {"31": axe_tip, "41": "<b>Shirt</b> Item Level 1"}
    gear1 = [b_item("MAIN_HAND", 31, "Whirlwind Axe", "rare", None, 35.56, True), b_item("CHEST", 40, "Old Chest", "uncommon", 20),
             b_item("SHIRT", 41, "Shirt", "common")]
    api.chars["Ann Axe"] = blizzard(5, 20, "2026-12-01T20:00:00Z", gear1)
    api.chars["Bo Bow"] = blizzard(6, 15, "2026-12-01T19:00:00Z", [b_item("CHEST", 50, "Tunic", "uncommon", 12)], hks=0)

    eq(go(api, web, "2026-12-01T21:00:00Z"), 0, "first run succeeds")
    ann = next(c for c in data("characters.json") if c["name"] == "Ann Axe")
    eq({k: ann[k] for k in ("player", "region", "ruleset", "faction", "race", "class", "spec", "level", "honorable_kills", "guild", "last_active", "portrait")},
       {"player": "Sam", "region": "EU", "ruleset": "PvP", "faction": "Alliance", "race": "Human", "class": "Warrior", "spec": "Arms",
        "level": 20, "honorable_kills": 3, "guild": "Crew", "last_active": "2026-12-01T20:00:00Z", "portrait": "portraits/5.jpg"},
       "new character's card from Blizzard")
    eq(ann["armory_url"], "https://classic-armory.org/character/eu/forever/pvp/Ann%20Axe", "armory link")
    eq(ann["gearscore"], 81, "gear score counted from items with an item level")
    eq(data("levels.json"), [{"name": "Ann Axe", "at": "2026-12-01T21:00:00Z", "level": 20, "source": "Blizzard", "logout": "2026-12-01T20:00:00Z"},
                             {"name": "Bo Bow", "at": "2026-12-01T21:00:00Z", "level": 15, "source": "Blizzard", "logout": "2026-12-01T19:00:00Z"}],
       "one level point per new character, with its logout")
    eq(data("upgrades.json"), [], "a first lookup has nothing to compare with")
    eq(open(os.path.join(repo, "site", "portraits", "5.jpg"), "rb").read(), b"\xff\xd8 jpeg", "portrait saved")
    eq(sorted(data("items.json")), ["31", "41"], "only items Wowhead answered for are cached")

    before, downloads, calls = files(), len(web.downloads), len(api.calls)
    eq(go(api, web, "2026-12-01T22:00:00Z"), 0, "second run succeeds")
    eq(files(), before, "an hour without play changes no file")
    eq(len(web.downloads), downloads, "an unchanged portrait isn't downloaded again")
    eq(log[-1].endswith("Files changed: none"), True, "the log says nothing changed")
    eq([c for c in api.calls[calls:] if c[1] == "/character-media"], [], "the portrait address is remembered, not asked for every hour")

    # Ann plays: level 21, a purple chest and a redrawn portrait. Wowhead is down for the new chest.
    api.chars["Ann Axe"] = blizzard(5, 21, "2026-12-02T20:30:00Z", gear1[:1] + [b_item("CHEST", 42, "Shiny Chest", "epic", 21)] + gear1[2:])
    web.modified["https://render.example/5-avatar.jpg"] = "Wed, 02 Dec 2026 20:31:00 GMT"
    eq(go(api, web, "2026-12-02T21:00:00Z"), 0, "run after a play session succeeds")
    eq(any("DING Ann Axe: 20 -> 21" in line for line in log), True, "ding reported")
    up = data("upgrades.json")
    eq([(u["name"], u["item"], u["kind"], u["old_item"], u["logout"]) for u in up],
       [("Ann Axe", "Shiny Chest", "epic", "Old Chest", "2026-12-02T20:30:00Z")], "upgrade recorded with the logout that saved it")
    eq([p["level"] for p in data("levels.json") if p["name"] == "Ann Axe"], [20, 21], "level point added for the new session")
    eq(len(web.downloads), downloads + 1, "a redrawn portrait is downloaded")
    eq(next(c for c in data("characters.json") if c["name"] == "Ann Axe")["portrait_modified"], "Wed, 02 Dec 2026 20:31:00 GMT", "portrait date kept")

    # A new weapon Wowhead doesn't know: the damage per second rule still works with Blizzard's number.
    api.chars["Ann Axe"] = blizzard(5, 21, "2026-12-03T20:00:00Z", [b_item("MAIN_HAND", 33, "Big Axe", "rare", None, 41.0, True)] + gear1[1:])
    go(api, web, "2026-12-03T21:00:00Z")
    eq([(u["item"], u["kind"], u["dps"]) for u in data("upgrades.json")][-1], ("Big Axe", "dps", 41.0), "weapon upgrade found with Blizzard's damage")

    # Blizzard stops finding Bo while Ann is fine: Bo's data stays for 30 days, then goes.
    bo = api.chars.pop("Bo Bow")
    before = files()
    go(api, web, "2026-12-04T21:00:00Z")
    eq(next(c for c in data("characters.json") if c["name"] == "Bo Bow")["missing_since"], "2026-12-04T21:00:00Z", "missing since noted")
    eq(any("Bo Bow" in line and "doesn't find" in line for line in log), True, "missing character warned about")
    go(api, web, "2026-12-20T21:00:00Z")
    eq(any(c["name"] == "Bo Bow" for c in data("characters.json")), True, "kept within 30 days")
    api.chars["Bo Bow"] = bo
    go(api, web, "2026-12-21T21:00:00Z")
    eq("missing_since" in next(c for c in data("characters.json") if c["name"] == "Bo Bow"), False, "found again: no longer missing")
    api.chars.pop("Bo Bow")
    go(api, web, "2026-12-22T21:00:00Z")
    go(api, web, "2027-01-21T21:00:00Z")
    eq(any(c["name"] == "Bo Bow" for c in data("characters.json")), False, "gone after 30 days missing")
    eq(any(p["name"] == "Bo Bow" for p in data("levels.json")) or any(g["name"] == "Bo Bow" for g in data("gear.json")), False,
       "its level points and gear are gone too")
    eq(os.path.exists(os.path.join(repo, "site", "portraits", "6.jpg")), False, "and its portrait")

    # Every lookup failing at once is an API problem: nothing changes and the run fails.
    saved_ann = api.chars.pop("Ann Axe")
    before = files()
    eq(go(api, web, "2027-01-22T21:00:00Z"), 1, "all characters failing fails the run")
    eq(files(), before, "and changes nothing, so no one is marked missing")
    api.chars["Ann Axe"] = saved_ann

    # A server error for one character leaves its data alone.
    api.chars["Ann Axe"] = {**saved_ann, "/equipment": (500, None)}
    api.chars["Cy Clone"] = blizzard(7, 30, "2027-01-22T10:00:00Z", [])
    with open(os.path.join(repo, "crew.json"), "w") as f:
        json.dump([{"name": "Ann Axe"}, {"name": "Cy Clone"}], f)
    before_ann = next(c for c in data("characters.json") if c["name"] == "Ann Axe")
    eq(go(api, web, "2027-01-22T22:00:00Z"), 0, "one failing character doesn't fail the run")
    eq(next(c for c in data("characters.json") if c["name"] == "Ann Axe"), before_ann, "its card is unchanged")
    eq(any("Ann Axe" in line and "didn't answer" in line for line in log), True, "and the run warns about it")

    # Taking someone off crew.json removes their data at the next run.
    api.chars["Ann Axe"] = saved_ann
    with open(os.path.join(repo, "crew.json"), "w") as f:
        json.dump([{"name": "Cy Clone"}], f)
    go(api, web, "2027-01-22T23:00:00Z")
    eq([c["name"] for c in data("characters.json")], ["Cy Clone"], "removed from crew.json: card gone")
    eq([u for u in data("upgrades.json") if u["name"] == "Ann Axe"], [], "upgrades gone")
    eq(os.path.exists(os.path.join(repo, "site", "portraits", "5.jpg")), False, "portrait gone")

    with open(os.path.join(repo, "crew.json"), "w") as f:
        json.dump([{"name": "Cy Clone"}, {"name": "Cy Clone"}], f)
    eq(go(api, web, "2027-01-23T00:00:00Z"), 1, "a name listed twice stops the run")

print(f"update tests passed: {checks} checks")
