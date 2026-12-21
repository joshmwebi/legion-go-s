# Shared helpers for quiet-fan (sourced by root scripts).
LQ_RUN=/run/quiet-fan
LQ_SNAPSHOT=$LQ_RUN/snapshot      # original profile before quiet mode took over
LQ_CONF=/home/deck/.config/quiet-fan.conf
LQ_UID=1000

lq_log() { echo "quiet-fan: $*"; }

lq_hold_dir() { local d; for d in /sys/bus/wmi/drivers/lgofan/*-*/; do [ -e "$d/hold" ] && { echo "${d%/}"; return 0; }; done; return 1; }

# steamos-manager D-Bus as deck (keeps Steam's view in sync with the profile).
lq_busctl() {
  setpriv --reuid=$LQ_UID --regid=$LQ_UID --init-groups \
    env DBUS_SESSION_BUS_ADDRESS=unix:path=/run/user/$LQ_UID/bus XDG_RUNTIME_DIR=/run/user/$LQ_UID busctl --user "$@"
}
lq_get_profile() {   # gamezone handler, read directly (no D-Bus per tick)
  local p n; for p in /sys/class/platform-profile/platform-profile-*; do
    n=; read -r n < "$p/name"; [ "$n" = lenovo-wmi-gamezone ] && { read -r n < "$p/profile"; echo "$n"; return; }; done 2>/dev/null
}
lq_set_profile() {
  lq_busctl set-property com.steampowered.SteamOSManager1 /com/steampowered/SteamOSManager1 \
    com.steampowered.SteamOSManager1.PerformanceProfile1 PerformanceProfile s "$1"
}

# A game is running when Steam's launch reaper exists (Steam and non-Steam
# shortcuts alike). Prints "pid starttime" of the oldest one.
lq_game_session() {
  local pid; pid=$(pgrep -o -f '/reaper SteamLaunch AppId=') || return 1
  echo "$pid $(awk '{print $22}' /proc/$pid/stat 2>/dev/null)"
}
lq_game_appid() {   # $1 = reaper pid -> AppId (digits only)
  tr '\0' ' ' < "/proc/$1/cmdline" 2>/dev/null | grep -oE '(^| )AppId=[0-9]+' | head -1 | sed 's/.*=//'
}

lq_int() {   # lq_int VAR default min max: force VAR to an integer in range
  local n=$1 v; eval "v=\${$1:-}"
  case "$v" in ''|*[!0-9]*) v=$2;; esac
  [ "$v" -lt "$3" ] && v=$3; [ "$v" -gt "$4" ] && v=$4
  eval "$n=$v"
}

lq_load_conf() {
  ENABLE=1; WATTS=20; HOT=78; COOL=70; BOARD_HOT=66; CHARGE_CAP=20
  AUTO=1; MIN_WATTS=10; LOW_BATT=25; LOW_BATT_WATTS=15; CRIT_BATT=10; CRIT_BATT_WATTS=12
  # shellcheck disable=SC1090
  [ -r "$LQ_CONF" ] && . "$LQ_CONF"
  lq_int WATTS 20 8 22
  lq_int MIN_WATTS 10 8 "$WATTS"
  lq_int CHARGE_CAP 20 8 22
  lq_int LOW_BATT 25 0 100;  lq_int LOW_BATT_WATTS 15 8 22
  lq_int CRIT_BATT 10 0 100; lq_int CRIT_BATT_WATTS 12 8 22
  lq_int AUTO 1 0 1
  return 0
}
