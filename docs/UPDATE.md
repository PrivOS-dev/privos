# Updating PrivOS

A new version of PrivOS is put over the one you use. Your accounts, files, apps and settings stay, and the version you have now stays on the disk too, as a way back.

**PrivOS never looks for a new version of itself by itself.** You ask when you want to know. The browser and the apps are different: [they are kept up to date](#the-browser-and-the-apps) without your doing anything.

## In Settings

Open *Settings > Updates*.

1. **Look now** asks the page of the project, through Tor. If there is a newer version you see its number, its date, its size and what is new in it.
2. **Download** gets it, through Tor as well. It is about 1 GB, so it can take from ten minutes to a few hours. You can close the window, stop it and go on later; after a restart or a lost connection it goes on where it was.
3. Type **root's password** and press *Install*. That takes a few minutes, and you can go on working.
4. Restart and **log in**. The first login makes the new version the one that starts from then on.

## The browser and the apps

Zen publishes a new version about once a week, and most of them close security holes. A browser that waits for the next PrivOS would always be behind. So **once a day** PrivOS looks for a new version of the browser and of the apps from *PrivOS Apps*, and installs what it finds. All of it goes through Tor. The switch is in *Settings > Updates*: **New versions come by themselves**. When it is off, nothing is asked; *Look now* does it whenever you like.

**The browser**

1. PrivOS asks GitHub for the newest release of Zen. If there is a new one, it is loaded (about 120 MB; a download that breaks goes on where it was).
2. The file is compared with the checksum that GitHub shows for it.
3. The new version is started once, unseen: by a user without rights, without a network, with a profile of its own. If it does not run, or if the settings that keep the browser quiet do not hold in it (see [SECURITY.md](SECURITY.md)), it is thrown away, and *Settings > Updates* says so.
4. It is used **from the next start of the browser on**. Nothing changes under a browser that is open.

The version before it stays on the disk, and so does the one that came with PrivOS. *Settings > Updates > Back to ...* takes you back, with your bookmarks and tabs, and there you stay until Zen publishes something newer than the version you left (or until you press *Use ... again*). A new PrivOS brings a browser along, too: the newer one of the two is used.

**The apps** (Flatpak) are updated for the account that is logged in, from the sources you have added. An update that wants to do **more** than the app may do now, for example read your whole home folder, is not installed. It waits in *Apps > Updates*, where you see what it wants, and *Update anyway* installs it.

**What this costs, and what it does not protect against**

- GitHub sees a Tor exit that asks for the newest Zen once a day, and Flathub one that asks for the apps you have. Neither sees you. But it is a habit: whoever watches your line sees some Tor traffic every day, even when you do nothing.
- **Zen signs nothing.** The checksum comes from the same page as the file: it shows that nobody changed the file on the way, not who made it. Whoever takes over Zen's account at GitHub, or GitHub, can give you a bad browser. A browser that is weeks old is the larger risk, but if you see that differently, switch it off: the browser then only changes with a new PrivOS. (Apps from Flathub are signed.)
- The trial shows that a version starts and that the settings hold. It cannot show that it is good.
- Each version of the browser takes about 415 MB. At most two are kept besides the one of the image.
- There is no looking in a *Private* session, and none in the first hour of a PrivOS that was started from the installation medium.
- PrivOS itself is not updated while it runs from the ISO, because nothing would be kept: load the new ISO.

In a terminal, as root, `/usr/lib/privos/zenup now` looks for a new browser at once, and `privos-flatpak auto --now` (as yourself) for new apps.

## In a terminal

    privos-update check
    privos-update get
    su -c "privos-update install"

Then restart and log in. `privos-update` alone shows which versions are on the disk.

## By hand: from a file, a stick or a second disk

This is for a computer without a network, for an image that you built yourself, and for a PrivOS that was built without the address of a project page (*Settings > Updates* says so then). Open a terminal and become root with `su -`.

**From a file.** Take the `.update` file of the release (or the image, unpacked) and put `UPDATE` and `UPDATE.sig`, or `SHA256SUMS`, into the same folder. Without one of them, give the checksum with `--sha256`.

    privos-update install /home/user/Downloads/privos-NEW-x86_64.update

**From a stick or a second disk** with the new disk image on it (not the ISO). Start PrivOS as usual, and only then plug it in. `lsblk` shows its name, for example `/dev/sdb`. Nothing on it is changed.

    privos-update install /dev/sdb --unchecked

A stick has no checksum, so `--unchecked` says that you checked the file before you wrote it (`sha256sum -c SHA256SUMS`). Use a stick that was never started: a PrivOS that has been set up already is refused.

When it says *Ready*, take the stick out, restart, and **log in**.

## If the new version does not work

If you cannot log in, switch the computer off and on again. The old version starts, with everything as it was. The same happens when it hangs, or when there is no picture.

If you notice later that something is wrong: *Settings > Updates > Start it next*, or as root

    privos-update back

Restart and log in, and the old version is back. It has the settings (and the passwords) it had when it last ran; your files are shared by both. You can also choose *PrivOS, the other version* in the boot menu (press Esc right after switching on).

*Delete it* in Settings, or `privos-update clean` as root, deletes the other version and frees its space; after that there is no way back.

**With Secure Boot** an update signs what it brings, so nothing changes for you. **With the chip of the computer** as a key: a version from before 29 December 2026 does not
know it. If you go back to one, it asks for the emergency code at the start.

## What is checked, and what is not

- Every release has a small description (`UPDATE`): number, date, size and checksum of the file. It is **signed**. The public half of the key is in your PrivOS (`/usr/share/privos/release.pem`), so a new version has to come from whoever made the one you have. A file that does not fit is not even opened.
- An answer that is older than one you had before is refused.
- The page of the project (GitHub) sees a Tor exit that asks for these files, and nothing about you: no version, no number, no name. Your provider sees Tor.
- **What the signature cannot do:** it says who made a version, not that the version is good. And somebody who controls the page or the way to it can hold a newer version back; you would see *This is the newest version*. The project's page shows the date of the last release.
- The first image, the one you installed from, is not covered by this: check it as [INSTALL.md](INSTALL.md) says.

To check a release on another computer (OpenSSL 3, with `release.pem` from `lfs/branding/update/` in the source):

    openssl pkeyutl -verify -pubin -inkey release.pem -rawin -in UPDATE -sigfile UPDATE.sig
    grep -E '^(file|sha256)' UPDATE
    sha256sum privos-NEW-x86_64.update

## The first time, from a version without the command

The images of 25 and 26 December 2026 do not have `privos-update`. The new image brings it along. As root, with the stick at `/dev/sdb`:

    mount -o ro /dev/sdb3 /mnt
    /mnt/usr/sbin/privos-update install /dev/sdb --unchecked
    umount /mnt

**With these two versions the order matters:** start PrivOS first, then attach the stick or disk. Older versions cannot be updated; install the new one instead (see [INSTALL.md](INSTALL.md)).

## What happens to your settings

| A file in `/etc` | After the update |
|---|---|
| you never changed it | the one of the new version |
| you changed it, the new version did not | yours |
| both changed it | yours; the new one is next to it as `NAME.privos-new`, and you are told |
| you deleted it | stays deleted |

New system accounts are added; yours, their passwords and groups stay. In your home folder only files that are still exactly as PrivOS put them there are renewed (for example the settings of the desktop). `/home`, `/root`, `/opt`, `/usr/local` and `/var` are not touched otherwise.

## Good to know

- **Space:** the download needs its size, and is deleted once it is installed. After that only what differs between the two versions is stored twice, and 300 MB have to stay free. From the version of 26 December to the next one that was about 120 MB.
- **Power cuts:** until the last step nothing has changed for the next start. The tests pull the plug after every single step and in the middle of a real installation.
- **Private session:** updates are only possible in the normal session.
- **The boot loader** is not renewed.
- Programs you built from source may have to be built again when a library changed.
- The files of the running version are shared with the other one: do not edit files in `/usr` by hand.
