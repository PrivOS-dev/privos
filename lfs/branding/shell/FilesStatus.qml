import QtQuick
import QtQuick.Layouts

// The line under the list: how many items, what is chosen, a note about what just happened, and the progress of a copy
Rectangle {
    id: st
    required property FilesStore store
    color: Theme.bgAlt
    implicitHeight: 38

    readonly property var job: st.store.job
    readonly property real ratio: {
        const j = st.job;
        if (j === null) return 0;
        if (j.total_bytes > 0) return Math.min(1, j.bytes / j.total_bytes);
        if (j.total_files > 0) return Math.min(1, j.files / j.total_files);
        return 0;
    }
    readonly property string summary: {
        if (st.store.lockPage) return "";
        if (st.store.page !== "") {
            const n = Vault[st.store.page].length;
            return Vault.have[st.store.page] !== true ? "" : st.store.page === "logins" ? I18n.tr("Passwords: %1").arg(n) : st.store.page === "codes" ? I18n.tr("Codes: %1").arg(n) : I18n.tr("Notes: %1").arg(n);
        }
        const n = st.store.rows.length, sel = st.store.selectedRows;
        let parts = [st.store.results !== null ? I18n.tr("%1 found").arg(n) : n === 1 ? I18n.tr("1 item") : I18n.tr("%1 items").arg(n)];
        if (sel.length > 0) {
            let bytes = 0;
            for (const r of sel) if (r.kind === "file") bytes += r.size;
            parts.push(I18n.tr("%1 chosen").arg(sel.length) + (bytes > 0 ? " (" + FilesText.size(bytes) + ")" : ""));
        }
        if (st.store.truncated) parts.push(I18n.tr("Only the first 20000 are shown."));
        return parts.join("  ·  ");
    }

    Rectangle { anchors { left: parent.left; right: parent.right; top: parent.top } height: 1; color: Theme.line }

    RowLayout {
        anchors { fill: parent; leftMargin: 18; rightMargin: 14 }
        spacing: 12

        // a copy or a move that runs
        RowLayout {
            visible: st.job !== null
            Layout.fillWidth: true
            spacing: 12
            T {
                text: (st.job && st.job.move ? I18n.tr("Moving") : I18n.tr("Copying")) + (st.job && st.job.total_files > 0 ? "  " + st.job.files + " / " + st.job.total_files : "")
                color: Theme.text
            }
            Rectangle {
                Layout.preferredWidth: 240
                Layout.preferredHeight: 6
                radius: Theme.radius
                color: Qt.rgba(1, 1, 1, 0.14)
                Rectangle { width: parent.width * st.ratio; height: parent.height; radius: Theme.radius; color: Theme.accent; Behavior on width { NumberAnimation { duration: Theme.dur(120) } } }
            }
            T { Layout.fillWidth: true; text: st.job ? st.job.name : ""; color: Theme.dim; font.pixelSize: 11; elide: Text.ElideMiddle }
            AppsButton { label: I18n.tr("Cancel"); onClicked: st.store.cancelJob() }
        }

        // a note
        T {
            visible: st.job === null && st.store.notice !== ""
            Layout.fillWidth: true
            text: st.store.notice
            color: st.store.noticeTone === "bad" ? Theme.amber : st.store.noticeTone === "good" ? Theme.green : Theme.sub
            elide: Text.ElideRight
            maximumLineCount: 1
        }

        // the count
        T {
            visible: st.job === null && st.store.notice === "" && st.store.area === "vault" && !st.store.lockPage
            text: FilesText.iconLock
            color: Theme.green
        }
        T {
            visible: st.job === null && st.store.notice === ""
            Layout.fillWidth: true
            text: st.summary
            color: Theme.dim
            font.pixelSize: 12
            elide: Text.ElideRight
        }

        T {
            visible: st.job === null && st.store.clip.items.length > 0 && !st.store.lockPage
            text: (st.store.clip.move ? I18n.tr("%1 cut") : I18n.tr("%1 copied")).arg(st.store.clip.items.length)
            color: Theme.dim
            font.pixelSize: 12
        }
    }
}
