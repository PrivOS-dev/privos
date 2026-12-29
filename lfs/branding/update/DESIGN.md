# Updating PrivOS (design)

`privos-update install` puts a newer PrivOS over the one that is installed: from the update file of a release that `privos-update get` (or Settings >
Updates) downloaded, or from a file, or from a stick with the image on it. Accounts, `/home`, `/root`, `/opt`, `/usr/local`, `/var` and changed
settings stay.

## Two systems, one disk

Everything that belongs to a version is in three places: `/usr`, `/etc` and the kernel with its initramfs in `/boot`. So there can be two
versions side by side without a second partition:

    /usr  /etc                                 the version that runs
    /.privos-other/{usr,etc}                   the other one: new and not tried yet, or the previous one
    /boot/vmlinuz-privos[-BUILD], initramfs    one pair for each
    /boot/grub/builds.cfg                      which build starts by default, and which is the other one

A build is known by the number in `/usr/share/privos/build-epoch` (the second in which it was built); `/etc/privos/build` says to which
build an `/etc` belongs.

**The kernel command line decides.** Every entry of the boot menu says `privos.build=NUMBER`. The initramfs looks at the two trees, and what
is not of that build is exchanged with what waits in `/.privos-other`: one `mv --exchange` for `/usr`, one for `/etc`, each of them a single
step for the file system. `/usr/local` then moves over to the `/usr` in use. There is no state to get wrong: after a power cut in the middle
the next start does the rest (`use-build.sh`).

**A new version has to prove itself.** The installation ends with "start the other version once" (GRUB's `next_entry`). When somebody logs in,
`privos-update keep` makes the version that runs the default and the one before it the other. Until then every start, also after pulling the plug,
is the old version again: one that hangs, has no picture or lets nobody in is gone after switching the computer off and on. The rule is the same
in both directions, *the version of the last login is the one that starts next*, so going back is `privos-update back` and a login, or the other
entry in the boot menu and a login.

| service | when | what |
|---|---|---|
| `privos-update.service` | every start with two versions | home folders (below); says when a new version did not get as far as a login |
| the same, stopping | every shutdown | a version that waits for its first start gets the settings as they are now |
| `privos-update-keep.path`, `.service` | a login (`/run/utmp` changes: the start screen, a console, SSH) | makes this version the default |

`privos-gfxwatch` (safe graphics when a driver leaves no picture) does not touch the usual entry when the version that runs is not the default:
it only restarts.

**A version from before `privos-update`** cannot come back by itself. The tool is started out of the new image then, and gives the running version
what is missing: the new `init` for its initramfs (built again on the spot), the services and itself. `etc-lists/` has the settings lists of
the versions that were handed out without one (2026-12-25 and 2026-12-26); others are refused.

**Which disk is mine?** An image on a stick or in a VM finds its root by a label. That label was `privos` in every image until 2026-12-26, so an
old PrivOS that had a new image as a second disk could start *that* one (measured: it did). Since then the label is `privos` and the number of the
build. A system keeps its label when it is updated, and `/etc/fstab` and `crypttab` are never taken from a new version.

## Settings

Each image carries a list of its own `/etc` (`/usr/share/privos/etc.list`: type, mode, owner, SHA-256). With the list of the old version it is
clear what somebody changed:

| the file | result |
|---|---|
| not changed since the old version | the one of the new version |
| changed, and the new version did not touch it | stays |
| changed, and the new version has another one too | stays; the new one is next to it as `NAME.privos-new`, and it is reported |
| deleted by the user | stays deleted |
| only in the new version | is added |
| dropped by the new version | goes, unless it was changed |

Accounts (`passwd`, `group`, `shadow`, `gshadow`) are merged by name: nothing of the user's goes, new system accounts are added.
Going back brings the old version back with the settings it had when it last ran, passwords included.

Home folders are not doubled. What is still exactly as the *other* version put it into a new home (its `/etc/skel`) becomes what this version puts
there, at every start, with the rights of the user; everything else is left alone.

## Space, time, power

A file that is the same in both versions is stored once (a hard link; nothing ever writes into `/usr`), so an update needs room for what
changed, not for a second system. (The time of a file has to be the same too, except for programs and libraries: the build strips those anew.) The copy is made under another name and renamed when it is complete and on the disk; the boot menu learns of
it last.

## A release

    privos-VERSION-x86_64.update    `usr etc boot var` of the image as one compressed file system (squashfs, zstd): mounted, never unpacked
    UPDATE                          what it is: version, build, file, size, sha256, tag, and a few lines about what is new
    UPDATE.sig                      the Ed25519 signature of UPDATE (64 bytes)

`UPDATE` starts with the line `PrivOS update 1`, so nothing else that is signed with the same key can pass for one. Words that a version does not know are
skipped, so a later release can say more; what it does know has to be there once and to look right. All three are files of a release on a code host:
`SOURCE/latest/download/UPDATE` always leads to the newest one, `SOURCE/download/TAG/FILE` to the big file. `SOURCE` and the public key are in the image
(`/usr/share/privos/update.conf`, `release.pem`); `/etc/privos/update.conf` goes first (a mirror, a build of your own). `tools/release.py key` makes the key, once;
an image that was built before there is one says that it cannot look for updates.

## Three parts, so that the network never touches root

| part | runs as | may |
|---|---|---|
| `privos-update-fetch@check`, `@get` (`fetch.py`) | the user `privos-update`: no capabilities, a system call filter, sees no home folders | use the network (which is Tor) and write into `/var/lib/privos-update/in` |
| `privos-update-ask@` (`privos-update serve`) | root, without a network | answer the desktop user on `/run/privos/update.sock`: check, get, stop, delete. Install, back and clean need root's password (`rootpw.py`: five wrong ones, then a pause) |
| Settings > Updates, `privos-update check / get` | the desktop user | ask |

The downloader brings bytes and says nothing that is believed: its state file gives numbers for the progress bar and one word out of a list. When the description
arrives, root checks the signature, refuses one that is older than the last, and keeps it (`/var/lib/privos-update/offer`). Before the big file is used, the
downloader is stopped, the file becomes root's, and only then its checksum is made: nobody can change it between the check and the use. A file that somebody gives by
hand and that another user could change is copied to root's folder first, for the same reason.

The download goes on where it stopped (`Range`), over as many broken connections as it takes, and gives up after eight in a row without a single new byte. Redirects are
followed only to `https`. The request carries no version and no name of this system.

**Nothing asks by itself.** A look at fixed times would tell the page of the project (and whoever watches a Tor exit) how many computers with PrivOS there are and when
they are on; a person who presses a button when they like does not.

**What the signature does not give.** It does not expire, so whoever controls the page can hold back a newer version without being noticed. It says who made a version and
not that it is good. A lost key means that no installed PrivOS accepts another update from the network; people have to install from a stick then. A new key comes with a release that is
signed with the old one.

An image by hand is checked against `UPDATE` and `UPDATE.sig` next to it, or `SHA256SUMS`, or `--sha256`. A checksum only shows that the file is the one the checksum belongs to.

## Not covered

With Secure Boot (`privos-secureboot`) every file that GRUB reads has a signature next to it (`FILE.sig`). Where the update goes on writing at a menu, it starts from what is signed: somebody could have changed the file while the computer was off. `grub.cfg` and `builds.cfg` are exchanged so that the
power can go at any moment: the old one stays as `grub.old.cfg` / `builds.old.cfg` with its signature until the new pair is there, and the first menu inside of the loader tries both. A version from before
Secure Boot does not know that: when it runs next to a newer one and changes `builds.cfg`, that file has no signature, and the menu takes the list from before (`builds.old.cfg`).

The boot loader itself (GRUB's core in the MBR gap and on the EFI partition) stays the old one; with Secure Boot, *Renew* in the settings puts in the one of the version that runs. The file system layout stays. Programs that somebody built from source and that need a library of the old version have to be
built again.

Tests: `tools/updatetest.py` (`--host`: every row of the table and the power cut after every step; with one or two images: in a VM) and
`tools/updatenettest.py` (signatures, descriptions, the download with every kind of bad connection; in a VM the whole way from *Look now* to the restart).

**Measured on 2026-12-27** (image of 2026-12-26 18:31 UTC -> image of 23:09 UTC, VM with 2 processors): installing 19 s, 117 MB more on the
disk. 32 of 32 checks with an image that did not know this tool yet, 32 of 32 with one that did, 8 of 8 on an encrypted disk with a `/boot`
of its own. Among them: the power goes 1, 3, 5, 7 and 10 s into the installation; nobody logs in; a new version without an init; a new
version whose graphics driver fails; the first login is the one on the start screen, or a Private session. Not tested: a real computer, an
update that skips several versions. A disk without enough room is only in the host test.
