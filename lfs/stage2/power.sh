#!/bin/bash
# privos-power handler (root): one request per connection on /run/privos/power.sock (only the group "power" may
# connect). The first line decides:
#   poweroff | reboot | suspend     do it (suspend: the screens are locked first by privos-sleep-lock.service)
#   lid suspend | lid ignore        what closing the laptop lid does (systemd-logind reads it at once)
# anything else is ignored. There is no polkit, so a normal user could not use systemctl poweroff / suspend otherwise.
IFS= read -r -t 5 cmd || exit 0
case "$cmd" in
  poweroff|reboot|suspend) exec /usr/bin/systemctl --no-block "$cmd" ;;
  "lid suspend"|"lid ignore")
    act=${cmd#lid }
    d=/etc/systemd/logind.conf.d
    install -d -m755 "$d" || exit 1
    printf '[Login]\nHandleLidSwitch=%s\nHandleLidSwitchExternalPower=%s\n' "$act" "$act" > "$d/.20-privos-lid.conf" || exit 1
    mv -f "$d/.20-privos-lid.conf" "$d/20-privos-lid.conf" || exit 1
    exec /usr/bin/systemctl kill -s HUP systemd-logind ;;
esac
