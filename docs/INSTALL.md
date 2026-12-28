# Installing PrivOS

PrivOS starts from a USB stick (or a virtual disk) and can then install itself on the disk of your computer. You can also just
use it from the stick. Nothing is changed on your computer until the last page of the installer says so.

## What you need

- A 64-bit PC (Intel or AMD) with **UEFI or the old BIOS**. Some firmware calls the old mode "CSM" or "Legacy". (A few old computers that
  have only the BIOS may need one small change to the stick: see *The boot flag of the stick* below.)
- **Secure Boot must be off.** PrivOS' boot loader is not signed yet. *Careful with Windows:* when you turn Secure Boot off, Windows
  with BitLocker (also "device encryption") may ask for its recovery key at the next start. Have the key ready first.
- At least **2 GB of RAM** (the desktop itself needs about 440 MB). 4 GB or more is comfortable.
- A USB stick of **8 GB or more** (everything on it is erased). To *install*: a disk of at least **10 GiB**, or, next to other systems,
  8 GiB or more of free space on a disk.

## 1. Get the image and check it

A release has these files (the names carry the version):

| File | What |
|---|---|
| `privos-VERSION-x86_64.img.zst` | the disk image (BIOS and UEFI in one), packed with zstd (`zstd -d` unpacks it) |
| `privos-VERSION-build-tree.tar.zst` | the build tree: the recipes, scripts and configuration the image was built from |
| `sources/` | every source archive of what is in the image (see `THIRD-PARTY.md`) |
| `SHA256SUMS` | the checksums of all the files of the release (`SHA256SUMS.asc`, when the release is signed) |

Check the download (Linux, macOS, Windows with a unix shell):

```bash
sha256sum -c SHA256SUMS --ignore-missing
```

## 2. Write it to a USB stick

**On Linux**, the image comes with its own tool, which only offers sticks (never your system disk), checks the checksum, shows what
it is going to erase and asks you to type the name of the stick:

```bash
sudo python3 privos-flash privos-VERSION-x86_64.img.zst         # the tool is in the repository: lfs/branding/bin/privos-flash
```

Everything else works too, as long as the image is written *as it is* ("DD mode", not "ISO mode"):

- **Windows:** [Rufus](https://rufus.ie) (choose "DD Image" when it asks) or balenaEtcher. Unpack the `.zst` first (7-Zip 24+ can).
- **macOS:** balenaEtcher, or `zstd -dc privos-VERSION-x86_64.img.zst | sudo dd of=/dev/rdiskN bs=4m` (find N with `diskutil list`).
- **Linux without the tool:** `zstd -dc privos-VERSION-x86_64.img.zst | sudo dd of=/dev/sdX bs=4M conv=fsync status=progress`
  (**check X twice**: dd writes where you tell it).

The first start grows the system to the whole stick.

## 3. Start from the stick

Switch the computer on and open the **boot menu** (usually F12, F11, F10, F9 or Esc; Option on a Mac; some laptops Fn+F12). Pick the stick.
If it appears twice, once as "UEFI: ..." and once without, take the UEFI one on a UEFI computer.

PrivOS shows a loading screen and, on the very first start, asks you to choose the passwords of `root` and of `user` (nothing is set for
you, there are no default passwords). Then the **start screen** appears with its cards:

| Card | |
|---|---|
| Desktop | the desktop; everything goes through Tor |
| Terminal | the text console |
| Gateway | the desktop, with a control centre in which you choose which apps go through Tor and which do not |
| Private | a guest desktop that lives in RAM only; everything is gone when you leave it |
| **Install** | installs PrivOS on a disk of this computer |

Move with the arrow keys, Enter starts a card.

**If the screen stays black or garbled:** restart and, in the boot menu (hold Shift, or press Esc, while the PrivOS menu shows), choose
*PrivOS (safe graphics)*. It uses the simple screen of the firmware instead of the graphics driver. PrivOS also switches to it by itself
once, when it finds a graphics card but no picture. After it is up, `privos-hwinfo -o report.txt` writes a report of your hardware (no
serial numbers, no addresses, no names; you decide whom to send it to).

## 4. Install

Choose **Install** on the start screen. The installer asks, one page at a time (Esc goes back):

1. **Language** of the installed system, **keyboard layout** (it works right away, so you type the passwords with it), **time zone**.
2. **Disk.** You see what is on each disk. The disk of the stick itself is never offered.
3. **How:**
   - *Erase the whole disk* - PrivOS gets all of it.
   - *Install next to the other systems* - uses the biggest free area (at least 8 GiB, and a little more if the disk has no EFI partition yet) of a
     disk that already has a modern (GPT) partition table; **the other partitions are not touched**. Make room first, for example by shrinking the Windows partition in Windows
     (Disk Management > Shrink Volume).
   - *Partition by hand* - you make the partitions in `cfdisk` and then say which one is root, EFI, home and swap, and what is formatted.
4. **Disk encryption** (with *erase the whole disk* and with *next to the other systems*, not with *partition by hand*). The system is
   encrypted with LUKS2 (aes-xts-plain64), and you choose what opens it at every start, before PrivOS boots:
   - *a passphrase*, which you type. **If you forget it, the data is gone.**
   - *a USB stick as the key*. PrivOS starts only while this stick is plugged in, and there is nothing to type.
   - *a USB stick and a passphrase*. Every start needs both.

   With a stick you also get an **emergency code**. Everything about that: *The key stick* below. The small `/boot` partition stays
   unencrypted (it holds the kernel and the boot loader, nothing private). With encryption there is no swap partition (it would leak
   what the memory held); the system uses compressed RAM as swap.
5. **Computer name**, and the **passwords of root and user** (6 characters or more; the disk passphrase needs 8).
6. A **summary**. Nothing has been changed until you press Y here.

It takes a few minutes. When it says *PrivOS is installed*, take the installation stick out and restart (a key stick stays in).

From a text console the same questions are asked by `privos-install text`.

### Next to Windows

- In Windows, switch off **Fast Startup** and hibernation (`powercfg /h off`), or Windows leaves its disk "dirty".
- Shrink the Windows partition (Disk Management), leave the space *unallocated*.
- Install PrivOS with "Install next to the other systems". The Windows boot manager is found and put into the PrivOS boot menu;
  the existing EFI partition is shared, and Windows' own files in it are left alone. The same goes for a Linux on the same EFI partition
  that starts with systemd-boot or with its own GRUB.
- The installer puts its boot entry *PrivOS* first in the firmware's boot order, reads the order back and says on its last page where the
  entry ended up. Some firmware sorts the entries again by itself at the next start, so the other system can still come first: see the
  table at the end.
- Windows keeps the *local* time in the hardware clock, Linux keeps UTC, so after one of them has run the other shows the wrong time.
  In PrivOS: **Settings > Language and time > "Hardware clock in local time"** (choose your time zone first). Do it once.

### What the installed system looks like

A GPT disk with a 1 MiB BIOS-boot partition, a 512 MiB EFI partition, the root partition (and `/boot` as its own partition with
encryption). GRUB is installed for UEFI (with the fallback path `EFI/BOOT/BOOTX64.EFI`, so it also starts when the firmware forgets
its boot entries) and for BIOS. The menu: *PrivOS*, *safe graphics*, *text console*, *rescue*, *UEFI firmware settings*, and the other
systems that were found. It is hidden while PrivOS is the only system (hold Shift or press Esc to show it).

## The key stick

A USB stick (or a memory card) can be the key of the encrypted disk. Without it the computer shows a question instead of PrivOS, and the disk
cannot be read, not in another computer either.

**When you install.** Choose *Encrypt, with a USB stick as the key*, or *with a USB stick and a passphrase*, and plug the stick in: it shows
up in the list by itself. It cannot be the stick you install from. The files on it can stay: the key is 96 bytes in the free gap before the
first partition, where no file system has anything. Only a stick without such a gap has to be erased; the page says so and asks first. The
stick can go on being used for files, and one stick can be the key of several computers. Formatting it anew destroys the key.

**The emergency code** (six groups of four letters and digits) is shown once while you install, and you type two of its groups to prove that
your note is right. It opens the disk when the stick is lost or broken. Keep the note, and not next to the computer. It is an ordinary LUKS
passphrase, typed with the hyphens: any Linux with `cryptsetup` opens the disk with it. **If the stick and the code are both gone, the data is
gone.** Nobody can help then.

**At the start.** With the stick in, PrivOS starts without a question (or asks for the passphrase, when both are needed). Without it:
*Plug in the key stick*, and as soon as you do, the start goes on; or you type the emergency code. The question speaks the language and uses the
keyboard layout that you chose for the installation. *Tab* shows what you type. After the start the stick is not needed any more and can be
pulled out.

**In the settings** (*Privacy and security > Key of the disk*; every change takes root's password, and something that opens the disk now):

- what opens the disk, and which stick is plugged in;
- *Another key stick*: make a spare one now and keep it somewhere else;
- a lost stick is removed from the list, and then it opens nothing any more, also when somebody finds it;
- a new emergency code: the old one counts until you have written down the new one;
- a system that was installed with a passphrase can get a key stick later. Make an emergency code, then remove the passphrase, if PrivOS should
  start only with the stick;
- *When the key stick is pulled out*: nothing (that is how it comes), lock the screen, or switch off. While another key stick of this computer is
  still plugged in nothing happens. The Private session has no lock screen: there only *switch off* does something.

**What it does and what it does not:**

- A key can be copied, like every file: whoever has the stick for a minute can make another one. If that worries you, take the stick *and* a
  passphrase, and remove a stick that was out of your hands.
- A running computer is open, stick or not. The disk is closed when it is switched off, not when it sleeps.
- Only PrivOS needs the stick. Windows, or another system on the same computer, starts as before.
- `/boot` can be read and changed by somebody who has the computer, as with every encrypted disk ("evil maid", see [SECURITY.md](SECURITY.md)).
- A stick that computers can be started from (an installation stick, for instance) may be started instead of PrivOS. The installer says so.
  Take another one, or put PrivOS first in the boot order of the firmware. An old BIOS may stop at any stick that was formatted elsewhere:
  then let the installer erase it, or put the disk first.
- There is no trick to *require* the stick in the firmware: somebody with the computer can always erase the disk and install something else.
  They only cannot read what was on it.

## In a virtual machine

- Attach the image as the disk of the VM (virtio, NVMe, SATA and USB disks all work; UEFI or BIOS firmware both work).
- To install, give the VM a second, empty disk of 12 GiB or more and choose *Install* in it.
- Give it 2 GB of RAM or more, and a graphics device (`virtio-gpu`, `qxl` or the standard VGA; in QEMU `-vga std` is in every build). For two screens in QEMU:
  `-device virtio-gpu-pci,max_outputs=2`. Some distributions ship QEMU's graphics devices as separate packages, and QEMU says "not a valid device model name" when one is missing (on Arch Linux: `qemu-hw-display-virtio-gpu-pci`, `qemu-hw-display-virtio-vga`, `qemu-hw-display-qxl`).
- **Keep your own copy of the image** and run that: a rebuild replaces the file.

## When something does not work

| Problem | Try |
|---|---|
| The stick does not show in the boot menu | write it again in DD mode (not "ISO mode"); try another USB port (a USB 2 port helps); look for *Fast Boot*, *CSM* and *USB boot* in the firmware settings. **If the stick was made from the image 0.1.0-rc1**: that image has a boot flag that some UEFI firmware does not accept (EDK2-based code from before July 2021, which some current BIOS versions still contain); it then ignores the whole stick. Write the stick again with the `privos-flash` of release 0.1.0-rc2 or later (it clears the flag after it has checked what it wrote), or repair the stick you have: `sudo parted /dev/sdX disk_set pmbr_boot off` (or `sudo python3 clear-pmbr-flag.py /dev/sdX`, in `lfs/tools/`; both clear that flag). Images after 0.1.0-rc1 do not have it. |
| Only the legacy BIOS (no UEFI) of a very old computer, and it says "no bootable device" | see *The boot flag of the stick* below |
| After the installation another system starts first | The firmware keeps the boot order, and some firmware sorts the entries again by itself, so PrivOS can end up behind another system although the installer put it first (the last page of the installer says where the entry stood when it was written). Pick *PrivOS* once in the firmware's boot menu (often F11, F12 or Esc right after switching on), or change the order in the firmware settings. From another Linux that has `efibootmgr` (PrivOS does not ship it): `sudo efibootmgr` lists the entries and the order, `sudo efibootmgr -n 0000` starts the entry 0000 once at the next start, `sudo efibootmgr -o 0000,0001` sets the order for good (take the numbers `efibootmgr` shows for *PrivOS* and the others). |
| "Secure Boot violation" | turn Secure Boot off in the firmware settings |
| Black screen after the logo | *PrivOS (safe graphics)* in the boot menu |
| No sound, no Wi-Fi, no touchpad | `privos-hwinfo` tells which driver took which device and which firmware is missing; see `HARDWARE.md` |
| Forgot the passwords | Anyone who holds an unencrypted disk can reset them: boot the stick, open `Terminal`, mount the disk and run `chpasswd -R /mnt`. On an encrypted disk this needs the passphrase - that is what the encryption is for. |
| Boot problem after the installation | choose *PrivOS (rescue shell)* in the boot menu (it asks for root's password); with an encrypted disk the passphrase comes first. If the initramfs cannot find the root disk it opens a shell of its own, where `exit` tries again. |

### The boot flag of the stick

A GPT disk starts with a *protective MBR*, a table for programs that do not know GPT. Its one entry can carry a "boot" flag, and
computers disagree about it:

- **Older UEFI firmware** (EDK2-based code from before July 2021, which some vendors still ship in current BIOS versions) ignores a GPT disk
  whose protective entry has the flag. The UEFI specification says the flag must be ignored, but this firmware does not: it finds no EFI partition on the stick and
  does not list it in the boot menu. The image 0.1.0-rc1 had the flag set, and on a real PC it was missing from the boot menu for that
  reason. QEMU's firmware is newer, so no test in a virtual machine could show it. (A stick from that image that has been started once
  is fine again: on a stick that is bigger than the image, the first start grows the root partition and rewrites the partition table, and
  that clears the flag. Where the stick is not listed, that first start never happens.)
- **A few old computers with only the legacy BIOS** refuse to start from a GPT disk that does *not* have the flag ("no bootable device").

PrivOS images leave the flag **off**, as the UEFI specification wants it: nearly every PC of the last ten years has UEFI, and most
BIOS-only computers start a GPT disk without the flag. The price is that one of those old BIOS-only computers may need it on its stick:

```bash
sudo parted /dev/sdX disk_set pmbr_boot on       # for that computer's stick only; "off" takes it back
```

That is the usual remedy for such computers, but it has **not been tried** with PrivOS (no such computer was at hand; the BIOS start was
tested in QEMU's SeaBIOS only). With the flag on, a stick no longer works on UEFI computers with the older firmware, so keep a second stick
for those. The installer clears the flag on the disk it installs to (if it is set), except in one case: a BIOS-only installation into
partitions you made yourself leaves the disk as it is.
