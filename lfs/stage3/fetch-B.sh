#!/bin/bash
# Laedt stage3/B-sources.txt (Zeilen "Name URL") nach rootfs/sources; Vorhandenes wird uebersprungen.
# Danach: SHA-256 gegen stage3/B-sources.sha256 pruefen (beim ersten Lauf wird die Datei angelegt)
# und das Rust-Tarball zusaetzlich gegen die von rust-lang.org veroeffentlichte Pruefsumme.
set -uo pipefail
cd "$(dirname "$0")/.."; source config.env
src="$LFS/sources"; mkdir -p "$src"
dl() { n=$1; u=$2
  [ -s "$src/$n" ] && { echo "ok    $n"; return 0; }
  if curl -sSL --fail --retry 3 --connect-timeout 20 --max-time 1200 -o "$src/$n.part" "$u"; then mv "$src/$n.part" "$src/$n"; echo "neu   $n"
  else rm -f "$src/$n.part"; echo "FEHLT $n $u" >&2; return 1; fi; }
export -f dl; export src
xargs -P6 -L1 bash -c 'dl "$0" "$1"' < stage3/B-sources.txt || echo "WARNUNG: nicht alles geladen" >&2
cd "$src"
rust=$(grep -o '^rust-[^ ]*' "$OLDPWD/stage3/B-sources.txt" | head -1)
want=$(curl -sSL --max-time 60 "https://static.rust-lang.org/dist/$rust.sha256" | awk '{print $1}')
have=$(sha256sum "$rust" | awk '{print $1}')
[ -n "$want" ] && [ "$want" = "$have" ] && echo "rust: SHA-256 stimmt mit rust-lang.org ueberein" || { echo "rust: PRUEFSUMME FALSCH ($want / $have)" >&2; exit 3; }
# Vorgebaute Build-Werkzeuge: Pruefsumme muss mit der von GitHub (API "digest") uebereinstimmen
pin() { have=$(sha256sum "$1" | awk '{print $1}'); [ "$have" = "$2" ] && echo "$1: SHA-256 stimmt mit Upstream ueberein" || { echo "$1: PRUEFSUMME FALSCH ($have)" >&2; exit 3; }; }
pin cargo-c-0.10.28-x86_64-unknown-linux-musl.tar.gz debde8114216946e3f48cd8ec0c92e79734ec728baacd73e99d2889b56f18b3b
pin CLI11-2.7.2-Source.tar.gz 0cb0ef44c4c7129ea972505ee81e6d09c71b2e7fe59ca3a13c47d8a994d682b2
pin tmux-3.8a.tar.gz fabf29af2d69e2760f3d07aed912f281907290a25ec4459e31e4b8cff154d0c9
pin htop-3.5.3.tar.xz a8b164386494cb85bb255a415a3f5f80afe7a0c4491da5d113b3a0f951087e65
pin jq-1.8.2.tar.gz 71b8d6e8f5fe81f6c6d0d110e3892251f6ce76ed095abd315e26e6e1193af3af
pin libarchive-3.8.12.tar.xz eee4c0cd98fd69ca77fa1d8aaca8fc5ecbb93551f3f577ab4fa81cee86faa950
pin strace-7.4.tar.xz 0f25f761009ddf1da342570ee30ebcda48306a30a88c3689aa99f7ee8f4ec2b4
pin libevent-2.1.13-stable.tar.gz f7e9383b8c0baa81b687e5b5eecc01beefaf1b19b64151d95ed61647fe7a315c
# Terminal (kitty) and its build-only helpers: digests published by GitHub / go.dev for the release files
pin kitty-0.51.1.tar.xz d10050949feed8bfa584eb28c2a458996aa6e96d9c6b199f8f03980e37c42312
pin simde-amalgamated-0.8.4.tar.xz f1872cac958309907a5577647e0c13ee83d205be484f6d1324e9e4a8073e2b72
pin nerd-symbols-3.5.1.tar.xz 01172f37db8543edb102e5cb5c64101c9f4686630804d49b419aa07b23a69996
pin go1.27.5.linux-amd64.tar.gz 174b28eaedab04ef98bf14ee72d24122d14f66fcde618c76028b61d9f88fff91
pin slang-2026.24.2-linux-x86_64-glibc-2.28.tar.gz 043e3a4e6ad9a22354e4eb7f4ee4738557f65c49bf6174d22b5369d45707c633
names=$(awk '{print $1}' "$OLDPWD/stage3/B-sources.txt")
if [ -e "$OLDPWD/stage3/B-sources.sha256" ]; then sha256sum -c "$OLDPWD/stage3/B-sources.sha256" --quiet && echo "alle Pruefsummen ok"
else sha256sum $names > "$OLDPWD/stage3/B-sources.sha256"; echo "Pruefsummen neu angelegt (Vertrauen beim ersten Abruf)"; fi
echo "FERTIG $(date +%T)"
