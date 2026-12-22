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

## License

[GPL-2.0](LICENSE)
