#!/bin/bash
# Sound (runs in the chroot, idempotent): the small player and level meter (privos-play), the session program that starts the sound
# server and plays the system sounds (privos-audio), the volume keys (privos-volume) and the sound theme.
# The sound server itself (PipeWire + ALSA, WirePlumber, the ALSA use-case profiles, alsa-utils) is built by stage3/F-*.sh.
set -euo pipefail
B=/recipes/branding
gcc -O2 -Wall -D_FORTIFY_SOURCE=3 -fstack-protector-strong -fcf-protection -Wl,-z,relro -Wl,-z,now \
    -o /usr/bin/privos-play $B/src/privos-play.c $(pkg-config --cflags --libs libpipewire-0.3) -lm
install -Dm755 $B/bin/privos-audio /usr/bin/privos-audio
install -Dm755 $B/bin/privos-volume /usr/bin/privos-volume
python3 -I -c "import ast, sys; ast.parse(open(sys.argv[1]).read())" /usr/bin/privos-audio
sh -n /usr/bin/privos-volume
rm -rf /usr/share/sounds/privos
install -d /usr/share/sounds/privos/stereo
install -m644 $B/sounds/index.theme /usr/share/sounds/privos/index.theme
install -m644 $B/sounds/stereo/*.wav /usr/share/sounds/privos/stereo/
# Programs that speak plain ALSA go through PipeWire (PipeWire installed /usr/share/alsa/alsa.conf.d/50-pipewire.conf and
# 99-pipewire-default.conf); ALSA's own mixer state is kept by alsactl (udev starts alsa-restore.service for every sound card).
install -d /var/lib/alsa
test -e /usr/share/alsa/alsa.conf.d/99-pipewire-default.conf
# WirePlumber (the session manager of PipeWire): audio only. Bluetooth and cameras are not part of the sound server yet, and there is
# no logind session (privos-audio starts everything); the default profile "requires" those parts and would refuse to start without them.
install -d /etc/wireplumber/wireplumber.conf.d
cat > /etc/wireplumber/wireplumber.conf.d/50-privos.conf <<'EOT'
# PrivOS: audio only (see /usr/share/wireplumber/wireplumber.conf for the profiles)
wireplumber.profiles = {
  main = {
    hardware.bluetooth = disabled
    hardware.video-capture = disabled
  }
}

# A microphone that nobody uses is closed after 1 second instead of 5 (the default): the "microphone in use" symbol of the bar
# follows the capture streams of the sound card (/proc/asound) and must not stay on for seconds after a program stopped recording.
monitor.alsa.rules = [
  {
    matches = [ { node.name = "~alsa_input.*" } ]
    actions = { update-props = { session.suspend-timeout-seconds = 1 } }
  }
]

# An app from Flathub can ask for a connection of its own to PipeWire (Discord and OBS do), for sound: it may play, record and look, but change nothing that is not its own.
# Two things are not there for it at all, whatever it calls itself (WirePlumber alone would show them, and an app that says it is a "Manager" could do everything):
# - the pictures of a shared screen: they are for the app that you have chosen, which gets them through the portal (stage3/pipewire-1.6.12-privos.patch sees to it as well);
# - the parts with which PipeWire makes something in its own process for others: what happens there is outside of the sandbox.
access.permission-managers = [
  {
    name = "sandbox"
    default_permissions = "rx"
    rules = [
      { matches = [ { media.class = "Video/Source" } ], actions = { set-permissions = "-" } }
      { matches = [ { factory.type.name = "!null", factory.name = "!~(client-node|link-factory)" } ], actions = { set-permissions = "-" } }
    ]
  }
]
access.rules = [
  {
    matches = [ { access = "flatpak" }, { access = "restricted" } ]
    actions = { update-props = { permission_manager_name = "sandbox" } }
  }
]
EOT
# The same for programs that speak PulseAudio: nobody can make the sound server load parts. Some of them write to a file, listen in the network or make a connection:
# an app without internet would have some that way.
install -d /etc/pipewire/pipewire-pulse.conf.d
cat > /etc/pipewire/pipewire-pulse.conf.d/50-privos.conf <<'EOT'
pulse.properties = { pulse.allow-module-loading = false }
EOT
echo "audio: ok ($(ls /usr/share/sounds/privos/stereo | wc -l) sounds, $(ls -d /usr/share/alsa/ucm2/conf.d/* | wc -l) ucm drivers)"
