#!/usr/bin/env python3
"""Combine PlayTime (Decky plugin) sessions across devices.

Runs on one always-on hub. For every device it can reach, it reads the
sessions, works out the union, and inserts what each device is missing.
Sleeping devices are skipped and catch up on a later run.

- A session is identified by start time + length, so re-runs add nothing twice.
- Steam games keep their id. Non-Steam ids differ per device, so those are
  matched by name against the device's own shortcuts.
- Sessions are only ever added. A device's own rows are never changed; rows that
  came from another device may move to a local shortcut that appears later.

Config (JSON): {"steam_id": "7656...", "devices": {"name": ["ssh alias", ...]}}
An empty alias list means "this machine". Usage: playtime_sync.py [--dry-run]
"""
import fcntl, glob, json, os, subprocess, sys, tempfile, time

BASE = os.path.expanduser("~/.local/share/playtime-sync")

# Runs on each device through `python3 -`; REQ is prepended.
AGENT = r'''
import glob, json, os, sqlite3, struct, sys
SCHEMA = 10
home = os.path.expanduser("~")
sid = REQ["steam_id"]
db = REQ.get("db") or f"{home}/homebrew/data/SDH-PlayTime/users/{sid}/storage.db"
if not os.path.exists(db):
    print(json.dumps({"error": "no PlayTime database for this account"})); sys.exit()
con = sqlite3.connect(db, timeout=15, isolation_level=None)
ver = con.execute("select max(id) from migration").fetchone()[0]
if ver != SCHEMA:
    print(json.dumps({"error": f"database version {ver}, expected {SCHEMA}"})); sys.exit()

def shortcuts():
    """{appid: name} from Steam's binary shortcuts.vdf."""
    p = f"{home}/.local/share/Steam/userdata/{int(sid) - 76561197960265728}/config/shortcuts.vdf"
    if not os.path.exists(p): return {}
    b = open(p, "rb").read(); i = 0
    def cstr():
        nonlocal i
        j = b.index(0, i); s = b[i:j].decode("utf-8", "replace"); i = j + 1; return s
    def obj():
        nonlocal i
        d = {}
        while i < len(b):
            t = b[i]; i += 1
            if t == 8: break
            k = cstr().lower()
            if t == 0: d[k] = obj()
            elif t == 1: d[k] = cstr()
            elif t == 2: d[k] = struct.unpack_from("<I", b, i)[0]; i += 4
            else: raise ValueError(f"vdf type {t}")
        return d
    return {str(s["appid"]): s.get("appname", "") for s in obj().get("shortcuts", {}).values() if "appid" in s}

norm = lambda s: " ".join((s or "").casefold().split())
is_shortcut = lambda g: g.isdigit() and int(g) >= 2**31
key = lambda t, d: f"{t}|{round(d)}"
have = shortcuts()
names = dict(con.execute("select game_id, name from game_dict"))
totals = dict(con.execute("select game_id, duration from overall_time"))
by_name = {}
# Live shortcuts win; otherwise reuse an id this device already has for that name.
for group in (have, {g: n for g, n in names.items() if is_shortcut(g) and g in totals}):
    best = {}
    for g, n in group.items():
        n = norm(n)
        if n and (n not in best or totals.get(g, 0) > totals.get(best[n], 0)): best[n] = g
    by_name = {**best, **by_name}
def local_id(g, n):
    if not is_shortcut(g) or g in have: return g
    return by_name.get(norm(n), g)

if REQ["op"] == "export":
    rows = [[t, d, g, names.get(g, ""), m] for t, d, g, m in con.execute("select date_time, duration, game_id, migrated from play_time")]
    print(json.dumps({"rows": rows})); sys.exit()

added = moved = 0; touched = set()
con.execute("BEGIN IMMEDIATE")
try:
    seen = {key(t, d) for t, d in con.execute("select date_time, duration from play_time")}
    def ensure(g, n): con.execute("insert or ignore into game_dict(game_id, name) values(?,?)", (g, n))
    for t, d, g, n, m in REQ["add"]:
        if key(t, d) in seen: continue
        g2 = local_id(g, n); ensure(g2, have.get(g2) or n)
        if is_shortcut(g2) and norm(n): by_name.setdefault(norm(n), g2)
        con.execute("insert into play_time(date_time, duration, game_id, migrated) values(?,?,?,?)", (t, d, g2, m))
        seen.add(key(t, d)); touched.add(g2); added += 1
    foreign = set(REQ["foreign"])
    for rid, t, d, g in con.execute("select rowid, date_time, duration, game_id from play_time").fetchall():
        if key(t, d) not in foreign: continue
        g2 = local_id(g, names.get(g))
        if g2 != g:
            ensure(g2, have.get(g2) or names[g])
            con.execute("update play_time set game_id=? where rowid=?", (g2, rid))
            touched |= {g, g2}; moved += 1
    for g in touched:
        s = con.execute("select sum(duration) from play_time where game_id=?", (g,)).fetchone()[0]
        if s is None: con.execute("delete from overall_time where game_id=?", (g,))
        else: con.execute("insert into overall_time values(?,?) on conflict(game_id) do update set duration=excluded.duration", (g, s))
    con.execute("COMMIT")
except BaseException:
    con.execute("ROLLBACK"); raise
print(json.dumps({"added": added, "moved": moved}))
'''


def key(row):
    return f"{row[0]}|{round(row[1])}"


def run(aliases, req):
    """Returns the device's answer, or None if it can't be reached."""
    code = "import json\nREQ = json.loads(%r)\n" % json.dumps(req) + AGENT
    for a in aliases or [None]:
        cmd = ["python3", "-"]
        if a:
            cmd = ["ssh", "-o", "BatchMode=yes", "-o", "ConnectTimeout=6", "-o", "ServerAliveInterval=5", a, *cmd]
        try:
            p = subprocess.run(cmd, input=code, capture_output=True, text=True, timeout=90)
        except subprocess.TimeoutExpired:
            continue
        if a and p.returncode == 255:
            continue
        if p.returncode:
            return {"error": p.stderr.strip()[-400:]}
        return json.loads(p.stdout)
    return None


def main():
    dry = "--dry-run" in sys.argv
    os.makedirs(BASE, exist_ok=True)
    lock = open(f"{BASE}/lock", "w")
    fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
    cfg = json.load(open(f"{BASE}/config.json"))
    path = f"{BASE}/sessions.json"
    # key -> {"origin": device, "row": [start, seconds, game id, name, source]}
    store = json.load(open(path)) if os.path.exists(path) else {}
    failed, online = False, {}

    def base(dev):
        r = {"steam_id": cfg["steam_id"]}
        if dev in cfg.get("db", {}):
            r["db"] = cfg["db"][dev]
        return r

    for dev, aliases in cfg["devices"].items():
        r = run(aliases, {**base(dev), "op": "export"})
        if r is None:
            print(f"{dev}: asleep or away, skipped")
        elif "error" in r:
            failed = True
            print(f"{dev}: ERROR {r['error']}")
        else:
            online[dev] = {key(x) for x in r["rows"]}
            for x in r["rows"]:
                store.setdefault(key(x), {"origin": dev, "row": x})

    # Computers without the plugin drop {"rows": [...]} files here (see pc_tracker.py).
    for f in sorted(glob.glob(f"{BASE}/inbox/*.json")):
        dev = os.path.basename(f)[:-5]
        try:
            rows = json.load(open(f))["rows"]
            for x in rows:
                store.setdefault(key(x), {"origin": dev, "row": x})
            print(f"{dev}: {len(rows)} sessions in inbox")
        except (ValueError, KeyError, TypeError, IndexError) as e:
            failed = True
            print(f"{dev}: ERROR bad inbox file: {e!r}")

    if not dry:
        # Saved before anything is written out, so origins are never lost.
        fd, tmp = tempfile.mkstemp(dir=BASE)
        with os.fdopen(fd, "w") as f:
            json.dump(store, f)
        os.replace(tmp, path)

    for dev, keys in online.items():
        add = [v["row"] for k, v in store.items() if k not in keys]
        if dry:
            print(f"{dev}: would add {len(add)} sessions, {sum(x[1] for x in add) / 3600:.1f} h")
            continue
        foreign = [k for k, v in store.items() if v["origin"] != dev]
        r = run(cfg["devices"][dev], {**base(dev), "op": "import", "add": add, "foreign": foreign})
        if r is None:
            print(f"{dev}: dropped off before the update, will catch up")
        elif "error" in r:
            failed = True
            print(f"{dev}: ERROR {r['error']}")
        else:
            print(f"{dev}: ok, added {r['added']}, moved {r['moved']}")
    hours = sum(v["row"][1] for v in store.values()) / 3600
    print(f"{time.strftime('%F %T')} total {len(store)} sessions, {hours:.1f} h")
    return failed


if __name__ == "__main__":
    sys.exit(main())
