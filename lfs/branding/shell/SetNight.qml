import QtQuick
import QtQuick.Layouts

// The night light on the page Displays
SetCard {
    id: card
    title: I18n.tr("Night light")
    hint: I18n.tr("Warmer colours in the evening are easier on the eyes. Screenshots keep their real colours.")

    readonly property var times: {
        const l = [];
        for (let m = 0; m < 1440; m += 30) l.push({ value: m, label: name(m) });
        return l;
    }
    function name(minute) {
        const d = new Date(2000, 0, 1, Math.floor(minute / 60), minute % 60);
        return Qt.locale().toString(d, Prefs.get("clock24", true) ? "HH:mm" : "h:mm AP");
    }

    SetRow {
        title: I18n.tr("Switch on")
        SetChoice {
            options: [{ value: "off", label: I18n.tr("Never") }, { value: "evening", label: I18n.tr("In the evening") }, { value: "always", label: I18n.tr("Always") }]
            current: NightLight.mode
            onPicked: value => Prefs.set("nightMode", value)
        }
    }
    SetRow {
        visible: NightLight.mode === "evening"
        title: I18n.tr("From")
        hint: I18n.tr("The colours change slowly, within half an hour.")
        SetDropdown { minWidth: 120; options: card.times; current: NightLight.from; placeholder: card.name(NightLight.from); onPicked: value => Prefs.set("nightFrom", value) }
    }
    SetRow {
        visible: NightLight.mode === "evening"
        title: I18n.tr("Until")
        SetDropdown { minWidth: 120; options: card.times; current: NightLight.to; placeholder: card.name(NightLight.to); onPicked: value => Prefs.set("nightTo", value) }
    }
    SetRow {
        visible: NightLight.mode !== "off"
        title: I18n.tr("Warmth")
        hint: I18n.tr("You see it while you move the slider.")
        SetSlider {
            from: 10; to: 100; step: 5; unit: "%"
            value: NightLight.warmth
            onMoved: v => NightLight.show(v)
            onReleased: v => { Prefs.set("nightWarmth", v); NightLight.shown(); }
        }
    }
}
