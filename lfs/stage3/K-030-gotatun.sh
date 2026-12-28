#!/bin/bash
# GotaTun 0.11.0: WireGuard outside of the kernel, by Mullvad (Rust, MPL-2.0). It can do DAITA, which the kernel's WireGuard cannot: every packet gets the same
# size, and there are dummies between them. Built here: /usr/lib/privos/privos-daita, a small program of our own around their library (the source is below).
# It is started by /usr/lib/privos/vpn-daita (branding/vpn), and only when somebody switches DAITA on.
# The 127 crates (its own five are among them) lie in /sources/crates-gotatun, in the versions and with the checksums of GotaTun's own Cargo.lock: cargo never goes to the network.
source /recipes/stage3/lib-B.sh
export PATH=$PATH:/opt/rust/bin
d=$(mktemp -d /sources/build-gotatun.XXXXXX)
cd "$d"
mkdir -p src vendor .cargo
for c in /sources/crates-gotatun/*.crate; do
  tar --no-same-owner -xzf "$c" -C vendor
  printf '{"files":{},"package":"%s"}' "$(sha256sum "$c" | cut -d' ' -f1)" > "vendor/$(basename "$c" .crate)/.cargo-checksum.json"
done
# cargo wants to see the packages for other systems too, although it never compiles them here: empty ones do
stub() {   # name, version, the features that somebody asks for
  local p=vendor/$1-$2; mkdir -p "$p/src"; : > "$p/src/lib.rs"; echo '{"files":{}}' > "$p/.cargo-checksum.json"
  { printf '[package]\nname = "%s"\nversion = "%s"\nedition = "2021"\n\n[features]\n' "$1" "$2"; shift 2; printf '%s = []\n' "$@"; } > "$p/Cargo.toml"
}
stub fiat-crypto 0.3.0 default
stub ipnet 2.11.0 default
stub portable-atomic 1.15.0 default fallback
stub r-efi 5.3.0 default
stub r-efi 6.0.0 default
stub redox_syscall 0.5.18 default
stub wasi 0.11.1+wasi-snapshot-preview1 default rustc-dep-of-std
stub wasip2 1.0.1+wasi-0.2.4 default rustc-dep-of-std
stub web-time 1.1.0 default
stub windows-link 0.2.1 default
stub wintun-bindings 0.7.40 default async enable_inner_logging panic_on_unsent_packets verify_binary_signature winreg
stub windows-sys 0.52.0 default Win32_Foundation Win32_System_Threading
# shellcheck disable=SC2046
stub windows-sys 0.61.2 default $(grep -ohE '\b(Win32|Wdk)[A-Za-z0-9_]*' vendor/*/Cargo.toml | sort -u)

printf '[source.crates-io]\nreplace-with = "vendor"\n[source.vendor]\ndirectory = "%s/vendor"\n[net]\noffline = true\n' "$PWD" > .cargo/config.toml
cat > Cargo.toml <<'EOT'
[package]
name = "privos-daita"
version = "1.0.0"
edition = "2024"

[dependencies]
gotatun = { version = "=0.11.0", default-features = false, features = ["device", "tun", "daita-uapi", "ring"] }
tokio = { version = "=1.50.0", default-features = false, features = ["rt-multi-thread"] }

# (a part of it that fails ends the whole program, and vpn-daita starts it anew: better than a tunnel that is half there)
[profile.release]
lto = true
codegen-units = 1
panic = "abort"
strip = true
EOT
cat > src/main.rs <<'EOT'
//! privos-daita DEVICE: the WireGuard of GotaTun, with DAITA, on a tunnel device that is there already.
//!
//! What it shall do comes in lines on the standard input, the answers go to the standard output: WireGuard's own "userspace API", with GotaTun's words for DAITA
//! (https://www.wireguard.com/xplatform/#configuration-protocol, UAPI.md of GotaTun). When the input ends, the program ends. It needs no rights: the device
//! belongs to its user, and the firewall knows it by that user. No log: nothing about the traffic is written down.
//!
//! privos-daita --key: a new key pair, the private half and the public one. --public: the public half of the private key on the standard input.
use gotatun::device::DeviceBuilder;
use gotatun::device::uapi::{UapiServer, command::Request};
use gotatun::x25519::{PublicKey, StaticSecret};
use std::io::{BufRead, Write};

type Any = Box<dyn std::error::Error>;

fn hex(bytes: &[u8]) -> String {
    bytes.iter().map(|b| format!("{b:02x}")).collect()
}

fn main() -> Result<(), Any> {
    let what = std::env::args().nth(1).ok_or("usage: privos-daita DEVICE | --key | --public")?;
    if what == "--key" {
        let key = StaticSecret::random();
        println!("{} {}", hex(&key.to_bytes()), hex(PublicKey::from(&key).as_bytes()));
        return Ok(());
    }
    if what == "--public" {
        let mut text = String::new();
        std::io::stdin().lock().read_line(&mut text)?;
        let text = text.trim();
        let bytes = (0..text.len()).step_by(2).map(|i| u8::from_str_radix(text.get(i..i + 2)?, 16).ok()).collect::<Option<Vec<u8>>>();
        let key: [u8; 32] = bytes.and_then(|b| b.try_into().ok()).ok_or("this is no key: 64 hexadecimal digits")?;
        println!("{}", hex(PublicKey::from(&StaticSecret::from(key)).as_bytes()));
        return Ok(());
    }
    let threads = tokio::runtime::Builder::new_multi_thread().worker_threads(2).enable_all().build()?;
    let (client, server) = UapiServer::new();
    let device = threads.block_on(async {
        let build = DeviceBuilder::new().with_default_udp().create_tun(&what)?;
        build.with_uapi(server).build().await
    })?;
    let mut text = String::new();
    for line in std::io::stdin().lock().lines() {
        let line = line?;
        if !line.is_empty() {
            text += &line;
            text.push('\n');
            continue;
        }
        if text.is_empty() {
            continue;
        }
        let answer = match text.parse::<Request>() {
            Ok(request) => client.send_sync(request).map_err(|e| e.to_string())?.to_string(),
            Err(e) => {
                eprintln!("privos-daita: {e}"); // (it names the line it does not know, never a key)
                "errno=22\n".to_string()
            }
        };
        text.clear();
        let mut out = std::io::stdout().lock();
        writeln!(out, "{answer}")?;
        out.flush()?;
    }
    threads.block_on(device.stop());
    Ok(())
}
EOT
RUSTFLAGS="-C link-arg=-Wl,-z,relro,-z,now --remap-path-prefix=$PWD=/gotatun" cargo build --release --offline -j"$J"
install -Dm755 target/release/privos-daita /usr/lib/privos/privos-daita
# it has to calculate the same public key as OpenSSL
k=$(printf '%064d' 20261228)
want=$( { printf '\x30\x2e\x02\x01\x00\x30\x05\x06\x03\x2b\x65\x6e\x04\x22\x04\x20'; printf "$(sed 's/../\\x&/g' <<< "$k")"; } | openssl pkey -inform DER -pubout -outform DER | tail -c 32 | od -An -v -tx1 | tr -d ' \n')
[ "${#want}" = 64 ] && [ "$(/usr/lib/privos/privos-daita --public <<< "$k")" = "$want" ]
/usr/lib/privos/privos-daita --key | grep -Eqx '[0-9a-f]{64} [0-9a-f]{64}'
# the licences of everything that is in it
install -d /usr/share/licenses/gotatun
( cd vendor; for p in */; do find "$p" -maxdepth 1 -iregex '.*/\(licen[sc]e\|copying\|unlicense\|notice\)[^/]*' -type f -size -200k | sort | while read -r f; do printf '\n===== %s\n\n' "$f"; cat "$f"; done; done ) \
  | gzip -9n > /usr/share/licenses/gotatun/crates.txt.gz
cd /; rm -rf "${d:?}"
