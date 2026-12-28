#!/bin/bash
# PKG: rust-bindgen-0.73.2
# Build tool: Rust declarations out of C headers, for the NVIDIA driver. The 48 crates it needs lie in /sources/crates-bindgen (their checksums
# are those of its Cargo.lock): cargo never goes to the network.
source /recipes/stage3/lib-J.sh
mkdir vendor
for c in /sources/crates-bindgen/*.crate; do
  tar --no-same-owner -xzf "$c" -C vendor
  printf '{"files":{},"package":"%s"}' "$(sha256sum "$c" | cut -d' ' -f1)" > "vendor/$(basename "$c" .crate)/.cargo-checksum.json"
done
# only the program itself: the other members of the workspace are its tests, they would need more crates
python3 -I - <<'PY'
import re
t = open("Cargo.toml").read()
m = re.search(r"(?s)^members = \[.*?\]", t, re.M)
t = t.replace(m.group(0), 'members = ["bindgen", "bindgen-cli"]')
t = re.sub(r"(?s)^default-members = \[.*?\]", 'default-members = ["bindgen", "bindgen-cli"]', t, flags=re.M)
open("Cargo.toml", "w").write(t)
PY
mkdir -p .cargo
printf '[source.crates-io]\nreplace-with = "vendor"\n[source.vendor]\ndirectory = "%s/vendor"\n[net]\noffline = true\n' "$PWD" > .cargo/config.toml
cargo build --release --offline -j"$J" -p bindgen-cli
install -Dm755 target/release/bindgen $T/bin/bindgen
LIBCLANG_PATH=$T/lib bindgen --version
printf 'struct a { int b; long c[3]; };\nint f(struct a *x);\n' > /tmp/t.h; LIBCLANG_PATH=$T/lib bindgen /tmp/t.h | grep -q 'pub struct a'
rm -f /tmp/t.h
