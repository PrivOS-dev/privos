# Security policy

PrivOS is a one-person project. It has **not had an independent security review**. Read "What it protects, and what it does not" before
you trust it with anything that matters.

## Reporting a problem

Please report a security problem **privately**, not in a public issue, so that it can be fixed before it is known to everybody.

Contact: use the private vulnerability reporting of GitHub. On the page of the project open the **Security** tab and choose **Report a
vulnerability**. Only you and the maintainer can see what you write there.

If that button is not there, open a public issue that says only that you have a security report ("security contact, please") and gives no
details; the maintainer will answer with a private way to talk.

Please include the version (`cat /etc/os-release`), what you did, what happened and what you expected. A report from `privos-hwinfo`
helps when the problem depends on the hardware (it contains no names or serial numbers). Answers can take a few days.

Give the project a reasonable time to fix a problem before you publish it. Say so if you want to be named in the fix.

## Supported versions

Only the newest release. A fix comes as a new version, which you download and install in *Settings > Updates* (see [UPDATE.md](UPDATE.md)). It is
accepted only with the **signature** of the release key whose public half is in the PrivOS you have; an image that you install from scratch is
not covered by that, so where you get the first one from is up to you. PrivOS never looks for a new PrivOS by itself: look now and then.

**The browser and the apps from *PrivOS Apps* are different: they update themselves**, once a day, through Tor, unless you switch it off (*New versions come by
themselves*, below).

**Fixed after the image of 26 December 2026:** systemd was built without libseccomp, as in the LFS book. It ignored these lines of a service
without a word: `SystemCallFilter`, `RestrictAddressFamilies`, `RestrictNamespaces`, `MemoryDenyWriteExecute`, `LockPersonality` and a few more.
So Tor and the small program behind the Tor display ran without the system call filter that their units ask for (their other limits, such as the
user, the capabilities and the read-only system, did work). Images built since then have the filter; `tools/opentest.py` checks it in the
running system.

## What it protects, and what it does not

PrivOS tries to make this true:

- All traffic of the desktop leaves the computer through Tor. Until the firewall rules are loaded, nothing leaves at all. IPv6 is off.
- An app goes around Tor only when you set it so (*Settings > Apps*, root's password), and only that app, and then through the VPN you have set up. There is
  no way out with your own address: without a VPN such an app has no internet.
- The kernel is hardened (`lockdown=integrity`, Yama, Landlock, only signed modules, no `/dev/mem`, kexec, io_uring, userfaultfd or
  debugfs). There is no polkit and no sudo; the programs that need root are small helpers with a narrow job.
- **User namespaces are on** (`CONFIG_USER_NS=y`), because the sandboxes of the browser (Zen) and of Flatpak apps (bubblewrap has no setuid mode
  any more) need them. That is a larger attack surface for code that runs as a user: inside its own namespaces it can reach netfilter,
  mounts, overlayfs and FUSE. Flatpak apps and the browser's content processes cannot make further namespaces themselves.
  `sysctl user.max_user_namespaces=0` switches them off at run time; then neither sandbox starts.
- `privos-box` can start a program so that the kernel (Landlock) lets it reach only what a profile allows: a viewer, a browser or a
  chat app that is exploited then cannot read `~/.ssh` or talk to the root helper sockets. It restricts the program and what it
  starts, nothing else, and only for programs started through it or through a launcher entry that was set up for it (`docs/BOX.md`).
- The *Private* session keeps its home directory, `/tmp` and `/var/tmp` in RAM and erases them when you leave it.
- The disk can be encrypted (LUKS2) by the installer: with a passphrase, with a USB stick as the key, or with both ([INSTALL.md](INSTALL.md)).

What it does **not** do:

- A program in a `privos-box` is **not** in a virtual machine: it is still the same user on the same desktop and the same kernel. The
  box does not stop UDP, changes to the metadata of files it cannot open (`chmod`), code that already runs, or what the compositor
  offers every window (`docs/BOX.md`, "What stays open").
- It is not a replacement for a system built for people at high risk. Tor itself does not hide you from an adversary who can watch both
  ends of a connection.
- The browser is Zen (built on Firefox), **not the Tor Browser** (see *The web browser*): its traffic goes through Tor, but it does not make you look
  like other Tor users, and it does not put each site on a circuit of its own. A program that you run can identify you by what it
  sends (a name, an account, a fingerprint) whatever network it uses.
- **Secure Boot is not supported**: the boot loader is not signed. Whoever can touch the computer can change what it starts; with disk
  encryption the data stay unreadable, but the boot files are not protected against that ("evil maid").
- The screen lock asks for your account password but is no protection against someone with physical access to a computer that is
  switched on, or against attacks on the hardware, the firmware or the processor.
- The source archives that go into a build are checked against checksums, but their GPG signatures are **not** verified yet (the
  browser, Zen, publishes no signature at all: it is checked only against the checksum that GitHub shows for the file), and the image is not
  bit-for-bit reproducible yet (see `docs/BUILDING.md`).
- Firmware and processor microcode are binary files from their makers (`docs/THIRD-PARTY.md`); PrivOS cannot vouch for them.

## Packages (privos-pkg)

Installing software as the desktop user goes through a root helper on a systemd socket (`/run/privos/pkg.sock`, group `pkgctl`). It
checks who is on the other end (root or `user`), asks for **root's password** with the brake of the Gateway switch (2 seconds per
wrong guess, five wrong guesses lock it for a minute), and only copies files of a package whose Ed25519 signature was made by a key
in `/etc/privos/pkg/trusted` and whose files match the signed list byte for byte (the data is hashed before any decompressor sees
it). No setuid program is added. Packages go to `/opt/NAME`, never over a file of the base system, contain no install scripts, and
refuse setuid bits, device nodes, links that leave the package and paths outside the allowed places. PrivOS ships no signing key.
The helper itself runs in a systemd sandbox: a network namespace with nothing but loopback, the rest of the system read-only
(it can write only to `/opt`, `/usr/local` and its own state), no view of `/home`, no new privileges. A VM test looks at the
live helper from outside to confirm this; the `guest` account of the Private session cannot even connect.

What this trusts: every key you add, completely (any trusted key may sign any package), and whoever has root's password. What it
does not protect: a signed package is not harmless (its programs run with your rights, without a sandbox), there is no revocation
beyond removing the key, a repository list is protected against rollback only for lists you have seen, and several packages in
one command are installed one after the other, not as one transaction. [PACKAGES.md](PACKAGES.md) has the details.

## The VPN in front of Tor

It is off until the owner sets one up ([VPN.md](VPN.md) says what it is good for). The tunnels are the kernel's WireGuard, set up by systemd-networkd
(with DAITA the first one is not, see below).
A root helper on a socket (`/run/privos/vpn.sock`, group `gatewayctl`) writes the settings to `/etc/privos/vpn.conf` (root only) and asks for
**root's password** with the brake of the Gateway switch before every change. It runs with a read-only system (only `/etc/privos` and `/run`
can be written) and never speaks to the network; the talk with Mullvad is done by the desktop user's program, through Tor.

While the VPN is on, the firewall has no rule any more that lets Tor out through a network card. What may leave there: packets with the mark
of the tunnel to the one address and port of the (first) server (only root can set a mark), and DHCP. These rules come from the settings and not from
the state of the tunnel, so a server that is silent, a tunnel that is gone and a daemon that crashed all mean: nothing gets out. Damaged
settings mean the same. `lfs/tools/vpntest.py` looks at the wire in all these cases, and during a start of the computer.

**Several servers in a row** are tunnels inside of tunnels, two servers in each. Mullvad's own app has two servers at most; longer rows are an idea of this
project, made of nothing but WireGuard. The packets of every tunnel carry a mark of their own, and the firewall lets each kind only into the tunnel before it,
to the one address and port that belongs there: when one in the middle dies, none is left out. The test runs 18 servers with a network each and looks at what
they see: only their neighbours. All tunnels use the same key of this computer, as Mullvad knows it. All servers belong to one company or are rented by it:
the company can put together what they see, however many they are.

**DAITA** needs a WireGuard that pads every packet and sends dummies, which the kernel's cannot. The first tunnel is made by GotaTun then, a program of Mullvad's
in Rust, outside of the kernel. It runs as the user `privos-vpn` in a systemd sandbox: no capabilities, a read-only system, no home folders, no devices but the
one tunnel, which root has made for it. The firewall lets this user out only to the address and port of the first server, and inside of the tunnel only to the
one service that has to be asked for DAITA (`10.64.0.1`, port 1337). This service, and so the server, tells the program when to send dummies; what it answers is
checked for its form and size. If the program ends, or the server gives no DAITA, nothing gets out. GotaTun is much younger than the kernel's
WireGuard: DAITA is off until you switch it on.

What this trusts: the VPN company learns your address, that you use Tor, and when. Of an app that you set to the VPN it learns the servers too. The
size and the timing of the packets may still tell an observer on your line that there is Tor inside. The key of the tunnel lies on the disk
like any other secret of root's: encrypt the disk if somebody else may get hold of it.

## Apps that use the VPN instead of Tor

The desktop starts every app through `privos-run`. It asks a root helper (`/run/privos/apps.sock`, group `gatewayctl`) for a control group of its own, and the
firewall decides by the group of a socket: Tor, the VPN, or nothing. A process of the user cannot leave the group or enter another one. *VPN* needs **root's
password** once per app, with the same brake; the way back, and *No internet*, need none. What the firewall lets such an app do is to use the tunnel, never a
network card.

What keeps another program from saying that it is this app: only the real `privos-run` is let in (the helper looks at the process, not at a name), the
command has to be `flatpak run ID` or the program that was noted when root's password was typed (it and every folder above it belong to root, and in
front of it stands nothing but what the entry that root installed has there), and the environment is emptied of everything that loads other code into a program.

What does **not**: an app from Flathub lies in the user's own folder, and so do the settings and add-ons of every app. Whoever can run programs as you can
change them there and then use the VPN. That program would get the address of the VPN, not yours. And whoever is in the app itself (a hole in a chat
program, for example) has its way out, of course.

## The clock

PrivOS never uses NTP: it would leave the machine outside Tor. Where Tor runs on the computer, the clock sets itself through Tor
(`lfs/branding/clock/DESIGN.md` has the design): the signed Tor consensus is a lower bound for the time, a throw-away Tor with an
earlier clock finds the time when the clock is far ahead, and every one to three hours a few onion services of independent
organisations are asked for the exact second. The clock never goes before the build date of the image or the last time a consensus
vouched for.

What this trusts: the image's build date, the Tor directory authorities (as Tor does anyway), and, for the exact second, the
operators of at least two onion services of different organisations *together*. What a wrong or malicious time source can do is
bounded: it needs two of the three pools to agree to 15 seconds, the time it sets must lie inside the window the newest consensus
allows (roughly up to 11 hours after it), never before the floor, and a clock that has been checked moves at most 10 minutes at once
unless two checks agree. Someone who controls **all** of the traffic of the machine can replay an old signed consensus and make the
clock go back, but not before the floor, and cannot forge an onion service. Someone with root sets the clock anyway.

What it does **not** do:

- The starter list of time sources ran against the live Tor network on one day only (26 December 2026: 28 of 29 answered). Nobody
  watches whether they stay online or keep a good clock; the numbers about what Tor tolerates come from reading its source. Replace the
  list with `/etc/privos/timesync-sources.conf` if you want other sources.
- A few onion-service requests every one to three hours are a **pattern** that the first relay of your Tor connection (or anyone
  watching it) can see, though not their content. `privos-clock auto off` stops it; behind a Tor gateway it is off anyway.
- The result is right to a few seconds, not to milliseconds, and to about an hour when only the consensus could be used.
- A clock more than about a year behind, or bridges that need a good clock to connect (obfs4), still need the clock set by hand.

## The web browser (Zen)

PrivOS ships **Zen Browser**, the Zen project's own prebuilt Linux build (version and licence: `docs/THIRD-PARTY.md`). Zen is a Firefox-based
browser: the engine under it is Firefox's (Gecko 162 in version 1.28b), the interface is Zen's own (tabs in a side bar, spaces, "Mods"). It
is **not the Tor Browser** and it is not hardened the way the Tor Browser is. This is what was set up, how `lfs/tools/browsertest.py`
checks it (in a VM in which Tor is replaced by a stand-in that records what arrives), and what it does not do.

- **Network.** In the Desktop and Private sessions Zen has no proxy setting (locked to *none*). The firewall redirects its TCP
  connections to Tor's transparent port and its DNS queries to Tor's DNS port and drops everything else (UDP including QUIC and STUN,
  IPv6). HTTP/3, WebRTC and DNS-over-HTTPS are off, and `http://` addresses are upgraded to HTTPS first (HTTPS-Only mode). In the test
  every name and every connection of Zen ended at the stand-in's two doors and came from the desktop user, nobody else; nothing
  showed up on a second network link that the test added; the firewall's drop counter did not move, so Zen does not even try to go
  around Tor. Both measurements were shown to work (a packet of Tor's own user gets out and is seen; the same from the desktop user is
  stopped and counted). `lfs/tools/tornettest.py` is the counterpart on the real Tor network (26 December 2026, in a VM):
  check.torproject.org told both Zen and a plain program that they came through Tor, and every connection that left the VM went to a
  relay from Tor's own lists; besides that there was only DHCP and ARP.
- **Onion sites.** By itself Zen refuses every `.onion` name, because a normal name server would learn it. Here Tor looks up the names,
  so `/usr/bin/zen` lets the browser open them (`network.dns.blockDotOnion`), but only after it has seen that the one name server in
  `/etc/resolv.conf` is the local one, and that the browser goes through Tor. When you set the browser to the VPN, the name server of the VPN is
  asked, and the refusal stays (the choice of the script is tested, the refusal is Zen's own default); a browser that was running at that
  moment keeps what it had until it is started again. A site that you reach from an onion site does not get its address as the referrer. Onion sites are not
  forced to HTTPS: Tor encrypts the way to them.
- **All sites share the circuits.** The firewall cannot tell one tab from another. The Tor Browser puts each site on a circuit of its
  own; here, sites that you open at about the same time can leave through the same exit relay, and a relay that watches can link them.
- **Fingerprint.** `privacy.resistFingerprinting` and letterboxing are on by default (and can be switched off in `about:config`): time
  zone UTC, language en-US, a page area rounded to a fixed step (the margins around a page), a generic user agent (`Linux x86_64`, no minor
  version; it says *Firefox/162.0*, not Zen: that is the engine's own mode), coarse timers, no WebRTC. This does **not** make you look
  like a Tor Browser user: the build and the version are Zen's, not the Tor Browser's; the number of processor cores is still visible
  (it was 4 in the test VM); and what RFP does not cover (fonts, graphics stack, audio hardware) shows through. Few people use exactly
  this setup, so you are easier to tell apart than in the Tor Browser's crowd. A login identifies you whatever the browser hides.
- **Settings that cannot be changed from inside Zen:** telemetry, studies and experiments, crash reports, update checks (browser,
  system add-ons and media plug-ins), Safe Browsing look-ups, captive-portal and connectivity checks, location and the region look-up,
  add-on metadata look-ups, DNS-over-HTTPS, search suggestions and sponsored content, the AI features (chat, link previews, smart tab
  groups, translation), Firefox accounts and sync, WebRTC, push messages, the proxy, HTTPS-Only mode, DRM (Widevine), and Zen's own
  first-start pages, welcome wizard and "what's new" notices. The test reads 71 settings back from the running Zen and compares them
  with `policies.json` and `privos.cfg`; it also checks that every policy was accepted (the engine drops a policy with a wrong value,
  or one that does not exist, without a message).
- **What Zen contacts on its own.** In a fresh profile that nobody touched, over four minutes, the stand-in saw one name besides the
  address the test typed: `firefox.settings.services.mozilla.com`, Mozilla's *Remote Settings* (blocklists, certificate data, search
  engine definitions). It is asked through Tor like everything else, and is kept on purpose: switching it off would also switch off the
  certificate-revocation data and the blocklist. A real, longer session may show more (for example the host that holds the files of
  Remote Settings, or a certificate authority when a certificate needs an answer). The first test run of Zen found one more name,
  `zen-browser.app`: on a new profile Zen opens a privacy-policy page of its own, a second first-run page that the policy for the
  first-run page does not cover. It is blanked and locked now, and the test would find it again.
- **Zen's own extras** fetch things only once you use them (none is active in a fresh profile; each goes through the firewall and
  Tor; this was read from the code of the build, the test shows only that a fresh profile calls none of them): *Mods* (the store is a
  page on `zen-browser.app` that installs style sheets into the browser's own interface, and the description of a mod comes from
  `zen-browser.github.io`; **there is no automatic update of mods**, the check runs only when the store page asks for it), *Live Folders*
  (RSS and GitHub: once you make one, Zen fetches it again and again), the *integrations* (Gmail, Google Calendar, Notion, Figma: only
  for pinned tabs of those sites, and only after you agree), *Share* (`share.zen-browser.app`) and *Boosts* (they can run your own
  JavaScript in pages). None of them is switched off: they are features that you have to set up, and a mod from the store can change
  how the browser looks and what it shows, like a theme.
- **Sandbox** (measured in the running browser): every page (tab), media (rdd) and utility process has a seccomp filter, no new
  privileges, no capabilities and an empty root directory; page processes are in their own user, network and IPC namespaces. The main
  process and Zen's fork server are not sandboxed, as in every Firefox. **This version of the engine has no separate network (socket)
  process:** the network code (HTTP, TLS, name look-ups) runs in the main process, which has no seccomp filter. The Firefox ESR that
  PrivOS used before Zen had a socket process with a filter of its own, so that is a step back that comes with the engine; the
  firewall's rules do not depend on it. The sandbox needs user namespaces (`CONFIG_USER_NS=y`, see above for what that costs).
- **Updates and where it comes from.** Zen publishes a new release about once a week (its release list on GitHub shows 30 releases between
  9 July and 23 December 2026, a median of 6 days apart, the longest gap 11 days), and a browser that is a few weeks old is likely to
  have known holes. Zen's own updater is removed; **PrivOS looks once a day**, through Tor, and uses a new version from the next start of the browser on
  (next section). In a *Private* session nothing is looked for: it uses the version that the computer has. The browser is the Zen project's prebuilt binary,
  **not compiled here, and not signed**: Zen publishes no signature and no build attestation for its releases. The file is compared
  with the SHA-256 that GitHub shows for it, for the one in the image (that value is pinned in the build) and for every later one. That shows the
  file is the one GitHub holds for the release, **not who built it or from which source** (the source stamp in its `application.ini` names a commit of the Zen
  repository; it was not rebuilt). The GTK and X11 libraries around it were checked by checksum only, PulseAudio against the checksum
  file on the same server, and the signature file of libsndfile is stored but was not checked (its key was not fetched). The settings
  that PrivOS adds (`policies.json`, `privos.cfg`) are the only changes to its files.
- **Its look.** The colours and the frames of the desktop come from style sheets in `/usr/share/privos/zen`, which only root can change.
  The start script puts two files of one line each into the `chrome` folder of a profile, and they load them; for that, Zen reads such
  files at all (`toolkit.legacyUserProfileCustomizations.stylesheets`, off in Firefox). So a program that can write into the profile can
  also change how the browser looks - it could change its settings, passwords and add-ons just as well. The rules apply to the browser's
  own windows and pages only, not to websites and not to the empty frames that websites fill themselves. The test measures a page, an
  empty frame and a `srcdoc` frame (178,000 values: every computed style and the place of each element, the media queries, the window's
  size), then switches the look off and measures again: no difference, and a value that the test changes on purpose is found. The window
  is see-through where it is empty: the compositor draws the blurred picture of the desktop there; it is not handed to the browser, and a
  website cannot see it. For opening and saving a file the browser asks the desktop, as an app from Flathub does, and PrivOS shows its own
  window ([FLATPAK.md](FLATPAK.md), "Files, links and questions"). In the Private session, which has no such service, GTK draws these dialogs, with
  a theme and icons of PrivOS (`/usr/share/themes/PrivOS` and `/usr/share/icons/PrivOS`, only root can change them). Ticked boxes and sliders in
  websites take their colour from GTK's theme, so this one keeps the usual blue: a page with form fields measures and looks the same as
  with GTK's own theme, and all system colours and fonts a website can ask for are the same.
- **Its file dialogs keep no list.** PrivOS's own window writes nothing down. GTK normally writes every file that is saved or chosen in its dialog into
  `~/.local/share/recently-used.xbel`, with the time, and clearing the history in the browser does not touch that file. PrivOS switches it
  off (`gtk-recent-files-enabled=false` in `/etc/gtk-3.0/settings.ini`), and the start script removes the list that an older PrivOS had
  made. The browser's own list of downloads is a different one: it is part of its history and goes with it.
- **First start.** Zen shows no notice and no page of its own: PrivOS starts with its welcome wizard marked as seen and the
  first-run and "what's new" pages blanked. On a new profile the window shows an empty space and the search field; Zen showed no
  terms-of-use notice (the Firefox ESR before it did).
- **Profile.** In `~/.config/zen/<random>.Default (release)`, with caches in `~/.cache/zen` (the Desktop session; the web cache is
  switched off) or in RAM (the Private session). The test visited a name in both and searched the whole disk image: the name from the
  Desktop session was found, the one from the Private session was not.
- **Boxes.** `privos-box` with the `browser`
  profile does **not work as shipped** with Zen. Measured in a VM: no window appeared within 90 seconds. The cause is in Zen's own
  log (`Sandbox: writing /proc/self/uid_map: EACCES`, caught by the box test) and is the one that was measured with the Firefox ESR
  before: the engine's own sandbox has to write `/proc/self/uid_map` for every page process, and the box refuses that. It works when the box makes `/proc` writable (`--rw /proc`): Zen opened its window within seconds and its page
  processes kept their own seccomp filter and namespaces inside the box (measured). But then the boxed program can write the `/proc`
  files of your other processes (measured by the box tests: the OOM score of another process of yours). Nothing boxes Zen for you;
  whether the price is worth it is your decision (`docs/BOX.md`).
- **Sound, fonts, media.** Sound works: Zen plays through the PulseAudio client library (PrivOS's sound server is PipeWire), and the test
  finds a 440 Hz tone that a page played on the virtual sound card (a control program of another pitch shows that the test can hear).
  Emoji and CJK fonts (Noto) are in the image. There is no ffmpeg: the browser itself reports no H.264 decoder (it reports VP9, AV1, Opus, Vorbis, MP3, FLAC and AAC as playable; reported, not each one tried), and DRM is locked off.
- **Older processors.** Zen started and ran the test pages on an emulated Nehalem processor (2008, SSE4.2, no AVX): see
  `docs/HARDWARE.md`. Older ones were not tried.
- **Not tried:** real graphics hardware. PrivOS has drivers for the common cards and lets them draw when they pass a trial at the start
  ([HARDWARE.md](HARDWARE.md)), but the tests run in a VM, where the processor draws.

## New versions come by themselves (browser and apps)

This is the one thing that PrivOS asks the internet for without being told each time, so it has a switch: *Settings > Updates* ([UPDATE.md](UPDATE.md) has the steps).

- **The browser.** Asking, loading and unpacking are done by a user of their own (`privos-zen`) who has no rights, sees no home folders and has a filter for system calls;
  the firewall sends that user through Tor like everybody else. Root's part (`privos-zenup`) has no network and never opens the archive: it copies the unpacked files to
  `/var/lib/privos-zen`, where nobody else can write, and has the new version started once, again as that user, in an empty profile and without a network. If it runs, and if
  the settings that keep the browser quiet hold in it, it is mounted over `/usr/lib/zen` (read-only) as soon as no browser runs. GitHub is not told which version you have
  or anything about the computer.
- **The apps.** `flatpak update` as the user who is logged in, from the sources that user added, with their signatures. An update that wants more rights than the
  installed version has is held back until you say yes.
- **What this trusts.** Zen's account at GitHub and GitHub itself: they decide what the browser of every PrivOS is a day later, because there is no
  signature that anybody could check. It is the same trust as in the browser of the image, only again every week. If you do not want that, switch it off; then the
  browser changes only with a new PrivOS. The apps trust the key of their source (Flathub's, for example).
- **What it shows.** Some Tor traffic of about the same size at some time of every day, also when you do nothing; to GitHub and to Flathub, a Tor exit that asks.

## Files, links and typing: what crosses a sandbox

- **An app from Flathub asks for a file** ([FLATPAK.md](FLATPAK.md)): the window that answers belongs to the desktop, not to the app, and only what you choose there appears in the
  app's `/run/user/1000/doc`. That folder is served by a program of the desktop without rights (`xdg-document-portal`). Elsewhere such a folder needs `fusermount3`, which runs
  as root for everybody; in PrivOS there is a program of that name without any rights, and a root helper behind it that mounts this one place and nothing else
  (nosuid, nodev). The app keeps what it was given until you take it back.
- **A link** that an app opens goes to the browser, which starts in its own control group: with its own way out and not with the app's.
- **The vault** ([FILES.md](FILES.md)) holds logins, 2FA codes and notes in the same encryption as the files. `Super+P` types a login into the window in front,
  through a virtual keyboard (`privos-type`) and not through the clipboard. PrivOS sees only the *title* of a window, and a website chooses its title: **you** have to look at the
  address. Any program that runs as you, outside a sandbox, could ask an *open* vault for its content, as it could read any other file of yours; a locked vault gives nothing.
- **The app lock** hides windows from somebody who sits down at your computer. It encrypts nothing and stops no program ([DESKTOP.md](DESKTOP.md)).

## Doors that you open: photos from the phone, files over Tor

Normally nothing listens on a network card, and the firewall answers nobody. Two windows change that for as long as they are open ([SHARE.md](SHARE.md)): one lets the
devices of your local network reach one random port (what they send is encrypted with a key that is only in the QR code), the other one makes an onion address for a few
files. The servers behind both run as your user in a `privos-box` that can reach one folder, or these files, and nothing else; the rule in the firewall runs out after a
minute when nobody renews it. The page for the phone comes over plain HTTP: somebody who can *change* what goes through your Wi-Fi could change it. Use it at home.

## Hardware Spoof

*Settings > Hardware Spoof* lets the kernel give programs other names and numbers for the parts of the computer ([HARDWARE-SPOOF.md](HARDWARE-SPOOF.md); off until you switch it on
with root's password). It is a patch of the kernel (`lfs/stage2/kernel-spoof.patch`) that reads its settings once, at the start of the computer, and has no way to be
changed later. It is **not a security boundary**: a program that looks for it finds signs of it, and what a program gets to know about you does not hang on the hardware alone.

## The key stick and the encrypted disk

The key on a stick is 96 random bytes in the gap before its first partition, and the disk has a LUKS2 key slot for it (with a passphrase in addition, if you
chose that). It can be copied like any file by whoever has the stick for a minute. The emergency code is a passphrase of its own, made of 24 random characters (about 110 bits). The
program that asks at the start (`privos-unlock`) is in `/boot`, which is not encrypted and not signed: somebody who has the computer could put another one there, which
writes down what you type ("evil maid"). Settings that change the key slots need root's password **and** something that opens the disk now.
