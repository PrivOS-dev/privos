import QtQuick

// A one-line text field of the gateway desktop (optionally for a password)
Rectangle {
    id: f
    property alias text: input.text
    property alias input: input
    property string placeholder: ""
    property bool secret: false
    property bool centered: false
    property color focusColor: Theme.teal
    signal accepted()
    signal cancelled()

    implicitHeight: 32
    radius: Theme.radius
    color: Theme.bg
    border.color: input.activeFocus ? f.focusColor : Theme.line
    border.width: 1

    TextInput {
        id: input
        anchors { fill: parent; leftMargin: 10; rightMargin: 10 }
        verticalAlignment: TextInput.AlignVCenter
        horizontalAlignment: f.centered ? TextInput.AlignHCenter : TextInput.AlignLeft
        color: Theme.text
        font.family: Theme.font
        font.pixelSize: Theme.fontSize
        selectionColor: Theme.accent
        selectedTextColor: Theme.bg
        selectByMouse: true
        clip: true
        echoMode: f.secret ? TextInput.Password : TextInput.Normal
        passwordCharacter: "•"
        // Enter is used up here: a TextInput would pass it on to the window around it as well, which then does it a second time
        function enter(event) { if (!event.isAutoRepeat && acceptableInput) f.accepted(); }
        Keys.onReturnPressed: event => enter(event)
        Keys.onEnterPressed: event => enter(event)
        Keys.onEscapePressed: f.cancelled()
    }
    T {
        visible: input.text === ""
        anchors { verticalCenter: parent.verticalCenter }
        x: f.centered ? Math.max(10, (f.width - implicitWidth) / 2) : 10
        text: f.placeholder
        elide: Text.ElideRight
        width: Math.min(implicitWidth, f.width - 20)
        color: Theme.dim
    }
}
