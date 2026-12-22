<img src="assets/icon.svg" width="64" height="64" alt="">

# Quiet fan for the Legion Go S (SteamOS)

Keeps the Lenovo Legion Go S on its quietest fan setting while games still get enough power to run well.

Lenovo's Quiet mode has the quietest fan, but it limits the chip to 10 W, which is too little for many games. This project keeps the Quiet fan and holds a higher power limit (up to 20 W by default). It then lowers the power when a game is already hitting its fps target.

> **Warning:** this installs an out-of-tree kernel module that changes the chip's power limits, and a root service that controls it. It has only been tested on one Legion Go S. Running more power under a slower fan means more heat. Use it at your own risk.

## Results

Measured on one unit. Your numbers will vary by game, scene and room temperature.

| Mode at about 21 W | Fan | Chip temperature |
|---|---|---|
| Stock Custom | ~3,390 rpm | 60 °C |
| Balanced | ~3,100 rpm | 62 °C |
| **Quiet with this project** | **~2,400 rpm** | **65 °C** |

- **Longshot**, one scene: 60 fps at 20 W, 54 fps at 16 W and 29 fps at 10 W, all at about 2,400 rpm.
- **Elden Ring**, capped at 40 fps: settled at 16 W, about 39.8 fps and 59 °C.

## How it works

- **`lgofan`**, a small kernel module, holds the power limit using the same firmware call Lenovo's own code uses.
- **`quiet-fand`**, a background service, keeps the Quiet fan setting on, reads the game's fps, and moves the power up or down. It remembers what each game needs.

While a game runs, the service sets the power, so Steam's TDP slider has no effect.

### Safety limits

- The module only accepts 8 to 22 W (25 W with a testing option).
- At 78 °C on the chip or 66 °C on the board, it switches to the louder Balanced fan until things cool down. At 88 °C it also cuts power to 15 W.
- If the service stops renewing the limit for 30 seconds, the module drops to 10 W. It does the same on sleep.
- If no module matches the running kernel, for example after a SteamOS update, everything runs stock.

## Install

You need:

- A Legion Go S on SteamOS, reachable over SSH, with the default `deck` user
- A second x86_64 Linux machine with `gcc`, `make`, `curl`, `tar` and `zstd`, also reachable over SSH. It builds the module, so SteamOS stays unmodified.

1. From a computer that can reach both, build the module and copy everything over. Replace the two names with your own SSH hosts:

   ```bash
   ./quiet/rebuild.sh <legion-host> <build-host>
   ```

2. On the Legion, install it:

   ```bash
   sudo ~/.cache/quiet-fan-src/install.sh ~/.cache/quiet-fan-src/lgofan.ko
   ```

3. Check that it's running:

   ```bash
   systemctl status quiet-fan lgofan-load
   journalctl -u quiet-fan -u lgofan-load
   ```

**After a SteamOS update** that changes the kernel, repeat steps 1 and 2.

## Settings

Edit `~/.config/quiet-fan.conf` on the Legion. Changes apply within a few seconds.

| Setting | Default | What it does |
|---|---|---|
| `ENABLE` | `1` | `0` turns it off and returns to stock behavior |
| `WATTS` | `20` | Most power a game can use |
| `AUTO` | `1` | `0` always holds `WATTS` |
| `MIN_WATTS` | `10` | Lowest power auto mode will use |
| `CHARGE_CAP` | `20` | Most power while the battery is charging |
| `TARGET_<appid>` | none | Fps target for one game, for games with their own fps cap |

The rest are explained in [`quiet-fan.conf.example`](quiet/quiet-fan.conf.example).

## Uninstall

On the Legion:

```bash
sudo systemctl disable --now quiet-fan lgofan-load
sudo rm -r /var/lib/quiet-fan
sudo rm /etc/systemd/system/quiet-fan.service /etc/systemd/system/lgofan-load.service /etc/modprobe.d/lgofan.conf
sudo systemctl daemon-reload
rm ~/.config/quiet-fan.conf
```

Then reboot, which also unloads the kernel module.

## Known limits

- Only a few games have been tested.
- While charging at 20 W, the board sensor got within 1 °C of the point where the louder fan starts, so a warm room may trigger it.
- The installer assumes the user is `deck`.

Design notes and test results are in [`docs/quiet-fan-spec.md`](docs/quiet-fan-spec.md).

## Also here: PlayTime sync

[`playtime-sync/playtime_sync.py`](playtime-sync/playtime_sync.py) is a separate tool that doesn't need the fan project. It combines hours from the [PlayTime](https://github.com/0u73r-h34v3n/SDH-PlayTime) Decky plugin across several devices, so each one shows the same total.

One always-on Linux machine (the hub) connects to each device over SSH and adds the sessions it's missing. Devices that are asleep catch up on a later run. Non-Steam games are matched by name, so use the same name on every device.

> **Warning:** this writes to the plugin's database. Before the first run, back up `~/homebrew/data/SDH-PlayTime` on every device. It has only been tested with PlayTime 3.3.4, and it skips any device whose database version is different.

You need Python 3 on every device, the plugin already used at least once on each, and SSH keys that let the hub log in without a password.

1. On the hub, save the script as `~/.local/bin/playtime_sync.py`.

2. Create `~/.local/share/playtime-sync/config.json`. Use your own 64-bit Steam ID and SSH hosts. An empty list means the hub itself; leave that line out if you don't play on it. If you list several hosts for a device, they're tried in order.

   ```json
   {
     "steam_id": "<your 64-bit Steam ID>",
     "devices": {
       "hub": [],
       "legion": ["<legion-host>"],
       "other": ["<other-host>", "<backup-host>"]
     }
   }
   ```

3. Preview the changes, then run it for real:

   ```bash
   python3 ~/.local/bin/playtime_sync.py --dry-run
   python3 ~/.local/bin/playtime_sync.py
   ```

4. To run it every 15 minutes, create these two files in `~/.config/systemd/user/`:

   ```ini
   # playtime-sync.service
   [Unit]
   Description=Combine PlayTime hours across devices
   [Service]
   Type=oneshot
   ExecStart=/usr/bin/python3 %h/.local/bin/playtime_sync.py
   ```

   ```ini
   # playtime-sync.timer
   [Unit]
   Description=Combine PlayTime hours every 15 minutes
   [Timer]
   OnBootSec=3min
   OnUnitActiveSec=15min
   [Install]
   WantedBy=timers.target
   ```

   Then turn it on. The second command keeps it running when you're logged out:

   ```bash
   systemctl --user daemon-reload && systemctl --user enable --now playtime-sync.timer
   loginctl enable-linger
   ```

Check on it with `journalctl --user -u playtime-sync`. To stop syncing, run `systemctl --user disable --now playtime-sync.timer`; hours already combined stay on each device.

- New hours may not show on a device until Steam restarts.
- Streaming from another device can count twice: once for the streaming app and once for the game.

### Adding a Windows PC

[`playtime-sync/pc_tracker.py`](playtime-sync/pc_tracker.py) logs game time on a Windows PC, which can't run the plugin, and sends it to the hub. The hub adds it to every device on its next run.

Steam games are picked up from Steam itself. Other games are matched by program name, from your own list plus anything Windows has marked as a game. It only reads the names of running programs and never opens a game's process. If the PC is streaming through Apollo, it skips that time, because Moonlight already counts it.

You need Python 3 on the PC and an SSH key that lets it log in to the hub without a password.

1. Save the script in `%LOCALAPPDATA%\playtime-pc`, with a `config.json` next to it:

   ```json
   {
     "hub": ["<hub-host>"],
     "games": { "Wow.exe": "World of Warcraft" },
     "ignore": []
   }
   ```

   To add time to a non-Steam game you already have on another device, use the same name here.

2. In Task Scheduler, create a task that runs at log on. Set the program to your full `pythonw.exe` path and the argument to the script's full path. Turn off "Stop the task if it runs longer than".

It writes what it does to `tracker.log` in the same folder. It has only been tested on one PC, and so far only with a simulated game.

## License

[GPL-2.0](LICENSE)
