# What the desktop can do for you

The parts of the PrivOS desktop that are more than windows: what every app may do in the network, the lock for single apps, passwords and 2FA codes,
screenshots, music, the night light. Everything here is in the shell of PrivOS itself; nothing of it needs an account or a cloud.

Two things have pages of their own: [photos from the phone and files over Tor](SHARE.md), and the [Hardware Spoof](HARDWARE-SPOOF.md).

## Tor, the VPN or nothing, app by app

*Settings > Apps* shows every app with its way out:

| Choice | What it means |
|---|---|
| **Tor** | what every app has at first |
| **VPN** | the app leaves through the VPN instead of Tor: calls, games and large downloads work then. The servers it talks to see the address of the VPN. Without a VPN the app has no internet |
| **No internet** | nothing at all, not even your own network |

* **There is no way out with your own address.** (Earlier versions had one, called *Direct*, in the Gateway desktop.)
* The VPN has to be set up first ([VPN.md](VPN.md)), and it asks for **root's password**, once for each app: a program that runs as you must not be able
  to take itself out of Tor. Back to Tor, and *No internet*, need no password.
* A change works at once, also for an app that is running. Apps from Flathub can have a way of their own just like the others. Programs for the
  terminal always go through Tor.
* In a terminal: `privos-net` (the list), `privos-net vpn discord`, `privos-net tor discord`, `privos-net block NAME`, `privos-net allow NAME`.
* Behind a Tor gateway VM everything goes through that VM, and in the *Private* session everything goes through Tor.

How it works: the desktop starts every app in a control group of its own (`privos-run`), the kernel keeps everything that the app starts in there, and the
firewall decides by the group. A program cannot leave its group, and another program cannot say that it is this app. What this does **not** protect against: an app from
Flathub is installed in your own folder, and the settings and add-ons of every app are there, too. A program that runs as you could change those of an app that may use the
VPN, and then use the VPN itself. It would get the address of the VPN, never yours.

## The net watcher

*Settings > Net watcher* shows live which app talks to which server, how much it sends and gets, and through what (Tor or the VPN). *Block* takes the internet away
from an app at once. In a terminal: `privos-net watch`.

* It runs only while the page is open, and nothing is written down. The numbers begin with the opening.
* It knows the name of a server when the app has asked for it while the page was open; otherwise it shows the address.
* It sees where to and how much, not what: the content of a connection is encrypted.
* It cannot tell the apps apart behind a Tor gateway VM.

## The app lock

Set a PIN of 4 to 12 digits in *Settings > Privacy and security > App lock*, and choose the apps in *Settings > Apps* (the lock in the row of the app). These apps then open only with the PIN, or
with the password of your account. They lock again when the screen locks, when their last window is closed, and after the time you choose. While an app is locked its windows
are not on the screen, its notifications show no text, and the bar does not show what it plays. *Files*, with the vault, can be locked, too.

**This is for the moment in which somebody else sits at your computer.** It does not encrypt what the apps have stored, and somebody who knows computers gets around it, for
example in a terminal. For that there are the vault and the encryption of the disk. After five wrong tries it waits, longer each time.

## Passwords, 2FA codes and notes

The vault of *Files* ([FILES.md](FILES.md)) has three pages of its own, also in the launcher as *Vault*:

* **Passwords:** names, passwords, website and a note for each. It makes new passwords, shows which ones are short or used twice, and takes over the list of a browser or of
  another password manager (a CSV file; PrivOS offers to delete that file afterwards, because everybody can read it).
* **Codes:** the six digits that many websites want besides the password. When a website shows its QR code, press *Read from the screen* (or `Super+C`): no phone is
  needed. A click copies the code. **Keep the recovery codes of the website somewhere else, too.** If a website refuses every code, the clock of the computer is wrong.
* **Notes:** ordinary Markdown files in the folder *Notes* of the vault, with links between them (`[[Name]]`) and boxes to tick (`- [ ]`).

A password you copy is taken out of the clipboard again after 30 seconds.

### Let the vault type for you: Super+P

Put the cursor into the name field of a login page and press `Super+P`. A card shows the logins that fit the window (by its title); the arrows choose, `Enter` types name and
password, `Tab` changes what is typed (only the password, the 2FA code ...). With `Ctrl+Enter` it presses Enter at the end as well. If the vault is locked, the card asks for its
password first.

* The text goes from the vault through a pipe to a small keyboard program and to the window in front, not through the clipboard.
* **Look at the address of the website before you press Enter.** PrivOS only sees the title of a window, and a website can call itself whatever it wants.
* It types into the window that was in front when you pressed the keys. If another one is in front by then, nothing is typed.
* After that the vault stays open until it has not been used for a while; the bar shows a green key as long as it does. A click on it locks the vault.

## QR codes on the screen: Super+C

Reads the QR codes that are visible and says what they are, before anything happens: a key for 2FA codes goes into the vault, an address can be opened or copied, a Wi-Fi network
joined, a text copied. The code has to be visible as a whole. The picture of the screen stays in memory and is not saved.

## Screenshots

`Print` for a part of the screen, `Shift+Print` for all of it. The picture is saved in `~/Pictures`, and a small card in the corner offers *Edit*, *Copy* and *Delete*.

The editor cuts, draws arrows, boxes, lines and marks, writes text, and puts **black bars** over what others should not see. The bars are part of the finished picture: what was
under them is not in the file. *Save* replaces the screenshot (a picture that is not a screenshot stays, and the edited one is saved next to it); *Copy* puts the picture
into the clipboard.

## Sharing the screen

Discord and other apps can show your screen, or one window, to others. PrivOS asks which one, and a **red sign** in the bar stays as long as somebody sees it; a click on
the sign ends it. Notifications and the open vault stay black for the others. More in [FLATPAK.md](FLATPAK.md), "Sharing the screen".

## Music

When a program plays something (the browser, a player from Flathub), the bar shows a small sign with the title. A click opens the card with pause, next, back and the position; the
media keys of the keyboard do the same, also on the lock screen. Covers are not shown: they would have to be loaded from somewhere. In a terminal: `privos-shell music play | next |
previous | stop`.

## Night light

*Settings > Displays > Night light* makes the colours warmer: always, or in the evening between two times that you choose. They change slowly, within half an hour. Screenshots
keep their real colours. PrivOS does not ask where you are to find out when the sun sets.

## When the memory is full

Without help, a Linux computer whose memory is full stands still for minutes. A small service (`privos-memguard`) prevents that: when there is next to nothing left, it ends the
program that needs the most, and the desktop says which one. In a browser that is usually one tab, not the browser. The desktop itself and everything else go on. What was not saved
in that program is lost, as in a crash.

The service sleeps until the kernel says that programs wait for memory. It has no network and writes no list: its note is there for a minute, and only you can read it.
`/usr/lib/privos/privos-memguard --look` says what it sees now. To do without it: create the empty file `/etc/privos/no-memguard` as root and restart.

## What was tested

In virtual machines, with real key presses and a real mouse: `lfs/tools/appnettest.py` (the way out of every app, looked at from the wire; the net watcher), `extrastest.py` (app
lock, screenshots, music, night light), `keeptest.py` (typing a login into a real window, reading a QR code from the screen), `vpntest.py`, `memtest.py` (full memory). Not tested: a real website login with a 2FA code, a
real Mullvad account, and the colours of a real screen.
