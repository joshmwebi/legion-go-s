"""Log game sessions on a Windows PC and send them to the playtime-sync hub.

Steam games come from Steam's own "running app" registry value. Other games are
matched by program name: the "games" list in config.json, plus anything Windows
itself has marked as a game. Only names from the process list are read; game
processes are never opened, so anti-cheat has nothing to object to.

Files in %LOCALAPPDATA%\\playtime-pc: config.json, sessions.json, state.json,
tracker.log. Config: {"hub": ["ssh alias", ...], "games": {"x.exe": "Name"},
"ignore": ["y.exe"]}
"""
import ctypes, json, os, re, subprocess, time, winreg, zlib
from ctypes import wintypes
from datetime import datetime, timedelta

BASE = os.path.join(os.environ["LOCALAPPDATA"], "playtime-pc")
POLL, GAP, MIN, RETRY = 15, 120, 60, 600
SSH = os.path.join(os.environ["WINDIR"], "System32", "OpenSSH", "ssh.exe")
APOLLO_LOG = r"C:\Program Files\Apollo\config\sunshine.log"
NO_WINDOW = 0x08000000


def path(name):
    return os.path.join(BASE, name)


def load(name, default):
    try:
        with open(path(name), encoding="utf-8") as f:
            return json.load(f)
    except FileNotFoundError:
        return default


def save(name, data):
    with open(path(name + ".tmp"), "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False)
    os.replace(path(name + ".tmp"), path(name))


def log(msg):
    p = path("tracker.log")
    if os.path.exists(p) and os.path.getsize(p) > 500_000:
        os.replace(p, p + ".old")
    with open(p, "a", encoding="utf-8") as f:
        f.write(f"{datetime.now():%F %T} {msg}\n")


class Entry(ctypes.Structure):
    _fields_ = [("dwSize", wintypes.DWORD), ("cntUsage", wintypes.DWORD), ("pid", wintypes.DWORD),
                ("heap", ctypes.c_size_t), ("module", wintypes.DWORD), ("threads", wintypes.DWORD),
                ("parent", wintypes.DWORD), ("pri", wintypes.LONG), ("flags", wintypes.DWORD),
                ("exe", wintypes.WCHAR * 260)]


k32 = ctypes.WinDLL("kernel32", use_last_error=True)
k32.CreateToolhelp32Snapshot.restype = wintypes.HANDLE
k32.Process32FirstW.argtypes = k32.Process32NextW.argtypes = [wintypes.HANDLE, ctypes.POINTER(Entry)]
k32.CloseHandle.argtypes = [wintypes.HANDLE]


def processes():
    snap = k32.CreateToolhelp32Snapshot(2, 0)
    if snap == wintypes.HANDLE(-1).value:
        raise OSError(ctypes.get_last_error(), "process list failed")
    names, e = set(), Entry()
    e.dwSize = ctypes.sizeof(e)
    ok = k32.Process32FirstW(snap, ctypes.byref(e))
    while ok:
        names.add(e.exe.lower())
        ok = k32.Process32NextW(snap, ctypes.byref(e))
    k32.CloseHandle(snap)
    return names


def reg(key, value):
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, key) as k:
            return winreg.QueryValueEx(k, value)[0]
    except OSError:
        return None


def steam_game(procs):
    """(appid, name) of the running Steam game, or None."""
    appid = reg(r"Software\Valve\Steam", "RunningAppID")
    root = reg(r"Software\Valve\Steam", "SteamPath")
    if not appid or not root or "steam.exe" not in procs:
        return None
    libs = [root]
    try:
        with open(f"{root}/steamapps/libraryfolders.vdf", encoding="utf-8") as f:
            libs += [p.replace("\\\\", "/") for p in re.findall(r'"path"\s+"([^"]+)"', f.read())]
    except OSError:
        pass
    for lib in libs:
        try:
            with open(f"{lib}/steamapps/appmanifest_{appid}.acf", encoding="utf-8") as f:
                m = re.search(r'"name"\s+"([^"]+)"', f.read())
        except OSError:
            continue
        if m:
            return str(appid), m[1]
    return None


def windows_games(known, ignore):
    """Non-Steam programs Windows has marked as games, not in the config yet."""
    root, found = r"System\GameConfigStore\Children", {}
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, root) as k:
            subs = [winreg.EnumKey(k, i) for i in range(winreg.QueryInfoKey(k)[0])]
    except OSError:
        return found
    for s in subs:
        p = reg(f"{root}\\{s}", "MatchedExeFullPath") or ""
        exe = os.path.basename(p).lower()
        if not exe or exe in known or exe in ignore or "\\steamapps\\" in p.lower() or not os.path.exists(p):
            continue
        r = subprocess.run(["powershell", "-NoProfile", "-Command", "[Console]::OutputEncoding=[Text.Encoding]::UTF8; (Get-Item -LiteralPath $env:PT_EXE).VersionInfo.ProductName"],
                           env={**os.environ, "PT_EXE": p}, capture_output=True, encoding="utf-8", creationflags=NO_WINDOW)
        found[exe] = r.stdout.strip() or os.path.splitext(os.path.basename(p))[0]
        log(f"new game found: {exe} = {found[exe]}")
    return found


def streaming(procs):
    """True while Apollo is streaming this PC; Moonlight already counts that time."""
    if "sunshine.exe" not in procs:
        return False
    try:
        with open(APOLLO_LOG, encoding="utf-8", errors="replace") as f:
            t = f.read()
    except OSError:
        return False
    return t.rfind("CLIENT CONNECTED") > t.rfind("CLIENT DISCONNECTED")


def shortcut_id(name):
    """Stable id in Steam's non-Steam range; the hub maps it by name."""
    return str(zlib.crc32(name.encode()) | 0x80000000)


def rows_for(gid, name, start, end):
    """One row per calendar day, like the plugin does."""
    a, b, out = datetime.fromtimestamp(start), datetime.fromtimestamp(end), []
    while a < b:
        stop = min(b, datetime.combine(a.date() + timedelta(days=1), datetime.min.time()))
        secs = round((stop - a).total_seconds())
        if secs:
            out.append([a.isoformat(), secs, gid, name, None])
        a = stop
    return out


def push(hubs):
    with open(path("sessions.json"), "rb") as f:
        data = f.read()
    cmd = "d=~/.local/share/playtime-sync/inbox; mkdir -p $d && cat > $d/.pc.tmp && mv $d/.pc.tmp $d/pc.json"
    for h in hubs:
        try:
            r = subprocess.run([SSH, "-o", "BatchMode=yes", "-o", "ConnectTimeout=6", h, cmd],
                               input=data, capture_output=True, timeout=40, creationflags=NO_WINDOW)
        except subprocess.TimeoutExpired:
            continue
        if r.returncode == 0:
            return True
    return False


class Tracker:
    def __init__(self):
        cfg = load("config.json", {})
        self.hubs = cfg["hub"]
        self.games = {k.lower(): v for k, v in cfg.get("games", {}).items()}
        self.ignore = {x.lower() for x in cfg.get("ignore", [])}
        self.scanned = self.tried = 0
        st = load("state.json", {})
        self.live, self.dirty = st.get("live", {}), st.get("dirty", False)  # id -> [name, start, last seen]
        self.saved = 0

    def finish(self, gid):
        name, start, end = self.live.pop(gid)
        if end - start >= MIN:
            s = load("sessions.json", {"rows": []})
            new = [r for r in rows_for(gid, name, start, end) if r not in s["rows"]]
            s["rows"] += new
            save("sessions.json", s)
            self.dirty, self.tried = True, 0
            log(f"{name}: {(end - start) / 60:.0f} min")
        self.save_state()

    def save_state(self):
        save("state.json", {"live": self.live, "dirty": self.dirty})
        self.saved = time.time()

    def tick(self):
        now = time.time()
        # A gap means the PC slept, shut down or the tracker was off.
        for gid in [g for g, v in self.live.items() if not 0 <= now - v[2] <= GAP]:
            self.finish(gid)
        if now - self.scanned > 600:
            self.games.update(windows_games(self.games, self.ignore))
            self.scanned = now
        procs, playing = processes(), {}
        if not streaming(procs):
            s = steam_game(procs)
            if s:
                playing[s[0]] = s[1]
            for exe in procs & self.games.keys():
                playing[shortcut_id(self.games[exe])] = self.games[exe]
        for gid in [g for g in self.live if g not in playing]:
            self.finish(gid)
        for gid, name in playing.items():
            self.live.setdefault(gid, [name, now, now])[2] = now
        if self.live and now - self.saved > 60:
            self.save_state()
        if self.dirty and now - self.tried > RETRY:
            self.tried = now
            if push(self.hubs):
                self.dirty = False
                self.save_state()
                log("sent to hub")


def main():
    t = Tracker()
    log("started")
    last = ""
    while True:
        try:
            t.tick()
            last = ""
        except Exception as e:  # keep running; log each distinct problem once
            if repr(e) != last:
                last = repr(e)
                log(f"ERROR {last}")
        time.sleep(POLL)


if __name__ == "__main__":
    main()
