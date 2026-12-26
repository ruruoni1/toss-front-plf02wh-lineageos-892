#!/system/bin/sh
# PLF02WH side light helper (AW2015, red+green). Files are parsed, never executed.
OPTS="@OPTS@"
L=/sys/class/leds
SYS=/data/data/kr.goverse.fronttools/files/led
APP=/data/data/kr.deskbuddy.app/files/led
ADB=/data/local/tmp/deskled
say() { log -t deskled "$*"; }
ok() { [ -f "$1" ] && [ ! -L "$1" ]; }

apply() {
    ok "$1" || return
    head -c 1024 "$1" | while read -r c a v; do
        case "$c" in red|green|blue) ;; *) continue ;; esac
        case "$a" in brightness|blink|led_time|trigger|delay_on|delay_off) ;; *) continue ;; esac
        case "$v" in ""|*[!0-9a-z\ -]*) continue ;; esac
        if echo "$v" > "$L/$c/$a"; then say "ok $c $a $v"; else say "fail $c $a $v"; fi
    done
}
put() { # red green blink
    for c in red green; do
        [ $c = red ] && v=$1 || v=$2
        [ "$v" -gt 170 ] && v=170
        echo 0 > $L/$c/blink; echo "$v" > $L/$c/brightness
        [ "$3" = 1 ] && [ "$v" -gt 0 ] && echo 1 > $L/$c/blink
    done
    say "set $1 $2 $3"
}
conf() {
    on=1 red=0 green=0 blink=0 night=0 from=10000 to=10000 apps=1 n=0
    while [ $n -lt 16 ] && IFS='=' read -r k v; do
        n=$((n+1))
        case "$v" in ""|*[!0-9]*|??????*) continue ;; esac
        case "$k" in on|red|green|blink|night|from|to|apps) eval "$k=$v" ;; esac
    done < "$SYS/conf"
}
# Times are 1HHMM so that they never look octal.
quiet() {
    [ "$night" = 1 ] || return 1
    t=$(date +1%H%M)
    if [ $from -le $to ]; then [ $t -ge $from ] && [ $t -lt $to ]
    else [ $t -ge $from ] || [ $t -lt $to ]; fi
}
# An app wins only while allowed and only if it wrote after the last change in Settings.
refresh() {
    ok "$SYS/conf" || { apply "$APP/cmd"; return; }
    conf
    if [ $on = 0 ] || quiet; then put 0 0 0
    elif [ $apps = 1 ] && ok "$APP/cmd" && [ "$APP/cmd" -nt "$SYS/conf" ] && ! grep -q '^release' "$APP/cmd"; then
        echo 0 > $L/red/blink; echo 0 > $L/green/blink; apply "$APP/cmd"
    else put $red $green $blink; fi
}
# inotifyd calls: EVENT DIR FILE (only EVENT DIR when DIR is deleted)
if [ $# -gt 0 ]; then
    case "$2/${3:-}" in "$ADB/cmd") apply "$ADB/cmd" ;; */cmd|*/conf) refresh ;; esac
    exit 0
fi
# One-time defaults chosen in the installer. Later changes by the user are kept.
want() { case " $1 " in *" $2 "*) return 0 ;; esac; return 1; }
defaults() {
    old=$(settings get global plf_defaults) || return
    [ "$old" = null ] && old=
    [ "$old" = "${OPTS:-none}" ] && return
    [ -z "$old$OPTS" ] && return
    s=; want "$OPTS" quiet && ! want "$old" quiet && s=0
    want "$old" quiet && ! want "$OPTS" quiet && s=1
    [ -n "$s" ] && settings put system sound_effects_enabled $s
    s=; want "$OPTS" fast && ! want "$old" fast && s=0.5
    want "$old" fast && ! want "$OPTS" fast && s=1
    [ -n "$s" ] && for k in window_animation_scale transition_animation_scale animator_duration_scale; do settings put global $k $s; done
    # Only the swipe screen is skipped. A PIN or pattern set by the user still works.
    s=; want "$OPTS" nolock && ! want "$old" nolock && s=true
    want "$old" nolock && ! want "$OPTS" nolock && s=false
    [ -n "$s" ] && locksettings set-disabled $s && [ $s = true ] && wm dismiss-keyguard
    settings put global plf_defaults "${OPTS:-none}" && say "defaults ${OPTS:-none}"
}
watch() {
    while true; do
        if [ -d "$1" ] && [ ! -L "$1" ]; then
            [ "$1" = "$ADB" ] && apply "$1/cmd" || refresh
            inotifyd "$0" "$1:w"
        fi
        sleep 5
    done
}
say "start $(id -u) v4"
defaults
watch "$ADB" &
watch "$APP" &
watch "$SYS" &
was=
while sleep 30; do
    ok "$SYS/conf" || continue
    conf; quiet && now=1 || now=0
    [ -n "$was" ] && [ $was != $now ] && refresh
    was=$now
done
