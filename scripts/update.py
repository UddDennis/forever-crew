"""Hourly update for the Forever Crew site.

    python3 -I scripts/update.py [repo_dir]

Looks up every character listed in crew.json on Blizzard's World of Warcraft profile API, merges
the result into data/, records dings and great upgrades, and downloads portraits that Blizzard has
redrawn into site/portraits/. A file is only rewritten when its content changes, so an hour without
play leaves the repository as it was.

Needs BLIZZARD_CLIENT_ID and BLIZZARD_CLIENT_SECRET in the environment (a client created on
develop.battle.net). Item levels and weapon damage come from Wowhead's Forever item tooltips and are
kept in data/items.json, so each item is fetched once. When Wowhead doesn't answer, weapons still
get their damage per second from Blizzard.

The Forever namespaces (profile-forever-{region}) work, but Blizzard hasn't documented them yet.
"""
import base64
import json
import os
import re
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timedelta, timezone

QUALITY = {"poor": 0, "common": 1, "uncommon": 2, "rare": 3, "epic": 4, "legendary": 5, "artifact": 5, "heirloom": 5}
COSMETIC_SLOTS = {"SHIRT", "TABARD"}
BIG_JUMP_LEVELS = 8
TOOLTIP = "https://nether.wowhead.com/forever/tooltip/item/{id}"
TOKEN_URL = "https://oauth.battle.net/token"
CHARACTER_API = "https://{region}.api.blizzard.com/profile/wow/character/{slug}{sub}"
ARMORY = "https://classic-armory.org/character/{region}/forever/{ruleset}/{name}"
LOCALES = {"eu": "en_GB", "us": "en_US", "kr": "ko_KR", "tw": "zh_TW"}
SOURCE = "Blizzard"
# Blizzard's API terms allow keeping a character's data for at most 30 days once it is no longer available.
MISSING_DAYS = 30

# A weapon (or wand) counts as a great upgrade at 10% more damage per second.
WEAPON_SLOTS = {"MAIN_HAND", "OFF_HAND", "RANGED"}
DPS_GAIN = 0.10
# Other items count when their gear score for the slot rises this much. The score follows the
# GearScore addon's formula for item levels up to 120: ((item level - A) / B) * slot weight * 1.8618,
# with A and B by quality, and common or poor items scaled down to almost nothing.
SCORE_JUMP = 12
QUALITY_AB = {5: (26, 1.2), 4: (26, 1.2), 3: (0.75, 1.8), 2: (8, 2.0), 1: (0, 2.25), 0: (0, 2.25)}
SLOT_WEIGHT = {"HEAD": 1.0, "NECK": 0.5625, "SHOULDER": 0.75, "BACK": 0.5625, "CHEST": 1.0, "WRIST": 0.5625,
               "HANDS": 0.75, "WAIST": 0.75, "LEGS": 1.0, "FEET": 0.75, "FINGER": 0.5625, "TRINKET": 0.5625,
               "MAIN_HAND": 1.0, "OFF_HAND": 1.0, "RANGED": 0.3164}


def iso(dt):
    return dt.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def parse(ts):
    return datetime.strptime(ts.replace(".000Z", "Z"), "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc)


def load(path, default):
    if not os.path.exists(path):
        return default
    with open(path, encoding="utf-8") as f:
        return json.load(f)


def write_if_changed(path, text):
    """Write `text` to `path` unless the file already holds exactly that. Returns whether it wrote."""
    if os.path.exists(path):
        with open(path, encoding="utf-8") as f:
            if f.read() == text:
                return False
    with open(path, "w", encoding="utf-8") as f:
        f.write(text)
    return True


def save_rows(path, rows):
    return write_if_changed(path, "[\n" + ",\n".join(json.dumps(r, ensure_ascii=False) for r in rows) + "\n]\n")


def request(url, data=None, headers=None, method=None, timeout=20):
    """(HTTP status, headers, body). HTTP errors come back as their status; network errors raise."""
    req = urllib.request.Request(url, data=data, headers=headers or {}, method=method)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return r.status, r.headers, r.read()
    except urllib.error.HTTPError as e:
        return e.code, e.headers, e.read()


def parse_tooltip(html):
    text = re.sub(r"<[^>]+>", " ", html or "")
    ilvl = re.search(r"Item Level\s*(\d+)", text)
    dps = re.search(r"\(([\d.]+) damage per second\)", text)
    return {"ilvl": int(ilvl.group(1)) if ilvl else None, "dps": float(dps.group(1)) if dps else None,
            "two_hand": bool(re.search(r"\bTwo-Hand\b", text))}


def item_info(cache, ids, send=request):
    """Fill `cache` (item id as text -> {ilvl, dps, two_hand}) for every id, fetching only what is missing.
    An item Wowhead doesn't answer for stays out of the cache, so the next run tries it again."""
    for iid in sorted({str(i) for i in ids} - set(cache)):
        try:
            status, _, body = send(TOOLTIP.format(id=iid))
            if status != 200:
                raise RuntimeError(f"HTTP {status}")
            cache[iid] = parse_tooltip(json.loads(body).get("tooltip"))
        except Exception as e:  # an item we can't read falls back to the other rules
            print(f"no Wowhead tooltip for item {iid}: {e}", file=sys.stderr)
        time.sleep(0.2)
    return cache


def enrich(items, cache):
    """Item level, damage per second and two-hand flag from the cache. Items the cache doesn't know keep
    what they have; new items from Blizzard bring weapon damage and the two-hand flag along."""
    for g in items:
        blizzard_dps = g.pop("blizzard_dps", None)
        blizzard_two_hand = g.pop("blizzard_two_hand", None)
        info = cache.get(str(g["item_id"]))
        if info is not None:
            g["ilvl"], g["dps"], g["two_hand"] = info.get("ilvl"), info.get("dps"), info.get("two_hand", False)
        else:
            g.setdefault("ilvl", None)
            if blizzard_dps is not None or "dps" not in g:
                g["dps"] = blizzard_dps
            if blizzard_two_hand is not None or "two_hand" not in g:
                g["two_hand"] = bool(blizzard_two_hand)
    return items


def slot_group(slot):
    """FINGER_1 and FINGER_2 are one kind of slot, as are the two trinket slots."""
    return slot.rsplit("_", 1)[0] if slot.startswith(("FINGER_", "TRINKET_")) else slot


def item_score(g):
    if g.get("ilvl") is None:
        return None
    q = QUALITY.get(g["quality"], 1)
    a, b = QUALITY_AB[min(q, 5)]
    scale = 0.005 if q <= 1 else (1.3 if q >= 5 else 1.0)
    weight = 2.0 if g.get("two_hand") else SLOT_WEIGHT.get(slot_group(g["slot"]), 0.0)
    return max(0.0, (g["ilvl"] - a) / b) * weight * 1.8618 * scale


def gear_score(items):
    """The character's gear score: every scored item added up, shirts and tabards left out."""
    return round(sum(s for g in items if g["slot"] not in COSMETIC_SLOTS for s in [item_score(g)] if s is not None))


def upgrade_kind(old, new):
    """Why `new` counts as a great upgrade over `old` (the item it replaced), or None."""
    q_new = QUALITY.get(new["quality"], 1)
    q_old = QUALITY.get(old["quality"], 1) if old else -1
    s_new, s_old = item_score(new), item_score(old) if old else None
    # A better color only counts when the item isn't a step down overall (when both scores are known).
    not_worse = s_new is None or s_old is None or s_new >= s_old
    if q_new >= 4 and q_new > q_old and not_worse:
        return "epic"
    if q_new == 3 and q_new > q_old and not_worse:
        return "rare"
    if old is None:
        return "filled" if q_new >= 2 else None
    if new["slot"] in WEAPON_SLOTS and new.get("dps") and old.get("dps") and new["dps"] >= old["dps"] * (1 + DPS_GAIN):
        return "dps"
    if s_new is not None and s_old is not None:
        return "score" if s_new - s_old >= SCORE_JUMP else None
    # Without item levels, fall back to the required level, but only when both items have one:
    # an item with no requirement isn't a level 0 item.
    if (q_new >= q_old and new["req_level"] is not None and old["req_level"] is not None
            and new["req_level"] - old["req_level"] >= BIG_JUMP_LEVELS):
        return "jump"
    return None


def find_upgrades(name, at, before, after):
    """Items new to this character (not just moved between ring or trinket slots) that are a big step up.

    Each new item is compared with the item it pushed out: one that is no longer equipped, from the same
    kind of slot, preferring the exact slot. With nothing pushed out, it filled an empty slot."""
    if not before:
        return []  # first lookup: nothing to compare with
    old_ids = {g["item_id"] for g in before}
    new_ids = {g["item_id"] for g in after}
    removed = [g for g in before if g["item_id"] not in new_ids]
    found = []
    for new in after:
        if new["slot"] in COSMETIC_SLOTS or new["item_id"] in old_ids:
            continue
        same_kind = [g for g in removed if slot_group(g["slot"]) == slot_group(new["slot"])]
        old = next((g for g in same_kind if g["slot"] == new["slot"]), same_kind[0] if same_kind else None)
        if old:
            removed.remove(old)
        kind = upgrade_kind(old, new)
        if kind:
            found.append({"name": name, "at": at, "kind": kind, "slot": new["slot"], "item": new["item"],
                          "item_id": new["item_id"], "quality": new["quality"], "req_level": new["req_level"],
                          "ilvl": new.get("ilvl"), "dps": new.get("dps"),
                          "old_item": old["item"] if old else "", "old_quality": old["quality"] if old else "",
                          "old_req_level": old["req_level"] if old else None,
                          "old_ilvl": old.get("ilvl") if old else None, "old_dps": old.get("dps") if old else None})
    return found


class Blizzard:
    """Blizzard's profile API, with a client-credentials token."""

    def __init__(self, client_id, client_secret, send=request):
        self.send = send
        auth = base64.b64encode(f"{client_id}:{client_secret}".encode()).decode()
        status, _, body = send(TOKEN_URL, data=b"grant_type=client_credentials", method="POST",
                               headers={"Authorization": "Basic " + auth,
                                        "Content-Type": "application/x-www-form-urlencoded"})
        if status != 200:
            raise RuntimeError(f"Blizzard refused the client ID and secret (HTTP {status}). "
                               "Check the BLIZZARD_CLIENT_ID and BLIZZARD_CLIENT_SECRET secrets.")
        self.token = json.loads(body)["access_token"]

    def get(self, url):
        """(status, JSON body or None). Tries once more after a server error, rate limit or network error."""
        status, body = None, b""
        for attempt in (1, 2):
            try:
                status, _, body = self.send(url, headers={"Authorization": f"Bearer {self.token}",
                                                          "Accept": "application/json"})
            except OSError:  # covers network errors and timeouts
                status, body = None, b""
            if status in (200, 404) or attempt == 2:
                break
            time.sleep(3)
        try:
            return status, json.loads(body) if body else None
        except ValueError:
            return status, None

    def character(self, region, name, sub=""):
        slug = urllib.parse.quote(name.strip().lower().replace(" ", "-"))
        query = urllib.parse.urlencode({"namespace": f"profile-forever-{region}", "locale": LOCALES.get(region, "en_US")})
        return self.get(CHARACTER_API.format(region=region, slug=slug, sub=sub) + "?" + query)


def active_spec(specs):
    """The talent tree with the most points in the active talent group, named as Blizzard names it."""
    for group in specs.get("specialization_groups") or []:
        if group.get("is_active"):
            trees = [t for t in group.get("specializations") or [] if t.get("spent_points")]
            if trees:
                return max(trees, key=lambda t: t["spent_points"])["specialization"]["name"]
    return None


def snapshot(profile, equipment, specs, pvp):
    """One character as the dashboard keeps it, from Blizzard's profile, equipment, talents and PvP answers."""
    items = []
    for it in equipment.get("equipped_items") or []:
        dps = ((it.get("weapon") or {}).get("dps") or {}).get("value")
        items.append({"slot": it["slot"]["type"], "item_id": it["item"]["id"], "item": it.get("name", ""),
                      "quality": (it.get("quality") or {}).get("type", "COMMON").lower(),
                      "req_level": ((it.get("requirements") or {}).get("level") or {}).get("value"),
                      "blizzard_dps": round(dps, 2) if dps else None,
                      "blizzard_two_hand": (it.get("inventory_type") or {}).get("type") == "TWOHWEAPON"})
    return {
        "blizzard_id": profile["id"], "level": profile["level"],
        "race": (profile.get("race") or {}).get("name", ""),
        "class": (profile.get("character_class") or {}).get("name", ""),
        "faction": (profile.get("faction") or {}).get("name", ""),
        "ruleset": (profile.get("ruleset") or {}).get("name", ""),
        "guild": (profile.get("guild") or {}).get("name", ""),
        "honorable_kills": pvp.get("honorable_kills", 0),
        # Blizzard saves a character at logout, so this is when the snapshot was taken.
        "last_active": iso(datetime.fromtimestamp(profile["last_login_timestamp"] / 1000, timezone.utc)),
        "spec": active_spec(specs),
        "equipment": items,
    }


def look_up(api, region, name):
    """('ok', snapshot), ('missing', None) when Blizzard answers that it doesn't know the character,
    or ('error', reason) for anything else."""
    status, profile = api.character(region, name)
    if status == 404:
        return "missing", None
    if status != 200 or not profile or "last_login_timestamp" not in profile:
        return "error", f"profile: HTTP {status}"
    parts = []
    for sub in ("/equipment", "/specializations", "/pvp-summary"):
        status, body = api.character(region, name, sub)
        if status != 200 or body is None:
            return "error", f"{sub[1:]}: HTTP {status}"
        parts.append(body)
    return "ok", snapshot(profile, *parts)


class Crew:
    """The data files, loaded."""

    def __init__(self, data_dir):
        self.dir = data_dir
        p = lambda n: os.path.join(data_dir, n)
        self.chars = load(p("characters.json"), [])
        self.levels = load(p("levels.json"), [])
        self.upgrades = load(p("upgrades.json"), [])
        self.items = load(p("items.json"), {})
        self.gear = {}
        for g in load(p("gear.json"), []):
            self.gear.setdefault(g["name"], []).append(g)

    def row(self, name):
        return next((c for c in self.chars if c["name"] == name), None)

    def drop(self, name, site_dir):
        """Remove everything kept about a character, portrait included."""
        row = self.row(name)
        self.chars = [c for c in self.chars if c["name"] != name]
        self.levels = [p for p in self.levels if p["name"] != name]
        self.upgrades = [u for u in self.upgrades if u["name"] != name]
        self.gear.pop(name, None)
        portrait = (row or {}).get("portrait") or ""
        if portrait.startswith("portraits/"):
            path = os.path.join(site_dir, portrait)
            if os.path.exists(path):
                os.remove(path)

    def save(self):
        p = lambda n: os.path.join(self.dir, n)
        gear = [g for c in self.chars for g in self.gear.get(c["name"], [])]
        changed = [n for n, rows in (("characters.json", self.chars), ("levels.json", self.levels),
                                     ("gear.json", gear), ("upgrades.json", self.upgrades)) if save_rows(p(n), rows)]
        if write_if_changed(p("items.json"), json.dumps(self.items, indent=0, sort_keys=True)):
            changed.append("items.json")
        return changed


def merge(crew, entry, snap, now, report):
    """Fold one character's snapshot into the data: card, level history, gear and great upgrades."""
    name = entry["name"]
    region = entry.get("region", "eu").lower()
    row = crew.row(name)
    if row is None:
        row = {"name": name}
        crew.chars.append(row)
        report.append(f"ADDED {name}")
    old_level = row.get("level")
    after = enrich([{"name": name, **g} for g in snap["equipment"]], crew.items)
    logout = snap["last_active"]
    ruleset = snap["ruleset"]
    row.update({
        "player": entry.get("player", ""), "region": region.upper(), "ruleset": ruleset, "faction": snap["faction"],
        "race": snap["race"], "class": snap["class"], "level": snap["level"], "gearscore": gear_score(after),
        "honorable_kills": snap["honorable_kills"], "guild": snap["guild"], "last_active": logout,
        "blizzard_id": snap["blizzard_id"],
    })
    if snap["spec"]:
        row["spec"] = snap["spec"]
    if ruleset in ("PvP", "Normal"):
        row["armory_url"] = ARMORY.format(region=region, ruleset=ruleset.lower(), name=urllib.parse.quote(name))
    row.pop("looked_up", None)  # the site shows when it last checked instead
    row.pop("missing_since", None)

    # One level point per saved play session: Blizzard only changes a character at logout.
    if not any(p["name"] == name and p.get("logout") == logout for p in crew.levels):
        crew.levels.append({"name": name, "at": iso(now), "level": snap["level"], "source": SOURCE, "logout": logout})
    if old_level is not None and snap["level"] != old_level:
        report.append(f"DING {name}: {old_level} -> {snap['level']}")
    for u in find_upgrades(name, iso(now), crew.gear.get(name), after):
        u["logout"] = logout
        crew.upgrades.append(u)
        report.append(f"UPGRADE {name}: {u['kind']} {u['item']} ({u['slot']})")
    crew.gear[name] = after


def update_portrait(api, row, region, site_dir, send=request):
    """Download the portrait when Blizzard has redrawn it. Returns the file written, or None."""
    url = row.get("avatar_url")
    if not url:
        status, media = api.character(region, row["name"], "/character-media")
        assets = {a.get("key"): a.get("value") for a in (media or {}).get("assets") or []} if status == 200 else {}
        url = assets.get("avatar")
        if not url:
            return None  # Blizzard renders portraits some hours after a character first shows up
        row["avatar_url"] = url
    status, headers, _ = send(url, method="HEAD")
    if status != 200:
        row.pop("avatar_url", None)  # ask the API for the current address next time
        return None
    modified = headers.get("Last-Modified")
    rel = f"portraits/{row['blizzard_id']}.jpg"
    path = os.path.join(site_dir, rel)
    if modified and modified == row.get("portrait_modified") and row.get("portrait") == rel and os.path.exists(path):
        return None
    status, _, body = send(url)
    if status != 200 or not body.startswith(b"\xff\xd8"):  # JPEG files start with these bytes
        return None
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "wb") as f:
        f.write(body)
    row["portrait"], row["portrait_modified"] = rel, modified
    return path


def run(repo, api, now, send=request, log=print):
    """One update. Returns the exit code: 0 when done, 1 when no character could be looked up."""
    crew_list = load(os.path.join(repo, "crew.json"), [])
    names = [e["name"] for e in crew_list]
    if len(set(names)) != len(names) or not all(n.strip() for n in names):
        log("::error::crew.json lists a name twice or has an empty name.")
        return 1
    site_dir = os.path.join(repo, "site")
    crew = Crew(os.path.join(repo, "data"))
    report = []

    for row in list(crew.chars):
        if row["name"] not in names:
            crew.drop(row["name"], site_dir)
            report.append(f"REMOVED {row['name']}: no longer in crew.json")

    results = {e["name"]: look_up(api, e.get("region", "eu").lower(), e["name"]) for e in crew_list}
    if crew_list and not any(status == "ok" for status, _ in results.values()):
        # Every character failing at once is Blizzard's API having trouble, not everyone leaving.
        for name, (status, why) in results.items():
            log(f"::error::{name}: {why or 'not found'}")
        log("::error::No character could be looked up, so nothing was changed.")
        return 1

    ids = [g["item_id"] for gear in crew.gear.values() for g in gear]
    ids += [g["item_id"] for status, snap in results.values() if status == "ok" for g in snap["equipment"]]
    item_info(crew.items, ids, send)
    for gear in crew.gear.values():
        enrich(gear, crew.items)

    for entry in crew_list:
        name = entry["name"]
        region = entry.get("region", "eu").lower()
        status, value = results[name]
        if status == "error":
            log(f"::warning::{name}: Blizzard's API didn't answer properly ({value}). Trying again next hour.")
            continue
        if status == "missing":
            row = crew.row(name)
            if row is None:
                report.append(f"{name}: not found on Blizzard yet. Characters show up from level 10, after logging out, "
                              "and only if the account allows community sites and apps.")
                continue
            since = row.setdefault("missing_since", iso(now))
            if now - parse(since) >= timedelta(days=MISSING_DAYS):
                crew.drop(name, site_dir)
                report.append(f"REMOVED {name}: not found on Blizzard for {MISSING_DAYS} days")
            else:
                log(f"::warning::{name}: Blizzard doesn't find this character (since {since}). If that lasts "
                    f"{MISSING_DAYS} days, its data is removed, as Blizzard's terms require.")
            continue
        merge(crew, entry, value, now, report)
        try:
            path = update_portrait(api, crew.row(name), region, site_dir, send)
            if path:
                report.append(f"PORTRAIT {name}")
        except OSError as e:
            log(f"::warning::{name}: portrait not checked ({e}).")

    unknown = sorted({str(g["item_id"]) for gear in crew.gear.values() for g in gear if g.get("ilvl") is None})
    if unknown:
        log(f"No item level yet for {len(unknown)} item(s): {', '.join(unknown)}")
    changed = crew.save()
    log("\n".join(report) or "No changes.")
    log(f"{len(crew.chars)} characters, {len(crew.levels)} level points, "
        f"{sum(len(g) for g in crew.gear.values())} items, {len(crew.upgrades)} upgrades. "
        f"Files changed: {', '.join(changed) or 'none'}")
    return 0


def main(argv):
    repo = argv[1] if len(argv) > 1 else os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    client_id, secret = os.environ.get("BLIZZARD_CLIENT_ID"), os.environ.get("BLIZZARD_CLIENT_SECRET")
    if not client_id or not secret:
        print("::error::BLIZZARD_CLIENT_ID and BLIZZARD_CLIENT_SECRET must be set.", file=sys.stderr)
        return 2
    try:
        api = Blizzard(client_id, secret)
    except (RuntimeError, OSError, ValueError, KeyError) as e:
        print(f"::error::{e}", file=sys.stderr)
        return 1
    return run(repo, api, datetime.now(timezone.utc))


if __name__ == "__main__":
    sys.exit(main(sys.argv))
