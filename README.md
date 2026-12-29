# PrivOS

<!-- pictures -->
<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="assets/logo/privos-logo.png">
    <img src="assets/logo/privos-logo-dark-text.png" width="260" alt="PrivOS">
  </picture>
</p>
<p align="center"><b>Early access beta</b> &nbsp;·&nbsp; version 0.1.0 &nbsp;·&nbsp; <a href="https://privos-dev.github.io/privos/#download">Download</a></p>
<!-- /pictures -->

A private Linux for your Tor work, built completely from scratch ([Linux From Scratch](https://www.linuxfromscratch.org/) 13.1, systemd), for **real computers and virtual machines**. Few things running, little RAM, nothing that phones home: everything leaves the machine through Tor, and you decide per app what may use a VPN instead. It is meant to be the **main system for Tor work** on a desktop, a laptop or in a VM.

*Deutsch: [README.de.md](README.de.md)*

> **Early access beta (version 0.1.0).** This is a test version: things can break, and some are still missing. Keep nothing on it that you cannot lose, and do not rely on it where your safety depends on it. PrivOS was built and tested in virtual machines (QEMU/KVM with BIOS and UEFI firmware; virtio, NVMe, SATA and USB disks; several graphics devices; emulated sound; a virtual Wi-Fi pair; ACPI sleep; installation with and without disk encryption). The drivers and firmware for real computers are in it, but **it has not been run on real machines yet**. Expect rough edges, and please share a `privos-hwinfo` report when something does not work (see [docs/HARDWARE.md](docs/HARDWARE.md)). What is missing or untested is listed honestly under *Good to know*.

> **Not related to** the AI platform of [PrivOS AI](https://privos.ai/) or to [privOS-builder](https://github.com/polkaulfield/privOS-builder), a small Ubuntu-based project, although the name is the same. This PrivOS is its own Linux system, built from scratch.

<!-- pictures -->
<p align="center">
  <img src="site/assets/shots/start.webp" width="49%" alt="The start screen: Desktop, Terminal, Gateway, Private, Install">
  <img src="site/assets/shots/launcher.webp" width="49%" alt="The launcher over the desktop">
  <img src="site/assets/shots/tiled.webp" width="49%" alt="The system check and htop side by side">
  <img src="site/assets/shots/settings.webp" width="49%" alt="Settings, the page Privacy and security">
  <img src="site/assets/shots/gateway.webp" width="49%" alt="The Gateway: the state of Tor and the way out of every app">
  <img src="site/assets/shots/private.webp" width="49%" alt="The Private session, which lives in RAM">
</p>
<!-- /pictures -->

## What is in it

| Part | What |
|---|---|
| Base | LFS 13.1 (systemd). No polkit, no sudo; software comes as signed packages through the small tool `privos-pkg` ([docs/PACKAGES.md](docs/PACKAGES.md)). Every source and patch, with its licence: [docs/THIRD-PARTY.md](docs/THIRD-PARTY.md). |
| Kernel | Linux 7.1.8 for real computers and VMs: graphics (Intel, AMD, NVIDIA through the open nouveau driver, virtual GPUs), with the matching 3D drivers (Mesa), NVMe, SATA and USB storage, Ethernet, Wi-Fi, sound, touchpads and touchscreens; started by an initramfs that can unlock an encrypted disk. Hardened: `lockdown=integrity`, Yama, Landlock, signed modules only, no `/dev/mem`, kexec, io_uring, userfaultfd or debugfs, restricted `dmesg`/kernel pointers/BPF, `slab_nomerge`, `init_on_alloc`, page-table isolation, randomized memory layout. zram swap (zstd) instead of a swap partition. CPU microcode (Intel and AMD) is loaded at the very start. |
| Installer | On the start screen: erase a disk, use free space next to other systems (Windows included), or partition by hand; optional **LUKS2 disk encryption**, with a passphrase or with **a USB stick as the key** (without the stick the computer does not start, and the disk cannot be read); UEFI and BIOS. See [docs/INSTALL.md](docs/INSTALL.md). |
| Secure Boot and TPM | On the installed system, if you want: Secure Boot with keys that the computer makes itself (a changed kernel does not start), and the chip of the computer (TPM 2.0) holds a part of the key of the disk (in another computer the passphrase alone is not enough then). Both are in *Settings > Privacy and security*; [docs/INSTALL.md](docs/INSTALL.md) says how. |
| Start screen | Loading screen with the PrivOS logo, first-start setup (you choose the passwords), then the cards: Desktop, Terminal, Gateway, Private (and Install on an installation medium). Drawn straight onto the framebuffer by a small Python program: no graphics stack needed, it is there as soon as the kernel is. |
| Network | Wired and **Wi-Fi**. Two modes for the internet link, chosen automatically at boot (details below). Fail-closed firewall: until the real rules are loaded nothing leaves the machine. IPv6 is off. If you want, **a VPN in front of Tor** (Mullvad with up to 16 servers in a row and DAITA, or any WireGuard file): [docs/VPN.md](docs/VPN.md). |
| Desktop | [Hyprland](https://hypr.land) with its own shell (Quickshell/Qt 6): bar, notifications, application launcher, lock screen (your account password), power menu, Settings. Screenshots with an editor, music keys, a night light, an app lock with a PIN, a net watcher: **[docs/DESKTOP.md](docs/DESKTOP.md)**. Smooth, quiet animations (switchable) and a sound theme. What you can see through (the terminal, the browser) shows the picture of the desktop blurred. Terminal: [kitty](https://sw.kovidgoyal.net/kitty/) with a PrivOS-colored config, [fastfetch](https://github.com/fastfetch-cli/fastfetch) with the PrivOS logo as ASCII art in every new terminal. Editor: vim. |
| Sound | PipeWire and WirePlumber from the first start: speakers, headphones, HDMI and USB audio, volume and microphone keys, system sounds (start-up, USB in and out, charger, notifications, lock, ...). The microphone is opened only when a program asks, and the bar shows a red microphone while one records. |
| Settings | One window (`Super+,`) for almost everything: screens, sound, power, appearance, keyboard and mouse, notifications, privacy, what programs learn about the hardware, the way out of every app, network (Tor, Wi-Fi), a VPN in front of Tor, language and time (time zone, setting the clock), updates, system, shortcuts. Two or more screens are supported. See *Settings*. |
| Laptops | Battery in the bar, brightness keys for the screen and the keyboard light, sleep from the power menu, the lid, a key or an idle timer (the screens are locked first). |
| Files | An own file manager with a **vault**: files, passwords, 2FA codes and notes, encrypted with a password of their own ([docs/FILES.md](docs/FILES.md)). The vault types logins for you (`Super+P`) and reads QR codes from the screen (`Super+C`). Photos come from the phone by QR code, and files go to a friend over Tor ([docs/SHARE.md](docs/SHARE.md)). |
| Hardware Spoof | If you want, the kernel gives programs other names and numbers for the parts of the computer: [docs/HARDWARE-SPOOF.md](docs/HARDWARE-SPOOF.md). |
| Gateway | A desktop with a Tor control centre: connection state, circuits, bridges, log, kill-switch state, and the way out of every app. See *Gateway*. |
| Private | A guest session whose home directory, `/tmp` and `/var/tmp` live in RAM; erased when you leave. See *Private session*. |
| Browser | **Zen Browser** (a Firefox-based browser, the Zen project's own build) with strict settings, all of it through Tor. It is **not Tor Browser**. See *Web browser*. |
| App boxes | `privos-box` runs a program, or a launcher entry, so that it can only reach what its profile allows (kernel-enforced with Landlock; not a virtual machine). See *Boxing a program*. |
| Apps | **Flatpak** apps from Flathub with an own manager, the **Apps** window (`Super+A`): search, what an app may do in plain words (sorted worst first), size before installing, a download queue with pause and resume. An app gets a file when you choose it, and links open in the browser. It can show your screen or a window to others, with sound: PrivOS asks first, and a red sign stays in the bar as long as somebody watches. Third-party software in a sandbox that is not a virtual machine; its network traffic goes through Tor (or, app by app, through the VPN). See [docs/FLATPAK.md](docs/FLATPAK.md). |
| Tools | vim, nano, tmux, htop, fastfetch, git, ssh (client and server), gpg, curl, wget, jq, bsdtar/unzip, strace, wl-clipboard, grim + slurp (screenshots); gcc, make, cmake, python, perl; `privos-hwinfo` (a hardware report that is safe to share) and `privos-flash` (writes the ISO or the image to a USB stick). |
| Language | **English by default**, German selectable per account (`privos-lang`). US keyboard (others in Settings and in the installer). |
| Accounts | `root` and `user`, both **without a password** in the image: the first-start setup (or the installer) makes you choose them. Nothing is ever set for you. `guest` belongs to the Private session (locked, no password, no way in except the start screen). |
| Size | ISO: 1.1 GB. Image: 5 GiB disk (it grows to the size of your disk at the first start), about 2.9 GiB of files, 524 MiB of them firmware. RAM: about 330 MB in the text console, about 440 MB with the desktop (see *Good to know*). |

## Start it

### On a real computer

Get the ISO from the **[download page](https://privos-dev.github.io/privos/#download)**, write it to a USB stick (2 GB or more) and start the computer from it. PrivOS runs without being installed and keeps nothing, or installs itself to a disk with the *Install* card. For a stick that keeps everything you do there is the **disk image** (8 GB or more). **[docs/INSTALL.md](docs/INSTALL.md)** has everything: writing the stick on Linux (`privos-flash`), Windows (Rufus in DD mode) and macOS, the boot menu, Secure Boot (off for the stick; the installed system can use it with keys of its own), installing next to Windows, disk encryption, and what to do when the screen stays black (*safe graphics* in the boot menu). **[docs/HARDWARE.md](docs/HARDWARE.md)** says which hardware is covered and what is not.

### In a virtual machine

**The ISO** is the quickest way: put it into the DVD drive of a machine for a 64-bit Linux with 3 GB of RAM. The empty disk is for the installer.

```bash
truncate -s 20G privos-disk.img
qemu-system-x86_64 -enable-kvm -cpu host -smp 2 -m 3G -cdrom privos-0.1.0-x86_64.iso -drive file=privos-disk.img,format=raw,if=virtio -vga std -nic user
```

**The disk image** is a raw disk with a GPT and starts with BIOS **and** UEFI firmware. **Keep your own copy** and run that, because every rebuild of an image replaces the file (and everything you did inside it). Give the copy a new name: a disk you already use (an older PrivOS with your files in it) is overwritten by a copy with the same name.

```bash
zstd -d privos-0.1.0-x86_64.img.zst -o ~/vm/privos-0.1.0.img                      # a release comes as privos-VERSION-x86_64.img.zst
cp --reflink=auto lfs/privos-NEW.img ~/vm/privos-0.1.0.img                         # or: an image that you built yourself (in the folder of the repository)
```

**With a Tor gateway VM** (internet only through the gateway; built for the author's tor-vm-kit):

```bash
python3 <tor-vm-kit>/start-debian.py ~/vm/privos-0.1.0.img
```

PrivOS sees the kit's `tor0` network card and switches to *gateway* mode by itself (the Gateway card of the start screen is greyed out then: the kit's gateway VM already is the gateway).

**Plain QEMU** (from the `lfs` folder of the repository, standalone mode with its own Tor):

```bash
IMG=~/vm/privos-0.1.0.img BOOT=disk ./run-vm.sh            # window like a real PC (SeaBIOS -> GRUB)
IMG=~/vm/privos-0.1.0.img BOOT=disk FIRMWARE=uefi ./run-vm.sh      # the same with UEFI firmware (OVMF; the paths in run-vm.sh are those of Arch Linux)
IMG=~/vm/privos-0.1.0.img DISK=~/vm/target.img STICK=~/vm/stick.img BOOT=disk ./run-vm.sh   # try the installer: an empty disk and a USB stick (the key stick)
IMG=~/vm/privos-0.1.0.img ./run-vm.sh                      # kernel booted directly, serial console in the terminal
```

### First start

The VM shows the loading screen (logo and a moving bar). Because `root` and `user` have no password yet, the setup follows: **Enter** on the welcome page, then a password for `root`, then one for `user` (each twice, with a strength meter; at least 6 characters). Then the start screen appears. The ISO asks for the passwords at every start, because it keeps nothing. On an installation medium the welcome page also offers **I**: install PrivOS to a disk first (see [docs/INSTALL.md](docs/INSTALL.md)).

### The start screen

| Card | What it does |
|---|---|
| **Desktop** | The desktop with the shell. **Everything goes through Tor**, except an app that you set to the VPN yourself. Asks for the password of `user` (not right after the setup). |
| **Terminal** | The plain text console with a normal login. |
| **Gateway** | The same desktop, with the Tor control centre on it: circuits, bridges, a new identity. Asks for the password of `user`. |
| **Private** | A guest desktop that **lives in RAM only**: nothing is kept, everything is gone when you log out or switch off. No password needed (it has no data to protect). Everything goes through Tor, like the Desktop. |
| **Install** | (Only on an installation medium.) The installer: [docs/INSTALL.md](docs/INSTALL.md). |

Keys: `Left` / `Right` (or `Tab`) choose, `1`-`5` or `D` `T` `G` `V` `I` jump to a card, `Enter` starts it, `R` restarts, `P` powers off (both ask first). On the loading screen `Esc` shows the text console.

Leaving a session (power menu, `Super+M`) brings you back to the start screen, and you can choose another card: *Desktop* and *Gateway* are the same desktop with the same firewall, and in *Private* everything goes through Tor.

If something is wrong with the start screen: `privos.start=text` on the kernel command line (the boot menu has an entry *text mode*, or press `e` in GRUB and add it to the `linux` line) gives the old text login; and when the start screen crashes three times in a row, the text login takes over by itself.

### Keys of the desktop

| Key | Action |
|---|---|
| `Super+Enter` | terminal (kitty; every new window shows the PrivOS summary) |
| `Super+Shift+Enter` | fallback terminal (foot), should kitty ever fail to start |
| `Super` (press it and let go) | application launcher (type, arrows, Enter, Esc; `Super` again closes it) - also: `Super+Space`, or click the logo in the bar |
| `Super+,` | Settings (or *Settings* in the launcher) |
| `Super+A` | Apps (install and update Flatpak apps; or *Apps* in the launcher) |
| `Super+E` | Files (your folders and the vault; or *Files* in the launcher; see `docs/FILES.md`) |
| `Super+P` | the vault types a login into the window in front (see `docs/DESKTOP.md`) |
| `Super+C` | read the QR codes on the screen |
| `Super+L` | lock screen (unlock with your account password) - also: lock icon in the bar (not in the Private session: no password there) |
| `Super+Q` | close window |
| `Super+1` ... `5`, `Super+Shift+1` ... `5` | switch workspace / move window there (the numbers in the bar are clickable) |
| `Super+Arrows` | move focus |
| `Super+Ctrl+Left` / `Right` | focus the next screen; with `Shift` the window goes along |
| `Super+V` / `Super+J` | floating on/off / flip the tiling split |
| `Super+Mouse` left / right | move / resize a window |
| `Super+M` | end the session (back to the start screen) |
| `Print` / `Shift+Print` | screenshot of a region / of the whole screen, saved in `~/Pictures`; the card that appears has *Edit* (cut, arrows, text, blacken) |
| Volume, microphone, brightness, sleep, music keys | work as on any laptop; the volume and brightness show a small bar, and what plays is in the bar |

In a VM window the desktop around it may keep the `Super` key for itself. In a window from `run-vm.sh` the whole keyboard belongs to PrivOS while the pointer is over it. Otherwise `Ctrl+Alt+G` gives the keyboard to the QEMU window (and takes it back).

An empty workspace shows the summary of the system and a short help over the picture. Your own text goes into `~/.config/privos/text.txt` (the first line is the title, a line of `---` is drawn as a line); *Settings > Appearance* hides both.

Shut down / restart / log out: the power icon in the bar. (There is no polkit: a small systemd socket that only the group `power` can reach does it. As root, `poweroff` works as usual.)

### Settings

`Super+,` opens one window for almost everything (also: *Settings* in the launcher, or `privos-shell settings [page]`). It is a normal window of the shell, so it costs no RAM while it is closed. What you choose is saved in `~/.config/privos/settings.json`; what belongs to the compositor (screens, keyboard, mouse, colours, gaps, animations) is also written as Lua to `~/.config/privos/hypr-user.lua`, which `hyprland.lua` loads last (a mistake in that file only shows a notification, the desktop still starts). In the Private session all of it lives in RAM and is erased with the rest.

| Page | What you can set |
|---|---|
| Displays | The arrangement (drag the screens to where they stand on your desk, they snap to each other), and per screen: on/off, resolution, refresh rate, scale (only sizes that fit the resolution evenly), rotation, mirroring; *Identify* shows each screen's number. A change is first tried live, then asks *Keep these display settings?* with a 15 s countdown: if nobody answers (the picture is gone), the old settings come back by themselves. The **night light** (warmer colours at the times you choose) and **who draws**: the graphics card, or the processor when a card makes trouble. |
| Sound | Output and input device, volumes, mute, a test sound; *Try the microphone* (listens for at most 30 s, shows the level, records nothing); system sounds on/off, their volume, the start-up sound, and where to put your own sounds. |
| Power | The battery; the brightness of the screen and of the keyboard light; sleep now; suspend when idle (5 to 60 minutes or never); what closing the lid does. |
| Appearance | Wallpaper (pictures from `~/Pictures` and `~/Wallpapers`, fill mode), accent colour, gaps, border width, rounded corners, animations (automatic, full, reduced, off), what the bar shows (window title, date, RAM) and how large it is, what the empty desktop shows. |
| Keyboard and mouse | Layouts (about 30, several at once, switch with Alt+Shift or another key), what Caps Lock does, a Compose key, key repeat, Num Lock, pointer speed and acceleration, natural scrolling, left-handed mouse, tap to click. |
| Notifications | Do not disturb; a test notification. |
| Privacy and security | Lock the screen when idle (1 to 60 minutes), lock now, change the account password, the **app lock** (a PIN), the **key of the disk** (key sticks, passphrase, emergency code, the chip of the computer), **Secure Boot**, what leaves the machine, the system check (`privos-check`). |
| Hardware Spoof | What programs learn about the hardware: processor, graphics card, memory, mainboard, serial numbers, network cards. Off at first; it needs root's password and a restart ([docs/HARDWARE-SPOOF.md](docs/HARDWARE-SPOOF.md)). |
| Apps | For every app: **Tor**, **VPN** (asks for root's password) or **no internet**; and the lock with the PIN. |
| Net watcher | Which app talks to which server right now, how much, and through what. |
| Network and Tor | State of Tor or of the gateway; **Wi-Fi** (switch, networks in range, connect, saved networks, hidden network); in the Gateway desktop also *New identity* and *Restart Tor*. |
| VPN | A VPN in front of Tor: Mullvad with an account number, or the WireGuard file of another provider; the servers, one or up to 16 in a row (multihop), DAITA, on and off, blocking lists, the port. Changes ask for root's password. |
| Language and time | English / Deutsch (the shell restarts), 24-hour clock, time zone **of the desktop** (the machine itself stays on UTC, because a time zone tells a website or a server where you are), **set the date and time**, the **automatic clock** (through Tor, never NTP), and *Hardware clock in local time* for a dual boot with Windows. |
| Updates | Is there a newer PrivOS (asked through Tor, only when you press the button), what is new in it, download, install; the version before it: start it next, or delete it. Installing asks for root's password. **Browser and apps**: new versions come by themselves once a day, through Tor; the switch for that, *Look now*, and the way back to the browser version before. |
| System | What this machine is (kernel, RAM, disk, Tor version), a terminal, the summary with the logo. |
| Shortcuts | The keys of the desktop. |

### More than one screen

Every screen gets its own bar with its own workspace numbers (and the title of the active window only on the screen that has it). The launcher, the power menu and the notifications appear on the screen you are working on; the lock screen covers all screens; in the Gateway desktop the Tor control centre is on the main screen. `Super+Ctrl+Left` / `Right` jump to the next screen, with `Shift` the window goes along. A screen you plug in gets its bar and wallpaper by itself; you place it in *Settings > Displays*.

Screens may come and go, sleep and wake up: each one returns to its own place with its windows. While one in the middle is missing, the others close up, so the pointer reaches every screen. A screen you switched off in Settings comes on when it is the only one left. What you set for a screen holds for that screen: another one on the same socket gets its own resolution. A computer that is started while the monitor is off shows the start screen as soon as you switch it on.

In QEMU a second screen is `-device virtio-gpu-pci,max_outputs=2` (the PrivOS kernel has the driver) with a display that shows every output, for instance `-display gtk`. (Some distributions ship QEMU's graphics devices as separate packages; on Arch Linux this one is `qemu-hw-display-virtio-gpu-pci`.) Monitors at a second graphics card work too. `screenstest.py` tries all of this with four virtual monitors that are plugged in and pulled out while the desktop runs, also while the screen is locked; `settingstest.py` uses Hyprland's own virtual ("headless") outputs. **Not tried with real monitors yet.**

### Sound and microphone

Sound works from the first start (PipeWire with WirePlumber, nothing to set up): speakers, headphones, HDMI and DisplayPort audio and USB audio; a headset that you plug in is found at once. The internal sound chips of recent Intel laptops need *Sound Open Firmware*; it is in the image (see *Good to know*). *Settings > Sound* has the devices, the volumes, a test sound and **Try the microphone**. The volume and microphone keys of the keyboard work and show a small bar. **The microphone is opened only when a program asks for it**; while something records, the bar shows a red microphone. The sound server also speaks the PulseAudio protocol, so programs written for PulseAudio (the browser, for example) work through it.

**System sounds** (switch them off or set their volume in *Settings > Sound*): a short melody when the desktop is ready, a notification sound, a USB stick or card going in or out, the charger plugged in or pulled, a low battery, lock and unlock, a screenshot, the volume and microphone keys, an error. There are 18 of them, synthesised for PrivOS by `assets/make-sounds.py` (plain Python, no recorded samples, so there is nothing to license; the WAV files are in `lfs/branding/sounds/`, named after the freedesktop.org sound theme specification). A WAV file with the same name in `~/.local/share/sounds/privos/stereo/` replaces one.

```bash
privos-audio list            # the names of the sounds
privos-audio play NAME       # play one now
privos-volume up | down | mute | mic-mute | set 40 | get
```

### Animations

Windows, menus, notifications and workspace changes move smoothly (short, quiet, never in the way). *Settings > Appearance > Animations*: **Automatic** (full on a computer with four or more processor cores, reduced on a smaller one), **Full**, **Reduced** or **Off**.

The start screen moves too: the logo fades in, the cards come in one after the other, and the highlight glides from card to card. On a slow screen, or with `privos.noanim` on the kernel command line, these movements are skipped.

### Wi-Fi

*Settings > Network and Tor > Wi-Fi* and the symbol in the bar: switch Wi-Fi on and off, see the networks in range with their strength, connect (a password field opens for a new secured network), disconnect, forget a saved network, enter the name of a hidden network. The same from the command line:

```bash
privos-wifi status | list | scan | saved | on | off
privos-wifi connect NAME            # asks for the password (nothing is shown, nothing goes onto a command line)
privos-wifi disconnect | forget NAME
```

[iwd](https://iwd.wiki.kernel.org/) does the work; a small root helper (a socket that only the group `wifictl` reaches) keeps the passwords in `/var/lib/iwd` (root only, mode 600). Everything that goes over Wi-Fi goes through Tor like everything else: the firewall rules do not depend on the kind of network card. The wireless regulatory database (`regulatory.db`, signed, from kernel.org) is in the image, so the kernel can apply the rules of the country that nearby access points announce; without it only the strict world-wide rules apply and some 5 GHz channels are limited.

Not supported: networks with a user name (WPA Enterprise), and the sign-in pages of hotel and café networks. Such a page needs a browser outside Tor, and there is none; the hotspot of a phone is the way around it. The Private session cannot change Wi-Fi settings; it uses what is connected.

### A VPN in front of Tor

The network you are in and your provider can see that you use Tor. With a VPN in front of it they see the VPN, and the VPN company sees what they saw before: a computer that uses Tor. Off by default. *Settings > VPN*, or:

```bash
privos-vpn places                       # Mullvad's servers (the list comes through Tor)
privos-vpn mullvad "Malmö, Sweden"      # asks for the account number and for root's password
privos-vpn server Norway Zurich Sweden  # three servers in a row (up to 16); --daita on: dummy packets on the way to the first one
privos-vpn import FILE.conf             # any other provider with WireGuard
privos-vpn status | on | off | forget
```

Once it is set up, an app can use the VPN **instead of** Tor (*Settings > Apps*): voice calls, games and large downloads work then.

If the VPN fails, nothing gets out until it is back or you switch it off: the firewall lets only the packets to the (first) server through. What it does for you and what it does not, and what has not been tried yet (a real Mullvad account): [docs/VPN.md](docs/VPN.md).

### Clock and time zone

The machine itself runs on UTC: a time zone tells a website where you are. *Settings > Language and time* sets the **time zone of your desktop**, the 24-hour clock and the **date and time**. The clock has to be right to within a few hours or Tor will not connect, so a computer that was off for a long time, or one without a working clock battery, needs this once. **Dual boot with Windows:** Windows keeps local time in the hardware clock, Linux keeps UTC, so one of them shows the wrong time; switch on *Hardware clock in local time* (after choosing your time zone) and both agree. From the command line:

```bash
privos-clock status
privos-clock set "2026-12-24 10:30"
privos-clock zone Europe/Berlin
privos-clock rtc local | utc
privos-clock sync --wait          # check the clock through Tor now and say what came out
privos-clock auto on | off | default
```

(A small root helper behind a socket that only the group `power` reaches; the Private session cannot change the clock.)

**The clock sets itself, through Tor and never through NTP** (NTP would not go through Tor). It does so where Tor runs on this computer; behind a Tor gateway the gateway has the clock. Three steps, each of which can only move the clock inside bounds: a clock *behind* the signed list of the Tor network is moved forward at once; a clock far *ahead* (Tor cannot connect then) is found by a throw-away second Tor that starts with an earlier clock, which reads the list and sets the clock to within about an hour; and every one to three hours a few onion services of independent organisations are asked for the exact second, and believed only when at least two of them agree and the Tor network's list allows that time. The clock never goes before the build date of the image or the last time that was verified. What it cannot do: a clock that is more than about a year behind, or bridges of the *obfs4* kind (they need a clock that is right to within an hour before they connect), still need one manual set. The card in *Settings* shows the last result, `privos-clock auto off` stops it. The design, its threat model and its limits are in [lfs/branding/clock/DESIGN.md](lfs/branding/clock/DESIGN.md).

### Laptops

The bar shows the battery (charge, charging; a sound when it runs low). The **brightness keys** change the screen and the keyboard light. **Sleep** (suspend to RAM) comes from the power menu, the sleep key, closing the lid, or an idle timer (*Settings > Power*); **the screens are locked before the computer sleeps**, so what you see after waking up is the lock screen, and it wants your password. Tap to click and natural scrolling for the touchpad are in *Settings > Keyboard and mouse*. Hibernation is off on purpose. Whether sleep works depends on the firmware (`cat /sys/power/mem_sleep` shows what the computer offers).

### Disk encryption

The installer can encrypt the whole system with **LUKS2** (aes-xts-plain64, key derivation argon2id). On the encryption page you choose what opens the disk:

- **a passphrase** (8 characters or more), which the computer asks for at every start;
- **a USB stick as the key**: with the stick in, the computer starts without a question; without it there is no start, and the disk cannot be read, not in another computer either. An emergency code on paper opens it when the stick is lost;
- **both**: the stick and a passphrase.

Only a small `/boot` partition stays readable (kernel, initramfs, boot loader). With encryption the swap is compressed RAM only: a swap partition would leak what the memory held. **There is no recovery** when the passphrase is forgotten, or when the stick *and* the emergency code are gone. *Settings > Privacy and security > Key of the disk* adds and removes sticks later. The USB stick image itself is not encrypted; install to a disk with encryption for that. More: [docs/INSTALL.md](docs/INSTALL.md).

### Terminal and system summary

kitty is the terminal. Its PrivOS settings live in `/etc/xdg/kitty/kitty.conf`; your own `~/.config/kitty/kitty.conf` is merged on top. All windows share one kitty process (`--single-instance`), so another window costs very little RAM.

The system summary (fastfetch with the logo) appears after login and in each new terminal window - not in nested shells or tmux:

```bash
privos-fetch                    # show it again (privos-fetch --big: with the big logo)
touch ~/.config/privos/no-fetch # switch it off (delete the file to get it back)
```

Its config is `/etc/xdg/fastfetch/config.jsonc` (yours in `~/.config/fastfetch/config.jsonc` wins); the logo files are in `/usr/share/privos/fastfetch/`.

### Language

```bash
privos-lang          # show the current language
privos-lang de       # Deutsch (for your account, applies at the next login)
privos-lang en       # English
privos-lang --default de    # system default, root only
```

The start screen, the shell and the tools follow it. In the desktop it is one click: *Settings > Language and time*.

### Check the system

```bash
privos-check         # kernel lockdown, sysctls, boot parameters, network mode, firewall, Tor, setuid files, memory, services
```

(as root it can also read the firewall rules)

```bash
privos-hwinfo                # which hardware is there, and which driver took it (no serial numbers, no addresses, no names)
privos-hwinfo -o report.txt  # the same into a file, to share when something does not work
```

## Network modes

`/etc/privos/netmode.conf` (`MODE=auto|gateway|standalone`, default `auto`). Not to be confused with the *Gateway* card of the start screen: the mode says where the internet comes from.

- **gateway** - a network card with the MAC of the tor-vm-kit gateway link exists (`GW_MAC`). PrivOS gets a static address there, its only route and DNS go to the gateway, the firewall lets only TCP and DNS-to-the-gateway out of that card, **no Tor runs locally**. The second card of the kit (`ssh0`) gets `10.0.2.15`; the firewall accepts SSH from the host on it (see *SSH from your PC*). The gateway VM is the only way out here.
- **standalone** - no gateway card: DHCP, a local Tor with a transparent proxy for all TCP and DNS, and a kill switch: if Tor is down, nothing gets out.

The chosen mode is in `/run/privos/mode`. The bar shows `gateway`, or what the Tor on this computer says about its connection: `Tor 45 %` (amber: it is still connecting), `Tor` (green: it is connected), `Tor offline` (amber: nothing gets through, because the cable is out, the Wi-Fi is gone or nobody answers any more; the last one takes it a minute or two to notice), `no Tor` (red: it does not run). Until it is green, nothing gets through it.

## Gateway

The *Gateway* card starts the desktop with the Tor control centre on it: what an empty workspace shows (open a window and it covers the panel; the panel is back on every empty workspace). The bar shows a teal *gateway* mark, the wallpaper is teal and says GATEWAY.

The panel shows:

- **Tor**: connected / connecting (with the bootstrap progress and what Tor is doing), circuits, streams, the speed in both directions, Tor's version; *New identity* and *Restart Tor*.
- **Apps**: every app with its way out: Tor, the VPN, or no internet. It is the same list as in *Settings > Apps*, which the *Desktop* has too.
- **Tor circuits**: the relays of the circuits Tor has built (you → guard → middle → exit, with country).
- **Network and firewall**: the uplink, and whether the kill switch is loaded (only Tor, or only the VPN, may leave the computer).
- **Bridges** for places where Tor is blocked (plain `IP:port fingerprint` bridges; pluggable transports like obfs4 are not installed) and the **Tor log**.

The root service behind the panel (`/run/privos/gateway.sock`, group `gatewayctl`) does what a desktop user cannot: read Tor's state over its control socket, change the bridges file, restart Tor. It accepts a fixed set of requests and nothing else.

Behind the tor-vm-kit gateway (*gateway* mode) the Gateway card is greyed out: Tor runs in the gateway VM then.

## An app beside Tor: through the VPN

Some things do not work over Tor: voice calls, games, large downloads. An app can use the VPN **instead of** Tor for that. Set up a VPN first (*Settings > VPN*), then choose *VPN* for the app in *Settings > Apps*, or:

```bash
privos-net                      # every app that has a rule
privos-net vpn discord          # asks for root's password
privos-net tor discord          # back
privos-net block NAME           # no internet at all; privos-net allow NAME takes it back
```

The servers such an app talks to see the address of the VPN. **There is no way out with your own address:** without a VPN such an app has no internet, and when the VPN fails, it has none either.

**Taking an app out of Tor asks for root's password.** Putting it back does not. The reason: whatever runs as your user - a downloaded program, a browser exploit - must not be able to switch itself outside Tor. A brake stops guessing: each wrong password costs two seconds, five in a row lock it for a minute.

How it works: the desktop starts every app in a control group of its own (`privos-run`, with a small root service behind it), and the firewall decides by the group. A program cannot leave its group. Besides apps from Flathub, only programs that belong to root can be listed: the program and every directory around it must not be changeable by other users (put it under `/opt` or `/usr`), otherwise a program running as you could swap it. Terminal programs cannot be listed. What this does not protect against, and more: [docs/DESKTOP.md](docs/DESKTOP.md), [docs/SECURITY.md](docs/SECURITY.md).

## Private session

The *Private* card is a desktop for the guest account, built so that **nothing of it survives**:

- Its home directory is a fresh **tmpfs** (RAM), filled from `/etc/skel`, at most half of the RAM. Downloads, a browser profile, shell history, settings, caches - all of it exists only in RAM.
- `/tmp` and `/dev/shm` are RAM anyway; `/var/tmp` (the only other place everybody may write to) becomes a tmpfs for the session; so do `/run/user/...` and the login records (`/var/log/wtmp`, `/var/log/lastlog` get RAM copies, so the disk does not even learn that a guest logged in). The system journal is RAM, swap is zram (compressed RAM), core dumps are off.
- The on-disk home of `guest` is an empty directory owned by root, so nothing can be written there without the RAM mount. The guest has no password and no sudo; the only way in is the start screen.
- Everything goes through Tor, exactly like the Desktop (strict firewall). No lock screen: there is no password to unlock with.
- When the session ends (log out, `Super+M`, shut down), the start screen **kills every process of the guest, unmounts everything and deletes what the guest left in shared places** before it shows the menu again. A service does the same at boot, after a crash or a power cut. The start screen remembers its last choice on the disk - but never that it was *Private* (only in RAM).
- The bar shows a pink *private* mark with the RAM the session holds; the wallpaper is rose and says PRIVATE; the power menu reminds you.

The test (`lfs/tools/starttest.py`) writes a marker inside a Private session and searches the **whole disk image** afterwards: it is not there (and a control marker written outside the session is found, so the search works).

What it does **not** protect against: someone who controls the host (a VM snapshot includes the RAM), and Tor's own state, which the system keeps on the disk in every session (which relays it uses - not what you did).

## Web browser

The browser is **Zen Browser**, the Zen project's own prebuilt Linux build (without its updater and ping sender; the version is in `docs/THIRD-PARTY.md`). Zen is a Firefox-based browser: the engine under it is Firefox's, the interface is Zen's own (tabs in a side bar, spaces, "Mods"). **It is not the Tor Browser.** Everything it sends goes through Tor, because the firewall sends it there (unless you set it to the VPN in *Settings > Apps*); Zen has no proxy setting (locked to *none*). But the Tor Browser does two things more that this does not: it makes all its users look alike, and it keeps each site on a circuit of its own. Here a site can still recognise you by what the browser reveals and by what you log in to, and sites that you open at the same time can share an exit relay. "Through Tor" does not mean "anonymous".

What PrivOS sets (`distribution/policies.json` and `privos.cfg` in `/usr/lib/zen`; `lfs/tools/browsertest.py` checks every value inside a running Zen):

- **It does not phone home.** Telemetry, studies, crash reports, update checks, Safe Browsing look-ups (they send hashes of the addresses you visit to Google), captive-portal and connectivity checks, location, DNS-over-HTTPS, search suggestions, sponsored tiles, the AI features (chat, link previews, smart tab groups, translation), Firefox accounts, WebRTC, push messages, DRM and Zen's own first-start pages and update notices are off and locked. What remains are Mozilla's *Remote Settings* servers (blocklists, certificate-revocation data, search engine definitions), asked through Tor: in the test, a fresh profile that nobody touched asked for that one name and no other (`docs/SECURITY.md`). Zen's own extras (Mods, Live Folders, integrations, Share) are not active in a fresh profile and, as far as the code of the build shows, fetch things only once you set them up (read from the code, not tested one by one).
- **HTTPS-Only mode is forced** (TLS 1.2 at least). The default search engine is DuckDuckGo: what you type in the address bar goes there, through Tor.
- **Onion sites open** (`http://….onion`), because here Tor looks up the names. A site that you reach from an onion site does not learn its address. When Zen uses the VPN it refuses onion names, as every Firefox does: the name server of the VPN must not see them.
- **Fingerprint resistance is on** (`privacy.resistFingerprinting` with letterboxing; you can turn it off in `about:config`): time zone UTC, language en-US, a rounded page size (that is where the margins around a page come from), a generic user agent (it says Firefox, not Zen), coarse timers. Some sites then show wrong times or cannot use their dark mode. It hides less than the Tor Browser does (the number of processor cores, for instance, is still visible).
- **Sandbox:** page, media and utility processes run with a seccomp filter, without new privileges, in namespaces of their own and an empty root directory (this is why the kernel has `CONFIG_USER_NS=y`). **The network code runs in the main process, which has no sandbox** (as in every Firefox; this version of the engine has no separate network process, and the Firefox ESR that PrivOS used before Zen had one).
- **Sound works** (Zen plays through the PulseAudio client library, PrivOS's sound server is PipeWire: the test plays a tone in a page and finds it on the virtual sound card), and **emoji and CJK fonts** (Noto) are in the image.
- **No DRM, no H.264:** DRM (Widevine, which Zen would download at run time) is locked off, and the codec library (ffmpeg) is not in the image, so the browser itself reports no H.264 decoder. Netflix and similar sites do not play; neither does a video that only exists as MP4/H.264. The browser reports VP9, AV1, Opus, Vorbis, MP3, FLAC and AAC as playable (reported, not each one tried).
- **New versions come by themselves.** Zen publishes one about once a week. PrivOS looks once a day, through Tor, tries the new version, and uses it from the next start of the browser on; *Settings > Updates* has the switch, and the way back to the version before ([docs/UPDATE.md](docs/UPDATE.md)). **The build is not signed**: Zen publishes no signature for its releases, so PrivOS compares every download with the SHA-256 that GitHub shows for the file. That shows that it is the file GitHub holds for the release, not who built it. Treat the browser as the program of this computer that is most likely to be attacked, and use a *Private* session for risky pages. (A `privos-box` box does not work with Zen as shipped: its own sandbox has to write `/proc/self/uid_map`, which the box refuses, and no window appears. It starts, with its own sandbox intact, when the box makes `/proc` writable (`--rw /proc`), at a price: the boxed program can then write the `/proc` files of your other processes. Nothing boxes Zen for you; see `docs/BOX.md`.)
- **First start:** Zen shows no first-start page, wizard or notice: PrivOS marks the welcome wizard as seen and blanks the first-run and "what's new" pages.
- **It looks like the desktop:** black and grey, the same font, thin frames, straight corners; the search is laid out like the launcher, and where the window is empty the desktop shines through, blurred. A private window is rose. A link from another program opens in a small window in the middle of the screen (`Ctrl+O` there takes it into the browser's own window, `Ctrl+W` closes it). The windows for opening and saving a file match, too. Two small files in the profile (`chrome/userChrome.css` and `userContent.css`) load it from `/usr/share/privos/zen`; if you have files of your own there, PrivOS leaves them alone. To switch it off, in `about:config`: `privos.look` = false brings back Zen's own look, `zen.widget.linux.transparency` = false gives black instead of glass. It also steps aside when you set Zen to its light colours. Websites cannot see any of it: the test takes 178,000 measurements of a page, with the look and without, and they are the same.
- **Where it keeps things:** the profile is in `~/.config/zen`, caches in `~/.cache/zen`, the web cache is switched off. In the *Private* session all of it is in RAM and gone when you leave.

Size and speed (VM with 4 CPUs and no GPU, Mesa's software renderer): 415 MB on the disk, a window after a few seconds, 360 to 400 MB less free memory for one empty tab (three small tabs: 435 to 485 MB; ten to fourteen processes; the spread is between runs). It started and ran on an emulated Nehalem processor (2008, SSE4.2, no AVX); older ones were not tried. It has **not** been tried on real graphics hardware, nor with a real Tor connection (the tests replace Tor by a stand-in, so that they can see exactly what Zen sends). Zen Browser is a project of its own, and PrivOS is not related to it or to Mozilla and is not endorsed by either; Firefox is a trademark of the Mozilla Foundation.

## Boxing a program

`privos-box` starts a program so that it, and everything it starts, can only reach what a *profile* allows. The kernel enforces it (Landlock). A picture viewer can then read the one picture it was given and nothing else of yours; a browser cannot touch `~/.ssh`, your other dot folders, the vault or the root helper sockets of PrivOS.

```bash
privos-box --profile untrusted --rw ~/job -- ./tool   # system files read-only, ~/job writable, no TCP, nothing else of yours
privos-box explain browser                            # what a profile allows (starts nothing)
privos-box set imv viewer                             # a launcher entry that always runs in the box
privos-box apps                                       # which app runs in which box
```

The profiles are in `/etc/privos/box/` (`untrusted`, `viewer`, `browser`, `browser-strict` and a few building blocks); your own files in `~/.config/privos/box/` can only add to them. A kernel that cannot enforce everything a box asks for makes `privos-box` refuse to start (`--best-effort` starts anyway and warns loudly). **Zen does not start in the `browser` box as shipped**: its own sandbox needs a writable `/proc`, which no profile allows by default; [docs/BOX.md](docs/BOX.md) has the measurements and what the workaround costs.

What it is **not**: a virtual machine, or a complete sandbox. The program still runs as the same user on the same Wayland desktop. The kernel's Landlock in the image (ABI 9) does not stop UDP, changes to file metadata (`chmod`), or code that is already running, and a program can still use everything the compositor offers every window. [docs/BOX.md](docs/BOX.md) lists these limits, the profile language, the tests, and why the browser does not start in its box as shipped (it has a sandbox of its own).

## Installing software

There is no `sudo` and no distribution package manager. Three ways, from simple to checked: build from source as root (`su -`, then `./configure --prefix=/usr/local && make && make install`; the image has `gcc` and `make`), unpack a tarball into `/opt/NAME` and link it into `/usr/local/bin`, or use **`privos-pkg`** (alias `pkg`) with signed packages:

```bash
privos-pkg install hello-1.0-x86_64.pkg.tar   # checks the signature, asks for root's password, installs to /opt/hello
privos-pkg list; privos-pkg verify            # what is installed; are the files still as installed?
privos-pkg remove hello
privos-pkg key add ~/mykey.pem.pub mykey      # whose signatures you accept: PrivOS ships no key, the key is yours
```

The request of the desktop user goes to a small root helper on a systemd socket (like the power menu), which asks for **root's** password with the same brake as the switch for apps and copies only files whose signature and checksums it has checked; `su -` runs the tool directly. Packages go to `/opt/NAME`, never over a file of the base system, contain no install scripts, and an interrupted installation is finished by `privos-pkg repair`. A repository can be a folder, a USB stick or a web address (through Tor). What it does **not** protect against: a signed package is not harmless (its programs run with your rights, without a sandbox), every trusted key may sign anything, and there is no revocation. How to make your own key and packages, and the limits: [docs/PACKAGES.md](docs/PACKAGES.md).

**Flatpak apps** (the usual desktop programs) come through the **Apps** window (`Super+A`, or *Apps* in the launcher): "Set up Flathub" adds Flathub to *your* account only, after checking the fingerprint of its key; then you search, read what an app may do, and install. Each app runs in a sandbox of its own, and you can switch off what it asked for. New versions come by themselves once a day (*Settings > Updates*); one that wants to do more than before waits for your yes. Apps are third-party software: PrivOS checks that a download is what the source published (its signature), not that it is good, and a sandbox is not a virtual machine. Flatpak needs the user namespaces that the kernel has on (see *Good to know*). The details, and what was tested and what was not: [docs/FLATPAK.md](docs/FLATPAK.md).

## SSH from your PC (tor-vm-kit)

In gateway mode the VM accepts SSH on the kit's `ssh0` card only - nowhere else, and only with a key (no passwords, no root). systemd listens and starts `sshd` per connection, so nothing runs while nobody is connected. The VM makes its own host key at the first connection.

Put your public key into `~/.ssh/authorized_keys` of `user` (inside the VM: `mkdir -p ~/.ssh && vim ~/.ssh/authorized_keys`), then on your PC:

```bash
ssh -p 22228 user@127.0.0.1
```

## Disk

The root filesystem grows with the disk: on the first start partition 3 and its ext4 filesystem are extended to the end of the disk (a USB stick, or a virtual disk you enlarged on the host with `qemu-img resize disk.img +10G` while the VM is off). Installed systems grow like this too, with or without encryption.

## Build it yourself

Everything is built **without root** (user namespaces) in `lfs/`. The host needs QEMU for testing, python 3 and the usual build tools. The sources (about 7 GB) are downloaded once. Step by step, with the requirements and the reproducibility notes: **[docs/BUILDING.md](docs/BUILDING.md)**.

```bash
cd lfs                                                    # in the folder of the repository
./fetch.sh && ./all.sh                                    # base system (LFS book, ~hours)
for g in A B C F G H I J K L; do ./stage3.sh $g; done       # Tor, graphics + Hyprland, Qt + Quickshell + tools, audio + Wi-Fi + disk encryption, GTK + fonts + Zen, Flatpak, the pixel font, graphics drivers, portals, sharing the screen + Secure Boot (resumable)
./stage2.sh kernel                                        # the hardened kernel
python3 -I tools/pick-firmware.py rootfs --tarball ... --intel-microcode ... --regdb ... --sof ...   # the firmware the modules ask for, the Wi-Fi rules, Sound Open Firmware
./stage2.sh config                                        # PrivOS configuration: users, network modes, i18n, hardening, session, shell, start screen, installer, ...
./stage2.sh stage                                         # image tree without build leftovers
IMG=privos-new.img STAGE=stage ./mkimage.sh 5G            # bootable image (BIOS + UEFI) under a NEW name
./mkiso.sh privos-new.iso                                 # the same system as an ISO
```

`./stage2.sh config && ./stage2.sh stage && IMG=... STAGE=stage ./mkimage.sh 5G` (about a minute and a half) is all you need after changing something in `lfs/branding/` (shell, Hyprland config, scripts, translations in `branding/i18n/de.po`) or `lfs/stage2/`. `mkimage.sh` refuses to overwrite a file: a disk image that a virtual machine has open is destroyed by being rebuilt in place.

Tests run in QEMU without a window (`lfs/tools/`); **run them on a disposable copy** (`cp --reflink=always`), they set throwaway passwords:

| Test | What it checks |
|---|---|
| `testall.py` | runs all of the tests below in one go (the host tests first, then the VM tests two at a time, each on its own copy of the image) and prints one table: `python3 -I tools/testall.py IMAGE OUTDIR` |
| `boottest.py` | boots the image like a PC: BIOS and UEFI, virtio / NVMe / SATA / USB / SCSI disks, direct kernel boot, the first-start growth of the disk, the safe-graphics entry |
| `isotest.py`, `isocheck.py` | the ISO: starts from a DVD and from sticks with BIOS and UEFI, its menu, a damaged medium, a missing one, too little memory, the desktop; nothing is ever written to it; file by file the same PrivOS as in the image |
| `installtest.py`, `installuitest.py` | the installer: every method (erase, free space, manual, with and without encryption) in BIOS and UEFI, then the installed system booted on its own; the installer screens with real key presses |
| `placestest.py` | on the host, no VM: where the screens stand when some are unplugged, asleep, switched off or arranged by hand (the rules the shell gives Hyprland), and 4000 random desks |
| `uianimtest.py` | on the host, no VM: the movements of the start screen (logo fade, cards coming in, highlight glide), and that they are off with `privos.noanim` or on a slow screen |
| `starttest.py` | the start screen with real key presses, pixel by pixel against the same scenes rendered on the host: loading screen, setup, the cards, Terminal, Desktop (wrong password, session), **Private** (RAM mounts, cleanup, nothing on the disk) |
| `shelltest.py`, `settingstest.py` | desktop and shell with mouse clicks and keys (bar, notifications, launcher, workspaces, lock screen, power menu, kitty, memory), and every page of Settings with what it does to the machine |
| `screenstest.py` | several monitors: four virtual ones with their own names, sizes and refresh rates that come and go while the desktop runs and while it is locked, all of them off and on again, another monitor on the same socket, monitors at a second graphics card |
| `gwtest.py`, `appnettest.py` | the Gateway (root service, panel) and the way out of every app (Tor, VPN, nothing: control groups, firewall, password brake, the net watcher) - without any real network traffic |
| `extrastest.py`, `keeptest.py`, `sharetest.py` | with real keys and a real mouse: the app lock, screenshots and their editor, music, the night light; logins typed into a window, 2FA codes, QR codes; photos from the phone and files over Tor (the encryption, the hole in the firewall, visitors who mean harm) |
| `filestest.py`, `opentest.py` | the helper of *Files* and the vault; files open in the right program and leave no trace |
| `flatpaktest.py`, `appstest.py`, `portaltest.py` | Flatpak with a repository that is built inside the VM (install, update, damaged and unsigned updates, the daily updates); the Apps window; an app in its sandbox gets a file, opens a link, shows a notification, and does not reach programs outside |
| `casttest.py` | sharing the screen: what an app in a sandbox gets to see, what stays black, the sound, and how it ends |
| `secureboottest.py`, `chiptest.py` | Secure Boot with keys of the computer's own, in a UEFI that enforces it; the chip of the computer (TPM) as a key of the disk |
| `keysticktest.py` | the key stick: starts with it, without it, with the emergency code, with a passphrase, a second stick, a lost one, pulling it out |
| `spooftest.py` | the Hardware Spoof: what every way of asking says with it, and that a wrong setting stops nothing |
| `gfxdrawtest.py` | who draws the desktop, the graphics card or the processor: a made-up card that works, crashes, hangs or draws wrongly |
| `memtest.py` | a program eats all the memory: only that program is ended, the desktop goes on and answers all the time |
| `hardentest.py` | the kernel refuses modules without the right signature; the usual ways of a normal user to more rights; no program can listen to the keyboard; every service that is killed comes back by itself |
| `boxtest.py` | `privos-box`: about ninety single actions in real boxes, broken and random profiles, on the host and on the kernel of the image |
| `vpntest.py` | the VPN in front of Tor: only WireGuard to the (first) server leaves the network card, and nothing at all when it is silent, broken or its settings are damaged; rows of up to 16 servers, of which each one sees only its neighbours; DAITA; signing in at a stand-in for Mullvad over HTTPS, and Settings > VPN |
| `updatetest.py`, `updatenettest.py` | updates: every kind of changed setting, the power cut at every step, a new version that does not start, the way back; signatures, damaged and old answers, a download over a connection that breaks, and the whole way in Settings > Updates with a stand-in for the project's page |
| `audiotest.py` | sound server, devices, volume keys, the microphone indicator, system sounds recognised from a recording of the virtual sound card, animation profiles |
| `browsertest.py` | Zen: started from the launcher as a native Wayland window, the sandbox of every process, every locked setting read back from the running browser, and that **everything it sends ends at Tor's two doors** (Tor is replaced by a stand-in that records names and connections, with a sniffer on a second link, the firewall's drop counter and a positive and a negative control); its look (files, colours, glass, the file dialog, both switches, and that a website measures the same with and without it); sound, speed of the software renderer, the Private session (a visited name is on the disk image after a Desktop session and not after a Private one) |
| `zenuptest.py` | the browser updates itself: hostile archives, broken downloads, a new version that does not run, the way there and back, with a stand-in for GitHub |
| `audioeventtest.py` | on the host, no VM: which sound the plug-in, charger and battery events of the kernel lead to (the logic of `privos-audio`) |
| `wifitest.py`, `clocktest.py` | Wi-Fi with two virtual radios (access point, wrong and right password, saved networks, bad input) and the clock helper (set, time zone, hardware clock in local time, refusals) |
| `pkgtest.py` | the package manager: on the host, no VM (about 1000 checks: hostile and broken packages, the power cut at every step of an installation, the root helper's protocol and brake, repositories, the command line, German texts) and in a VM (the real helper under systemd, `guest` refused, the brake, a real power cut) |
| `timesynctest.py`, `timesyncvmtest.py` | the automatic clock: on the host, no VM, a simulated clock, Tor and onion services (clocks hours, days and years off in both directions, unreachable sources, one liar among several, all liars, the bounds, hardware clock modes, jumps and pauses, reboots, the Private session); in a VM, the units, the command line, the clock shim and the start of the probe with the real Tor binary (no network there), and the whole sync, the card in the Settings and a reboot with an emptied hardware clock against a stand-in for Tor and the onion services |
| `tornettest.py` | **not part of `testall.py`, it needs the real internet:** a VM connects to the real Tor network; the bar, a program, Zen and an onion site through Tor, the cable out and in again, a line on which nobody answers, the Gateway panel, clocks that are days and years off, the list of time sources; and every packet that left the VM has to be DHCP, ARP or a connection to a relay from Tor's own lists |
| `suspendtest.py`, `batterytest.py`, `brightnesstest.py` | sleep and wake-up (the screens are locked before the sleep and are still locked after waking up), battery, brightness |
| `gpudrvtest.py`, `gfxtest.py`, `fbdepthtest.py`, `hwinfotest.py`, `flashtest.py` | graphics drivers and the safe-graphics net, the framebuffer depth, the hardware report, the USB flash tool |
| `installunittest.py`, `pmbrcheck.py` | on the host, no VM: parts of the installer (which other systems end up in the boot menu, the boot flag of the protective MBR) and the check that reads an image like the strictest UEFI firmware does (EDK2 from before July 2021 ignores a stick whose protective MBR has the boot flag, and QEMU's firmware never shows that) |
| `sshtest.py`, `freshcheck.py`, `ttytest.py` | SSH in gateway mode, a fresh image, the plain text console (`privos.start=text`) |
| `uipreview.py`, `shellpreview.py`, `i18ncheck.py` | render the start screen and the shell on the host with fake data in seconds; `shellpreview.py --scenario compile` runs every QML file through the real engine; every English text has a German one |
| `sitecheck.py`, `sitepics.py` | the website (`site/`): the check builds it with and without a release and looks at links, pictures, checksums, English and German in step, contrast; `sitepics.py` takes its desktop pictures inside a test VM |
| `neutraltest.py`, `imagescantest.py` | on the host, no VM, with invented names: the name and kernel release of the build PC leave the finished tree (`lfs/stage2/neutral.py`, the last step of `./stage2.sh config`), and the image scan (`release.py image`) finds words planted in small made-up images, also inside compressed files |

| Path | Contents |
|---|---|
| `assets/` | logo and generated artwork (`logo/privos-original.png` is never modified) |
| `docs/` | install guide, what the desktop can do, VPN, files and vault, sharing, updates, hardware, security policy, building, third-party licences |
| `site/` | the website (static, no JavaScript, English and German): generator, texts, pictures; `python3 -I site/build.py`, see `site/README.md` |
| `.github/` | for GitHub: the workflow that builds and publishes the website, and the forms for issues (the steps are in `site/README.md`) |
| `lfs/recipes/`, `lfs/stage3/` | package recipes (base, graphics, Qt, audio, Wi-Fi, disk encryption, browser) |
| `lfs/stage2/` | kernel config + PrivOS configuration scripts |
| `lfs/branding/` | everything that is installed into the system: shell (`shell/`), start screen and installer (`ui/`, `install/`), gateway, private, Wi-Fi and clock services, session, sounds, translations, scripts |
| `lfs/tools/` | image helpers and test drivers |

## Good to know

- RAM (VM with 2 GB, measured in the tests): about 330 MB in the text console; about 440 MB with the desktop (the Gateway desktop with its panel a little more; Private about the same plus what the session stores in RAM). The first kitty window costs a few MB more, later ones very little.
- When the memory is full, PrivOS ends the program that needs the most (of a browser: one tab) before the computer stands still, and says so ([docs/DESKTOP.md](docs/DESKTOP.md)).
- **Who draws.** PrivOS has the 3D drivers for the common graphics cards (Intel, AMD, NVIDIA through nouveau). At the start it tries the card, unseen; if the trial goes wrong, the processor draws, which is slower but works. *Settings > Displays* shows who draws and lets you choose. In a VM it is usually the processor. **None of this has been tried with a real card yet** ([docs/HARDWARE.md](docs/HARDWARE.md)).
- **Not tested on real hardware yet** (see the status note above): graphics drivers on real GPUs (NVIDIA only through the open nouveau driver; the proprietary driver is not included and cannot be loaded: signed modules only), several real monitors, real Wi-Fi chips, sleep on real firmware, touchpads, speakers and microphones. `privos-hwinfo` and the safe-graphics entry of the boot menu are there for this.
- **Secure Boot must be off to install**: the stick is not signed. The installed system can use it afterwards, with keys that your computer makes itself (*Settings > Privacy and security*), and the chip of the computer (TPM 2.0) can hold a part of the key of the disk: [docs/INSTALL.md](docs/INSTALL.md). Both were tried in virtual machines only.
- **Sound Open Firmware (SOF)** for the internal sound chips of many Intel laptops from about 2020 on is in the image (the sof-bin release), but **it could not be tested**: QEMU has no such chip. If the internal speakers or the microphone of a laptop do not show up in *Settings > Sound*, send a `privos-hwinfo` report. AMD laptops mostly use kernel drivers that need no firmware (untested as well); the separate SOF images of the AMD chips are not part of any release that PrivOS takes its firmware from. HD-Audio desktops, HDMI and USB audio do not need SOF.
- **Bluetooth, webcams (`uvcvideo`), Thunderbolt/USB4 and FireWire are switched off on purpose** (`/etc/modprobe.d/privos.conf`); there is no Bluetooth stack yet.
- The browser is Zen (built on Firefox), **not Tor Browser** (see *Web browser*): it goes through Tor, but it does not make you look like every other Tor user. Apps like Discord or games are not part of PrivOS: they come from Flathub through the *Apps* window, and calls need the VPN (*An app beside Tor*).
- **Updates:** *Settings > Updates* (or `privos-update` in a terminal) looks for a new version through Tor, downloads it and puts it over the installed system; it is only accepted with the signature of the project. Accounts, files, apps and settings stay, and the old version stays on the disk as a way back; if you cannot log in to the new one, switching off and on again brings the old one back. PrivOS never looks for a new PrivOS by itself, and the boot loader is not renewed. The browser and the apps are different: they update themselves once a day, unless you switch it off. See [docs/UPDATE.md](docs/UPDATE.md).
- The downloads of the build are checked against checksums where the build has them (the md5 sums of the LFS book; SHA-256 sums that were recorded when the files were first downloaded, and the publishers' own sums for a few); **GPG signatures are not verified yet**. The image is **not bit-for-bit reproducible yet** (see [docs/BUILDING.md](docs/BUILDING.md)).
- The system sounds were checked from a recording of the virtual sound card (frequency analysis: the right sound at the right time, complete); nobody has listened to them on real speakers yet.
- **User namespaces are on in the kernel** (`CONFIG_USER_NS=y`), because the sandboxes of the browser and of Flatpak apps need them. The price is a larger local attack surface: a program that runs as a user can reach netfilter, mounts, overlayfs and FUSE inside its own namespaces. `sysctl user.max_user_namespaces=0` switches them off at run time (then neither sandbox starts).
- **The automatic clock is new.** Most of its cases were tested against a simulated clock, Tor and onion services. On the live Tor network it ran on one day only (26 December 2026, in a VM): a clock five days ahead was right after less than two minutes, an image of two months ago on a computer with an empty clock battery after about one, a clock 52 minutes behind after ten (the first round of questions ran into time-outs, and it waits before the next). Of the 29 onion time sources on the starter list (`lfs/branding/clock/timesync-sources.conf`) 28 answered; one of them was four seconds off, the others less than one. Whether they stay online is up to those who run them. If it does not work for you, `privos-clock auto off`, set the clock by hand and send what `privos-clock status` says.
- The gateway mode has been tested with a stand-in, not yet with the real tor-vm-kit gateway: check `privos-check` and `journalctl -b -u privos-netmode` on first use.
- Compilers (gcc, make, cmake) and python/perl are inside the image; remove them from `./stage2.sh stage` for a smaller, more locked-down image.
- The start screen needs a framebuffer: the kernel has `CONFIG_FB_DEVICE=y` (the `/dev/fb0` it draws on).
- Services PrivOS does not use are masked (systemd-nsresourced, machined, mountfsd, sysext, ...) and the SSH generator that would add a local sshd socket is switched off: fewer processes, less RAM, less attack surface.

## Licences and sources

PrivOS is made of free software: the Linux kernel (GPL-2.0), the GNU toolchain and tools, systemd, Hyprland, Qt, PipeWire, iwd, Tor and many more, each under its own licence; the firmware files are redistributable binary blobs (their licences are in `/usr/share/licenses/` of the image: `linux-firmware`, `sof-bin`, `wireless-regdb`). **[docs/THIRD-PARTY.md](docs/THIRD-PARTY.md)** lists all 250 components (225 of them in the image) with their licences, the patches that were applied, and how to get the source code (the release comes with a `sources/` folder that holds every source archive).

**PrivOS' own files** (the shell, the start screen, the installer, the scripts, the tests, the sound generator and the documents) are free software under the **GNU General Public License, version 3 or (at your option) any later version**: see [LICENSE](LICENSE). The PrivOS name, the logo and the pictures (`assets/logo`, `lfs/branding/*.png`, the wallpapers) are not part of that licence: ask before you use them for something else.
