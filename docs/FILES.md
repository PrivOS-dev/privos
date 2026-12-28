# PrivOS Files

PrivOS Files is the file manager of PrivOS. One window, two areas:

* **Open**: your normal files (home folder, Documents, Downloads, ...). Nothing about them is changed.
* **Vault**: a place whose contents are encrypted with a password you choose. It is locked until you give the password, and it locks
  again by itself (see "When the vault locks"). Besides files it keeps **passwords, 2FA codes and notes**, on three pages of its own.

Start it with **Super + E**, with *Files* in the launcher, with `privos-shell files [PATH]`, or with `privos-files [PATH]` in a
terminal (PATH is a folder, or a file: then its folder is shown and the file is chosen). *Vault* in the launcher opens the page with the passwords.

**The vault is new and has not been reviewed by anybody outside this project.** It is built from standard parts (AES-256-GCM,
Argon2id, HKDF-SHA-256, HMAC-SHA-256, all called through OpenSSL; nothing was invented), but the way they are put together is a format
written for PrivOS, and "tested hard by its author" is not "audited". Keep another copy of anything important. A vault is not a
replacement for encrypting the whole disk, and it does not make you anonymous; it protects the files in it from somebody who gets the
folder (a stolen disk, a copied backup), not from a program that runs as you while the vault is open.

## What is in the image

| Part | What it does |
|---|---|
| **Files** window | `lfs/branding/shell/Files*.qml`, in the Plume shell like Settings and Apps; floats in the middle of the screen |
| `privos-files backend` | the helper process of the window: lists, copies, moves, searches, makes previews, and is the only process that ever holds the key of the vault |
| `pvault` (library) | the vault format: `/usr/lib/privos/files/pvault/`, no network code |
| `pvault` (command) | make, check (`fsck`), back up and rescue a vault from a terminal |
| `privos-files` | `privos-files [PATH]` opens the window; `privos-files selftest` checks the helper; `privos-files backend` is for the window |
| launcher entries, icons | `privos-files.desktop` (it also names itself the handler for folders), `privos-vault.desktop` |

The recipe is `lfs/stage2/97-files.sh`. Nothing here is privileged: no setuid file, no system service, no mount.

## Using it

**The list on the left** has three parts. *Open* is your home folder and the standard folders. *Vault* is the vault (and "Lock now"
when it is open). *Devices* shows sticks and removable disks.

**Making the vault.** The first time you click *Vault*, the window asks for a password twice (at least 8 characters; a few words in a
row are better than one word with odd symbols) and offers a **recovery key**, on by default. The key is shown once, in the window,
and never again: write it on paper. With the key anybody can open the vault, and without the key and without the password nobody
can. The vault does not lock by idling while the key is on the screen, but a locked screen still locks it, and then the key is gone: make
a new one with `pvault recovery FOLDER add` (it asks for the password and replaces the old key). In a Private session the page warns
that the vault is erased with the rest of the home folder when the session ends.

**When the vault locks.** The vault is open while the helper process lives. It ends, and the key goes with it, when:

* you close the window (a copy that is under way is cancelled: what was finished stays, nothing half-written is left);
* you click *Lock now* (or press Ctrl + L), or the green key in the bar. That key is there when the vault is open without a window: after `Super+P` or
  `Super+C` it stays open for the next time, until one of the points below;
* the screen locks, which includes going to sleep (`privos-lock-all` locks the screen first). The Private session has no lock screen,
  so locking does nothing there;
* nothing was done in the window for 10 minutes: no key, no click, no mouse movement, no scrolling (a copy that is running keeps it
  open, and so does a new recovery key that is still shown). The number of minutes is `filesAutolock` in
  `~/.config/privos/settings.json` (at least 1; there is no switch for it in the Settings window yet);
* the helper stops for another reason. The window says so and shows the locked vault.

Locking is immediate in the window: what the vault showed is gone from the screen before the helper has finished.

**Moving things between the areas.** Copy, cut and paste work between the two areas as inside one.

* **Into the vault:** each file is read back out of the vault and compared (SHA-256) with the original before the copy counts. A
  *move* removes the original only after that check, and after the vault has committed the change to disk. This is the normal way of
  deleting a file, **not a secure erase**: the old data can stay on the disk, and the window says so after a move.
* **Out of the vault:** the window asks first. What leaves the vault is not encrypted any more; whoever can read the place it goes
  to can read it.
* A name that is taken is never replaced: the copy becomes `name (2).ext`. A job can be cancelled; nothing half-written stays.
* Symbolic links and special files (devices, pipes) cannot go into the vault. They are listed as skipped.

**The right mouse button** opens a menu: the usual things for what is chosen, and *Send over Tor* (a link with which a friend loads the file from this computer).
On an empty place it offers *Photos from the phone*: the phone scans a code and sends its photos into the folder that is shown, or straight into the
vault. [SHARE.md](SHARE.md) describes both.

**Passwords, codes and notes.** What the three pages can do is in [DESKTOP.md](DESKTOP.md), also how the vault types a login (`Super+P`) and reads a QR code from the screen
(`Super+C`). They are files of the vault like the others, in the same encryption: the logins and the 2FA codes are two JSON files in its hidden folder
`/.privos` (each is written as a whole, with a copy of what was there before next to it: `*.old`), and the notes are ordinary Markdown files in the
folder *Notes*. So a backup of the vault has them, too. A password goes to the window only when you want to see or change it; copying and typing is done by the helper.

**Opening files.** Pictures (PNG, JPEG, GIF, BMP, WebP, SVG up to 48 MiB) and the start of text files are shown in the window. *Open*
(or Enter, or a double click) starts a program:

| Kind of file | Opens in |
|---|---|
| web pages, PDF, pictures, WebM videos, sound (MP3, OGG, Opus, FLAC) | Zen, in a window of its own |
| text, source code, JSON, scripts | vim, in a terminal window. A script is shown, never run |
| anything else (MP4, WAV, office files, archives, ...) | an app from Flathub that can show it, if you have installed one; otherwise the window says that there is no program for it |

* The program's window comes up next to the Files window: that one stops floating then (`Super+V` lets it float again).
* An app from Flathub does not take over a kind of file just because you installed it. To give it one, for example your PDF files:
  `gio mime application/pdf org.gnome.Papers.desktop` (without the last word the command shows what is set).
* An app from Flathub runs in a sandbox and sees only the folders its permissions name. If it cannot see the file, it gets exactly this
  one file for this one run. An app that is already running keeps the view it was started with: close it first.
* A program that you installed yourself (`privos-pkg`, `/usr/local`) is known here after root has run `update-desktop-database` once.
* The same list answers for links: one that you click in the terminal opens in Zen.

**Opening files of the vault.** The file is first copied, in plain form, into a private folder in memory
(`$XDG_RUNTIME_DIR/privos-files/<pid>/`, mode 0700, never on the disk) and the program gets that copy. Changes to it do not reach the
vault, and it stays until the vault is locked. The programs of the system leave nothing about it on the disk: Zen shows it in a private
window, vim opens it read-only and without its swap, history and undo files (`lfs/tools/opentest.py` searches the home folder, the logs
and the system's folders for the names and the text afterwards). For any other program the window says that it may remember the name.
What no program can promise: whatever shows a file can also keep or send it, and a web page from the vault can load things from the
network (through Tor), as every web page can.

**Keys**

| Key | Does |
|---|---|
| Ctrl + C, Ctrl + X, Ctrl + V | copy, cut, paste |
| Delete | delete (asks first; there is no trash) |
| F2 | rename |
| Ctrl + Shift + N | new folder |
| Enter | open |
| Backspace, Alt + Up | up one folder |
| Alt + Left, Alt + Right | back, forward |
| arrows, Shift + arrows, Home, End, Ctrl + A | choose |
| Ctrl + F | search in this folder and the folders below it |
| Ctrl + H | show hidden files |
| Ctrl + L | lock the vault |
| F5, Esc | reload, clear the search or the choice |

**USB sticks.** The *Devices* list shows removable partitions that have a file system. One that is already mounted (by you, as root)
opens like a folder. One that is not mounted says so, and the window cannot mount it: PrivOS has no udisks, no polkit and no sudo, and
mounting needs a small privileged helper that does not exist yet (for example a service that mounts only removable block devices,
`nosuid,nodev,noexec`, under `/run/media/<user>/`). That is security-critical code and a decision of its own; it is not part of this
version. A design for it is written down (`lfs/branding/mount/DESIGN.md`: read-only first, only USB and SD devices, a short list of
file systems, nothing taken from the stick but data, the facts checked in a VM with emulated sticks); it is **not built**, and nothing
about it has been tried on a real stick.

## How it works (for people who want to check)

```
 Files window (QML, in the shell)  <-- JSON lines, one pipe each way -->  privos-files backend (Python)  -->  folders, vault folder
 no key, no file access                                                    holds the key, does all the work
```

* The window (`FilesStore.qml`) starts `privos-files backend` when it opens, writes one JSON request per line and reads one answer
  per line plus events for progress. Both areas go through the helper: an "open" path is a real path, a "vault" path starts at `/`
  inside the vault. The helper does nothing the window did not ask for, and all names and paths come back to it as plain data.
* **Locking is the helper exiting.** There is no "key wipe" call to trust: the process ends and the system takes its memory back.
  The window then starts a fresh helper for the open area. A second helper on the same vault is refused (`busy`), so two programs
  cannot write one vault at once.
* The password goes from the window to the helper in one JSON line on the pipe (never in a command line or environment). The window
  process, which draws the text field, therefore sees the password for that moment, and JavaScript strings are not wiped. The key
  itself exists only in the helper.
* Errors that reach the window are a short code and a fixed text. They never contain the password, a path or a file name.
* Copying into the vault is done in batches (one commit for up to 48 files or 48 MiB; bigger files on their own), so many small files
  are not slow and the vault is not blocked for long.
* **Where things are:** the vault folder is `~/.local/share/privos-files/vault` (change it with the key `vault` in
  `~/.config/privos-files/files.json`, or `PRIVOS_FILES_VAULT`; the desktop version of PrivOS Files reads the same file, so one
  vault opens in both). Plain copies for previews and *Open with* are in the private folder in memory named above; a helper that
  was killed leaves such a folder behind, and the next helper removes it.
* The vault format is described byte by byte in `FORMAT.md` and its reasons are in `DESIGN.md`, which are kept with the development
  copy of the library and are not part of this repository yet.

## What it does not do

* **No review.** See the top of this page.
* **An open vault is open.** While it is unlocked, every program running as you can ask the helper's files in memory, and anything
  that can read the memory of your processes (root, a debugger) can read the key. Screen capture sees what is on the screen. Memory is
  not locked and not wiped by Python: swap, a crash dump or a hibernation image could contain the key or the plain files.
* **Plain copies while open.** Previews and *Open with* put plain copies in memory (not on the disk) until the vault is locked. The
  pictures in the window are decoded by the image libraries of Qt from such a copy; a broken picture in a vault is data that you
  put there yourself, but decoders have had bugs.
* **No secure erase**, for moves into the vault and for deleting in it: an object that is removed is an ordinary file delete and its
  ciphertext may stay on the disk.
* **What the folder shows.** That it is a vault, its total size, the number and sizes of its objects and the times they were written.
  Names, contents, the tree and modes are encrypted. Someone who can write to the folder can put an older valid copy back (rollback);
  the window warns when it notices one that is older than what it saw before on this computer.
* **Changing the password does not change the master key.** If the old password was exposed, make a new vault and move the files.
* **Limits:** a file that is changed is rewritten as a whole; names are kept as given; no symbolic links in the vault; a folder
  listing shows at most 20,000 entries and a search looks at most at 300,000; each file costs a few milliseconds more than on a plain
  disk. Other programs cannot see the vault at all: it is not mounted anywhere, so *Open* works through the plain copy above. A mount inside a user and
  mount namespace is the way to give other programs access later; it is not built.
* **No network code.** Nothing is uploaded, synchronised or checked online.

## Tests

* `lfs/tools/filestest.py`: the helper, started as the window starts it, on a throw-away home folder in the temporary directory. 143
  checks: the protocol, copying and moving between and inside the two areas (also 120 small files, a big file, names with unusual
  characters, links, cancelling), the protected vault folder, locking and unlocking (password and recovery key), a second helper
  (`busy`), previews, search, the plain copies being wiped on lock, `SIGTERM` and a closed pipe, that no error text, error output or
  file outside the vault holds the password or the content, and the launchers (`privos-files PATH`, `privos-shell files PATH`, the
  launcher entry, the `Super + E` line of the session). Every file it deletes lies in its own temporary folder.
* `lfs/tools/shellpreview.py --scenario files-flow`: the window's own logic (`FilesStore.qml`) driven offscreen against the real
  helper on a made-up home folder and vault: 47 steps from a wrong password to closing and reopening the window, including the
  lock of the screen and the idle lock (its timer is cut to a second or two there).
* `shellpreview.py --scenario files`, `files-preview`, `files-vault`, ...: pictures of the window (English and German).
* `lfs/tools/keeptest.py`: passwords, 2FA codes and notes. `--host` compares the codes with the examples of the standards and reads QR codes of all 40
  sizes; with an image and a folder, a VM types a login into a real window and reads a code from the screen, and the test looks for traces of both on the disk.
  `shellpreview.py --scenario vault-flow` drives the pages and the two cards.
* `lfs/tools/opentest.py`: on the image, files of every kind are opened from the normal area and from the vault, and the disk is searched for traces of them.
* The vault library has its own suite in the development copy (378 tests).

None of these but `opentest.py` and the second part of `keeptest.py` need an image or a VM. **Not tested:** a real USB stick, and the lock on suspend.
