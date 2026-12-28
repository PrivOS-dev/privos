import QtQuick
import QtQuick.Layouts

// Settings > Hardware Spoof: the real hardware, what fits instead of it, and what programs see. See Spoof.qml.
ColumnLayout {
    id: page
    spacing: 14

    property var picked: null                                           // part -> choice, not saved yet; null: nothing was changed
    readonly property var shown: picked ?? Spoof.chosen
    readonly property bool again: Spoof.now.why === "unfinished" && Spoof.now.restart !== true && any       // (the same values, chosen once more: the next start tries them)
    readonly property bool changed: picked !== null && (again || Spoof.names.some(p => (picked[p] ?? "") !== (Spoof.chosen[p] ?? "")))
    readonly property bool any: Object.keys(Spoof.chosen).length > 0

    Binding { target: Spoof; property: "wanted"; value: Session.settingsOpen }
    Connections { target: Spoof; function onNowChanged() { page.picked = null; } }

    function pick(part, value) {
        const m = Object.assign({}, page.shown);
        m[part] = value;
        page.picked = m;
    }
    function recommended() {
        const m = {};
        for (const p of Spoof.names) m[p] = Spoof.real[p]?.best ?? "";
        page.picked = m;
    }
    function gb(kb) { return (kb / 1048576).toFixed(1) + " GB"; }

    // why a part cannot be changed here
    function stays(part, why) {
        switch (why) {
        case "vm": return I18n.tr("In a virtual machine the processor cannot get another name. On a real computer it can.");
        case "no": return I18n.tr("This processor does not let anybody change its name.");
        case "soft": return I18n.tr("There is no graphics card that draws: programs only see the processor.");
        case "last": return I18n.tr("There is no weaker one of its generation, so it stays real.");
        case "laptop": return I18n.tr("In a laptop it stays real: keys and touchpad are set up by that name.");
        }
        return I18n.tr("PrivOS does not know it, so it stays real.");
    }
    function effect(part) {
        switch (part) {
        case "cpu": return I18n.tr("Same generation and number of cores. Nothing changes.");
        case "gpu": return I18n.tr("Almost nothing changes; some games choose smaller presets. The number of the card on the bus and the size of its memory stay real.");
        case "ram": return I18n.tr("A usual size instead of the exact one. With a smaller size programs take less.");
        case "board": return I18n.tr("Common ones that fit the processor. Nothing changes.");
        case "numbers": return I18n.tr("Of disks, USB devices, screens, mainboard and battery. Invented, and the same ones as long as this is on. The arrangement of the screens and the chosen sound device may have to be set once more.");
        }
        return I18n.tr("Another one at every start, for the cable. In Wi-Fi it is already another one in every network. For your router this is a new device each time.");
    }
    function realOf(part) {
        const r = Spoof.real[part];
        if (!r || !r.real) return "";
        return I18n.tr("Really: %1").arg(part === "ram" ? page.gb(r.real) : r.real + (r.bios ? ", BIOS " + r.bios : ""));
    }
    function optionsOf(part) {
        const r = Spoof.real[part];
        return [{ value: "", label: I18n.tr("the real one") }].concat((r?.choices ?? []).map(c => ({ value: c.id, label: c.name + (c.id === r.best ? "   " + I18n.tr("(recommended)") : "") })));
    }

    // ---- is it on?
    SetCard {
        title: "Hardware Spoof"
        hint: I18n.tr("Many programs read which hardware a computer has and recognize it by that. The kernel of PrivOS can tell all of them something else: the desktop, apps from Flathub, browsers. Never more than what is there, so nothing is promised to a program that the computer cannot do.")
        T { visible: Spoof.asked && !Spoof.access; Layout.fillWidth: true; wrapMode: Text.Wrap; color: Theme.sub; text: I18n.tr("This works only in the normal session.") }
        T {
            visible: Spoof.access && !Spoof.on && Spoof.now.can === true && !page.any
            Layout.fillWidth: true
            text: I18n.tr("Off: programs see the real hardware.")
        }
        T { visible: Spoof.access && Spoof.now.can === false; Layout.fillWidth: true; wrapMode: Text.Wrap; color: Theme.amber; text: Spoof.reasonOf("kernel") }
        T { visible: Spoof.on; Layout.fillWidth: true; color: Theme.green; text: I18n.tr("On: programs see what is chosen below.") }
        T {
            visible: Spoof.access && !Spoof.on && page.any && Spoof.now.restart === true
            Layout.fillWidth: true
            wrapMode: Text.Wrap
            color: Theme.amber
            text: I18n.tr("Chosen, but not in force yet: it counts from the next start on.")
        }
        T {
            readonly property string stale: (Spoof.now.left ?? []).map(p => Spoof.partName(p)).join(", ")
            visible: Spoof.access && text !== "" && Spoof.now.restart !== true && (page.any && !Spoof.on || stale !== "")
            Layout.fillWidth: true
            wrapMode: Text.Wrap
            color: Theme.amber
            text: Spoof.trouble(Spoof.now.why ?? "", stale)
        }
        T {
            visible: Spoof.on && (Spoof.now.parts ?? []).indexOf("cpu") >= 0 && Spoof.now.told === false
            Layout.fillWidth: true
            wrapMode: Text.Wrap
            color: Theme.amber
            text: I18n.tr("The processor did not take the other name. Programs that ask the processor itself still see the real one.")
        }
        RowLayout {
            visible: Spoof.access && Spoof.now.can === true && !Spoof.locked
            Layout.alignment: Qt.AlignRight
            spacing: 8
            GwButton { visible: page.any || page.changed; label: I18n.tr("All real"); tint: Theme.amber; onClicked: page.picked = ({}) }
            GwButton { visible: page.again; label: I18n.tr("Try again"); tint: Theme.accent; onClicked: page.picked = Object.assign({}, Spoof.chosen) }
            GwButton { label: I18n.tr("Use the recommended values"); tint: Theme.accent; onClicked: page.recommended() }
        }
    }

    // ---- while it is on, what is really there is shown only to the owner
    SetCard {
        visible: Spoof.locked
        title: I18n.tr("Change or switch off")
        hint: I18n.tr("What is really in this computer is shown only after root's password, so that no program can ask for it here.")
        RootPassword { ready: !Spoof.busy; label: I18n.tr("Show"); onDone: password => Spoof.ask({ do: "unlock", password: password }) }
    }

    SetCard {
        visible: Spoof.access && (Spoof.now.can === true)
        title: I18n.tr("What programs are told")
        Repeater {
            model: Spoof.names
            SetRow {
                id: row
                required property string modelData
                readonly property var part: Spoof.real[modelData] ?? null
                readonly property bool invented: modelData === "numbers" || modelData === "mac"
                readonly property bool fits: part !== null && part.choices.length > 0
                title: Spoof.partName(modelData)
                hint: Spoof.locked ? "" : [page.realOf(modelData), fits ? page.effect(modelData) : page.stays(modelData, part?.why ?? "")].filter(t => t !== "").join("\n")
                T {
                    visible: Spoof.locked || (!row.fits && !row.invented)
                    color: Theme.sub
                    text: {
                        const v = Spoof.chosen[row.modelData] ?? "";
                        return v === "" ? I18n.tr("the real one") : v === "new" ? I18n.tr("invented") : row.modelData === "ram" ? v + " GB" : v;
                    }
                }
                SetDropdown {
                    visible: !Spoof.locked && row.fits && !row.invented
                    options: page.optionsOf(row.modelData)
                    current: page.shown[row.modelData] ?? ""
                    onPicked: value => page.pick(row.modelData, value)
                }
                SetSwitch {
                    visible: !Spoof.locked && row.invented
                    checked: (page.shown[row.modelData] ?? "") !== ""
                    onToggled: value => page.pick(row.modelData, value ? "new" : "")
                }
            }
        }
    }

    SetCard {
        visible: Spoof.access && (page.changed || Spoof.now.restart === true || Spoof.message !== "")
        title: page.changed ? I18n.tr("Save") : I18n.tr("Restart")
        T {
            visible: page.changed
            Layout.fillWidth: true
            wrapMode: Text.Wrap
            text: I18n.tr("This counts from the next start on. If that start does not get through, the one after it is made with the real hardware again.")
        }
        RootPassword {
            visible: page.changed && Spoof.now.unlocked !== true
            ready: !Spoof.busy
            label: I18n.tr("Save")
            onDone: password => Spoof.ask({ do: "set", parts: page.picked, password: password })
        }
        GwButton {
            visible: page.changed && Spoof.now.unlocked === true
            Layout.alignment: Qt.AlignRight
            label: I18n.tr("Save")
            tint: Theme.accent
            onClicked: Spoof.ask({ do: "set", parts: page.picked })
        }
        T { visible: Spoof.message !== ""; Layout.fillWidth: true; wrapMode: Text.Wrap; color: Theme.red; text: Spoof.message }
        SetRow {
            visible: !page.changed && Spoof.now.restart === true
            title: I18n.tr("Saved. It counts from the next start on.")
            GwButton { label: I18n.tr("Restart ..."); tint: Theme.accent; onClicked: Session.powerOpen = true }
        }
    }

    // ---- the proof
    SetCard {
        title: I18n.tr("Check")
        hint: I18n.tr("Asks like a program without any rights: the files of the system, the processor itself, OpenGL and Vulkan.")
        GwButton { label: Spoof.looking ? I18n.tr("Looking ...") : I18n.tr("What do programs see now?"); tint: Theme.accent; opacity: Spoof.looking ? 0.4 : 1; onClicked: Spoof.look() }
        Repeater {
            model: {
                const s = Spoof.seen;
                if (s === null) return [];
                const b = s.board, a = s.asked, list = [];
                const add = (name, value) => { if (value) list.push([name, value]); };
                add(Spoof.partName("cpu"), s.cpu.name);
                if (a.cpu !== s.cpu.name) add(I18n.tr("The processor itself says"), a.cpu);
                add(Spoof.partName("gpu"), (a.vk ?? [])[0] ?? a.gl);
                add(Spoof.partName("ram"), page.gb(s.ram));
                add(I18n.tr("Mainboard"), [b.board_vendor, b.board_name].filter(t => t).join(" "));
                add("BIOS", [b.bios_version, b.bios_date].filter(t => t).join(", "));
                for (const n of s.numbers) add(I18n.tr("Serial number"), n.name + ": " + n.number);
                for (const n of s.net) add(Spoof.partName("mac"), (n.wifi ? I18n.tr("Wi-Fi") : I18n.tr("Cable")) + ": " + n.address);
                return list;
            }
            RowLayout {
                required property var modelData
                Layout.fillWidth: true
                spacing: 18
                T { Layout.preferredWidth: 200; Layout.alignment: Qt.AlignTop; text: modelData[0]; color: Theme.sub; font.pixelSize: 12; wrapMode: Text.Wrap }
                T { Layout.fillWidth: true; text: modelData[1]; font.pixelSize: 12; wrapMode: Text.Wrap }
            }
        }
    }
    Note {
        text: I18n.tr("This helps against programs that collect data about the hardware. A program that looks for tricks can still find out something: how fast the processor is, which number the graphics card has on the bus and how much memory it has. Behind a gateway VM the network cards keep their addresses, because the gateway knows them by those.")
    }
}
