# PrivOS

<!-- pictures -->
<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="assets/logo/privos-logo.png">
    <img src="assets/logo/privos-logo-dark-text.png" width="260" alt="PrivOS">
  </picture>
</p>
<p align="center"><b>Early-Access-Beta</b> &nbsp;·&nbsp; Version 0.1.0 &nbsp;·&nbsp; <a href="https://privos-dev.github.io/privos/de/#download">Herunterladen</a></p>
<!-- /pictures -->

Ein privates Linux für deine Tor-Arbeit, komplett von Grund auf gebaut ([Linux From Scratch](https://www.linuxfromscratch.org/) 13.1, systemd), für **echte Computer und virtuelle Maschinen**. Wenig läuft, wenig RAM, nichts telefoniert nach Hause: alles verlässt den Rechner über Tor, und du entscheidest pro App, was stattdessen ein VPN nehmen darf. Gedacht als **Haupt-System für Tor-Arbeit** auf einem Desktop-PC, einem Laptop oder in einer VM.

*English: [README.md](README.md)*

> **Early-Access-Beta (Version 0.1.0).** Das ist eine Testversion: Es kann etwas kaputtgehen, und manches fehlt noch. Speichere darauf nichts, was du nicht verlieren darfst, und verlass dich nicht darauf, wenn deine Sicherheit davon abhängt. PrivOS wurde in virtuellen Maschinen gebaut und getestet (QEMU/KVM mit BIOS- und UEFI-Firmware; virtio-, NVMe-, SATA- und USB-Platten; mehrere Grafikgeräte; emulierter Ton; ein virtuelles WLAN-Paar; ACPI-Schlaf; Installation mit und ohne Plattenverschlüsselung). Die Treiber und Firmware für echte Rechner sind drin, aber **auf echten Geräten lief es noch nicht**. Rechne mit Ecken und Kanten und schick bitte einen `privos-hwinfo`-Bericht, wenn etwas nicht geht (siehe [docs/HARDWARE.md](docs/HARDWARE.md)). Was fehlt oder ungetestet ist, steht ehrlich unter *Gut zu wissen*.

> **Nicht verwandt mit** der KI-Plattform von [PrivOS AI](https://privos.ai/) und mit [privOS-builder](https://github.com/polkaulfield/privOS-builder), einem kleinen Ubuntu-basierten Projekt, auch wenn der Name gleich ist. Dieses PrivOS ist ein eigenes Linux-System, von Grund auf gebaut.

<!-- pictures -->
<p align="center">
  <img src="site/assets/shots/start.webp" width="49%" alt="Der Startbildschirm: Desktop, Terminal, Gateway, Private, Install">
  <img src="site/assets/shots/launcher.webp" width="49%" alt="Der Launcher über dem Desktop">
  <img src="site/assets/shots/tiled.webp" width="49%" alt="Der Systemcheck und htop nebeneinander">
  <img src="site/assets/shots/settings.webp" width="49%" alt="Die Einstellungen, Seite Privatsphäre und Sicherheit">
  <img src="site/assets/shots/gateway.webp" width="49%" alt="Das Gateway: der Zustand von Tor und der Weg jeder App ins Internet">
  <img src="site/assets/shots/private.webp" width="49%" alt="Die Private-Sitzung, die im RAM lebt">
</p>
<!-- /pictures -->

## Was drin ist

| Teil | Was |
|---|---|
| Basis | LFS 13.1 (systemd). Kein polkit, kein sudo; Software kommt als signierte Pakete über das kleine Werkzeug `privos-pkg` ([docs/PACKAGES.md](docs/PACKAGES.md)). Alle Quellen und Patches mit ihren Lizenzen: [docs/THIRD-PARTY.md](docs/THIRD-PARTY.md). |
| Kernel | Linux 7.1.8 für echte Rechner und VMs: Grafik (Intel, AMD, NVIDIA über den offenen nouveau-Treiber, virtuelle GPUs), mit den passenden 3D-Treibern (Mesa), NVMe-, SATA- und USB-Speicher, Ethernet, WLAN, Ton, Touchpads und Touchscreens; gestartet von einem initramfs, das eine verschlüsselte Platte entsperren kann. Gehärtet: `lockdown=integrity`, Yama, Landlock, nur signierte Module, kein `/dev/mem`, kexec, io_uring, userfaultfd oder debugfs, eingeschränkte `dmesg`/Kernel-Zeiger/BPF, `slab_nomerge`, `init_on_alloc`, Page-Table-Isolation, zufälliges Speicherlayout. zram-Swap (zstd) statt Swap-Partition. CPU-Microcode (Intel und AMD) wird ganz am Anfang geladen. |
| Installer | Auf dem Startbildschirm: eine Platte löschen, freien Platz neben anderen Systemen nutzen (auch Windows) oder von Hand partitionieren; optional **LUKS2-Plattenverschlüsselung**, mit einer Passphrase oder mit **einem USB-Stick als Schlüssel** (ohne den Stick startet der Rechner nicht, und die Platte ist unlesbar); UEFI und BIOS. Siehe [docs/INSTALL.md](docs/INSTALL.md) (englisch). |
| Secure Boot und TPM | Auf dem installierten System, wenn du willst: Secure Boot mit Schlüsseln, die der Rechner selbst macht (ein veränderter Kernel startet nicht), und der Chip des Rechners (TPM 2.0) bewahrt einen Teil vom Schlüssel der Platte auf (in einem anderen Rechner reicht die Passphrase allein dann nicht). Beides steht in *Einstellungen > Datenschutz*; [docs/INSTALL.md](docs/INSTALL.md) (englisch) sagt, wie es geht. |
| Startbildschirm | Ladebildschirm mit dem PrivOS-Logo, Ersteinrichtung (du wählst die Passwörter), dann die Karten: Desktop, Terminal, Gateway, Private (und Install auf einem Installationsmedium). Wird direkt auf den Framebuffer gezeichnet, von einem kleinen Python-Programm: kein Grafik-Stack nötig, er ist da, sobald der Kernel da ist. |
| Netzwerk | Kabel und **WLAN**. Zwei Modi für die Internet-Verbindung, beim Start automatisch gewählt (unten). Firewall „fail-closed“: bis die echten Regeln geladen sind, kommt nichts aus dem Rechner heraus. IPv6 ist aus. Auf Wunsch **ein VPN vor Tor** (Mullvad mit bis zu 16 Servern hintereinander und DAITA, oder jede WireGuard-Datei): [docs/VPN.md](docs/VPN.md) (englisch). |
| Desktop | [Hyprland](https://hypr.land) mit eigener Shell (Quickshell/Qt 6): Leiste, Benachrichtigungen, Programmstarter, Sperrbildschirm (Passwort deines Kontos), Power-Menü, Einstellungen. Screenshots mit Bearbeitung, Musiktasten, ein Nachtlicht, eine App-Sperre mit PIN, ein Netz-Wächter: **[docs/DESKTOP.md](docs/DESKTOP.md)** (englisch). Weiche, ruhige Animationen (abschaltbar) und ein Klangpaket. Was durchsichtig ist (Terminal, Browser), zeigt das Bild des Desktops unscharf. Terminal: [kitty](https://sw.kovidgoyal.net/kitty/) mit PrivOS-Farben, [fastfetch](https://github.com/fastfetch-cli/fastfetch) mit dem PrivOS-Logo als ASCII-Art in jedem neuen Terminal. Editor: vim. |
| Ton | PipeWire und WirePlumber vom ersten Start an: Lautsprecher, Kopfhörer, HDMI- und USB-Audio, Lautstärke- und Mikrofontasten, Systemklänge (Start, USB rein/raus, Ladegerät, Benachrichtigungen, Sperren, ...). Das Mikrofon wird nur geöffnet, wenn ein Programm es verlangt, und die Leiste zeigt ein rotes Mikrofon, solange eines aufnimmt. |
| Einstellungen | Ein Fenster (`Super+,`) für fast alles: Bildschirme, Ton, Energie, Aussehen, Tastatur und Maus, Benachrichtigungen, Datenschutz, was Programme über die Hardware erfahren, der Weg jeder App ins Internet, Netzwerk (Tor, WLAN), ein VPN vor Tor, Sprache und Zeit (Zeitzone, Uhr stellen), Updates, System, Tastenkürzel. Zwei oder mehr Bildschirme werden unterstützt. Siehe *Einstellungen*. |
| Laptops | Akku in der Leiste, Helligkeitstasten für Bildschirm und Tastaturlicht, Schlafen aus dem Power-Menü, per Deckel, Taste oder Leerlauf-Timer (die Bildschirme werden vorher gesperrt). |
| Dateien | Eine eigene Dateiverwaltung mit einem **Tresor**: Dateien, Passwörter, 2FA-Codes und Notizen, verschlüsselt mit einem eigenen Passwort ([docs/FILES.md](docs/FILES.md), englisch). Der Tresor tippt Anmeldungen für dich ein (`Super+P`) und liest QR-Codes vom Bildschirm (`Super+C`). Fotos kommen per QR-Code vom Handy, und Dateien gehen über Tor an Freunde ([docs/SHARE.md](docs/SHARE.md), englisch). |
| Hardware Spoof | Auf Wunsch nennt der Kernel den Programmen andere Namen und Nummern für die Teile des Rechners: [docs/HARDWARE-SPOOF.md](docs/HARDWARE-SPOOF.md) (englisch). |
| Gateway | Ein Desktop mit Tor-Kontrollzentrum: Verbindungsstatus, Circuits, Bridges, Log, Kill-Switch-Status und der Weg jeder App ins Internet. Siehe *Gateway*. |
| Private | Eine Gast-Sitzung, deren Home-Verzeichnis, `/tmp` und `/var/tmp` im RAM liegen; beim Verlassen gelöscht. Siehe *Private-Sitzung*. |
| Browser | **Zen Browser** (ein Browser auf Firefox-Basis, der eigene Build des Zen-Projekts) mit strengen Einstellungen, alles über Tor. Er ist **nicht der Tor Browser**. Siehe *Webbrowser*. |
| App-Boxen | `privos-box` startet ein Programm oder einen Starter-Eintrag so, dass es nur erreicht, was sein Profil erlaubt (vom Kernel durchgesetzt mit Landlock; keine virtuelle Maschine). Siehe *Ein Programm einsperren*. |
| Apps | **Flatpak**-Apps von Flathub mit eigener Verwaltung, dem **Apps**-Fenster (`Super+A`): Suche, was eine App darf in einfachen Worten (das Schlimmste zuerst), Größe vor dem Installieren, eine Download-Warteschlange mit Pause und Weiter. Eine App bekommt eine Datei, wenn du sie auswählst, und Links öffnen sich im Browser. Sie kann anderen deinen Bildschirm oder ein Fenster zeigen, mit Ton: PrivOS fragt vorher, und ein rotes Zeichen bleibt in der Leiste, solange jemand zusieht. Fremde Software in einer Sandbox, die keine virtuelle Maschine ist; ihr Netzwerkverkehr läuft über Tor (oder, pro App, über das VPN). Siehe [docs/FLATPAK.md](docs/FLATPAK.md) (englisch). |
| Werkzeuge | vim, nano, tmux, htop, fastfetch, git, ssh (Client und Server), gpg, curl, wget, jq, bsdtar/unzip, strace, wl-clipboard, grim + slurp (Screenshots); gcc, make, cmake, python, perl; `privos-hwinfo` (ein Hardware-Bericht, den man gefahrlos teilen kann) und `privos-flash` (schreibt die ISO oder das Image auf einen USB-Stick). |
| Sprache | **Englisch als Standard**, Deutsch pro Konto wählbar (`privos-lang`). US-Tastatur (andere in den Einstellungen und im Installer). |
| Konten | `root` und `user`, beide **ohne Passwort** im Image: die Ersteinrichtung (oder der Installer) lässt dich sie wählen. Nie wird etwas für dich gesetzt. `guest` gehört zur Private-Sitzung (gesperrt, kein Passwort, kein Weg hinein außer dem Startbildschirm). |
| Größe | ISO: 1,1 GB. Image: 5-GiB-Platte (sie wächst beim ersten Start auf die Größe deiner Platte), etwa 2,9 GiB Dateien, davon 524 MiB Firmware. RAM: etwa 330 MB in der Text-Konsole, etwa 440 MB mit Desktop (siehe *Gut zu wissen*). |

## Starten

### Auf einem echten Rechner

Hol dir die ISO von der **[Download-Seite](https://privos-dev.github.io/privos/de/#download)**, schreib sie auf einen USB-Stick (2 GB oder mehr) und starte den Rechner davon. PrivOS läuft, ohne installiert zu sein, und behält nichts, oder es installiert sich mit der Karte *Install* auf eine Platte. Für einen Stick, der alles behält, was du tust, gibt es das **Plattenabbild** (Image, 8 GB oder mehr). **[docs/INSTALL.md](docs/INSTALL.md)** (englisch) hat alles: den Stick schreiben unter Linux (`privos-flash`), Windows (Rufus im DD-Modus) und macOS, das Boot-Menü, Secure Boot (für den Stick aus; das installierte System kann es mit eigenen Schlüsseln nutzen), neben Windows installieren, Plattenverschlüsselung und was zu tun ist, wenn der Bildschirm schwarz bleibt (*safe graphics* im Boot-Menü). **[docs/HARDWARE.md](docs/HARDWARE.md)** sagt, welche Hardware abgedeckt ist und welche nicht.

### In einer virtuellen Maschine

**Die ISO** ist der schnellste Weg: leg sie in das DVD-Laufwerk einer Maschine für ein 64-Bit-Linux mit 3 GB RAM. Die leere Platte ist für den Installer.

```bash
truncate -s 20G privos-disk.img
qemu-system-x86_64 -enable-kvm -cpu host -smp 2 -m 3G -cdrom privos-0.1.0-x86_64.iso -drive file=privos-disk.img,format=raw,if=virtio -vga std -nic user
```

**Das Plattenabbild** (Image) ist eine Roh-Platte mit GPT und startet mit BIOS- **und** UEFI-Firmware. **Arbeite mit deiner eigenen Kopie**, denn jeder Neubau eines Images ersetzt die Datei (und alles, was du darin getan hast). Gib der Kopie einen neuen Namen: eine Platte, die du schon benutzt (ein älteres PrivOS mit deinen Dateien), wird von einer Kopie mit gleichem Namen überschrieben.

```bash
zstd -d privos-0.1.0-x86_64.img.zst -o ~/vm/privos-0.1.0.img                      # ein Release kommt als privos-VERSION-x86_64.img.zst
cp --reflink=auto lfs/privos-NEU.img ~/vm/privos-0.1.0.img                         # oder: ein Image, das du selbst gebaut hast (im Ordner des Repositorys)
```

**Mit einer Tor-Gateway-VM** (Internet nur über das Gateway; gebaut für das tor-vm-kit des Autors):

```bash
python3 <tor-vm-kit>/start-debian.py ~/vm/privos-0.1.0.img
```

PrivOS sieht die Netzwerkkarte `tor0` des Kits und schaltet von selbst in den *Gateway*-Modus (die Gateway-Karte des Startbildschirms ist dann ausgegraut: die Gateway-VM des Kits ist ja schon das Gateway).

**Reines QEMU** (aus dem Ordner `lfs` des Repositorys, Standalone-Modus mit eigenem Tor):

```bash
IMG=~/vm/privos-0.1.0.img BOOT=disk ./run-vm.sh            # Fenster wie ein echter PC (SeaBIOS -> GRUB)
IMG=~/vm/privos-0.1.0.img BOOT=disk FIRMWARE=uefi ./run-vm.sh      # dasselbe mit UEFI-Firmware (OVMF; die Pfade in run-vm.sh sind die von Arch Linux)
IMG=~/vm/privos-0.1.0.img DISK=~/vm/ziel.img STICK=~/vm/stick.img BOOT=disk ./run-vm.sh   # den Installer ausprobieren: eine leere Platte und ein USB-Stick (Schlüssel-Stick)
IMG=~/vm/privos-0.1.0.img ./run-vm.sh                      # Kernel direkt gestartet, serielle Konsole im Terminal
```

### Erster Start

Die VM zeigt den Ladebildschirm (Logo und ein laufender Balken). Weil `root` und `user` noch kein Passwort haben, folgt die Einrichtung: **Enter** auf der Willkommensseite, dann ein Passwort für `root`, dann eins für `user` (jeweils zweimal, mit Stärkeanzeige; mindestens 6 Zeichen). Danach erscheint der Startbildschirm. Die ISO fragt bei jedem Start nach den Passwörtern, weil sie nichts behält. Auf einem Installationsmedium bietet die Willkommensseite außerdem **I**: PrivOS zuerst auf eine Platte installieren (siehe [docs/INSTALL.md](docs/INSTALL.md)).

### Der Startbildschirm

| Karte | Was sie macht |
|---|---|
| **Desktop** | Der Desktop mit der Shell. **Alles geht durch Tor**, außer einer App, die du selbst auf das VPN stellst. Fragt nach dem Passwort von `user` (nicht direkt nach der Einrichtung). |
| **Terminal** | Die reine Text-Konsole mit normalem Login. |
| **Gateway** | Derselbe Desktop, mit dem Tor-Kontrollzentrum darauf: Circuits, Bridges, eine neue Identität. Fragt nach dem Passwort von `user`. |
| **Private** | Ein Gast-Desktop, der **nur im RAM lebt**: nichts bleibt, beim Abmelden oder Ausschalten ist alles weg. Kein Passwort nötig (es gibt nichts zu schützen). Alles geht durch Tor, wie beim Desktop. |
| **Install** | (Nur auf einem Installationsmedium.) Der Installer: [docs/INSTALL.md](docs/INSTALL.md). |

Tasten: `Links` / `Rechts` (oder `Tab`) wählen, `1`-`5` oder `D` `T` `G` `V` `I` springen zu einer Karte, `Enter` startet sie, `R` startet neu, `P` schaltet aus (beides fragt nach). Auf dem Ladebildschirm zeigt `Esc` die Text-Konsole.

Eine Sitzung zu verlassen (Power-Menü, `Super+M`) bringt dich zurück zum Startbildschirm, und du kannst eine andere Karte wählen: *Desktop* und *Gateway* sind derselbe Desktop mit derselben Firewall, und in *Private* geht alles durch Tor.

Wenn mit dem Startbildschirm etwas nicht stimmt: `privos.start=text` auf der Kernel-Kommandozeile (das Boot-Menü hat einen Eintrag *text mode*, oder in GRUB `e` drücken und es an die `linux`-Zeile hängen) gibt den alten Text-Login; und wenn der Startbildschirm dreimal hintereinander abstürzt, übernimmt der Text-Login von selbst.

### Tasten des Desktops

| Taste | Aktion |
|---|---|
| `Super+Enter` | Terminal (kitty; jedes neue Fenster zeigt die PrivOS-Übersicht) |
| `Super+Shift+Enter` | Ersatz-Terminal (foot), falls kitty einmal nicht startet |
| `Super` (kurz drücken) | Programmstarter (tippen, Pfeile, Enter, Esc; nochmal `Super` schließt ihn) - auch: `Super+Leertaste`, oder Logo in der Leiste anklicken |
| `Super+,` | Einstellungen (oder *Einstellungen* im Programmstarter) |
| `Super+A` | Apps (Flatpak-Apps installieren und aktualisieren; oder *Apps* im Programmstarter) |
| `Super+E` | Dateien (deine Ordner und der Tresor; oder *Dateien* im Programmstarter; siehe `docs/FILES.md`) |
| `Super+P` | der Tresor tippt eine Anmeldung in das Fenster davor (siehe `docs/DESKTOP.md`) |
| `Super+C` | die QR-Codes auf dem Bildschirm lesen |
| `Super+L` | Sperrbildschirm (entsperren mit dem Passwort deines Kontos) - auch: Schloss-Symbol in der Leiste (nicht in der Private-Sitzung: dort gibt es kein Passwort) |
| `Super+Q` | Fenster schließen |
| `Super+1` ... `5`, `Super+Shift+1` ... `5` | Arbeitsfläche wechseln / Fenster dorthin verschieben (die Zahlen in der Leiste sind anklickbar) |
| `Super+Pfeile` | Fokus bewegen |
| `Super+Strg+Links` / `Rechts` | Fokus auf den nächsten Bildschirm; mit `Shift` nimmt man das Fenster mit |
| `Super+V` / `Super+J` | Schwebend an/aus / Teilung der Kachelung drehen |
| `Super+Maus` links / rechts | Fenster verschieben / Größe ändern |
| `Super+M` | Sitzung beenden (zurück zum Startbildschirm) |
| `Druck` / `Shift+Druck` | Screenshot eines Bereichs / des ganzen Bildschirms, gespeichert in `~/Pictures`; die Karte, die erscheint, hat *Bearbeiten* (zuschneiden, Pfeile, Text, schwärzen) |
| Lautstärke-, Mikrofon-, Helligkeits-, Schlaf-, Musik-Tasten | funktionieren wie an jedem Laptop; Lautstärke und Helligkeit zeigen einen kleinen Balken, und was gerade spielt, steht in der Leiste |

In einem VM-Fenster behält der Desktop drumherum die `Super`-Taste vielleicht für sich. In einem Fenster von `run-vm.sh` gehört die ganze Tastatur PrivOS, solange die Maus darüber ist. Sonst gibt `Strg+Alt+G` dem QEMU-Fenster die Tastatur (und nimmt sie wieder weg).

Eine leere Arbeitsfläche zeigt die Systemübersicht und eine kurze Hilfe über dem Bild. Dein eigener Text kommt nach `~/.config/privos/text.txt` (die erste Zeile ist der Titel, eine Zeile `---` wird als Linie gezeichnet); *Einstellungen > Aussehen* blendet beides aus.

Ausschalten / Neustarten / Abmelden: das Ein/Aus-Symbol in der Leiste. (Es gibt kein polkit: ein kleiner systemd-Socket, den nur die Gruppe `power` erreicht, erledigt das. Als root geht `poweroff` wie gewohnt.)

### Einstellungen

`Super+,` öffnet ein Fenster für fast alles (auch: *Einstellungen* im Programmstarter, oder `privos-shell settings [Seite]`). Es ist ein normales Fenster der Shell und kostet daher kein RAM, solange es zu ist. Was du wählst, wird in `~/.config/privos/settings.json` gespeichert; was zum Compositor gehört (Bildschirme, Tastatur, Maus, Farben, Abstände, Animationen), wird zusätzlich als Lua in `~/.config/privos/hypr-user.lua` geschrieben, das `hyprland.lua` zuletzt lädt (ein Fehler in dieser Datei zeigt nur eine Benachrichtigung, der Desktop startet trotzdem). In der Private-Sitzung liegt all das im RAM und wird mit dem Rest gelöscht.

| Seite | Was du einstellen kannst |
|---|---|
| Bildschirme | Die Anordnung (zieh die Bildschirme dorthin, wo sie auf deinem Tisch stehen; sie rasten aneinander ein) und pro Bildschirm: an/aus, Auflösung, Bildwiederholrate, Skalierung (nur Größen, die zur Auflösung passen), Drehung, Spiegeln; *Erkennen* zeigt die Nummer jedes Bildschirms. Eine Änderung wird erst live probiert und fragt dann *Diese Anzeige-Einstellungen behalten?* mit 15 s Countdown: antwortet niemand (das Bild ist weg), kommen die alten Einstellungen von selbst zurück. Das **Nachtlicht** (wärmere Farben zu den Zeiten, die du wählst) und **wer zeichnet**: die Grafikkarte, oder der Prozessor, wenn eine Karte Ärger macht. |
| Ton | Ausgabe- und Eingabegerät, Lautstärken, Stummschalten, ein Testton; *Mikrofon testen* (hört höchstens 30 s zu, zeigt den Pegel, nimmt nichts auf); Systemklänge an/aus, ihre Lautstärke, der Startklang und wohin eigene Klänge kommen. |
| Energie | Der Akku; die Helligkeit von Bildschirm und Tastaturlicht; jetzt in Standby; bei Inaktivität in Standby (5 bis 60 Minuten oder nie); was das Zuklappen des Deckels tut. |
| Aussehen | Hintergrundbild (Bilder aus `~/Pictures` und `~/Wallpapers`, Füllmodus), Akzentfarbe, Abstände, Rahmenbreite, runde Ecken, Animationen (automatisch, voll, reduziert, aus), was die Leiste zeigt (Fenstertitel, Datum, RAM) und wie groß sie ist, was der leere Desktop zeigt. |
| Tastatur und Maus | Belegungen (etwa 30, mehrere gleichzeitig, Umschalten mit Alt+Shift oder anderer Taste), was Caps Lock tut, eine Compose-Taste, Tastenwiederholung, Num Lock, Zeigergeschwindigkeit und -beschleunigung, natürliches Scrollen, Linkshänder-Maus, Tippen zum Klicken. |
| Benachrichtigungen | Nicht stören; eine Test-Benachrichtigung. |
| Datenschutz | Bildschirm bei Inaktivität sperren (1 bis 60 Minuten), jetzt sperren, Konto-Passwort ändern, die **App-Sperre** (eine PIN), der **Schlüssel der Festplatte** (Schlüssel-Sticks, Passphrase, Notfall-Code, der Chip des Rechners), **Secure Boot**, was die Maschine verlässt, der Systemcheck (`privos-check`). |
| Hardware Spoof | Was Programme über die Hardware erfahren: Prozessor, Grafikkarte, Speicher, Mainboard, Seriennummern, Netzwerkkarten. Zuerst aus; braucht das root-Passwort und einen Neustart ([docs/HARDWARE-SPOOF.md](docs/HARDWARE-SPOOF.md), englisch). |
| Apps | Für jede App: **Tor**, **VPN** (fragt nach dem root-Passwort) oder **kein Internet**; und die Sperre mit der PIN. |
| Netz-Wächter | Welche App gerade mit welchem Server spricht, wie viel, und worüber. |
| Netzwerk und Tor | Zustand von Tor oder des Gateways; **WLAN** (Schalter, Netze in Reichweite, verbinden, gespeicherte Netze, verstecktes Netzwerk); im Gateway-Desktop auch *Neue Identität* und *Tor neu starten*. |
| VPN | Ein VPN vor Tor: Mullvad mit einer Kontonummer oder die WireGuard-Datei eines anderen Anbieters; die Server, einer oder bis zu 16 hintereinander (Multihop), DAITA, an und aus, Sperrlisten, der Port. Änderungen fragen nach dem root-Passwort. |
| Sprache und Zeit | English / Deutsch (die Shell startet neu), 24-Stunden-Uhr, Zeitzone **des Desktops** (die Maschine selbst bleibt auf UTC, weil eine Zeitzone einer Website oder einem Server verrät, wo du bist), **Datum und Uhrzeit stellen**, die **automatische Uhr** (über Tor, nie über NTP) und *Hardware-Uhr in Ortszeit* für Dual-Boot mit Windows. |
| Updates | Gibt es ein neueres PrivOS (über Tor gefragt, nur wenn du auf den Knopf drückst), was ist neu, herunterladen, installieren; die Version davor: als Nächstes starten oder löschen. Das Installieren fragt nach dem root-Passwort. **Browser und Apps**: Neue Versionen kommen einmal am Tag von selbst, über Tor; der Schalter dafür, *Jetzt suchen*, und der Weg zurück zur Browser-Version davor. |
| System | Was diese Maschine ist (Kernel, RAM, Platte, Tor-Version), ein Terminal, die Übersicht mit dem Logo. |
| Tastenkürzel | Die Tasten des Desktops. |

### Mehr als ein Bildschirm

Jeder Bildschirm bekommt seine eigene Leiste mit eigenen Arbeitsflächen-Zahlen (und den Titel des aktiven Fensters nur auf dem Bildschirm, auf dem es liegt). Programmstarter, Power-Menü und Benachrichtigungen erscheinen auf dem Bildschirm, an dem du gerade arbeitest; der Sperrbildschirm deckt alle Bildschirme ab; im Gateway-Desktop sitzt das Tor-Kontrollzentrum auf dem Hauptbildschirm. `Super+Strg+Links` / `Rechts` springen zum nächsten Bildschirm, mit `Shift` geht das Fenster mit. Ein Bildschirm, den du ansteckst, bekommt Leiste und Hintergrundbild von selbst; angeordnet wird er unter *Einstellungen > Bildschirme*.

Bildschirme dürfen kommen und gehen, schlafen und aufwachen: Jeder kehrt mit seinen Fenstern an seinen Platz zurück. Fehlt einer in der Mitte, rücken die anderen zusammen, so dass der Mauszeiger jeden Bildschirm erreicht. Ein Bildschirm, den du in den Einstellungen abgeschaltet hast, geht an, wenn er der einzige ist. Was du für einen Bildschirm einstellst, gilt für genau diesen: Ein anderer am selben Anschluss bekommt seine eigene Auflösung. Wird der Rechner bei ausgeschaltetem Monitor gestartet, erscheint der Startbildschirm, sobald du ihn einschaltest.

In QEMU ist ein zweiter Bildschirm `-device virtio-gpu-pci,max_outputs=2` (der PrivOS-Kernel hat den Treiber) mit einer Anzeige, die jeden Ausgang zeigt, zum Beispiel `-display gtk`. (Manche Distributionen liefern die Grafikgeräte von QEMU als eigene Pakete; unter Arch Linux ist es `qemu-hw-display-virtio-gpu-pci`.) Bildschirme an einer zweiten Grafikkarte funktionieren auch. `screenstest.py` probiert das alles mit vier virtuellen Bildschirmen aus, die im laufenden Betrieb an- und abgesteckt werden, auch bei gesperrtem Bildschirm; `settingstest.py` benutzt Hyprlands eigene virtuelle („headless“) Ausgänge. **Mit echten Bildschirmen noch nicht ausprobiert.**

### Ton und Mikrofon

Ton funktioniert vom ersten Start an (PipeWire mit WirePlumber, nichts einzurichten): Lautsprecher, Kopfhörer, HDMI- und DisplayPort-Audio und USB-Audio; ein Headset, das du einsteckst, wird sofort gefunden. Die internen Soundchips neuerer Intel-Laptops brauchen die *Sound Open Firmware*; sie ist im Image (siehe *Gut zu wissen*). *Einstellungen > Ton* hat die Geräte, die Lautstärken, einen Testton und **Mikrofon testen**. Die Lautstärke- und Mikrofontasten der Tastatur funktionieren und zeigen einen kleinen Balken. **Das Mikrofon wird nur geöffnet, wenn ein Programm es verlangt**; solange etwas aufnimmt, zeigt die Leiste ein rotes Mikrofon. Der Ton-Server spricht auch das PulseAudio-Protokoll, Programme für PulseAudio (zum Beispiel der Browser) laufen also darüber.

**Systemklänge** (in *Einstellungen > Ton* abschaltbar, Lautstärke einstellbar): eine kurze Melodie, wenn der Desktop bereit ist, ein Benachrichtigungston, ein USB-Stick oder eine Karte rein oder raus, das Ladegerät eingesteckt oder abgezogen, ein leerer Akku, Sperren und Entsperren, ein Screenshot, die Lautstärke- und Mikrofontasten, ein Fehler. Es sind 18, für PrivOS von `assets/make-sounds.py` synthetisiert (reines Python, keine aufgenommenen Samples, also nichts zu lizenzieren; die WAV-Dateien liegen in `lfs/branding/sounds/` und heißen nach der Sound-Theme-Spezifikation von freedesktop.org). Eine WAV-Datei mit demselben Namen in `~/.local/share/sounds/privos/stereo/` ersetzt einen.

```bash
privos-audio list            # die Namen der Klänge
privos-audio play NAME       # einen jetzt abspielen
privos-volume up | down | mute | mic-mute | set 40 | get
```

### Animationen

Fenster, Menüs, Benachrichtigungen und Arbeitsflächenwechsel bewegen sich weich (kurz, leise, nie im Weg). *Einstellungen > Aussehen > Animationen*: **Automatisch** (voll auf einem Rechner mit vier oder mehr Prozessorkernen, reduziert auf einem kleineren), **Voll**, **Reduziert** oder **Aus**.

Auch der Startbildschirm bewegt sich: das Logo blendet ein, die Karten kommen nacheinander herein, und die Hervorhebung gleitet von Karte zu Karte. Auf einem langsamen Bildschirm oder mit `privos.noanim` auf der Kernel-Kommandozeile entfallen diese Bewegungen.

### WLAN

*Einstellungen > Netzwerk und Tor > WLAN* und das Symbol in der Leiste: WLAN an- und ausschalten, die Netze in Reichweite mit Stärke sehen, verbinden (bei einem neuen, gesicherten Netz öffnet sich ein Passwortfeld), trennen, ein gespeichertes Netz vergessen, den Namen eines versteckten Netzes eingeben. Dasselbe von der Kommandozeile:

```bash
privos-wifi status | list | scan | saved | on | off
privos-wifi connect NAME            # fragt nach dem Passwort (nichts wird angezeigt, nichts landet auf einer Kommandozeile)
privos-wifi disconnect | forget NAME
```

[iwd](https://iwd.wiki.kernel.org/) macht die Arbeit; ein kleiner Root-Helfer (ein Socket, den nur die Gruppe `wifictl` erreicht) hält die Passwörter in `/var/lib/iwd` (nur root, Modus 600). Alles, was über WLAN geht, geht wie alles andere durch Tor: die Firewall-Regeln hängen nicht von der Art der Netzwerkkarte ab. Die Funk-Regeldatenbank (`regulatory.db`, signiert, von kernel.org) ist im Image: der Kernel kann so die Regeln des Landes anwenden, das Access Points in der Nähe ankündigen; ohne sie gelten nur die strengen Welt-Regeln, und einige 5-GHz-Kanäle sind eingeschränkt.

Nicht unterstützt: Netze mit Benutzername (WPA Enterprise) und die Anmeldeseiten von Hotel- und Café-Netzen. So eine Seite braucht einen Browser außerhalb von Tor, und den gibt es nicht; der Hotspot eines Handys ist der Ausweg. Die Private-Sitzung kann WLAN nicht ändern; sie nutzt, was verbunden ist.

### Ein VPN vor Tor

Das Netz, in dem du bist, und dein Internetanbieter können sehen, dass du Tor benutzt. Mit einem VPN davor sehen sie das VPN, und die VPN-Firma sieht, was vorher sie gesehen haben: einen Rechner, der Tor benutzt. Von Haus aus aus. *Einstellungen > VPN*, oder:

```bash
privos-vpn places                       # die Server von Mullvad (die Liste kommt durch Tor)
privos-vpn mullvad "Malmö, Sweden"      # fragt nach der Kontonummer und dem root-Passwort
privos-vpn server Norway Zurich Sweden  # drei Server hintereinander (bis zu 16); --daita on: Füllpakete auf dem Weg zum ersten
privos-vpn import DATEI.conf            # jeder andere Anbieter mit WireGuard
privos-vpn status | on | off | forget
```

Ist es eingerichtet, kann eine App das VPN **statt** Tor nehmen (*Einstellungen > Apps*): Sprachanrufe, Spiele und große Downloads gehen dann.

Fällt das VPN aus, kommt nichts hinaus, bis es wieder da ist oder du es ausschaltest: Die Firewall lässt nur die Pakete zu dem (ersten) Server durch. Was es dir bringt und was nicht, und was noch nicht ausprobiert ist (ein echtes Mullvad-Konto): [docs/VPN.md](docs/VPN.md) (englisch).

### Uhr und Zeitzone

Die Maschine selbst läuft auf UTC: eine Zeitzone verrät einer Website, wo du bist. *Einstellungen > Sprache und Zeit* stellt die **Zeitzone deines Desktops**, die 24-Stunden-Uhr und **Datum und Uhrzeit** ein. Die Uhr muss auf wenige Stunden genau stimmen, sonst verbindet sich Tor nicht; ein Rechner, der lange aus war, oder einer ohne funktionierende Uhrenbatterie braucht das einmal. **Dual-Boot mit Windows:** Windows hält die *Ortszeit* in der Hardware-Uhr, Linux hält UTC, also zeigt eines von beiden die falsche Zeit; schalte *Hardware-Uhr in Ortszeit* ein (nachdem du deine Zeitzone gewählt hast), dann stimmen beide. Von der Kommandozeile:

```bash
privos-clock status
privos-clock set "2026-12-24 10:30"
privos-clock zone Europe/Berlin
privos-clock rtc local | utc
privos-clock sync --wait          # die Uhr jetzt über Tor prüfen und sagen, was herauskam
privos-clock auto on | off | default
```

(Ein kleiner Root-Helfer hinter einem Socket, den nur die Gruppe `power` erreicht; die Private-Sitzung kann die Uhr nicht ändern.)

**Die Uhr stellt sich selbst, über Tor und nie über NTP** (NTP ginge nicht durch Tor). Das gilt dort, wo Tor auf diesem Rechner läuft; hinter einem Tor-Gateway hat das Gateway die Uhr. Drei Schritte, die die Uhr jeweils nur innerhalb von Grenzen bewegen dürfen: Eine Uhr, die *hinter* der signierten Liste des Tor-Netzes zurückliegt, wird sofort vorgestellt; eine Uhr, die weit *vorgeht* (dann kann sich Tor nicht verbinden), findet ein zweites Wegwerf-Tor, das mit einer früheren Uhr startet, die Liste liest und die Uhr auf etwa eine Stunde genau stellt; und alle ein bis drei Stunden werden ein paar Onion-Dienste unabhängiger Organisationen nach der genauen Sekunde gefragt, und ihnen wird nur geglaubt, wenn mindestens zwei übereinstimmen und die Liste des Tor-Netzes diese Zeit zulässt. Die Uhr geht nie vor das Build-Datum des Images oder die zuletzt bestätigte Zeit zurück. Was sie nicht kann: Eine Uhr, die mehr als etwa ein Jahr nachgeht, oder Bridges der Art *obfs4* (sie brauchen eine auf eine Stunde genaue Uhr, bevor sie sich verbinden) brauchen weiterhin ein einmaliges Stellen von Hand. Die Karte in den *Einstellungen* zeigt das letzte Ergebnis, `privos-clock auto off` schaltet sie ab. Der Entwurf, das Bedrohungsmodell und die Grenzen stehen in [lfs/branding/clock/DESIGN.md](lfs/branding/clock/DESIGN.md) (englisch).

### Laptops

Die Leiste zeigt den Akku (Ladung, lädt; ein Ton, wenn er knapp wird). Die **Helligkeitstasten** ändern Bildschirm und Tastaturlicht. **Schlafen** (Suspend to RAM) kommt aus dem Power-Menü, der Schlaf-Taste, dem Zuklappen des Deckels oder einem Leerlauf-Timer (*Einstellungen > Energie*); **die Bildschirme werden gesperrt, bevor der Rechner schläft**, nach dem Aufwachen siehst du also den Sperrbildschirm, und er verlangt dein Passwort. Tippen zum Klicken und natürliches Scrollen für das Touchpad stehen in *Einstellungen > Tastatur und Maus*. Ruhezustand (Hibernation) ist mit Absicht aus. Ob Schlafen geht, hängt von der Firmware ab (`cat /sys/power/mem_sleep` zeigt, was der Rechner anbietet).

### Plattenverschlüsselung

Der Installer kann das ganze System mit **LUKS2** verschlüsseln (aes-xts-plain64, Schlüsselableitung argon2id). Auf der Verschlüsselungs-Seite wählst du, was die Platte öffnet:

- **eine Passphrase** (8 Zeichen oder mehr), nach der der Rechner bei jedem Start fragt;
- **ein USB-Stick als Schlüssel**: Steckt der Stick, startet der Rechner ohne Frage; ohne ihn gibt es keinen Start, und die Platte ist nicht lesbar, auch nicht in einem anderen Rechner. Ein Notfall-Code auf Papier öffnet sie, wenn der Stick verloren ist;
- **beides**: der Stick und eine Passphrase.

Nur eine kleine `/boot`-Partition bleibt lesbar (Kernel, initramfs, Boot-Loader). Mit Verschlüsselung ist der Swap nur komprimierter RAM: eine Swap-Partition würde verraten, was im Speicher war. **Es gibt keine Rettung**, wenn die Passphrase vergessen ist oder wenn der Stick *und* der Notfall-Code weg sind. *Einstellungen > Datenschutz > Schlüssel der Festplatte* fügt später Sticks hinzu und entfernt sie. Das USB-Stick-Image selbst ist nicht verschlüsselt; installiere dafür auf eine Platte mit Verschlüsselung. Mehr: [docs/INSTALL.md](docs/INSTALL.md).

### Terminal und Systemübersicht

kitty ist das Terminal. Seine PrivOS-Einstellungen liegen in `/etc/xdg/kitty/kitty.conf`; deine eigene `~/.config/kitty/kitty.conf` wird darübergelegt. Alle Fenster teilen sich einen kitty-Prozess (`--single-instance`), ein weiteres Fenster kostet also sehr wenig RAM.

Die Systemübersicht (fastfetch mit dem Logo) erscheint nach dem Login und in jedem neuen Terminalfenster - nicht in verschachtelten Shells oder in tmux:

```bash
privos-fetch                    # nochmal anzeigen (privos-fetch --big: mit dem großen Logo)
touch ~/.config/privos/no-fetch # ausschalten (Datei löschen, damit sie zurückkommt)
```

Ihre Konfiguration ist `/etc/xdg/fastfetch/config.jsonc` (deine in `~/.config/fastfetch/config.jsonc` gewinnt); die Logo-Dateien liegen in `/usr/share/privos/fastfetch/`.

### Sprache

```bash
privos-lang          # aktuelle Sprache anzeigen
privos-lang de       # Deutsch (für dein Konto, gilt ab dem nächsten Login)
privos-lang en       # English
privos-lang --default de    # Systemstandard, nur root
```

Startbildschirm, Shell und Werkzeuge folgen ihr. Im Desktop reicht ein Klick: *Einstellungen > Sprache und Zeit*.

### System prüfen

```bash
privos-check         # Kernel-Lockdown, sysctls, Boot-Parameter, Netzmodus, Firewall, Tor, setuid-Dateien, Speicher, Dienste
```

(als root kann es auch die Firewall-Regeln lesen)

```bash
privos-hwinfo                # welche Hardware da ist und welcher Treiber sie übernommen hat (keine Seriennummern, keine Adressen, keine Namen)
privos-hwinfo -o report.txt  # dasselbe in eine Datei, zum Teilen, wenn etwas nicht geht
```

## Netzwerkmodi

`/etc/privos/netmode.conf` (`MODE=auto|gateway|standalone`, Standard `auto`). Nicht zu verwechseln mit der Karte *Gateway* auf dem Startbildschirm: der Modus sagt, woher das Internet kommt.

- **gateway** - eine Netzwerkkarte mit der MAC der tor-vm-kit-Gateway-Verbindung existiert (`GW_MAC`). PrivOS bekommt dort eine feste Adresse, seine einzige Route und der DNS gehen zum Gateway, die Firewall lässt nur TCP und DNS-zum-Gateway aus dieser Karte heraus, **es läuft kein Tor lokal**. Die zweite Karte des Kits (`ssh0`) bekommt `10.0.2.15`; die Firewall nimmt dort SSH vom Host an (siehe *SSH vom PC aus*). Nichts kann hier außerhalb von Tor laufen: die Gateway-VM ist der einzige Weg nach draußen.
- **standalone** - keine Gateway-Karte: DHCP, ein lokales Tor mit transparentem Proxy für allen TCP und DNS, und ein Kill-Switch: ist Tor aus, kommt nichts heraus.

Der gewählte Modus steht in `/run/privos/mode`. Die Leiste zeigt `gateway` oder das, was das Tor auf diesem Rechner über seine Verbindung sagt: `Tor 45 %` (gelb: es verbindet sich noch), `Tor` (grün: verbunden), `Tor offline` (gelb: es kommt nichts durch, weil das Kabel draußen ist, das WLAN weg ist oder niemand mehr antwortet; das Letzte merkt es erst nach ein bis zwei Minuten), `no Tor` (rot: es läuft nicht). Solange es nicht grün ist, kommt nichts hindurch.

## Gateway

Die Karte *Gateway* startet den Desktop mit dem Tor-Kontrollzentrum darauf: das zeigt eine leere Arbeitsfläche (öffnest du ein Fenster, deckt es das Panel zu; auf jeder leeren Arbeitsfläche ist das Panel wieder da). Die Leiste zeigt eine türkise *gateway*-Marke, der Hintergrund ist türkis und trägt das Wort GATEWAY.

Das Panel zeigt:

- **Tor**: verbunden / verbindet (mit Fortschritt und dem, was Tor gerade tut), Circuits, Streams, Geschwindigkeit in beide Richtungen, Tors Version; *New identity* und *Restart Tor*.
- **Apps**: jede App mit ihrem Weg ins Internet: Tor, das VPN oder kein Internet. Es ist dieselbe Liste wie in *Einstellungen > Apps*, die auch der *Desktop* hat.
- **Tor-Circuits**: die Relays der Circuits, die Tor gebaut hat (du → Guard → Middle → Exit, mit Land).
- **Netzwerk und Firewall**: die Netzwerkkarte, und ob der Kill-Switch geladen ist (nur Tor, oder nur das VPN, darf den Rechner verlassen).
- **Bridges** für Orte, an denen Tor blockiert ist (einfache Bridges `IP:Port Fingerprint`; Pluggable Transports wie obfs4 sind nicht installiert) und das **Tor-Log**.

Der Root-Dienst hinter dem Panel (`/run/privos/gateway.sock`, Gruppe `gatewayctl`) macht, was ein Desktop-Benutzer nicht kann: Tors Zustand über seinen Control-Socket lesen, die Bridges-Datei ändern, Tor neu starten. Er nimmt eine feste Menge an Anfragen an und sonst nichts.

Hinter dem Gateway des tor-vm-kit (Modus *gateway*) ist die Karte Gateway ausgegraut: Tor läuft dann in der Gateway-VM.

## Eine App neben Tor: über das VPN

Manches geht über Tor nicht: Sprachanrufe, Spiele, große Downloads. Dafür kann eine App das VPN **statt** Tor nehmen. Richte zuerst ein VPN ein (*Einstellungen > VPN*) und wähle dann in *Einstellungen > Apps* für die App *VPN*, oder:

```bash
privos-net                      # jede App mit einer Regel
privos-net vpn discord          # fragt nach dem root-Passwort
privos-net tor discord          # zurück
privos-net block NAME           # gar kein Internet; privos-net allow NAME nimmt es zurück
```

Die Server, mit denen so eine App spricht, sehen die Adresse des VPN. **Einen Weg mit deiner eigenen Adresse gibt es nicht:** Ohne VPN hat so eine App kein Internet, und wenn das VPN ausfällt, auch nicht.

**Eine App aus Tor herauszunehmen verlangt das Passwort von root.** Sie wieder hineinzustellen nicht. Der Grund: Alles, was als dein Benutzer läuft - ein heruntergeladenes Programm, ein Browser-Exploit - darf sich nicht selbst aus Tor herausnehmen können. Eine Bremse stoppt das Raten: jedes falsche Passwort kostet zwei Sekunden, fünf hintereinander sperren es für eine Minute.

So funktioniert es: Der Desktop startet jede App in einer eigenen Kontrollgruppe (`privos-run`, mit einem kleinen Root-Dienst dahinter), und die Firewall entscheidet nach der Gruppe. Ein Programm kann seine Gruppe nicht verlassen. Außer Apps von Flathub können nur Programme eingetragen werden, die root gehören: das Programm und jedes Verzeichnis darum dürfen für andere Benutzer nicht änderbar sein (leg es unter `/opt` oder `/usr`), sonst könnte ein Programm, das als du läuft, es austauschen. Terminal-Programme können nicht eingetragen werden. Wovor das nicht schützt, und mehr: [docs/DESKTOP.md](docs/DESKTOP.md), [docs/SECURITY.md](docs/SECURITY.md) (englisch).

## Private-Sitzung

Die Karte *Private* ist ein Desktop für das Gast-Konto, gebaut so, dass **nichts davon bleibt**:

- Sein Home-Verzeichnis ist ein frisches **tmpfs** (RAM), gefüllt aus `/etc/skel`, höchstens die Hälfte des RAM. Downloads, ein Browser-Profil, Shell-Verlauf, Einstellungen, Caches - alles existiert nur im RAM.
- `/tmp` und `/dev/shm` sind sowieso RAM; `/var/tmp` (der einzige andere Ort, an dem alle schreiben dürfen) wird für die Sitzung ein tmpfs; ebenso `/run/user/...` und die Login-Protokolle (`/var/log/wtmp`, `/var/log/lastlog` bekommen RAM-Kopien, die Platte erfährt also nicht einmal, dass ein Gast angemeldet war). Das System-Journal liegt im RAM, der Swap ist zram (komprimierter RAM), Core-Dumps sind aus.
- Das Home des `guest` auf der Platte ist ein leeres Verzeichnis, das root gehört: ohne den RAM-Mount kann dort nichts geschrieben werden. Der Gast hat kein Passwort und kein sudo; der einzige Weg hinein ist der Startbildschirm.
- Alles geht über Tor, genau wie beim Desktop (strenge Firewall). Kein Sperrbildschirm: es gibt kein Passwort zum Entsperren.
- Endet die Sitzung (Abmelden, `Super+M`, Ausschalten), **beendet der Startbildschirm jeden Prozess des Gasts, hängt alles aus und löscht, was der Gast an gemeinsamen Orten hinterlassen hat**, bevor er das Menü wieder zeigt. Ein Dienst macht dasselbe beim Start, nach einem Absturz oder Stromausfall. Der Startbildschirm merkt sich die letzte Wahl auf der Platte - aber nie, dass es *Private* war (nur im RAM).
- Die Leiste zeigt eine rosa *private*-Marke mit dem RAM, den die Sitzung belegt; der Hintergrund ist rosa und trägt das Wort PRIVATE; das Power-Menü erinnert dich daran.

Der Test (`lfs/tools/starttest.py`) schreibt in einer Private-Sitzung eine Markierung und durchsucht danach das **ganze Platten-Image**: sie ist nicht da (und eine Kontrollmarkierung, die außerhalb der Sitzung geschrieben wurde, wird gefunden, die Suche funktioniert also).

Wovor es **nicht** schützt: vor jemandem, der den Host kontrolliert (ein VM-Snapshot enthält den RAM), und vor Tors eigenem Zustand, den das System in jeder Sitzung auf der Platte behält (welche Relays es benutzt - nicht, was du getan hast).

## Webbrowser

Der Browser ist **Zen Browser**, der eigene fertige Linux-Build des Zen-Projekts (ohne seinen Updater und den Ping-Sender; die Version steht in `docs/THIRD-PARTY.md`). Zen ist ein Browser auf Firefox-Basis: Die Engine darunter ist die von Firefox, die Oberfläche ist Zens eigene (Tabs in einer Seitenleiste, Spaces, „Mods“). **Er ist nicht der Tor Browser.** Alles, was er sendet, läuft durch Tor, weil die Firewall es dorthin leitet (außer du stellst ihn in *Einstellungen > Apps* auf das VPN); Zen hat keine Proxy-Einstellung (auf *keiner* gesperrt). Der Tor Browser tut aber zwei Dinge mehr, die hier fehlen: Er lässt alle seine Nutzer gleich aussehen, und er legt jede Seite auf einen eigenen Tor-Pfad. Hier kann eine Seite dich weiterhin an dem erkennen, was der Browser verrät und womit du dich anmeldest, und Seiten, die du gleichzeitig öffnest, können sich dasselbe Exit-Relay teilen. „Durch Tor“ heißt nicht „anonym“.

Was PrivOS einstellt (`distribution/policies.json` und `privos.cfg` in `/usr/lib/zen`; `lfs/tools/browsertest.py` prüft jeden Wert in einem laufenden Zen):

- **Er telefoniert nicht nach Hause.** Telemetrie, Studien, Absturzberichte, Update-Prüfungen, Safe-Browsing-Abfragen (sie schicken Hashes der besuchten Adressen an Google), Captive-Portal- und Verbindungsprüfung, Standort, DNS-over-HTTPS, Suchvorschläge, gesponserte Kacheln, die KI-Funktionen (Chat, Link-Vorschau, intelligente Tab-Gruppen, Übersetzung), Firefox-Konten, WebRTC, Push-Nachrichten, DRM sowie Zens eigene Startseiten und Update-Hinweise sind aus und gesperrt. Übrig bleiben Mozillas *Remote-Settings*-Server (Sperrlisten, Zertifikats-Rückrufdaten, Suchmaschinen-Definitionen), über Tor gefragt: Im Test hat ein frisches Profil, das niemand angefasst hat, nur diesen einen Namen angefragt und keinen anderen (`docs/SECURITY.md`). Zens eigene Extras (Mods, Live-Ordner, Integrationen, Teilen) sind in einem frischen Profil nicht aktiv und holen, soweit der Code des Builds es zeigt, erst etwas, wenn du sie einrichtest (aus dem Code gelesen, nicht einzeln getestet).
- **Der Nur-HTTPS-Modus ist erzwungen** (mindestens TLS 1.2). Standard-Suchmaschine ist DuckDuckGo: Was du in die Adresszeile tippst, geht dorthin, durch Tor.
- **Onion-Seiten öffnen sich** (`http://….onion`), weil hier Tor die Namen auflöst. Eine Seite, auf die du von einer Onion-Seite kommst, erfährt deren Adresse nicht. Nimmt Zen das VPN, lehnt er Onion-Namen ab wie jeder Firefox: Der Nameserver des VPN soll sie nicht sehen.
- **Der Fingerabdruck-Schutz ist an** (`privacy.resistFingerprinting` mit Letterboxing; in `about:config` abschaltbar): Zeitzone UTC, Sprache en-US, eine gerundete Seitengröße (daher die Ränder um eine Seite), ein allgemeiner User-Agent (er sagt Firefox, nicht Zen), grobe Zeitgeber. Manche Seiten zeigen dann falsche Uhrzeiten oder können ihren dunklen Modus nicht nutzen. Er verbirgt weniger als der Tor Browser (die Zahl der Prozessorkerne zum Beispiel bleibt sichtbar).
- **Sandbox:** Seiten-, Medien- und Utility-Prozesse laufen mit einem seccomp-Filter, ohne neue Rechte, in eigenen Namensräumen und mit leerem Wurzelverzeichnis (deshalb hat der Kernel `CONFIG_USER_NS=y`). **Der Netzwerkcode läuft im Hauptprozess, und der hat keine Sandbox** (wie in jedem Firefox; diese Version der Engine hat keinen eigenen Netzwerkprozess, der Firefox ESR, den PrivOS vor Zen hatte, hatte einen).
- **Ton funktioniert** (Zen spielt über die PulseAudio-Clientbibliothek, PrivOS' Klangserver ist PipeWire: Der Test spielt einen Ton in einer Seite und findet ihn auf der virtuellen Soundkarte), und **Emoji- und CJK-Schriften** (Noto) sind im Image.
- **Kein DRM, kein H.264:** DRM (Widevine, das Zen zur Laufzeit nachladen würde) ist gesperrt, und die Codec-Bibliothek (ffmpeg) ist nicht im Image, der Browser meldet selbst keinen H.264-Decoder. Netflix und Ähnliches spielt nicht, ebenso wenig ein Video, das nur als MP4/H.264 vorliegt. VP9, AV1, Opus, Vorbis, MP3, FLAC und AAC meldet er als abspielbar (gemeldet, nicht jedes einzeln ausprobiert).
- **Neue Versionen kommen von selbst.** Zen veröffentlicht etwa einmal pro Woche eine. PrivOS schaut einmal am Tag nach, über Tor, probiert die neue Version aus und benutzt sie ab dem nächsten Start des Browsers; *Einstellungen > Updates* hat den Schalter dafür und den Weg zurück zur Version davor ([docs/UPDATE.md](docs/UPDATE.md), englisch). **Der Build ist nicht signiert**: Zen veröffentlicht keine Signatur für seine Releases, darum vergleicht PrivOS jeden Download mit der SHA-256, die GitHub für die Datei zeigt. Das belegt, dass es die Datei ist, die GitHub zum Release hält, nicht, wer sie gebaut hat. Behandle den Browser als das Programm dieses Rechners, das am ehesten angegriffen wird, und nimm für riskante Seiten eine *Private*-Sitzung. (Eine `privos-box`-Box geht mit Zen so, wie sie ausgeliefert wird, nicht: Seine eigene Sandbox muss `/proc/self/uid_map` beschreiben, was die Box verweigert, und es erscheint kein Fenster. Sie startet mit unversehrter eigener Sandbox, wenn die Box `/proc` beschreibbar macht (`--rw /proc`), mit einem Preis: Das Programm in der Box kann dann die `/proc`-Dateien deiner anderen Prozesse beschreiben. Nichts steckt Zen von selbst in eine Box; siehe `docs/BOX.md`.)
- **Erster Start:** Zen zeigt keine Startseite, keinen Assistenten und keinen Hinweis: PrivOS markiert den Willkommens-Assistenten als gesehen und leert die Seiten für den ersten Start und „Was ist neu“.
- **Er sieht aus wie der Desktop:** schwarz und grau, dieselbe Schrift, dünne Rahmen, gerade Ecken; die Suche ist aufgebaut wie der Programmstarter, und wo das Fenster leer ist, scheint der Desktop unscharf durch. Ein privates Fenster ist rosa. Ein Link aus einem anderen Programm öffnet sich in einem kleinen Fenster in der Mitte des Bildschirms (`Strg+O` holt ihn dort ins eigentliche Browserfenster, `Strg+W` schließt es). Auch die Fenster zum Öffnen und Speichern von Dateien passen dazu. Zwei kleine Dateien im Profil (`chrome/userChrome.css` und `userContent.css`) laden das Aussehen aus `/usr/share/privos/zen`; liegen dort schon eigene Dateien von dir, lässt PrivOS sie in Ruhe. Abschalten in `about:config`: `privos.look` = false bringt Zens eigenes Aussehen zurück, `zen.widget.linux.transparency` = false macht Schwarz statt Glas. Es tritt auch zurück, wenn du Zen auf seine hellen Farben stellst. Webseiten sehen davon nichts: Der Test nimmt an einer Seite 178 000 Messwerte, mit dem Aussehen und ohne, und sie sind gleich.
- **Wo er Dinge ablegt:** Das Profil liegt in `~/.config/zen`, Zwischenspeicher in `~/.cache/zen`, der Web-Cache ist abgeschaltet. In der *Private*-Sitzung liegt alles im RAM und ist weg, wenn du sie verlässt.

Größe und Tempo (VM mit 4 CPUs ohne GPU, Mesas Software-Renderer): 415 MB auf der Platte, ein Fenster nach wenigen Sekunden, 360 bis 400 MB weniger freier Speicher für einen leeren Tab (drei kleine Tabs: 435 bis 485 MB; zehn bis vierzehn Prozesse; die Streuung liegt zwischen den Läufen). Er ist auf einem emulierten Nehalem-Prozessor (2008, SSE4.2, kein AVX) gestartet und gelaufen; ältere wurden nicht probiert. Er wurde **nicht** auf echter Grafik-Hardware ausprobiert und nicht mit einer echten Tor-Verbindung (die Tests ersetzen Tor durch einen Stellvertreter, damit sie genau sehen, was Zen sendet). Zen Browser ist ein eigenes Projekt, und PrivOS ist weder mit ihm noch mit Mozilla verbunden und wird von keinem von beiden empfohlen; Firefox ist eine Marke der Mozilla Foundation.

## Ein Programm einsperren

`privos-box` startet ein Programm so, dass es und alles, was es startet, nur erreicht, was ein *Profil* erlaubt. Der Kernel setzt das durch (Landlock). Ein Bildbetrachter kann dann genau das eine Bild lesen, das er bekommen hat, und sonst nichts von dir; ein Browser kommt nicht an `~/.ssh`, deine anderen Punkt-Ordner, den Tresor oder die Root-Hilfsdienst-Sockets von PrivOS.

```bash
privos-box --profile untrusted --rw ~/job -- ./tool   # Systemdateien nur lesen, ~/job beschreibbar, kein TCP, sonst nichts von dir
privos-box explain browser                            # was ein Profil erlaubt (startet nichts)
privos-box set imv viewer                             # ein Starter-Eintrag, der immer in der Box läuft
privos-box apps                                       # welche App in welcher Box läuft
```

Die Profile liegen in `/etc/privos/box/` (`untrusted`, `viewer`, `browser`, `browser-strict` und ein paar Bausteine); deine eigenen Dateien in `~/.config/privos/box/` können nur etwas hinzufügen. Kann der Kernel nicht alles durchsetzen, was eine Box verlangt, startet `privos-box` nicht (`--best-effort` startet trotzdem und warnt laut). **Zen startet in der `browser`-Box, so wie sie ausgeliefert wird, nicht**: Seine eigene Sandbox braucht ein beschreibbares `/proc`, das kein Profil standardmäßig erlaubt; [docs/BOX.md](docs/BOX.md) hat die Messungen und sagt, was der Umweg kostet.

Was es **nicht** ist: eine virtuelle Maschine oder eine vollständige Sandbox. Das Programm läuft weiter als derselbe Benutzer auf demselben Wayland-Desktop. Landlock im Kernel des Images (ABI 9) hält weder UDP noch Änderungen an Datei-Metadaten (`chmod`) noch Code auf, der schon läuft, und ein Programm kann alles benutzen, was der Compositor jedem Fenster anbietet. [docs/BOX.md](docs/BOX.md) (englisch) listet diese Grenzen, die Profilsprache, die Tests und warum der Browser in seiner mitgelieferten Box nicht startet (er hat eine eigene Sandbox).

## Software installieren

Es gibt kein `sudo` und keinen Paketmanager einer Distribution. Drei Wege, vom einfachen zum geprüften: als root (`su -`) aus dem Quelltext bauen (`./configure --prefix=/usr/local && make && make install`; das Abbild hat `gcc` und `make`), einen Tarball nach `/opt/NAME` entpacken und nach `/usr/local/bin` verlinken, oder **`privos-pkg`** (Kurzname `pkg`) mit signierten Paketen:

```bash
privos-pkg install hello-1.0-x86_64.pkg.tar   # prüft die Signatur, fragt nach dem root-Passwort, installiert nach /opt/hello
privos-pkg list; privos-pkg verify            # was installiert ist; sind die Dateien noch so wie installiert?
privos-pkg remove hello
privos-pkg key add ~/mykey.pem.pub mykey      # wessen Signaturen du annimmst: PrivOS liefert keinen Schlüssel mit, er gehört dir
```

Die Anfrage des Desktop-Nutzers geht an einen kleinen root-Helfer an einem systemd-Socket (wie das Ausschalten-Menü). Er fragt nach dem **root**-Passwort, mit derselben Bremse wie der Schalter für Apps, und kopiert nur Dateien, deren Signatur und Prüfsummen er geprüft hat; `su -` startet das Werkzeug direkt. Pakete kommen nach `/opt/NAME`, nie über eine Datei des Basissystems, enthalten keine Installationsskripte, und eine unterbrochene Installation bringt `privos-pkg repair` zu Ende. Eine Paketquelle kann ein Ordner, ein USB-Stick oder eine Webadresse (über Tor) sein. Was es **nicht** abdeckt: Ein signiertes Paket ist nicht harmlos (seine Programme laufen mit deinen Rechten, ohne Sandbox), jeder vertraute Schlüssel darf alles signieren, und es gibt keinen Widerruf. Wie du einen eigenen Schlüssel und eigene Pakete machst, und die Grenzen: [docs/PACKAGES.md](docs/PACKAGES.md) (englisch).

**Flatpak-Apps** (die üblichen Desktop-Programme) kommen über das **Apps**-Fenster (`Super+A`, oder *Apps* im Programmstarter): „Flathub einrichten“ fügt Flathub nur zu *deinem* Konto hinzu, nachdem der Fingerabdruck seines Schlüssels geprüft wurde; dann suchst du, liest, was eine App darf, und installierst. Jede App läuft in einer eigenen Sandbox, und was sie angefragt hat, kannst du abschalten. Neue Versionen kommen einmal am Tag von selbst (*Einstellungen > Updates*); eine, die mehr dürfen will als vorher, wartet auf dein Ja. Apps sind Fremdsoftware: PrivOS prüft, dass ein Download das ist, was die Quelle veröffentlicht hat (ihre Signatur), nicht dass er gut ist, und eine Sandbox ist keine virtuelle Maschine. Flatpak braucht die User-Namespaces, die der Kernel an hat (siehe *Gut zu wissen*). Die Einzelheiten, und was getestet wurde und was nicht: [docs/FLATPAK.md](docs/FLATPAK.md) (englisch).

## SSH vom PC aus (tor-vm-kit)

Im Gateway-Modus nimmt die VM SSH nur auf der Karte `ssh0` des Kits an - sonst nirgends, und nur mit Schlüssel (keine Passwörter, kein root). systemd lauscht und startet `sshd` pro Verbindung, es läuft also nichts, solange niemand verbunden ist. Die VM erzeugt ihren eigenen Host-Schlüssel bei der ersten Verbindung.

Leg deinen öffentlichen Schlüssel in die `~/.ssh/authorized_keys` von `user` (in der VM: `mkdir -p ~/.ssh && vim ~/.ssh/authorized_keys`), dann auf deinem PC:

```bash
ssh -p 22228 user@127.0.0.1
```

## Platte

Das Root-Dateisystem wächst mit der Platte: beim ersten Start werden Partition 3 und ihr ext4-Dateisystem bis ans Ende der Platte erweitert (ein USB-Stick oder eine virtuelle Platte, die du auf dem Host mit `qemu-img resize disk.img +10G` vergrößert hast, solange die VM aus ist). Installierte Systeme wachsen genauso, mit oder ohne Verschlüsselung.

## Selbst bauen

Alles wird **ohne root** (User-Namespaces) in `lfs/` gebaut. Der Host braucht QEMU zum Testen, Python 3 und die üblichen Build-Werkzeuge. Die Quellen (etwa 7 GB) werden einmal heruntergeladen. Schritt für Schritt, mit den Voraussetzungen und den Hinweisen zur Reproduzierbarkeit: **[docs/BUILDING.md](docs/BUILDING.md)** (englisch).

```bash
cd lfs                                                    # im Ordner des Repositorys
./fetch.sh && ./all.sh                                    # Basissystem (LFS-Buch, ~Stunden)
for g in A B C F G H I J K L; do ./stage3.sh $g; done       # Tor, Grafik + Hyprland, Qt + Quickshell + Werkzeuge, Ton + WLAN + Plattenverschlüsselung, GTK + Schriften + Zen, Flatpak, die Pixelschrift, Grafiktreiber, Portale, Bildschirm teilen + Secure Boot (wiederaufnehmbar)
./stage2.sh kernel                                        # der gehärtete Kernel
python3 -I tools/pick-firmware.py rootfs --tarball ... --intel-microcode ... --regdb ... --sof ...   # die Firmware, die die Module verlangen, die WLAN-Regeln, Sound Open Firmware
./stage2.sh config                                        # PrivOS-Konfiguration: Benutzer, Netzwerkmodi, i18n, Härtung, Sitzung, Shell, Startbildschirm, Installer, ...
./stage2.sh stage                                         # Image-Baum ohne Build-Reste
IMG=privos-new.img STAGE=stage ./mkimage.sh 5G            # bootfähiges Image (BIOS + UEFI) unter einem NEUEN Namen
./mkiso.sh privos-new.iso                                 # dasselbe System als ISO
```

`./stage2.sh config && ./stage2.sh stage && IMG=... STAGE=stage ./mkimage.sh 5G` (etwa anderthalb Minuten) ist alles, was du nach einer Änderung in `lfs/branding/` (Shell, Hyprland-Konfiguration, Skripte, Übersetzungen in `branding/i18n/de.po`) oder `lfs/stage2/` brauchst. `mkimage.sh` weigert sich, eine Datei zu überschreiben: ein Disk-Image, das eine virtuelle Maschine geöffnet hat, wird zerstört, wenn man es an Ort und Stelle neu baut.

Tests laufen in QEMU ohne Fenster (`lfs/tools/`); **lass sie auf einer Wegwerf-Kopie laufen** (`cp --reflink=always`), sie setzen Wegwerf-Passwörter:

| Test | Was er prüft |
|---|---|
| `testall.py` | lässt alle folgenden Tests in einem Zug laufen (erst die Host-Tests, dann die VM-Tests zwei gleichzeitig, jeder auf einer eigenen Kopie des Images) und gibt eine Tabelle aus: `python3 -I tools/testall.py IMAGE OUTDIR` |
| `boottest.py` | bootet das Image wie ein PC: BIOS und UEFI, virtio- / NVMe- / SATA- / USB- / SCSI-Platten, direkter Kernel-Start, das Wachsen der Platte beim ersten Start, der Safe-Graphics-Eintrag |
| `isotest.py`, `isocheck.py` | die ISO: Starts von einer DVD und von Sticks mit BIOS und UEFI, ihr Menü, ein beschädigtes Medium, ein fehlendes, zu wenig Speicher, der Desktop; auf sie wird nie geschrieben; Datei für Datei dasselbe PrivOS wie im Image |
| `installtest.py`, `installuitest.py` | der Installer: jede Methode (löschen, freier Platz, manuell, mit und ohne Verschlüsselung) unter BIOS und UEFI, dann das installierte System allein gebootet; die Installer-Bildschirme mit echten Tastendrücken |
| `placestest.py` | auf dem Host, ohne VM: wo die Bildschirme stehen, wenn welche abgesteckt sind, schlafen, abgeschaltet oder von Hand angeordnet sind (die Regeln, die die Shell Hyprland gibt), und 4000 zufällige Schreibtische |
| `uianimtest.py` | auf dem Host, ohne VM: die Bewegungen des Startbildschirms (Logo einblenden, Karten hereinkommen, Hervorhebung gleiten) und dass sie mit `privos.noanim` oder auf einem langsamen Bildschirm aus sind |
| `starttest.py` | der Startbildschirm mit echten Tastendrücken, Pixel für Pixel gegen dieselben auf dem Host gerenderten Szenen: Ladebildschirm, Einrichtung, die Karten, Terminal, Desktop (falsches Passwort, Sitzung), **Private** (RAM-Mounts, Aufräumen, nichts auf der Platte) |
| `shelltest.py`, `settingstest.py` | Desktop und Shell mit Mausklicks und Tasten (Leiste, Benachrichtigungen, Starter, Arbeitsflächen, Sperrbildschirm, Power-Menü, kitty, Speicher) und jede Einstellungsseite samt dem, was sie mit der Maschine macht |
| `screenstest.py` | mehrere Bildschirme: vier virtuelle mit eigenen Namen, Größen und Bildraten, die im laufenden Betrieb und bei gesperrtem Bildschirm kommen und gehen, alle aus und wieder an, ein anderer Bildschirm am selben Anschluss, Bildschirme an einer zweiten Grafikkarte |
| `gwtest.py`, `appnettest.py` | das Gateway (Root-Dienst, Panel) und der Weg jeder App ins Internet (Tor, VPN, nichts: Kontrollgruppen, Firewall, Passwort-Bremse, der Netz-Wächter) - ohne echten Netzwerkverkehr |
| `extrastest.py`, `keeptest.py`, `sharetest.py` | mit echten Tasten und einer echten Maus: die App-Sperre, Screenshots und ihre Bearbeitung, Musik, das Nachtlicht; Anmeldungen, die in ein Fenster getippt werden, 2FA-Codes, QR-Codes; Fotos vom Handy und Dateien über Tor (die Verschlüsselung, das Loch in der Firewall, Besucher mit bösen Absichten) |
| `filestest.py`, `opentest.py` | der Helfer von *Dateien* und des Tresors; Dateien öffnen sich im richtigen Programm und hinterlassen keine Spur |
| `flatpaktest.py`, `appstest.py`, `portaltest.py` | Flatpak mit einer Quelle, die in der VM gebaut wird (installieren, aktualisieren, beschädigte und unsignierte Updates, die täglichen Updates); das Apps-Fenster; eine App in ihrer Sandbox bekommt eine Datei, öffnet einen Link, zeigt eine Benachrichtigung und kommt an keine Programme draußen heran |
| `casttest.py` | den Bildschirm teilen: was eine App in einer Sandbox zu sehen bekommt, was schwarz bleibt, der Ton, und wie es endet |
| `secureboottest.py`, `chiptest.py` | Secure Boot mit eigenen Schlüsseln des Rechners, in einem UEFI, das es durchsetzt; der Chip des Rechners (TPM) als Schlüssel der Platte |
| `keysticktest.py` | der Schlüssel-Stick: Starts mit ihm, ohne ihn, mit dem Notfall-Code, mit Passphrase, ein zweiter Stick, ein verlorener, das Abziehen |
| `spooftest.py` | der Hardware Spoof: was jede Art zu fragen damit antwortet, und dass eine falsche Einstellung nichts aufhält |
| `gfxdrawtest.py` | wer den Desktop zeichnet, die Grafikkarte oder der Prozessor: eine erfundene Karte, die funktioniert, abstürzt, hängt oder falsch zeichnet |
| `memtest.py` | ein Programm frisst den ganzen Arbeitsspeicher: Nur dieses Programm wird beendet, der Desktop läuft weiter und antwortet die ganze Zeit |
| `hardentest.py` | der Kernel nimmt kein Modul ohne die richtige Signatur; die üblichen Wege eines normalen Benutzers zu mehr Rechten; kein Programm kann die Tastatur belauschen; jeder Dienst, der beendet wird, kommt von selbst wieder |
| `boxtest.py` | `privos-box`: rund neunzig einzelne Handlungen in echten Boxen, kaputte und zufällige Profile, auf dem Host und auf dem Kernel des Images |
| `vpntest.py` | das VPN vor Tor: Nur WireGuard zu dem (ersten) Server verlässt die Netzwerkkarte, und gar nichts, wenn er schweigt, etwas kaputt ist oder die Einstellungen beschädigt sind; Reihen von bis zu 16 Servern, von denen jeder nur seine Nachbarn sieht; DAITA; die Anmeldung bei einem Stellvertreter für Mullvad über HTTPS und Einstellungen > VPN |
| `updatetest.py`, `updatenettest.py` | Updates: jede Art von geänderter Einstellung, der Stromausfall bei jedem Schritt, eine neue Version, die nicht startet, der Rückweg; Signaturen, beschädigte und alte Antworten, ein Download über eine Verbindung, die abbricht, und der ganze Weg in Einstellungen > Updates mit einem Stellvertreter für die Seite des Projekts |
| `audiotest.py` | Ton-Server, Geräte, Lautstärketasten, die Mikrofon-Anzeige, Systemklänge, die aus einer Aufnahme der virtuellen Soundkarte erkannt werden, Animationsprofile |
| `browsertest.py` | Zen: aus dem Starter als natives Wayland-Fenster gestartet, die Sandbox jedes Prozesses, jede gesperrte Einstellung aus dem laufenden Browser zurückgelesen, und dass **alles, was er sendet, an Tors beiden Türen endet** (Tor ist durch einen Platzhalter ersetzt, der Namen und Verbindungen aufzeichnet, mit einem Mitschneider auf einer zweiten Leitung, dem Verwerf-Zähler der Firewall und je einer positiven und negativen Kontrolle); sein Aussehen (Dateien, Farben, Glas, das Datei-Fenster, beide Schalter, und dass eine Webseite mit und ohne dasselbe misst); Ton, Tempo des Software-Renderers, die Private-Sitzung (ein besuchter Name steht nach einer Desktop-Sitzung im Plattenabbild, nach einer Private-Sitzung nicht) |
| `zenuptest.py` | der Browser aktualisiert sich selbst: bösartige Archive, abgebrochene Downloads, eine neue Version, die nicht läuft, der Weg hin und zurück, mit einem Stellvertreter für GitHub |
| `audioeventtest.py` | auf dem Host, ohne VM: zu welchem Klang die Stecker-, Ladegerät- und Akku-Ereignisse des Kernels führen (die Logik von `privos-audio`) |
| `wifitest.py`, `clocktest.py` | WLAN mit zwei virtuellen Funkgeräten (Access Point, falsches und richtiges Passwort, gespeicherte Netze, schlechte Eingaben) und der Uhr-Helfer (stellen, Zeitzone, Hardware-Uhr in Ortszeit, Ablehnungen) |
| `pkgtest.py` | der Paketmanager: auf dem Host, ohne VM (rund 1000 Prüfungen: feindliche und kaputte Pakete, der Stromausfall bei jedem Schritt einer Installation, Protokoll und Bremse des root-Helfers, Paketquellen, die Befehlszeile, deutsche Texte) und in einer VM (der echte Helfer unter systemd, `guest` abgewiesen, die Bremse, ein echter Stromausfall) |
| `timesynctest.py`, `timesyncvmtest.py` | die automatische Uhr: auf dem Host, ohne VM, mit simulierter Uhr, simuliertem Tor und simulierten Onion-Diensten (Uhren um Stunden, Tage und Jahre falsch, in beide Richtungen, unerreichbare Quellen, ein Lügner unter mehreren, nur Lügner, die Grenzen, Hardware-Uhr-Modi, Sprünge und Pausen, Neustarts, die Private-Sitzung); in einer VM die Dienste, die Kommandozeile, der Uhr-Shim und der Start der Probe mit dem echten Tor (dort ohne Netz), und der ganze Abgleich, die Karte in den Einstellungen und ein Neustart mit geleerter Hardware-Uhr gegen einen Stellvertreter für Tor und die Onion-Dienste |
| `tornettest.py` | **nicht Teil von `testall.py`, er braucht das echte Internet:** Eine VM verbindet sich mit dem echten Tor-Netz; die Leiste, ein Programm, Zen und eine Onion-Seite durch Tor, Kabel raus und wieder rein, eine Leitung, auf der niemand antwortet, das Gateway-Panel, Uhren, die um Tage und Jahre falsch gehen, die Liste der Zeitquellen; und jedes Paket, das die VM verließ, muss DHCP, ARP oder eine Verbindung zu einem Relay aus Tors eigenen Listen sein |
| `suspendtest.py`, `batterytest.py`, `brightnesstest.py` | Schlafen und Aufwachen (die Bildschirme sind vor dem Schlafen gesperrt und nach dem Aufwachen noch gesperrt), Akku, Helligkeit |
| `gpudrvtest.py`, `gfxtest.py`, `fbdepthtest.py`, `hwinfotest.py`, `flashtest.py` | Grafiktreiber und das Safe-Graphics-Netz, die Framebuffer-Tiefe, der Hardware-Bericht, das USB-Flash-Werkzeug |
| `installunittest.py`, `pmbrcheck.py` | auf dem Host, ohne VM: Teile des Installers (welche anderen Systeme ins Bootmenü kommen, das Boot-Flag des Protective MBR) und die Prüfung, die ein Image so liest wie die strengste UEFI-Firmware (EDK2 von vor Juli 2021 ignoriert einen Stick, dessen Protective MBR das Boot-Flag hat, und die Firmware von QEMU zeigt das nie) |
| `sshtest.py`, `freshcheck.py`, `ttytest.py` | SSH im Gateway-Modus, ein frisches Image, die reine Text-Konsole (`privos.start=text`) |
| `sitecheck.py`, `sitepics.py` | die Website (`site/`): der Check baut sie mit und ohne Release und prüft Links, Bilder, Prüfsummen, Englisch und Deutsch im Gleichschritt, Kontrast; `sitepics.py` nimmt ihre Desktop-Bilder in einer Test-VM auf |
| `neutraltest.py`, `imagescantest.py` | auf dem Rechner, ohne VM, mit erfundenen Namen: Name und Kernel-Version des Bau-PCs verschwinden aus dem fertigen Baum (`lfs/stage2/neutral.py`, letzter Schritt von `./stage2.sh config`), und der Abbild-Scan (`release.py image`) findet in kleine erfundene Abbilder gesteckte Wörter, auch in komprimierten Dateien |
| `uipreview.py`, `shellpreview.py`, `i18ncheck.py` | rendern Startbildschirm und Shell auf dem Host mit Fake-Daten in Sekunden; `shellpreview.py --scenario compile` lässt jede QML-Datei durch die echte Engine laufen; jeder englische Text hat einen deutschen |

| Pfad | Inhalt |
|---|---|
| `assets/` | Logo und erzeugte Grafiken (`logo/privos-original.png` wird nie verändert) |
| `docs/` | Installationsanleitung, was der Desktop kann, VPN, Dateien und Tresor, Teilen, Updates, Hardware, Sicherheitsrichtlinie, Bauen, Lizenzen Dritter (englisch) |
| `site/` | die Website (statisch, ohne JavaScript, Englisch und Deutsch): Generator, Texte, Bilder; `python3 -I site/build.py`, siehe `site/README.md` |
| `.github/` | für GitHub: der Workflow, der die Website baut und veröffentlicht, und die Formulare für Issues (die Schritte stehen in `site/README.md`) |
| `lfs/recipes/`, `lfs/stage3/` | Paket-Rezepte (Basis, Grafik, Qt, Ton, WLAN, Plattenverschlüsselung, Browser) |
| `lfs/stage2/` | Kernel-Konfiguration + PrivOS-Konfigurationsskripte |
| `lfs/branding/` | alles, was ins System installiert wird: Shell (`shell/`), Startbildschirm und Installer (`ui/`, `install/`), Gateway, Private, WLAN- und Uhr-Dienste, Sitzung, Klänge, Übersetzungen, Skripte |
| `lfs/tools/` | Image-Helfer und Test-Treiber |

## Gut zu wissen

- RAM (VM mit 2 GB, in den Tests gemessen): etwa 330 MB in der Text-Konsole; etwa 440 MB mit Desktop (der Gateway-Desktop mit seinem Panel etwas mehr; Private ungefähr dasselbe plus das, was die Sitzung im RAM ablegt). Das erste kitty-Fenster kostet ein paar MB mehr, spätere sehr wenig.
- Ist der Arbeitsspeicher voll, beendet PrivOS das Programm, das am meisten braucht (bei einem Browser: einen Tab), bevor der Rechner stehen bleibt, und sagt es dir ([docs/DESKTOP.md](docs/DESKTOP.md)).
- **Wer zeichnet.** PrivOS hat die 3D-Treiber für die üblichen Grafikkarten (Intel, AMD, NVIDIA über nouveau). Beim Start probiert es die Karte unsichtbar aus; geht die Probe schief, zeichnet der Prozessor, das ist langsamer, aber es läuft. *Einstellungen > Bildschirme* zeigt, wer zeichnet, und lässt dich wählen. In einer VM ist es meistens der Prozessor. **Nichts davon wurde bisher mit einer echten Karte ausprobiert** ([docs/HARDWARE.md](docs/HARDWARE.md), englisch).
- **Auf echter Hardware noch nicht getestet** (siehe den Hinweis oben): Grafiktreiber auf echten GPUs (NVIDIA nur über den offenen nouveau-Treiber; der proprietäre Treiber ist nicht dabei und lässt sich nicht laden: nur signierte Module), mehrere echte Bildschirme, echte WLAN-Chips, Schlafen auf echter Firmware, Touchpads, Lautsprecher und Mikrofone. `privos-hwinfo` und der Safe-Graphics-Eintrag des Boot-Menüs sind dafür da.
- **Zum Installieren muss Secure Boot aus sein**: Der Stick ist nicht signiert. Das installierte System kann es danach nutzen, mit Schlüsseln, die dein Rechner selbst macht (*Einstellungen > Datenschutz*), und der Chip des Rechners (TPM 2.0) kann einen Teil vom Schlüssel der Platte aufbewahren: [docs/INSTALL.md](docs/INSTALL.md) (englisch). Beides wurde nur in virtuellen Maschinen ausprobiert.
- **Sound Open Firmware (SOF)** für die internen Soundchips vieler Intel-Laptops ab etwa 2020 ist im Image (das Release sof-bin), aber **sie ließ sich nicht testen**: QEMU hat keinen solchen Chip. Wenn die internen Lautsprecher oder das Mikrofon eines Laptops in *Einstellungen > Ton* nicht auftauchen, schick einen `privos-hwinfo`-Bericht. AMD-Laptops laufen meist über Kernel-Treiber, die keine Firmware brauchen (ebenfalls ungetestet); die eigenen SOF-Images der AMD-Chips gehören zu keinem Release, aus dem PrivOS seine Firmware nimmt. HD-Audio-Desktops, HDMI und USB-Audio brauchen SOF nicht.
- **Bluetooth, Webcams (`uvcvideo`), Thunderbolt/USB4 und FireWire sind mit Absicht aus** (`/etc/modprobe.d/privos.conf`); einen Bluetooth-Stack gibt es noch nicht.
- Der Browser ist Zen (auf Firefox-Basis), **nicht der Tor Browser** (siehe *Webbrowser*): Er läuft durch Tor, lässt dich aber nicht wie alle anderen Tor-Nutzer aussehen. Apps wie Discord oder Spiele gehören nicht zu PrivOS: Sie kommen über das *Apps*-Fenster von Flathub, und Anrufe brauchen das VPN (*Eine App neben Tor*).
- **Updates:** *Einstellungen > Updates* (oder `privos-update` im Terminal) sucht über Tor nach einer neuen Version, lädt sie herunter und spielt sie über das installierte System; angenommen wird sie nur mit der Signatur des Projekts. Konten, Dateien, Apps und Einstellungen bleiben, und die alte Version bleibt als Rückweg auf der Platte; kannst du dich in der neuen nicht anmelden, bringt Aus- und Einschalten die alte zurück. Nach einem neuen PrivOS sucht es nie von selbst, und der Bootloader wird nicht erneuert. Browser und Apps sind anders: Die aktualisieren sich einmal am Tag selbst, solange du es nicht abschaltest. Siehe [docs/UPDATE.md](docs/UPDATE.md) (englisch).
- Die Downloads des Builds werden gegen Prüfsummen geprüft, wo der Build welche hat (die md5-Summen des LFS-Buchs; SHA-256-Summen, die beim ersten Download aufgezeichnet wurden, und bei einigen die der Herausgeber); **GPG-Signaturen werden noch nicht geprüft**. Das Image ist **noch nicht Bit für Bit reproduzierbar** (siehe [docs/BUILDING.md](docs/BUILDING.md)).
- Die Systemklänge wurden an einer Aufnahme der virtuellen Soundkarte geprüft (Frequenzanalyse: der richtige Klang zur richtigen Zeit, vollständig); auf echten Lautsprechern hat sie noch niemand gehört.
- **User-Namespaces sind im Kernel an** (`CONFIG_USER_NS=y`), weil die Sandboxes des Browsers und von Flatpak-Apps sie brauchen. Der Preis ist eine größere lokale Angriffsfläche: Ein Programm, das als Benutzer läuft, erreicht in seinen eigenen Namespaces Netfilter, Mounts, Overlayfs und FUSE. `sysctl user.max_user_namespaces=0` schaltet sie zur Laufzeit ab (dann startet keine der beiden Sandboxes).
- **Die automatische Uhr ist neu.** Die meisten Fälle wurden gegen eine simulierte Uhr, ein simuliertes Tor und simulierte Onion-Dienste getestet. Im echten Tor-Netz lief sie bisher nur an einem Tag (26. Dezember 2026, in einer VM): Eine Uhr, die fünf Tage vorging, stimmte nach weniger als zwei Minuten, ein zwei Monate altes Image auf einem Rechner mit leerer Uhren-Batterie nach etwa einer, eine Uhr, die 52 Minuten nachging, nach zehn (die erste Fragerunde lief in Zeitüberschreitungen, und bis zur nächsten wartet sie). Von den 29 Onion-Zeitquellen der Startliste (`lfs/branding/clock/timesync-sources.conf`) antworteten 28; eine davon ging um vier Sekunden falsch, die anderen um weniger als eine. Ob sie online bleiben, liegt bei ihren Betreibern. Wenn sie bei dir nicht klappt: `privos-clock auto off`, die Uhr von Hand stellen und schicken, was `privos-clock status` sagt.
- Der Gateway-Modus wurde mit einem Stellvertreter getestet, noch nicht mit dem echten tor-vm-kit-Gateway: prüf beim ersten Mal `privos-check` und `journalctl -b -u privos-netmode`.
- Compiler (gcc, make, cmake) und python/perl sind im Image; nimm sie aus `./stage2.sh stage` heraus für ein kleineres, stärker gesperrtes Image.
- Der Startbildschirm braucht einen Framebuffer: der Kernel hat `CONFIG_FB_DEVICE=y` (das `/dev/fb0`, auf das er zeichnet).
- Dienste, die PrivOS nicht benutzt, sind maskiert (systemd-nsresourced, machined, mountfsd, sysext, ...), und der SSH-Generator, der einen lokalen sshd-Socket hinzufügen würde, ist aus: weniger Prozesse, weniger RAM, weniger Angriffsfläche.

## Lizenzen und Quellen

PrivOS besteht aus freier Software: der Linux-Kernel (GPL-2.0), die GNU-Werkzeuge, systemd, Hyprland, Qt, PipeWire, iwd, Tor und vieles mehr, jedes unter seiner eigenen Lizenz; die Firmware-Dateien sind frei weiterverteilbare Binärdateien (ihre Lizenzen liegen im Image unter `/usr/share/licenses/`: `linux-firmware`, `sof-bin`, `wireless-regdb`). **[docs/THIRD-PARTY.md](docs/THIRD-PARTY.md)** listet alle 250 Komponenten (225 davon im Image) mit ihren Lizenzen, die angewendeten Patches und wie man an den Quellcode kommt (das Release enthält einen Ordner `sources/` mit jedem Quellarchiv).

**Die eigenen Dateien von PrivOS** (die Shell, der Startbildschirm, der Installer, die Skripte, die Tests, der Klang-Generator und die Dokumente) sind freie Software unter der **GNU General Public License, Version 3 oder (nach deiner Wahl) jeder späteren Version**: siehe [LICENSE](LICENSE). Name, Logo und Bilder von PrivOS (`assets/logo`, `lfs/branding/*.png`, die Hintergrundbilder) gehören nicht zu dieser Lizenz: frag, bevor du sie für etwas anderes benutzt.
