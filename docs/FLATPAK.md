# Flatpak on PrivOS

PrivOS can run apps from Flatpak repositories (Flathub is the best known one). Each app runs in a sandbox of its own that only
reaches what its permissions allow. This page says what is shipped, what is not, how far you can trust it, and how it fits with Tor.

**Flatpak apps are third-party software.** PrivOS does not build, read or vouch for them. The sandbox limits what an app can reach;
it is not a virtual machine, and it is only as strong as the permissions the app asks for. A signature from a repository says "this
came from that repository", not "this is safe". Nothing here makes an app anonymous: a program that logs in to an account, or sends
your name, still tells the other side who you are, over Tor or not.

## What is in the image

| Part | Version | What it does |
|---|---|---|
| Flatpak | 1.18.6 | installs, updates and starts the apps; **per-user installations only** (`~/.local/share/flatpak`) |
| bubblewrap | 0.13.1 | builds the sandbox (namespaces, bind mounts). **Not setuid**: it needs `CONFIG_USER_NS=y` |
| xdg-dbus-proxy | 0.1.9 | filters the D-Bus traffic of an app: it may only talk to the names its permissions allow |
| OSTree (libostree) | 2026.8 | the content-addressed store and the downloader behind Flatpak; checks the signatures |
| libseccomp, json-glib, GPGME, libxmlb, libfyaml, AppStream (library), libfuse (library) | see `docs/THIRD-PARTY.md` | what the above need |
| `privos-flatpak` | PrivOS | sets Flathub up with a fingerprint check, shows the state, adds other repositories only with a fingerprint |
| xdg-desktop-portal, `privos-portal` | see `docs/THIRD-PARTY.md`; PrivOS | how an app asks for a file, opens a link or shows a notification: see "Files, links and questions" |
| **Apps** window | PrivOS | the graphical manager: `privos-shell apps` (key **Super + A**, or the launcher). See "The Apps window" below |

Not shipped, on purpose:

* **No system installation, no system helper.** The helper needs polkit; PrivOS has none. Root can still use `flatpak --system`.
* **No setuid `fusermount3`.** The usual program of this name runs as root for everybody. Here it has no rights and passes on one request only: the
  place where an app finds the files that were chosen for it (see "Files, links and questions"). A small root helper mounts that place, for the
  desktop user, and nothing else.
* **No camera and no location portal.** An app that asks for one of them is told that it is not there. (Sharing the screen works: see "Sharing the screen" below.)
* **No remote is preinstalled.** Nothing is downloaded and no repository is trusted until you run `privos-flatpak setup`.

## First steps

```
privos-flatpak setup                    # adds Flathub to YOUR installation; no network is used for this step
privos-flatpak status                   # what works, remotes and their keys, what is installed
flatpak --user install flathub org.example.App
flatpak run org.example.App             # or start it from the launcher: its entry is exported there
flatpak info --show-permissions org.example.App
```

Use `--user` (or `privos-flatpak`, or the Apps window). Without it, `flatpak` means the system installation, which a normal user
cannot change here.

The **Private session** (the guest) is refused on purpose: its home folder lives in RAM and is gone at log-out, so installed apps
would eat memory and vanish.

## The Apps window

`privos-shell apps` (key **Super + A**, or "Apps" in the launcher) is the manager for all of this, in the Plume shell like the
Settings. It only ever drives the `flatpak` command of **your own user installation**; nothing in it needs root.

* **Discover:** a search and a grid of categories, both from the list of apps that is stored on this computer (so searching needs no
  connection). There are no "popular" or "recommended" lists: nobody ranks apps for you. The first time, the list is downloaded once
  through Tor (`flatpak update --appstream`; a few minutes, progress under Downloads).
* **An app's page** is where you install from, and the **Install** button waits until it has asked the source what the app needs. It
  shows the download size and the size on disk (including a runtime that has to come with it), the publisher, and **what the app may
  do, in plain words and sorted worst first** (all your files, "start programs outside the sandbox", the network, the microphone ...).
  Each line has a level (low, medium, high, very high). The text under the list says what this is: what the app is *allowed* to do,
  not a statement that it is safe, and that a sandbox is not a separate computer. An app with a **very high** line in its list asks
  once more before it installs ("Install anyway?"); the other levels need one click. `privos-shell apps app ORG.EXAMPLE.App` opens the
  window at the page of one app.
* **"Publisher verified"** is the flag Flathub puts on an app whose publisher proved that it owns the name (a website or a code
  hosting account). It says who published the app. **Nobody looked at the code.** Apps without that flag are shown as "not verified".
* **After installing**, the same page has a switch per permission. A switch can only take away something the app asked for (it writes
  `flatpak override --user`); "Back to what the app asks for" removes your changes. It cannot give an app more than it asked for.
* **Downloads:** one at a time, with percentage and speed, **Pause** and **Resume**, **Cancel**, **Try again**. Pause stops the
  `flatpak` process and Resume starts it again; see the measurement below for how much is not fetched twice.
  Closing the window does **not** stop a download; the helper ends 45 seconds after the window is closed and the last download is done.
* **Updates come by themselves**, once a day, through Tor, while you are logged in (`privos-flatpak auto`; the switch is in *Settings > Updates*,
  see [UPDATE.md](UPDATE.md#the-browser-and-the-apps)). An update that wants to do **more** than the app may do now is not installed: it waits on
  this page, with what it wants, until you press "Update anyway". "Check for updates" asks at once. Every source is asked on its own: one that
  cannot be reached is named in red and does not hide what the others have, and then the page does not say "Everything is up to date".
* **Installed** lists apps, their size on disk, and the runtimes that apps share (with "Remove unused"; a runtime that you installed on
  purpose from the command line is pinned by Flatpak and stays, `flatpak pin --user` lists such pins, which the full VM test ran into). **Sources** shows each source
  with the fingerprint of its key and lets you add another one only with the fingerprint, as `privos-flatpak add-remote` does.
* In a **Private session** the window shows a notice and installing is off (see above).
* A finished or failed download can show a desktop notification (through the notification service of the shell).

How it works, for people who want to check it: the window (`lfs/branding/shell/Apps*.qml`) starts `privos-flatpak backend`, a Python
process that reads one JSON request per line and writes one JSON answer per line, plus events for the downloads
(`lfs/branding/flatpak/privos_flatpak/backend.py`). Every reference, remote name, application id and permission name is checked
against a strict pattern before it reaches a command line, nothing goes through a shell, and every call is `flatpak ... --user`. The
same protocol can be answered by another back end later (`privos-pkg`), so the window can show programs from there too.

## Files, links and questions

An app in a sandbox sees its own folders and nothing else. When it needs something from outside, it asks, and PrivOS answers with a window of its own:

* **A file to open or to save.** The window looks like PrivOS Files. The app gets exactly what you choose there, not the folder around it, and not the
  list of what you have. If *Files* is behind the app lock, the window asks for the PIN first. The files of the vault are not offered here: open the
  vault in *Files* and take the file out if an app must have it.
* **A folder**, when an app asks for one: then it sees everything that is in it.
* **A link** opens in the browser, or in the program that you use for such things. The browser starts as itself, with its own way out (Tor, or the VPN):
  not with the one of the app.
* **A notification** appears like any other, with the name of the app; a click on it takes you there. The text is shown as text.
* The app learns that the desktop is dark, its accent colour, and whether you want few animations.

An app **keeps** what you give it this way: it can open a chosen file again later. `flatpak document-list ORG.EXAMPLE.App` shows these files, and
`flatpak document-unexport FILE` takes one back. There are no windows of this kind in the *Private* session, because no app can be installed there.

## Sharing the screen

An app from Flathub can show your screen, or one window, to others: Discord, a browser, OBS.

* The app has a button for it. PrivOS then asks **what** you want to share: a screen or a window, with a small picture of each. Nothing is chosen in advance, and
  `Esc` shares nothing.
* As long as it goes on, the bar has a **red sign** with the name of the app. A click on it shows who sees what, and *Stop sharing* ends it at once. So does
  `privos-shell casting stop` in a terminal, and closing the window that is shared. While the screen is locked no picture goes out.
* **What the others do not see:** notifications (black boxes), the open vault, questions of PrivOS. If you share one window, they see only that window, also when others lie over it.
* **Only the app you chose gets the pictures.** Some apps (Discord, OBS) have a connection of their own to PipeWire, the system that carries sound and pictures: for them
  the pictures of a screen that is shared with another app do not exist there, also when they know the number of the source or lie in wait for it.
* **Sound:** in Discord there is a switch for the sound next to the choice. The app records what the computer plays; it can do that because it may use the sound.
* **Discord** needs the VPN for calls and for sharing (*Settings > Apps*): voice and video go over UDP, and Tor has no UDP.
* **The browser of PrivOS (Zen) cannot share the screen or make video calls:** WebRTC is switched off there, because it can give away addresses. Take another browser from
  Flathub for that, one that uses the VPN.
* The picture moves only when something on the screen moves.

`lfs/tools/casttest.py` tries it in a VM: with a program that asks as Discord does, it looks at every picture that arrives, and listens to the sound.

`lfs/tools/portaltest.py` drives the other questions in a VM with real keys and a real mouse, and with an app that tries to see more than it was given.

## The launcher and icons

An installed app puts a launcher entry and its icons into your own installation (`~/.local/share/flatpak/exports/share`), and the
launcher of the Plume shell finds them through `XDG_DATA_DIRS`, which the session sets up. For an app that you install **while the
shell is running** to show up with its icon at once, two things were needed. Both were found by measuring in the test VM with the real
window (without them, a new app did not appear at all, or appeared with the "icon missing" pattern until the next login):

* The shell can only watch a folder that exists when it starts. The session script therefore makes the two export folders, empty,
  at every login (not in the Private session, where nothing can be installed).
* Flatpak's own icon trigger writes an icon cache with `gtk-update-icon-cache`, and that tool skips its work when the folder looks
  older than the cache; a program that has read such a cache never sees icons that are added later. PrivOS replaces that one file
  (`/usr/share/flatpak/triggers/gtk-icon-cache.trigger`, from `lfs/branding/flatpak/`) with a version that makes **no cache**: every
  program looks into the small folder itself, which is a little slower on the first lookup and never out of date.

* The Apps window itself never asks the icon theme of the desktop for an app's icon: it shows the icon file from the app's catalog, or
  else the file Flatpak exported for it (the helper looks for it). The theme is asked once per icon name, and in the long test tour (three
  apps installed through the window) the launcher showed the "icon missing" pattern for the third app in **three runs out of three**, with
  the shell's own log saying it could not load that one icon. With the window changed to show files the same tour showed all three
  icons, also when the launcher was opened right after the install and again after an update. The log suggests that an earlier "not
  found" for that name was remembered; that was not proven. Plain installs from the command line never showed the problem.
* The icon cache of the **system** theme is not made at all any more (`96-flatpak.sh` removes the one `93-browser.sh` made): it is made
  before the Apps and Files icons are installed, and the toolkit believes a cache that looks valid. On the test image built from an
  existing root the "Files" entry showed the "icon missing" pattern for that reason (the cache there did list the Apps icon). A build from
  scratch was not tried; there the Apps icon may have been missing as well.

This was measured with the PrivOS shell only (the test app's icon is a plain grey square).

## The Flathub key

`privos-flatpak setup` adds Flathub from `/usr/share/privos/flatpak/flathub.flatpakrepo`. That file carries Flathub's signing key;
`/usr/share/privos/flatpak/flathub.fpr` holds the fingerprint the key must have, and `setup` refuses anything else:

```
6E5C05D979C76DAF93C081354184DD4D907A7CAE     Flathub Repo Signing Key
RSA 4096, created 2017-06-16, valid until 2027-06-14
```

* **How PrivOS got it:** from the `flathub.flatpakrepo` file that the Flatpak 1.18.6 package of a Linux distribution installs, and
  the same fingerprint was found in the Flathub keyring of that computer. **It was not compared with a second channel** (Flathub's
  own site) by the maker of PrivOS: do that yourself if it matters to you (`privos-flatpak key-info /usr/share/privos/flatpak/flathub.flatpakrepo`
  prints the fingerprint of what is installed).
* **It runs out on 2027-06-14.** Flathub has to replace it before that. From 90 days before, `privos-flatpak status` warns; after
  it, updates and new installs from Flathub stop working until a PrivOS release carries the new key. PrivOS does not fetch a new key
  by itself: a key that arrives over the network cannot vouch for itself.
* **What the signature means:** the commit was published with Flathub's key. Flathub builds apps from their authors' sources; the
  authors, not PrivOS and not Flathub's signature, decide what the program does.
* **Other repositories:** `privos-flatpak add-remote NAME FILE.flatpakrepo --fingerprint FPR` (once per key in the file). The file must use
  `https://`, must carry a key and must ask for signature checking, and **every** key in it must be one you named: Flatpak
  trusts all keys of the file for that remote. Take the fingerprint from the repository's own site, not from the file you are adding.

## Tor and Flatpak

What follows was measured in the test VM (`tools/flatpaktest.py`, phase `tor`), with a Flatpak test app and an "internet" that is a
network namespace inside the VM; not with Flathub. "Desktop role" is the normal one, "Gateway role" is the one that has a Tor gateway.

* **Downloads** are ordinary TCP connections of your user: in the Desktop role they go through Tor like everything else. A
  Flathub download is large (runtimes are hundreds of megabytes) and Tor is slow: expect it to take long.
* **An app without the network permission has no network at all**: its network namespace has only `lo`, and TCP and UDP sends fail
  at once ("network unreachable").
* **An app with the network permission shares the computer's network** and so meets the same firewall as any program of yours. Measured:
  a TCP connection to an "internet" address is taken in locally (it is redirected into Tor; in the test Tor had nowhere to send it)
  and **nothing arrived at the test peer**; UDP sends fail with "operation not permitted"; sending to a local network fails the same
  way; IPv6 sockets cannot be created.
* **What the sandbox did not allow** (from inside the app): a new user namespace, a new network namespace, raw sockets and packet
  sockets (all refused). **What it does allow:** netlink sockets (Flatpak's filter does not block them), so an app can read the
  interface list and routes of the network namespace it is in.
* **Each app can have a way of its own.** *Settings > Apps* shows every app with its way out: **Tor** (what they all have at first), **VPN** or **No
  internet**. The VPN is for apps that Tor cannot carry, such as voice and video calls or games: it needs a VPN that is set up ([VPN.md](VPN.md)) and
  root's password, once for each app. There is no choice that leads out with your own address. An app is recognised by the group of processes
  that PrivOS starts it in (the kernel's cgroups), and the firewall holds each group to its way: what an app starts belongs to it, also the parts
  that it has started by Flatpak's portal in a sandbox of their own (`flatpak-spawn`: browsers and Steam do that), and another
  program cannot start under its name. Measured with the test app: on *Tor* the test's VPN server sees nothing of it; on *VPN* its TCP and UDP
  arrive there, from the address inside the tunnel, while the wire sees only WireGuard; on *VPN* without a VPN, and on *No internet*, nothing gets out.
* **What Tor does not do for an app:** it hides the network address from the server, not what the app tells the server. Apps that
  phone home, keep an account, send a unique id or a precise clock still identify you.
* **Not tested:** whether some Flathub app finds a way around this. The tests above show that the things a program in the sandbox
  normally uses (TCP, UDP, IPv6, raw sockets, a network namespace of its own) do not get out; they cannot show that nothing does.

## Permissions

An app's permissions are what it asked for (`flatpak info --show-permissions APP`) plus your overrides (`flatpak override --user ...`;
`--reset` takes them back). Some are far more than others:

| Permission | What it really allows |
|---|---|
| `--filesystem=host`, `--filesystem=home` | read (and write) almost everything of yours: the sandbox is then mostly gone |
| `--talk-name=org.freedesktop.Flatpak` | start any program **outside** the sandbox: the sandbox is gone |
| `--filesystem=xdg-run/hypr`, `xdg-run/wayland-…`, `xdg-run/bus`, `/run/…` | the window manager's or the session bus's own socket: see the whole screen, start programs outside: the sandbox is gone |
| `--filesystem=xdg-config`, `xdg-config/hypr`, `xdg-data/flatpak` … (not `:ro`) | change what the desktop starts, or what apps may do: the sandbox is gone, too |
| `--socket=x11` | nothing: PrivOS has no X11 (no Xwayland either). An app without `wayland` next to it has no window here and will hardly start; the *Apps* window says so before the download |
| `--socket=pulseaudio`, `--filesystem=xdg-run/pipewire-0` | sound: play, but also the microphone and what other programs play. An app can have both ways; to keep it from the microphone take away both. Muting the microphone stops what goes through the sound server; an app with sound may also open the sound card itself (Flatpak gives it `/dev/snd`), and then only the red microphone in the bar shows it. It cannot change the volume of others or anything else in the sound server, so an app that changes the sound of the whole computer (an equalizer) does not work |
| `--device=all` | every device node |
| `--share=network` | see above: through Tor, but it is a network |
| `--socket=session-bus` / `system-bus` | talk to everything on the bus without the filter |
| `--share=network` and a sandbox | netlink sockets stay open, so the app can read the interface list (see above) |

The permission list of an app on Flathub is shown on its page there, but only the app's own file says what it gets.

## The kernel

Flatpak needs unprivileged user namespaces, so the PrivOS kernel has `CONFIG_USER_NS=y` (the browser's sandbox needs them too). The price
is a larger local attack surface: code that runs as a user can reach netfilter, mounts, overlayfs and FUSE inside its own namespaces.
Flatpak apps and the browser's content processes cannot make further namespaces themselves. `sysctl user.max_user_namespaces=0`
switches user namespaces off at run time; then no Flatpak app starts.

## What was checked, and what was not

`tools/flatpaktest.py` boots a test image without network access and builds a small Flatpak repository inside the VM with the
image's own tools (a runtime that is only a static `ldconfig`, a small static test app, signed with a throw-away key), serves it on
`127.0.0.1` and runs, in phases: **basics** (user namespaces, bubblewrap not setuid, `privos-flatpak setup/status/selftest`, a wrong
fingerprint is refused), **repo** (install, start, exported launcher entry and icon, the sandbox facts), **update**, **resume**,
**tor** (above), **vpn** (the same with a VPN server inside the VM), **apps** (the helper of the Apps window against the real flatpak) and **auto** (the
daily updates: a signed one is installed, one that wants more waits, one that nobody signed is refused). `tools/appstest.py --host` tests the same
helper with a fake `flatpak` on any computer (what is parsed, what is refused, pause and resume, the JSON protocol; it proves nothing
about flatpak itself). Both run in `tools/testall.py`. `tools/appsuitest.py` is the third: it starts the real desktop in the VM, serves
the same test repository to it and drives the **real Apps window** with the keyboard and the mouse (it is not part of `testall.py`: it
needs a person to look at its pictures, and its mouse clicks are placed for a 1280 x 800 screen).

What the update phase found, as measured:

* **A commit that is not signed is refused** (the installed app stays as it was), **a repository signed by another key is refused**, and
  **a data file that was changed on the server after signing is refused** (checksum error while writing the object).
* **A signed commit whose summary has no signature was accepted** (`flatpak update` ended with 0 and the app was updated). The commit
  signature is what protects the content; the summary (the list of what exists) is then only protected by the `https` connection.
  Flathub is expected to sign both (not checked here).
* **Pause and resume of a download (what the queue does):** a big install was killed part of the way and started again, twice: the
  first runs made 25 and 15 object requests before the kill, and the second runs asked for only **9 and 12 objects** more (the
  repository has 34): Flatpak/OSTree reuses what it had fetched into the staging folder of the repository, **within the same boot**. The name of that folder contains the boot id, so after a reboot a download
  starts over (expected from the name, not tested). The files of the installed app were complete (all 20 data files, byte for byte).
  Pause = `flatpak` gets SIGTERM, Resume = it is started again.
* **The Apps helper against the real flatpak** (phase `apps`, 36 checks, all passed): the catalog job fetched the list of apps from
  the test repository, the size of an app that is not installed came from `flatpak remote-info` (21.3 MB to download, 21.8 MB on disk
  for the 20 MB test app), install / pause / resume / cancel / retry / uninstall through the queue (a download paused at 40 percent had
  no `flatpak` process left, and after Resume all 20 data files were complete, byte for byte, at the second attempt), overrides appear
  in flatpak's own override file and go away again, an update to a new version is found, installed and leaves nothing to update, and a
  bad reference is refused with a sentence before any process starts. The update check asks **every source on its own**: the first
  full run in the VM failed because one source (Flathub, which the test cannot reach) made the single combined question fail, so now an
  unreachable source is named in red, the others still answer, and the page does not say "up to date" (the host test with the fake
  `flatpak` covers that, and the VM run covers the normal case).
* **The Apps window in a real session** (`tools/appsuitest.py`, in the VM: Hyprland and Quickshell as in the image, no network): the
  key **Super + A** opens the window; the list of apps loads and is searched; the page of an app shows the real sizes and what it may
  do; **Install** shows a progress bar and the app is installed afterwards (it is in `flatpak list`, its launcher entry is exported, the
  window offers Open and Remove); the Downloads and Installed pages show it; a permission that was added on the command line is shown
  as "added by you"; an app that asks for the whole home folder gets a red "Very high" line and asks a second time before it
  installs; a new version is found with "Check for updates", installed with "Update all", and the page then says everything is up to
  date; the launcher lists the installed apps with their icons; with the window closed during a download, a notification toast says
  when the app is installed ("Big Test App is installed", seen in a picture). The same tour in German was run as well (Discover, search,
  the page with the second question, Installed, Updates and Sources were looked at). These are pictures a person looked at plus a few
  automatic checks of the `flatpak` side (`expect` steps of the test).

**Not tested:**

* **Flathub itself, except once.** The tests above cannot reach it. On 27 December 2026 one real app, the video player mpv with its runtime (about
  800 MB with the list of apps), was installed through the Apps window over the real Tor network in a VM, and it started. Other apps, and the update
  of a real app, have not been tried. Apps that want a GPU need the runtime's drivers to match the computer's.
* **The Apps window on a real screen** and in other sizes than 1280 x 800, German texts that the tour did not show (error messages,
  rare states), keyboard-only use, and a screen with a scale factor.
* **Icons and screenshots of Flathub apps** (the test apps have a plain grey icon; the window shows an initial letter when it has no icon).
* **Resume after a reboot**, a download interrupted by losing Tor, and very large installs.

To try the real thing yourself:

```
privos-flatpak setup                                     # or: Apps > Discover > Set up Flathub
flatpak --user install flathub org.gnome.Calculator      # a small, offline app; pulls the GNOME runtime (several hundred MB)
flatpak run org.gnome.Calculator
flatpak info --show-permissions org.gnome.Calculator
privos-flatpak status
```

The same through the window: open **Apps**, press "Set up Flathub", press "Load the list" (a few minutes through Tor), search
"Calculator", open it, read what it may do, **Install**, then watch Downloads. Note down what you see and what it costs.

## Build

The libraries are stage 3 group H (`lfs/stage3/H-*.sh`, built with `./stage3.sh H`; flatpak needs gdk-pixbuf from group G). The
downloads are pinned and checked as written in `lfs/stage3/H-sources.verified` (publisher checksums and one real PGP signature;
**not verified:** the PGP signatures of libseccomp, libxmlb, AppStream and libfuse, which are kept next to the files). The image step is
`lfs/stage2/96-flatpak.sh`. The user-facing tool is `lfs/branding/flatpak/` (`privos-flatpak` and the Python package it uses, which is
also the back end of the Apps window); the window itself is `lfs/branding/shell/Apps*.qml`.
