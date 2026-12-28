# Installing software on PrivOS

PrivOS has **no `sudo`, no `pacman`, no polkit** on purpose. This page says what to do instead, how the small package tool
`privos-pkg` works (alias: `pkg`), how to make and sign your own packages, and — just as important — what its checks do **not**
protect you from.

## The short answer

| You want | Do this |
|---|---|
| A program that is built from source | `su -`, then in its folder `./configure --prefix=/usr/local && make && make install`. The image has `gcc`, `make`, `curl`, `wget`, `git`. |
| A program that comes as a tarball | `su -`, unpack it into `/opt/NAME`, then `ln -s /opt/NAME/bin/NAME /usr/local/bin/NAME`. |
| A signed package (the tool below) | `privos-pkg install FILE.pkg.tar` (asks for **root's** password), or as root `su -` without any question. |

The network of PrivOS goes through Tor (see [SECURITY.md](SECURITY.md) for what that does and does not mean), so downloads with
`curl`, `wget` or `git` need no extra step.
`/usr/local/bin` is at the **end** of the login `PATH` of a new image (a program there can never hide a system program).
On an older image run `export PATH=$PATH:/usr/local/bin` once, or call the program by its full path.

The first two ways are the classic Unix ways: nothing checks anything, you trust what you run. The third one checks a signature
and never overwrites a file of the base system — but see "What this does not protect" below.

## Why there is no sudo

`sudo` is a program that runs as root *because* it is setuid: any bug in it, or in its configuration, is a way to become root.
PrivOS keeps exactly three setuid programs (`su`, `passwd`, `unix_chkpwd`) and adds none. So installing as the desktop user works
like the power menu, Wi-Fi and the clock do:

* a small **root helper** waits on a systemd socket (`/run/privos/pkg.sock`, group `pkgctl`); systemd starts one copy per
  connection, in a sandbox: it can write only to `/opt`, `/usr/local` and its own state, and it has no network at all;
* the helper only talks to the accounts `root` and `user` (it checks who is on the other end of the connection);
* before it does anything it asks for **root's password** — the same one as `su -` — with the same brake as the Gateway panel: every
  wrong guess takes 2 seconds, five wrong guesses lock it for a minute;
* it never runs anything *from* a package: it only copies files whose signature and checksums it has checked.

Whoever logs in as root (`su -`) runs the tool directly, without the helper and without a question. The password is never stored.

## Using it

```
privos-pkg install FILE.pkg.tar      install a package file (the signature is checked first)
privos-pkg install NAME ...          install from a repository (dependencies come first)
privos-pkg remove NAME ...           remove (refused while another package needs it)
privos-pkg upgrade [NAME ...]        newer versions from the repositories
privos-pkg list | info NAME|FILE | files NAME | owns PATH
privos-pkg verify [NAME ...]         are the files still exactly as installed? (exit 1 if not)
privos-pkg repair                    finish what a power cut interrupted, put missing links back
privos-pkg search WORD ... | repo list|add|remove|update | key list|add|remove
```

Reading (`list`, `info`, `files`, `owns`, `verify`, `search`) needs no password. `--yes` answers the questions with "yes" (without a
terminal a question is refused instead), `--json` prints machine-readable output. The texts are English by default and German with
`LANG=de_DE.UTF-8` (own catalog `privos-pkg`).

Where things go: a package called `hello` is copied to `/opt/hello` (root-owned, never writable by others); its commands appear as
links in `/usr/local/bin`, its `.desktop` file in `/usr/local/share/applications`, icons and man pages in the matching folders of
`/usr/local/share`. Nothing else, and never over a file that already exists: a package that wants a name of a system program (`ls`),
a folder in `/opt` that is not its own, or a link that somebody made by hand is refused, and nothing is changed. There are **no
install scripts**: a package is only files and links, so installing never runs its code.

## Your own signing key (the key is yours)

PrivOS ships **no signing key** and trusts nobody until you say so. Make a key where you build packages:

```
privos-pkg make-key ~/mykey.pem          # private: ~/mykey.pem (keep it secret and safe), public: ~/mykey.pem.pub
```

(or with plain OpenSSL: `openssl genpkey -algorithm ED25519 -out mykey.pem` and `openssl pkey -in mykey.pem -pubout -out mykey.pem.pub`;
on the development host: `python3 -I tools/pkgbuild.py keygen PATH`). Then, on every computer that should accept packages signed
with it:

```
privos-pkg key add ~/mykey.pem.pub mykey
```

It shows the **fingerprint** and asks. Compare it with the one the key's owner gave you: whoever holds the private half can put
software on this computer. `privos-pkg key list` shows the trusted keys, `privos-pkg key remove NAME` takes one away (what is already
installed stays). **The private key never goes into the repository, the image or a repository folder on a USB stick.**

## Making a package

From a folder that looks like the inside of `/opt/NAME`:

```
privos-pkg build DIR --key ~/mykey.pem --out OUTDIR --name hello --version 1.0 --summary "says hello" \
    --link /usr/local/bin/hello=bin/hello [--depends base ...] [--libs auto]
```

The result is one file, `hello-1.0-x86_64.pkg.tar`: a signed list of every file (path, type, mode, SHA-256), the signature, and the
files themselves (`data.tar.zst`). `--libs auto` records which libraries of the base system the programs need (`libc.so.6`, ...); a
system that lacks one refuses the package instead of installing something that cannot start. A `--link` is `LINK=TARGET` where LINK is
one of the four allowed kinds of place (see above) and TARGET is a file inside the package. In a `.desktop` file name the command by its
full path in `Exec=` (`/usr/local/bin/hello`): that works whatever `PATH` the desktop was started with. (That an entry then shows up in the
launcher is expected, because the session keeps `/usr/local/share` in `XDG_DATA_DIRS`, but it has not been tried in a running desktop.)
If the program can open files (a `MimeType=` line in its entry), run `update-desktop-database` once as root afterwards: nothing runs by
itself after an installation, and "Open" in PrivOS Files only knows the programs that this list names.

On the development host `tools/pkgbuild.py` does the same from a `make DESTDIR=...` result (`package DIR --destdir ...`) or from a
recipe in the style of the stage3 recipes (`recipe RECIPE`, which builds inside the image's own chroot; this mode is the least
exercised part). `tools/pkgbuild.py index REPODIR --key KEY` makes the signed list of a repository.

Refused when installing, whatever the signature says: setuid/setgid/sticky bits, files writable by group or others, device nodes,
fifos, hard links, paths with `..`, absolute paths, symbolic links that point out of the package, duplicates, a data part that
does not match the signed list byte for byte, more than 200 000 entries, a file over 4 GiB, a package that unpacks to more than it
says. The data is hashed *before* any decompressor or tar reader sees it.

## A complete example (five minutes, no network)

As the normal desktop user, in a terminal. The VM test (`tools/pkgtest.py`) runs this kind of sequence on a real image, with other file names:

```
mkdir -p ~/hello/bin
printf '#!/bin/sh\necho hello from a package\n' > ~/hello/bin/hello && chmod 755 ~/hello/bin/hello
privos-pkg make-key ~/mykey.pem                  # once: your signing key
privos-pkg key add ~/mykey.pem.pub mykey         # once: shows the fingerprint, asks "trust it?", then root's password
privos-pkg build ~/hello --key ~/mykey.pem --name hello --version 1.0 \
    --summary "says hello" --link /usr/local/bin/hello=bin/hello       # writes hello-1.0-x86_64.pkg.tar here
privos-pkg install hello-1.0-x86_64.pkg.tar      # root's password again
hello                                            # prints: hello from a package
privos-pkg verify && privos-pkg remove hello
```

## Repositories (a folder, a USB stick, a web address)

A repository is a folder with the `.pkg.tar` files and a signed `index.json` (+ `index.json.sig`):

```
privos-pkg index /mnt/stick/repo --key ~/mykey.pem
privos-pkg repo add stick /mnt/stick/repo          # or: repo add web https://example.org/privos
privos-pkg repo update                             # you fetch the list, the root helper checks its signature (root's password)
privos-pkg search viewer && privos-pkg install viewer
```

Nothing depends on a server: a folder or a stick works offline. A web address (http or https only; no redirects to other kinds of
addresses, no proxy settings) is fetched by *your* command, so it goes through Tor like everything else you do; the root helper
never touches the network. Every list has a number that only goes up: an older list (or the same number with other content) is
refused, so a mirror cannot quietly hand you last month's list again. Every downloaded package is checked against the size and
SHA-256 in the signed list before it is even opened.

## What this does not protect

* **Signed does not mean harmless.** The programs of a package run with your rights. There is no sandbox around them (a per-app
  sandbox is a separate project); install only what you would be willing to run.
* **One level of trust.** Any key in `/etc/privos/pkg/trusted` may sign any package, including one with the name of another.
  There are no key expiry dates and no revocation list: removing a key is the revocation, and it does not remove what was installed.
* **It cannot know whether the software is good**, only that the holder of a trusted key made exactly these bytes. If the private
  key leaks, the one who has it can sign anything for you.
* **The signed list protects against rollback only for lists you have seen.** The very first list of a new repository is trusted
  as far as its key is.
* **Network metadata is not hidden** by the signature. That a download happens, and from where, is visible to whoever can see the
  Tor traffic or the server; PrivOS does not claim more than what Tor itself gives.
* **Several packages in one command are installed one after the other**, each one all-or-nothing, but not as one transaction: a
  power cut between two of them leaves the first installed. `verify` and `repair` show and fix the state.
* **Anyone with root's password can do everything**, as always; this tool only avoids a setuid sudo, it does not add a second
  password.

## When something goes wrong

* **A power cut or a crash in the middle of an installation:** run `privos-pkg verify`, then `privos-pkg repair`. An operation
  records what it is about to do before it changes anything, so the system ends in the old state or the new state, never in between;
  `repair` finishes it, removes leftovers (`/opt/.stage-*`, `/opt/.trash-*`) and puts missing links back. It never overwrites a
  foreign file.
* **"The package database is damaged"** (`bad-state`): the journal `/var/lib/privos/pkg/journal.json` cannot be read. As root, look at it
  (`cat`), and if it is garbage delete it, then run `privos-pkg verify` and `privos-pkg repair`.
* **A file was changed** (`verify` says "has been changed"): `privos-pkg install --reinstall FILE` puts the package back.
* **"Another package operation is running":** two package operations never run at once; try again in a minute.

## Files

| Path | What |
|---|---|
| `/usr/lib/privos/pkg/` | the program (`privos_pkg/*.py`) and the helper `handler.py`; `/usr/bin/privos-pkg`, `/usr/bin/pkg` |
| `/opt/NAME/` | an installed package; links in `/usr/local/{bin,share}` |
| `/var/lib/privos/pkg/` | database (`db/`), downloaded lists (`index/`), the journal, the lock |
| `/etc/privos/pkg/` | `trusted/NAME.pub` (public keys, root-owned) and `repos.conf` |
| `/run/privos/pkg.sock`, `/run/privos/pkg-auth` | the helper's socket; the password brake |
| `branding/pkg/`, `stage2/92-pkg.sh` | sources in the repository, image recipe |

## Add-ons as packages (plan)

Things that do not belong into the base image — an image viewer, a PDF viewer, a media player — can come as packages: built once
on a development host from their `stage3`-style recipe into a `DESTDIR`, packed and signed with your key, and put on a stick or a
repository folder. The browser (Zen) is **not** a package: it is part of the image itself. Libraries that the base image already
has are not copied into the package; they are named in `libs` and checked at install time.

## Tests

`python3 -u -I tools/pkgtest.py` runs the host tests without a VM, without root and without a network (a fake root folder and
throw-away keys): versions and paths, about 110 broken manifests, about 35 hostile signed packages, the checks of every file kind,
install/upgrade/downgrade/reinstall/remove with the power cut (SIGKILL) at every step, two installs at once, the helper protocol (wrong
user, no password, the brake, oversized and malformed requests, a caller that disappears), repositories (rollback, forged lists, a
misbehaving local web server), the command line, and the German catalog. `python3 -u -I tools/pkgtest.py IMAGE OUTDIR` runs the VM
part on a disposable copy of a test image (also started by `tools/testall.py`): the real helper under systemd (its sandbox looked at
from outside, who may connect, the brake in real time), installing as `user` through root's password, and three resets of the
machine in the middle of an installation or upgrade (a reset throws away everything the system had not written to the disk, as a
power cut does; `repair` must then lead to the old or the new state). What no test covers: a real disk that loses writes it had
acknowledged, a real power supply, and an installation on real hardware.
