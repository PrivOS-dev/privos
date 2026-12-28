import QtQuick
import QtQuick.Layouts
import Quickshell
import Quickshell.Io

// Keyboard and mouse. The values go through Prefs to HyprConf (hypr-user.lua) and are applied with a reload.
ColumnLayout {
    id: page
    spacing: 14

    // layouts the owner can add (the xkb file must exist: that is checked below)
    readonly property var catalogue: [
        { layout: "us", variant: "",           name: "English (US)" },
        { layout: "us", variant: "intl",       name: "English (US, international)" },
        { layout: "us", variant: "dvorak",     name: "English (Dvorak)" },
        { layout: "us", variant: "colemak",    name: "English (Colemak)" },
        { layout: "gb", variant: "",           name: "English (UK)" },
        { layout: "de", variant: "",           name: "German" },
        { layout: "de", variant: "nodeadkeys", name: "German (no dead keys)" },
        { layout: "at", variant: "",           name: "German (Austria)" },
        { layout: "ch", variant: "",           name: "German (Switzerland)" },
        { layout: "fr", variant: "",           name: "French" },
        { layout: "be", variant: "",           name: "Belgian" },
        { layout: "es", variant: "",           name: "Spanish" },
        { layout: "pt", variant: "",           name: "Portuguese" },
        { layout: "it", variant: "",           name: "Italian" },
        { layout: "nl", variant: "",           name: "Dutch" },
        { layout: "se", variant: "",           name: "Swedish" },
        { layout: "no", variant: "",           name: "Norwegian" },
        { layout: "dk", variant: "",           name: "Danish" },
        { layout: "fi", variant: "",           name: "Finnish" },
        { layout: "pl", variant: "",           name: "Polish" },
        { layout: "cz", variant: "",           name: "Czech" },
        { layout: "sk", variant: "",           name: "Slovak" },
        { layout: "hu", variant: "",           name: "Hungarian" },
        { layout: "ro", variant: "",           name: "Romanian" },
        { layout: "ru", variant: "",           name: "Russian" },
        { layout: "ua", variant: "",           name: "Ukrainian" },
        { layout: "tr", variant: "",           name: "Turkish" },
        { layout: "gr", variant: "",           name: "Greek" },
        { layout: "il", variant: "",           name: "Hebrew" },
        { layout: "jp", variant: "",           name: "Japanese" }
    ]
    property var installed: ({})                // file names in /usr/share/X11/xkb/symbols
    readonly property var layouts: Prefs.get("kbLayouts", [{ layout: "us", variant: "" }])

    Process {
        id: scan
        command: ["ls", "/usr/share/X11/xkb/symbols"]
        stdout: StdioCollector {
            onStreamFinished: {
                const m = {};
                for (const l of text.split("\n")) if (l !== "") m[l] = true;
                page.installed = m;
            }
        }
    }
    Component.onCompleted: scan.running = true

    function nameOf(l) {
        for (const c of catalogue) if (c.layout === l.layout && c.variant === (l.variant || "")) return c.name;
        return l.layout + (l.variant ? " (" + l.variant + ")" : "");
    }
    function setLayouts(list) { Prefs.set("kbLayouts", list); HyprConf.apply(); }
    function addLayout(key) {
        const [layout, variant] = key.split("/");
        if (layouts.some(l => l.layout === layout && (l.variant || "") === variant)) return;
        setLayouts(layouts.concat([{ layout: layout, variant: variant }]));
    }
    function removeLayout(i) {
        if (layouts.length <= 1) return;
        setLayouts(layouts.filter((l, j) => j !== i));
    }
    function pick(key, value) { Prefs.set(key, value); HyprConf.apply(); }

    // ------------------------------------------------------------------ keyboard layouts
    SetCard {
        title: I18n.tr("Keyboard layouts")
        hint: layouts.length > 1 ? I18n.tr("The first one is used at start; switch between them with the keys chosen below.") : ""

        Repeater {
            model: page.layouts
            RowLayout {
                id: lay
                required property var modelData
                required property int index
                Layout.fillWidth: true
                spacing: 10
                T { text: (lay.index + 1) + "."; color: Theme.dim }
                T { Layout.fillWidth: true; text: page.nameOf(lay.modelData) }
                GwButton {
                    visible: page.layouts.length > 1
                    label: I18n.tr("Remove")
                    tint: Theme.amber
                    onClicked: page.removeLayout(lay.index)
                }
            }
        }
        SetRow {
            title: I18n.tr("Add a layout")
            SetDropdown {
                options: page.catalogue.filter(c => page.installed[c.layout] === true && !page.layouts.some(l => l.layout === c.layout && (l.variant || "") === c.variant))
                                       .map(c => ({ value: c.layout + "/" + c.variant, label: c.name }))
                current: ""
                placeholder: I18n.tr("Choose ...")
                rows: 8
                minWidth: 240
                onPicked: value => page.addLayout(value)
            }
        }
        SetRow {
            visible: page.layouts.length > 1
            title: I18n.tr("Switch layout with")
            SetDropdown {
                options: [{ value: "grp:alt_shift_toggle", label: "Alt + Shift" }, { value: "grp:ctrl_shift_toggle", label: "Ctrl + Shift" },
                          { value: "grp:alt_space_toggle", label: "Alt + Space" }, { value: "grp:caps_toggle", label: "Caps Lock" }]
                current: Prefs.get("kbSwitch", "grp:alt_shift_toggle")
                onPicked: value => page.pick("kbSwitch", value)
            }
        }
    }

    SetCard {
        title: I18n.tr("Keys")
        SetRow {
            title: I18n.tr("Caps Lock key")
            SetDropdown {
                options: [{ value: "", label: I18n.tr("Normal") }, { value: "caps:escape", label: I18n.tr("Acts as Escape") },
                          { value: "ctrl:nocaps", label: I18n.tr("Acts as Ctrl") }, { value: "ctrl:swapcaps", label: I18n.tr("Swapped with Ctrl") }]
                current: Prefs.get("kbCaps", "")
                onPicked: value => page.pick("kbCaps", value)
            }
        }
        SetRow {
            title: I18n.tr("Compose key")
            hint: I18n.tr("Press it, then two keys, to type a character that is not on the keyboard (for example \" and a gives ä).")
            SetDropdown {
                options: [{ value: "", label: I18n.tr("Off") }, { value: "compose:ralt", label: I18n.tr("Right Alt") },
                          { value: "compose:menu", label: I18n.tr("Menu key") }, { value: "compose:caps", label: "Caps Lock" }]
                current: Prefs.get("kbCompose", "")
                onPicked: value => page.pick("kbCompose", value)
            }
        }
        SetRow {
            title: I18n.tr("Delay before a key repeats")
            SetSlider { from: 150; to: 700; step: 10; unit: " ms"; value: Prefs.get("repeatDelay", 250); onReleased: v => page.pick("repeatDelay", v) }
        }
        SetRow {
            title: I18n.tr("Repeat speed")
            SetSlider { from: 5; to: 60; unit: "/s"; value: Prefs.get("repeatRate", 35); onReleased: v => page.pick("repeatRate", v) }
        }
        SetRow {
            title: I18n.tr("Num Lock on at start")
            SetSwitch { checked: Prefs.get("numlock", true); onToggled: value => page.pick("numlock", value) }
        }
    }

    // ------------------------------------------------------------------ mouse and touchpad
    SetCard {
        title: I18n.tr("Mouse and touchpad")
        SetRow {
            title: I18n.tr("Pointer speed")
            SetSlider { from: -1; to: 1; step: 0.1; decimals: 1; value: Prefs.get("mouseSpeed", 0); onReleased: v => page.pick("mouseSpeed", Math.round(v * 10) / 10) }
        }
        SetRow {
            title: I18n.tr("No pointer acceleration")
            hint: I18n.tr("The pointer moves as far as the mouse does, whatever the speed.")
            SetSwitch { checked: Prefs.get("mouseFlat", false); onToggled: value => page.pick("mouseFlat", value) }
        }
        SetRow {
            title: I18n.tr("Natural scrolling")
            hint: I18n.tr("The page follows the finger, as on a phone.")
            SetSwitch { checked: Prefs.get("naturalScroll", false); onToggled: value => page.pick("naturalScroll", value) }
        }
        SetRow {
            title: I18n.tr("Left-handed mouse")
            hint: I18n.tr("Swaps the left and the right button.")
            SetSwitch { checked: Prefs.get("leftHanded", false); onToggled: value => page.pick("leftHanded", value) }
        }
        SetRow {
            title: I18n.tr("Tap to click (touchpad)")
            SetSwitch { checked: Prefs.get("tapToClick", true); onToggled: value => page.pick("tapToClick", value) }
        }
    }
}
