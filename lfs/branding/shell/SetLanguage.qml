import QtQuick
import QtQuick.Layouts
import Quickshell
import Quickshell.Io

// Language and time
ColumnLayout {
    id: page
    spacing: 14

    readonly property var locales: ({ en: "en_US.UTF-8", de: "de_DE.UTF-8" })
    property string message: ""

    // The shell starts again with the new language / time zone in its environment (it reads them at start). Open windows
    // of other programs keep what they have until they are started again.
    function restartShell(env) {
        Quickshell.execDetached({ command: ["sh", "-c", "sleep 0.6; exec privos-shell"], environment: env });
        Qt.quit();
    }

    // ------------------------------------------------------------------ language: `privos-lang` writes ~/.config/locale.conf
    property string wanted: ""
    Process {
        id: lang
        stderr: StdioCollector { id: langErr }
        onExited: code => {
            if (code === 0) page.restartShell({ LANG: page.locales[page.wanted] });
            else page.message = (langErr.text.trim() !== "" ? langErr.text.trim() : I18n.tr("failed"));
        }
    }
    function setLanguage(code) {
        if (code === I18n.lang) return;
        page.wanted = code;
        page.message = "";
        lang.command = ["privos-lang", code];
        lang.running = true;
    }

    SetCard {
        title: I18n.tr("Language")
        SetRow {
            title: I18n.tr("Language of the desktop")
            hint: I18n.tr("The shell restarts to change it. Programs that are already open keep their language until you start them again.")
            SetChoice {
                options: [{ value: "en", label: "English" }, { value: "de", label: "Deutsch" }]
                current: I18n.lang === "de" ? "de" : "en"
                onPicked: value => page.setLanguage(value)
            }
        }
        T { visible: page.message !== ""; Layout.fillWidth: true; text: page.message; color: Theme.red; wrapMode: Text.Wrap }
    }

    // ------------------------------------------------------------------ clock
    // Setting the time, and how the hardware clock is kept, is root's work: privos-clock (a root helper) does it.
    property bool helper: false             // the helper answers (the Private session cannot set the clock)
    property bool rtcLocal: false           // the hardware clock keeps local time (a computer that also runs Windows)
    property bool clockBusy: false
    property string clockMessage: ""
    property bool clockBad: false
    property var queue: []                  // requests that follow one another: [{ req, what }]

    function clockSend(list) { queue = list; clockNext(); }
    function clockNext() {
        if (queue.length === 0) { clockBusy = false; return; }
        clockBusy = true;
        clk.payload = JSON.stringify(queue[0].req);
        clk.running = true;
    }
    function clockAnswered(text) {
        let o = null;
        try { o = JSON.parse(text.trim()); } catch (e) { o = null; }
        const step = queue.length > 0 ? queue[0] : { what: "" };
        queue = queue.slice(1);
        if (o !== null && o.ok === true) {
            if (step.what === "status") { helper = true; rtcLocal = o.rtc === "local"; }
            else if (step.what === "rtc") rtcLocal = o.rtc === "local";
            if (queue.length === 0 && step.what !== "status") {
                clockBad = false;
                clockMessage = step.what === "set" ? I18n.tr("The clock is set.") : step.what === "rtc" ? I18n.tr("Saved.") : "";
            }
            clockNext();
        } else {
            queue = [];
            clockBusy = false;
            if (step.what === "status") { helper = false; return; }
            clockBad = true;
            const code = o !== null ? (o.error ?? "error") : "no-service";
            clockMessage = code === "bad-time" ? I18n.tr("That date and time cannot be set.")
                : code === "bad-zone" ? I18n.tr("That time zone does not exist.")
                : code === "no-service" || code === "denied" ? I18n.tr("The clock can only be set in the normal session.")
                : o !== null && o.message ? o.message : I18n.tr("Something went wrong.");
        }
    }
    Process {
        id: clk
        property string payload: ""
        command: ["privos-clock", "raw"]
        stdinEnabled: true
        onStarted: { write(payload + "\n"); payload = ""; }
        stdout: StdioCollector { onStreamFinished: page.clockAnswered(text) }
    }
    Component.onCompleted: {
        clockSend([{ req: { op: "status" }, what: "status" }]);
        dateField.text = Qt.formatDate(new Date(), "yyyy-MM-dd");
        timeField.text = Qt.formatTime(new Date(), "HH:mm");
    }

    function setClock() {
        const d = /^(\d{4})-(\d{2})-(\d{2})$/.exec(dateField.text.trim());
        const t = /^(\d{1,2}):(\d{2})$/.exec(timeField.text.trim());
        const when = d && t ? new Date(parseInt(d[1]), parseInt(d[2]) - 1, parseInt(d[3]), parseInt(t[1]), parseInt(t[2]), 0) : null;
        // (a date like 2026-02-31 would roll over into March: that is not what was typed)
        if (!when || when.getFullYear() !== parseInt(d[1]) || when.getMonth() !== parseInt(d[2]) - 1 || when.getDate() !== parseInt(d[3])
                || when.getHours() !== parseInt(t[1]) || when.getMinutes() !== parseInt(t[2])) {
            clockBad = true;
            clockMessage = I18n.tr("That date or time is not valid. Use 2026-12-24 and 14:05.");
            return;
        }
        clockMessage = "";
        clockSend([{ req: { op: "set", epoch: Math.floor(when.getTime() / 1000) }, what: "set" }]);
    }
    function setRtcLocal(on) {
        clockMessage = "";
        if (on && zone === "UTC") {
            clockBad = true;
            clockMessage = I18n.tr("Choose your time zone below first.");
            return;
        }
        // the hardware clock in local time only works when the system knows the zone: it is set for the whole machine then, and goes
        // back to UTC with the hardware clock
        clockSend([{ req: { op: "zone", name: on ? zone : "UTC" }, what: "zone" }, { req: { op: "rtc", mode: on ? "local" : "utc" }, what: "rtc" }]);
    }

    SystemClock { id: now; precision: SystemClock.Seconds }

    SetCard {
        title: I18n.tr("Clock")
        SetRow {
            title: I18n.tr("Now")
            T { text: Qt.formatDateTime(now.date, "yyyy-MM-dd HH:mm:ss") + "  " + page.zone; color: Theme.soft }
        }
        SetRow {
            title: I18n.tr("24-hour clock")
            SetSwitch { checked: Prefs.get("clock24", true); onToggled: value => Prefs.set("clock24", value) }
        }
        SetRow {
            visible: page.helper
            title: I18n.tr("Set date and time")
            hint: I18n.tr("In the time zone below. Tor needs a clock that is right to within a few hours. The automatic clock sets it for you; use this when that is off or cannot reach Tor.")
            GwField { id: dateField; Layout.preferredWidth: 130; focusColor: Theme.accent; placeholder: "2026-12-24" }
            GwField { id: timeField; Layout.preferredWidth: 80; focusColor: Theme.accent; placeholder: "14:05"; onAccepted: page.setClock() }
            GwButton { label: I18n.tr("Set"); tint: Theme.accent; opacity: page.clockBusy ? 0.4 : 1; onClicked: if (!page.clockBusy) page.setClock() }
        }
        SetRow {
            visible: page.helper
            title: I18n.tr("Hardware clock in local time")
            hint: I18n.tr("Switch this on when Windows is installed on the same computer: it keeps local time in the hardware clock, Linux keeps UTC. Without it one of them shows the wrong time after the other has run. It also makes the time zone below the one of the whole machine.")
            SetSwitch { checked: page.rtcLocal; enabled: !page.clockBusy; onToggled: value => page.setRtcLocal(value) }
        }
        T {
            visible: !page.helper
            Layout.fillWidth: true
            wrapMode: Text.Wrap
            color: Theme.sub
            text: I18n.tr("The clock can only be set in the normal session.")
        }
        T {
            visible: page.clockMessage !== ""
            Layout.fillWidth: true
            wrapMode: Text.Wrap
            color: page.clockBad ? Theme.red : Theme.green
            text: page.clockMessage
        }
    }

    ClockSync { }

    // ------------------------------------------------------------------ time zone
    // The machine itself stays on UTC (so its logs and files say nothing about where you are). A time zone chosen here is
    // only given to the desktop and the programs you start from it.
    property var zones: ["UTC"]
    property string filter: ""
    readonly property string zone: Prefs.get("timezone", "UTC")

    FileView {
        path: "/usr/share/zoneinfo/zone1970.tab"
        blockLoading: true
        printErrors: false
        onLoaded: {
            const out = ["UTC"];
            for (const line of text().split("\n")) {
                if (line === "" || line[0] === "#") continue;
                const f = line.split("\t");
                if (f.length >= 3 && /^[A-Za-z_]+\/[A-Za-z0-9_+\-\/]+$/.test(f[2])) out.push(f[2]);
            }
            page.zones = ["UTC"].concat(out.filter(z => z !== "UTC").sort());
        }
    }
    FileView { id: tzFile; path: Prefs.dir + "/timezone"; printErrors: false }
    Process { id: mk; command: ["mkdir", "-p", Prefs.dir]; onExited: { tzFile.setText(page.chosen + "\n"); page.restartShell({ TZ: page.chosen }); } }
    property string chosen: ""
    function setZone(z) {
        if (page.zones.indexOf(z) < 0 || z === page.zone) return;
        page.chosen = z;
        Prefs.set("timezone", z);
        mk.running = true;
    }

    SetCard {
        title: I18n.tr("Time zone")
        hint: I18n.tr("Only what you see and what the programs you start know. The machine itself stays on UTC: a different zone can tell a website or a server where you are.")
        SetRow {
            title: I18n.tr("Search")
            GwField {
                Layout.preferredWidth: 240
                placeholder: "Europe/Berlin"
                focusColor: Theme.accent
                onTextChanged: page.filter = text.toLowerCase()
            }
        }
        SetRow {
            title: I18n.tr("Time zone")
            SetDropdown {
                options: page.zones.filter(z => page.filter === "" || z.toLowerCase().indexOf(page.filter) >= 0).slice(0, 600).map(z => ({ value: z, label: z.replace(/_/g, " ") }))
                current: page.zone
                rows: 8
                minWidth: 240
                onPicked: value => page.setZone(value)
            }
        }
    }
}
