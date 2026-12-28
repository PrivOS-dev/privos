import QtQuick
import QtQuick.Layouts

// The tool bar of the Files window: back, forward, up, where we are (every part of the path can be clicked) and the search
Rectangle {
    id: bar
    required property FilesStore store
    color: Theme.bg
    implicitHeight: 52

    readonly property bool searchFocused: search.input.activeFocus
    signal searchLeft()
    function focusSearch() { search.input.forceActiveFocus(); search.input.selectAll(); }
    function clearSearch() { search.text = ""; bar.store.clearSearch(); }

    // the parts of the path: [{ label, path }]
    readonly property var crumbs: {
        const out = [];
        const p = bar.store.path, home = bar.store.home;
        let base = "/", rest = p;
        if (bar.store.area === "vault") {
            out.push({ label: I18n.tr("Vault"), path: "/" });
            if (bar.store.page !== "") return out.concat([{ label: FilesText.pageName(bar.store.page), path: "" }]);
        } else if (home !== "" && (p === home || p.indexOf(home + "/") === 0)) {
            out.push({ label: I18n.tr("Home"), path: home });
            base = home;
            rest = p.substring(home.length);
        } else {
            out.push({ label: "/", path: "/" });
        }
        let acc = base === "/" ? "" : base;
        for (const part of rest.split("/")) {
            if (part === "") continue;
            acc += "/" + part;
            out.push({ label: part, path: acc });
        }
        return out;
    }

    // a new folder or a new place empties the search box
    Connections {
        target: bar.store
        function onQueryChanged() { if (bar.store.query !== search.text) search.text = bar.store.query; }
    }
    Timer { id: searchTimer; interval: 350; onTriggered: bar.store.search(search.text) }

    RowLayout {
        anchors { fill: parent; leftMargin: 12; rightMargin: 14 }
        spacing: 4

        FilesButton { icon: FilesText.iconBack; enabled: bar.store.canBack(); onClicked: bar.store.back() }
        FilesButton { icon: FilesText.iconForward; enabled: bar.store.canForward(); onClicked: bar.store.forward() }
        FilesButton {
            icon: FilesText.iconUp
            enabled: (bar.store.page !== "" || (bar.store.path !== "/" && bar.store.path !== "")) && !bar.store.lockPage
            onClicked: bar.store.up()
        }

        // where we are
        Rectangle {
            Layout.fillWidth: true
            Layout.leftMargin: 6
            implicitHeight: 32
            radius: Theme.radius
            color: Theme.bgAlt
            border.color: Theme.edge
            border.width: 1
            clip: true

            Row {
                id: trail
                x: Math.min(6, parent.width - width - 6)         // a long path scrolls: the end stays in view
                anchors.verticalCenter: parent.verticalCenter
                spacing: 0
                Repeater {
                    model: bar.crumbs
                    Row {
                        id: crumb
                        required property var modelData
                        required property int index
                        spacing: 0
                        T { visible: crumb.index > 0; text: "›"; color: Theme.dim; anchors.verticalCenter: parent.verticalCenter; leftPadding: 2; rightPadding: 2 }
                        Rectangle {
                            width: label.implicitWidth + 12
                            height: 24
                            radius: Theme.radius
                            anchors.verticalCenter: parent.verticalCenter
                            color: hit.containsMouse ? Theme.line : "transparent"
                            T {
                                id: label
                                anchors.centerIn: parent
                                text: (bar.store.area === "vault" && crumb.index === 0 ? FilesText.iconLock + "  " : "") + crumb.modelData.label
                                color: crumb.index === bar.crumbs.length - 1 ? Theme.text : Theme.sub
                                font.weight: crumb.index === bar.crumbs.length - 1 ? Font.DemiBold : Font.Normal
                            }
                            MouseArea {
                                id: hit
                                anchors.fill: parent
                                hoverEnabled: true
                                cursorShape: Qt.PointingHandCursor
                                onClicked: if (crumb.modelData.path !== "") bar.store.go(bar.store.area, crumb.modelData.path)
                            }
                        }
                    }
                }
            }
        }

        GwField {
            id: search
            Layout.preferredWidth: Math.max(150, Math.min(240, bar.width * 0.28))
            placeholder: bar.store.page !== "" ? I18n.tr("Search") : I18n.tr("Search in this folder")
            focusColor: Theme.accent
            enabled: !bar.store.lockPage
            opacity: enabled ? 1 : 0.4
            onTextChanged: searchTimer.restart()
            onAccepted: { searchTimer.stop(); bar.store.search(text); }
            onCancelled: { bar.clearSearch(); bar.searchLeft(); }
        }
    }
}
