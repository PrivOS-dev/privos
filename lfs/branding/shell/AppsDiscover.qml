import QtQuick
import QtQuick.Layouts

// Discover: search the apps of the sources you set up, or look through the categories. The list of apps is a file on this computer
// (loaded once, in the background): searching asks nothing of the internet.
Item {
    id: pg
    property string query: ""
    property string category: ""
    property var results: []
    property bool searching: false
    property string error: ""
    property int token: 0
    readonly property bool browsing: query === "" && category === ""
    readonly property bool known: AppsStore.remotesLoaded && AppsStore.catalogLoaded
    readonly property bool noSource: known && AppsStore.remotes.length === 0
    readonly property bool noList: known && AppsStore.remotes.length > 0 && !AppsStore.catalogInfo.have
    readonly property bool usable: known && AppsStore.remotes.length > 0 && AppsStore.catalogInfo.have
    readonly property int shown: 120

    function search() {
        if (browsing) { results = []; searching = false; return; }
        searching = true;
        const mine = ++token;
        AppsStore.request("search", { q: query, category: category, lang: AppsStore.lang, limit: shown }, (ok, d) => {
            if (mine !== pg.token) return;
            pg.searching = false;
            pg.results = ok ? d : [];
            pg.error = ok ? "" : d;
        });
    }
    onQueryChanged: debounce.restart()
    onCategoryChanged: search()
    Timer { id: debounce; interval: 220; onTriggered: pg.search() }
    Connections { target: AppsStore; function onCatalogChanged() { pg.search(); } }
    Component.onCompleted: { AppsStore.refreshRemotes(); AppsStore.refreshCatalog(); AppsStore.refreshStatus(); }

    // ---- no source yet
    AppsPage {
        anchors.fill: parent
        visible: !pg.usable

        AppsHead { text: I18n.tr("Discover") }
        T {
            visible: !pg.known && AppsStore.fault === ""
            text: I18n.tr("Looking at what is set up ...")
            color: Theme.dim
        }
        AppsNote {
            visible: AppsStore.fault !== ""
            text: AppsStore.fault
            tint: Theme.red
        }
        AppsNote {
            visible: AppsStore.status.guest === true
            text: I18n.tr("This is a Private session: what you install lives in memory and is gone when the session ends. Use your own account for apps you want to keep.")
            tint: Theme.amber
        }
        SetCard {
            visible: pg.noSource
            title: I18n.tr("No source of apps is set up yet")
            hint: I18n.tr("Flathub is the biggest store of Flatpak apps. The apps on it are made by many different people and are not checked by PrivOS: look at what an app may do before you install it. PrivOS checks that what you download is what the source published (its signature).")
            SetRow {
                title: I18n.tr("Flathub")
                hint: I18n.tr("Added to your account only (no password, nothing for other users). Nothing is downloaded yet.")
                AppsButton {
                    label: I18n.tr("Set up Flathub")
                    kind: "primary"
                    enabled: AppsStore.status.guest !== true
                    onClicked: AppsStore.request("setup", {}, (ok, d) => { AppsStore.refreshAll(); })
                }
            }
        }
        SetCard {
            visible: pg.noList
            title: I18n.tr("The list of apps is not on this computer yet")
            hint: I18n.tr("It is downloaded once through Tor and can take a few minutes. After that you can search and look through it without a connection. Progress is on the Downloads page.")
            SetRow {
                title: I18n.tr("List of apps")
                hint: AppsStore.catalogBusy ? I18n.tr("Loading ... %1 %").arg(AppsStore.catalogPercent) : ""
                AppsButton {
                    label: AppsStore.catalogBusy ? I18n.tr("Loading ...") : I18n.tr("Load the list")
                    kind: "primary"
                    enabled: !AppsStore.catalogBusy
                    onClicked: AppsStore.loadCatalog()
                }
            }
        }
    }

    // ---- search and categories
    ColumnLayout {
        anchors { fill: parent; leftMargin: 28; rightMargin: 28; topMargin: 18 }
        visible: pg.usable
        spacing: 12

        RowLayout {
            Layout.fillWidth: true
            spacing: 10
            AppsHead { text: I18n.tr("Discover") }
            Item { Layout.fillWidth: true }
            T { text: AppsText.apps(AppsStore.catalogInfo.count); color: Theme.dim; font.pixelSize: 11 }
        }
        GwField {
            id: field
            Layout.fillWidth: true
            placeholder: I18n.tr("Search apps")
            focusColor: Theme.accent
            onTextChanged: pg.query = text.trim()
            onCancelled: { text = ""; pg.category = ""; }
            Component.onCompleted: if (pg.usable) input.forceActiveFocus()
            Connections { target: pg; function onUsableChanged() { if (pg.usable) field.input.forceActiveFocus(); } }
        }
        RowLayout {
            Layout.fillWidth: true
            visible: pg.category !== ""
            spacing: 8
            T { text: I18n.tr("Category:"); color: Theme.dim }
            AppsTag { text: AppsText.categoryName(pg.category) + "  ✕"; tint: Theme.accent; filled: true
                MouseArea { anchors.fill: parent; cursorShape: Qt.PointingHandCursor; onClicked: pg.category = "" } }
            Item { Layout.fillWidth: true }
        }

        // the categories
        Flickable {
            id: cats
            Layout.fillWidth: true
            Layout.fillHeight: true
            visible: pg.browsing
            contentWidth: width
            contentHeight: grid.implicitHeight + 20
            clip: true
            boundsBehavior: Flickable.StopAtBounds
            GridLayout {
                id: grid
                width: cats.width
                columns: Math.max(2, Math.floor(width / 200))
                columnSpacing: 10
                rowSpacing: 10
                Repeater {
                    model: AppsStore.catalogInfo.categories
                    Rectangle {
                        id: card
                        required property var modelData
                        Layout.fillWidth: true
                        Layout.preferredWidth: 1
                        implicitHeight: 58
                        radius: Theme.radius
                        color: cardArea.containsMouse ? Theme.line : Theme.bgAlt
                        border.color: cardArea.containsMouse ? Theme.accent : Theme.edge
                        border.width: 1
                        Behavior on color { ColorAnimation { duration: Theme.dur(100) } }
                        ColumnLayout {
                            anchors { left: parent.left; right: parent.right; verticalCenter: parent.verticalCenter; margins: 14 }
                            spacing: 1
                            T { Layout.fillWidth: true; text: AppsText.categoryName(card.modelData[0]); font.weight: Font.DemiBold; elide: Text.ElideRight }
                            T { text: AppsText.apps(card.modelData[1]); color: Theme.dim; font.pixelSize: 11 }
                        }
                        MouseArea { id: cardArea; anchors.fill: parent; hoverEnabled: true; cursorShape: Qt.PointingHandCursor; onClicked: pg.category = card.modelData[0] }
                    }
                }
            }
        }

        // the results
        ListView {
            id: list
            Layout.fillWidth: true
            Layout.fillHeight: true
            visible: !pg.browsing
            model: pg.results
            clip: true
            spacing: 2
            boundsBehavior: Flickable.StopAtBounds
            delegate: AppsRow {
                required property var modelData
                width: list.width
                app: modelData
            }
            footer: Item {
                width: list.width
                height: pg.results.length >= pg.shown ? 40 : 0
                T { visible: pg.results.length >= pg.shown; anchors.centerIn: parent; text: I18n.tr("Only the first %1 are shown: search for more words to narrow it down.").arg(pg.shown); color: Theme.dim; font.pixelSize: 11 }
            }
            T {
                visible: pg.results.length === 0 && !pg.searching
                anchors { horizontalCenter: parent.horizontalCenter; top: parent.top; topMargin: 30 }
                text: pg.error !== "" ? pg.error : I18n.tr("No app matches.")
                color: pg.error !== "" ? Theme.red : Theme.dim
            }
        }
    }
}
