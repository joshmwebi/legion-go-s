# Quiet fan everywhere (Legion Go S, SteamOS): as built

Status: built and installed on 2026-12-20. Josh chose universal mode with one fixed wattage. This replaces the Longshot-only draft v2, which went through Mini 3x3 review by Astra, Claude and Gemini; those findings carry over. Code is in `quiet/`.

## What it does
**Always on (menus too, since 2026-12-20 14:30):** the gamezone profile stays `low-power`, the firmware Quiet fan table at ~2,400 rpm, with the firmware Quiet power limits of 10/10/20 W at the menus. If Steam or the user switches the profile at the menus, the daemon switches it back at most once a minute.

While any Steam game runs (Steam games and non-Steam shortcuts alike, detected by Steam's `reaper SteamLaunch AppId=` process):
- **Fan:** it switches the Lenovo gamezone profile to `low-power`. That's the firmware's Quiet fan table, about 2,400 rpm.
- **Power:** the `lgofan` driver holds the APU at `WATTS` (20 W) through AMD ALIB 0x0C. Without it, the firmware's own Quiet limit is 10 W.
- **Heat:** a watchdog switches to `balanced` (~3,100 rpm) when Tctl ≥ 78 °C or the board sensor ≥ 66 °C. It goes back to Quiet after 30 continuous seconds at or below 70 °C. At ≥ 88 °C it also cuts power to 15 W.
- **Charging:** power is capped at 18 W on the charger.
- **When the game exits:** it goes back to menu Quiet (10 W limits). Stock Custom mode returns only when the service stops or `ENABLE=0` is set.
- **Tradeoff:** Steam's TDP slider isn't available while a game runs. The wattage comes from `~/.config/quiet-fan.conf`.

## Why this design (evidence, 2026-12-20)
- The EC firmware runs any written fan curve but **never below its own minimum**. In Custom mode that minimum depends on temperature: about 3,100 rpm at 60 °C and 3,800 at 66 °C. Writing a curve while in Quiet brings that same minimum back. Quiet's built-in table, left unwritten, is the quietest option there is.
- At the same ~21 W of real power: Custom ran ~3,390 rpm at 60 °C, Quiet ~2,400 rpm at a steady 65 °C, Balanced ~3,100 rpm at 62 °C.
- At 25 W, Quiet rose from 65 to 76 °C without leveling off. So the cap is 22 W and the watchdog is there.

## Pieces (on the Legion)
| Piece | Where |
|---|---|
| Driver `lgofan.ko` (source: `quiet/lgofan/`) | `/var/lib/quiet-fan/modules/<kernel>/` |
| Root scripts | `/var/lib/quiet-fan/bin/` |
| Units | `/etc/systemd/system/lgofan-load.service`, `quiet-fan.service` (`Restart=always`, `ExecStopPost` restore) |
| Fan RPM reading | `/etc/modprobe.d/lgofan.conf` (`lenovo_wmi_other expose_all_fans=1`) |
| Config | `/home/deck/.config/quiet-fan.conf` (`ENABLE`, `WATTS`, `HOT`, `COOL`, `BOARD_HOT`, `CHARGE_CAP`) |
| Runtime state | `/run/quiet-fan/snapshot` (original profile, kept for crash recovery) |

## Safety
- The driver only accepts 8–22 W (25 W with `allow_test_max=1`).
- **Dead-man switch:** a hold not renewed within 30 s is released. Releases on suspend and unload too. Those releases fall back to a safe 10/10/20 W.
- If the daemon is killed, `ExecStopPost` restores the profile. On restart the daemon clears any leftover snapshot, and if it then finds the profile already back at stock, it leaves that game stock.
- If Steam resets the profile in the first 20 s of a launch, the daemon switches it back once. A later change by you or Steam is honored and that game stays stock.

## Operations
- **Turn off:** `ENABLE=0` in the config takes effect within 2 s. Completely: `sudo systemctl disable --now quiet-fan lgofan-load`.
- **After a SteamOS update:** run `quiet/rebuild.sh` from the PC. It builds on the HTPC against the matching `linux-neptune-*-headers` package and stages the files on the Legion. Then on the Legion, as root: `~/.cache/quiet-fan-src/install.sh ~/.cache/quiet-fan-src/lgofan.ko`. Without a matching build, `lgofan-load` logs "no build for <kernel>, stock behaviour" and everything runs stock.
- **Logs:** `journalctl -u quiet-fan -u lgofan-load`. Driver state: `cat /sys/bus/wmi/drivers/lgofan/*/status`.

## Verified on 2026-12-20 (simulated game sessions, no gameplay)
- Takeover after the game starts, then restore on exit: back to Custom at 25 W with Steam's slider; a CPU load afterwards drew 24.6–25.1 W.
- The watchdog switches Quiet → Balanced when hot, and back after 30 s when cool.
- Dead-man release on a frozen daemon, and a new hold once it resumed.
- `kill -9` gives a stock restore.
- A kernel mismatch falls back to stock.
- The installer is idempotent, and it migrates away the Longshot-only version.

## Incident 2026-12-20
The Steam UI froze. The cause was the TabMaster Decky plugin leaking memory (17 GB in about 2 minutes, at 100% CPU). Separately, a release to stock had left the 25 W limit active under the Quiet fan at the menus, which pushed Tctl to 96 °C. Fix: the driver's `q` command, which the daemon now applies at the menus. TabMaster was disabled (moved to `~/homebrew/plugins-disabled/`), and Decky dropped from 100% to ~1% CPU.

## Not verified (no play testing, by choice)
- Steam re-applying per-game profiles during real launches or from the Quick Access menu. The 20 s reassert and the "honor later changes" rules cover it.
- Suspend and resume mid-game. The driver's release-on-suspend uses the same code path as the dead-man.
- Long sessions, and heat at the grips or battery. The board-sensor trigger and charging cap cover this.

## Not in scope
Fan-table writes or curves, EC or firmware changes, a UI, and graphics settings for 60 fps in heavy areas.

## v2: auto-wattage and power-source awareness (2026-12-20)

**Auto-wattage (AUTO=1).** The daemon reads `gpu_busy_percent` and the busiest thread in the game's process tree (`/proc/<pid>/task/*/stat` deltas, % of one core) every 2 s, and decides once per 10 s window after a 30 s warm-up:
- GPU >= 92 % or thread >= 85 %: +2 W, capped at WATTS.
- GPU <= 75 % and thread <= 65 %: -1 W, at most once every 30 s, floored at MIN_WATTS.
- Paused while Balanced (hot) or while a power-source or emergency cap is below the base.

It learns one value per AppId in `/var/lib/quiet-fan/learned/<appid>`: the 90th percentile of the watts held during the session, saved every 60 s and when the game ends. Delete the file to relearn that game.

Why the busiest thread and not the busiest core: a single-threaded load migrates across cores, so per-core busy bounced between 45 and 89 % under a steady 90 % load. That would let a CPU-bound game spiral down: less power slows the CPU, the GPU looks idle, and the loop cuts power further. Thread busy read a steady 89 %.

Why not fps: frame stats reach Steam's overlay through gamescope → mangoapp, and reading them would steal its data.

**Power source.** Type-C/UCSI reports no source PDOs here (`voltage_max`/`current_max` are 0), so the source is inferred from the battery:

| State | When | Cap |
|---|---|---|
| charging | ACAD=1 and battery `Charging` | CHARGE_CAP (18 W, for charge heat) |
| full | ACAD=1 and battery not drawing | none |
| weak | ACAD=1 but battery discharging > 3 W | battery rules |
| battery | unplugged | battery rules |

Battery rules: LOW_BATT_WATTS (15) at or below 25 %, CRIT_BATT_WATTS (12) at or below 10 %. The final hold is `min(auto base, source cap, 15 W emergency at Tctl >= 88)`. `/run/quiet-fan/state` shows the live values.

**Verified 2026-12-20** (fake reaper sessions plus a fake-sysfs unit test):
- Idle game steps 20 → 16 W at about 1 W / 30 s.
- A 90 % single-thread burn as a child of the game steps 17 → 19 W within one window.
- Heat switches to Balanced and pauses auto.
- The learned value is saved at game end (19 W) and loaded at the next start.
- All 8 power-source cases map correctly.

**Not verified:** real games, especially frame-capped ones, where GPU busy should settle around 75–92 %.

## v3: fps-driven auto-wattage (2026-12-20, after the first real Longshot session)

**Why v2 failed.** In real play, v2 walked Longshot down to 10 W while fps fell to 30. GPU busy stayed at 45–80% the whole time, because under FIFO vsync a missed frame makes the GPU sit idle until the next refresh. That makes GPU busy useless as a headroom signal. The thread metric also read 0, because Longshot's launcher starts the game outside the reaper's process tree.

**v3 control.**
- *fps source:* real fps from gamescope's stats pipe (`/run/user/1000/gamescope-stats/stats.pipe`: `fps=` and `focus=` lines, written about every 5 s when steady; nothing else reads it). A background reader in the daemon keeps the latest sample in `/run/quiet-fan/fps`. Samples count when fresh (≤ 8 s) and not `focus=steam`.
- *Target:* the X root atom `GAMESCOPE_FPS_LIMIT` (Steam's frame limiter), otherwise the refresh rate.
- *Step up:* fps < 97% of target, or busiest thread system-wide ≥ 85% → +2 W, and the wattage that failed is avoided for 10 min.
- *Step down:* fps ≥ 99% of target for 30 s → −1 W.
- *No fps reading:* it never steps down.
- *Test hook:* `/run/quiet-fan/fps.test` (root only).

**Verified.** With fake fps against the real Longshot session: 60 fps stepped 20 → 17 W; 52–56 fps stepped up 17 → 19 → 20 and avoided the failed wattages. The live feed reads `fps=60 target=60`.

The Longshot learned value from v2 (16 W) was deleted.

**Gotcha:** `lq_game_session` picks the oldest reaper, so a fake game started during real play is ignored, and fake fps then affects the real game.

## v3.1: unattended tests on real Longshot (2026-12-20 evening)

One Longshot scene, left on screen, on the charger. Scripts: `quiet/test/`.

| Held power | fps | Tctl | Fan |
|---|---|---|---|
| 20 W | 59.5-60.0 | 61-69 C | ~2,400 rpm |
| 18 W | 57.9 | 61 C | ~2,400 rpm |
| 16 W | 54.0 | 58 C | ~2,400 rpm |
| 15 W | 51.0 | 57 C | ~2,400 rpm |
| 14 W | 48.0 | 56 C | ~2,400 rpm |
| 12 W | 39.0 | 53 C | ~2,400 rpm |
| 10 W | 29.2 | 50 C | ~2,400 rpm |

(13 W gave 44 fps. Its mean rpm was spoiled by what looks like one 65535 sensor glitch.) The need varies by scene: earlier the same day auto held 60 fps at 15-17 W on battery.

**Fixed**
- Auto never ran while charging, because the source cap counted as "capped". It now works below that cap, and doesn't learn from a cap lower than WATTS.
- After sleep or a stall (> 10 s gap), stale fps samples are dropped and warm-up restarts.
- fps is kept in tenths. Step-up is now below 98% of target, +4 W when below 85%.
- Daemon CPU cut from ~8% to 1.7% of a core (thread scan once per 10 s window, bash builtins instead of forks).
- CHARGE_CAP 18 -> 20 W: 18 W cost ~2 fps for no less noise. At 20 W while charging the board sensor levelled at 65 C for 20 min without reaching BOARD_HOT (66).

**Passed:** frozen daemon (dead-man released power), `kill -9` (stock restored, then takeover), ENABLE=0/1, 34 min at 20 W, config restored after each test.

**Open:** only 1 C of margin on the board sensor while charging, so a warm room or a faster charger may trigger the louder Balanced fan. Other games are untested.

## v3.2: per-game fps target (2026-12-21)

- `TARGET_<appid>=N` in the config overrides the fps target. Needed because Steam on this build only offers 15/30/60, and setting `GAMESCOPE_FPS_LIMIT` to 40 by hand did not limit the game (VRR on).
- A busy CPU thread now only triggers a step up when there is no fps reading. Elden Ring keeps a thread at 83-93% at any wattage, so the old rule would have pinned it at the ceiling.
- Verified on Elden Ring (1245620, capped at 40 by `er-patcher -r 40`): auto settled at 16 W, ~39.8 fps, ~59 C, Quiet mode. Loading (Tctl 80-89 C) switches to Balanced for up to ~2 min.
- Not re-tested on Longshot since the busy-thread change.
