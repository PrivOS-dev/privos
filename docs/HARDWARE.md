# Hardware

> **Status, honestly:** PrivOS has been built and tested **in virtual machines** (QEMU/KVM with BIOS and UEFI firmware, virtio, NVMe,
> SATA and USB disks, several graphics devices, emulated sound, a virtual Wi-Fi pair, ACPI sleep). The lists below say what the kernel
> and the firmware files of this release *cover*. They are not a list of computers that were tried. If you try PrivOS on real hardware,
> `privos-hwinfo -o report.txt` writes a report you can share: it contains no serial numbers, no MAC or IP addresses, no names.

## At a glance

| | |
|---|---|
| Processor | 64-bit Intel and AMD (x86-64). No ARM, no 32-bit processors. CPU microcode is loaded at the very start (Intel release 20261110, AMD from linux-firmware). The browser (Zen) started and ran its tests on an emulated Nehalem processor (2008: SSE4.2, no AVX); older processors were not tried. |
| Firmware | UEFI (64-bit; 32-bit UEFI on a few old tablets is untested) and legacy BIOS. **Secure Boot:** off for the stick and the installation; afterwards PrivOS can use it with keys of its own (64-bit UEFI), see [INSTALL.md](INSTALL.md). |
| TPM 2.0 | Not needed. If there is one, it can hold a part of the key of the disk ([INSTALL.md](INSTALL.md), "The chip of the computer"). TPM 1.2 is not used. Tested with a chip made of software only. |
| Memory | 2 GB is enough: the desktop with the shell and Tor uses about 440 MB. 4 GB or more is comfortable. |
| Disks | NVMe, SATA/AHCI, USB mass storage, virtio and SCSI disks: the usual storage drivers are built into the kernel or the initramfs. |
| Screens | One or more, any mix of resolutions and scales, plugged in and pulled out while PrivOS runs, also at a second graphics card. Tested with four virtual monitors, not with real ones. Wayland only (no X11 programs). |

## Graphics

| Card | Kernel driver | Draws with (Mesa) | Notes |
|---|---|---|---|
| Intel (HD, UHD, Iris, Arc) | `i915`, `xe` | `iris`; `crocus` before 2014 | |
| AMD (Radeon, APUs) | `amdgpu`; `radeon` for old cards | `radeonsi`; `r600`, `r300` for old cards | |
| NVIDIA | `nouveau` (open) | NVK with `zink` from the GTX 16 / RTX 20 series on; `nouveau` for older ones | From the RTX 20 series on (up to the RTX 50 series) they need the GSP firmware, which is included. The proprietary NVIDIA driver is not part of PrivOS. |
| Virtual machines | `virtio-gpu`, QXL, Bochs/standard VGA, VMware SVGA, Hyper-V | the processor; `virgl` when the machine gives a virtio card with 3D | |
| anything else | the simple screen of the firmware (`simpledrm`, EFI/VESA framebuffer) | the processor | slower, but a picture |

**No real card has drawn a PrivOS desktop yet.** The drivers are built and in the image, and everything around them was tested with made-up cards in virtual
machines. So PrivOS does not trust a graphics driver before it has shown what it can do:

- **At every start the card is tried**, before anybody logs in. A small program without rights (`gfx-try`) lets it draw a picture in the same way as the desktop
  does, and compares every pixel with what has to come out. When the driver crashes, hangs, draws something wrong or does not exist, the **processor** draws
  the desktop (llvmpipe). It looks the same; big windows, animations and videos cost processor time.
- **The first desktop of a new driver is on probation** for two minutes. When it does not come up, it comes back at once with the processor, without a second
  login. When the computer is switched off hard in that time (because it hung, or there was no picture), the processor draws at the next start.
- **A desktop that crashes later is started again at once**, locked if it was locked. What was open in windows is gone. When it crashes twice within ten minutes,
  the processor draws from then on.
- What was learned counts for exactly this kernel, this Mesa and these cards. After an update that changes one of them, everything is tried anew. *Settings >
  Displays > Graphics* says who draws and why, has a switch, and a button to try a card again. In a terminal: `privos-gfxmode` (`auto`, `cpu`, `safe`).
- **Several cards:** the one of the firmware, or the one with the built-in screen of a laptop, draws for all. A card that cannot draw and has no monitor is left
  out; its sockets stay dark then. With a monitor at it, the processor draws for all cards.
- **No picture at all:** if the machine has a graphics card but there is no screen after the drivers were loaded, PrivOS restarts once by itself with *safe
  graphics* (the simple firmware screen, without any graphics driver) and leaves a note in `/var/lib/privos/gfxwatch.txt`. You can also choose *PrivOS (safe
  graphics)* in the boot menu, or run `privos-gfxmode safe`; the button in Settings or `privos-gfxmode auto` goes back.
- **The monitor is off when the computer starts:** that is no failure. The start screen waits and appears when a monitor is switched on. Only when
  a whole start has passed without any monitor, the next one that finds none uses safe graphics: a driver that does not find the monitor looks
  the same.
- **What programs get:** programs outside a box (the terminal, Flatpak apps with the permission `dri`) can use the card. The browser cannot: in its box there is
  no graphics card, so web pages do not learn which one you have, and the processor draws them. The bar, Settings and the other windows of the shell are
  always drawn by the processor, because that needs less memory.
- **Not included:** Vulkan drivers for AMD and Intel, decoding videos with the card, CUDA and other computing. Flatpak brings its own Mesa for its apps, with
  Vulkan. There is no Windows compatibility layer and no Xwayland.

## Network

- **Wired:** the usual Ethernet drivers of the kernel (Intel e1000e, igb, igc, ixgbe; Realtek r8169; Broadcom tg3; Aquantia; Mellanox ...),
  USB network adapters (Realtek RTL8152/8153, ASIX AX88179 and others) and USB tethering of a phone (`rndis_host`, `cdc_ncm`, `ipheth`).
  DHCP through systemd-networkd. IPv6 is switched off.
- **Wi-Fi:** `iwd`. Chips of Intel (iwlwifi), Realtek (rtw88, rtw89, rtl8xxxu and others), Atheros/Qualcomm (ath9k, ath10k, ath11k, ath12k),
  MediaTek (mt76) and Broadcom (brcmfmac). The firmware files and the wireless regulatory database (the rules of each country for
  channels and power, signed, from kernel.org) are included. Open networks and WPA2/WPA3 with a password work, in
  Settings > Network and Tor or with `privos-wifi`. Not supported yet: WPA-Enterprise (a user name), hidden networks are untested,
  and **captive portals** (login pages of hotels and trains) cannot be used: the browser goes through Tor like everything else, and Tor does
  not work before the login. The hotspot of a phone is the way around that.
  Broadcom chips that only work with the proprietary `wl` driver are not supported.
- **Bluetooth:** the kernel drivers are there but *blocked on purpose* and there is no Bluetooth stack (BlueZ) yet. Not usable in this release.
- **Tor:** everything leaves the computer through Tor (see the README). Tor needs a clock that is right to within a few hours:
  Settings > Language and time.

## Sound

- Intel HD Audio and AMD (Realtek, Conexant, IDT, VIA and other codecs), USB audio, HDMI/DisplayPort audio. PipeWire with WirePlumber
  plays and records; the volume keys, the microphone mute key and the sounds of the desktop (start, USB, notifications, lock) work.
- The microphone is only opened when a program asks for it, and the bar shows a red microphone while one is being recorded.
- **Intel laptops with a digital microphone (about 2020 and newer)** use *Sound Open Firmware* (SOF). The kernel drivers and the
  firmware files (the sof-bin release, which other distributions call `sof-firmware`) are in the image. This is the one part of the
  sound support that **could not be tested**, because QEMU has no such chip: if the internal sound card or microphone of a laptop does
  not show up in Settings > Sound, please send a `privos-hwinfo` report. **AMD laptops** mostly reach their microphone through kernel
  drivers (ACP) that need no firmware, which is untested as well. AMD's own SOF images (for Renoir, Rembrandt, Van Gogh and ACP 6.3 and
  7.0) are not part of any release that PrivOS takes its firmware from, so those SOF drivers cannot start. Headphones on a USB adapter,
  HDMI audio and ordinary HD-Audio machines (most desktops, many laptops before 2020) do not need SOF.
- Cirrus Logic speaker amplifiers (CS35L41, found in some newer laptops): their firmware is included.

## Laptops

- Battery state in the bar and in Settings > Power (`privos-battery`), brightness of the screen and of the keyboard light, and the
  function keys for them, the volume and the microphone.
- Sleep to RAM from the power menu, the lid, the sleep key or an idle timer (Settings > Power). **The screens are locked before the
  machine sleeps**, so the picture left on the screen is the lock screen. Whether sleep works depends on the firmware
  (`cat /sys/power/mem_sleep`: `s2idle` is what most new laptops offer). Hibernation is switched off on purpose.
- The CPU frequency governor is `schedutil`.
- Touchpads and touchscreens work through libinput: tap to click, two-finger scrolling, natural scrolling (Settings > Keyboard and mouse).
- Fingerprint readers, IR cameras, NPUs and mobile broadband modems are not supported.

## Webcams, Thunderbolt, FireWire

These are switched off **by default**, for privacy and security: the file `/etc/modprobe.d/privos.conf` blocks the modules
`bluetooth`, `uvcvideo` (USB webcams), `firewire-core` and `thunderbolt` (Thunderbolt and USB4). To use one, remove its line as root
and restart:

```bash
su -
vim /etc/modprobe.d/privos.conf      # delete the line "install uvcvideo /bin/false", for example
reboot
```

(With `thunderbolt` blocked, a USB-C port still works as an ordinary USB and DisplayPort connector; docks and devices that need
Thunderbolt or USB4 tunnelling may not work until you allow the module.)

**Hardware watchdog timers** (`iTCO_wdt` on Intel, `sp5100_tco` on AMD, `wdat_wdt`, `i6300esb`) are not loaded automatically either:
a desktop has nothing that feeds one, and the timer that QEMU emulates for a virtual machine resets the machine about a minute after
it wakes up from sleep. A few server and industrial boards have firmware that starts a watchdog by itself; if such a board restarts
every minute or so, turn the watchdog off in the firmware setup, or load the driver at boot (`echo iTCO_wdt > /etc/modules-load.d/watchdog.conf`).

## Printers, scanners, other

No printing (CUPS) and no scanning (SANE). USB storage, keyboards, mice, USB serial adapters and USB audio devices are supported by
the kernel (in the virtual machine tests: storage, keyboard, mouse, audio).
The kernel is built with *lockdown* and *signed modules only*: out-of-tree drivers (proprietary NVIDIA, DKMS modules) cannot be loaded.

## Virtual machines

| | |
|---|---|
| QEMU/KVM | tested: BIOS and UEFI (OVMF), virtio / NVMe / SATA / USB disks, virtio-gpu, QXL, standard VGA, HDA sound, virtio network |
| VirtualBox, VMware, Hyper-V | the guest drivers are in the kernel (`vboxguest`, `vmwgfx`, Hyper-V); not tried |
| Xen, others | not tried |

For a screen that follows the size of the window, use `virtio-gpu` (in QEMU: `-device virtio-gpu-pci`; the standard VGA, `-vga std`, is in every QEMU but keeps its size). Some distributions ship that device as a separate package (on Arch Linux: `qemu-hw-display-virtio-gpu-pci`).

**Sleep in a virtual machine.** Suspend to RAM works in QEMU when the machine has it switched on (`-global ICH9-LPC.disable_s3=0`
for the `q35` machine type; libvirt: `<pm><suspend-to-mem enabled='yes'/></pm>`), and the screens are locked first as on a laptop.
With QEMU's default BIOS (SeaBIOS) a guest sleeps **once per start**: a second sleep returns at once. The same image sleeps again and
again with UEFI firmware (OVMF), so this is a limit of that firmware, not of PrivOS. The virtual watchdog timer of QEMU is why PrivOS
does not load the hardware watchdog drivers (see above).
