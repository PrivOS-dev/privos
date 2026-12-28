#!/bin/sh
# PrivOS's replacement for Flatpak's own icon trigger (docs/FLATPAK.md, "The launcher"). Flatpak runs it after every install, update
# and removal, with the installation folder as $1.
#
# The stock trigger makes an icon cache (icon-theme.cache) with gtk-update-icon-cache, and that tool skips the work when the folder looks
# older than the cache, which it often is after the first app. A program that reads such a cache once (the PrivOS shell does, through
# Qt) then never sees an icon that is added later, until the next login. Without a cache every program looks into the folder itself:
# a little slower for the first lookup, never out of date. The folder holds only the icons of the apps you installed.
if test -d "$1/exports/share/icons/hicolor"; then
    # the theme description the icon folder needs to be read as a theme (the stock trigger copies it too)
    cp /usr/share/icons/hicolor/index.theme "$1/exports/share/icons/hicolor/" 2>/dev/null || true
    for dir in "$1"/exports/share/icons/*; do
        rm -f "$dir/icon-theme.cache"
    done
fi
exit 0
