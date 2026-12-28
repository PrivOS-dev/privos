pragma Singleton
import QtQuick
import Quickshell
import Quickshell.Io
import "places.js" as Places

// What the Settings window tells Hyprland. The settings live in Prefs (JSON); this turns the ones that belong to the
// compositor (monitors, keyboard, mouse, look of the windows) into ~/.config/privos/hypr-user.lua, which hyprland.lua loads
// after the base configuration, and makes Hyprland read it (`hyprctl reload`).
//   * Only plain numbers, booleans and strings made of safe characters ever go into that file (see q()).
//   * A monitor change is first tried LIVE (trialMonitors): nothing is written until the owner presses "Keep"; if the screen
//     goes dark nobody can press anything, the countdown runs out and everything is read back from the old file.
Singleton {
    id: root

    readonly property string file: Prefs.dir + "/hypr-user.lua"
    property string hyprctl: "hyprctl"

    // ---------------------------------------------------------------- pieces of Lua
    // a Lua string literal; anything outside a short list of harmless characters is dropped, so nothing can break out of it
    function q(s) { return '"' + String(s).replace(/[^A-Za-z0-9 _.,:@=+\/()\-]/g, "") + '"'; }
    function num(v, def) { const n = Number(v); return isFinite(n) ? n : def; }
    function int(v, def) { return Math.round(num(v, def)); }
    function bool(v) { return v ? "true" : "false"; }
    function validName(n) { return /^[A-Za-z0-9_.:-]{1,40}$/.test(String(n)); }

    // one rule per monitor. Every enabled monitor gets its position, so Hyprland never has to guess ("auto" pushes the others around)
    function monitorLines(cfg) {
        const out = [];
        for (const name of Object.keys(cfg || {}).sort()) {
            const m = cfg[name];
            if (!validName(name) || !m) continue;
            if (m.enabled === false) {
                out.push('hl.monitor({ output = ' + q(name) + ', disabled = true })');
            } else {
                const mode = m.mode ? q(m.mode) : '"preferred"';
                const mirror = m.mirror && validName(m.mirror) ? q(m.mirror) : '""';
                out.push('hl.monitor({ output = ' + q(name) + ', disabled = false, mode = ' + mode + ', position = "' + int(m.x, 0) + 'x' + int(m.y, 0)
                         + '", scale = ' + num(m.scale, 1) + ', transform = ' + int(m.transform, 0) + ', mirror = ' + mirror + ' })');
            }
        }
        return out;
    }

    // The same for the file, which has to work for whatever is plugged in at the login, before this shell runs (Hyprland starts it with the first picture):
    //   * a screen that does not have the saved resolution is another one than the settings were made for: it gets its own;
    //   * a screen that is switched off in Settings is on all the same while no other one is plugged in.
    // While the desktop runs, MonitorKeeper.qml sees to both.
    function savedMonitors(cfg) {
        const names = Object.keys(cfg).filter(n => validName(n) && cfg[n]).sort(), off = names.filter(n => cfg[n].enabled === false);
        if (names.length === 0) return [];
        const out = [
            'local at = {}',
            'for c in string.gmatch(os.getenv("PRIVOS_CONNECTORS") or "", "%S+") do',
            '    local f = io.open("/sys/class/drm/" .. c .. "/status")',
            '    if f then',
            '        if f:read("l") == "connected" then at[(string.gsub(c, "^card%d+%-", ""))] = "/sys/class/drm/" .. c end',
            '        f:close()',
            '    end',
            'end',
            'local function has(name, size)',
            '    local e = at[name] and io.open(at[name] .. "/edid", "rb")',
            '    if not e then return true end',
            '    local known = e:read(1)',
            '    e:close()',
            '    local f = known and io.open(at[name] .. "/modes")',
            '    if not f then return true end',
            '    local found = false',
            '    for l in f:lines() do if l == size then found = true end end',
            '    f:close()',
            '    return found',
            'end'];
        for (const n of names) {
            if (cfg[n].enabled === false) continue;
            const mode = Places.parts(cfg[n].mode), line = monitorLines({ [n]: cfg[n] })[0];
            if (mode === null) { out.push(line); continue; }
            out.push('if has(' + q(n) + ', ' + q(mode[0] + "x" + mode[1]) + ') then', '    ' + line,
                     'else', '    ' + monitorLines({ [n]: Object.assign({}, cfg[n], { mode: "preferred", scale: 1 }) })[0], 'end');
        }
        if (off.length > 0) {
            out.push('local off, other = { ' + off.map(n => '[' + q(n) + '] = true').join(", ") + ' }, next(at) == nil',
                     'for n in pairs(at) do if not off[n] then other = true end end',
                     'if other then');
            for (const n of off) out.push('    ' + monitorLines({ [n]: cfg[n] })[0]);
            out.push('end');
        }
        return out;
    }

    function inputLua() {
        const layouts = Prefs.get("kbLayouts", [{ layout: "us", variant: "" }]).filter(l => /^[a-z]{2,3}$/.test(l.layout) && /^[a-z0-9_]*$/.test(l.variant || ""));
        if (layouts.length === 0) layouts.push({ layout: "us", variant: "" });
        const opts = [];
        const sw = Prefs.get("kbSwitch", "grp:alt_shift_toggle");
        if (layouts.length > 1 && /^grp:[a-z_]+$/.test(sw)) opts.push(sw);
        for (const k of ["kbCaps", "kbCompose"]) {
            const v = Prefs.get(k, "");
            if (/^[a-z]+:[a-z_]+$/.test(v)) opts.push(v);
        }
        const speed = Math.max(-1, Math.min(1, num(Prefs.get("mouseSpeed", 0), 0)));
        return 'hl.config({ input = {\n'
            + '    kb_layout = ' + q(layouts.map(l => l.layout).join(",")) + ',\n'
            + '    kb_variant = ' + q(layouts.map(l => l.variant || "").join(",")) + ',\n'
            + '    kb_options = ' + q(opts.join(",")) + ',\n'
            + '    repeat_delay = ' + int(Prefs.get("repeatDelay", 250), 250) + ',\n'
            + '    repeat_rate = ' + int(Prefs.get("repeatRate", 35), 35) + ',\n'
            + '    numlock_by_default = ' + bool(Prefs.get("numlock", true)) + ',\n'
            + '    sensitivity = ' + speed + ',\n'
            + '    accel_profile = ' + q(Prefs.get("mouseFlat", false) ? "flat" : "adaptive") + ',\n'
            + '    natural_scroll = ' + bool(Prefs.get("naturalScroll", false)) + ',\n'
            + '    left_handed = ' + bool(Prefs.get("leftHanded", false)) + ',\n'
            + '    touchpad = { tap_to_click = ' + bool(Prefs.get("tapToClick", true)) + ', natural_scroll = ' + bool(Prefs.get("naturalScroll", false)) + ' },\n'
            + '} })';
    }

    function lookLua() {
        const accent = String(Prefs.get("accent", ""));
        const frame = Theme.plain || !/^#[0-9a-fA-F]{6}$/.test(accent) ? "f0f0f060" : accent.substring(1) + "ee";       // the grey frame is a thin, quiet line
        return 'hl.config({\n'
            + '    general = { gaps_in = ' + int(Prefs.get("gapsIn", 4), 4) + ', gaps_out = ' + int(Prefs.get("gapsOut", 8), 8)
            + ', border_size = ' + int(Prefs.get("border", 1), 1) + ', col = { active_border = "rgba(' + frame + ')" } },\n'
            + '    decoration = { rounding = ' + int(Prefs.get("rounding", 0), 0) + ' },\n'
            + '})\n'
            // the animation profile: hyprland.lua defines privos_animations() (curves, speeds, styles); "auto" lets it decide by the processor
            + 'if privos_animations then privos_animations(' + q(Theme.animSetting) + ') end';
    }

    function text() {
        const monitors = Prefs.get("monitors", null);
        return '-- Written by PrivOS Settings. It is written anew whenever a setting changes or PrivOS was updated: make your own changes in hyprland.lua instead.\n'
            + (monitors ? savedMonitors(monitors).join("\n") + "\n" : "")
            + inputLua() + "\n" + lookLua() + "\n" + zoneLua() + "\n";
    }

    // The time zone of the desktop (Settings > Language and time): programs started from now on get it in TZ. The machine stays on UTC.
    function zoneLua() {
        const z = String(Prefs.get("timezone", "UTC"));
        return /^[A-Za-z0-9_+\-\/]+$/.test(z) && z.indexOf("..") < 0 ? 'hl.env("TZ", ' + q(z) + ')' : 'hl.env("TZ", "UTC")';
    }

    // ---------------------------------------------------------------- writing and applying
    // The file is written a moment after the last change; Hyprland reads it with `hyprctl reload`.
    function apply(reload) {
        root.reloadAfter = reload !== false;
        applyTimer.restart();
    }
    property bool reloadAfter: true
    Timer { id: applyTimer; interval: 250; onTriggered: mk.running = true }
    Process { id: mk; command: ["mkdir", "-p", Prefs.dir]; onExited: out.setText(root.text()) }
    FileView {
        id: out
        path: root.file
        atomicWrites: true
        printErrors: false                  // it is read once on creation, and the file may not exist yet
        onLoaded: old.restart()
        onSaved: if (root.reloadAfter) reload.running = true
    }
    // written by an older PrivOS, with other defaults for the windows: bring it up to date once (a moment later, when Prefs has its values)
    Timer { id: old; interval: 600; onTriggered: if (out.text() !== root.text() && !root.confirming) root.apply() }
    Process { id: reload; command: [root.hyprctl, "reload"]; onExited: Screens.refresh() }

    // ---------------------------------------------------------------- monitors: try first, keep or go back
    property bool confirming: false
    property int confirmLeft: 0
    property var trialConfig: null

    // cfg: { "<monitor name>": { enabled, mode, x, y, scale, transform, mirror, what } } for all monitors; x, y: where it stands on the desk (written down);
    // what: which screen that is (places.js: own())
    // What Hyprland gets is the same without the holes of screens that are switched off or show another one's picture (places.js)
    function trialMonitors(cfg) {
        root.trialConfig = cfg;
        root.confirmLeft = 15;
        root.confirming = true;
        countdown.restart();
        live.command = [root.hyprctl, "eval", monitorLines(Places.closed(cfg, Screens.monitors)).join("\n")];
        live.running = true;
    }
    function keepMonitors() {
        if (!root.confirming) return;
        root.confirming = false;
        countdown.stop();
        // a screen that is not plugged in right now keeps what was set for it
        Prefs.set("monitors", Object.assign({}, Prefs.get("monitors", null) || {}, root.trialConfig));
        apply(false);                           // Hyprland already runs this: only write it down
    }
    function revertMonitors() {
        if (!root.confirming) return;
        root.confirming = false;
        countdown.stop();
        reload.running = true;                  // the file still holds the old state
    }
    Process { id: live; onExited: soon.restart() }
    Timer { id: soon; interval: 700; onTriggered: Screens.refresh() }
    Timer {
        id: countdown
        interval: 1000
        repeat: true
        onTriggered: {
            root.confirmLeft -= 1;
            if (root.confirmLeft <= 0) root.revertMonitors();
        }
    }
}
