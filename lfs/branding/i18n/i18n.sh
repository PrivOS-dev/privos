# PrivOS message translation helper (sh/bash). Source it, then use:
#   _   'plain text'            translated text (no newline)
#   _f  'text with $variable'   translated text, then $variable is expanded (no newline)
#   _e / _fe                    the same, followed by a newline
# Catalogs: /usr/share/locale/<lang>/LC_MESSAGES/privos.mo   (sources: branding/i18n/<lang>.po)
# The language comes from $LANG (see privos-lang, /etc/locale.conf and ~/.config/locale.conf).
TEXTDOMAIN=privos
TEXTDOMAINDIR=/usr/share/locale
export TEXTDOMAIN TEXTDOMAINDIR
. gettext.sh
_()   { gettext -- "$1"; }
_f()  { eval_gettext "$1"; }
_e()  { gettext -- "$1"; echo; }
_fe() { eval_gettext "$1"; echo; }
