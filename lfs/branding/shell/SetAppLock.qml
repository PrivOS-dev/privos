import QtQuick
import QtQuick.Layouts

// App lock: the PIN, when it is asked again, and which apps (Settings > Privacy and security; the switches are in Settings > Apps)
SetCard {
    id: card
    title: I18n.tr("App lock")
    hint: I18n.tr("Apps you choose open only with a PIN, in case somebody sits down at your computer for a moment. It does not encrypt what the apps have stored: that is what the vault and the password of the disk are for.")

    property bool changing: false
    property string message: ""
    property bool bad: false

    Component.onCompleted: if (AppLock.wanted !== "" && !AppLock.hasPin) begin()
    Component.onDestruction: AppLock.wanted = ""
    function begin() { AppLock.trust(() => { first.text = ""; second.text = ""; card.message = ""; card.changing = true; first.input.forceActiveFocus(); }); }
    function save() {
        card.bad = true;
        if (!/^[0-9]{4,12}$/.test(first.text)) { card.message = I18n.tr("A PIN has 4 to 12 digits."); return; }
        if (first.text !== second.text) { card.message = I18n.tr("The two are not the same."); return; }
        AppLock.setPin(first.text, ok => {
            card.bad = !ok;
            card.message = ok ? I18n.tr("The PIN is set.") : I18n.tr("Something went wrong.");
            if (!ok) return;
            card.changing = false;
            if (AppLock.wanted !== "") {
                if (AppLock.ids.indexOf(AppLock.wanted) < 0) Prefs.set("lockedApps", [...AppLock.ids, AppLock.wanted]);
                AppLock.wanted = "";
                Session.settingsPage = "apps";
            }
        });
        first.text = "";
        second.text = "";
    }

    SetRow {
        title: "PIN"
        hint: AppLock.hasPin ? I18n.tr("Set. The password of this account works too.")
            : AppLock.wanted !== "" ? I18n.tr("Choose one, then %1 is locked.").replace("%1", AppLock.nameOf(AppLock.wanted)) : I18n.tr("None yet: the lock is off.")
        GwButton { visible: !card.changing; label: AppLock.hasPin ? I18n.tr("Change") : I18n.tr("Set a PIN"); tint: Theme.accent; onClicked: card.begin() }
        GwButton { visible: AppLock.hasPin && !card.changing; label: I18n.tr("Remove"); tint: Theme.amber; onClicked: AppLock.trust(() => { AppLock.removePin(); card.message = ""; }) }
    }
    RowLayout {
        visible: card.changing
        Layout.fillWidth: true
        spacing: 8
        GwField { id: first; Layout.fillWidth: true; secret: true; focusColor: Theme.accent; placeholder: I18n.tr("New PIN"); input.inputMethodHints: Qt.ImhDigitsOnly; onAccepted: second.input.forceActiveFocus(); onCancelled: card.changing = false }
        GwField { id: second; Layout.fillWidth: true; secret: true; focusColor: Theme.accent; placeholder: I18n.tr("The same again"); input.inputMethodHints: Qt.ImhDigitsOnly; onAccepted: card.save(); onCancelled: card.changing = false }
        GwButton { label: I18n.tr("Save"); tint: Theme.accent; onClicked: card.save() }
        GwButton { label: I18n.tr("Cancel"); tint: Theme.amber; onClicked: { card.changing = false; card.message = ""; } }
    }
    T { visible: card.message !== ""; text: card.message; color: card.bad ? Theme.red : Theme.green; font.pixelSize: 12 }

    SetRow {
        visible: AppLock.hasPin
        title: I18n.tr("Lock them again")
        hint: I18n.tr("Always when the screen locks and when the last window of the app is closed; and after this long without using it.")
        SetDropdown {
            options: [{ value: 0, label: I18n.tr("Only then") }, { value: 1, label: "1 " + I18n.tr("minute") }, { value: 5, label: "5 " + I18n.tr("minutes") },
                      { value: 15, label: "15 " + I18n.tr("minutes") }, { value: 60, label: "60 " + I18n.tr("minutes") }]
            current: Prefs.get("appLockAfter", 5)
            onPicked: value => AppLock.trust(() => Prefs.set("appLockAfter", value))
        }
    }
    SetRow {
        visible: AppLock.hasPin
        title: I18n.tr("Locked apps")
        hint: AppLock.ids.length > 0 ? AppLock.ids.map(id => AppLock.nameOf(id)).join(", ") : I18n.tr("None yet.")
        GwButton { label: I18n.tr("Choose"); tint: Theme.accent; onClicked: Session.settingsPage = "apps" }
    }
}
