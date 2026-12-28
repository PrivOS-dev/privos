import QtQuick
import QtQuick.Layouts
import "vault.js" as V

// The page "Notes" of the vault: Markdown files of the folder Notes. The list on the left; on the right the text to read (links between notes and boxes can be
// clicked) or to write. What is written is saved by itself.
Item {
    id: pg
    required property FilesStore store
    readonly property var rows: Vault.notes
    property string path: ""                   // the note that is open
    readonly property string name: path === "" ? "" : path.substring(path.lastIndexOf("/") + 1).replace(/\.md$/i, "")
    property string body: ""                   // what is saved
    property bool writing: false
    property bool dirty: false
    readonly property bool typing: (writing && edit.activeFocus) || fresh.visible || title.visible || gone.visible
    signal rest()

    Component.onDestruction: save()
    Connections { target: pg.store; function onLeaving() { pg.save(); } }
    Timer { id: soon; interval: 800; onTriggered: pg.save() }

    function save() {
        soon.stop();
        if (!dirty || path === "") return;
        dirty = false;
        const p = path, text = edit.text;
        body = text;
        store.request("note_save", { path: p, text: text }, (ok, d) => {
            if (!ok && d.code !== "exited") { pg.store.notify(FilesText.error(d), "bad"); if (pg.path === p) pg.dirty = true; }
            else if (ok) Vault.read("notes", true);
        });
    }
    function show(p, write) {
        if (p === path) { if (write) begin(); return; }
        save();
        store.request("note", { path: p }, (ok, d) => {
            if (!ok) { pg.store.notify(FilesText.error(d), "bad"); return; }
            pg.path = p;
            pg.body = d.text;
            pg.writing = false;
            edit.text = d.text;
            pg.dirty = false;
            soon.stop();
            if (write) pg.begin(); else pg.rest();
        });
    }
    function begin() { writing = true; edit.forceActiveFocus(); }
    function read() { save(); writing = false; rest(); }
    function make(name) {
        store.request("note_new", { name: name }, (ok, d) => { if (!ok) { fresh.error = FilesText.error(d); if (!fresh.visible) pg.store.notify(FilesText.error(d), "bad"); return; } fresh.close(); Vault.read("notes"); pg.show(d.path, true); });
    }
    function today() { const n = V.daily(new Date()), t = V.target(Vault.notes, n); if (t !== null) show(t.path, true); else make(n); }
    // a link in the note that is read
    function follow(link) {
        if (link.indexOf("box:") === 0) { edit.text = V.toggle(body, parseInt(link.substring(4))); dirty = true; save(); }
        else if (link.indexOf("note:") === 0) { const n = decodeURIComponent(link.substring(5)), t = V.target(Vault.notes, n); if (t !== null) show(t.path); else make(n); }
        else Vault.browse(link);
    }
    function press(event) {
        const i = rows.findIndex(r => r.path === path);
        if (event.key === Qt.Key_Down && rows.length > 0) show(rows[Math.min(rows.length - 1, i + 1)].path);
        else if (event.key === Qt.Key_Up && rows.length > 0) show(rows[Math.max(0, i - 1)].path);
        else if (event.key === Qt.Key_N && event.modifiers === Qt.ControlModifier) fresh.ask();
        else if ((event.key === Qt.Key_Return || event.key === Qt.Key_Enter) && path !== "") begin();
        else if (event.key === Qt.Key_F2 && path !== "") title.ask();
        else if (event.key === Qt.Key_Delete && path !== "") gone.open();
        else return false;
        return true;
    }

    RowLayout {
        id: tools
        anchors { left: parent.left; right: parent.right; top: parent.top; leftMargin: 12; rightMargin: 14 }
        height: 39
        spacing: 2
        FilesButton { icon: Theme.glyph(0xF0415); label: I18n.tr("New note"); onClicked: fresh.ask() }
        FilesButton { icon: Theme.glyph(0xF00F6); label: I18n.tr("Today"); onClicked: pg.today() }
        Item { Layout.fillWidth: true }
        FilesButton { visible: pg.path !== ""; icon: FilesText.iconEye; label: I18n.tr("Read"); on: !pg.writing; onClicked: pg.read() }
        FilesButton { visible: pg.path !== ""; icon: FilesText.iconRename; label: I18n.tr("Write"); on: pg.writing; onClicked: pg.begin() }
        FilesButton { visible: pg.path !== ""; icon: FilesText.iconDelete; kind: "danger"; onClicked: gone.open() }
    }
    Rectangle { anchors { left: parent.left; right: parent.right; top: tools.bottom; leftMargin: 14; rightMargin: 14 } height: 1; color: Theme.line }

    ColumnLayout {
        visible: Vault.notes.length === 0 && pg.path === "" && pg.store.query === "" && (Vault.have.notes === true || Vault.bad !== "")
        anchors { horizontalCenter: parent.horizontalCenter; verticalCenter: parent.verticalCenter; verticalCenterOffset: -10 }
        width: Math.min(parent.width - 60, 420)
        spacing: 14
        T { Layout.alignment: Qt.AlignHCenter; text: FilesText.iconText; font.pixelSize: 34; color: Theme.sub }
        T {
            Layout.fillWidth: true
            horizontalAlignment: Text.AlignHCenter
            wrapMode: Text.Wrap
            color: Vault.bad !== "" ? Theme.red : Theme.sub
            text: Vault.bad !== "" ? Vault.bad : I18n.tr("There are no notes yet. They are ordinary Markdown files in the folder “Notes” of the vault. [[Name]] makes a link to another note, “- [ ]” a box to tick.")
        }
        AppsButton { visible: Vault.bad === ""; Layout.alignment: Qt.AlignHCenter; label: I18n.tr("New note"); kind: "primary"; onClicked: fresh.ask() }
    }

    ListView {
        id: list
        visible: Vault.notes.length > 0 || pg.store.query !== "" || pg.path !== ""
        anchors { left: parent.left; top: tools.bottom; bottom: parent.bottom; margins: 6; topMargin: 7 }
        width: Math.max(190, Math.min(300, pg.width * 0.34))
        clip: true
        model: pg.rows
        spacing: 1
        boundsBehavior: Flickable.StopAtBounds
        onContentYChanged: pg.store.touch()
        delegate: Rectangle {
            id: line
            required property var modelData
            width: ListView.view.width
            height: 48
            color: modelData.path === pg.path ? Theme.tint(0.26) : hit.containsMouse ? Theme.line : "transparent"
            ColumnLayout {
                anchors { fill: parent; leftMargin: 10; rightMargin: 10; topMargin: 6; bottomMargin: 6 }
                spacing: 0
                RowLayout {
                    Layout.fillWidth: true
                    spacing: 8
                    T { Layout.fillWidth: true; text: line.modelData.name; elide: Text.ElideRight }
                    T { text: FilesText.date(line.modelData.time); color: Theme.dim; font.pixelSize: 10 }
                }
                T { Layout.fillWidth: true; text: (line.modelData.folder !== "" ? line.modelData.folder + "  ·  " : "") + line.modelData.head; color: Theme.dim; font.pixelSize: 11; elide: Text.ElideRight }
            }
            MouseArea { id: hit; anchors.fill: parent; hoverEnabled: true; onClicked: pg.show(line.modelData.path) }
        }
        T { visible: pg.rows.length === 0; anchors.centerIn: parent; text: I18n.tr("Nothing found."); color: Theme.dim }
    }

    Rectangle {
        id: sheetOfPaper
        visible: list.visible
        anchors { left: list.right; right: parent.right; top: tools.bottom; topMargin: 1; bottom: parent.bottom; leftMargin: 6 }
        color: Theme.bgAlt
        Rectangle { anchors { left: parent.left; top: parent.top; bottom: parent.bottom } width: 1; color: Theme.line }
        T { visible: pg.path === "" || (!pg.writing && pg.body.trim() === ""); anchors.centerIn: parent; text: pg.path === "" ? I18n.tr("Choose a note.") : I18n.tr("This note is empty. A double click begins to write."); color: Theme.dim }

        T {
            id: head
            visible: pg.path !== ""
            anchors { left: parent.left; right: parent.right; top: parent.top; margins: 18; topMargin: 14 }
            text: pg.name
            font { pixelSize: 17; weight: Font.DemiBold }
            elide: Text.ElideRight
            color: over.containsMouse ? Theme.accent : Theme.text
            MouseArea { id: over; anchors.fill: parent; hoverEnabled: true; cursorShape: Qt.PointingHandCursor; onClicked: title.ask() }
        }

        Flickable {
            id: fl
            visible: pg.path !== ""
            anchors { left: parent.left; right: parent.right; top: head.bottom; bottom: parent.bottom; leftMargin: 18; rightMargin: 14; topMargin: 10 }
            contentWidth: width
            contentHeight: (pg.writing ? edit.implicitHeight : seen.implicitHeight) + 24
            clip: true
            boundsBehavior: Flickable.StopAtBounds
            onContentYChanged: pg.store.touch()
            // the line that is written stays in view
            function follow(r) { if (contentY >= r.y) contentY = r.y; else if (contentY + height <= r.y + r.height + 8) contentY = r.y + r.height + 8 - height; }

            // reading (a click on an empty part begins to write)
            MouseArea { width: fl.width; height: Math.max(fl.height, fl.contentHeight); visible: !pg.writing; onDoubleClicked: pg.begin() }
            Text {
                id: seen
                visible: !pg.writing
                width: fl.width - 6
                textFormat: Text.RichText
                color: Theme.text
                function draw() {
                    if (pg.writing || pg.path === "") { text = ""; return; }
                    paper.textFormat = TextEdit.MarkdownText;
                    paper.text = V.reading(pg.body);
                    paper.textFormat = TextEdit.RichText;            // (from here on `text` is the note as HTML)
                    text = V.dress(paper.text, { link: Theme.plain ? "#ffffff" : Theme.soft, box: Theme.text, code: "#1d1d21", line: "#4a4a52", quiet: Theme.sub, paper: String(Theme.bgAlt) });
                    paper.text = "";
                }
                Component.onCompleted: draw()
                Connections { target: pg; function onBodyChanged() { seen.draw(); } function onPathChanged() { seen.draw(); } function onWritingChanged() { seen.draw(); } }
                TextEdit { id: paper; visible: false }              // (its own font: the room between paragraphs depends on the size in points)
                font { family: Theme.font; pixelSize: Theme.fontSize }
                wrapMode: Text.Wrap
                onLinkActivated: link => pg.follow(link)
                HoverHandler { cursorShape: seen.hoveredLink !== "" ? Qt.PointingHandCursor : Qt.ArrowCursor }
            }
            TextEdit {
                id: edit
                visible: pg.writing
                width: fl.width - 6
                height: Math.max(implicitHeight, fl.height - 24)
                textFormat: TextEdit.PlainText
                color: Theme.text
                font { family: Theme.font; pixelSize: Theme.fontSize }
                selectionColor: Theme.accent
                selectedTextColor: Theme.bg
                selectByMouse: true
                wrapMode: TextEdit.Wrap
                tabStopDistance: 32
                onTextChanged: if (pg.writing && activeFocus) { pg.dirty = true; soon.restart(); pg.store.touch(); }
                onCursorRectangleChanged: if (pg.writing) fl.follow(cursorRectangle)
                Keys.onEscapePressed: pg.read()
                Keys.onPressed: event => {
                    if (event.key === Qt.Key_S && event.modifiers === Qt.ControlModifier) { event.accepted = true; pg.save(); }
                    else if ((event.key === Qt.Key_Return || event.key === Qt.Key_Enter) && event.modifiers === Qt.NoModifier && selectedText === "") {
                        // the next line of a list goes on with its sign; an empty one ends the list
                        const start = text.lastIndexOf("\n", cursorPosition - 1) + 1, m = /^(\s*[-*+] (?:\[[ xX]\] )?)(.*)$/.exec(text.substring(start, cursorPosition));
                        if (m === null) return;
                        event.accepted = true;
                        if (m[2] === "") remove(start, cursorPosition); else insert(cursorPosition, "\n" + m[1].replace(/\[[xX]\]/, "[ ]"));
                    }
                }
            }
        }
        T { visible: pg.writing && pg.dirty; anchors { right: parent.right; top: parent.top; margins: 18 } text: "•"; color: Theme.dim }
    }

    Sheet {
        id: fresh
        function ask() { newName.text = ""; open(); newName.input.forceActiveFocus(); }
        anchors.fill: parent
        title: I18n.tr("New note")
        ok: I18n.tr("Create")
        onAccepted: pg.make(newName.text)
        onClosed: if (!pg.writing) pg.rest()
        GwField { id: newName; Layout.fillWidth: true; focusColor: Theme.accent; placeholder: I18n.tr("Name (Folder/Name puts it into a folder)"); onAccepted: fresh.accepted(); onCancelled: fresh.close() }
    }
    Sheet {
        id: title
        readonly property string old: pg.path.replace(/^\/Notes\//, "").replace(/\.md$/i, "")
        function ask() { pg.save(); otherName.text = old; open(); otherName.input.forceActiveFocus(); otherName.input.selectAll(); }
        anchors.fill: parent
        title: I18n.tr("Rename")
        text: I18n.tr("Links to this note in the others follow.")
        ok: I18n.tr("Rename")
        onAccepted: pg.store.request("note_rename", { path: pg.path, name: otherName.text }, (ok, d) => { if (!ok) { error = FilesText.error(d); return; } pg.path = d.path; Vault.read("notes"); close(); })
        onClosed: if (!pg.writing) pg.rest(); else edit.forceActiveFocus()
        GwField { id: otherName; Layout.fillWidth: true; focusColor: Theme.accent; onAccepted: title.accepted(); onCancelled: title.close() }
    }
    Sheet {
        id: gone
        anchors.fill: parent
        title: I18n.tr("Delete “%1”?").arg(pg.name)
        text: I18n.tr("This cannot be undone. There is no trash: the items are gone.")
        ok: I18n.tr("Delete")
        danger: true
        onAccepted: {
            const p = pg.path;
            soon.stop();
            pg.dirty = false; pg.writing = false; pg.path = ""; pg.body = ""; edit.text = "";
            close();
            pg.store.request("note_delete", { path: p }, (ok, d) => { if (!ok) pg.store.notify(FilesText.error(d), "bad"); Vault.read("notes"); });
        }
        onClosed: pg.rest()
    }
}
