import QtQuick
import QtQuick.Layouts

// The graphics card on the page Displays: who draws, and why (Graphics.qml)
SetCard {
    id: card
    title: I18n.tr("Graphics")
    hint: I18n.tr("At every start PrivOS lets the graphics card draw a test picture and checks it. When the card or its driver fails, the processor draws: slower, but it always works.")

    Repeater {
        model: Graphics.cards
        SetRow {
            required property var modelData
            title: modelData.name
            hint: modelData.driver ? I18n.tr("Driver: %1").arg(modelData.driver) : I18n.tr("No driver")
        }
    }
    SetRow {
        title: I18n.tr("Drawn by")
        hint: Graphics.byCard ? "" : Graphics.reason(Graphics.info.draw === "card" ? "" : Graphics.info.why ?? "")
        T { text: Graphics.byCard ? I18n.tr("the graphics card") : I18n.tr("the processor"); color: Theme.sub }
    }
    SetRow {
        visible: Graphics.capable && !Graphics.safe && !Role.priv
        title: I18n.tr("Let the graphics card draw")
        hint: Graphics.wanted === (Graphics.info.draw === "card") && Graphics.wanted !== Graphics.byCard ? I18n.tr("Counts from the next login on.") : ""
        SetSwitch { checked: Graphics.wanted; enabled: !Graphics.busy; onToggled: value => Graphics.want(value ? "auto" : "cpu") }
    }
    SetRow {
        visible: !Role.priv && (Graphics.safe || (Graphics.failed && Graphics.wanted))
        title: Graphics.safe ? I18n.tr("Use the driver of the card again") : I18n.tr("Try the card again")
        hint: Graphics.safe && !Graphics.info.safe ? I18n.tr("The next start uses it.")
              : Graphics.safe ? I18n.tr("From the next start on. If there is no picture then, PrivOS goes back to safe graphics by itself.")
              : I18n.tr("The card gets the test at once. If it passes, it draws from the next login on.")
        GwButton {
            visible: !Graphics.safe || Graphics.info.safe === true
            label: Graphics.busy ? I18n.tr("Trying ...") : I18n.tr("Try")
            tint: Theme.accent
            onClicked: Graphics.want("auto")
        }
    }
}
