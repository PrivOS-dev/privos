import QtQuick

// The one animation of the shell: a number moves with the PrivOS curve (quick start, soft landing) and the duration chosen in
// Settings > Appearance > Animations (Theme.dur: "off" makes it instant). Use it as `Behavior on opacity { Anim { ms: 160 } }`.
NumberAnimation {
    property int ms: 200
    duration: Theme.dur(ms)
    easing.type: Easing.BezierSpline
    easing.bezierCurve: Theme.easeOut
}
