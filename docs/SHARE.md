# Photos from the phone, and files for a friend over Tor

Two small windows that open a door to this computer, for as long as they are open:

* **Photos from the phone.** The PC shows a QR code. The phone scans it, opens a page in its normal browser and sends photos, videos or other
  files to the PC. No app, no cable, no account, no cloud. Only inside your own local network (Wi-Fi).
* **Send over Tor.** A right click on files or folders in *Files* makes a link. A friend opens it in **Tor Browser** and loads the files
  straight from this computer. No upload to anybody in between, and it works through every router.

Closing the window closes the door. Nothing of either runs, listens or is reachable before you open such a window or after you closed it. While one is
open the bar shows a small yellow sign; a click on it brings the window to the front.

## Photos from the phone

Start it with *Photos from the phone* in the launcher, with the phone button (or a right click on an empty place) in *Files*, or with
`privos-shell phone [FOLDER]`. From the launcher the files go to `~/Pictures`; from *Files* they go to the folder that is shown. In the vault they go
**into the vault**, encrypted, without being written to the disk before.

1. The phone has to be in the same local network: the same Wi-Fi, or the Wi-Fi of the router the PC is plugged into. The hotspot of the phone works, too.
   A guest Wi-Fi often keeps devices apart from each other; then the page does not open.
2. Point the camera of the phone at the code and open the page.
3. Choose photos, videos or other files. Every one that is on the PC gets a tick in both windows.

A name that is taken gets a number, nothing is ever replaced. The date of the photo is kept. An iPhone is asked for JPEG instead of its HEIC photos. The
window closes the door by itself when nothing has come for 15 minutes.

**How it is protected.**

* The code holds the address of the PC and a random key that is made new every time. The key is in the part of the address behind the `#`, which a browser
  does not send anywhere. Everything the phone sends is encrypted and signed with it (ChaCha20-Poly1305, in the page on the phone and with OpenSSL here), so
  who has not seen the code can neither read nor send anything, and changed or repeated pieces are refused.
* The firewall gets one hole: from the addresses of the own network to one random port, and nothing else. It is a rule with an end: if the program that
  renews it is gone, the rule is gone after a minute.
* The program that speaks with the phone runs in a box (`privos-box`, profile `share`, see [BOX.md](BOX.md)): it can write into the one folder and see nothing
  else of yours, and it can open neither a connection nor a port. It gets its one port from a small helper that runs as root and does nothing else.

**What it does not protect against.**

* **The page itself comes over plain HTTP.** A computer without a name in the internet cannot have a certificate that phones believe, so there is no HTTPS.
  Somebody who only *listens* in the Wi-Fi sees that something is sent, and how much, but not what. Somebody who can *change* what goes through the Wi-Fi (the owner
  of the router, or an attacker with the Wi-Fi password and the right tools) could change the page on its way and get the photos. Use it at home, not in a café.
* Everybody who photographs the code on your screen while the window is open can send files into that folder (not read anything).
* It is the one place where something in your local network can see that there is a PC at this address at all. Normally PrivOS answers nobody.
* The phone knows what it sent, and its maker's software sees its photos anyway. The browser of the phone may keep the address in its history (without the key).

Not in the Private session, not in the Gateway desktop, and not behind a gateway VM (there the PC has no local network).
Files that go into the vault are kept in memory for a moment, so one file cannot be larger than about three quarters of the free memory in `/run`. The phone
says "no room on the PC" otherwise; send it to a normal folder then.

## Send over Tor

Choose files or folders in *Files*, right click, *Send over Tor*. (Or `privos-shell send FILE...`, or in a terminal `privos-share send [--once] FILE...`.)
Tor makes an address that ends in `.onion` and makes it known in the Tor network, which takes up to a minute; then the dot is green and the link works. *Copy*
puts it into the clipboard. The friend opens it in Tor Browser and sees a plain page with the names, the sizes and a link for each.

* A folder is loaded as a `.zip`, and several files also as one `.zip`. It is made while it is loaded: nothing is written to your disk, and it is not made
  smaller. A download that broke off can go on where it was.
* The window shows who loads what, and how far it is. *End the link when everything was loaded once* does what it says; for one more minute
  a download that broke off at its very end can still go on.
* Links that lead out of a folder are left out, and so is what you cannot read yourself. The window says how many. A file that changes after the link was made
  is not handed out any more; make a new link.
* What is in the vault cannot be sent from there. Copy it out first, so that it is your decision that it is not encrypted any more.

**How it is protected.** The address is made of a new random key for every window. Nobody can guess it, the connection is encrypted from end to end by Tor,
and neither side is told the other's IP address. The key is never stored: when the window is closed the address is gone for good. Behind the address there is
a second random word; who only knows the address (it passes through the directories of the Tor network in a blinded form) finds nothing. The program that hands the files
out runs in the same kind of box: it can read these files and nothing else.

**What it does not do.**

* **Everybody who has the link can load the files**, as often as they like, until you close the window. Send it over a chat that nobody else reads.
* Your computer has to stay on, with the window open. Tor is slow: a few MB per second at best.
* The friend sees the names of the files and what is inside them. Photos and documents often say where and by whom they were made; PrivOS does not remove that.
* Your internet provider sees that you use Tor, as always, and roughly how much goes through. That a file was sent, and to whom, it does not see.
* This is not an anonymous publishing platform. It is made for a friend and an evening, not for a public link that stays up for months.

At most four such windows at a time. Not in the Private session, the Gateway desktop or behind a gateway VM.

## What is in the image

| Part | What it does |
|---|---|
| `/usr/bin/privos-share` | `phone [FOLDER]`, `send [--once] FILE...`: both in a terminal, with the QR code as text; the windows start the same |
| `/usr/lib/privos/share/phone.py`, `send.py` | the two programs that speak with the outside: as your user, in the box |
| `/usr/lib/privos/share/web.py` | the web server both use: only what is needed, with a limit for everything |
| `/usr/lib/privos/share/page.js`, `phone.js`, `phone.html` | the page on the phone, with the encryption written out in JavaScript (a page without HTTPS may not use the browser's own) |
| `/usr/lib/privos/share-handler` | the root side (`privos-share.socket`, group `gatewayctl`): makes the port and the hole, or the address, and takes both away again |
| `set lan_open` in the firewall | where the hole is; empty at all other times (`nft list set inet privos lan_open`) |
| `lfs/branding/shell/PhoneView.qml`, `SendView.qml`, `FilesMenu.qml` | the windows, and the right-click menu |

The recipe is `lfs/stage2/97-share.sh`. The tests: `python3 -I -B lfs/tools/sharetest.py --host` (the encryption against OpenSSL, every way to send something wrong, the
`.zip` with files over 4 GB, the real firewall rules with a real browser as the phone, a small Tor network of its own), the same with an image (real
clicks in a VM), and `shellpreview.py OUT --scenario share-flow`. **Not tested:** real phones of every make, and the public Tor network.
