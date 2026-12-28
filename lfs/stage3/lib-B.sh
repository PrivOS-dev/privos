# Hilfsfunktionen fuer die Stufe-3B-Rezepte (werden mit "source" geladen, kein eigenes Rezept).
# J = max. parallele Jobs: bewusst unter der Kernzahl, damit der Host (Speicher!) bedienbar bleibt.
export J=${J:-8}
export CARGO_HOME=/tmp/cargo-home          # Cargo-Cache nicht ins Image
export PATH=/usr/bin:/usr/sbin

# meson: ms [-Dopt=wert ...]   setup + bauen + installieren (in ./build).
# Optionen, die es in dieser Version nicht gibt, werden ausgelassen (Warnung im Log) statt abzubrechen.
ms() {
  local opts=("$@") out bad o n keep
  while :; do
    rm -rf build
    if out=$(meson setup build --prefix=/usr --sysconfdir=/etc --localstatedir=/var --libdir=lib \
                   --buildtype=release "${opts[@]}" 2>&1); then
      printf '%s\n' "$out" | tail -n 60; break
    fi
    bad=$(printf '%s\n' "$out" | sed -n 's/.*Unknown options\{0,1\}: "\([^"]*\)".*/\1/p' | head -n 1)
    if [ -z "$bad" ]; then printf '%s\n' "$out" >&2; return 1; fi
    echo "WARNUNG: unbekannte Option(en) '$bad' -> ausgelassen" >&2
    keep=(); for o in "${opts[@]}"; do n=${o%%=*}; n=${n#-D}
      case ", $bad," in *", $n,"*) ;; *) keep+=("$o");; esac; done
    opts=("${keep[@]}")
  done
  ninja -C build -j"$J" && ninja -C build install
}

# cmake (Ninja): cm [-DVAR=wert ...]   (unbekannte Variablen ignoriert cmake selbst)
cm() {
  cmake -S . -B build -G Ninja -DCMAKE_INSTALL_PREFIX=/usr -DCMAKE_BUILD_TYPE=Release \
        -DCMAKE_INSTALL_LIBDIR=lib -DBUILD_TESTING=OFF -Wno-dev "$@" \
    && ninja -C build -j"$J" && ninja -C build install
}

# autotools: ac [--opt ...]
ac() {
  ./configure --prefix=/usr --sysconfdir=/etc --localstatedir=/var --disable-static "$@" \
    && make -j"$J" && make install
}

# Python-Paket aus dem Quellbaum (wie im LFS-Buch): pyinst <Distname>
pyinst() {
  pip3 wheel -w dist --no-cache-dir --no-build-isolation --no-deps "$PWD" \
    && pip3 install --no-index --no-user --find-links dist "$1"
}
