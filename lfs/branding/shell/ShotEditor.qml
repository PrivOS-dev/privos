import QtQuick
import QtQuick.Layouts
import Quickshell
import Quickshell.Io
import "shot.js" as S

// The screenshot editor: cut, arrows, boxes, pen, marker, words, and black bars over names. The picture itself is not touched before "Save":
// everything is a list of steps on top of it (shot.js), and the finished picture is drawn at its real size, not at the size of the window.
FocusScope {
    id: ed

    property string file: ""
    property var steps: []
    property var undone: []
    property var now: null                                   // what is being drawn with the button held down
    property string tool: Prefs.get("shotTool", "bar")
    property color ink: Prefs.get("shotColor", "#e5484d")
    property int size: Prefs.get("shotSize", 1)              // 0 thin, 1 medium, 2 thick
    property string note: ""
    property bool bad: false
    property bool showing: true                              // false while the finished picture is made
    signal done()

    readonly property bool ready: picture.status === Image.Ready
    readonly property int pw: picture.implicitWidth
    readonly property int ph: picture.implicitHeight
    readonly property var view: S.view(steps, pw, ph)
    readonly property real fit: S.fit(view.w, view.h, stage.width - 24, stage.height - 24)
    property real zoom: 0                                    // 0: all of it is shown
    property point shift: Qt.point(0, 0)
    readonly property real scaling: zoom > 0 ? zoom : fit
    readonly property bool compact: width < 960

    readonly property var tools: [
        { id: "crop", icon: 0xF019E, name: I18n.tr("Crop") },
        { id: "bar", icon: 0xF0E5E, name: I18n.tr("Black out") },
        { id: "arrow", icon: 0xF005C, name: I18n.tr("Arrow") },
        { id: "box", icon: 0xF0763, name: I18n.tr("Box") },
        { id: "mark", icon: 0xF0652, name: I18n.tr("Marker") },
        { id: "pen", icon: 0xF03EB, name: I18n.tr("Pen") },
        { id: "text", icon: 0xF0284, name: I18n.tr("Text") }
    ]
    readonly property var inks: ["#e5484d", "#ffc53d", "#46a758", "#3e8bff", "#ffffff", "#000000"]

    function add(step) {
        if (!S.real(step)) return;
        steps = [...steps, step];
        undone = [];
        note = "";
        if (step.kind === "crop") { zoom = 0; shift = Qt.point(0, 0); }
    }
    function undo() { if (steps.length > 0) { const s = steps[steps.length - 1]; steps = steps.slice(0, -1); undone = [...undone, s]; if (s.kind === "crop") zoom = 0; } }
    function redo() { if (undone.length > 0) { const s = undone[undone.length - 1]; undone = undone.slice(0, -1); steps = [...steps, s]; if (s.kind === "crop") zoom = 0; } }
    function choose(name, value) { ed[name === "shotTool" ? "tool" : name === "shotColor" ? "ink" : "size"] = value; Prefs.set(name, value); }
    function begin(x, y) {
        const w = S.stroke(size, view.w, view.h), c = String(ink);
        switch (tool) {
        case "arrow": return { kind: "arrow", x1: x, y1: y, x2: x, y2: y, width: w, color: c };
        case "pen": return { kind: "pen", points: [{ x: x, y: y }], width: w, color: c };
        default: return { kind: tool, x: x, y: y, w: 0, h: 0, x0: x, y0: y, width: w, color: c };
        }
    }
    function moved(step, x, y) {
        if (step.kind === "arrow") return Object.assign({}, step, { x2: x, y2: y });
        if (step.kind === "pen") return Object.assign({}, step, { points: [...step.points, { x: x, y: y }] });
        return Object.assign({}, step, S.rect(step.x0, step.y0, x, y, view));
    }

    // the finished picture, at its real size, into `path`; then(true / false)
    function make(path, then) {
        words.finish();
        showing = false;
        const ok = paper.grabToImage(result => { ed.showing = true; then(result.saveToFile(path)); }, Qt.size(view.w, view.h));
        if (!ok) { showing = true; then(false); }
    }
    function save() {
        const to = S.target(file, I18n.tr("edited")), tmp = to.replace(/\.png$/, "") + ".part.png";
        make(tmp, ok => {
            if (!ok) { ed.bad = true; ed.note = I18n.tr("The picture could not be saved."); return; }
            mover.command = ["mv", "-fT", "--", tmp, to];
            mover.running = true;
        });
    }
    function copy() {
        const tmp = Quickshell.env("XDG_RUNTIME_DIR") + "/privos-shot-copy.png";
        make(tmp, ok => {
            ed.bad = !ok;
            ed.note = ok ? I18n.tr("Copied. You can paste it now.") : I18n.tr("The picture could not be copied.");
            if (ok) Quickshell.execDetached(["privos-screenshot", "copy", tmp]);
        });
    }
    Process {
        id: mover
        onExited: code => { if (code === 0) ed.done(); else { ed.bad = true; ed.note = I18n.tr("The picture could not be saved."); } }
    }

    focus: true
    Keys.onPressed: event => {
        const ctrl = event.modifiers & Qt.ControlModifier, shift = event.modifiers & Qt.ShiftModifier;
        event.accepted = true;
        if (ctrl && (event.key === Qt.Key_Y || (event.key === Qt.Key_Z && shift))) ed.redo();
        else if (ctrl && event.key === Qt.Key_Z) ed.undo();
        else if (ctrl && event.key === Qt.Key_S) { if (ed.steps.length > 0) ed.save(); }
        else if (ctrl && event.key === Qt.Key_C) ed.copy();
        else if (event.key === Qt.Key_Escape && ed.now) ed.now = null;
        else if (event.key === Qt.Key_Escape && ed.steps.length === 0) ed.done();
        else event.accepted = false;
    }

    ColumnLayout {
        anchors.fill: parent
        spacing: 0

        // ---- the tools
        Rectangle {
            Layout.fillWidth: true
            implicitHeight: 44
            color: Theme.bg
            RowLayout {
                anchors { fill: parent; leftMargin: 10; rightMargin: 10 }
                spacing: 2
                Repeater {
                    model: ed.tools
                    FilesButton { required property var modelData; icon: Theme.glyph(modelData.icon); label: ed.compact ? "" : modelData.name; on: ed.tool === modelData.id; onClicked: { words.finish(); ed.choose("shotTool", modelData.id); } }
                }
                Rectangle { width: 1; Layout.preferredHeight: 18; Layout.leftMargin: 6; Layout.rightMargin: 6; color: Theme.line }
                // colours and thickness: not for cutting and black bars
                RowLayout {
                    spacing: 4
                    enabled: ed.tool !== "crop" && ed.tool !== "bar"
                    opacity: enabled ? 1 : 0.25
                    Repeater {
                        model: ed.inks
                        Rectangle {
                            required property string modelData
                            readonly property bool on: Qt.colorEqual(ed.ink, modelData)
                            implicitWidth: 20
                            implicitHeight: 20
                            color: "transparent"
                            border { width: 1; color: on ? Theme.accent : "transparent" }
                            Rectangle { anchors { fill: parent; margins: 3 } color: parent.modelData; border { width: 1; color: Theme.dim } }
                            MouseArea { anchors.fill: parent; cursorShape: Qt.PointingHandCursor; onClicked: ed.choose("shotColor", parent.modelData) }
                        }
                    }
                    Item { implicitWidth: 6 }
                    Repeater {
                        model: 3
                        Rectangle {
                            required property int index
                            implicitWidth: 24
                            implicitHeight: 24
                            color: ed.size === index ? Theme.tint(0.26) : sizeArea.containsMouse ? Theme.line : "transparent"
                            Rectangle { anchors.centerIn: parent; width: 14; height: [1, 3, 6][parent.index]; color: Theme.text }
                            MouseArea { id: sizeArea; anchors.fill: parent; hoverEnabled: true; cursorShape: Qt.PointingHandCursor; onClicked: ed.choose("shotSize", parent.index) }
                        }
                    }
                }
                Item { Layout.fillWidth: true }
                FilesButton { icon: Theme.glyph(0xF054C); enabled: ed.steps.length > 0; onClicked: ed.undo() }
                FilesButton { icon: Theme.glyph(0xF044E); enabled: ed.undone.length > 0; onClicked: ed.redo() }
            }
        }
        Rectangle { Layout.fillWidth: true; implicitHeight: 1; color: Theme.line }

        // ---- the picture
        Rectangle {
            id: stage
            Layout.fillWidth: true
            Layout.fillHeight: true
            color: "#161616"
            clip: true

            Item {
                id: paper                                    // what is left of the picture, in its own pixels
                width: ed.view.w
                height: ed.view.h
                clip: true
                transformOrigin: Item.TopLeft
                scale: ed.scaling
                x: Math.round((stage.width - width * scale) / 2 + ed.shift.x)
                y: Math.round((stage.height - height * scale) / 2 + ed.shift.y)

                Item {
                    x: -ed.view.x
                    y: -ed.view.y
                    width: ed.pw
                    height: ed.ph
                    Image {
                        id: picture
                        source: ed.file === "" ? "" : "file://" + ed.file.split("/").map(encodeURIComponent).join("/")
                        cache: false
                        asynchronous: true
                        smooth: ed.showing && ed.scaling !== 1 && ed.scaling < 2
                    }
                    Repeater {
                        model: S.shapes(ed.steps)
                        ShotShape { required property var modelData; step: modelData; showing: ed.showing }
                    }
                    ShotShape { step: ed.now && ed.now.kind !== "crop" ? ed.now : null; showing: ed.showing }
                }
            }
            // cutting: what goes away is dark
            Item {
                id: dark
                visible: ed.now !== null && ed.now.kind === "crop"
                x: paper.x
                y: paper.y
                width: ed.view.w * ed.scaling
                height: ed.view.h * ed.scaling
                readonly property var r: visible ? { x: (ed.now.x - ed.view.x) * ed.scaling, y: (ed.now.y - ed.view.y) * ed.scaling, w: ed.now.w * ed.scaling, h: ed.now.h * ed.scaling } : { x: 0, y: 0, w: 0, h: 0 }
                component Shade: Rectangle { color: "#a0000000" }
                Shade { width: parent.width; height: dark.r.y }
                Shade { y: dark.r.y + dark.r.h; width: parent.width; height: parent.height - y }
                Shade { y: dark.r.y; width: dark.r.x; height: dark.r.h }
                Shade { x: dark.r.x + dark.r.w; y: dark.r.y; width: parent.width - x; height: dark.r.h }
                Rectangle { x: dark.r.x; y: dark.r.y; width: dark.r.w; height: dark.r.h; color: "transparent"; border { width: 1; color: Theme.accent } }
            }

            MouseArea {
                id: mouse
                anchors.fill: parent
                acceptedButtons: Qt.LeftButton | Qt.RightButton | Qt.MiddleButton
                cursorShape: pressedButtons & (Qt.RightButton | Qt.MiddleButton) ? Qt.ClosedHandCursor : ed.tool === "text" ? Qt.IBeamCursor : Qt.CrossCursor
                property point from
                property point at
                function px(x) { return S.clamp((x - paper.x) / ed.scaling, 0, ed.view.w) + ed.view.x; }
                function py(y) { return S.clamp((y - paper.y) / ed.scaling, 0, ed.view.h) + ed.view.y; }
                onPressed: m => {
                    ed.forceActiveFocus();
                    if (!ed.ready) return;
                    if (m.button !== Qt.LeftButton) { ed.now = null; from = Qt.point(m.x, m.y); at = ed.shift; return; }
                    words.finish();
                    if (ed.tool === "text") words.start(px(m.x), py(m.y));
                    else ed.now = ed.begin(px(m.x), py(m.y));
                }
                onPositionChanged: m => {
                    if (ed.now) ed.now = ed.moved(ed.now, px(m.x), py(m.y));
                    else if (pressedButtons & (Qt.RightButton | Qt.MiddleButton)) ed.shift = Qt.point(at.x + m.x - from.x, at.y + m.y - from.y);
                }
                onReleased: { const s = ed.now; ed.now = null; if (s) ed.add(s); }
                onCanceled: ed.now = null
                // the wheel: larger and smaller, around the place under the mouse
                onWheel: w => {
                    const x = (w.x - paper.x) / ed.scaling, y = (w.y - paper.y) / ed.scaling;
                    const z = S.clamp(ed.scaling * Math.pow(1.2, w.angleDelta.y / 120), ed.fit, Math.max(ed.fit, 6));
                    ed.zoom = z <= ed.fit * 1.001 ? 0 : z;
                    ed.shift = ed.zoom === 0 ? Qt.point(0, 0) : Qt.point(w.x - x * z - (stage.width - ed.view.w * z) / 2, w.y - y * z - (stage.height - ed.view.h * z) / 2);
                }
            }

            // writing: at the place that was clicked, as large as it will be
            TextInput {
                id: words
                property real wx: 0
                property real wy: 0
                function start(x, y) { wx = x; wy = y; text = ""; visible = true; forceActiveFocus(); }
                function finish() {
                    if (!visible) return;
                    visible = false;
                    const h = S.letter(ed.size, ed.view.w, ed.view.h);
                    if (text.trim() !== "") ed.add({ kind: "text", x: Math.round(wx), y: Math.round(wy - h * 0.66), text: text, size: h, color: String(ed.ink) });
                    ed.forceActiveFocus();
                }
                visible: false
                x: paper.x + (wx - ed.view.x) * ed.scaling
                y: paper.y + (wy - ed.view.y - S.letter(ed.size, ed.view.w, ed.view.h) * 0.66) * ed.scaling
                font { family: Theme.font; pixelSize: Math.max(1, S.letter(ed.size, ed.view.w, ed.view.h) * ed.scaling); weight: Font.DemiBold }
                color: ed.ink
                maximumLength: 200
                cursorDelegate: Rectangle { width: 2; color: ed.ink }
                onAccepted: finish()
                Keys.onEscapePressed: { visible = false; ed.forceActiveFocus(); }
                Rectangle { anchors { fill: parent; margins: -4 } z: -1; color: "#40000000"; border { width: 1; color: Theme.dim } }
            }
            T { anchors.centerIn: parent; visible: picture.status === Image.Error; text: I18n.tr("This picture cannot be opened."); color: Theme.red }
        }
        Rectangle { Layout.fillWidth: true; implicitHeight: 1; color: Theme.line }

        // ---- done
        RowLayout {
            Layout.fillWidth: true
            Layout.margins: 10
            Layout.leftMargin: 14
            spacing: 8
            T {
                Layout.fillWidth: true
                elide: Text.ElideRight
                font.pixelSize: 11
                color: ed.note === "" ? Theme.dim : ed.bad ? Theme.red : Theme.green
                text: ed.note !== "" ? ed.note : (S.isShot(ed.file) ? I18n.tr("Saving replaces the screenshot.") : I18n.tr("The picture stays as it is, a new one is saved next to it.")) + "  " + I18n.tr("Mouse wheel: larger. Right button: move.")
            }
            AppsButton { label: I18n.tr("Copy"); enabled: ed.ready; onClicked: ed.copy() }
            AppsButton { label: I18n.tr("Save"); kind: "primary"; enabled: ed.ready && (ed.steps.length > 0 || words.text !== "" && words.visible); onClicked: ed.save() }
        }
    }
}
