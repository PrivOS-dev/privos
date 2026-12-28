-- PrivOS: base Hyprland configuration (Lua). Make your own changes here.
-- Reference: https://wiki.hypr.land
local terminal = "privos-run kitty -- kitty --single-instance"   -- one shared kitty process: more windows cost little RAM (privos-run: Settings > Apps knows it by that)
local mod      = "SUPER"

hl.monitor({ output = "", mode = "preferred", position = "auto", scale = 1 })

hl.env("XCURSOR_THEME", "plume-pixel")
hl.env("XCURSOR_SIZE", "24")
hl.env("XDG_CURRENT_DESKTOP", "Hyprland")
hl.env("XDG_SESSION_TYPE", "wayland")
hl.env("XDG_SESSION_DESKTOP", "Hyprland")

-- The look is the same whether the graphics card draws or the processor (llvmpipe, in a VM): no shadows and no round corners, so both are fast. The one
-- effect is the frosted glass: what one can see through (the terminal, the browser) shows the picture of the desktop blurred. xray = only that picture, not
-- the windows below, so it is blurred once and kept. Measured in a VM at 1600x900, drawn by the processor: a scrolling page gets as many pictures per second
-- as without it (75) and costs half as much again (33 ms of processor time each instead of 21), a terminal that prints without a pause 24 ms instead of 15;
-- a desktop at rest costs nothing. Without it: blur = { enabled = false } (and in the browser about:config, zen.widget.linux.transparency = false: black
-- instead of glass).
hl.config({
    general = {
        layout        = "dwindle",
        gaps_in       = 4,
        gaps_out      = 8,
        border_size   = 1,
        allow_tearing = false,
        col = {
            active_border   = "rgba(f0f0f060)",
            inactive_border = "rgba(f0f0f01c)",
        },
    },
    decoration = {
        rounding = 0,
        shadow   = { enabled = false },
        blur     = { enabled = true, size = 8, passes = 2, xray = true },
    },
    dwindle    = { preserve_split = true },
    misc = {
        force_default_wallpaper = 0,
        disable_hyprland_logo   = true,
        disable_hyprland_guiutils_check = true,   -- hyprland-guiutils is not installed
        background_color        = "rgb(000000)",
    },
    input = {
        kb_layout    = "us",
        follow_mouse = 1,
        repeat_delay = 250,
        repeat_rate  = 35,
    },
})

-- Animations of the windows. Profiles: "full", "reduced" (about half as long, workspaces fade instead of sliding) and "off"; "auto" takes
-- "full" when the graphics card draws (PRIVOS_DRAW, from privos-session) or the computer has four or more processor cores (PRIVOS_CPUS, from
-- privos-desktop), and "reduced" on a smaller one where the processor draws everything. The shell (Theme.qml) makes the same choice for
-- its own animations. Settings > Appearance writes the choice into hypr-user.lua, which calls this function again.
function privos_animations(profile)
    if profile ~= "full" and profile ~= "reduced" and profile ~= "off" then
        local strong = os.getenv("PRIVOS_DRAW") == "card" or (tonumber(os.getenv("PRIVOS_CPUS") or "") or 2) >= 4
        profile = strong and "full" or "reduced"
    end
    if profile == "off" then
        hl.config({ animations = { enabled = false } })
        return
    end
    hl.config({ animations = { enabled = true } })
    local k = profile == "full" and 1.0 or 0.55                                  -- how long the movements take
    hl.curve("privosOut",   { type = "bezier", points = { { 0.16, 1 },   { 0.3, 1 } } })      -- quick start, soft landing
    hl.curve("privosIn",    { type = "bezier", points = { { 0.5, 0 },    { 0.75, 0 } } })     -- slow start: things that go away
    local function anim(leaf, speed, curve, style)                                 -- speed: tenths of a second
        hl.animation({ leaf = leaf, enabled = true, speed = speed * k, bezier = curve, style = style })
    end
    anim("global",      3.0, "privosOut")
    anim("windowsIn",   3.4, "privosOut", "popin 88%")                             -- a new window grows and fades in
    anim("windowsOut",  2.2, "privosIn",  "popin 92%")
    anim("windowsMove", 3.2, "privosOut")                                          -- the others make room smoothly
    anim("fadeIn",      3.0, "privosOut")
    anim("fadeOut",     2.0, "privosIn")
    anim("fadeSwitch",  2.5, "privosOut")
    anim("border",      4.0, "privosOut")                                          -- the colour of the frame follows the focus
    hl.animation({ leaf = "borderangle", enabled = false })                        -- (the frame is one colour: nothing to turn)
    anim("workspaces",  3.6, "privosOut", profile == "full" and "slidefade 20%" or "fade")
    anim("layersIn",    2.6, "privosOut", "fade")                                  -- surfaces of other programs (the shell animates itself)
    anim("layersOut",   1.8, "privosIn",  "fade")
end
privos_animations("auto")

hl.on("hyprland.start", function()
    -- what D-Bus starts later for an app (the portal, and the browser for a link that is clicked in the app) has to find the screen
    -- (and whether the processor has to draw; it is a list of names, one that does not exist does no harm)
    hl.exec_cmd("dbus-update-activation-environment WAYLAND_DISPLAY HYPRLAND_INSTANCE_SIGNATURE LIBGL_ALWAYS_SOFTWARE")
    hl.exec_cmd("privos-wallpaper")   -- grey; a little teal in the Gateway desktop, a little rose in the Private session
    hl.exec_cmd("privos-audio")   -- the sound server (PipeWire, WirePlumber) and the system sounds of this session
    hl.exec_cmd("privos-shell")   -- bar, notifications, launcher, lock screen (Quickshell)
end)

-- Keys:  Super on its own launcher | Super+Enter terminal (kitty) | Super+Shift+Enter fallback terminal (foot) | Super+Space launcher | Super+, settings | Super+A apps | Super+E files | Super+P type a password | Super+C read a QR code | Super+L lock | Super+Q close window | Super+M end the session | Print screenshot
hl.bind(mod .. " + Return", hl.dsp.exec_cmd(terminal))
hl.bind(mod .. " + SHIFT + Return", hl.dsp.exec_cmd("foot"))   -- fallback terminal, should kitty ever fail (OpenGL)
hl.bind(mod .. " + SPACE",  hl.dsp.exec_cmd("privos-shell launcher"))
-- Super on its own (press it once): the launcher. It counts when the key comes up again and nothing else was pressed meanwhile,
-- so Super+Q and all the others work as before.
hl.bind("SUPER + SUPER_L",  hl.dsp.global("privos:launcher"), { release = true })
hl.bind("SUPER + SUPER_R",  hl.dsp.global("privos:launcher"), { release = true })
hl.bind(mod .. " + comma",  hl.dsp.exec_cmd("privos-shell settings"))
hl.bind(mod .. " + A",      hl.dsp.exec_cmd("privos-shell apps"))
hl.bind(mod .. " + E",      hl.dsp.exec_cmd("privos-shell files"))
hl.bind(mod .. " + P",      hl.dsp.exec_cmd("privos-shell type"))     -- types a login of the vault into the window in front
hl.bind(mod .. " + C",      hl.dsp.exec_cmd("privos-shell qr"))       -- reads the QR codes on the screen
hl.bind(mod .. " + L",      hl.dsp.exec_cmd("privos-shell lock"))
hl.bind(mod .. " + Q",      hl.dsp.window.close())
hl.bind(mod .. " + M",      hl.dsp.exit())
hl.bind(mod .. " + V",      hl.dsp.window.float({ action = "toggle" }))
hl.bind(mod .. " + J",      hl.dsp.layout("togglesplit"))

hl.bind(mod .. " + left",  hl.dsp.focus({ direction = "left" }))
hl.bind(mod .. " + right", hl.dsp.focus({ direction = "right" }))
hl.bind(mod .. " + up",    hl.dsp.focus({ direction = "up" }))
hl.bind(mod .. " + down",  hl.dsp.focus({ direction = "down" }))

-- More than one screen: Super+Ctrl+arrows go to the next screen, with Shift they take the window along
hl.bind(mod .. " + CTRL + left",          hl.dsp.focus({ monitor = "left" }))
hl.bind(mod .. " + CTRL + right",         hl.dsp.focus({ monitor = "right" }))
hl.bind(mod .. " + CTRL + SHIFT + left",  hl.dsp.window.move({ monitor = "left" }))
hl.bind(mod .. " + CTRL + SHIFT + right", hl.dsp.window.move({ monitor = "right" }))

for i = 1, 5 do
    hl.bind(mod .. " + " .. i,           hl.dsp.focus({ workspace = i }))
    hl.bind(mod .. " + SHIFT + " .. i,   hl.dsp.window.move({ workspace = i }))
end

-- Screenshots, saved in ~/Pictures: Print = select a region, Shift+Print = the whole screen; then a card offers to edit the picture (privos-screenshot)
hl.bind("Print",         hl.dsp.exec_cmd("privos-screenshot region"))
hl.bind("SHIFT + Print", hl.dsp.exec_cmd("privos-screenshot screen"))
hl.layer_rule({ name = "privos-selection", match = { namespace = "^selection$" }, no_anim = true })     -- (it must be gone at once: it would be on the picture)

-- Laptop keys. They work on the lock screen too (locked) and repeat while held (repeating):
-- brightness of the screen and of the keyboard light (privos-brightness), sleep
hl.bind("XF86MonBrightnessUp",   hl.dsp.exec_cmd("privos-brightness --osd up"),   { locked = true, repeating = true })
hl.bind("XF86MonBrightnessDown", hl.dsp.exec_cmd("privos-brightness --osd down"), { locked = true, repeating = true })
hl.bind("XF86KbdBrightnessUp",   hl.dsp.exec_cmd("privos-brightness kbd up"),    { locked = true })
hl.bind("XF86KbdBrightnessDown", hl.dsp.exec_cmd("privos-brightness kbd down"),  { locked = true })
hl.bind("XF86KbdLightOnOff",     hl.dsp.exec_cmd("privos-brightness kbd cycle"), { locked = true })
hl.bind("XF86Sleep",             hl.dsp.exec_cmd("privos-power suspend"),        { locked = true })

-- Sound: volume and microphone keys (privos-volume talks to WirePlumber); they work on the lock screen too
hl.bind("XF86AudioRaiseVolume", hl.dsp.exec_cmd("privos-volume up"),       { locked = true, repeating = true })
hl.bind("XF86AudioLowerVolume", hl.dsp.exec_cmd("privos-volume down"),     { locked = true, repeating = true })
hl.bind("XF86AudioMute",        hl.dsp.exec_cmd("privos-volume mute"),     { locked = true })
hl.bind("XF86AudioMicMute",     hl.dsp.exec_cmd("privos-volume mic-mute"), { locked = true })

-- Music and videos: play, next and previous of the keyboard, on the lock screen too
hl.bind("XF86AudioPlay",  hl.dsp.exec_cmd("privos-shell music play"),     { locked = true })
hl.bind("XF86AudioPause", hl.dsp.exec_cmd("privos-shell music play"),     { locked = true })
hl.bind("XF86AudioNext",  hl.dsp.exec_cmd("privos-shell music next"),     { locked = true })
hl.bind("XF86AudioPrev",  hl.dsp.exec_cmd("privos-shell music previous"), { locked = true })
hl.bind("XF86AudioStop",  hl.dsp.exec_cmd("privos-shell music stop"),     { locked = true })

hl.bind(mod .. " + mouse:272", hl.dsp.window.drag(),   { mouse = true })
hl.bind(mod .. " + mouse:273", hl.dsp.window.resize(), { mouse = true })

-- The shell (bar, launcher, notifications, power menu, volume bar) animates itself in QML: Hyprland leaves its surfaces alone
hl.layer_rule({ name = "privos-shell-animations", match = { namespace = "^privos-" }, no_anim = true })

-- The Settings window (a Quickshell window) floats in the middle of the screen instead of being tiled
hl.window_rule({ name = "privos-settings", match = { title = "^PrivOS Settings$" }, float = true, center = true })
-- ... and so does the Apps window
hl.window_rule({ name = "privos-apps", match = { title = "^PrivOS Apps$" }, float = true, center = true })
-- ... and the Files window. (A program that is started from Files or Apps would come up behind the floating window: the shell then puts
-- the two side by side, see Beside.qml.)
hl.window_rule({ name = "privos-files", match = { title = "^PrivOS Files$" }, float = true, center = true })
-- ... and the browser's small window, which shows a link from another program (Ctrl+O there: into the browser's own window, Ctrl+W: away)
hl.window_rule({ name = "zen-little", match = { class = "^zen$", title = "^Little Zen$" }, float = true, center = true })
-- ... and the windows for photos from the phone and for files that go over Tor (ShareWindows.qml)
hl.window_rule({ name = "privos-share", match = { title = "^PrivOS (Phone|Send)$" }, float = true, center = true })
-- ... and the windows that ask something for an app from Flathub: which file it may have, which program shall open a link (Portal.qml)
hl.window_rule({ name = "privos-portal", match = { title = "^PrivOS (Choose|Question)$" }, float = true, center = true })
-- ... and the screenshot editor
hl.window_rule({ name = "privos-screenshot", match = { title = "^PrivOS Screenshot$" }, float = true, center = true })

-- What you choose in Settings (screens, keyboard, colours, ...) is written to ~/.config/privos/hypr-user.lua and loaded last, so
-- it wins over the lines above. A mistake in that file is shown as a notification and does not stop the rest of this file.
do
    local user_lua = (os.getenv("HOME") or "") .. "/.config/privos/hypr-user.lua"
    local f = io.open(user_lua, "r")
    if f then
        f:close()
        local ok, err = pcall(dofile, user_lua)
        if not ok then
            hl.notification.create({ text = "settings: " .. tostring(err), duration = 8000, color = "rgba(e5546fff)" })
        end
    end
end
