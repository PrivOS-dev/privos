import QtQuick
import QtQuick.Layouts

// A slider with its value written next to it. Bind `value` to the setting; while the mouse drags, the slider shows the dragged
// value instead. `released(value)` comes once when the button goes up (write the setting there if every step would be
// expensive), `moved(value)` on every step.
RowLayout {
    id: s
    property real from: 0
    property real to: 100
    property real step: 1
    property real value: 0
    property string unit: ""
    property int decimals: 0
    property int trackWidth: 180
    property bool dragging: false
    property real dragValue: 0
    readonly property real shown: dragging ? dragValue : value
    signal moved(real value)
    signal released(real value)

    spacing: 12

    Item {
        id: track
        Layout.preferredWidth: s.trackWidth
        implicitHeight: 24

        Rectangle {
            id: groove
            anchors { left: parent.left; right: parent.right; verticalCenter: parent.verticalCenter }
            height: 6
            radius: Theme.radius
            color: Theme.line
            Rectangle {
                width: knob.x + knob.width / 2
                height: parent.height
                radius: Theme.radius
                color: Theme.accent
            }
        }
        Rectangle {
            id: knob
            width: 16
            height: 16
            radius: Theme.radius
            anchors.verticalCenter: parent.verticalCenter
            x: s.to === s.from ? 0 : (s.shown - s.from) / (s.to - s.from) * (track.width - width)
            color: area.pressed || area.containsMouse ? Theme.soft : Theme.text
            border.color: Theme.bg          // keeps the knob apart from the light accent fill behind it
            border.width: 2
        }
        MouseArea {
            id: area
            anchors.fill: parent
            hoverEnabled: true
            cursorShape: Qt.PointingHandCursor
            function at(mx) {
                const f = Math.max(0, Math.min(1, (mx - knob.width / 2) / (track.width - knob.width)));
                let v = s.from + f * (s.to - s.from);
                v = Math.round(v / s.step) * s.step;
                v = Math.max(s.from, Math.min(s.to, v));
                if (v !== s.dragValue) { s.dragValue = v; s.moved(v); }
            }
            onPressed: mouse => { s.dragging = true; s.dragValue = s.value; at(mouse.x); }
            onPositionChanged: mouse => { if (pressed) at(mouse.x); }
            onReleased: { s.dragging = false; s.released(s.dragValue); }
        }
    }
    T {
        Layout.minimumWidth: 52
        text: s.shown.toFixed(s.decimals) + s.unit
        color: Theme.sub
        horizontalAlignment: Text.AlignRight
    }
}
