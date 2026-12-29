# Building PrivOS from source

PrivOS is built from source with **Linux From Scratch 13.1 (systemd)** as the base, plus the PrivOS layers on top. Everything is
built **without root**, inside user namespaces, in the folder `lfs/` of this repository. Nothing is installed on the build machine.

## What you need

- A 64-bit Linux computer with **user namespaces** switched on, `newuidmap` / `newgidmap` (package `shadow` or `uidmap`) and a range
  for your account in `/etc/subuid` and `/etc/subgid`. The build uses `unshare --map-root-user --map-auto`.
- About **30 GB of free disk space** (sources 7 GB, the build tree 10 GB, the kernel build tree 3 GB, images 3 GB each, more for tests),
  8 GB of RAM or more, and **several hours** on a modern 8-core machine (the base system and the graphics stack are the long part).
- Python 3.10 or newer, `curl`, `tar`, `xz`, `zstd`, `sfdisk` (util-linux), `mke2fs`, `mkfs.vfat` + `mtools` (dosfstools, mtools).
- To test: QEMU with KVM and OVMF (UEFI firmware). All tests run in QEMU without a window.

## Steps

The LFS book itself is not part of this repository (its licence, CC BY-NC-SA, does not allow commercial use). Before the first
build, put two files of the book's download page for **LFS 13.1 (systemd)** into `lfs/book/`: `wget-list-systemd`, saved there as
`wget-list`, and `md5sums`. `fetch.sh` reads the addresses from the first and checks the downloads against the second.

```bash
cd lfs

./fetch.sh                  # the sources of the LFS book (checked against the book's md5sums)
./all.sh                    # cross toolchain -> chroot -> base system (several hours; resumable: rootfs/.state)

./stage3.sh A               # Tor, nftables, curl
./stage3.sh B               # graphics stack: Mesa, Wayland, Hyprland and its libraries
./stage3.sh C               # Qt 6, Quickshell, everyday tools, the kitty terminal, fastfetch
./stage3.sh F               # audio (PipeWire), Wi-Fi (iwd), disk encryption (cryptsetup)
./stage3.sh G               # the web browser: X11 client libraries, GTK 3, PulseAudio client library, fonts, Zen Browser (its own build, not compiled here)
./stage3.sh H               # Flatpak: libostree, bubblewrap, xdg-dbus-proxy, flatpak (needs gdk-pixbuf from group G, so G comes first)
./stage3.sh I               # the pixel font of the desktop
./stage3.sh J               # the graphics drivers: Mesa again, with what its drivers need to be built (clang, SPIR-V tools, the Vulkan loader)
./stage3.sh K               # xdg-desktop-portal (files and links for apps in a sandbox), quirc (reads QR codes), GotaTun (the VPN with DAITA)
./stage3.sh L               # sharing the screen (sdbus-c++, xdg-desktop-portal-hyprland), the chip of the computer (tpm2-tss), GRUB again, for Secure Boot

./stage2.sh kernel          # the hardened kernel, with one patch: stage2/kernel-spoof.patch (about 25 minutes; a full rebuild every time)
python3 -I tools/pick-firmware.py rootfs \
    --tarball rootfs/sources/linux-firmware-VERSION.tar.xz \
    --intel-microcode rootfs/sources/microcode-VERSION.tar.gz \
    --regdb rootfs/sources/wireless-regdb-VERSION.tar.xz \
    --sof rootfs/sources/sof-bin-VERSION.tar.gz                   # only the firmware the kernel's modules ask for (+ the Wi-Fi rules, Sound Open Firmware)

./stage2.sh config          # the PrivOS layer: users, network modes, hardening, session, shell, installer, helpers
./stage2.sh stage           # the image tree, without build leftovers
IMG=privos-new.img STAGE=stage ./mkimage.sh 5G     # a bootable hybrid image (BIOS + UEFI), under a NEW name
./mkiso.sh privos-new.iso   # the same system as an ISO (needs xorriso and mksquashfs)
```

Each `stage3.sh` set is resumable and can be repeated. The sources of stages A to L are listed with their addresses in
`lfs/stage3/` (`wget-list-A`, `fetch-B.sh`, `F-sources.txt`, `G-sources.txt` with `fetch-G.sh`, `fetch-H.py`, `fetch-IJK.sh`, ...). The files
`*-sources.sha256` there pin the checksums from stage F on; they were recorded when the files were first downloaded (trust on
first use; the small Rust pieces of the stages J and K against the lists of the projects that use them). A release has all of them
in `sources/`: put them into `lfs/rootfs/sources/` instead of downloading, and unpack its `crates-*.tar` there. **The GPG signatures of the downloads are not verified yet** - if that matters to you, verify the archives against the
projects' signatures before building. Stage G checks what exists: the GNOME tarballs and PulseAudio against the `.sha256sum` next to them (same server: transfer
integrity only), the browser against the SHA-256 that GitHub's release API shows (**Zen publishes no signature and no build attestation, so who built
it is not verified**), and every file against the pin. The signature file of libsndfile is stored but not checked (its key was not fetched).

After a change in `lfs/branding/` (shell, scripts, translations) or `lfs/stage2/` you only need the last three commands
(`config`, `stage`, `mkimage`): about a minute and a half.

`mkimage.sh` refuses to overwrite an existing file. That is on purpose: a disk image that a virtual machine has open is destroyed by
being rebuilt in place.

The size you give `mkimage.sh` is only the size of the disk file (5 GiB holds the system - 2.9 GiB of files - with more than 1 GB left free after the first start; 4 GiB would be too small
with the browser in it. An image that size still fits on every "8 GB" USB stick); the root file system grows to the whole disk at the first start.

**The ISO** (`mkiso.sh`) holds the same tree, packed into one file (squashfs). `iso/init` puts it together at the start: the packed system, over it the few files that
have to be different on the ISO (`fstab`, a mark for the installer), and on top a layer in memory that takes every change. The installer copies the system without
these differences. The folder also has the boot menu, and `iso/files` lists the programs of PrivOS that know about the ISO: when they are newer in this folder than in the
tree, the ISO gets the newer ones. The same tree gives the same ISO, bit by bit.

## Reproducibility

The same sources and scripts give the same files, but the image is **not bit-for-bit reproducible yet**: file times, file system
UUIDs and the random key that signs the kernel modules of one build differ between runs.

The name and the kernel release of the computer that builds do **not** end up in the image, although perl and vim record them when
they are compiled. The build runs in a name space of its own in which the computer is called `privos` (`PRIVOS_BUILD_HOST` in
`lfs/config.env`), perl is configured with a neutral system name, and the last step of `./stage2.sh config`
(`lfs/stage2/98-neutral.sh`) rewrites what a tree that was built earlier still holds. `python3 -I lfs/tools/release.py image IMAGE`
reads a finished image and tells you if the name of the build computer, its kernel release or one of your private words is still in it.

## Tests

Tests live in `lfs/tools/` and need QEMU. They set throwaway passwords and change the disk, so each one works on **its own copy of the
image**. One command runs them all and prints one table (the host tests first, then the VM tests, two at a time; the whole suite takes
about an hour):

```bash
cd lfs && python3 -I tools/testall.py privos-new.img ~/privos-test-results        # --host-only, --vm-only, --only NAME,NAME, --skip NAME, --list
```

Run a single test by hand on a disposable copy (`cp --reflink=always`):

| Test | What it checks |
|---|---|
| `testall.py` | runs all of the tests below (a list of them: `--list`) |
| `tornettest.py` | **not** part of `testall.py`, because it needs the real internet and your line: a VM on the real Tor network (Zen, an onion site, cable out and in, wrong clocks), and every packet that left the VM is checked against Tor's own lists of relays |
| `boottest.py` | the image boots by BIOS and UEFI from virtio, NVMe, SATA and USB disks; safe mode; the root file system grows |
| `isotest.py`, `isocheck.py` | the ISO: every way to start from it (DVD, stick, a stick to which only its files were copied; BIOS and UEFI), its menu, the check of the medium, a damaged medium, a missing one, too little memory, the desktop, and that nothing is ever written to it. `isocheck.py` reads the file without starting it and compares every file of PrivOS on it with the tree or with the update file of the release. `starttest.py` and `installtest.py` take the ISO in place of the image, too |
| `installtest.py` | the installer, scenario by scenario: wipe, use free space next to a (fake) Windows and a fake systemd-boot, manual partitions, encrypted root, refused plans; the protective MBR afterwards; where the UEFI boot entry ends up in the boot order |
| `installuitest.py` | the graphical installer driven by key presses; it compares the screens pixel by pixel with what `branding/ui` draws now, so the image has to be built from the current tree |
| `starttest.py`, `uipreview.py` | the start screen (pixel by pixel against renders made on the host), the Private session |
| `placestest.py` | on the host: where the screens stand when some are unplugged, asleep, switched off or arranged by hand (`branding/shell/places.js` against a small model of Hyprland) |
| `uianimtest.py` | on the host: the movements of the start screen (logo fade, cards coming in, highlight glide), and that they switch off on a slow screen |
| `gpudrvtest.py`, `fbdepthtest.py` | the graphics safety net: no GPU driver, a start with the monitor switched off, 16/24-bit framebuffers |
| `hwinfotest.py`, `flashtest.py` | the hardware report and the USB flasher (also: an image from before 0.1.0-rc2 gets the boot flag of its protective MBR cleared after the read-back check) |
| `installunittest.py`, `pmbrcheck.py` | on the host: parts of the installer (which other systems end up in the boot menu, the boot flag of the protective MBR) and the check that reads an image like the strictest UEFI firmware does (`boottest.py pmbr` runs it on the image) |
| `audiotest.py` | sound: devices, server, volume keys, USB plug sounds, notifications, lock sounds, microphone, window animations, power menu; the sounds that really played are recognised in the recording of QEMU |
| `browsertest.py` | Zen: window and sandbox, every locked setting read back from the running browser, DNS and TCP only at Tor's doors (Tor replaced by a recording stand-in, with controls), its look (and that a website cannot see it), sound, software rendering, the Private session (nothing of it on the disk image) |
| `zenuptest.py` | the browser updates itself: `--host` hostile archives, half downloads, every state of the disk, and a trial of the real Zen that is good, damaged or without its settings; in a VM the whole way from the daily look to the next start and back again (a stand-in plays GitHub; the VM has no network card) |
| `wifitest.py` | Wi-Fi without a radio (two virtual Wi-Fi cards that hear each other): scan, connect, wrong password, saved networks; every firmware file that a driver of the image asks for and that linux-firmware has is there |
| `clocktest.py` | setting the time, the time zone, the hardware clock in local time, a reboot with it |
| `pkgtest.py` | the package manager `privos-pkg`: on the host (no VM) hostile packages, power cuts at every step, the helper protocol, repositories, the command line, the German texts; with an image and a folder: the real helper under systemd as `user` and `guest`, the brake, a real power cut |
| `suspendtest.py` | sleep and wake up, the lock screen before sleep, lid and idle |
| `screenstest.py` | several monitors: four virtual ones (a test module, `screensmod.py`, built from the kernel's own source tree and never part of an image) that come and go while the desktop runs and while it is locked; another monitor on the same socket; monitors at a second graphics card |
| `settingstest.py`, `shelltest.py`, `gwtest.py` | the Settings window, the shell, the Gateway |
| `appnettest.py` | Tor, the VPN or nothing, app by app: `--host` the rules, the list and the root helper; in a VM what really leaves the network card, and the net watcher |
| `flatpaktest.py`, `appstest.py`, `portaltest.py` | Flatpak with a repository that is built inside the VM (install, update, damaged and unsigned updates, the daily updates, the sandbox); the helper of the Apps window; an app in its sandbox gets a file, opens a link, shows a notification, and does not reach programs outside (the terminal, the session bus) |
| `opentest.py`, `filestest.py` | files open in the right program and leave no trace; the helper of *Files* and the vault |
| `keeptest.py` | passwords, 2FA codes and notes in the vault (`--host`: against the numbers of the standards); in a VM a login is typed into a real window and a QR code read from the screen |
| `extrastest.py` | the app lock, screenshots and their editor, music, the night light, with real keys and a real mouse |
| `sharetest.py` | photos from the phone and files over Tor: `--host` with a real browser as the phone and with visitors who mean harm; in a VM the windows, the hole in the firewall and the box around the servers |
| `spooftest.py` | the Hardware Spoof: `--host` the list of parts and the root side; in a VM what `/proc`, `/sys`, the processor itself and the drivers say with it, and that a wrong setting stops nothing |
| `casttest.py` | sharing the screen: an app in a sandbox asks for it as Discord does; every picture it gets is compared with the real screen, the notifications and the open vault must be black, the sound is listened to. With `--card` on a pretend graphics card, where the app takes the pictures out of the memory of the card |
| `secureboottest.py` | Secure Boot: without arguments the keys, signatures and power cuts against a made-up UEFI; in a VM whose UEFI enforces it, everything that must not start is tried: changed files, another loader, the kernel without its loader, somebody else's disk, the command line, other keys; an update, and the way back |
| `chiptest.py` | the chip of the computer (TPM 2.0) as a key of the disk, with a chip made of software (needs `swtpm`): without arguments the program that talks to it, also with somebody on the wires; in a VM another computer, another chip, too many wrong passphrases, Secure Boot switched on and off, an update |
| `keysticktest.py` | the key stick: `--host` what is written on a stick and what is left alone; in a VM starts with the stick, without it, with the code, with the passphrase, a second stick, a lost one, pulling it out |
| `gfxdrawtest.py` | the graphics drivers: `--host` every decision about who draws; in a VM with a made-up card (`screensmod.py`) a driver that works, crashes, hangs, draws wrongly, and a desktop that dies |
| `memtest.py` | a program eats all the memory, in several ways: it is ended, nothing else is, and the computer answers all the time; a big program that fits is left alone |
| `hardentest.py` | kernel modules without a signature or with a changed byte are refused; eighteen usual ways to more rights, tried as a normal user; nobody can listen to the keyboard at its device file, but a game controller works; every service is killed once and has to come back |
| `boxtest.py` | `privos-box`: about ninety single actions in real boxes, broken and random profiles, and the same matrix on the kernel of the image |
| `updatetest.py` | `privos-update install`: every kind of changed setting, the power cut after every step, an update in a VM, a new version that does not start, the way back |
| `updatenettest.py` | `privos-update check` and `get`, Settings > Updates: signatures, damaged and old descriptions, a download over a connection that breaks; in a VM the whole way from *Look now* to the restart into the new version (a stand-in plays the project's page; the VM has no network card) |
| `vpntest.py` | the VPN in front of Tor: the firewall rules in every state, what leaves the network card (only WireGuard), what happens when the server is silent, the tunnel is deleted or the settings are damaged; rows of 2, 3, 5 and 16 real WireGuard servers, each in a network of its own (what does each one see, one in the middle dies, the computer starts again), DAITA against a server made of GotaTun (the size of every packet on the wire); signing in at a stand-in for Mullvad, over HTTPS and with the certificates of the system; Settings > VPN |
| `shellpreview.py` | renders the shell on the host with fake data; `--scenario compile` runs every QML file through the real engine |
| `sitecheck.py` | on the host: builds the website (`site/`) with and without a release and checks links, pictures, checksums, English and German in step, contrast (`site/README.md`) |
| `neutraltest.py`, `imagescantest.py` | on the host, no VM, with invented names: the build computer's name and kernel release leave the finished tree (`lfs/stage2/neutral.py`), and the image scan (`release.py image`) finds words planted in small made-up images, also inside compressed files |
| `i18ncheck.py` | every text of the shell has a German translation |
| `gen-licenses.py --check` | every source archive is in the licence table |

## Making a release

`lfs/tools/release.py` knows which files belong into the repository and the release, and looks for what must not be published.

```bash
python3 -I lfs/tools/release.py check                 # scrub the files that would be published
python3 -I lfs/tools/release.py export ~/privos-src   # copy exactly those files into a NEW folder (and scrub the copy)
python3 -I lfs/tools/release.py image lfs/privos-new.img   # read a finished image: your private words, the build computer's kernel release
python3 -I lfs/tools/release.py dist lfs/privos-new.img 0.1.0   # dist/: image (.img.zst), ISO (when lfs/privos-new.iso is there), build tree, source archives, SHA256SUMS
```

**Updates.** An installed PrivOS can download a new release by itself when somebody asks it to (*Settings > Updates*, [UPDATE.md](UPDATE.md)). For
that the image has to know where the releases are, and whose signature counts. Do this once, before you build the first image that you publish:

```bash
python3 -I lfs/tools/release.py key https://github.com/OWNER/REPOSITORY/releases
```

It asks for a passphrase and makes the **release key** (`~/.config/privos-release/release.key`; it stays on your computer), and it writes the public half and the
address to `lfs/branding/update/`, from where they get into every image and into the repository. Keep a copy of the key file somewhere safe: without it no installed
PrivOS accepts another update from you. Then build the image together with its update file, and let `dist` sign the description:

```bash
cd lfs && IMG=privos-new.img UPDATE=privos-new.update STAGE=stage ./mkimage.sh 5G && ./mkiso.sh privos-new.iso
python3 -I tools/release.py dist privos-new.img 0.1.0 --notes notes.txt     # one line for each thing that is new; asks for the passphrase
```

`dist/` has three more files then: `privos-0.1.0-x86_64.update`, `UPDATE` and `UPDATE.sig`. Without a key, `dist` leaves them out and says so. With a key it refuses an image
that was built before the key was made: whoever installs such an image could never get an update.

The files that are published are an allowlist (the scripts, recipes, `lfs/branding/`, `lfs/stage2/`, `lfs/stage3/`, `lfs/tools/`, the
documentation and the artwork); logs, test pictures, images, the build trees and the LFS book never are. `check` looks for the account
name, home folder, host name and git identity of whoever runs it, for every line of `~/.config/privos-release/private.txt` (a list of
your own: names, addresses, hardware you do not want to show), for other `/home/NAME` paths, e-mail addresses and private keys, and for
files that are suspiciously large. `image` looks for the same private words and for the kernel release of the build computer in every byte
of a finished image, and in what is compressed inside it (the files of the root file system, the initramfs, the kernel's payload); it
prints where something was found, never the word, and says what it could not look into. `dist` runs `check` and `image` first and makes
no release from a tree or an image that has findings. **Nothing is uploaded**, and only `UPDATE` is signed: sign `dist/SHA256SUMS` yourself
(`gpg --detach-sign --armor dist/SHA256SUMS`) before you publish it, and publish the source archives with the image: the licences of
the programs in it ask for that (see `docs/THIRD-PARTY.md`).

## Layout of the repository

| Path | Contents |
|---|---|
| `assets/` | logo and generated artwork (`logo/privos-original.png` is never modified) |
| `docs/` | this documentation |
| `site/` | the website: a static generator, texts, pictures; `python3 -I site/build.py` (`site/README.md`) |
| `.github/` | for GitHub: the workflow that builds and publishes the website, and the forms for issues (`site/README.md`) |
| `lfs/recipes/`, `lfs/stage3/` | package recipes (base system; Tor, graphics, Qt, tools, audio, Wi-Fi, encryption) |
| `lfs/stage2/` | kernel configuration and the PrivOS configuration scripts |
| `lfs/branding/` | everything that is installed into the system: shell (`shell/`), start screen and installer screens (`ui/`), installer (`install/`), services (`gateway/`, `private/`, `wifi/`, `clock/`), session, sounds, translations, command line tools |
| `lfs/tools/` | image helpers, hardware tools, the release helper and the test drivers |
