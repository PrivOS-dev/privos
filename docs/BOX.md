# privos-box: run a program so that it can only reach what you gave it

`privos-box` starts a program with restrictions that the kernel enforces (Landlock): it can read, write, start, connect to and signal only what its **profile** allows, and so can everything it starts. The idea: if a browser, a picture viewer or a chat app is exploited, the attacker gets a program that cannot read `~/.ssh`, cannot write your shell startup files and cannot talk to the root helper services of PrivOS.

**What it is not.** It is *not a virtual machine*, and it is not a complete sandbox. The program still runs as the same user, on the same Wayland desktop, with the same kernel. Whatever the kernel's Landlock does not look at, the box does not stop (UDP, file metadata, some ways to start code, other desktop protocols; the full list is in [What stays open](#what-stays-open-read-this-before-you-trust-it)). It is one layer that makes an exploited app much less useful. It is not a reason to run things you would otherwise not run, and it is not a "secure sandbox".

Only the process that applies the restriction and its children are restricted. Programs that were started before, or started another way (a terminal, another launcher entry), are not.

## In one minute

```bash
# system files read-only, the folder ~/job writable, TCP only to port 443, nothing else of yours
privos-box --profile untrusted --rw ~/job --connect-port 443 -- ./tool input.dat

# what would that allow? (starts nothing)
privos-box explain untrusted

# a launcher entry always runs in a box (writes ~/.local/share/applications/imv.desktop)
privos-box set imv viewer
privos-box apps                      # which app runs in which box
privos-box set imv default           # back to what the system ships
```

If something does not work in a box: [Finding out why](#finding-out-why-something-does-not-work).

## What the kernel can do (and what PrivOS has)

Landlock is versioned: the kernel reports an **ABI** number, and every number added something. The kernel of the PrivOS image (Linux 7.1.8) reports **ABI 9** (errata 0x7), measured in the image's own test (`privos-box info`). That is the level `privos-box` needs for its full protection (`--require`, the default):

| ABI | Adds | Used by privos-box |
|----:|------|--------------------|
| 1 | file rights: read, write, execute, list, create, delete | yes |
| 2 | moving and linking files between directories (`REFER`) | yes (`rw` allows it inside the folder, hard links to files outside are refused) |
| 3 | truncating files | yes |
| 4 | TCP: which ports a program may `connect` to / `bind` | yes (`connect-tcp`, `bind-tcp`); the PrivOS kernel has a gap, see *Errata* below |
| 5 | `ioctl` on device files | yes (`dev`; every other rule leaves it denied) |
| 6 | scopes: abstract UNIX sockets and signals to processes outside the box | yes (closed by default, `allow`) |
| 7 | logging of denials | `--audit` |
| 8 | apply a box to all threads at once | not needed |
| 9 | connecting to UNIX sockets by path | yes (`socket`) |
| 10 | UDP rules, quieting flags | **not in the PrivOS kernel**, not used |
| 11 | a flag for `no_new_privs` | not needed (set with `prctl`) |

A kernel with an ABI below 9 can still run `privos-box`, but with less protection: see [Older kernels](#older-kernels). A kernel with a higher ABI gets exactly the same box (privos-box does not use UDP rules yet).

**Errata, and a gap in the TCP rules of the PrivOS kernel.** Next to the ABI the kernel reports a bit mask of fixes it contains (`landlock-errata` in `privos-box info`). The PrivOS kernel has `0x7` (the sources of 7.1.8 list three errata). A newer kernel (ABI 11, `0xf`) has a fourth, and it closes a hole the PrivOS kernel still has: **TCP Fast Open**. A program that sends the first data of a connection with `sendto(MSG_FASTOPEN)` connects to *any* port, past the `connect-tcp` rules. This was measured in the image test (the case `net.connect-fast-open-to-another-port` connected to a port that was not allowed) and is refused on the newer kernel. That the fourth erratum is exactly this fix is inferred from the two measurements, not read in a kernel source. What `privos-box` does about it: a profile that limits `connect-tcp` is refused by `--require` (and runs with a loud warning under `--best-effort`) when the kernel lacks bit `0x8` **and** the TCP Fast Open client is on (`net.ipv4.tcp_fastopen`, bit 0). The image ships `net.ipv4.tcp_fastopen = 0` in `/etc/sysctl.d/90-privos-box.conf`; then the kernel refuses the call before it connects (measured on the image: `EOPNOTSUPP`; with the client switched on again, the same call connected past the rules, so the refusal of `privos-box` is needed). It is a setting for the whole system and gives up the one round trip that TCP Fast Open saves. `bind-tcp` is not affected.

On top of that, `privos-box` always sets `no_new_privs` (a setuid program started inside the box gains nothing), closes inherited file descriptors above 2, and inside the box `mount` and `pivot_root` are refused by Landlock itself.

## What a box stops (and where it was tested)

| What | Inside the box |
|------|----------------|
| Read, list, write, create, delete, rename, link, truncate a file or folder that no rule allows | refused (`EACCES`) |
| The same through `..`, through a symbolic link that points outside, through a link in another folder | refused: Landlock looks at where the path ends, not at how it was spelled. A link *into* an allowed folder from outside works, because the file itself is allowed |
| Creating device files, `ioctl` on device files | refused unless a `dev` rule names the device |
| Starting programs | only below `exec` rules, the program itself, its `#!` interpreter and its ELF loader (see the limits of this below) |
| TCP `connect` and `bind` to ports | only the ports named (IPv4, IPv6, TCP Fast Open included), if the profile declares a limit |
| UNIX sockets by path (the root helper sockets in `/run/privos`, the D-Bus session bus, the compositor's control socket) | refused unless a `socket` rule names them |
| Abstract UNIX sockets of other processes (`@name`), signals to processes outside the box | refused unless `allow abstract-unix` / `allow signals` |
| `ptrace`, reading `/proc/PID/environ` and `/proc/PID/maps` of processes outside the box | refused (on PrivOS `ptrace` is also refused to normal users by the kernel setting `yama.ptrace_scope=2`, so the box adds nothing there; reading `environ` is what the box adds) |
| Becoming more privileged (setuid programs, `no_new_privs` cleared) | `no_new_privs` is on and cannot be cleared |
| Making the box weaker from inside, or in a child | cannot be done: a further Landlock layer can only restrict more, and children inherit the box |
| Changing mounts | refused inside the box |

All of this is tested: [Tests](#tests). Every cell above has a test that fails if the kernel behaves differently.

## What stays open (read this before you trust it)

These are things a program in the box **can still do**. Each one is a measured fact of the kernel in the image (the tests called `limit.*` check them and will start to fail on a kernel that closes them, so this list gets updated).

1. **Same user, same desktop.** The program is you, as far as the kernel's user checks go. If it has the Wayland socket (the `wayland` profile, needed for any window), it can use everything the compositor offers every client. The Hyprland in the image contains the interfaces for screen capture (wlr-screencopy, ext-image-copy-capture, toplevel export), virtual keyboard and pointer, clipboard managers (data-control), foreign toplevel lists and global shortcuts. Whether a client may use each of them is Hyprland's own decision (its permission settings); privos-box neither changes nor tests that. Treat "has a window on my desktop" as "can see and influence more than its own window". Hyprland also supports the `security-context-v1` protocol, which could give a boxed app a reduced set of protocols; privos-box does not use it yet.
2. **Network beyond TCP.** On ABI 9 there are no rules for UDP, raw sockets, ICMP, netlink or other address families. `connect-tcp none` stops TCP, nothing else: a program can still send UDP (for example DNS queries to any server). "No network" profiles are therefore *not* a guarantee against data leaving the computer. What leaves the computer at all is decided by the firewall of the network mode (README, "Network modes"), not by the box.
3. **File metadata.** Landlock decides about opening, reading, writing, creating and deleting. It does not look at `stat`, `lstat`, `access`, `readlink`, `chdir`, `chmod` and `utime`: a boxed program can see that a file outside its rules exists, read its size, its owner and its date, follow a link, and it **can `chmod` and `utime` files of yours that it cannot open** (measured: the mode of a file outside every rule was changed). It cannot read the content and cannot list a folder it has no rule for.
4. **Exec rules are not a wall.** They limit `execve`. Code that is already in the program can still run: a readable file can be mapped executable with `mmap`, a program can write code into a `memfd` and run it, and the ELF loader (which every dynamic program needs, so every profile has it) can start any readable ELF file when it is called as `ld.so FILE`. The exec rules make it harder to start your other programs (`ssh`, `sudo`, `curl`) by name; they do not stop an attacker who already runs code. The box is made by the files and sockets it cannot reach, not by the programs it cannot start.
5. **Planting.** A folder the profile makes writable is a place where the program can leave things you may open later: a file in `~/Downloads`, or a symbolic link (creating links is allowed in a writable folder) that points somewhere you will follow without thinking. The `browser` profile writes to `~/Downloads` for exactly this reason: open downloaded files with care. To keep a compromised app from persisting, `privos-box` **refuses** writable rules (`rw`, `dev`) that cover a startup, launcher or login file of yours (`~/.bashrc`, `~/.profile`, `~/.config/autostart`, `~/.config/hypr`, `~/.local/bin`, `~/.local/share/applications`, `~/.ssh`, `~/.gnupg`, its own profile folders, ...). That is checked on the real path, so a symbolic link does not get around it.
6. **Other processes.** With `/proc` readable (the `proc` profile, which most programs need), the names and command lines of your other programs are readable (not their environment or memory). System V shared memory, message queues and semaphores (the kernel has them) are not covered; they are protected only by their own permissions, which are the same user's.
7. **Descriptors.** A file descriptor that is already open keeps its access: that is why privos-box closes all inherited descriptors above 2 (`--keep-fds` keeps them on purpose). Descriptors 0 to 2 stay, so a terminal is passed on; `ioctl` on a device that is already open is not restricted. (The PrivOS kernel is built without `CONFIG_LEGACY_TIOCSTI`, so a program cannot type into your terminal.)
8. **Mounts by other actors.** A rule belongs to a folder, not to what is mounted there. If someone else with the right to mount (root, or a program in its own user namespace outside the box) mounts a folder inside an allowed one, the program reaches it. The box itself cannot mount. Rules on `/proc/PID/...` are unreliable (the kernel may drop the node); profiles use `ro /proc`.
9. **Paths are fixed when the box starts.** A folder that is deleted and made again afterwards is a different folder to the box. Paths that do not exist at the start are skipped (and never widen anything).
10. **User namespaces and the rest of the kernel.** Landlock does not limit which system calls a program may use. If the kernel allows user namespaces (the PrivOS kernel does, because the browser's own sandbox needs them), a boxed program can create its own namespaces, and with them reach kernel code that unprivileged programs otherwise cannot. Landlock still applies inside them (tested: a user namespace made inside the box does not give back any file, and mounting in it is refused with `EPERM`), but the kernel surface a program can attack is as large as without the box. A filter for system calls (seccomp) would close that, and the UDP and `memfd` gaps above: it is not done yet (see the end of this page). A bug in the kernel or in Landlock itself defeats all of it.
11. **Root.** Landlock restricts access to objects, not privileges. Do not use `privos-box` as a way to run a program as root safely.
12. **Windows of the program itself.** Everything a program can do with the *allowed* things is allowed: a viewer with the file it opens can of course show it to a screen-capturing neighbour, a browser with `~/Downloads` can fill it. The profile is the list of what you accept.

## The command line

```
privos-box [OPTIONS] -- PROGRAM [ARGS...]
privos-box info | check PROFILE... | explain PROFILE...
privos-box apps [--json] | set APP PROFILE|none|default | profiles [--json] | wrap-desktop PROFILE FILE...
```

Everything that is not allowed is denied. Options can repeat; they **add** to what the profiles allow (a box only grows by adding rules, never by removing them).

| Option | Meaning |
|--------|---------|
| `--profile NAME` | read the profile `NAME` (see [Profiles](#profiles)); a `NAME` with a `/` is the path of a profile file; repeatable |
| `--ro PATH` | read files and list folders below `PATH` |
| `--rw PATH` | read, write, create, delete and rename below `PATH` (no device files, no executing) |
| `--exec PATH` | start programs below `PATH` (and read them). The program itself, its `#!` interpreter(s) and its ELF loader are always allowed |
| `--dev PATH` | open the device files below `PATH` for reading and writing, with `ioctl` (`/dev/null`, `/dev/dri/renderD128`, ...) |
| `--socket PATH` | connect to the UNIX socket `PATH` (a folder: to the sockets below it). A `--ro` or `--rw` folder is **not** enough for this |
| `--connect-port N` | outgoing TCP only to port `N`; repeatable; `none` = no connection at all. Without any `connect` rule TCP is not limited |
| `--bind-port N` | TCP servers only on port `N`; `none`; port `0` allows "any port" (the kernel picks one) |
| `--allow WHAT` | `abstract-unix` or `signals`: leave that scope open (default: closed) |
| `--mkdir PATH` | create the folder first (mode 0700); only below your home folder or the runtime folder |
| `--tmpdir NAME` | a private temporary folder `$XDG_RUNTIME_DIR/privos-box/NAME/tmp` (mode 0700, writable, `TMPDIR` points to it) |
| `--args ro\|rw` | files and folders named in the program's arguments (also `file://` URLs) become readable / writable |
| `--clean-env` | pass only a short list of environment variables on; `--keep-env NAME` adds one, `NAME*` a prefix |
| `--require` | refuse to start when the kernel cannot enforce everything that was asked for (**the default**) |
| `--best-effort` | enforce what the kernel can, warn loudly about the rest, start anyway |
| `--keep-fds` | keep inherited file descriptors above 2 (default: they are closed) |
| `--audit` | ask the kernel to log the program's denials (needs a kernel with audit switched on; Landlock ABI 7) |
| `--dry-run` | check and show what would be applied; start nothing, create nothing |
| `-v` | show what is applied; twice: also what was skipped |
| `--assume-abi N` | pretend the kernel knows only ABI `N` (testing; it can never raise the real one) |
| `--assume-errata MASK` | pretend the kernel has only the fixes in the bit mask `MASK` (testing; it can never add one) |
| `--help`, `--version` | |

`--clean-env` keeps `PATH HOME USER LOGNAME LANG LANGUAGE LC_* TERM COLORTERM TZ XDG_RUNTIME_DIR XDG_SESSION_TYPE XDG_CURRENT_DESKTOP XDG_SESSION_DESKTOP XDG_CONFIG_HOME XDG_DATA_HOME XDG_CACHE_HOME XDG_STATE_HOME XDG_DATA_DIRS XDG_CONFIG_DIRS WAYLAND_DISPLAY XCURSOR_THEME XCURSOR_SIZE` and sets `TMPDIR` (with `--tmpdir`) and `PRIVOS_BOX` (the names of the profiles in use). It drops everything else, for example tokens in your environment and `LD_LIBRARY_PATH`. The program is searched in `PATH` before anything is applied.

**Exit status:** the program's own. **125** means privos-box itself failed and nothing was started (also for a wrong command line, a bad profile, or a kernel that cannot do what `--require` asks); **126** means the program was found but cannot be executed; **127** means it was not found.

`privos-box info` prints what the kernel supports (ABI, errata, which features) and whether full protection is available. `privos-box check PROFILE` reads a profile with the strict parser and the lint and prints `ok: PROFILE`. `privos-box explain PROFILE` shows every rule that would be applied, with the file and line it came from, and what is skipped:

```
$ privos-box explain viewer
privos-box: Landlock ABI 9, profiles: viewer
  tmpdir   /run/user/1000/privos-box/viewer/tmp (TMPDIR)
  ro       rl      /usr                                      <- /etc/privos/box/base.conf:5
  ro       r       /etc/ld.so.cache                          <- /etc/privos/box/base.conf:6
  exec     rx      /usr/lib/ld-linux-x86-64.so.2             <- /etc/privos/box/base.conf:10
  dev      rwi     /dev/null                                 <- /etc/privos/box/base.conf:13
  ...
  socket   s       /run/user/1000/wayland-1                  <- /etc/privos/box/wayland.conf:6
  TCP connect: none
  TCP bind: none
  abstract UNIX sockets: own processes only; signals: own processes only
  22 rule(s) applied, 0 skipped; everything else is denied
```

The letters: `r` read, `l` list, `w` write, `t` truncate, `c` create, `d` delete, `m` move between folders, `x` execute, `i` device `ioctl`, `s` connect to a UNIX socket.

## Profiles

A profile is a text file with one rule per line. Profiles are searched in this order, and **all that are found are used** (a user's file adds to the system's, it can never remove a line):

1. `/etc/privos/box/NAME.conf`, owned by root
2. `/etc/privos/box/NAME.d/*.conf` (in name order; other files there are ignored): for packages that extend a profile, for example the browser package
3. `~/.config/privos/box/NAME.conf` and `NAME.d/*.conf`: your own additions

A profile name is `[a-z0-9][a-z0-9._-]*` up to 32 characters. The files and folders must belong to root or to you and must not be writable by group or others, or the profile is refused. `--profile /path/to/file.conf` reads one file (with the same checks).

The parser is **strict**: anything it does not understand (an unknown word, a relative path, `..`, an unknown variable, a bad port, an unterminated quote, a control character, a line longer than 4096 bytes, a file over 64 KiB, more than 1024 rules, 512 ports, includes nested deeper than 6) makes the whole profile fail with exit status 125 and the file and line. A typo never silently gives a program more or less than you meant. Comments start with `#`; words may be quoted with `"..."` (a backslash only before `"` or `\`).

| Directive | Meaning |
|-----------|---------|
| `ro` PATH... | read files, list folders below the path |
| `rw` PATH... | read, write, create, delete, rename (not: device files, executing) |
| `exec` PATH... | start programs below the path (also readable) |
| `dev` PATH... | open device files with read, write and `ioctl` |
| `socket` PATH... | connect to the UNIX socket (a folder: to the sockets below it) |
| `connect-tcp` PORT... \| none | outgoing TCP only to these ports; the first such line declares a limit, `none` is "declare the limit, add nothing" |
| `bind-tcp` PORT... \| none | the same for TCP servers (`0` = any port) |
| `allow` abstract-unix \| signals | leave a scope open |
| `mkdir` PATH... | create folders (0700) below your home or the runtime folder first |
| `tmpdir` NAME | a private temporary folder |
| `args` ro \| rw \| none | the files named in the program's arguments |
| `clean-env` | pass only a short list of variables on |
| `keep-env` NAME... | variables that `clean-env` keeps (`NAME*` = prefix) |
| `include` NAME... | use the other profiles first |

**Variables** in paths: `~` and `~/`, `$HOME`, `$USER`, `$UID`, `$XDG_RUNTIME_DIR`, `$XDG_CONFIG_HOME`, `$XDG_DATA_HOME`, `$XDG_CACHE_HOME`, `$XDG_STATE_HOME` (with their usual defaults), `$WAYLAND_PATH` (the compositor's socket), `$PROFILE`, `$PID`. Also as `${NAME}`. A variable that has no value here **skips the rule** (it never widens it); an unknown variable is an error. Paths must be absolute; symbolic links are followed once, when the box starts, and the rule applies to the file they point to.

**Rules and the rest.** A path that does not exist is skipped (and said so with `explain` and `-v -v`). A rule can only add; "everything not named" is always the default. Two kinds of paths are refused for writing, as [described above](#what-stays-open-read-this-before-you-trust-it): startup files and the profile folders themselves.

**The program and its helpers.** The program you start is always executable, and so are the interpreters it names (`#!/usr/bin/env python3` makes `env` and `python3` executable) and the ELF loader. Other programs it starts need an `exec` rule. The check happens before anything is applied; a program that is not found gives 127.

**Writing a profile.** Start from `untrusted` (nothing) or `viewer`; run the program, look at what it needs ([Finding out why](#finding-out-why-something-does-not-work)), add the narrowest `ro`/`rw` line, run `privos-box check NAME`. Put your own profiles in `~/.config/privos/box/`.

## The shipped profiles

| Profile | What it allows | What it costs |
|---------|----------------|---------------|
| `base` | the system's programs and libraries (`/usr`, the loader's cache), a few `/etc` files, the five device files every program opens, all read-only. All other profiles include it | nothing of yours |
| `proc` | `/proc` and the CPU description in `/sys`, read-only | other programs' names and command lines are readable |
| `wayland` | the compositor's Wayland socket, fonts | everything [item 1](#what-stays-open-read-this-before-you-trust-it) says |
| `net` | name lookup and certificate files, read-only (does not limit ports) | |
| `audio` | the PipeWire and PulseAudio sockets. **Not included by any profile**: add it | the PipeWire socket gives the program the microphone as well |
| `gpu` | the GPU's render node and the `/sys` files its drivers read. **Not included by any profile** | a large driver attack surface; shows which graphics hardware you have |
| `untrusted` | `base`, a private temporary folder, a clean environment, no TCP in, no TCP out. Add exactly what the program needs with `--ro`/`--rw` | UDP is not blocked |
| `viewer` | `base proc wayland`; the files named in the arguments, read-only; no TCP; a private temporary folder; a clean environment (toolkit variables kept) | the other files of the folder are not readable (a viewer's "next picture" needs an extra `ro` line) |
| `browser` | `base proc wayland net`; write access to `~/Downloads`, `$XDG_DATA_HOME/privos-browser`, `$XDG_CACHE_HOME/privos-browser` and a private temporary folder; a clean environment (`MOZ_*`, `GTK_*`, ... kept). Out of reach: `~/.ssh`, `~/.gnupg`, `~/.config`, the other dot folders, your documents, the vault and its data, the root helper sockets, the session bus | UDP; what is in `~/Downloads`; what the compositor offers every window |
| `share` | for *Photos from the phone* and *Send over Tor* ([SHARE.md](SHARE.md)): `base`, the socket of its root helper, no TCP in or out (it is handed its one door), a clean environment. The folder it writes into, or the files it hands out, are added for each start | |
| `browser-strict` | `browser`, and TCP only to ports 80 and 443, no TCP servers | proxies and web servers on other ports do not work until you add them to `~/.config/privos/box/browser-strict.conf` |

Programs that need more add lines in `/etc/privos/box/browser.d/*.conf`, so the `browser` profile itself does not change. One is shipped: `20-zen.conf` (Zen in `/usr/lib/zen`; its profile in `~/.config/zen`, its caches in `~/.cache/zen`; GTK's settings in `/etc/gtk-3.0` and the list of the standard folders, `~/.config/user-dirs.dirs`, both read-only, for its file dialogs and the pointer; and the two variables that say as which app it runs and which way it takes to the internet, because it must not ask a VPN for onion names).

**Zen in the box (measured in the VM tests: Zen with a window in `lfs/tools/browsertest.py`, headless Zen rendering a blank page to a picture in `lfs/tools/boxtest.py`):**

- Without a box it works.
- In the `browser` box **as shipped it does not start.** The engine's own sandbox (user namespaces; Zen is built on Firefox's engine) writes `/proc/self/uid_map` for every content process, the box refuses that (`EACCES`: Zen's own log says `Sandbox: writing /proc/self/uid_map: EACCES`), the content processes die and no page appears. Landlock cannot allow this one write: a rule needs a path that exists when the box is made, and the process that writes does not exist yet.
- With `/proc` writable it works: `privos-box --profile browser --rw /proc -- zen`, or the line `rw /proc` in `~/.config/privos/box/browser.conf`. That has a price: the program can then write the `/proc` files of your other processes (measured: it can set the OOM score of another process of yours, which decides what the kernel kills first when memory runs out; the other files there that your user may write are open in the same way). Reading or writing the memory of other processes should stay closed by the kernel setting `yama.ptrace_scope=2` of the image, and `/proc/sys` belongs to root, but both are expected from the settings, not measured with a writable `/proc`.

Whether that price is worth it is your decision; nothing boxes Zen for you. If you want to try it: `privos-box set zen browser` (plus the `/proc` line above). Measured with a window: in the box with `/proc` writable Zen opens its window within seconds and its page processes keep their seccomp filter and namespaces; in the box as shipped no window appears. Not measured: real graphics, sound inside the box. The start script of the browser needs other programs for two things, and none can be started in this box: a new profile made there does not get the look of the desktop, and a newer version that PrivOS has fetched is put in place by a start outside the box or by the next start of the computer.

## Launcher entries and the Settings panel

A launcher entry becomes boxed by wrapping its `Exec` line: `Exec=privos-box --profile browser -- zen %u`. Nothing else restricts the app: **the `Exec` line is what counts**.

```bash
privos-box profiles [--json]        # the profiles you can use, with a one-line description
privos-box apps [--json]            # every launcher entry: id, profile, where it comes from
privos-box set APP PROFILE          # box one app
privos-box set APP none             # run it without a box, on purpose (remembered)
privos-box set APP default          # back to what the system ships (deletes your file)
privos-box wrap-desktop PROFILE FILE...   # wrap .desktop files in place (for the recipes that install apps)
```

`set` writes a copy of the system's entry to `~/.local/share/applications/APP.desktop` with every `Exec=` line (also the ones of `[Desktop Action ...]`) wrapped (after a leading `env NAME=value`), `DBusActivatable=false` (a D-Bus activation would start the app outside the box), and two keys: `X-PrivOS-Box=PROFILE` (which profile) and `X-PrivOS-Box-Managed=true` (this file is ours). The launcher of the PrivOS shell reads your folder before the system's (checked in its source), so the copy wins and **no change to the shell is needed**. `privos-box` never touches a file in that folder that it did not write. After the app package updates its `.desktop` file, run `privos-box set APP default` and `set` again to pick up the change.

The key `X-PrivOS-Box` on its own does nothing. A package that ships `X-PrivOS-Box=viewer` with a plain `Exec` is *asking*; its recipe has to run `privos-box wrap-desktop viewer FILE`. `privos-box apps` lists such an entry as `NOT APPLIED: asks for viewer`, never as boxed.

**Design for a panel in the Settings** (not built): a list from `privos-box apps --json` (fields `id`, `name`, `profile`, `requested`, `source`, `disabled`, `terminal`, `hidden`), a drop-down of `privos-box profiles --json` plus "none", and `privos-box set ID CHOICE` on change. In Quickshell that is a `Process` with a `StdioCollector` that parses the JSON and a second `Process` for `set`. The messages of the helper come in German with a German locale. The panel does not need root: everything lives in your own home folder.

**A box and the way out.** Which way an app takes to the internet (Tor, the VPN or nothing: *Settings > Apps*, [DESKTOP.md](DESKTOP.md)) and what a box lets it do are two different things, and both can be set for the same app. Every app is started as `privos-run ID -- COMMAND`, which puts it into a control group of its own, and the firewall goes by that group; `privos-box` may stand in front of the command and changes nothing about it. For an app that may use the VPN, the root helper looks at the program behind the `--` of `privos-box`: it has to be the one that root's password was given for. A box cannot give an app a way out that it does not have, and a program inside a box cannot reach the root helper that decides about it (unless its profile opens that socket).

## Older kernels

`--require` (the default) refuses to start, with exit status 125 and a list, when the kernel cannot enforce something the box needs. That includes a kernel without Landlock, or with an ABI below 9 (no rule for UNIX sockets by path: the box would silently leave the root helper sockets open). Rules that were not asked for are not required: a profile without TCP rules does not need ABI 4.

`--best-effort` enforces what the kernel can, **prints a warning for everything it cannot** (on the terminal and in the system log: `journalctl -t privos-box`; a launcher has no terminal), and starts the program anyway. With no Landlock at all it still sets `no_new_privs` and says plainly that no file restriction is in force. Use it only on purpose.

`privos-box --assume-abi 8 ...` shows what an old kernel would do.

## Finding out why something does not work

A program that fails in a box usually tried to open something no rule allows.

1. `privos-box explain PROFILE`, and `privos-box --dry-run -v -v --profile ... -- PROGRAM`: every rule, its source and what was skipped (a missing path, a variable without a value).
2. See the refused call, as root (the kernel setting `kernel.yama.ptrace_scope=2` allows `ptrace` for root only, so `strace` does not work as a normal user): `strace -f -u USER -e trace=file,connect,bind privos-box --profile ... -- PROGRAM 2>&1 | grep -E 'EACCES|EPERM'`; `strace` is in the image, and running it *around* privos-box works. `EACCES` is a missing file or socket rule or a port, `EPERM` is a scope (abstract socket, signal) or `ptrace`.
3. `--audit` on a kernel started with `audit=1` writes the kernel's denials to the log.
4. `echo $PRIVOS_BOX` inside the program shows which profiles are in force.

Add the narrowest line you can to your own `~/.config/privos/box/NAME.conf`, not to the system's.

## Tests

`tools/boxtest.py` has two parts, both part of `tools/testall.py`:

- `python3 -u -I tools/boxtest.py --host` needs no VM and no root. It builds `privos-box` (no compiler warning, also under AddressSanitizer and UBSan), runs the strict parser against about forty broken profiles, mutates 300 profiles randomly (only exit status 0 or 125, never a crash), checks the search order, drop-ins, user additions and the lint, the exit codes, `--dry-run`, `--mkdir`, `--tmpdir` (also against a planted symbolic link), `--args`, the environment, the old-kernel behaviour with `--assume-abi`, the helper (`apps`, `set`, `profiles`, `wrap-desktop`, including a user file it must not touch), the shipped profiles, bind mounts (in a user namespace) and this document. Then it runs **about ninety single actions in real Landlock boxes** and compares each with what the same action does *without* a box (so a "refused" always means "the box refused it"): files, links, `..`, writes, device `ioctl`, TCP, UNIX sockets, scopes, `/proc`, descriptors, environment, and the `limit.*` cases that record what the kernel does **not** stop.
- `python3 -u -I tools/boxtest.py IMAGE OUTDIR` boots a PrivOS test image and repeats the matrix on the image's own kernel (ABI 9, as the unprivileged user), tries the shipped profiles with real programs (python, cat, sh), checks that the root helper sockets in `/run/privos` are reachable without a box and refused inside one, TCP Fast Open with the client switched off and on, the drop-ins, a profile that others can write, the system log of a degraded start, and `set` and `apps` on the image's real launcher entries.

**Not tested:** real hardware, what the compositor lets a client do, that the launcher of the shell really starts the boxed copy of an entry (the order in which it reads the folders was checked in its source, not run), the Settings panel (it does not exist), and UDP behaviour on a kernel with ABI 10.

The variables `PRIVOS_BOX_SYSTEM_DIR`, `PRIVOS_BOX_USER_DIR`, `PRIVOS_BOX_HELPER`, `PRIVOS_BOX_PYTHON`, `PRIVOS_BOX_BIN` and `PRIVOS_BOX_TFO_SYSCTL` (a file in place of `/proc/sys/net/ipv4/tcp_fastopen`) exist so the tests can use their own folders and files. They change nothing that the user could not do without them: `privos-box` is not a privilege boundary.

## Not done yet

- A **seccomp** filter (the kernel has `CONFIG_SECCOMP_FILTER`) for what Landlock cannot do: UDP and other socket families, `memfd_create`, creating namespaces, `ptrace`-like calls. It would also give a real "no network" profile.
- **UDP rules** on kernels with ABI 10 or higher.
- A restricted Wayland socket (`wp_security_context_v1`) for boxed apps, so they get fewer compositor protocols.
- A panel in the Settings for the per-app choice (the design is above).
