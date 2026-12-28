# USB sticks and SD cards: the mount helper

**Status: design only.** Nothing in this file is built, installed or switched on. It answers one question for PrivOS Files: *how can the
file manager mount a USB stick or an SD card on an image that has no udisks, no polkit, no sudo and no setuid `mount`, and what does
that cost in security?* Written 2026-12-26. Building the root part is a decision of its own (section 11).

The facts in it were checked on the real PrivOS kernel (7.1.8-privos) in a throw-away copy of a development image with **emulated**
USB sticks and an SD card (Appendix A, numbered V1 to V24; they are cited as [V7] and so on). Nothing was tried on real hardware, and
the parts that could not be tried are listed in A.3.

## In short

* Mounting needs root. The image already has a pattern for small root helpers: a systemd socket, one process per request, one JSON
  line in, one JSON line out, only a group may connect (`clock`, `power`, `wifi`, `pkg`, `gateway`). The mount helper is one more of
  these: `/run/privos/mount.sock`, group `mountctl`.
* It can do four things: **mount**, **remount** (read-only <-> read-write), **unmount** and **eject**. Only for USB and SD block
  devices, only for a short list of file systems, always with `nosuid,nodev,noexec,nosymfollow`, always below `/run/media/<user>/`.
  Nothing in a request is a path or a command: the client names a device by its kernel name (`sda1`), the helper does the rest.
* **Listing is not privileged.** Everything needed to show the Devices list can be read by the desktop user [V12]. Only the four
  actions go through the helper, and the helper decides again on its own.
* **Read-only by default**, "Allow writing" is one click. Never mounts by itself when a stick is plugged in.
* The helper starts no other program (no `mount`, no `udevadm`): it talks to the kernel directly, so there is no command line to
  inject into. About 400 lines of Python plus a small shared module.
* What no design fixes: a hostile stick talks to the **kernel's file-system code**, and a bug there is a bug in the kernel. This
  design makes that code run less often and on less (read-only, few file systems, no automount), it cannot make it safe
  (section 9).
* Three stages: **A** (no root at all: a better Devices list with honest reasons, and the logic tests), **B** (the root helper, with
  VM tests), **C** (the buttons in Files). A is safe to do any time; B and C wait for the owner's decision.

## 1. What it is for, and what it is not

For: the Devices list in PrivOS Files shows a stick; one click mounts it (read-only) and opens it like a folder; a small button
allows writing; an eject button unmounts, flushes and says when it is safe to pull.

Not for (not now, and the protocol leaves room where it says so):

* **Automounting.** A stick that is plugged in is shown, not mounted.
* **Internal disks.** The disks of another operating system on a dual-boot machine, and every other internal disk, must be
  impossible to mount through this helper. That is a property to test, not a hope (section 5.5, [V13]).
* **Encrypted sticks** (LUKS, BitLocker). They are shown as "encrypted, not supported yet". `cryptsetup` and `dm-crypt` are in the
  image, so a later `unlock` request fits the protocol; it is not designed here.
* **Optical discs, phones (MTP), network shares, formatting, repairing (`fsck`).** No `fsck.fat` is in the image, and repairing a
  hostile file system would be more parsing of hostile data.
* **Other programs seeing the vault.** Unrelated; the vault is not mounted.

## 2. Facts about the image (read from the recipes, not assumed)

| Fact | Where from |
|---|---|
| Init is systemd. There is **no PAM and no pam_systemd**, so no logind sessions; the runtime directory of the desktop user is made by a recipe. A check like "is this the active session" does not exist | `stage2/40-session.sh` |
| Two accounts matter: `user` (uid 1000, the desktop) and `guest` (uid 1001, the Private session: home in RAM; `private cleanup` runs when that session ends and again after a crash at boot) | `stage2/84-private.sh`, `branding/private/private.py` |
| Small root helpers exist as socket-activated services: `/run/privos/<name>.sock`, `Accept=yes`, `SocketGroup`, `SocketMode=0660`, handler is `#!/usr/bin/python3 -I` with fd 0 = the connection, a time limit, peer uid checked with `SO_PEERCRED` as a second lock | `79-power`, `81-direct`, `83-gateway`, `90-wifi`, `91-clock`, `92-pkg`; `branding/gateway/handler.py` |
| No udisks, no polkit, no sudo. `mount` and `umount` lost their setuid bit on purpose (only `su`, `passwd`, `unix_chkpwd` keep it). systemd's own `mountfsd` and storage sockets are masked | `stage2/74-hardening.sh` |
| Kernel built in: FAT/VFAT, ISO 9660 (Joliet), ext4, FUSE, USB mass storage (UAS too), SD/MMC, loop, dm-crypt, Landlock, seccomp, user namespaces. Modules: exFAT, NTFS3, UDF, Btrfs, XFS, F2FS, HFS+. Not set: NBD, UBLK, USB gadget (so no block device that an unprivileged program can create) | `lfs/rootfs/boot/config-privos` |
| In the image: mount, umount, lsblk, blkid, findmnt, losetup, cryptsetup, e2fsck, mkfs.ext4, eject, fuser, sfdisk. **Missing**: fsck.fat, mkfs.fat, any exFAT or NTFS tool, ntfs-3g, lsof, partprobe | the image |
| The shell shows text as plain text (`textFormat: Text.PlainText` in `T.qml`), so a label cannot inject markup into the window | `branding/shell/T.qml` |
| The system journal is volatile (RAM) on the whole image (`Storage=volatile`); in the Private session the home, `/tmp` and logs are RAM too | `stage2/20-config.sh`, `private.py` header |

## 3. Threat model

What is protected: the system (root), the user's files and the running session, the key of an open vault (it is in the memory of the
Files helper), another account's data, and the availability of the machine.

| Who | What they can try | What stops it |
|---|---|---|
| **The stick** (hostile image) | Bugs in the file-system driver. Setuid files, device nodes, symlinks that point out of the stick. Names and labels full of `../`, spaces, `;`, control characters. A label chosen to look like another stick. A device that changes what it returns between two reads | The driver is chosen by the helper from a short list, one driver only. `nosuid,nodev,noexec,nosymfollow`. The label never becomes more than `[A-Za-z0-9._-]` in a directory name. Read-only first. No automount. **Not stopped: a bug in the driver itself** (section 9) |
| **A program running as the user** (malware, a hacked browser) | Calls the helper in ways the window never would: odd names, a path instead of a device, a system disk, someone else's mount, 1000 requests, an endless request line | Strict request validation (known keys, `^[a-z0-9]{1,16}$` for a device). No path or command is ever taken from a request. The helper decides eligibility itself. It can only unmount what it mounted for that same uid. Limits on connections, line size and time. What the program *can* do is what the user may do anyway: mount a stick read-only below its own directory |
| **Another account** (`guest` vs `user`) | See, unmount or remount the other's stick | Directory `/run/media/<name>` is `root:<that gid> 0750`; records carry the uid; unmount and remount check it |
| **A person at the port** (a programmable USB device) | Pretends to be a different disk, appears and disappears, shows the same device number as a stick that just left | Identity is the pair (device number, `diskseq`), a counter the kernel gives every plugged disk [V11]; the device is opened first and the checks are made on what was opened; everything is checked again after the mount |
| **Races** | Between "checked" and "mounted": swap the device, swap a directory for a symlink | Checks are made on open file descriptors, not on names; the directories the helper walks are root's and no one else may change them; the mount source and target are `/proc/self/fd/N` [V4, V14] |
| **The helper's own bugs** | It is root code that reads a line from a less trusted process | Tiny, no other program started, strict parser, a small capability set, a time limit, journal lines, tests with fuzzing (section 7), and an outside review before a release |

Out of scope, said once: a USB device can also pretend to be a keyboard; that is a different problem (and a different helper).

## 4. Options that were looked at

| | New root code | New software | Works for FAT / exFAT sticks | The file-system parser runs as | Possible now |
|---|---|---|---|---|---|
| **A. Socket helper** (this design) | about 400 lines of Python | none | yes (exFAT untested here) | kernel | yes |
| B. Mount inside a user + mount namespace, FUSE | small | FUSE drivers (exfat-fuse, ntfs-3g) and a FAT driver that does not exist in the image | no for FAT; the kernel refuses every block-device file system in a user namespace (checked on the host's kernel, not in the VM: vfat, ext4, iso9660, exfat, ntfs3, udf all "permission denied") | **the user** (better) | no |
| C. udisks2 + polkit (what other desktops do) | a big root daemon with a D-Bus API, polkit rules in JavaScript | glib, dbus, libblockdev, polkit, a JS engine, logind or an equivalent | yes | kernel | no: also needs logind sessions that this image does not have |
| D. setuid `mount` + `/etc/fstab` entries | none | none | no: fstab cannot name an unknown stick | kernel | no: setuid was removed on purpose |
| E. Do nothing | none | none | the user mounts as root by hand, in a terminal, and has to remember `nosuid,nodev,noexec` | kernel | yes, today |
| F. `systemd-mountfsd` | none | polkit, varlink clients | only disk images of the DDI kind | kernel | masked by the hardening |

A is the smallest thing that does the job with what the image has. B is the best answer to hostile sticks (the parser bug would
land in a user process, not in the kernel) and is the one to revisit if exFAT or NTFS drivers in user space ever get packaged; it
is not available today. E stays a legitimate answer: it is the current state, and it is why the Devices list says "not mounted".

## 5. The design

### 5.1 Parts

```
 Files window (QML)        privos-files backend (user)                        mount-handler (root, one process per request)
 +---------------+  JSON   +--------------------------------+  /run/privos/   +-----------------------------------------+
 | Devices list  | <-----> | LISTS devices: reads sysfs,    |  mount.sock     | checks again, opens, mounts, verifies,  |
 | click, eject  |  lines  | udev db, mountinfo (no root)   | --------------> | records, answers one JSON line          |
 +---------------+         | ASKS for mount / remount /     | <-------------- | mount(2), umount2(2), ioctl: no other   |
                           | unmount / eject                |   group         | program is started                      |
                           +--------------------------------+   mountctl      +--------------------+--------------------+
                                                                                                    |
                                                                                    /run/media/<user>/<name>   (root's directories)
```

| File (planned) | What |
|---|---|
| `lfs/branding/mount/mountlib.py` | the shared, pure logic: which devices are offered and why not, label to name, option strings, request checks. Used by the client **for display** and by the handler **for the decision**; no file or syscall access except through a `root` prefix and small functions, so the host tests can run it on a made-up `/sys`. Installed to `/usr/lib/privos/mount/` |
| `lfs/branding/mount/handler.py` | `/usr/lib/privos/mount-handler`, the root part |
| `lfs/branding/mount/client.py` | `privos-mount` (`list`, `mount`, `remount`, `unmount`, `eject`) for the terminal and the Files helper |
| `lfs/stage2/98-mount.sh` | group `mountctl`, `usermod -aG mountctl user` (and `guest`), units, `/run/media` rule, syntax checks (last in the config list, after `97-files.sh`) |
| `lfs/tools/mounttest.py`, `mountvmtest.py` | host and VM tests (section 7) |

### 5.2 Socket and units

Same shape as `91-clock.sh`:

```
privos-mount.socket   ListenStream=/run/privos/mount.sock  SocketGroup=mountctl  SocketMode=0660  Accept=yes  MaxConnections=4
privos-mount@.service ExecStart=/usr/lib/privos/mount-handler  StandardInput=socket  StandardOutput=socket  StandardError=journal
                      RuntimeMaxSec=300  NoNewPrivileges=yes  CapabilityBoundingSet=CAP_SYS_ADMIN CAP_CHOWN
                      RestrictAddressFamilies=AF_UNIX  SystemCallArchitectures=native  LockPersonality=yes  RestrictRealtime=yes
```

`RuntimeMaxSec` is long on purpose: unmounting a slow stick with much unwritten data can take minutes, and killing the handler during
that would be worse than waiting. The client gives up earlier and shows "still writing, please wait" while the handler goes on.

**What is deliberately not in the unit:** anything that makes a mount namespace or a device policy (`ProtectSystem=`, `PrivateTmp=`,
`PrivateMounts=`, `PrivateDevices=`, `ProtectKernelModules=` and friends). A mount made inside a service's own mount namespace does
not reach the user's session: checked, a mount made with `ProtectSystem=strict` was not visible outside, one from a plain service
was [V9]. `PrivateDevices=` would also hide `/dev/sda1`. Landlock is out as well: by the kernel's documentation a landlocked process may not change the mount topology, which includes
`mount(2)` (not tried here); it stays an option for a separate probing child, which needs no `mount`. The
capability set above is a starting point; each capability stays out unless the VM test fails without it, and a seccomp
`SystemCallFilter=` is built from a trace of that test, not from a guess.

### 5.3 The protocol

One request line (at most 4 KiB, read within 2 s), one answer line. Version 1.

```
-> {"v":1,"op":"mount","dev":"sda1","mode":"ro"}
<- {"ok":true,"id":"8:1@14","dev":"sda1","target":"/run/media/user/HOLIDAY","fs":"vfat","mode":"ro"}
-> {"v":1,"op":"remount","id":"8:1@14","mode":"rw"}
<- {"ok":true,"id":"8:1@14","mode":"rw"}
-> {"v":1,"op":"unmount","id":"8:1@14"}
<- {"ok":true}
-> {"v":1,"op":"eject","dev":"sda"}
<- {"ok":true,"removed":["sda"]}
<- {"ok":false,"error":"in-use"}
```

* `dev` is a kernel name, `^[a-z0-9]{1,16}$`. `id` is `<major>:<minor>@<diskseq>`: it names one mount of one plug-in of one disk and
  stays valid after the disk is gone (for cleaning up). Neither is ever used as a path.
* Unknown keys, wrong types, a missing `v`, a line without the end, NUL: `bad-request`. Nothing is guessed.
* **Errors are codes, never text from the stick or the kernel**: `bad-request`, `not-allowed` (the caller's uid), `no-such-device`,
  `not-offered` (with a `reason`: `not-removable`, `system-disk`, `no-fs`, `fs-unsupported`, `encrypted`, `unready`), `busy`,
  `changed`, `mount-failed` (with the errno name), `verify-failed`, `write-protected`, `not-ours`, `in-use`, `too-many`, `internal`.
* The root protocol has **no `list`**: the client builds the list itself (5.5, 5.10).
* Caller: `SO_PEERCRED` uid must be a real account with `1000 <= uid < 60000`; the group on the socket is the first lock.

### 5.4 Naming and directories

* `/run/media` is `root:root 0755`; `/run/media/<account>` is `root:<that account's group> 0750`; the mount point
  `/run/media/<account>/<name>` is `root:root 0755` and hidden by the mount. **The helper never walks a directory that the user owns
  or may write to**, so there is no symlink to swap [V20: the modes were read in the hostile-label run]. The root
  of the mounted file system belongs to the user because of the mount options (`uid=`, `gid=`), not because of the directory.
* The name comes from the label and is **made safe, not trusted**: decode udev's `ID_FS_LABEL_ENC`, replace every character outside
  `[A-Za-z0-9._-]` by `_`, strip leading `.` and `-`, cut to 32 characters, and if nothing is left use `disk-<kernel name>`. A taken
  name gets `-2`, `-3`, ... (at most 99, then `too-many`). Checked with labels `../../etc` (became `_.._etc`) and `a b;$(id)`
  (became `a_b___id_`) [V20]. Non-ASCII letters become `_` too: ugly for "Urlaubsfotos", safe for everything that sees the path.
  The window shows the real label separately, cleaned for display (no control or direction characters, 40 characters).
* Note that udev's own `ID_FS_LABEL` is **not** safe: it kept `../../etc` as it was [V20]. Only the `_ENC` form is escaped.
* `umask` is set explicitly and directories are chmod-ed after creation; the helper does not rely on the umask of its parent.

### 5.5 Which devices are offered

Decided by `mountlib` from sysfs, the udev database and `/proc/self/mountinfo`, in this order (the first "no" wins, and it is the
reason shown):

1. **Name** is `^[a-z0-9]+$` and `/sys/class/block/<name>` exists.
2. **Bus**: the parents of the *disk* (not the partition) in sysfs contain `usb`, or contain `mmc` and `device/type` is `SD`. Not
   the `removable` flag: a USB disk without it reported 0, and an SD card reports 0 [V1, V2]. Not `ID_BUS`: the SD card has none
   [V1]. `virtio` and an optical drive on the SATA bus were refused in the VM [V13]; NVMe, SATA disks, `loop`, `dm`, `md` and `zram` have no
   `usb` or `mmc` parent by construction and get their rows in the host tests.
3. **The disk is not the system's:** if any mount that is not one of the helper's own (not below `/run/media/`) lives on this disk,
   **no partition of that disk is offered** (the boot stick, a stick somebody mounted by hand). In the VM a foreign mount of one
   partition removed all its siblings from the list [V13]. For `dm`/`md` mounts the helper follows `slaves/` down to the
   disks. A mount can still be made by hand as root; the helper just does not add to it.
4. **A file system the helper knows** (`ID_FS_TYPE` from the udev database. udev, as root, already probes every stick with libblkid
   when it is plugged in, today and with or without this helper; the helper adds no probing of its own): a whole-disk node
   with a partition table is not mounted as a file system; `crypto_LUKS` is shown as "encrypted"; anything not on the list is
   "not supported" (the name shown comes from a fixed table, never from the stick).
5. **The udev database is ready** (`unready` otherwise: just ask again in a moment).
6. At request time only: **not in use**. `open(O_EXCL)` on the device must not give `EBUSY` [V5]. This is the kernel's own
   answer to "does anyone have this open or mounted", and it covers the whole disk too: with one partition mounted the whole-disk
   open said `EBUSY` [V23].

The client runs rules 1 to 5 to **show** the list and the reasons. The handler runs all six to **decide**. They share one module,
so the picture cannot drift from the decision.

### 5.6 What the handler does for `mount`

Every step names what it defends against. The order was run as a prototype in the VM (it is what produced V4, V5, V11, V14 and V20).

1. Read the line, check the caller (5.3), check the fields.
2. Take the lock `/run/privos/mount.lock` (`flock`) so that two requests cannot interleave, then **clean up** (5.8).
3. Resolve the name: `/sys/class/block/<name>/dev` gives the device number; the real path must lie under `/sys/devices/`. *(No client
   path is ever used.)*
4. Eligibility, rules 1 to 5 of 5.5. Pick the file system type from the udev database; it must be on the list (5.7).
5. **Busy probe:** `open("/dev/<name>", O_RDONLY|O_EXCL|O_NOFOLLOW)`, then close. `EBUSY` means "busy". *(The kernel would happily mount
   the same device a second time [V5]; this probe is what prevents it.)*
6. **Open again** without `O_EXCL` and keep the descriptor. `fstat`: it is a block device and `st_rdev` is the device number from
   step 3. `ioctl(BLKGETDISKSEQ)` on the descriptor must equal the `diskseq` in sysfs of the **whole disk** (a partition has no such
   file; its descriptor answers with the disk's number) [V11]. A mismatch is `changed`: the device was swapped after step 3.
7. **Write the record** `pending` (uid, device number, diskseq, file system, target, time) to `/run/privos/mount/`, atomically.
   *(A crash after the mount is then found and cleaned up, not forgotten.)*
8. Make the mount point (5.4), open it `O_PATH|O_DIRECTORY|O_NOFOLLOW`.
9. `mount(source="/proc/self/fd/<device>", target="/proc/self/fd/<directory>", type=<exactly one name>, flags, data)` [V4, V14]:
   * flags: `MS_NOSUID|MS_NODEV|MS_NOEXEC|MS_NOSYMFOLLOW`, plus `MS_RDONLY` unless the request said `rw` *and* the file system is
     writable in v1, plus `MS_NOATIME` for rw;
   * data: a fixed template per file system (5.7) with `uid=<caller>,gid=<caller's gid>` as numbers. **Never more than one file
     system type is tried**: every extra driver would parse the hostile image once more, and a wrong type was refused by the kernel
     by itself [V4];
   * the kernel loads a driver module on demand when it sees a type name [V8], which is why the list is the helper's own.
10. **Verify** what the kernel did, by reading `/proc/self/mountinfo` and `statfs`, not by trusting the return value: one entry for
    the target, the device number matches, the type matches, the four flags are there (and `ro` if asked), `f_type` is the magic of
    that file system [V6, V7], and the `diskseq` in sysfs is still the one from step 6. Any difference: unmount, remove the
    directory, answer `verify-failed`.
11. Mark the record `mounted`, write one journal line (5.9), answer.

`remount` repeats steps 1, 2, the record lookup (the uid must match) and the diskseq check, then calls `mount(MS_REMOUNT|<all four
flags again>, data)`. **The flags must be repeated:** a remount without them silently drops `nosuid,nodev,noexec,nosymfollow` [V15].
Writing to a stick that is write-protected (the SD card switch) answers `write-protected`.

### 5.7 File systems and options (version 1, to be decided)

| File system | Driver | Offered for | Options (always with the four flags) | What was checked |
|---|---|---|---|---|
| FAT12/16/32 | `vfat`, built in | read-only, read-write | `uid=,gid=,fmask=0177,dmask=0077,iocharset=utf8,errors=remount-ro` and for rw `flush,noatime` | mounted, read, written, remounted, pulled, power-off [V4, V15, V22, V24] |
| exFAT | `exfat`, module | read-only, read-write | `uid=,gid=,fmask=0177,dmask=0077,iocharset=utf8,errors=remount-ro` | module loads on demand [V8]; **not mounted: no fixture could be made here** |
| ISO 9660 | `iso9660`, built in | read-only | `iocharset=utf8,uid=,gid=,overriderockperm,mode=0400,dmode=0500` | [V19]: without `overriderockperm` a Rock Ridge file with mode 000 was unreadable |
| UDF | `udf`, module | read-only | `iocharset=utf8,uid=,gid=` | **not mounted** (no fixture) |
| ext4 | `ext4`, built in | read-only **only** | `ro,noload,errors=remount-ro` | [V17]: **`ro` alone writes to the stick** when the journal needs recovery (it replays it); `ro,noload` did not change the image. A fresh ext4 stick is `root`-owned, so the user could not write to it anyway |
| NTFS | `ntfs3`, module | **not in v1** | (read-only, if the owner wants it) | module loads [V8]; large recent bug history; the owner's call |
| everything else (Btrfs, XFS, F2FS, HFS+, ...) | | never | | the helper does not ask for them, so their modules are not loaded because of a stick |

Why `fmask=0177`: nothing on a stick should become executable by the file mode, and `noexec` is a second layer, not the only
one (an interpreter still runs a script that is passed to it; `noexec` does not prevent that).

### 5.8 Unmount, eject, stale mounts, shutdown

* **Unmount:** the record for `id` must exist and carry the caller's uid (else `not-ours`; **the helper never touches a mount it did
  not make**). `umount2(path, UMOUNT_NOFOLLOW)`, **no `MNT_FORCE`, no `MNT_DETACH`**. A program of the user standing in the
  mount gave `EBUSY` [V16] and the answer is `in-use`: a lazy detach would "unmount" while files are still open and let the
  window say "safe to remove" when it is not. Then `rmdir` the mount point and drop the record.
* **Eject** (a disk, e.g. `sda`): all mounts of its partitions must be the caller's; unmount each (stop at the first `in-use`
  and report what is left), `sync`, check that `open(O_EXCL)` on the whole disk now works [V23], then write `1` to
  `/sys/block/<disk>/device/delete`; the disk then disappears from sysfs [V23]. (An SD card has no SCSI device behind it; there the unmount and
  `sync` would be all. That was not tried.) The window says "you can pull it now" only after `ok`.
* **Pulled without eject:** the mount stays in the table with I/O errors [V10], and a plain unmount of it works [V10]. The
  record says (device number, diskseq): when that device number is gone from sysfs, or its `diskseq` is another, the mount is
  stale, and the next request (any request, under the lock) unmounts it and removes the directory [V21]. An optional udev rule
  (`ACTION=="remove"`, a block disk) can start the same clean-up at once, so that a dead folder does not stay in the window.
  *(What the test showed and what it did not: the same stick came back under a **new** name and number, `sdj` instead of `sda`
  (probably because the stale mount still held the old disk), and `diskseq` 14 became 23. A reuse of the old device number,
  the case that `diskseq` is there for, could not be provoked. It costs one comparison.)*
* **What a pull costs a stick:** pulled while mounted read-write, the FAT volume stayed marked "dirty" (boot sector byte 0x41 is
  `01`), a later mount does not clear that, and `fsck.fat` complains until somebody repairs it [V22]. This is the reason for
  read-only first, for `flush` on FAT, and for an eject button that says when it is safe.
* **Shutdown needs nothing:** a stick mounted read-write and written without `sync` or `flush`, then `poweroff`: the file was on the
  stick afterwards, the dirty flag was `00` and `fsck.fat` found nothing [V24]. systemd's shutdown unmounts what is mounted.
* **Private session:** `private cleanup` (root) kills what the guest started and unmounts its home; it gets one more line that
  asks the handler (`mount-handler --release-user guest`, a root-only command line mode, not reachable through the socket) to
  unmount that account's sticks, after the kill so that they are not busy. The boot-time clean-up needs nothing: mounts are gone
  after a boot.

### 5.9 State, limits and logging

* **State** is a file per mount in `/run/privos/mount/` (root-only, RAM, gone at boot), written atomically, `pending` before the
  mount and `mounted` after. A mount below `/run/media/<name>/` without a record is **never touched**; a record without a mount is
  forgotten; a `pending` record whose mount exists is checked against the same rules as step 10 and adopted.
* **Limits:** 4 connections, 8 mounts per account, a 4 KiB line read within 2 s, 300 s per request.
* **Journal:** one line per request: uid, kernel name, file system, result code. **No label and no UUID** (they name the stick, and
  log excerpts get pasted into bug reports). The journal is RAM on this image (`Storage=volatile`).
* **No external program is started.** The helper reads the udev database file and sysfs itself, and calls `mount`, `umount2`,
  `ioctl`, `syncfs` through `ctypes`. The `mount` program would add `/etc/fstab`, `mount.<type>` helpers and an option parser that
  takes the caller's strings.

### 5.10 What the user sees (Files)

* `privos_files/backend.py` gets the shared list in place of `lsblk` (it falls back to today's behaviour if the module is missing),
  and the commands `mount`, `remount`, `unmount`, `eject`, which talk to the socket and return the answer code. If the user is not
  in `mountctl` or the socket is missing: "Mounting is not set up on this system", as now.
* The Devices entry: name (label, or "USB stick 15 GB"), file system, state. Click on an offered stick: mount read-only and open it
  like a folder (it is an ordinary "open" path, `/run/media/<user>/<name>`; `lsblk` shows its mount point [V7]). A button
  *Allow writing* in the status bar remounts it. An eject button next to a mounted device.
* Copying into a read-only stick says so and offers *Allow writing*. Moving from the vault to a stick keeps the existing
  confirmation (what leaves the vault is not encrypted any more).
* Texts (German, to be added to `I18n.qml`): "Einbinden", "Sicher entfernen", "Schreiben erlauben", "Der Stick wird noch benutzt:
  schliesse Programme und Ordner, die seine Dateien zeigen.", "Der Stick ist verschluesselt (noch nicht unterstuetzt).", "Dateisystem
  nicht unterstuetzt.", "Schreibe noch Daten ... bitte warten.", "Du kannst den Stick jetzt abziehen." (real umlauts in the file).
* Boxed apps (`privos-box`) and Flatpak apps see a stick only if their sandbox lets them see `/run/media/<user>`; this design does not
  change that.

## 6. Install plan

* `stage2/98-mount.sh` (new, last in the `config` list): `getent group mountctl || groupadd -r mountctl`; `usermod -aG mountctl user`
  and `guest`; install `handler.py`, `client.py`, `mountlib.py`; the two units; `systemctl enable privos-mount.socket`; `python3 -I -c
  "import ast..."` on every file; assert there is no setuid or world-writable file and no `__pycache__`.
* `private.py`: the one extra line from 5.8.
* Docs when it is built: `docs/FILES.md` (the USB paragraph becomes real), `docs/SECURITY.md` (a section "USB sticks and SD cards", what
  is protected and what is not), `vault/DESIGN.md` 8 (4), `docs/BUILDING.md` (the new tests). This file stays here and is not a page of the
  website while the feature does not exist.
* `lfs/tools/release.py check` scans `lfs/branding/**`: no host names, accounts or paths of the author in anything written.

## 7. Tests

**Host, no root, no VM (`mounttest.py`)**, on a made-up `/sys`, `/run/udev/data` and `mountinfo` in a temporary directory:

* The eligibility table: every kind of device from Appendix A (USB stick with and without the removable flag, SD card, partition,
  bare file system on a whole disk, partitioned disk, virtio, SATA, NVMe, optical drive, loop, `dm` on top of a USB partition, a
  foreign mount of a sibling, the boot stick) with the expected offered/refused and reason.
* Name making: a table of hostile labels and 100,000 random ones (control characters, NUL, `..`, `/`, very long, right-to-left
  marks, emoji, invalid UTF-8): the result always matches `^[A-Za-z0-9_][A-Za-z0-9._-]{0,31}$` and is never `.` or `..`.
* Option strings per file system: the four flags and a type from the list in every case; no byte of the label or any other text of
  the stick in any option.
* The request parser: random JSON, wrong types, huge numbers, deep nesting, NUL, a missing newline, 1 MiB lines: always `bad-request`,
  never an exception.
* The routine of 5.6 against a **recording stand-in for the syscalls**: it asserts the exact arguments of every `mount`, `umount2`
  and `ioctl` call, that no call ever has a path from the request, that the order is the order above, that a failed verify
  unmounts, that a crash between steps 7 and 11 is cleaned up by the next request, and that two requests at once are serialised.
* Unmount authority: another uid, a mount without a record, a mount of the helper of a disk that is gone.
* Nothing in a test mounts anything or touches a real device; paths it deletes lie in its own temporary directory.

**VM (`mountvmtest.py`, through `vmslot.sh`)**, the matrix of Appendix A as real checks with emulated sticks: mount, read, remount,
unmount, eject for FAT, ext4, ISO; the SD card; the refusals (virtio disk, optical drive, loop, `dm`, the sibling of a foreign mount,
the system disk **as a USB disk** to prove the boot-stick rule); hostile labels; `ro` versus `ro,noload`; symlinks; pull while
mounted and clean-up; replug; two accounts (the guest cannot see, unmount or remount the user's mounts); a busy unmount; 20 requests at
once; `kill -9` of the handler between mount and answer; shutdown with a mounted stick; journal lines hold no label and no UUID;
the unit's hardening directives one by one.

**What cannot be tested here:** exFAT, NTFS and UDF mounts (no `mkfs.exfat`, `mkntfs` or `mkudffs` on the host or in the image).
Either a small image maker for exFAT goes into the tests (the format is documented, about 200 lines, and the kernel driver checks
the result), or the owner supplies a small test stick image; or v1 ships without them. A real stick and a real SD reader are the
owner's part (A.3).

## 8. Stages

| Stage | What | Needs the owner's go | Done when |
|---|---|---|---|
| **A** | `mountlib.py` and its host tests; the Devices list in Files built on it, with the real reasons ("exFAT: not supported yet", "encrypted", "has a mount from somewhere else"). No root, no socket, no mount | no: it adds no privilege and the list is better in itself | `mounttest.py` green, the window shows reasons, nothing else changed |
| **B** | handler, client, units, `98-mount.sh`, the VM test, the unit hardening; docs; **an outside look at the handler** | **yes** (root code that an attacker's stick talks to) | the VM matrix green, fuzzing run, the review done or the feature marked experimental in the docs |
| **C** | the buttons and strings in Files, the `private.py` line, preview pictures | after B | the window flow on an image, German pictures looked at |
| D, later | the udev clean-up rule, LUKS `unlock`, a notification when a stick appears, the exFAT image maker, a user-space driver (B of section 4) | each its own decision | |

## 9. Honest limits

* **The kernel's file-system code is the attack surface.** A crafted stick can crash the machine or, with a bug, run code in the kernel.
  Read-only first, one driver, a short list, no automount, `nosuid,nodev,noexec,nosymfollow` reduce how often and how much that code
  runs; they do not remove the risk. exFAT, NTFS3 and UDF could not be mounted in the tests here at all
  (no fixtures), so they have had the least testing of the list.
* **The helper is root code and has had no review.** It is small on purpose. Until somebody outside this project has read it, it
  should be called experimental in the docs. A compromised helper is a compromised system: it needs `CAP_SYS_ADMIN`.
* **What comes off a stick is untrusted.** `noexec` does not stop a script that is handed to an interpreter; a document, a picture or a
  PDF from a stick is parsed by whatever opens it. The vault does not change that.
* **Read-only is not "never written" unless it says `noload` (ext4)** [V17]. FAT, ISO and UDF do not write when mounted read-only.
* **Pulling a stick without ejecting can damage it** [V22], and a cheap stick may hold data in its own cache after the unmount.
* **A person with a programmable USB device** can show anything the kernel will accept as a disk, change it between reads and appear
  and disappear. The identity checks make the helper fail closed; they do not make a hostile device harmless.
* **Everything here was seen on emulated devices.** Real sticks have quirks (UAS, odd `removable` flags, write-protect switches, slow
  flash). See A.3.
* **No fsck, no virus scanning, no quota, no per-file permissions on FAT:** everything on a FAT or exFAT stick belongs to the user that
  mounted it.

## 10. Questions that came up and the answers

* *Why not just let the Files helper run `mount` through `su`?* It would need root's password in a program that runs as the user.
* *Why a root helper at all if listing needs none?* Only `mount(2)` needs `CAP_SYS_ADMIN`. Everything else was made unprivileged on
  purpose, so that the root part stays small.
* *Why `/proc/self/fd/N` as the mount source?* It ties the mount to the device that was checked. The cosmetic cost is that `findmnt`
  shows `/proc/self/fd/4` as the source [V7]; the device number in `mountinfo` is what the helper and `lsblk` use.
* *Why not allow ext4 sticks to be written?* A fresh ext4 stick is owned by root and the on-disk owners are the other machine's;
  the user could not write to it, and a writable mount that honours on-disk owners is not what a file manager should offer.
* *Does `nosymfollow` matter?* Yes for ext4 and ISO sticks: without it a link on the stick to a file of the user was followed, with it
  the link gave an error and a link to a folder was not entered [V18]. FAT and exFAT have no symlinks.

## 11. Decisions for the owner (the default comes first)

1. **Build it?** Stage A now (nothing privileged), stages B and C after this has been read. The alternative is E: leave "not mounted".
2. **Read-only first, "Allow writing" on request** (default) or read-write at once. Read-only protects the kernel's write paths and
   the stick; read-write at once is what most people expect.
3. **File systems in v1:** FAT, exFAT, ISO 9660, UDF (read-only), ext4 (read-only, `noload`); **no NTFS** (default). Decide with the
   sticks that are really used in mind: if they are exFAT, v1 needs a test fixture for it (7).
4. **The Private session (guest) may mount sticks**, with the clean-up at the session's end (default). Alternative: only `user`.
5. **Eject** = unmount, `sync`, delete the SCSI device (default); alternative: unmount and `sync` only.
6. **Encrypted sticks:** later (default), then as an `unlock` request.
7. **exFAT/NTFS/UDF test fixtures:** an exFAT image maker in the tests (default, if exFAT is in v1) or a stick image from the owner.
8. **A notification when a stick is plugged in:** later (default). A separate small thing: a udev event to the shell.
9. **An outside review before a release that contains stage B** (strongly recommended), or call it experimental.

## Appendix A: what was run, and what was not

### A.1 How

A reflink copy of a development image (`privos-dev-flatpak-6`), kernel 7.1.8-privos, booted through `vmslot.sh`, 2 GB, 2 CPUs; USB
sticks as `qemu-xhci` + `usb-storage` (hot-plugged and removed with the QEMU monitor), an SD card as `sdhci-pci` + `sd-card`.
Fixtures made on the host without root: MBR + FAT32 (`mkfs.vfat --offset`, `mcopy`), bare ext4 (`mke2fs -d`, one with the
"needs recovery" flag set by `debugfs`, ones with hostile labels, one with symlinks), ISO 9660 + Rock Ridge (`xorriso`), a stick with two
FAT16 partitions. The probe scripts (a prototype of the routine in 5.6 and the driver) are kept with the session notes, **not in the
repository**; they become the VM test of stage B. The image copy and the fixtures were thrown away.

### A.2 Results

| # | Result |
|---|---|
| V1 | Bus by the parents of the **disk** in sysfs: a USB stick is `scsi < usb < pci` and has `ID_BUS=usb` in the udev database; the SD card is `mmc < mmc_host < pci` with `device/type` = `SD` and **no** `ID_BUS`; the system disk is `virtio < pci`; the CD-ROM is `scsi < pci` |
| V2 | The `removable` flag is not reliable: a USB stick created without it reported `0`, the SD card reports `0` |
| V3 | `/dev/sd*` and `/dev/mmcblk*` are `root:disk 0660`; the desktop user (not in `disk`) gets "Permission denied" |
| V4 | `mount(2)` with the source `/proc/self/fd/N` works for vfat, ext4, iso9660 and on the SD card; the kernel refuses a wrong type (an ext4 stick as `vfat`: `EINVAL`, "bogus number of reserved sectors" in the log: the driver did read the image) |
| V5 | `open(O_EXCL)` on a device: fine when unused, `EBUSY` while mounted. **The kernel does not stop a second mount of the same device at another place** (it shares the superblock), so the helper must refuse by that probe |
| V6 | `statfs` `f_type` matches the driver: vfat `0x4d44`, ext4 `0xef53`, iso9660 `0x9660` |
| V7 | `mountinfo` gives the device number, type and flags; its source column reads `/proc/self/fd/4`; `lsblk` still shows the mount point (`sda1  /run/media/user/HOLIDAY`); `findmnt` shows `/proc/self/fd/4` as source |
| V8 | The kernel loads file-system modules when a mount asks for the type: `exfat`, `ntfs3`, `udf`, `xfs`, `f2fs`, `hfsplus`, `btrfs` were not loaded before and were afterwards |
| V9 | A mount made by a transient service is visible in the session; one made by a service with `ProtectSystem=strict` is not |
| V10 | A stick pulled while mounted: the mount stays in the table, the log shows I/O errors, `ls` shows nothing; a plain `umount2(path, 0)` of it works |
| V11 | `diskseq`: sysfs has it on the **whole-disk node only**; `ioctl(BLKGETDISKSEQ)` on a partition's descriptor returns the disk's (14, 14, 14; two partitions of one disk: 18, 18). Found because the first prototype read it from the partition and refused every mount |
| V12 | The unprivileged user can read the udev database file (`/run/udev/data/b8:1`: `ID_BUS`, `ID_FS_TYPE`, `ID_FS_LABEL_ENC`, `ID_FS_UUID`, ...), `/sys/class/block/*/dev`, `/sys/block/*/diskseq` and `/proc/self/mountinfo`, but not the device. So the list needs no helper |
| V13 | Eligibility (prototype): USB stick partitions and bare file systems and the SD partition **offered**; a partitioned or empty disk node refused (`no file system`); `vda*` refused (`virtio`); `sr0` refused (`scsi < pci`); with a foreign mount of `sde1`, **`sde`, `sde1` and `sde2` were all refused**; after it was unmounted both partitions could be mounted by the helper |
| V14 | A mount whose **target** is `/proc/self/fd/<directory fd>` works; the flags `nosuid,nodev,noexec,nosymfollow` are accepted by this kernel and show in `mountinfo`; the FAT root is owned by the user (`uid=`) and `dmask=0077` makes it `drwx------` |
| V15 | Remount: `ro` to `rw` and back works; repeating the flags keeps them; **a remount without them gave `rw,relatime`**, the protections were gone |
| V16 | `umount2(path, 0)` with a program of the user inside the mount: `EBUSY`; after it ended: ok |
| V17 | ext4 with "needs recovery": mounted `ro` the kernel logged "recovery required on readonly filesystem / write access will be enabled during recovery / recovery complete" and **the stick's image changed**; with `ro,noload` ("ro without journal") the image was byte-identical afterwards |
| V18 | Symlinks on an ext4 stick: with `nosymfollow` a link to a file gave "Too many levels of symbolic links" and a link to a folder was listed as a link, not entered; after a remount without the flag both were followed (the content of `/etc/hostname` and a listing of `/etc`) |
| V19 | ISO 9660 with Rock Ridge: a file with mode 000 gave "Permission denied" with plain options; with `overriderockperm,mode=0400,dmode=0500,uid=,gid=` all files were readable and owned by the user |
| V20 | Labels `../../etc` and `a b;$(id)`: udev's `ID_FS_LABEL` had `../../etc` verbatim (and `a_b;$(id)`); only `ID_FS_LABEL_ENC` is escaped. The helper-style naming gave `/run/media/user/_.._etc` and `/run/media/user/a_b___id_`, `/etc` was untouched, `/run/media` was `root:root 755` and `/run/media/user` `root:user 750`, the directories were empty again after the unmounts |
| V21 | Pull while read-write mounted, then the same stick again: new name `sdj`, device number `8:145`, `diskseq` 23 (was 14, `sda1`); the stale mount of `8:1` was still listed; sysfs of `8:1` was gone; the clean-up found it, unmounted it (`ok`), removed the directory; a new mount of the new device worked. The old device number was **not** reused (probably because the stale mount still held the old disk) |
| V22 | The stick pulled while read-write mounted kept the FAT dirty flag (boot sector byte 0x41 `01`; the backup boot sector had `00`); mounting it again read-write did not clear it; `fsck.fat -n` reported the difference. The stick of V24 had `00` |
| V23 | Whole-disk `open(O_EXCL)`: `EBUSY` while a partition was mounted, fine after the unmount; writing `1` to `/sys/block/sda/device/delete` removed the disk from sysfs |
| V24 | `poweroff` with a stick mounted read-write without `flush`, with a file just written and no `sync`: the file was on the stick, the dirty flag was `00`, `fsck.fat -n` found nothing |

### A.3 Not checked

* **exFAT, NTFS3, UDF mounts** (no fixtures); only that their modules load [V8].
* **A real stick, a real card reader**: UAS and other quirks, odd `removable` values, SD write-protect (`write-protected` is designed, not seen), speed,
  large devices (a 2 TB exFAT may take long to mount), power draw.
* **The unit with its hardening directives** (capability set, `NoNewPrivileges`, a seccomp filter): the prototype ran as a root
  shell, not as `mount-handler` under systemd.
* **Races** that the design closes by construction but that were not provoked: the device swapped between the checks, a device
  number reused while a stale mount exists [V21], unplugging in the middle of `mount(2)`.
* **Concurrency** (two requests at once), `kill -9` between mount and answer, `private cleanup`, the Files window with the buttons.
* **The Devices list code** in Files and its German strings (nothing of it was changed).
* **`lsblk` as the real listing source on an image with a real stick**: seen in the VM with emulated devices only [V7].
