import QtQuick
import QtQuick.Layouts

// Downloads: what is being installed, updated or removed, one after the other. Closing the window does not stop them.
AppsPage {
    id: pg
    readonly property int finished: {
        let n = 0;
        for (let i = 0; i < AppsStore.jobs.count; ++i) {
            const s = AppsStore.jobs.get(i).jstate;
            if (s === "done" || s === "failed" || s === "cancelled") n++;
        }
        return n;
    }

    AppsHead { text: I18n.tr("Downloads") }
    AppsNote { visible: AppsStore.fault !== ""; text: AppsStore.fault; tint: Theme.red }
    AppsNote { visible: AppsStore.jobs.count === 0 && AppsStore.fault === ""; text: I18n.tr("Nothing is being downloaded.") }
    T {
        Layout.fillWidth: true
        visible: AppsStore.jobs.count > 0
        text: I18n.tr("One at a time. Closing this window does not stop them. Pause stops the download and Resume starts it again; flatpak keeps what it already has as far as it can.")
        color: Theme.dim
        font.pixelSize: 11
        wrapMode: Text.Wrap
    }
    Repeater {
        model: AppsStore.jobs
        AppsJobRow {}
    }
    RowLayout {
        visible: pg.finished > 0
        AppsButton {
            label: I18n.tr("Clear finished")
            onClicked: {
                for (let i = AppsStore.jobs.count - 1; i >= 0; --i) {
                    const j = AppsStore.jobs.get(i);
                    if (j.jstate === "done" || j.jstate === "failed" || j.jstate === "cancelled") AppsStore.control(j.jid, "remove");
                }
            }
        }
    }
}
