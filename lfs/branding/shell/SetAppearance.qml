import QtQuick
import QtQuick.Layouts
import Quickshell
import Quickshell.Io

// Appearance: wallpaper, accent colour, how the windows look, what the bar shows.
ColumnLayout {
    id: page
    spacing: 14

    // ------------------------------------------------------------------ wallpaper
    // ~/.config/privos/wallpaper: line 1 = the picture (empty = the default of this kind of session), line 2 = how it fills the screen.
    // `privos-wallpaper` reads it when it starts; a change restarts it.
    property string picture: ""
    property string fill: "fill"
    property var found: []                      // pictures in ~/Pictures and ~/Wallpapers
    readonly property string defaultPicture: "file:///usr/share/backgrounds/privos/" + (Role.priv ? "private" : Role.gateway ? "gateway" : "default") + ".png"

    function setWallpaper(path, mode) {
        page.picture = path;
        page.fill = mode;
        mkdir.running = true;
    }
    Process {
        id: mkdir
        command: ["mkdir", "-p", Prefs.dir]
        onExited: wpFile.setText(page.picture + "\n" + page.fill + "\n")
    }
    FileView {
        id: wpFile
        path: Prefs.dir + "/wallpaper"
        blockLoading: true
        printErrors: false
        onLoaded: {
            const l = text().split("\n");
            page.picture = l[0] ?? "";
            if (["stretch", "fit", "fill", "center", "tile"].indexOf(l[1]) >= 0) page.fill = l[1];
        }
        onSaved: Quickshell.execDetached(["sh", "-c", "pkill -u $(id -u) -x swaybg; exec privos-wallpaper"])
    }
    Process {
        id: scan
        command: ["sh", "-c", "find \"$HOME/Pictures\" \"$HOME/Wallpapers\" -maxdepth 2 -type f \\( -iname '*.png' -o -iname '*.jpg' -o -iname '*.jpeg' -o -iname '*.webp' \\) 2>/dev/null | sort | head -40"]
        stdout: StdioCollector { onStreamFinished: page.found = text.split("\n").filter(l => l !== "") }
    }
    Component.onCompleted: scan.running = true

    SetCard {
        title: I18n.tr("Wallpaper")
        hint: I18n.tr("Pictures from your Pictures and Wallpapers folders. Screenshots land in Pictures too.")

        Flow {
            Layout.fillWidth: true
            spacing: 10
            Repeater {
                model: [""].concat(page.found)
                Rectangle {
                    id: tile
                    required property string modelData
                    readonly property bool on: page.picture === modelData
                    width: 132
                    height: 78
                    radius: Theme.radius
                    color: Theme.bg
                    border.color: on ? Theme.accent : (tileArea.containsMouse ? Theme.soft : Theme.edge)
                    border.width: on ? 3 : 1
                    clip: true
                    Image {
                        anchors { fill: parent; margins: 3 }
                        source: tile.modelData === "" ? page.defaultPicture : "file://" + tile.modelData
                        sourceSize.width: 264
                        fillMode: Image.PreserveAspectCrop
                        asynchronous: true
                    }
                    T {
                        visible: tile.modelData === ""
                        anchors { left: parent.left; bottom: parent.bottom; margins: 6 }
                        text: I18n.tr("Default")
                        font.pixelSize: 11
                        style: Text.Outline
                        styleColor: "#000000"
                    }
                    MouseArea {
                        id: tileArea
                        anchors.fill: parent
                        hoverEnabled: true
                        cursorShape: Qt.PointingHandCursor
                        onClicked: page.setWallpaper(tile.modelData, page.fill)
                    }
                }
            }
        }
        SetRow {
            title: I18n.tr("Fit")
            SetChoice {
                options: [{ value: "fill", label: I18n.tr("Fill") }, { value: "fit", label: I18n.tr("Fit") }, { value: "stretch", label: I18n.tr("Stretch") },
                          { value: "center", label: I18n.tr("Center") }, { value: "tile", label: I18n.tr("Tile") }]
                current: page.fill
                onPicked: value => page.setWallpaper(page.picture, value)
            }
        }
    }

    // ------------------------------------------------------------------ colour
    SetCard {
        title: I18n.tr("Colour")
        SetRow {
            title: I18n.tr("Accent colour")
            hint: I18n.tr("The bar, these windows and the border of the active window.")
            Row {
                spacing: 8
                Repeater {
                    model: ["#f0f0f0", "#8c5cff", "#4c8dff", "#2ec4b6", "#5fd4a0", "#f2b24a", "#e664aa", "#e5546f"]
                    Rectangle {
                        id: sw
                        required property string modelData
                        readonly property bool on: Theme.plain ? modelData === "#f0f0f0" : Prefs.get("accent", "") === modelData
                        width: 26
                        height: 26
                        radius: Theme.radius
                        color: modelData
                        border.color: on ? Theme.text : (swArea.containsMouse ? Theme.sub : "transparent")
                        border.width: 2
                        MouseArea {
                            id: swArea
                            anchors.fill: parent
                            hoverEnabled: true
                            cursorShape: Qt.PointingHandCursor
                            onClicked: { Prefs.set("accent", sw.modelData); HyprConf.apply(); }
                        }
                    }
                }
            }
        }
    }

    // ------------------------------------------------------------------ windows
    SetCard {
        title: I18n.tr("Windows")
        SetRow {
            title: I18n.tr("Gap between windows")
            SetSlider { from: 0; to: 20; value: Prefs.get("gapsIn", 4); trackWidth: 160; onReleased: v => { Prefs.set("gapsIn", v); HyprConf.apply(); } }
        }
        SetRow {
            title: I18n.tr("Gap to the screen edge")
            SetSlider { from: 0; to: 30; value: Prefs.get("gapsOut", 8); trackWidth: 160; onReleased: v => { Prefs.set("gapsOut", v); HyprConf.apply(); } }
        }
        SetRow {
            title: I18n.tr("Border width")
            SetSlider { from: 0; to: 6; value: Prefs.get("border", 1); trackWidth: 160; onReleased: v => { Prefs.set("border", v); HyprConf.apply(); } }
        }
        SetRow {
            title: I18n.tr("Rounded corners")
            SetSlider { from: 0; to: 20; value: Prefs.get("rounding", 0); trackWidth: 160; onReleased: v => { Prefs.set("rounding", v); HyprConf.apply(); } }
        }
        SetRow {
            title: I18n.tr("Animations")
            hint: I18n.tr("Smooth movements of windows, menus and notifications. Automatic: full when the graphics card draws or the computer has four or more processor cores, otherwise reduced.")
            SetChoice {
                options: [{ value: "auto", label: I18n.tr("Automatic") }, { value: "full", label: I18n.tr("Full") },
                          { value: "reduced", label: I18n.tr("Reduced") }, { value: "off", label: I18n.tr("Off") }]
                current: Theme.animSetting
                onPicked: value => { Prefs.set("animations", value); HyprConf.apply(); }
            }
        }
    }

    // ------------------------------------------------------------------ bar
    SetCard {
        title: I18n.tr("Bar")
        SetRow {
            title: I18n.tr("Larger bar")
            SetSwitch { checked: Theme.bigBar; onToggled: value => Prefs.set("bigBar", value) }
        }
        SetRow {
            title: I18n.tr("Show the title of the active window")
            SetSwitch { checked: Prefs.get("showTitle", true); onToggled: value => Prefs.set("showTitle", value) }
        }
        SetRow {
            title: I18n.tr("Show the date")
            SetSwitch { checked: Prefs.get("showDate", true); onToggled: value => Prefs.set("showDate", value) }
        }
        SetRow {
            title: I18n.tr("Show what plays")
            hint: I18n.tr("The title of music and videos. A click on it opens pause and next.")
            SetSwitch { checked: Prefs.get("showMusic", true); onToggled: value => Prefs.set("showMusic", value) }
        }
        SetRow {
            title: I18n.tr("Show the memory use")
            SetSwitch { checked: Prefs.get("showRam", true); onToggled: value => Prefs.set("showRam", value) }
        }
    }

    // ------------------------------------------------------------------ the empty desktop
    SetCard {
        title: I18n.tr("Empty desktop")
        SetRow {
            title: I18n.tr("Show the summary of the system")
            SetSwitch { checked: Prefs.get("showSummary", true); onToggled: value => Prefs.set("showSummary", value) }
        }
        SetRow {
            title: I18n.tr("Show the short help")
            hint: I18n.tr("Your own text instead: write it into the file") + " ~/.config/privos/text.txt"
            SetSwitch { checked: Prefs.get("showHelp", true); onToggled: value => Prefs.set("showHelp", value) }
        }
    }
}
