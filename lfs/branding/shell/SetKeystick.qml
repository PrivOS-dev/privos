import QtQuick
import QtQuick.Layouts

// Settings > Privacy and security: what opens the encrypted disk at the start: key sticks, the passphrase, the chip of this computer, the emergency code. See Keystick.qml.
SetCard {
    id: card
    property string form: ""                // what is being done: "make" | "code" | "write" (the new code is shown) | "phrase" | "chip" | "remove" | "pulled"
    property int slot: -1                   // ... with which of the ways
    property string pull: "nothing"
    readonly property bool encrypted: Keystick.now.encrypted === true
    readonly property bool hasStick: Keystick.ways.some(w => w.kind === "stick" || w.kind === "both")
    readonly property bool hasCode: Keystick.ways.some(w => w.kind === "code")
    readonly property bool hasChip: Keystick.ways.some(w => w.kind === "chip")
    readonly property bool hasPhrase: Keystick.ways.some(w => w.kind === "phrase")

    visible: Keystick.access
    title: I18n.tr("Key of the disk")
    hint: encrypted ? I18n.tr("The system on the disk is encrypted. Each of these opens it at the start, on its own.")
                    : I18n.tr("The disk that PrivOS runs from is not encrypted. That can be chosen when PrivOS is installed.")

    Binding { target: Keystick; property: "wanted"; value: Session.settingsOpen }
    Connections {
        target: Keystick
        function onDone(what) {
            if (what === "code") card.begin("write", -1);
            else if (what !== "state") card.begin("", -1);
        }
    }
    function begin(what, slot) {
        card.form = what;
        card.slot = slot;
        Keystick.message = "";
        if (what !== "write") Keystick.code = "";
    }
    function nameOf(way) {
        const name = way.name !== "" ? way.name : I18n.tr("USB stick");
        return way.kind === "stick" ? I18n.tr("Key stick: %1").arg(name) : way.kind === "both" ? I18n.tr("Key stick and passphrase: %1").arg(name)
             : way.kind === "code" ? I18n.tr("Emergency code") : way.kind === "chip" ? I18n.tr("Chip of this computer and passphrase") : I18n.tr("Passphrase");
    }
    function chipSays(works) {
        switch (works) {
        case "ok": return I18n.tr("It opens the disk in this computer only.");
        case "locked": return I18n.tr("Too many wrong passphrases: the chip takes a break.");
        case "changed": return I18n.tr("It does not open the disk any more: this computer starts differently than then. Secure Boot or its keys have changed. If that was you, renew it.");
        case "other": return I18n.tr("It does not open the disk any more: the chip was cleared, or it is another one. Renew it.");
        }
        return I18n.tr("The chip does not answer. It may be switched off in the UEFI.");
    }
    function aboutOf(way) {
        const made = way.made > 0 ? I18n.tr("Made on %1.").arg(new Date(way.made * 1000).toLocaleDateString(Qt.locale(I18n.lang === "de" ? "de_DE" : "en_GB"), I18n.lang === "de" ? "d. MMMM yyyy" : "d MMMM yyyy")) : "";
        return [made, way.here ? I18n.tr("It is plugged in.") : "", way.kind === "code" ? I18n.tr("For the day when nothing else opens the disk: it is typed at the start.")
              : way.kind === "chip" ? card.chipSays(way.works) : way.kind === "phrase" && card.hasStick ? I18n.tr("It opens the disk without the stick. Remove it if PrivOS should start only with the stick.") : ""]
            .filter(t => t !== "").join(" ");
    }

    // ---- what opens it
    Repeater {
        model: card.encrypted ? Keystick.ways : []
        SetRow {
            required property var modelData
            title: card.nameOf(modelData)
            hint: card.aboutOf(modelData)
            GwButton { visible: modelData.kind === "phrase"; label: I18n.tr("Change ..."); tint: Theme.accent; onClicked: card.begin("phrase", modelData.slot) }
            GwButton { visible: modelData.kind === "chip" && Keystick.chip === "ok"; label: I18n.tr("Renew ..."); tint: Theme.accent; onClicked: card.begin("chip", modelData.slot) }
            GwButton { visible: modelData.kind === "code"; label: I18n.tr("New code ..."); tint: Theme.accent; onClicked: card.begin("code", modelData.slot) }
            GwButton {
                visible: modelData.kind !== "code" && Keystick.ways.length > 1
                label: I18n.tr("Remove ...")
                tint: Theme.amber
                onClicked: card.begin(modelData.kind === "chip" ? "phrase" : "remove", modelData.slot)         // (instead of the chip the passphrase alone opens it again)
            }
        }
    }
    SetRow {
        visible: card.encrypted && !card.hasCode
        title: I18n.tr("Emergency code")
        hint: I18n.tr("There is none yet. It opens the disk when a stick is lost or a passphrase is forgotten.")
        GwButton { label: I18n.tr("Make ..."); tint: Theme.accent; onClicked: card.begin("code", -1) }
    }
    SetRow {
        visible: card.encrypted && !card.hasChip
        title: I18n.tr("The chip of this computer")
        hint: Keystick.chip === "none" || Keystick.chip === "failed" ? I18n.tr("There is none (TPM 2.0), or it is switched off in the UEFI.")
            : Keystick.chip === "blind" ? I18n.tr("There is one, but it learns nothing about the start of this computer. That takes a start with UEFI.")
            : Keystick.chip === "locked" ? card.chipSays("locked")
            : I18n.tr("With it your passphrase opens the disk in this computer only, and nobody can try many of them.") + (card.hasCode ? "" : " " + I18n.tr("Make an emergency code first: a chip can break, too."))
        GwButton { visible: Keystick.chip === "ok" && card.hasCode; label: I18n.tr("Set up ..."); tint: Theme.accent; onClicked: card.begin("chip", -1) }
    }
    SetRow {
        visible: card.encrypted
        title: card.hasStick ? I18n.tr("Another key stick") : I18n.tr("A USB stick as the key")
        hint: card.hasStick ? I18n.tr("A spare one, kept somewhere else, helps when the first one breaks. The files on the stick can stay.")
                            : I18n.tr("Then PrivOS starts with this stick plugged in, and there is nothing to type. The files on the stick can stay.")
        GwButton { label: I18n.tr("Make ..."); tint: Theme.accent; onClicked: card.begin("make", -1) }
    }
    SetRow {
        visible: card.encrypted && card.hasStick
        title: I18n.tr("When the key stick is pulled out")
        hint: I18n.tr("After the start the stick is not needed any more. If PrivOS should notice that it is gone, choose here what happens then.")
        SetDropdown {
            options: [{ value: "nothing", label: I18n.tr("Nothing") }, { value: "lock", label: I18n.tr("Lock the screen") }, { value: "off", label: I18n.tr("Switch off") }]
            current: card.form === "pulled" ? card.pull : Keystick.now.pulled ?? "nothing"
            onPicked: value => {
                card.pull = value;
                if (Keystick.now.unlocked === true) Keystick.ask({ do: "pulled", what: value });
                else card.begin("pulled", -1);
            }
        }
    }

    // ---- what is being done
    Rectangle { visible: card.form !== ""; Layout.fillWidth: true; implicitHeight: 1; color: Theme.edge }
    Loader {
        Layout.fillWidth: true
        active: card.encrypted && card.form !== ""
        visible: active
        sourceComponent: card.form === "make" ? makeForm : card.form === "code" ? codeForm : card.form === "write" ? writeForm : card.form === "phrase" ? phraseForm
                       : card.form === "chip" ? chipForm : card.form === "remove" ? removeForm : pulledForm
    }

    // the end of every form: what opens the disk now, if no plugged-in stick does; root's password, once; the button
    component Go: ColumnLayout {
        id: go
        property string label
        property bool ready: true
        property bool needs: !Keystick.ready(-1)                        // something that opens the disk has to be typed
        signal fire(var req)                                            // what to add to it: password, have
        function send(password) {
            if (!go.ready || Keystick.busy || (go.needs && have.text === "")) return;
            const req = go.needs ? { have: have.text } : {};
            if (password !== "") req.password = password;
            go.fire(req);
        }
        Layout.fillWidth: true
        spacing: 8
        T {
            visible: go.needs
            Layout.fillWidth: true
            wrapMode: Text.Wrap
            text: I18n.tr("To change that, something is needed that opens the disk now: plug in a key stick, or type the emergency code or the passphrase of the disk.")
        }
        GwField { id: have; visible: go.needs; Layout.fillWidth: true; secret: true; focusColor: Theme.accent; placeholder: I18n.tr("Emergency code or passphrase of the disk"); onCancelled: card.begin("", -1) }
        T { visible: Keystick.message !== ""; Layout.fillWidth: true; wrapMode: Text.Wrap; color: Theme.red; text: Keystick.message }
        T { visible: Keystick.busy; Layout.fillWidth: true; color: Theme.sub; text: I18n.tr("One moment ...") }
        RootPassword {
            visible: Keystick.now.unlocked !== true
            ready: go.ready && !Keystick.busy && (!go.needs || have.text !== "")
            label: go.label
            onDone: password => go.send(password)
            onCancelled: card.begin("", -1)
        }
        RowLayout {
            Layout.fillWidth: true
            spacing: 8
            Item { Layout.fillWidth: true }
            GwButton { label: I18n.tr("Cancel"); tint: Theme.sub; onClicked: card.begin("", -1) }
            GwButton { visible: Keystick.now.unlocked === true; label: go.label; tint: Theme.accent; opacity: go.ready && !Keystick.busy && (!go.needs || have.text !== "") ? 1 : 0.4; onClicked: go.send("") }
        }
    }
    // a passphrase, twice
    component Twice: ColumnLayout {
        id: twice
        readonly property string value: one.text
        readonly property bool ready: one.text.length >= 8 && one.text === two.text
        Layout.fillWidth: true
        spacing: 8
        GwField { id: one; Layout.fillWidth: true; secret: true; focusColor: Theme.accent; placeholder: I18n.tr("New passphrase of the disk, at least 8 characters"); onCancelled: card.begin("", -1) }
        GwField { id: two; Layout.fillWidth: true; secret: true; focusColor: Theme.accent; placeholder: I18n.tr("The same once more"); onCancelled: card.begin("", -1) }
        T { visible: two.text !== "" && two.text.length >= one.text.length && one.text !== two.text; Layout.fillWidth: true; color: Theme.red; text: I18n.tr("The two are not the same.") }
    }
    component Line: T { Layout.fillWidth: true; wrapMode: Text.Wrap }

    Component {
        id: makeForm
        ColumnLayout {
            id: make
            property string picked: ""
            property bool both: false
            property bool wipe: false
            readonly property var good: Keystick.sticks.filter(s => ["mounted", "readonly", "small", "error"].indexOf(s.why) < 0)
            readonly property var stick: good.find(s => s.seq === picked) ?? good.find(s => s.slot === null) ?? null         // (one that is a key already only when it was chosen)
            readonly property bool must: stick !== null && ["early", "whole", "taken"].indexOf(stick.why) >= 0
            readonly property bool erase: stick !== null && (stick.why !== "" || wipe)
            spacing: 10
            Line { visible: make.stick === null; color: Theme.amber; text: I18n.tr("Plug in the stick now. It shows up here by itself.") }
            Line {
                visible: text !== ""
                color: Theme.sub
                text: Keystick.sticks.filter(s => make.good.indexOf(s) < 0).map(s => (s.name || s.path) + ": " + (s.why === "mounted" ? I18n.tr("Something on this stick is in use.")
                    : s.why === "readonly" ? I18n.tr("This stick is write-protected.") : s.why === "small" ? I18n.tr("This stick is too small.") : I18n.tr("This stick cannot be read."))).join("\n")
            }
            SetRow {
                visible: make.good.length > 0
                title: I18n.tr("Stick")
                hint: make.stick === null ? "" : [
                    make.stick.slot !== null ? I18n.tr("It is a key of this disk already. It gets a new one, the old one does not count any more.") : make.stick.old ? I18n.tr("There is an old key of this disk on it.") : "",
                    make.must ? I18n.tr("The key has no room next to what is on it: the stick has to be erased.") : make.stick.why === "empty" ? I18n.tr("It is empty.") : "",
                    make.stick.boots && !make.erase ? I18n.tr("Computers can be started from it, too: yours may then start the stick instead of PrivOS.") : ""].filter(t => t !== "").join(" ")
                SetDropdown {
                    options: make.good.map(s => ({ value: s.seq, label: (s.name || I18n.tr("USB stick")) + "   " + (s.size / 1073741824).toFixed(1) + " GB" }))
                    current: make.stick?.seq ?? ""
                    placeholder: I18n.tr("Choose ...")
                    onPicked: value => { make.picked = value; make.wipe = false; }
                }
            }
            SetRow {
                visible: make.stick !== null && make.stick.why !== "empty"
                title: I18n.tr("Erase the stick")
                hint: make.erase ? I18n.tr("Everything on it is deleted. After that it is an empty stick for files, with the key on it.")
                                 : I18n.tr("Not needed: the files on it stay. The key goes into a free gap before them, where nobody sees it.")
                SetSwitch { checked: make.must || make.wipe; onToggled: value => make.wipe = value }
            }
            SetRow {
                visible: make.stick !== null
                title: I18n.tr("It opens the disk")
                hint: make.both ? I18n.tr("Every start needs both. A stolen stick alone opens nothing.") : I18n.tr("There is nothing to type. Whoever has the stick and the computer gets in.")
                SetChoice {
                    options: [{ value: false, label: I18n.tr("alone") }, { value: true, label: I18n.tr("with a passphrase") }]
                    current: make.both
                    onPicked: value => make.both = value
                }
            }
            Twice { id: twice; visible: make.stick !== null && make.both }
            Go {
                visible: make.stick !== null
                ready: make.stick !== null && (!make.both || twice.ready)
                label: make.erase ? I18n.tr("Erase and make") : I18n.tr("Make")
                onFire: req => Keystick.ask(Object.assign(req, { do: "make", path: make.stick.path, seq: make.stick.seq, kind: make.both ? "both" : "stick", erase: make.erase, phrase: make.both ? twice.value : "" }))
            }
        }
    }
    Component {
        id: codeForm
        ColumnLayout {
            spacing: 10
            Line {
                text: I18n.tr("A new code is made and shown once. Have something to write at hand.") + " "
                      + (card.hasCode ? I18n.tr("The old one counts until you have typed two groups of the new one from your note.") : "")
            }
            Go { needs: false; label: I18n.tr("Show the new code"); onFire: req => Keystick.ask(Object.assign(req, { do: "code" })) }
        }
    }
    Component {
        id: writeForm
        ColumnLayout {
            id: write
            readonly property var groups: Keystick.code.split("-")
            readonly property var asked: { const a = Math.floor(Math.random() * 6), b = (a + 1 + Math.floor(Math.random() * 5)) % 6; return [Math.min(a, b), Math.max(a, b)]; }
            readonly property bool matches: groups.length === 6 && typed.text.toLowerCase().replace(/[\s-]/g, "") === groups[asked[0]] + groups[asked[1]]
            spacing: 10
            Line { text: I18n.tr("Write it down now, and do not keep it with the computer. It is not shown again.") }
            GridLayout {
                Layout.fillWidth: true
                columns: 3
                rowSpacing: 6
                columnSpacing: 6
                Repeater {
                    model: write.groups
                    Rectangle {
                        required property string modelData
                        required property int index
                        Layout.fillWidth: true
                        implicitHeight: 52
                        color: Theme.bg
                        border.color: Theme.edge
                        border.width: 1
                        T { x: 8; y: 5; text: index + 1; color: Theme.dim; font.pixelSize: 11 }
                        T { anchors.centerIn: parent; text: modelData; font.pixelSize: 24; font.weight: Font.DemiBold }
                    }
                }
            }
            Line { text: I18n.tr("Is it written down right? Type group %1 and group %2 from your note.").arg(write.asked[0] + 1).arg(write.asked[1] + 1) }
            GwField { id: typed; Layout.fillWidth: true; focusColor: Theme.accent; onCancelled: card.begin("", -1) }
            Line { visible: typed.text.replace(/[\s-]/g, "").length >= 8 && !write.matches; color: Theme.red; text: I18n.tr("That is not right.") }
            Go { ready: write.matches; label: I18n.tr("Done"); onFire: req => Keystick.ask(Object.assign(req, { do: "code-keep" })) }
        }
    }
    Component {
        id: phraseForm
        ColumnLayout {
            id: change
            readonly property bool instead: Keystick.ways.some(w => w.slot === card.slot && w.kind === "chip")
            spacing: 10
            Line { visible: change.instead; text: I18n.tr("Instead of the chip a passphrase alone opens the disk then, in every computer. It may be the one you have now.") }
            Twice { id: twice }
            Go { ready: twice.ready; label: change.instead ? I18n.tr("Remove the chip") : I18n.tr("Change"); onFire: req => Keystick.ask(Object.assign(req, { do: "phrase", new: twice.value, slot: card.slot })) }
        }
    }
    Component {
        id: chipForm
        ColumnLayout {
            spacing: 10
            Line {
                text: I18n.tr("The start asks for the passphrase as ever, but only the chip of this computer knows the rest of the key. It counts wrong passphrases and takes a break when there are too many.")
                      + (card.hasPhrase ? " " + I18n.tr("After that the passphrase you have now opens nothing on its own. You can take the same one again.") : "")
            }
            Line { text: I18n.tr("Keep the emergency code: it is needed when the chip breaks, when Secure Boot or its keys change, and sometimes after an update of the UEFI. Then renew the chip here.") }
            Line { visible: SecureBoot.access && ["ready", "keys", "switch", "restart"].indexOf(SecureBoot.how) >= 0; color: Theme.amber; text: I18n.tr("If you want Secure Boot, too, turn it on first. The chip notices the change and would have to be renewed.") }
            Twice { id: twice }
            Go { ready: twice.ready; label: card.hasChip ? I18n.tr("Renew") : I18n.tr("Set up"); onFire: req => Keystick.ask(Object.assign(req, { do: "chip", new: twice.value })) }
        }
    }
    Component {
        id: removeForm
        ColumnLayout {
            spacing: 10
            Line { text: I18n.tr("After that this does not open the disk any more: %1").arg(card.nameOf(Keystick.ways.find(w => w.slot === card.slot) ?? { kind: "phrase", name: "" })) }
            Go { needs: !Keystick.ready(card.slot); label: I18n.tr("Remove"); onFire: req => Keystick.ask(Object.assign(req, { do: "remove", slot: card.slot })) }
        }
    }
    Component {
        id: pulledForm
        Go { needs: false; label: I18n.tr("Save"); onFire: req => Keystick.ask(Object.assign(req, { do: "pulled", what: card.pull })) }
    }
}
