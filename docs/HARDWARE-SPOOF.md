# Hardware Spoof

Many programs read which hardware a computer has: the processor, the graphics card, the mainboard, serial numbers of disks. Together that is a fingerprint that stays the same with every account, every network and after every new installation. The kernel of PrivOS can tell programs something else.

*Settings > Hardware Spoof*. It is **off from the beginning**; switching it on takes root's password and a restart.

## What it does

The page measures the real hardware and suggests something that fits for every part. *Use the recommended values* takes all of them; each part can also be chosen alone or stay real.

| Part | What programs are told | What changes |
|---|---|---|
| Processor | another one of the same generation with the same number of cores | nothing |
| Graphics card | a weaker one of the same generation (OpenGL and Vulkan) | almost nothing; some games choose smaller presets |
| Memory | a usual size instead of the exact one, or a smaller one | with a smaller size programs take less |
| Mainboard and BIOS | a common board that fits the processor, with a firmware version that exists | nothing |
| Serial numbers | of disks, USB devices, screens, mainboard and battery: invented, and the same ones as long as it is on | the arrangement of the screens and the chosen sound device may have to be set once more |
| Network address | another one at every start, for the cable. In Wi-Fi it is another one in every network anyway | for the router this is a new device each time |

**Never more than what is there.** More cores, more memory, a larger cache or abilities the processor does not have would make programs crash, so the page does not offer them.

*What do programs see now?* on the same page asks like a program without any rights: the files of the system, the processor itself, OpenGL and Vulkan. In a terminal `privos-hardware` does the same.

## How it works

It is a change in the kernel (`lfs/stage2/kernel-spoof.patch`), so it counts for everything: the desktop, apps from Flathub, the browser, programs in a terminal, also those that run as root.

- **Processor.** Programs do not have to ask the kernel for its name: there is an instruction for that (CPUID). Intel processors since 2012 and the newest ones of AMD can hand this instruction to the kernel, which answers it. On other AMD processors the kernel writes the name into the registers that the instruction reads its answer from, on every core, again after every sleep. The size of the cache stays real there, so only processors with the same cache are offered.
- **Memory.** `/proc/meminfo`, `sysinfo` and what is in `/sys` are reduced by the same factor, so that the sums are right.
- **Mainboard, BIOS.** `/sys/class/dmi/id`.
- **Serial numbers.** They are changed at the one place in the kernel where such files are read, and in the data of the screens (EDID). The new number has the shape of the old one. It is computed from the real one with a random key, which is made when the spoof is switched on and is only readable for root. SATA disks are asked directly by the device manager; a rule of PrivOS gives it the same invented numbers.
- **Graphics card.** The drivers (Mesa) read the name from `/etc/drirc`; for Flatpak apps it is passed as a variable.

`/usr/lib/privos/spoof load` hands the values to the kernel at the start, before the device manager and all other services run. The kernel takes them once; until the next start nobody can change them, root included.

If a start with the values does not get through, the next one is made without them, and PrivOS says so after the login. *Safe graphics* in the boot menu always starts without them. A part that was made for other hardware (the disk is in another computer now) is left out, and that is said, too.

What is really there is written into a file that only root can read. The page shows it only after root's password, so that no program can ask for it there.

Always, also when it is off: the serial numbers of the memory modules are not written into the database of the device manager, some files with numbers of the hardware (SCSI pages, the ATA identification, the built-in address of a network card) can only be read by root, and the request for a network address contains nothing that stays the same.

## What it cannot do

It helps against programs that collect data about the hardware. It does not help against a program that looks for tricks:

- The **number of the graphics card on the bus** and the **size of its memory** stay real: the drivers need them. The name of the card is a setting of the drivers that a program can see.
- **How fast** the computer is can be measured.
- Values that the kernel computes from the memory at the start (`/proc/sys/kernel/threads-max` and others), the numbers of the file systems (UUID), the kind of sound chip, the number of USB devices and their models stay real.
- **A virtual machine**: the processor cannot get another name there (the program that runs the machine answers). The mainboard, the serial numbers and the rest can.
- **Laptops** keep the name of the mainboard: keys, touchpad and lid are set up by it.
- Behind a **gateway VM** the network cards keep their addresses, because the gateway knows them by those.
- A website sees very little of this anyway. What the browser tells about the graphics card is decided by the browser.

Some programs that check for cheating or for a licence recognize a computer by its hardware. After a change it is a new computer for them; the rules of a game may forbid it.

## Without the desktop

As root `/usr/lib/privos/spoof off` switches it off for the next start. The kernel option `privos.spoof=off` in the boot menu does it for one start.

The test is `lfs/tools/spooftest.py`: `--host` checks the tables and the root side, with an image it runs a VM with an Intel processor, a mainboard, disks of four kinds and a network card, and searches everything a user can read for the real values. **Not tested so far: the name registers of a real AMD processor**, because no virtual machine has them.
