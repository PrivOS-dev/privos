#!/usr/bin/env python3
"""The pure functions of the shell (branding/shell/*.js), on the host, without a VM and without a window. Where the screens stand has a test of its own
(placestest.py).

    python3 -I tools/logictest.py [night ...]      exit code 1 when a check failed; needs qml6 (or qml) of Qt 6, which only runs the JavaScript here"""
import os
import re
import shutil
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
SHELL = os.path.join(HERE, '..', 'branding', 'shell')

HEAD = r"""
let failed = 0, count = 0;
function check(what, ok, extra) {
    count += 1;
    if (!ok) { failed += 1; console.log("FAILED " + what + "  " + JSON.stringify(extra)); }
}
function same(what, got, want) { check(what, JSON.stringify(got) === JSON.stringify(want), { got: got, want: want }); }
"""
# name -> (the file it tests, imported as M; the test)
TESTS = {}
TESTS['applock'] = ('applock.js', r"""
same("names of apps", ["zen", "com.discordapp.Discord", "a b", "x\"y", "", null, "../x", "-x", "a".repeat(101)].map(M.clean), ["zen", "com.discordapp.Discord", "", "", "", "", "", "", ""]);
same("wrong tries", [0, 4, 5, 6, 7, 11, 12, 100].map(M.pause), [0, 0, 30, 60, 120, 1920, 3600, 3600]);
same("the clock", [0, 5, 59.2, 60, 95, 3600].map(M.clock), ["0:00", "0:05", "1:00", "1:00", "1:35", "60:00"]);
same("classes", [M.classes("zen", "zen"), M.classes("com.discordapp.Discord", "discord"), M.classes("org.gnome.Papers", ""), M.classes("kitty", 'a"b')],
     [["zen"], ["com.discordapp.discord", "discord"], ["org.gnome.papers", "papers"], ["kitty"]]);
same("the command", M.command(["zen", "bad id", "com.x.Chat"], { zen: 5 }, id => id === "zen" ? "zen" : "chat"),
     'privos_applock.set({["zen"]=false,["com.x.Chat"]=true}, {["zen"]="zen",["com.x.chat"]="com.x.Chat",["chat"]="com.x.Chat"})');
same("nothing can get out of the quotes", M.command(['zen"]=1}) os.exit()--', "a\nb"], {}, () => '"]=1'), "privos_applock.set({}, {})");
same("windows", [M.counts("windows"), M.counts("windows zen=2 org.x.Y=1 a=b=3 =4 z=0")], [{}, { zen: 2, "org.x.Y": 1, "a=b": 3 }]);
const min = 60000;
same("not used for five minutes", M.due({ zen: 0, chat: 4 * min }, "", { zen: 1, chat: 1 }, {}, 5, 5 * min), ["zen"]);
same("the one in use stays open", M.due({ zen: 0, chat: 0 }, "zen", { zen: 1, chat: 1 }, {}, 5, 60 * min), ["chat"]);
same("only with the screen", M.due({ zen: 0 }, "", { zen: 1 }, {}, 0, 600 * min), []);
same("closed for half a minute", [29999, 30000].map(t => M.due({ zen: 0 }, "zen", {}, { zen: 0 }, 5, t)), [[], ["zen"]]);
same("closed, but there is a window again", M.due({ zen: 0 }, "zen", { zen: 1 }, { zen: 0 }, 5, 40000), []);
same("an app that is still starting is not closed", M.empties({ zen: 0 }, {}, {}, {}, 9), {});
same("the last window is gone", M.empties({ zen: 0 }, { zen: 1 }, {}, {}, 9), { zen: 9 });
same("and stays gone", M.empties({ zen: 0 }, {}, {}, { zen: 9 }, 20), { zen: 9 });
same("a new window", M.empties({ zen: 0 }, {}, { zen: 1 }, { zen: 9 }, 20), {});
""")
TESTS['vault'] = ('vault.js', r"""
same("the website of an address", ["https://www.example.org:8443/login?x#y", "example.org", "http://me:pw@example.net/", "EXAMPLE.org/x", "localhost:80", "", null, "not a site", "a b.org", "192.168.0.1"].map(M.host),
     ["example.org", "example.org", "example.net", "example.org", "", "", "", "", "", "192.168.0.1"]);
same("only a website is opened", ["https://a.b/c", "a.b/c", "HTTP://a.b", "file:///etc/passwd", "javascript:alert(1)", "data:text/html,x", "x", "https://", " https://a.b ", "a.b:8080/x", "mailto:a@b.c"].map(M.web),
     ["https://a.b/c", "https://a.b/c", "HTTP://a.b", "", "", "", "", "", "https://a.b", "https://a.b:8080/x", ""]);
same("the name in the middle", ["accounts.google.com", "google.co.uk", "accounts.google.co.uk", "x.org", "org", ""].map(M.site), ["google", "google", "google", "x", "", ""]);
same("whole words only", [["Sign in to GitHub · GitHub", "GitHub"], ["GitHubber", "github"], ["my-bank.org login", "bank"], ["Umbank", "bank"], ["BANK", "bank"], ["a", "a"], ["Übank", "bank"], ["bank2", "bank"], ["", "x y"]].map(x => M.says(x[0], x[1])),
     [true, false, true, false, true, false, false, false, false]);
const L = (id, title, user, url, more) => Object.assign({ id: id, title: title, user: user, url: url, has: true, code: false }, more);
const logins = [L("1", "GitHub", "me", "https://github.com/login"), L("2", "Bank", "me", "https://www.my-savings.example"), L("3", "Mail", "me@example.org", "mail.x.org"), L("4", "Mail", "other@example.org", "mail.x.org"), L("5", "Chat", "me", "https://discord.com")];
const zen = t => ({ class: "zen", title: t });
same("the search", [["mail other", 1], ["", 5], ["me", 4], ["GIT hub", 1], ["zzz", 0]].map(x => M.find(logins, x[0], ["title", "user", "url"]).length === x[1]), [true, true, true, true, true]);
const order = (w, q, used, recent) => M.rank(logins, w, q || "", used || {}, recent || []).filter(l => l.best > 0).map(l => l.id);
same("what fits: the title, the address, the site in the title", [order(zen("Sign in to GitHub - Zen Browser")), order(zen("Welcome - my-savings.example - Zen Browser")), order(zen("Log in | Discord")), order(zen("News of today"))], [["1"], ["2"], ["5"], []]);
same("... nothing fits a terminal by its name", [order({ class: "kitty", title: "~" }), order({ class: "kitty", title: "ssh github.com" }), order(null)], [[], ["1"], []]);
same("... an app by its class", [order({ class: "com.discordapp.Discord", title: "#general" }), order({ class: "Mail", title: "" })], [["5"], ["3", "4"]]);
same("what was typed here before comes first, then what was typed last", [order(zen("Mail"), "", { "zen\nMail": "4" }), M.rank(logins, zen("x"), "", {}, ["5", "2"]).map(l => l.id)], [["4", "3"], ["5", "2", "1", "3", "4"]]);
same("a browser is remembered with its page, a program alone", [M.key(zen("A")), M.key({ class: "foot", title: "A" }), M.key(null)], ["zen\nA", "foot", ""]);
same("browsers and terminals", [zen(""), { class: "org.mozilla.firefox", title: "" }, { class: "Tor Browser", title: "" }, { class: "zenity", title: "" }].map(M.isBrowser).concat([{ class: "foot", title: "" }, { class: "Kitty", title: "" }, null].map(M.isTerminal)), [true, true, true, false, true, true, false]);
same("what can be typed", [M.kinds(L("1", "a", "u", "", { code: true })), M.kinds(L("1", "a", "", "")), M.kinds(L("1", "a", "u", "", { has: false })), M.kinds(null)], [["both", "user", "password", "code"], ["password"], ["user"], []]);
same("a code in two halves", ["123456", "1234567", "12345678"].map(M.spaced), ["123 456", "123 4567", "1234 5678"]);
const J = "\u2060";
same("links between notes", [M.reading("see [[Plan]]"), M.reading("[[Work/Plan|the *plan*]]"), M.reading("[[A (b)#part]]"), M.reading("`[[x]]` [[y]]"), M.reading("```\n[[x]]\n- [ ] a\n```\n[[y]]")],
     ["see [Plan](note:Plan)", "[the \\*plan\\*](note:Work%2FPlan)", "[A (b)](note:A%20%28b%29)", "`[[x]]` [y](note:y)", "```\n[[x]]\n- [ ] a\n```\n[y](note:y)"]);
same("boxes", M.reading("- [ ] milk\n  * [x] eggs\n1. [X] tea\n- [y] no\ntext [ ] no"), "- [\u2610](box:0) milk\n  * [\u2611](box:1) eggs\n1. [\u2611](box:2) tea\n- [y] no\ntext [ ] no");
same("a box changes", [M.toggle("- [ ] a\n- [x] b", 0), M.toggle("- [ ] a\n- [x] b", 1), M.toggle("- [ ] a", 7), M.toggle("```\n- [ ] a\n```\n- [ ] b", 0)], ["- [x] a\n- [x] b", "- [ ] a\n- [ ] b", "- [ ] a", "```\n- [ ] a\n```\n- [x] b"]);
same("no HTML and no picture from outside", [M.reading("<img src='http://x/y'>"), M.reading("![a](http://x/y)"), M.reading("a < b, a<b"), M.reading("[![a](http://x)](http://y)")], ["<" + J + "img src='http://x/y'>", "!" + J + "[a](http://x/y)", "a < b, a<" + J + "b", "[!" + J + "[a](http://x)](http://y)"]);
const N = (folder, name) => ({ path: "/Notes/" + folder + "/" + name + ".md", folder: folder, name: name }), notes = [N("Work", "Plan"), N("", "plan"), N("Home", "Kim")];
same("the note that a link means", ["Plan", "work/plan", "KIM", "Elsewhere/Kim", "nobody"].map(n => M.target(notes, n)?.path ?? null), ["/Notes//plan.md", "/Notes/Work/Plan.md", "/Notes/Home/Kim.md", "/Notes/Home/Kim.md", null]);
same("the note of a day", M.daily(new Date(2026, 0, 5)), "Daily/2026-01-05");
const C = { link: "#111111", box: "#222222", code: "#333333", line: "#444444", quiet: "#555555", paper: "#666666" };
const dressed = M.dress('<body style="font-family:x;"><li style="a"><a href="box:1"><span style=" text-decoration: underline; color:#0000ff;">o</span></a><a href="http://x"><span style=" font-weight:700; text-decoration: underline; color:#0000ff;">l</span></a><img src="http://x/y.png" /></li>', C);
same("the colours of the reading view", dressed, '<body><li style="a"><span style=" color:#666666;">' + J + '</span><a href="box:1"><span style=" text-decoration: none; color:#222222;">o</span></a><a href="http://x"><span style=" font-weight:700; text-decoration: underline; color:#111111;">l</span></a></li>');
""")
TESTS['night'] = ('night.js', r"""
const h = (a, b) => a * 60 + (b || 0);
same("off is neutral", [0, 600, 1300].map(m => M.at("off", h(20), h(7), 60, m)), [6500, 6500, 6500]);
same("always is warm", [0, 600, 1300].map(m => M.at("always", h(20), h(7), 60, m)), [3800, 3800, 3800]);
same("warmth in kelvin", [0, 10, 50, 100, 500].map(M.kelvinOf), [6050, 6050, 4250, 2000, 2000]);
const eve = m => M.at("evening", h(20), h(7), 60, m);
same("by day and just outside", [h(12), h(19, 59), h(7), h(7, 1)].map(eve), [6500, 6500, 6500, 6500]);
same("in the night", [h(20, 30), h(23, 59), 0, h(3), h(6, 30)].map(eve), [3800, 3800, 3800, 3800, 3800]);
let last = 6500, steps = 0;
for (let m = h(20); m <= h(20, 30); ++m) { const k = eve(m); check("evening: only warmer, in small steps", k <= last && last - k <= 91, [m, k, last]); if (k !== last) ++steps; last = k; }
check("evening: it takes half an hour", steps === 30, steps);
last = 3800;
for (let m = h(6, 30); m <= h(7); ++m) { const k = eve(m); check("morning: only colder, in small steps", k >= last && k - last <= 91, [m, k, last]); last = k; }
same("a night inside one day", [h(0, 30), h(1, 30), h(2, 30), h(3, 30)].map(m => M.at("evening", h(1), h(3), 60, m)), [6500, 3800, 3800, 6500]);
same("from and until the same: never", [0, 300, 1200].map(m => M.at("evening", 300, 300, 60, m)), [6500, 6500, 6500]);
const short = m => M.at("evening", h(20), h(20, 20), 60, m);
check("a night of 20 minutes: up and down", short(h(20, 9)) === 3800 && short(h(20, 0)) > 6000 && short(h(20, 19)) > 6000, [short(h(20, 0)), short(h(20, 9)), short(h(20, 19))]);
const sh = M.shader(["1.0000", "0.7732", "0.5159"]);
check("the filter has the three factors", sh.startsWith("#version 300 es\n") && sh.indexOf("vec3(1.0000, 0.7732, 0.5159)") > 0, sh);
check("the filter takes numbers only", M.shader(["1); evil(", "2", "-1"]).indexOf("vec3(0.0000, 1.0000, 0.0000)") > 0, M.shader(["1); evil(", "2", "-1"]));
""")

TESTS['media'] = ('media.js', r"""
same("title and artist", [M.line("Song", "Band"), M.line("Song", ""), M.line("", "Band"), M.line("Band - Song", "Band"), M.line(null, undefined)], ["Band – Song", "Song", "Band", "Band - Song", ""]);
same("one line, no control characters, nothing that turns the text around", M.clean("  a" + String.fromCharCode(10, 9) + "b" + String.fromCharCode(0x202e) + " c" + String.fromCharCode(7) + " " + String.fromCharCode(0x2066) + "d "), "a b c d");
const p = (name, playing, line, stopped) => ({ name: name, playing: playing, stopped: stopped === true, line: line });
same("nobody", M.pick([], ""), -1);
same("one that is stopped is not shown", M.pick([p("a", false, "x", true)], "a"), -1);
same("one that has nothing loaded is not shown", M.pick([p("a", false, "")], "a"), -1);
same("who plays goes first", M.pick([p("a", false, "x"), p("b", true, "y")], "a"), 1);
same("two play: the one that began last", [M.pick([p("a", true, "x"), p("b", true, "y")], "b"), M.pick([p("a", true, "x"), p("b", true, "y")], "a")], [1, 0]);
same("all paused: the one that played last", M.pick([p("a", false, "x"), p("b", false, "y")], "b"), 1);
same("the last one is gone: another one", M.pick([p("a", false, "x")], "b"), 0);
same("times", [0, 5, 75.4, 3675, -3, "x"].map(M.time), ["0:00", "0:05", "1:15", "1:01:15", "0:00", "0:00"]);
""")

TESTS['shot'] = ('shot.js', r"""
const all = { x: 0, y: 0, w: 1000, h: 500 };
same("a rectangle from any corner", [M.rect(10, 20, 30.4, 60.6, all), M.rect(30.4, 60.6, 10, 20, all)], [{ x: 10, y: 20, w: 20, h: 41 }, { x: 10, y: 20, w: 20, h: 41 }]);
same("not outside of the picture", M.rect(-50, -1, 2000, 700, all), all);
same("not outside of what is left after cutting", M.rect(0, 0, 1000, 500, { x: 100, y: 50, w: 200, h: 100 }), { x: 100, y: 50, w: 200, h: 100 });
const steps = [{ kind: "box", x: 1, y: 1, w: 9, h: 9 }, { kind: "crop", x: 10, y: 20, w: 300, h: 200 }, { kind: "bar", x: 20, y: 30, w: 5, h: 5 }, { kind: "crop", x: 50, y: 60, w: 100, h: 90 }];
same("the last cut counts", M.view(steps, 1000, 500), { x: 50, y: 60, w: 100, h: 90 });
same("undone: the one before", M.view(steps.slice(0, 3), 1000, 500), { x: 10, y: 20, w: 300, h: 200 });
same("no cut: all of it", M.view(steps.slice(0, 1), 1000, 500), all);
same("the drawn things", M.shapes(steps).map(s => s.kind), ["box", "bar"]);
same("fits", [M.fit(1000, 500, 500, 500), M.fit(100, 50, 5000, 5000), M.fit(0, 0, 10, 10)], [0.5, 2, 1]);
same("a click makes nothing", [M.real({ kind: "box", w: 0, h: 0 }), M.real({ kind: "crop", w: 5, h: 90 }), M.real({ kind: "arrow", x1: 1, y1: 1, x2: 3, y2: 3 }), M.real({ kind: "pen", points: [{ x: 1, y: 1 }] }), M.real({ kind: "text", text: "  " })], [false, false, false, false, false]);
same("a drag makes something", [M.real({ kind: "bar", w: 40, h: 3 }), M.real({ kind: "arrow", x1: 1, y1: 1, x2: 30, y2: 3 }), M.real({ kind: "text", text: "a" })], [true, true, true]);
const a = M.arrow(0, 0, 100, 0, 5);
check("the head of an arrow", a.head[0].x === 100 && a.head[1].x === 80 && a.head[1].y === 9 && a.head[2].y === -9 && a.x < 100 && a.x > 80, a);
check("a short arrow is only a head", M.arrow(0, 0, 8, 0, 5).head[1].x === 0, M.arrow(0, 0, 8, 0, 5));
check("an arrow without a length does not break", M.arrow(5, 5, 5, 5, 5).head.length === 3, null);
check("lines grow with the picture", M.stroke(1, 3840, 2160) > M.stroke(1, 1920, 1080) && M.stroke(0, 100, 100) === 2 && M.stroke(2, 1920, 1080) > M.stroke(1, 1920, 1080), [M.stroke(1, 3840, 2160), M.stroke(1, 1920, 1080)]);
check("letters stay readable", M.letter(0, 200, 100) >= 13 && M.letter(2, 1920, 1080) > 40, [M.letter(0, 200, 100), M.letter(2, 1920, 1080)]);
same("a screenshot is replaced, another picture is not", ["/home/user/Pictures/screenshot-2026-12-27-201500.png", "/home/user/Pictures/screenshot-2026-12-27-201500-77.png", "/home/user/a.b/cat.jpg", "/home/user/a.b/cat", "/home/user/screenshot.png"].map(p => M.target(p, "edited")),
     ["/home/user/Pictures/screenshot-2026-12-27-201500.png", "/home/user/Pictures/screenshot-2026-12-27-201500-77.png", "/home/user/a.b/cat (edited).png", "/home/user/a.b/cat (edited).png", "/home/user/screenshot (edited).png"]);
""")


# the part of the app lock inside the window manager (branding/apps/applock.lua), with a made-up window manager around it: windows that move, workspaces and
# the events that Hyprland sends. Needs lua. The real one is tested in the VM (extrastest.py)
LUA = r"""
local events, said, windows, here, groups = {}, {}, {}, "1", {}
local function fire(name, ...) for _, f in ipairs(events[name] or {}) do f(...) end end
local function place(name) return { name = name, addressable_name = name, special = name:sub(1, 8) == "special:" } end
hl = { dsp = { window = {}, workspace = {} } }
function hl.on(name, f) events[name] = events[name] or {}; table.insert(events[name], f) end
function hl.dsp.event(text) return function() said[#said + 1] = text end end
function hl.dsp.window.move(o) return function() o.window.workspace = place(o.workspace); fire("window.move_to_workspace", o.window, o.window.workspace) end end
function hl.dsp.focus(o) return function() here = o.window.workspace.name; fire("window.active", o.window, 0) end end
function hl.dsp.workspace.toggle_special(name) return function() said[#said + 1] = "toggled " .. name end end
function hl.dispatch(f) return f() end
function hl.get_windows() return windows end
function hl.get_active_workspace() return place(here) end
local open = io.open
io.open = function(path, how)
    local pid = path:match("^/proc/(%d+)/cgroup$")
    if not pid then return open(path, how) end
    local g = groups[tonumber(pid)]
    return g and { read = function() return g end, close = function() end } or nil
end
local failed, count = 0, 0
local function same(what, got, want)
    count = count + 1
    if got ~= want then failed = failed + 1; print("FAILED " .. what .. ": " .. tostring(got) .. " instead of " .. tostring(want)) end
end
local function heard() local t = table.concat(said, "|"); said = {}; return t end
local function window(address, class, pid, ws)
    local w = { address = address, class = class, initial_class = class, pid = pid, workspace = place(ws) }
    table.insert(windows, w)
    fire("window.open", w)
    return w
end
local function close(w)
    fire("window.close", w)
    for i, x in ipairs(windows) do if x == w then table.remove(windows, i) end end
end

dofile(arg[1])
privos_applock.set({}, {})
same("nothing on the list: one empty word", heard(), "applock windows")
local a = window("0xa", "zen", 10, "1")
same("a window of an app that is not on the list", heard() .. a.workspace.name, "1")
groups[20] = "0::/privosapps.slice/app-com.x.Chat-0a1b2c3d.scope\n"
local b = window("0xb", "Electron", 20, "2")
privos_applock.set({ ["zen"] = true, ["com.x.Chat"] = true }, { ["zen"] = "zen", ["chat"] = "com.x.Chat" })
same("both are hidden, by the class and by the group", a.workspace.name .. " " .. b.workspace.name, "special:privoslock special:privoslock")
local t = heard()
same("the count", t:find("zen=1", 1, true) ~= nil and t:find("com.x.Chat=1", 1, true) ~= nil, true)
dofile(arg[1])                                                  -- (loaded again with every word: nothing may be registered twice)
same("loaded again", #events["window.open"], 1)
local c = window("0xc", "Zen", 11, "1")
same("a new window of a locked app: hidden and asked for", c.workspace.name .. " " .. heard(), "special:privoslock applock ask zen|applock windows com.x.Chat=1 zen=2")
a.workspace = place("3"); fire("window.move_to_workspace", a, a.workspace)
same("moved away by a key: back at once", a.workspace.name .. " " .. heard(), "special:privoslock applock ask zen")
fire("workspace.special_active", place("special:privoslock"), {})
same("the hidden workspace is opened: closed at once", heard(), "toggled privoslock|applock ask")
fire("workspace.special_active", place("special:magic"), {})
fire("workspace.special_active", nil, {})
same("another one is nobody's business", heard(), "")
privos_applock.set({ ["zen"] = false, ["com.x.Chat"] = true }, { ["zen"] = "zen", ["chat"] = "com.x.Chat" })
privos_applock.show("zen")
same("the right PIN: every window where it was", a.workspace.name .. " " .. c.workspace.name .. " " .. b.workspace.name, "3 1 special:privoslock")
same("and the keyboard goes there", heard():match("applock use zen") ~= nil, true)
fire("window.active", b, 0); fire("window.active", b, 0); fire("window.active", nil, 0)
same("which app is used", heard(), "applock use com.x.Chat|applock use -")
local d = window("0xd", "zen", 10, "1")
same("an open app opens windows as it likes", d.workspace.name, "1")
heard()
close(a); close(c)
same("closed windows are not counted", heard():match("[^|]*$"):find("zen=1", 1, true) ~= nil, true)
privos_applock.set({}, {}); privos_applock.show()
same("the list is empty: everything comes back", b.workspace.name, "2")
groups[30] = "0::/system.slice/getty@tty1.service\n"
heard()
local e = window("0xe", "", 30, "1")
same("a window without a class or a group", heard() .. e.workspace.name, "1")
print("DONE " .. count .. " " .. failed)
"""


def window_manager():
    lua = shutil.which('lua')
    if not lua:
        return 'SKIPPED, no lua on this computer'
    with tempfile.TemporaryDirectory(prefix='logictest-') as tmp:
        open(os.path.join(tmp, 'test.lua'), 'w', encoding='utf-8').write(LUA)
        return subprocess.run([lua, os.path.join(tmp, 'test.lua'), os.path.join(HERE, '..', 'branding', 'apps', 'applock.lua')], stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, timeout=60).stdout


def main():
    qml = next((q for q in ('/usr/bin/qml6', '/usr/lib/qt6/bin/qml', shutil.which('qml')) if q and os.path.exists(q)), None)
    if not qml:
        print('logictest: SKIPPED, no qml program of Qt 6 on this computer')
        return 0
    names = sys.argv[1:] or sorted(TESTS) + ['applock-wm']
    bad = 0
    for name in names:
        if name == 'applock-wm':
            out = window_manager()
            done = re.search(r'DONE (\d+) (\d+)', out)
            for l in out.splitlines():
                if 'FAILED' in l:
                    print('  ' + l[:400])
            print('  applock-wm %s' % ('%3d checks, %s failed' % (int(done.group(1)), done.group(2)) if done else out[-600:]))
            bad += int(done.group(2)) if done else 'SKIPPED' not in out
            continue
        file, test = TESTS[name]
        with tempfile.TemporaryDirectory(prefix='logictest-') as tmp:
            os.makedirs(os.path.join(tmp, 'run'), mode=0o700)
            for f in os.listdir(SHELL):
                if f.endswith('.js'):
                    shutil.copy(os.path.join(SHELL, f), tmp)
            open(os.path.join(tmp, 'test.qml'), 'w', encoding='utf-8').write(
                'import QtQml\nimport "%s" as M\nQtObject {\n    Component.onCompleted: {\n%s\n%s\n        console.log("DONE " + count + " " + failed);\n        Qt.quit();\n    }\n}\n'
                % (file, HEAD, test))
            env = {'PATH': '/usr/bin', 'HOME': tmp, 'XDG_RUNTIME_DIR': os.path.join(tmp, 'run'), 'QT_QPA_PLATFORM': 'offscreen', 'LC_ALL': 'C.UTF-8', 'QT_FORCE_STDERR_LOGGING': '1',
                   'TZ': 'UTC', 'QT_LOGGING_RULES': 'qml.debug=true;js.debug=true;default.debug=true'}
            try:
                out = subprocess.run([qml, os.path.join(tmp, 'test.qml')], env=env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, timeout=120).stdout
            except subprocess.TimeoutExpired as e:
                out = 'timeout ' + str(e.stdout)[-600:]
        done = re.search(r'DONE (\d+) (\d+)', out)
        for l in out.splitlines():
            if 'FAILED' in l:
                print('  ' + l[l.index('FAILED'):][:400])
        if not done:
            print('  %s: the test did not finish:\n%s' % (name, out[-1500:]))
            bad += 1
            continue
        print('  %-10s %3d checks, %d failed' % (name, int(done.group(1)), int(done.group(2))))
        bad += int(done.group(2))
    print('logictest: %d problem(s)' % bad)
    return 1 if bad else 0


if __name__ == '__main__':
    sys.exit(main())
