# Installing PrivOS

PrivOS starts from a USB stick, a DVD or in a virtual machine, and can then install itself on the disk of your computer. You can also just
use it from the stick. Nothing is changed on your computer until the last page of the installer says so.

It comes in two forms, with the same system inside:

- **The ISO** is for trying PrivOS and for installing it. The medium is never written to: what you do in PrivOS lives in memory and is gone when
  the computer is switched off (except on a disk that you installed it on). It asks for the two passwords at every start.
- **The disk image** is for a stick that you want to go on using. It keeps what you do, like an installed system, and uses the whole stick.
  It can install PrivOS, too.

## What you need

- A 64-bit PC (Intel or AMD) with **UEFI or the old BIOS**. Some firmware calls the old mode "CSM" or "Legacy". (A few old computers that
  have only the BIOS may need one small change to the stick: see *The boot flag of the stick* below.)
- **Secure Boot must be off to start the stick and to install.** The stick is not signed by a company whose keys your computer has. On the
  installed system you can turn it on again, with keys of your own: see *Secure Boot* below. *Careful with Windows:* when you turn Secure
  Boot off, Windows with BitLocker (also "device encryption") may ask for its recovery key at the next start. Have the key ready first.
- At least **2 GB of RAM** (the desktop itself needs about 440 MB). 4 GB or more is comfortable, above all with the ISO: whatever you save there
  takes up memory (at most half of it).
- A USB stick (everything on it is erased): **2 GB or more** for the ISO, **8 GB or more** for the disk image. To *install*: a disk of at least
  **10 GiB**, or, next to other systems, 8 GiB or more of free space on a disk.

## 1. Get PrivOS and check it

The newest release is on the [download page](https://privos-dev.github.io/privos/#download). It has these files (the names carry the version); you need only one
of the first two:

| File | What |
|---|---|
| `privos-VERSION-x86_64.iso` | the ISO (BIOS and UEFI in one): to try PrivOS and to install it |
| `privos-VERSION-x86_64.img.zst` | the disk image (BIOS and UEFI in one), packed with zstd (`zstd -d` unpacks it): for a stick that keeps everything |
| `privos-VERSION-build-tree.tar.zst` | the build tree: the recipes, scripts and configuration the image was built from |
| `privos-VERSION-x86_64.update`, `UPDATE`, `UPDATE.sig` | for a PrivOS that is installed already: *Settings > Updates* gets them by itself |
| `sources/` | every source archive of what is in the image (see `THIRD-PARTY.md`); on GitHub they lie next to the other files, without a folder |
| `SHA256SUMS` | the checksums of all the files of the release (`SHA256SUMS.asc`, when the release is signed) |

Check the download (Linux, macOS, Windows with a unix shell):

```bash
sha256sum -c SHA256SUMS --ignore-missing
```

## 2. Write it to a USB stick

(For a virtual machine you need no stick: see the next section.)

**On Linux**, PrivOS comes with its own tool, which only offers sticks (never your system disk), checks the checksum, shows what
it is going to erase and asks you to type the name of the stick:

```bash
sudo python3 privos-flash privos-VERSION-x86_64.iso         # the tool is in the repository: lfs/branding/bin/privos-flash
```

Everything else works too, as long as the file is written *as it is* ("DD mode"):

- **Windows:** [Rufus](https://rufus.ie) (choose "DD Image" when it asks) or balenaEtcher.
- **macOS:** balenaEtcher, or `sudo dd if=privos-VERSION-x86_64.iso of=/dev/rdiskN bs=4m` (find N with `diskutil list`).
- **Linux without the tool:** `sudo dd if=privos-VERSION-x86_64.iso of=/dev/sdX bs=4M conv=fsync status=progress`
  (**check X twice**: dd writes where you tell it).

**The disk image** is written in the same way. It is packed: `privos-flash` unpacks it by itself, and so does
`zstd -dc privos-VERSION-x86_64.img.zst | sudo dd of=/dev/sdX bs=4M conv=fsync status=progress`; for Rufus and balenaEtcher unpack the `.zst` first
(7-Zip 24 or newer can). The first start grows the system to the whole stick.

**Is the stick fine?** The boot menu of the ISO has an entry *Check this medium for damage, then start PrivOS*. It compares everything on the stick
with its checksums, which takes a minute or two.

A program that takes the ISO apart and copies its files to a stick with FAT32 (Rufus calls that "ISO mode") makes a stick that starts on computers
with UEFI only.

Programs that put several ISOs on one stick (Ventoy): PrivOS also finds its ISO as a file among others, on a stick with exFAT or FAT32. That is tested, but nobody has
tried it with Ventoy itself yet.

## Or: in a virtual machine

Make a machine for a 64-bit Linux with 3 GB of RAM or more and an empty disk of 12 GB or more (without a disk you can try PrivOS, but not install it), put the
ISO into its DVD drive and start it. BIOS and EFI both work. With QEMU:

```bash
truncate -s 20G privos-disk.img
qemu-system-x86_64 -enable-kvm -cpu host -smp 2 -m 3G -cdrom privos-VERSION-x86_64.iso -drive file=privos-disk.img,format=raw,if=virtio -vga std -nic user
```

Once PrivOS is installed, the same command starts it from the disk. Only QEMU/KVM was tested; VirtualBox and VMware should work, but nobody has tried them yet.
The disk image is for virtual machines, too: unpacked, it *is* a disk (`format=raw`).

## 3. Start from the stick

Switch the computer on and open the **boot menu** (usually F12, F11, F10, F9 or Esc; Option on a Mac; some laptops Fn+F12). Pick the stick.
If it appears twice, once as "UEFI: ..." and once without, take the UEFI one on a UEFI computer.

The ISO shows its menu first; the first entry starts by itself after 8 seconds. (The disk image and an installed PrivOS start without a menu.)

PrivOS shows a loading screen and, on the very first start (from the ISO: every time), asks you to choose the passwords of `root` and of `user` (nothing is set for
you, there are no default passwords). Then the **start screen** appears with its cards:

| Card | |
|---|---|
| Desktop | the desktop; everything goes through Tor |
| Terminal | the text console |
| Gateway | the desktop, with a control centre in which you choose which apps go through Tor and which do not |
| Private | a guest desktop that lives in RAM only; everything is gone when you leave it |
| **Install** | installs PrivOS on a disk of this computer |

Move with the arrow keys, Enter starts a card. If you only want to install, press **I** on the first page: the passwords for the stick are not needed then.

**If the screen stays black or garbled:** restart and choose *PrivOS (safe graphics)* in the menu of PrivOS (with the disk image: hold Shift, or press Esc,
when PrivOS starts, to see the menu). It uses the simple screen of the firmware instead of the graphics driver. The disk image and an installed PrivOS also switch
to it by themselves once, when they find a graphics card but no picture; the ISO cannot remember that for the next start. After it is up, `privos-hwinfo -o report.txt` writes a report of your hardware (no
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

**With the disk image 0.1.0 do it the other way round:** restart first, and take the stick out when the screen goes dark. If the stick was out before, the
screen stays black and nothing happens any more. The installation is fine: hold the power button until the computer is off, and switch it on again. (The ISO
does not have this fault.)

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
- `/boot` can be read and changed by somebody who has the computer, as with every encrypted disk ("evil maid"). *Secure Boot* (below) is
  against that.
- A stick that computers can be started from (an installation stick, for instance) may be started instead of PrivOS. The installer says so.
  Take another one, or put PrivOS first in the boot order of the firmware. An old BIOS may stop at any stick that was formatted elsewhere:
  then let the installer erase it, or put the disk first.
- There is no trick to *require* the stick in the firmware: somebody with the computer can always erase the disk and install something else.
  They only cannot read what was on it.

## The chip of the computer (TPM)

Most computers since about 2016 have a chip, or a part of the processor, that keeps secrets: **TPM 2.0**, in the menu of the UEFI often called
*fTPM*, *PTT*, *Security Device* or *Trusted Computing*. PrivOS can let it hold a part of the key of the disk. You type your passphrase at the
start as before, but the disk opens only when *this* chip adds its part.

What that is good for:

- The disk in another computer, or a copy of it, opens with nothing but the emergency code. Nobody can try passphrases on it.
- In your computer the chip counts wrong passphrases and takes a break when there are too many. How many, and how long, is up to the chip: some
  allow a few, others 32; the break lasts minutes or hours.
- The chip gives out its part only when the computer starts the way it did when you set it up: with the same state of Secure Boot and the same keys.

**Set it up** in *Settings > Privacy and security > Key of the disk*: first an emergency code, if you have none, then *The chip of this computer >
Set up*. It takes root's password and something that opens the disk now. The passphrases that opened the disk alone are taken away then (otherwise
the chip would be good for nothing); you can take the same one again. If you want Secure Boot, too, turn that on first.

**When the chip does not open the disk**, the start says why and asks for the emergency code. That happens when Secure Boot was switched on or off, or
when its keys have changed (Windows does that with some of its updates), after some updates of the UEFI, when the chip was cleared, or in another
computer. After the start choose *Renew* in the same place. **If none of this was you, think before you type anything:** somebody else may have had
the computer.

What it does not do:

- **It notices only what the UEFI tells it: Secure Boot and its keys.** Without Secure Boot a changed PrivOS in `/boot` looks the same to the chip, and
  could write down what you type. Take both.
- It never opens the disk without the passphrase. A computer that opens its disk by itself is open for everybody who takes it.
- It is a chip of a manufacturer, and secrets have been taken out of some of them in laboratories. Then the disk is as safe as with the passphrase alone:
  the key is made of what the chip gives out *and* of the passphrase, which still has to be guessed.
- If nobody ever set the chip up for another system, it has no password of its own, and somebody who opens the computer and speaks to the chip directly can
  take back its breaks. Then guessing is slow, but not limited.
- A version of PrivOS from before the chip (an older one next to the new one, see [UPDATE.md](UPDATE.md)) does not know it and asks for the emergency code.

## Secure Boot

With Secure Boot the UEFI starts only programs that somebody it trusts has signed. PrivOS does not ask a company for that signature: **your computer makes
keys of its own, and starts what your PrivOS has signed with them.** The keys are only on your computer, on the encrypted disk.

What it is good for: the small `/boot` partition is not encrypted, so somebody who has your switched-off computer in their hands could put a changed kernel
there, one that writes down your passphrase. With Secure Boot everything that is started is checked by what was started before it: the boot loader by the UEFI; the
menu, the kernel, the initramfs and the microcode by the boot loader (the signatures lie next to the files, `FILE.sig`); the modules by the kernel; the disk by the initramfs, which
knows yours by a secret on it. A changed file does not start, and neither does another disk that somebody has put in.

**Turn it on** in *Settings > Privacy and security > Secure Boot*, on an installed PrivOS (best right after the installation: what lies in `/boot` at that moment is
trusted) on a computer with a 64-bit UEFI. The disk should be encrypted, because otherwise whoever has the disk can read the keys.

1. The UEFI has to forget the keys it has now ("setup mode"). *To the UEFI menu* restarts the computer into its menu. Look there for *Secure Boot*, and in it
   for *Reset to Setup Mode*, *Clear Secure Boot Keys* or *Delete all keys*. On some computers *Secure Boot Mode* has to be *Custom* first. Save, and start
   PrivOS. (*Restore Factory Keys* in the same menu brings them back whenever you want.)
2. Now the card says that the UEFI takes your keys: *Turn on*, with root's password.
3. It counts from the next start on. Some computers have a switch of its own for Secure Boot besides the keys; the card says so when it is still off.

*Careful with Windows:* have the recovery key of BitLocker ready, because Windows notices the new keys and may ask for it at its next start. If it goes on
asking, pause BitLocker in Windows once and switch it on again.

What changes with it:

- **Other systems on this computer start only when they are signed.** Windows is, as long as you keep the certificates of the manufacturer (that is how the
  switch comes; the firmware of many graphics cards needs them, too). Another Linux usually is not. You can sign its boot loader yourself, as root:
  `privos-secureboot sign-program /boot/efi/EFI/NAME/grubx64.efi`, and again after each of its updates. But a boot loader that checks nothing starts everything, and so does a
  kernel that the UEFI can start directly: whoever has your computer can use it for that.
- **A stick with a system that nobody has signed does not start, and the one of PrivOS is such a stick.** To install again, switch Secure Boot off in the menu of the UEFI.
  The new PrivOS makes new keys: the UEFI has to forget the old ones first, as above.
- The entries of the boot menu cannot be changed while starting, and the first part of the start gives nobody a shell.
- Updates of PrivOS sign what they bring. If you change `/boot/grub/grub.cfg` yourself, sign it again: `privos-secureboot sign`, as root. `privos-secureboot`
  alone says how things stand.

**When it does not start:**

- *PrivOS does not start: the files for its start are damaged, or somebody has changed them.* The menu itself was refused. If you want to start all the same, switch Secure
  Boot off in the menu of the UEFI: then this page has one more entry for that. After the start `privos-secureboot` names the files that do not fit.
- *This does not start: a file for it is damaged or gone, somebody has changed it, or nobody has signed it.* The same for one entry of the menu: its kernel, its
  initramfs, or another system. After an update, *PrivOS, the other version* may still start.
- *This is not the disk that belongs to this start, somebody may have exchanged it.* The disk opened, but it is another one with the same names. **Do not type your passphrase again** before you
  know why. (A copy of your disk that you have made yourself, bit by bit, is not another one. And if it is yours, but somebody has deleted `/var/lib/privos/secureboot/disk` on it: switch Secure Boot off in
  the menu of the UEFI, start, and call `privos-secureboot renew`.)
- The screen stays dark after you have turned it on: the graphics card wants the certificates of the manufacturer. Switch Secure Boot off in the UEFI, or restore its keys.

What it does not do:

- Whoever gets into the menu of the UEFI can switch it off. Set a password for that menu, and take the chip of the computer, which notices it.
- It checks who has signed something, not how old it is: an old kernel of your own PrivOS can be put back.
- With the certificates of the manufacturer other signed systems start, too, and one of them could imitate the question for your passphrase. Without them neither
  Windows nor some graphics cards start.
- Some boards start unsigned programs although Secure Boot is on. Look for *Image Execution Policy* in the UEFI and choose *Deny*. You can try it: with Secure Boot on
  the installation stick must not start.
- It is no protection for a computer that is running, or against a changed firmware.
- It cannot tell you whether what you see is real: any program can draw the question for your passphrase. When the question is there and you have not switched the computer on yourself just now,
  hold the power button until it is off, and switch it on again before you type.

This was tried with the firmware of virtual machines (OVMF) and with a TPM made of software. Every manufacturer builds these menus differently: write down how yours was set
before you change it.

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
| "Secure Boot violation", "Access Denied" | the stick is not signed: turn Secure Boot off in the firmware settings. On an installed PrivOS: *Secure Boot* above |
| The start wants the emergency code although you have a passphrase | the chip of the computer does not open the disk any more: see *The chip of the computer* above |
| Black screen after the logo | *PrivOS (safe graphics)* in the boot menu |
| Black screen when you restart after the installation | that is the disk image 0.1.0 when its stick is out already. The installation is fine: hold the power button until the computer is off, and switch it on again |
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
