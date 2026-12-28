import QtQuick
import QtQuick.Shapes
import "shot.js" as S

// One thing that was drawn on a picture (ShotEditor.qml), in the pixels of that picture
Loader {
    id: it
    required property var step
    property bool showing: true          // false while the finished picture is made: the thin line around a black bar is only there for the eye

    active: step !== null
    x: active && step.w !== undefined ? step.x : 0
    y: active && step.h !== undefined ? step.y : 0
    sourceComponent: !step ? null : step.kind === "box" ? box : step.kind === "bar" ? bar : step.kind === "mark" ? mark : step.kind === "arrow" ? arrow : step.kind === "pen" ? pen : step.kind === "text" ? text : null

    Component { id: box; Rectangle { width: it.step.w; height: it.step.h; color: "transparent"; border { width: Math.min(it.step.width, Math.min(it.step.w, it.step.h) / 2); color: it.step.color } } }
    Component { id: bar; Rectangle { width: it.step.w; height: it.step.h; color: "#000000"
                                     Rectangle { visible: it.showing; anchors.fill: parent; color: "transparent"; border { width: 1; color: "#60ffffff" } } } }
    Component { id: mark; Rectangle { width: it.step.w; height: it.step.h; color: it.step.color; opacity: 0.35 } }
    Component {
        id: arrow
        Shape {
            readonly property var a: S.arrow(it.step.x1, it.step.y1, it.step.x2, it.step.y2, it.step.width)
            preferredRendererType: Shape.CurveRenderer
            ShapePath { strokeColor: it.step.color; strokeWidth: it.step.width; fillColor: "transparent"; capStyle: ShapePath.RoundCap; startX: it.step.x1; startY: it.step.y1; PathLine { x: a.x; y: a.y } }
            ShapePath { strokeColor: "transparent"; strokeWidth: -1; fillColor: it.step.color; PathPolyline { path: [a.head[0], a.head[1], a.head[2], a.head[0]].map(p => Qt.point(p.x, p.y)) } }
        }
    }
    Component {
        id: pen
        Shape {
            preferredRendererType: Shape.CurveRenderer
            ShapePath { strokeColor: it.step.color; strokeWidth: it.step.width; fillColor: "transparent"; capStyle: ShapePath.RoundCap; joinStyle: ShapePath.RoundJoin
                        PathPolyline { path: it.step.points.map(p => Qt.point(p.x, p.y)) } }
        }
    }
    Component {
        id: text
        T { x: it.step.x; y: it.step.y; text: it.step.text; color: it.step.color; font.pixelSize: it.step.size; font.weight: Font.DemiBold
            style: Text.Outline; styleColor: Qt.color(it.step.color).hslLightness > 0.4 ? "#000000" : "#ffffff" }
    }
}
