import QtQuick
import QtQuick.Layouts

// Sources: where apps come from, and the key each source signs with. Apps are installed only when their signature matches that key.
AppsPage {
    id: pg
    property string addMessage: ""
    property bool addOk: false
    property string removing: ""

    function spaced(fpr) { return fpr.replace(/(.{4})/g, "$1 ").trim(); }
    function validity(ts) { return ts ? I18n.tr("valid until %1").arg(new Date(ts * 1000).toISOString().substring(0, 10)) : I18n.tr("does not expire"); }
    Component.onCompleted: { AppsStore.refreshRemotes(); AppsStore.refreshStatus(); }

    AppsHead { text: I18n.tr("Sources") }
    Repeater {
        model: AppsStore.status.problems ?? []
        AppsNote { required property string modelData; text: modelData; tint: Theme.amber }
    }
    AppsNote { visible: AppsStore.fault !== ""; text: AppsStore.fault; tint: Theme.red }
    AppsNote {
        visible: AppsStore.remotesLoaded && AppsStore.remotes.length === 0
        text: I18n.tr("No source is set up yet.")
        buttonLabel: I18n.tr("Set up Flathub")
        buttonKind: "primary"
        buttonEnabled: AppsStore.status.guest !== true
        onButtonClicked: AppsStore.request("setup", {}, (ok, d) => AppsStore.refreshAll())
    }

    Repeater {
        model: AppsStore.remotes
        SetCard {
            id: card
            required property var modelData
            title: modelData.title && modelData.title !== "-" ? modelData.title + "  (" + modelData.name + ")" : modelData.name
            SetRow {
                title: I18n.tr("Address")
                hint: card.modelData.url
                AppsButton {
                    visible: pg.removing !== card.modelData.name
                    label: I18n.tr("Remove source")
                    kind: "danger"
                    onClicked: pg.removing = card.modelData.name
                }
                AppsButton {
                    visible: pg.removing === card.modelData.name
                    label: I18n.tr("Yes, remove it")
                    kind: "danger"
                    onClicked: { pg.removing = ""; AppsStore.request("remove_remote", { name: card.modelData.name }, (ok, d) => AppsStore.refreshAll()); }
                }
                AppsButton { visible: pg.removing === card.modelData.name; label: I18n.tr("Keep it"); onClicked: pg.removing = "" }
            }
            T {
                Layout.fillWidth: true
                visible: pg.removing === card.modelData.name
                text: I18n.tr("Apps you installed from it stay installed, but they get no updates until you add the source again.")
                color: Theme.amber
                font.pixelSize: 11
                wrapMode: Text.Wrap
            }
            Repeater {
                model: card.modelData.keys
                ColumnLayout {
                    id: key
                    required property var modelData
                    Layout.fillWidth: true
                    spacing: 2
                    T { text: I18n.tr("Signing key"); color: Theme.dim; font.pixelSize: 11 }
                    T { Layout.fillWidth: true; text: pg.spaced(key.modelData.fingerprint); font.pixelSize: 12; wrapMode: Text.WrapAnywhere }
                    T { Layout.fillWidth: true; text: key.modelData.uid + "  ·  " + pg.validity(key.modelData.valid_until); color: Theme.dim; font.pixelSize: 11; wrapMode: Text.Wrap }
                }
            }
            T {
                Layout.fillWidth: true
                visible: card.modelData.keys.length === 0
                text: I18n.tr("This source has no key: what it delivers is NOT checked.")
                color: Theme.red
                wrapMode: Text.Wrap
            }
        }
    }

    SetCard {
        title: I18n.tr("Add another source")
        hint: I18n.tr("A source is trusted by its signing key. Give the file of the source (.flatpakrepo) and the fingerprint of its key, and get that fingerprint from the source's own website, not from where you got the file. PrivOS adds the source only when both agree.")
        SetRow {
            title: I18n.tr("File of the source")
            GwField { id: fileField; Layout.preferredWidth: 300; placeholder: "/path/to/example.flatpakrepo"; focusColor: Theme.accent }
        }
        SetRow {
            title: I18n.tr("Fingerprint of its key")
            GwField { id: fprField; Layout.preferredWidth: 300; placeholder: "ABCD 1234 ... (40 digits)"; focusColor: Theme.accent }
        }
        SetRow {
            title: I18n.tr("Name")
            hint: I18n.tr("Letters, digits, dots and dashes.")
            GwField { id: nameField; Layout.preferredWidth: 300; placeholder: "example"; focusColor: Theme.accent }
        }
        SetRow {
            title: ""
            AppsButton {
                label: I18n.tr("Add source")
                kind: "primary"
                enabled: fileField.text.trim() !== "" && fprField.text.trim() !== "" && nameField.text.trim() !== ""
                onClicked: AppsStore.request("add_remote", { name: nameField.text.trim(), file: fileField.text.trim(), fingerprints: [fprField.text.trim()] }, (ok, d) => {
                    pg.addOk = ok;
                    pg.addMessage = ok ? I18n.tr("Added: %1").arg(d.url) : d;
                    if (ok) { fileField.text = ""; fprField.text = ""; nameField.text = ""; AppsStore.refreshAll(); }
                })
            }
        }
        T {
            Layout.fillWidth: true
            visible: pg.addMessage !== ""
            text: pg.addMessage
            color: pg.addOk ? Theme.green : Theme.red
            wrapMode: Text.Wrap
        }
    }

    SetCard {
        title: I18n.tr("What to keep in mind")
        T {
            Layout.fillWidth: true
            text: I18n.tr("Apps from a source are made by other people. PrivOS checks that they are what the source published, not that they are good or safe. Each app runs in a sandbox that limits what it can reach, but a sandbox is not a separate computer: read what an app may do before you install it.")
            color: Theme.sub
            wrapMode: Text.Wrap
        }
        T {
            Layout.fillWidth: true
            text: I18n.tr("On PrivOS the network traffic of these apps goes through Tor, like that of every other program. The tests found no way around it, but nobody can promise there is none.")
            color: Theme.sub
            wrapMode: Text.Wrap
        }
    }
}
