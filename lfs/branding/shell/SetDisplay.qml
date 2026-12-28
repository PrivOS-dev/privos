import QtQuick
import QtQuick.Layouts
import "places.js" as Places

// Displays: where the screens stand, their resolution, refresh rate, scale, rotation, mirroring, switching one off.
// Changes are tried live; HyprConf asks "keep these settings?" and goes back by itself when nobody answers.
ColumnLayout {
    id: page
    spacing: 14

    // ------------------------------------------------------------------ the state that is being edited
    // name -> { enabled, mode: "1920x1080@60.00", x, y, scale, transform, mirror: "<name>" or "" }
    property var edit: ({})
    property string sel: ""
    readonly property var names: Object.keys(edit).sort((a, b) => idOf(a) - idOf(b))
    readonly property bool trying: HyprConf.confirming

    function idOf(name) { const m = Screens.info(name); return m ? m.id : 0; }
    // hyprctl names the screen a mirror shows by its id, as a string ("0")
    function nameOfId(id) {
        for (const m of Screens.monitors) if (String(m.id) === String(id)) return m.name;
        return "";
    }

    // The places are those on the desk, as they were saved: what Hyprland runs with has no holes (places.js). While one of the screens has no saved
    // place, everything is where it is right now.
    function fromScreens() {
        const e = {}, saved = {};
        for (const m of Screens.monitors) saved[m.name] = Places.own((Prefs.get("monitors", null) || {})[m.name], m);
        const desk = Screens.monitors.every(m => m.disabled || Places.mirrors(m) || Places.hasPlace(saved[m.name]));
        for (const m of Screens.monitors) {
            const mirrored = Places.mirrors(m);
            const s = Places.hasPlace(saved[m.name]) ? saved[m.name] : null;
            // Hyprland puts a mirror and a screen that is off at 0x0: their own place (where they go when they come back) is the saved one
            const place = s && (desk || mirrored || m.disabled) ? s : m;
            // Hyprland knows nothing about a screen that was off from the start
            const old = m.disabled && s && s.mode ? s : null;
            e[m.name] = {
                enabled: !m.disabled,
                mode: old ? old.mode : m.width > 0 ? m.width + "x" + m.height + "@" + Number(m.refreshRate).toFixed(2) : "preferred",
                x: place.x, y: place.y,
                scale: old ? old.scale : Math.round(m.scale * 1000) / 1000,
                transform: old ? old.transform : m.transform ?? 0,
                mirror: mirrored ? nameOfId(m.mirrorOf) : ""
            };
        }
        return e;
    }
    function reset() {
        edit = fromScreens();
        if (!edit[sel]) sel = names.length > 0 ? names[0] : "";
    }
    function change(name, fields) {
        const e = Object.assign({}, edit);
        e[name] = Object.assign({}, e[name], fields);
        edit = e;
    }
    function same(a, b) {
        const ka = Object.keys(a).sort(), kb = Object.keys(b).sort();
        if (ka.length !== kb.length) return false;
        for (let i = 0; i < ka.length; ++i) {
            if (ka[i] !== kb[i]) return false;
            const x = a[ka[i]], y = b[kb[i]];
            if (x.enabled !== y.enabled || x.mode !== y.mode
                || Math.abs(x.scale - y.scale) > 0.001 || x.transform !== y.transform || x.mirror !== y.mirror) return false;
            if (!x.mirror && (x.x !== y.x || x.y !== y.y)) return false;      // a mirror has no place of its own
        }
        return true;
    }
    readonly property bool dirty: !same(edit, fromScreens())

    Component.onCompleted: { Screens.refresh(); reset(); }
    Connections {
        target: Screens
        function onMonitorsChanged() { if (!page.dirty || page.trying || Object.keys(page.edit).length === 0) page.reset(); }
    }
    Connections {
        target: HyprConf
        function onConfirmingChanged() { Screens.refresh(); }
    }

    // ------------------------------------------------------------------ geometry
    function parseMode(mode, m) {
        const r = /^(\d+)x(\d+)@/.exec(mode || "");
        if (r) return [parseInt(r[1]), parseInt(r[2])];
        return [m ? m.width : 1280, m ? m.height : 800];
    }
    // size in the layout (logical pixels): the mode, turned by the rotation, divided by the scale
    function logical(name) {
        const e = edit[name], m = Screens.info(name);
        const [w, h] = parseMode(e.mode, m);
        const odd = (e.transform % 2) === 1;
        return [(odd ? h : w) / e.scale, (odd ? w : h) / e.scale];
    }
    // the screens that are part of the layout (a mirror shows another screen's picture and has no place of its own)
    readonly property var placed: names.filter(n => edit[n].enabled && !edit[n].mirror)

    function overlaps(x, y, w, h, except) {
        for (const n of placed) {
            if (n === except) continue;
            const [ow, oh] = logical(n);
            const o = edit[n];
            if (x < o.x + ow - 1 && x + w > o.x + 1 && y < o.y + oh - 1 && y + h > o.y + 1) return true;
        }
        return false;
    }
    // where a dragged screen ends up: against the nearest edge of another screen, aligned to it when close
    function snapped(name, x, y) {
        const [w, h] = logical(name);
        const thr = 120;
        let best = null, bestd = 1e18;
        for (const n of placed) {
            if (n === name) continue;
            const [ow, oh] = logical(n);
            const o = edit[n];
            const tries = [
                { x: o.x + ow, y: y, horiz: true }, { x: o.x - w, y: y, horiz: true },
                { x: x, y: o.y + oh, horiz: false }, { x: x, y: o.y - h, horiz: false }
            ];
            for (const c of tries) {
                let cx = c.x, cy = c.y;
                if (c.horiz) {
                    for (const ty of [o.y, o.y + oh - h, o.y + (oh - h) / 2]) if (Math.abs(cy - ty) < thr) { cy = ty; break; }
                } else {
                    for (const tx of [o.x, o.x + ow - w, o.x + (ow - w) / 2]) if (Math.abs(cx - tx) < thr) { cx = tx; break; }
                }
                cx = Math.round(cx); cy = Math.round(cy);
                const d = (cx - x) * (cx - x) + (cy - y) * (cy - y);
                if (d < bestd && !overlaps(cx, cy, w, h, name)) { best = [cx, cy]; bestd = d; }
            }
        }
        return best ?? [Math.round(x), Math.round(y)];
    }

    // ------------------------------------------------------------------ the modes of one screen
    function modesOf(name) {
        const m = Screens.info(name);
        const map = {};
        for (const s of (m ? m.availableModes : [])) {
            const r = /^(\d+)x(\d+)@([\d.]+)Hz$/.exec(s);
            if (!r) continue;
            const key = r[1] + "x" + r[2];
            if (!map[key]) map[key] = { w: parseInt(r[1]), h: parseInt(r[2]), rates: [] };
            map[key].rates.push(parseFloat(r[3]));
        }
        return Object.values(map).sort((a, b) => b.w * b.h - a.w * a.h || b.w - a.w);
    }
    function resolutionOf(name) { const r = /^(\d+x\d+)@/.exec(edit[name].mode); return r ? r[1] : ""; }
    function rateOf(name) { const r = /@([\d.]+)$/.exec(edit[name].mode); return r ? parseFloat(r[1]) : 0; }
    function rateLabel(r) { return (Math.round(r * 100) / 100) + " Hz"; }

    function setResolution(name, res) {
        const modes = modesOf(name).filter(m => m.w + "x" + m.h === res);
        if (modes.length === 0) return;
        const want = rateOf(name);
        const rates = modes[0].rates.slice().sort((a, b) => Math.abs(a - want) - Math.abs(b - want));
        change(name, { mode: res + "@" + rates[0].toFixed(2) });
        relayout();
    }
    function setRate(name, rate) { change(name, { mode: resolutionOf(name) + "@" + parseFloat(rate).toFixed(2) }); }

    // ------------------------------------------------------------------ scale: Hyprland only takes scales that divide the mode evenly
    function validScale(name, want) {
        const [w, h] = parseMode(edit[name].mode, Screens.info(name));
        const fits = s => Math.abs(w / s - Math.round(w / s)) < 0.01 && Math.abs(h / s - Math.round(h / s)) < 0.01;
        if (fits(want)) return Math.round(want * 1000) / 1000;
        for (let i = 1; i < 240; ++i) {
            for (const s of [want + i / 120, want - i / 120]) if (s >= 0.5 && fits(s)) return Math.round(s * 1000) / 1000;
        }
        return want;
    }
    function scaleOptions(name) {
        const seen = {}, out = [];
        for (const want of [1, 1.25, 1.5, 1.75, 2]) {
            const v = validScale(name, want);
            if (seen[v]) continue;
            seen[v] = true;
            out.push({ value: v, label: Math.round(v * 100) + " %" });
        }
        return out;
    }
    function setScale(name, s) { change(name, { scale: s }); relayout(); }
    function setTransform(name, t) { change(name, { transform: t }); relayout(); }

    // after a size change the screens may overlap or leave a gap: put them side by side again, in their current order
    function relayout() {
        const order = placed.slice().sort((a, b) => edit[a].x - edit[b].x || edit[a].y - edit[b].y);
        let x = order.length > 0 ? edit[order[0]].x : 0;
        const e = Object.assign({}, edit);
        let changed = false;
        for (const n of order) {
            const [w, h] = logical(n);
            // only fix real overlaps: a layout the owner arranged vertically stays that way
            if (overlaps(e[n].x, e[n].y, w, h, n)) {
                const moved = snapped(n, e[n].x, e[n].y);
                e[n] = Object.assign({}, e[n], { x: moved[0], y: moved[1] });
                changed = true;
            }
        }
        if (changed) edit = e;
    }

    function setEnabled(name, on) {
        if (!on && placed.length + names.filter(n => edit[n].enabled && edit[n].mirror).length <= 1 && edit[name].enabled) return;   // never the last screen
        const fields = { enabled: on };
        if (on && !edit[name].mode) fields.mode = "preferred";
        change(name, fields);
        if (on) {
            // a screen that comes back goes to the right of the others
            let right = 0;
            for (const n of placed) { if (n !== name) right = Math.max(right, edit[n].x + logical(n)[0]); }
            const [w, h] = logical(name);
            if (overlaps(edit[name].x, edit[name].y, w, h, name)) change(name, { x: Math.round(right), y: 0 });
        }
    }
    function setMirror(name, of) {
        change(name, { mirror: of });
        if (of === "") {
            // a screen that stops mirroring goes to the right of the others when its old place is taken
            let right = 0;
            for (const n of placed) { if (n !== name) right = Math.max(right, edit[n].x + logical(n)[0]); }
            const [w, h] = logical(name);
            if (overlaps(edit[name].x, edit[name].y, w, h, name)) change(name, { x: Math.round(right), y: 0 });
        }
    }

    function apply() {
        const cfg = {};
        for (const n of names) {
            const e = edit[n];
            cfg[n] = { enabled: e.enabled, mode: e.mode, x: e.x, y: e.y, scale: e.scale, transform: e.transform, mirror: e.enabled ? e.mirror : "",
                       what: String(Screens.info(n)?.description ?? "").trim() };
        }
        HyprConf.trialMonitors(cfg);
    }

    // ------------------------------------------------------------------ the layout picture
    SetCard {
        title: I18n.tr("Arrangement")
        hint: I18n.tr("Drag the screens to where they stand on your desk. They snap to each other's edges.")

        Item {
            id: canvas
            Layout.fillWidth: true
            Layout.preferredHeight: 210
            clip: true

            // the layout, fitted into the picture
            readonly property real pad: 18
            property real minX: 0
            property real minY: 0
            property real k: 0.1
            function fit() {
                const ns = page.placed;
                if (ns.length === 0) { k = 0.1; return; }
                let x0 = 1e9, y0 = 1e9, x1 = -1e9, y1 = -1e9;
                for (const n of ns) {
                    const [w, h] = page.logical(n);
                    const e = page.edit[n];
                    x0 = Math.min(x0, e.x); y0 = Math.min(y0, e.y);
                    x1 = Math.max(x1, e.x + w); y1 = Math.max(y1, e.y + h);
                }
                // room around the layout: a screen can be dragged to any side of the others
                const bw = x1 - x0, bh = y1 - y0;
                const kk = Math.min((width - 2 * pad) / (bw * 1.8), (height - 2 * pad) / (bh * 1.8), 0.2);
                k = Math.max(0.01, kk);
                minX = x0 - (width / k - bw) / 2;
                minY = y0 - (height / k - bh) / 2;
            }
            onWidthChanged: fit()
            Connections { target: page; function onEditChanged() { canvas.fit(); } }
            Component.onCompleted: fit()

            Rectangle { anchors.fill: parent; radius: Theme.radius; color: Theme.bg; border.color: Theme.line; border.width: 1 }

            Repeater {
                model: page.names
                Rectangle {
                    id: box
                    required property string modelData
                    readonly property var e: page.edit[modelData]
                    readonly property bool shown: e !== undefined && e.enabled && !e.mirror
                    readonly property var size: shown ? page.logical(modelData) : [0, 0]
                    readonly property bool picked: page.sel === modelData
                    property real dx: 0
                    property real dy: 0
                    visible: shown
                    x: shown ? (e.x - canvas.minX) * canvas.k + dx : 0
                    y: shown ? (e.y - canvas.minY) * canvas.k + dy : 0
                    width: size[0] * canvas.k
                    height: size[1] * canvas.k
                    radius: Theme.radius
                    color: picked ? Theme.tint(0.30) : Theme.bgAlt
                    border.color: picked ? Theme.accent : Theme.dim
                    border.width: picked ? 2 : 1
                    z: dragArea.pressed ? 5 : 1

                    // the number and the name, each cut off at the box edge (a screen turned upright is a narrow box)
                    Column {
                        anchors.centerIn: parent
                        width: parent.width - 6
                        T {
                            width: parent.width
                            text: String(page.names.indexOf(box.modelData) + 1)
                            horizontalAlignment: Text.AlignHCenter
                            elide: Text.ElideRight
                            font.pixelSize: Math.max(10, Math.min(15, box.height / 4))
                            color: box.picked ? Theme.text : Theme.sub
                        }
                        T {
                            width: parent.width
                            text: box.modelData
                            horizontalAlignment: Text.AlignHCenter
                            elide: Text.ElideRight
                            font.pixelSize: Math.max(10, Math.min(15, box.height / 4))
                            color: box.picked ? Theme.text : Theme.sub
                        }
                    }
                    MouseArea {
                        id: dragArea
                        anchors.fill: parent
                        cursorShape: pressed ? Qt.ClosedHandCursor : Qt.OpenHandCursor
                        property real px: 0
                        property real py: 0
                        onPressed: mouse => { page.sel = box.modelData; px = mouse.x; py = mouse.y; }
                        onPositionChanged: mouse => {
                            if (!pressed) return;
                            box.dx = mouse.x - px + box.dx;
                            box.dy = mouse.y - py + box.dy;
                        }
                        onReleased: {
                            const e = page.edit[box.modelData];
                            const nx = e.x + box.dx / canvas.k, ny = e.y + box.dy / canvas.k;
                            box.dx = 0; box.dy = 0;
                            const to = page.snapped(box.modelData, nx, ny);
                            page.change(box.modelData, { x: to[0], y: to[1] });
                        }
                    }
                }
            }
            T {
                visible: page.placed.length === 0
                anchors.centerIn: parent
                text: I18n.tr("No screen found")
                color: Theme.dim
            }
        }
    }

    // ------------------------------------------------------------------ one screen
    SetCard {
        visible: page.sel !== "" && page.edit[page.sel] !== undefined
        title: {
            const m = Screens.info(page.sel);
            return (page.names.indexOf(page.sel) + 1) + "  " + page.sel + (m && m.description ? "  ·  " + m.description : "");
        }

        // which screen (when there are several)
        RowLayout {
            visible: page.names.length > 1
            spacing: 8
            Repeater {
                model: page.names
                Rectangle {
                    id: chip
                    required property string modelData
                    readonly property bool on: page.sel === modelData
                    implicitWidth: chipText.implicitWidth + 22
                    implicitHeight: 26
                    radius: Theme.radius
                    color: on ? Theme.tint(0.30) : (chipArea.containsMouse ? Theme.line : Theme.bg)
                    border.color: on ? Theme.accent : Theme.edge
                    border.width: 1
                    T { id: chipText; anchors.centerIn: parent; text: (page.names.indexOf(chip.modelData) + 1) + "  " + chip.modelData; font.pixelSize: 12; color: chip.on ? Theme.text : Theme.sub }
                    MouseArea { id: chipArea; anchors.fill: parent; hoverEnabled: true; cursorShape: Qt.PointingHandCursor; onClicked: page.sel = chip.modelData }
                }
            }
            GwButton { label: I18n.tr("Identify"); tint: Theme.accent; onClicked: Session.identify = true }
        }

        SetRow {
            title: I18n.tr("Use this screen")
            hint: page.edit[page.sel] && !page.edit[page.sel].enabled ? I18n.tr("Switched off: it shows nothing and no window goes there.") : ""
            SetSwitch {
                checked: page.edit[page.sel] ? page.edit[page.sel].enabled : false
                onToggled: value => page.setEnabled(page.sel, value)
            }
        }

        ColumnLayout {
            Layout.fillWidth: true
            spacing: 12
            visible: page.edit[page.sel] !== undefined && page.edit[page.sel].enabled

            SetRow {
                title: I18n.tr("Resolution")
                SetDropdown {
                    options: page.modesOf(page.sel).map(m => ({ value: m.w + "x" + m.h, label: m.w + " × " + m.h }))
                    current: page.edit[page.sel] ? page.resolutionOf(page.sel) : ""
                    onPicked: value => page.setResolution(page.sel, value)
                }
            }
            SetRow {
                title: I18n.tr("Refresh rate")
                SetDropdown {
                    options: {
                        const res = page.edit[page.sel] ? page.resolutionOf(page.sel) : "";
                        const m = page.modesOf(page.sel).filter(x => x.w + "x" + x.h === res);
                        return m.length === 0 ? [] : m[0].rates.slice().sort((a, b) => b - a).map(r => ({ value: r.toFixed(2), label: page.rateLabel(r) }));
                    }
                    current: page.edit[page.sel] ? page.rateOf(page.sel).toFixed(2) : ""
                    minWidth: 120
                    onPicked: value => page.setRate(page.sel, value)
                }
            }
            SetRow {
                title: I18n.tr("Scale")
                hint: I18n.tr("Makes everything bigger on a high-resolution screen. Only sizes that fit the resolution evenly are offered.")
                SetChoice {
                    options: page.edit[page.sel] ? page.scaleOptions(page.sel) : []
                    current: page.edit[page.sel] ? page.validScale(page.sel, page.edit[page.sel].scale) : 1
                    onPicked: value => page.setScale(page.sel, value)
                }
            }
            SetRow {
                title: I18n.tr("Rotation")
                SetChoice {
                    options: [{ value: 0, label: "0°" }, { value: 1, label: "90°" }, { value: 2, label: "180°" }, { value: 3, label: "270°" }]
                    current: page.edit[page.sel] ? page.edit[page.sel].transform : 0
                    onPicked: value => page.setTransform(page.sel, value)
                }
            }
            SetRow {
                visible: page.names.length > 1
                title: I18n.tr("Mirror")
                hint: I18n.tr("Shows the same picture as another screen (a projector, for instance).")
                SetDropdown {
                    options: [{ value: "", label: I18n.tr("Off") }].concat(page.names.filter(n => n !== page.sel && page.edit[n].enabled && !page.edit[n].mirror)
                                                                          .map(n => ({ value: n, label: n })))
                    current: page.edit[page.sel] ? page.edit[page.sel].mirror : ""
                    onPicked: value => page.setMirror(page.sel, value)
                }
            }
        }
    }

    SetNight {}
    SetGraphics {}

    // ------------------------------------------------------------------ apply
    // The bar with "Apply" and "Reset" is drawn by SettingsView at the bottom of the window, so it is always in view (the page scrolls):
    // it appears while there is something to apply.
    readonly property bool footerVisible: dirty || trying
    readonly property bool footerBusy: trying
    readonly property string footerText: trying ? I18n.tr("Trying the new settings ...") : I18n.tr("Not applied yet")
    function footerApply() { if (dirty && !trying) apply(); }
    function footerReset() { if (dirty && !trying) reset(); }
}
