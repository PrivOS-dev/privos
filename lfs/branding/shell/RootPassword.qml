import QtQuick
import QtQuick.Layouts

// root's password and the button that uses it (Settings > VPN, > Updates). It is kept nowhere: it goes out with done() and the field is empty
RowLayout {
    id: go
    property alias label: button.label
    property bool ready: true
    signal done(string password)
    signal cancelled()                      // Escape
    function fire() {
        if (!ready || field.text === "") return;
        const p = field.text;
        field.text = "";
        done(p);
    }
    function grab() { field.input.forceActiveFocus(); }
    Layout.fillWidth: true
    spacing: 8
    GwField { id: field; Layout.fillWidth: true; secret: true; focusColor: Theme.accent; placeholder: I18n.tr("Root's password"); onAccepted: go.fire(); onCancelled: { field.text = ""; go.cancelled(); } }
    GwButton { id: button; tint: Theme.accent; opacity: go.ready && field.text !== "" ? 1 : 0.4; onClicked: go.fire() }
}
