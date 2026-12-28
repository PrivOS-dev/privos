import QtQuick
import Quickshell
import Quickshell.Hyprland
import Quickshell.Wayland
import Quickshell.Services.Notifications

// Notification daemon + popup cards (top right). A click on a card opens what it is about (when the app offers that) and brings the app to the
// front; the small cross and the right mouse button only put the card away. It stays as long as the pointer is on it.
Scope {
    id: root

    property var popups: []
    property var leaving: []                // cards that are sliding out (still in `popups` until they are gone)
    function remove(n) {
        if (root.leaving.indexOf(n) >= 0 || root.popups.indexOf(n) < 0) return;
        if (Theme.animScale === 0) { popups = popups.filter(p => p !== n); return; }
        root.leaving = [...root.leaving, n];
        goneTimer.createObject(root, { card: n });
    }
    // one of these per card that slides out: when it has gone the card is dropped from the list
    Component {
        id: goneTimer
        Timer {
            property var card
            interval: Theme.dur(240) + 40
            running: true
            onTriggered: {
                root.popups = root.popups.filter(p => p !== card);
                root.leaving = root.leaving.filter(p => p !== card);
                destroy();
            }
        }
    }
    function press(n, action) {
        const said = [n.desktopEntry, n.appName].filter(w => w).map(w => w.toLowerCase().replace(/\.desktop$/, ""));
        const entry = DesktopEntries.applications.values.find(a => said.indexOf(a.id.toLowerCase()) >= 0 || said.indexOf(a.name.toLowerCase()) >= 0);
        if (entry) said.push(entry.id, entry.startupClass);
        const names = said.filter(w => w).map(w => w.replace(/[^A-Za-z0-9 _-]/g, "."));      // (each character that means something in a pattern: any character)
        root.remove(n);
        if (action) action.invoke();                          // (this puts it away for the app, too)
        else n.dismiss();
        // (on Wayland a program cannot come to the front by itself)
        if (action && names.length > 0) Hyprland.dispatch('hl.dsp.focus({ window = "class:^(?i)(' + names.join("|") + ')$" })');
    }
    function sound(n) {
        if (Prefs.get("dnd", false)) return;                  // "Do not disturb": no sound either
        Quickshell.execDetached(["privos-audio", "play", n.urgency === NotificationUrgency.Critical ? "dialog-warning" : "message-new-instant"]);
    }

    NotificationServer {
        keepOnReload: true
        bodySupported: true
        bodyMarkupSupported: false
        actionsSupported: true
        imageSupported: false

        onNotification: n => {
            n.tracked = true;
            n.closed.connect(() => root.remove(n));
            root.popups = [n, ...root.popups].slice(0, 5);
            root.sound(n);
        }
    }

    PanelWindow {
        visible: root.popups.length > 0 && !Prefs.get("dnd", false)          // "Do not disturb" (Settings)
        screen: Screens.focusedScreen
        anchors { top: true; right: true }
        margins { top: Theme.bar + Theme.gap; right: Theme.gap }
        exclusiveZone: 0
        implicitWidth: 360
        implicitHeight: Math.max(1, col.implicitHeight)
        color: "transparent"
        WlrLayershell.layer: WlrLayer.Overlay
        WlrLayershell.namespace: "privos-notifications"

        Column {
            id: col
            width: 360
            spacing: 8
            // the cards below move up when one goes
            move: Transition { NumberAnimation { properties: "y"; duration: Theme.dur(220); easing.type: Easing.BezierSpline; easing.bezierCurve: Theme.easeOut } }

            Repeater {
                model: ScriptModel { values: root.popups }

                Rectangle {
                    id: card
                    required property var modelData
                    readonly property bool out: root.leaving.indexOf(modelData) >= 0
                    readonly property string locked: AppLock.lockedOne(modelData.desktopEntry, modelData.appName)      // of a locked app: only that there is something
                    readonly property var actions: locked !== "" ? [] : Array.from(modelData.actions)
                    readonly property var opens: actions.find(a => a.identifier === "default") ?? null
                    property bool up: false
                    width: 360
                    implicitHeight: body.implicitHeight + 24
                    radius: Theme.radius
                    color: Theme.bg                    // (solid: a notification lies on top of windows and of the short help)
                    opacity: up && !out ? 1 : 0
                    transform: Translate { x: card.up && !card.out ? 0 : 48; Behavior on x { Anim { ms: 260 } } }
                    Behavior on opacity { Anim { ms: 220 } }
                    Component.onCompleted: up = true
                    border.width: 1
                    border.color: modelData.urgency === NotificationUrgency.Critical ? Theme.red : Theme.edge

                    HoverHandler { id: over }
                    MouseArea {
                        anchors.fill: parent
                        acceptedButtons: Qt.LeftButton | Qt.RightButton
                        cursorShape: card.opens || card.locked !== "" ? Qt.PointingHandCursor : Qt.ArrowCursor
                        onClicked: event => {
                            if (event.button === Qt.LeftButton && card.locked !== "") AppLock.ask(card.locked, null);
                            root.press(card.modelData, event.button === Qt.LeftButton ? card.opens : null);
                        }
                    }

                    Column {
                        id: body
                        anchors { left: parent.left; right: parent.right; top: parent.top; margins: 12 }
                        spacing: 4
                        T { width: parent.width - 24; text: card.modelData.appName; color: Theme.dim; font.pixelSize: 11; elide: Text.ElideRight }
                        T { width: parent.width; text: card.locked !== "" ? I18n.tr("Something new. The app is locked.") : card.modelData.summary; font.weight: Font.DemiBold; wrapMode: Text.Wrap }
                        T {
                            width: parent.width
                            visible: text !== ""
                            text: card.locked !== "" ? "" : card.modelData.body
                            color: Theme.sub
                            wrapMode: Text.Wrap
                            maximumLineCount: 6
                            elide: Text.ElideRight
                        }
                        Flow {
                            width: parent.width
                            topPadding: 6
                            spacing: 6
                            visible: more.count > 0
                            Repeater {
                                id: more
                                model: card.actions.filter(a => a.identifier !== "default" && a.text !== "").slice(0, 3)
                                AppsButton { required property var modelData; label: modelData.text; onClicked: root.press(card.modelData, modelData) }
                            }
                        }
                    }
                    T {
                        anchors { right: parent.right; top: parent.top; margins: 10 }
                        text: Theme.glyph(0xF0156)
                        color: cross.containsMouse ? Theme.text : Theme.dim
                        font.pixelSize: 14
                        MouseArea { id: cross; anchors { fill: parent; margins: -6 } hoverEnabled: true; cursorShape: Qt.PointingHandCursor; onClicked: root.press(card.modelData, null) }
                    }
                    Timer { running: !over.hovered; interval: 7000; onTriggered: root.remove(card.modelData) }
                }
            }
        }
    }
}
