import QtQuick
import Quickshell

// The summary on the empty desktop: what `privos-fetch` prints in a terminal, as a card. DesktopCards.qml puts it on the screen.
Rectangle {
    id: card

    readonly property string mono: "Terminess Nerd Font Mono"
    readonly property int row: 18
    readonly property var info: Machine.info

    color: Qt.rgba(0, 0, 0, 0.82)
    border { width: 1; color: Theme.edge }
    radius: Theme.radius
    implicitWidth: mark.width + boxes.width + 20 + 24 + 22
    implicitHeight: boxes.height + 34

    component M: T { font { family: card.mono; pixelSize: 14 } height: card.row }

    // one part: its title in the line, then what belongs to it
    component Part: Column {
        id: part
        property string title
        property var rows: []
        property bool first: false
        width: 372
        Item {
            width: parent.width
            height: card.row
            Rectangle { width: 1; y: part.first ? parent.height / 2 : 0; height: parent.height - y; color: Theme.dim }
            Rectangle { height: 1; width: 11; y: parent.height / 2; color: Theme.dim }
            M { id: name; x: 18; text: part.title; font.bold: true; color: Theme.accent }
            Rectangle { height: 1; x: name.x + name.implicitWidth + 7; width: parent.width - x; y: parent.height / 2; color: Theme.dim }
        }
        Repeater {
            model: part.rows
            Item {
                id: line
                required property var modelData
                width: part.width
                height: card.row
                Rectangle { width: 1; height: parent.height; color: Theme.dim }
                M { x: 22; text: line.modelData[0]; color: Theme.sub }
                M { x: 100; width: parent.width - x; elide: Text.ElideRight; text: line.modelData[1]; color: line.modelData[2] ?? Theme.accent }
            }
        }
        Item { width: 1; height: 10; visible: part.title !== I18n.tr("PRIVACY"); Rectangle { width: 1; height: parent.height; color: Theme.dim } }
    }

    Image {
        id: mark
        anchors { left: parent.left; leftMargin: 20; verticalCenter: parent.verticalCenter }
        width: 96
        height: 96
        source: "file:///usr/share/icons/hicolor/96x96/apps/privos.png"
    }

    Column {
        id: boxes
        anchors { right: parent.right; rightMargin: 22; verticalCenter: parent.verticalCenter }
        Part {
            first: true
            title: I18n.tr("SYSTEM")
            rows: [["os", card.info.os ?? ""], ["kernel", card.info.kernel ?? ""], ["wm", "Hyprland"], ["uptime", Machine.uptime(card.info.up ?? "")]]
        }
        Part {
            title: I18n.tr("HARDWARE")
            rows: [["cpu", (card.info.cpu ?? "").replace(/\(R\)|\(TM\)|\(C\)/gi, "").replace(/ (\d+|Quad|Dual|Six|Eight)-Core| Processor| CPU| with .*(?= \()| @ [0-9.]+ ?GHz/gi, "").replace(/ +/g, " ")], ["memory", card.info.ram ?? ""], ["disk", card.info.disk ?? ""]]
        }
        Part {
            title: I18n.tr("PRIVACY")
            rows: [["tor", (Sys.netOk ? I18n.tr("connected") : Sys.netText) + (Sys.vpn === "on" ? " " + I18n.tr("through the VPN") : ""), Sys.netColor],
                   ["session", Role.priv ? I18n.tr("private: nothing is saved") : Net.viaVpn.length > 0 ? I18n.tr("Tor, some apps use the VPN") : I18n.tr("everything through Tor")]]
        }
        Item {
            width: 372
            height: card.row / 2
            Rectangle { width: 1; height: parent.height; color: Theme.dim }
            Rectangle { width: parent.width; height: 1; y: parent.height; color: Theme.dim }
        }
        Item { width: 1; height: 14 }
        Row {
            x: 22
            Repeater { model: ["#5e5e5e", "#c59393", "#b9c7b6", "#d2cbb6", "#c8c8c8", "#c6bccf", "#b9cacd", "#f0f0f0"]; Rectangle { required property string modelData; width: 22; height: 14; color: modelData } }
        }
    }
}
