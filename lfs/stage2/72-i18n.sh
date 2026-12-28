#!/bin/bash
# Language support (runs in the chroot, idempotent): English + German locales, the PrivOS message catalog,
# the privos-lang / privos-check tools and the first-start flow. Default language is English.
set -euo pipefail
B=/recipes/branding

# Locales in directory format: the full archive built by the LFS book (237 MB) is not shipped in the image.
# C.UTF-8 is needed by many programs; en_US and de_DE are the two selectable languages (see privos-lang).
cd /usr/lib/locale
for l in C:C.UTF-8 en_US:en_US.UTF-8 de_DE:de_DE.UTF-8; do
  localedef --no-archive -c -i "${l%%:*}" -f UTF-8 "${l#*:}" || true
done
for d in C.utf8 en_US.utf8 de_DE.utf8; do
  [ -f "/usr/lib/locale/$d/LC_CTYPE" ] || { echo "i18n: locale $d was not generated" >&2; ls /usr/lib/locale >&2; exit 1; }
done

# Message catalog. Every message used by the PrivOS scripts must have a German translation (msgcmp fails otherwise).
install -d /usr/share/locale/de/LC_MESSAGES
msgfmt --check -o /usr/share/locale/de/LC_MESSAGES/privos.mo "$B/i18n/de.po"
xgettext -L Shell -k_ -k_f -k_e -k_fe --from-code=UTF-8 --msgid-bugs-address=none@example.invalid -o /tmp/privos.pot \
  "$B/bin/privos-lang" "$B/bin/privos-check" "$B/bin/first-login" "$B/session/privos-desktop" "$B/session/bash_profile"
xgettext -j -L Python -kN_ -ktr --from-code=UTF-8 -o /tmp/privos.pot "$B/apps/client.py"
msgcmp "$B/i18n/de.po" /tmp/privos.pot
rm -f /tmp/privos.pot

install -Dm644 "$B/i18n/i18n.sh"   /usr/lib/privos/i18n.sh
install -Dm644 "$B/bin/first-login" /usr/lib/privos/first-login
install -Dm755 "$B/bin/privos-lang"  /usr/bin/privos-lang
install -Dm755 "$B/bin/privos-check" /usr/bin/privos-check
echo "i18n: ok (en_US, de_DE, $(msgfmt --statistics -o /dev/null "$B/i18n/de.po" 2>&1 | tail -n1))"
