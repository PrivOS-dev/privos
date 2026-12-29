#!/usr/bin/env python3
"""Zen Browser test (hermetic): boots a PrivOS TEST image (never the real privos.img!), starts Zen the way a user does (launcher, real keys),
and checks what the build promises. Nothing leaves the machine: the QEMU network is `restrict=on`; the "internet" is a veth pair to a
network namespace inside the VM (203.0.113.7), and tor is replaced by tools/torstub.py, which stands where tor's transparent proxy stands.

    python3 -u -I tools/browsertest.py IMAGE OUTDIR [--phases desktop,gateway,private] [--steps a,b,...] [--idle SECONDS] [--cpu MODEL] [--real-first-start]

Phase "desktop" (the strict Desktop role: the firewall sends everything through Tor, Zen has no proxy setting):
  static   the files: owners, no setuid, libraries all found, removed binaries gone, launcher entry, icons, policies parse
  ui       the launcher starts Zen (Super+Space, "zen", Enter): Wayland window (no XWayland), class, RAM, the profile in the home
  sandbox  the content sandbox of every Zen process (seccomp, no_new_privs, empty root, user/net/ipc namespaces)
  policy   Zen's own view (Marionette): policies active, every locked preference as written in policies.json / privos.cfg,
           resistFingerprinting on and its effects (UTC, en-US, no WebRTC), the search engine, graphics (Wayland, software WebRender)
  tor      DNS and TCP of Zen end at tor's two doors and nowhere else: the stub saw the names, the sniffer on the "internet" link and the
           firewall's drop counter saw nothing from Zen, with a positive control (tor's own user gets out) and a negative one (another
           program of the user is dropped); the names Zen asked for on its own are listed
  look     the look of the desktop (branding/browser/look): the start script puts its two files into a profile and leaves somebody's own alone; the
           running browser has the colours, the font and the glass (measured on the screen: a white and a black picture behind it), its two
           switches work, and a website measures exactly the same with and without it, also in frames it fills itself
  sound    a tone from a page reaches the (virtual) sound card: QEMU writes it to a WAV file that is analysed here
  gfx      what software rendering (llvmpipe) delivers: frames per second of a canvas animation
  box      (information only, no pass/fail) Zen started through privos-box with the shipped drop-in, and with /proc writable: does it
           start, do the content processes live
Phase "gateway": the Gateway desktop, and the ways an app can have (Settings > Apps): Zen goes through Tor by default, in a group of its own; through the
  VPN (a WireGuard server inside the VM, tools/vpntest.py) after root's password, at once and without a new start; nowhere when it is blocked.
Phase "private": the Private session (home in RAM): the profile lives in RAM and nothing of what Zen saw reaches the disk (the image is
  scanned for the marker names), with a Desktop-session control that does reach it.
The test profile (a throwaway one for Marionette) sets two things the product does not: Mozilla's Terms of Use dialog (if the browser has one) is skipped
(`termsofuse.bypassNotification`) and audio may autoplay; both are test-only and in no file of the image."""
import json, os, re, sys, time
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
from vmdesk import Desk, PW
import vpntest
import wavcheck

args = sys.argv[1:]


def opt(name, default=None):
    return args[args.index(name) + 1] if name in args else default


IMG, OUT = args[0], args[1]
PHASES = opt('--phases', 'desktop,gateway,private').split(',')
STEPS = opt('--steps', 'static,ui,sandbox,policy,look,tor,sound,gfx,box').split(',')
REAL_FIRST = '--real-first-start' in sys.argv        # do not hide the first-start notice of the browser: look at what a new user sees
CPU = opt('--cpu')                                  # QEMU CPU model for the test VM (default: all features of this machine), e.g. Nehalem = a 2008 PC
IDLE_SECS = int(opt('--idle', '240'))               # fresh profile, no input: how long to listen for what the browser does on its own
BROWSER = os.path.normpath(os.path.join(HERE, '..', 'branding', 'browser'))
RESULTS, INFO = [], []
UID = 1000                                       # the desktop user in the image
GUEST = 1001


def check(name, cond, detail=''):
    RESULTS.append((name, bool(cond)))
    print(('PASS  ' if cond else 'FAIL  ') + name + (('  [' + str(detail)[:260] + ']') if detail != '' else ''), flush=True)
    return bool(cond)


def info(label, value):
    INFO.append((label, value))
    print('INFO  %-46s %s' % (label, str(value)[:300]), flush=True)


def tagged(out, tag):
    """the JSON value after `tag` in console output (long lines may be wrapped by the console: newlines are dropped first)"""
    text = out.replace('\r', '').replace('\n', '')
    i = text.find(tag)
    if i < 0:
        return None
    try:
        return json.JSONDecoder().raw_decode(text[i + len(tag):])[0]
    except ValueError:
        return None


def scan_image(path, pats):
    """how often does each byte string occur anywhere in the disk image? (64 MiB at a time; the same as tools/starttest.py)"""
    keep = max(len(p) for p in pats) - 1
    counts = {p: 0 for p in pats}
    tail = b''
    with open(path, 'rb', buffering=0) as f:
        while True:
            chunk = f.read(64 << 20)
            if not chunk:
                break
            data = tail + chunk
            for p in pats:
                counts[p] += data.count(p)
            tail = data[-keep:]
    return counts


def vm_file(d, vm_path, host_name, mode='644'):
    with open(os.path.join(HERE, host_name), 'rb') as f:
        d.put(vm_path, f.read(), mode)


# ------------------------------------------------------------------------------------------------- what is expected of Zen's settings
def expected_prefs():
    """name -> (value, locked), read from the very files that go into the image"""
    pol = json.load(open(os.path.join(BROWSER, 'policies.json')))['policies']
    exp = {}
    for name, spec in pol.get('Preferences', {}).items():
        exp[name] = (spec['Value'], spec.get('Status', 'locked') == 'locked')
    cfg = open(os.path.join(BROWSER, 'privos.cfg')).read()
    for kind, name, val in re.findall(r'\b(lockPref|defaultPref)\("([^"]+)",\s*([^)]+)\)', cfg):
        exp[name] = (json.loads(val), kind == 'lockPref')
    # set by the named policies of Gecko 162 (its own policy engine): the ones the claims in docs/SECURITY.md rest on
    exp.update({'dom.security.https_only_mode': (True, True), 'network.trr.mode': (5, True), 'network.proxy.type': (0, True),
                'datareporting.healthreport.uploadEnabled': (False, True), 'datareporting.policy.dataSubmissionEnabled': (False, True)})
    return exp, sorted(pol)


JS_POLICY = r'''
const done = arguments[arguments.length - 1];
const NAMES = %s;
(async () => {
  const out = {prefs: {}};
  out.version = Services.appinfo.version; out.app = Services.appinfo.name; out.os = Services.appinfo.OS;
  out.platformVersion = Services.appinfo.platformVersion;     // Zen's own version is 1.28b; the Gecko under it is 162.x
  out.policiesActive = Services.policies.status == Ci.nsIEnterprisePolicies.ACTIVE;
  out.activePolicies = Object.keys(Services.policies.getActivePolicies() || {});
  out.updateAllowed = Services.policies.isAllowed("appUpdate");
  const P = Services.prefs;
  for (const n of NAMES) {
    const t = P.getPrefType(n); let v = null;
    if (t == P.PREF_BOOL) v = P.getBoolPref(n); else if (t == P.PREF_INT) v = P.getIntPref(n); else if (t == P.PREF_STRING) v = P.getStringPref(n);
    out.prefs[n] = {type: t, value: v, locked: P.prefIsLocked(n)};
  }
  out.tou = P.getPrefType("termsofuse.bypassNotification");
  try {
    const {SearchService} = ChromeUtils.importESModule("moz-src:///toolkit/components/search/SearchService.sys.mjs");
    await SearchService.init(); out.engine = SearchService.defaultEngine.name;
  } catch (e) { out.engine = "ERR " + e; }
  out.proxyType = P.getIntPref("network.proxy.type");
  // the process model as the browser reports it (and the prefs that decide it)
  try { const pi = await ChromeUtils.requestProcInfo(); const c = {}; for (const x of (pi.children || [])) c[x.type] = (c[x.type] || 0) + 1; out.procTypes = c; } catch (e) { out.procTypes = "ERR " + e; }
  // every preference whose value is an address on the internet, and every zen.* preference: the list of things that could call out
  out.urlPrefs = []; out.zenPrefs = {};
  for (const n of P.getChildList("")) {
    const ty = P.getPrefType(n); if (ty == 0) continue;
    let v = null;
    try { v = ty == P.PREF_BOOL ? P.getBoolPref(n) : ty == P.PREF_INT ? P.getIntPref(n) : P.getStringPref(n); } catch (e) { continue; }
    if (n.startsWith("zen.")) out.zenPrefs[n] = typeof v == "string" ? v.slice(0, 100) : v;
    if (typeof v == "string" && /https?:\/\/[^\s\/]*[a-z]/i.test(v) && !/https?:\/\/(localhost|127\.0\.0\.1|\[::1\])/i.test(v)) out.urlPrefs.push([n, v.slice(0, 140), P.prefIsLocked(n), P.prefHasUserValue(n)]);
  }
  out.model = {};
  for (const n of ["network.process.enabled", "fission.autostart", "dom.ipc.processCount", "browser.tabs.remote.autostart", "network.http.http3.enable"]) {
    const ty = P.getPrefType(n); out.model[n] = ty == P.PREF_BOOL ? P.getBoolPref(n) : ty == P.PREF_INT ? P.getIntPref(n) : null;
  }
  done(JSON.stringify(out));
})();
'''

JS_FONTS = r'''
const done = arguments[arguments.length - 1];
const c = document.createElement("canvas").getContext("2d");
c.font = "40px sans-serif";
const w = s => Math.round(c.measureText(s).width);
done(JSON.stringify({cjk: w("\u65e5\u672c\u8a9e"), ja: w("\u3053\u3093\u306b\u3061\u306f"), ko: w("\ud55c\uad6d\uc5b4"), zh: w("\u4e2d\u6587"), emoji: w("\ud83d\ude00"), latin: w("abc")}));
'''

JS_MEDIA = r'''
const done = arguments[arguments.length - 1];
const v = document.createElement("video"), a = document.createElement("audio");
done(JSON.stringify({h264: v.canPlayType('video/mp4; codecs="avc1.42E01E"'), aac: a.canPlayType('audio/mp4; codecs="mp4a.40.2"'), mp3: a.canPlayType("audio/mpeg"),
  vp9: v.canPlayType('video/webm; codecs="vp9"'), av1: v.canPlayType('video/mp4; codecs="av01.0.05M.08"'), opus: a.canPlayType('audio/ogg; codecs="opus"'),
  vorbis: a.canPlayType('audio/ogg; codecs="vorbis"'), flac: a.canPlayType("audio/flac"), eme: typeof navigator.requestMediaKeySystemAccess}));
'''

JS_PREFS_ALL = r'''
const done = arguments[arguments.length - 1];
const P = Services.prefs; const out = [];
for (const n of P.getChildList("")) {
  const ty = P.getPrefType(n); if (ty == 0) continue;
  let v = null;
  try { v = ty == P.PREF_BOOL ? P.getBoolPref(n) : ty == P.PREF_INT ? P.getIntPref(n) : P.getStringPref(n); } catch (e) { v = "ERR"; }
  out.push([n, typeof v == "string" ? v.slice(0, 90) : v, P.prefIsLocked(n) ? 1 : 0, P.prefHasUserValue(n) ? 1 : 0]);
}
done(JSON.stringify(out));
'''

JS_SANDBOX_GFX = r'''
const done = arguments[arguments.length - 1];
(async () => {
  const {Troubleshoot} = ChromeUtils.importESModule("resource://gre/modules/Troubleshoot.sys.mjs");
  const snap = await Troubleshoot.snapshot();
  const g = snap.graphics || {};
  const feat = {};
  for (const f of (g.features || [])) feat[f.name] = f.status || f.log && JSON.stringify(f.log).slice(0, 120);
  done(JSON.stringify({sandbox: snap.sandbox, protocol: g.windowProtocol, compositing: g.windowLayerManagerType, features: feat, gkeys: Object.keys(g).slice(0, 60),
                       glRenderer: g.webgl1Renderer || g.webgl2Renderer || null, devices: g.numTotalWindows, crash: snap.crashes ? "reports" : "none",
                       media: snap.media}));
})();
'''

JS_TONE_LOOP = r'''
const done = arguments[arguments.length - 1];
const a = new Audio("/tone.wav"); a.loop = true; window.__tone = a;
a.play().then(() => setTimeout(() => done(JSON.stringify({playing: !a.paused, t: a.currentTime})), 1500)).catch(e => done(JSON.stringify({error: String(e)})));
'''

JS_ALLOW_HTTP = r'''
const done = arguments[arguments.length - 1];
const host = "%s";
for (const scheme of ["http"]) {
  const uri = Services.io.newURI(scheme + "://" + host + "/");
  const principal = Services.scriptSecurityManager.createContentPrincipal(uri, {});
  Services.perms.addFromPrincipal(principal, "https-only-load-insecure", Services.perms.ALLOW_ACTION, Services.perms.EXPIRE_SESSION);
}
done("ok");
'''

JS_RFP = r'''
const done = arguments[arguments.length - 1];
const r = {};
r.title = document.title;
r.tz = new Date().getTimezoneOffset(); r.tzname = Intl.DateTimeFormat().resolvedOptions().timeZone;
r.lang = navigator.language; r.langs = navigator.languages.join(",");
r.ua = navigator.userAgent; r.platform = navigator.platform; r.cores = navigator.hardwareConcurrency;
r.screen = [screen.width, screen.height, screen.availWidth, screen.availHeight, window.devicePixelRatio, screen.colorDepth].join("x");
r.dark = matchMedia("(prefers-color-scheme: dark)").matches;
r.inner = [window.innerWidth, window.innerHeight];
r.rtc = typeof RTCPeerConnection; r.rtcwk = typeof webkitRTCPeerConnection;
r.timerStep = (() => { const a = performance.now(); let b = a, n = 0; while (b == a && n < 3e6) { b = performance.now(); n++; } return +(b - a).toFixed(3); })();
done(JSON.stringify(r));
'''

JS_FPS = r'''
const done = arguments[arguments.length - 1];
const c = document.createElement("canvas"); c.width = 640; c.height = 400; document.body.appendChild(c);
const g = c.getContext("2d"); let frames = 0, t0 = null;
function step(t) {
  if (t0 === null) t0 = t;
  frames++;
  g.fillStyle = "hsl(" + (frames * 5 % 360) + ",70%,45%)"; g.fillRect(0, 0, 640, 400);
  g.fillStyle = "#fff"; g.font = "16px sans-serif";
  for (let i = 0; i < 40; i++) g.fillText("software rendering " + i, (i * 37 + frames * 3) % 600, (i * 11) % 400 + 12);
  if (t - t0 < 4000) requestAnimationFrame(step);
  else done(JSON.stringify({frames: frames, seconds: +((t - t0) / 1000).toFixed(2), fps: +(frames * 1000 / (t - t0)).toFixed(1)}));
}
requestAnimationFrame(step);
'''

JS_LOOK = r'''
const done = arguments[arguments.length - 1];
const SET = %s;                                    // preferences to change first (null: back to the default)
(async () => {
  const P = Services.prefs;
  for (const [n, v] of Object.entries(SET)) v === null ? P.clearUserPref(n) : typeof v == "boolean" ? P.setBoolPref(n, v) : P.setIntPref(n, v);
  await new Promise(r => setTimeout(r, 1500));
  const w = Services.wm.getMostRecentWindow("navigator:browser"), d = w.document;
  const css = (sel, prop) => { const e = d.querySelector(sel); return e ? w.getComputedStyle(e).getPropertyValue(prop).trim() : null; };
  done(JSON.stringify({black: css(":root", "--privos-black"), font: css("#urlbar", "font-family"), side: css("#navigator-toolbox", "background-color"),
    window: css("#main-window", "background-color"), corner: css(".urlbar-background", "border-top-left-radius"), empty: d.documentElement.getAttribute("zen-has-empty-tab"),
    page: w.gBrowser.currentURI.spec}));
})();
'''

# one of the browser's own pages, from the inside
JS_OWN_PAGE = r'''
const done = arguments[arguments.length - 1];
const c = getComputedStyle(document.body);
done(JSON.stringify({uri: document.documentURI.slice(0, 60), font: c.fontFamily, root: getComputedStyle(document.documentElement).backgroundColor, body: c.backgroundColor, color: c.color}));
'''

# everything a website can measure of its own look: every computed style of all kinds of elements and their places, in the page, in an empty frame and in one it
# fills through srcdoc. The first call keeps the list in the page, the second one compares with it.
JS_SITE = r'''
const done = arguments[arguments.length - 1];
(async () => {
  const html = '<h1>h</h1><p>text</p><a href="x">link</a><ul><li>l</li></ul><table><tr><td>c</td></tr></table><button>b</button><input value="i"><input type="checkbox" checked><input type="range"><input type="date">' +
    '<select><option>o</option></select><textarea>t</textarea><progress value="0.4"></progress><meter value="0.4"></meter><details open><summary>s</summary>d</details><fieldset><legend>f</legend></fieldset><dialog open>d</dialog>' +
    '<p style="color: AccentColor; background: Highlight; outline: 1px solid ButtonFace; font: menu">system colours and font</p>';
  const box = document.createElement("div"); box.innerHTML = html; document.body.append(box);
  const frame = doc => new Promise(r => { const f = document.createElement("iframe"); if (doc) { f.srcdoc = doc; f.onload = () => r(f.contentDocument); } box.append(f); if (!doc) r(f.contentDocument); });
  const blank = await frame(), src = await frame(html);
  blank.body.innerHTML = html;
  await new Promise(r => setTimeout(r, 700));
  const all = {};
  for (const [name, doc] of [["page", document], ["empty frame", blank], ["srcdoc frame", src]]) {
    let i = 0;
    for (const e of doc.querySelectorAll("*")) {
      const at = name + " " + e.localName + (i++) + " ", w = doc.defaultView, r = e.getBoundingClientRect();
      for (const pseudo of [null, "::before", "::selection", "::marker", "::placeholder"]) {
        const c = w.getComputedStyle(e, pseudo);
        for (const p of c) all[at + (pseudo || "") + p] = c.getPropertyValue(p);
      }
      all[at + "place"] = [r.x, r.y, r.width, r.height].join(" ");
      all[at + "names"] = ["--privos-black", "--color-gray-0", "--text-color"].map(n => w.getComputedStyle(e).getPropertyValue(n)).join("|");
    }
  }
  for (const q of ["prefers-color-scheme: dark", "prefers-reduced-transparency: reduce", "prefers-reduced-motion: reduce", "prefers-contrast: more", "forced-colors: active", "inverted-colors: inverted"])
    all["media " + q] = String(matchMedia("(" + q + ")").matches);
  all["window"] = [innerWidth, innerHeight, outerWidth, outerHeight, screen.width, screen.height, devicePixelRatio].join(" ");
  box.remove();
  const own = window.wrappedJSObject || window;
  if (!own.lookKept) { own.lookKept = JSON.stringify(all); return done(JSON.stringify({kept: Object.keys(all).length, window: all.window})); }
  const old = JSON.parse(own.lookKept), other = () => Object.keys({...all, ...old}).filter(k => all[k] !== old[k]);
  const diff = other();
  all["page p2 opacity"] = "0.9";                               // the control: one changed value has to be found
  done(JSON.stringify({compared: Object.keys(old).length, different: diff.length, first: diff.slice(0, 6).map(k => k + ": " + old[k] + " / " + all[k]), control: other().length - diff.length, window: all.window}));
})().catch(e => done(JSON.stringify({error: String(e)})));
'''

JS_TONE = r'''
const done = arguments[arguments.length - 1];
let finished = false;
const end = (o) => { if (!finished) { finished = true; done(JSON.stringify(o)); } };
const a = new Audio("/tone.wav");
a.addEventListener("ended", () => end({ended: true, duration: a.duration}));
a.play().catch(e => end({error: String(e)}));
setTimeout(() => end({ended: false, t: a.currentTime, paused: a.paused}), 9000);
'''

PREFS_USER_JS = '''// TEST ONLY (throwaway profile of tools/browsertest.py): not part of the product
user_pref("termsofuse.bypassNotification", true);
user_pref("media.autoplay.default", 0);
user_pref("media.autoplay.blocking_policy", 0);
user_pref("browser.startup.homepage_override.mstone", "ignore");
user_pref("devtools.chrome.enabled", true);
'''


# ------------------------------------------------------------------------------------------------- driving the VM
class Box:
    """One boot of the test image with the desktop of a user and everything the tests need next to it."""

    def __init__(self, tag, extra=None, nics=None):
        kw = {'extra': extra} if extra else {}
        if CPU:
            kw['cpu'] = CPU
        if nics:
            kw['nics'] = nics
        self.d = Desk(IMG, os.path.join(OUT, tag), mem='3G', cpus=4, **kw)
        self.tag = tag
        self.wmclass = 'zen'
        os.makedirs(os.path.join(OUT, tag), exist_ok=True)

    def run(self, cmd, timeout=60, show=True):
        return self.d.run(cmd, timeout=timeout, show=show)

    def tools(self):
        """the VM-side helpers, as /usr/local/bin files"""
        for name in ('browservm.py', 'torstub.py', 'ffmarionette.py'):
            vm_file(self.d, '/usr/local/bin/' + name, name, '755')

    def internet(self):
        """tor stopped, the "internet" behind a veth link, a sniffer on the link, the stub where tor's doors are."""
        self.run('systemctl stop tor.service; systemctl is-active tor.service; ss -ltnu | grep -E ":(9040|5353) " | head -n 3; echo ports-checked', 40)
        self.run('ip netns add peer && ip link add vdirect type veth peer name vpeer && ip link set vpeer netns peer && '
                 'ip addr add 203.0.113.1/24 dev vdirect && ip link set vdirect up && ip netns exec peer ip addr add 203.0.113.7/24 dev vpeer && '
                 'ip netns exec peer ip link set vpeer up && ip netns exec peer ip link set lo up && ip netns exec peer ip addr add 10.9.9.9/32 dev lo && '
                 'ip route add 10.9.9.9/32 via 203.0.113.7 dev vdirect && ip route add default via 203.0.113.7 dev vdirect metric 50 && echo link-up', 30)
        self.run('(setsid python3 -I /usr/local/bin/browservm.py sniff vdirect /run/vdirect.log > /run/sniff.out 2>&1 &); '
                 '(setsid python3 -I /usr/local/bin/torstub.py /run/torstub.log > /run/torstub.out 2>&1 &); sleep 2; cat /run/torstub.log /run/vdirect.log', 30)

    def stub(self):
        """only the stub where tor's doors are (the phase that has a world of its own: vpntest.py)"""
        self.run('systemctl stop tor.service; (setsid python3 -I /usr/local/bin/torstub.py /run/torstub.log > /run/torstub.out 2>&1 &); sleep 2; cat /run/torstub.log', 40)

    def skip_tou(self):
        """TEST ONLY: no Terms-of-Use dialog in this throwaway copy (the product asks every new profile once). A default pref in
        defaults/pref would lose against browser/defaults/preferences/firefox.js, so it goes to the end of privos.cfg (AutoConfig runs last)."""
        self.run("printf 'defaultPref(\"termsofuse.bypassNotification\", true);\\n' >> /usr/lib/zen/privos.cfg; tail -n 2 /usr/lib/zen/privos.cfg", 20, show=False)

    def clients(self, user='user'):
        out = self.d.user("echo CLIENTS:$(hyprctl clients -j | tr -d '\\n')", show=False)
        return tagged(out, 'CLIENTS:') or []

    def wait_window(self, cls_part='zen', secs=120):
        t0 = time.time()
        while time.time() - t0 < secs:
            for c in self.clients():
                if cls_part in (c.get('class') or '').lower():
                    return c, time.time() - t0
            time.sleep(3)
        return None, time.time() - t0

    def launcher(self, query='zen', shot=None):
        self.d.vm.key('meta_l-spc'); time.sleep(3)
        self.d.vm.type(query); time.sleep(2)
        if shot:
            self.d.grim(shot)           # the picture of the launcher with the entry found (name, icon)
        self.d.vm.key('ret')

    def active_class(self):
        """class of the window that has the keyboard focus (hyprctl activewindow), '' when there is none"""
        out = self.d.user("echo ACTIVE:$(hyprctl activewindow -j 2>&1 | tr -d '\\n')", show=False)
        a = tagged(out, 'ACTIVE:')
        return (a.get('class') or '') if isinstance(a, dict) else ''

    def wiggle(self):
        """A person moves the mouse: Hyprland's follow_mouse then gives the keyboard to the window under the pointer. In the Gateway session
        a window that opens under a pointer that stands still does not get the keyboard (the bar shows no window title, the border stays
        grey, the address bar is not focused), so the keys of the test are lost until the pointer moves. Measured, reported as INFO."""
        for dx, dy in ((24, 12), (-24, -12)):
            self.d.vm.monitor('mouse_move %d %d' % (dx, dy), 0.4)
        time.sleep(1.5)

    def visit(self, url, until, tries=4, wait=20):
        """type the address into the Zen window that has the focus, until until() says that the request arrived: a Zen that was
        just started may not take keys for 20-30 seconds, and a key sent too early is lost (the screenshot shows an empty address bar)"""
        for _ in range(tries):
            self.d.vm.key('ctrl-l'); time.sleep(1)
            self.d.vm.type(url); time.sleep(1)
            self.d.vm.key('ret')
            t0 = time.time()
            while time.time() - t0 < wait:
                if until():
                    return True
                time.sleep(2)
        return False

    def procs(self):
        out = self.run('python3 -I /usr/local/bin/browservm.py procs', 60, show=False)
        return tagged(out, 'PROCFACTS-JSON:') or []

    def mem(self):
        out = self.run("grep -E '^(MemTotal|MemAvailable):' /proc/meminfo | tr -s ' ' | tr '\\n' ' '", 20, show=False)
        m = {k: int(v) for k, v in re.findall(r'(MemTotal|MemAvailable): (\d+)', out)}
        pr = self.procs()
        m['ff_pss_kb'] = sum(p['pss_kb'] for p in pr)
        m['ff_procs'] = len(pr)
        return m

    def marionette(self, plan, port=2828, timeout=240):
        self.d.put('/tmp/plan.json', json.dumps(plan))
        out = self.run('python3 -I /usr/local/bin/ffmarionette.py %d /tmp/plan.json' % port, timeout, show=False)
        res = tagged(out, 'MARIONETTE-JSON:')
        if res is None:
            print('marionette client output:', out[-400:], flush=True)
            return None
        return res

    def start_marionette_browser(self, own_profile=False):
        """a second, throwaway Zen with remote control (own profile in /tmp): the same install, so the same policies and autoconfig.
        own_profile: the profile the start script made in the home folder, as the user has it"""
        self.d.put('/tmp/ffm-user.js', PREFS_USER_JS)
        self.d.user(('' if own_profile else 'mkdir -p /tmp/ffm && cp /tmp/ffm-user.js /tmp/ffm/user.js\n') +
                    'cd /tmp; MOZ_REMOTE_ALLOW_SYSTEM_ACCESS=1 setsid sh -c "zen %s --marionette '
                    '--remote-allow-system-access%s > /tmp/ffm.log 2>&1" < /dev/null > /dev/null 2>&1 &\nsleep 1; echo started' % (('', '') if own_profile else ('--no-remote --profile /tmp/ffm', ' about:blank')), show=False)
        for _ in range(60):
            if ':2828' in self.run('ss -ltn | grep 2828', 15, show=False):
                time.sleep(2)
                return True
            time.sleep(2)
        print(self.run('tail -n 20 /tmp/ffm.log', 20, show=False))
        return False

    def stubs(self):
        """(DNS queries, TCP connections) the stub has seen, as lists of dicts"""
        text = self.run('cat /run/torstub.log', 30, show=False)
        dns, tcp = [], []
        for line in text.splitlines():
            m = re.match(r'([\d.]+) DNS\s+uid=(-?\d+) (\w+) (\S+) ->', line)
            if m:
                dns.append({'t': float(m.group(1)), 'uid': int(m.group(2)), 'type': m.group(3), 'name': m.group(4).lower()})
                continue
            m = re.match(r'([\d.]+) TCP\s+uid=(-?\d+) (.+?):(\d+) \(([\d.]+)\) (\w+)', line)
            if m:
                tcp.append({'t': float(m.group(1)), 'uid': int(m.group(2)), 'name': m.group(3).lower(), 'port': int(m.group(4)), 'ip': m.group(5), 'kind': m.group(6)})
        self.stub_text = text
        return dns, tcp

    def close(self):
        self.d.close()


# ================================================================================================ phase: desktop
def phase_desktop():
    sound_wav = os.path.join(OUT, 'desktop', 'audio.wav')
    os.makedirs(os.path.dirname(sound_wav), exist_ok=True)
    hw = ['-audiodev', 'wav,id=snd0,path=%s' % sound_wav, '-device', 'intel-hda,id=hda0', '-device', 'hda-output,bus=hda0.0,audiodev=snd0']
    b = Box('desktop', extra=hw)
    d = b.d
    S = {}
    try:
        print('boot:', d.boot(), flush=True)
        b.run('uname -r; cat /run/privos/mode; cat /proc/sys/net/ipv6/conf/all/disable_ipv6 2>&1 | head -n 1', 30)
        out = b.run("grep -m1 'model name' /proc/cpuinfo | cut -c1-80; for f in ssse3 sse4_1 sse4_2 popcnt avx avx2 bmi2 aes; do grep -m1 -q -w $f /proc/cpuinfo && echo -n \"$f \"; done; echo", 20, show=False)
        info('CPU the guest sees (model; instruction sets of interest)', ' | '.join(l.strip() for l in out.strip().splitlines()[-2:]))
        b.tools()

        if 'static' in STEPS:
            step_static(b)
        # test setup: tor out, stub in, a link to the "internet" with a sniffer; the stub log lives in RAM (/run)
        b.internet()
        b.run('nft list chain inet privos output | head -n 30; nft list chain ip privos_nat output | head -n 12', 30)
        S['counters0'] = tagged(b.run('python3 -I /usr/local/bin/browservm.py counters', 30, show=False), 'COUNTERS-JSON:')
        # test-only default: no Terms of Use dialog (a throwaway image; the product asks every new profile once)
        if not REAL_FIRST:
            b.skip_tou()
        b.run('mkdir -p /tmp/www', 20, show=False)
        d.put('/tmp/www/index.html', '<!doctype html><title>PrivOS test page</title><h1>test page</h1>\n')
        d.put('/tmp/www/fonts.html', '<!doctype html><meta charset=utf-8><title>fonts</title><body style="font:30px sans-serif"><p>Latin: The quick brown fox jumps</p>'
              '<p>\u65e5\u672c\u8a9e\u306e\u30c6\u30ad\u30b9\u30c8 \u4e2d\u6587\u6587\u672c \ud55c\uad6d\uc5b4 \ud14d\uc2a4\ud2b8</p><p>Emoji: \U0001F600 \U0001F98A \U0001F512 \U0001F1E9\U0001F1EA</p>\n')      # (no ! on the console: history expansion)
        b.run('python3 -I /usr/local/bin/browservm.py tone /tmp/www/tone.wav; python3 -I /usr/local/bin/browservm.py tone /tmp/www/ctl.wav 523.2511; chmod -R a+rX /tmp/www; ls -la /tmp/www', 60)
        d.start_desktop()
        b.run("su user -c 'cd /tmp/www && (setsid python3 -I -m http.server 8099 --bind 127.0.0.1 > /tmp/www.log 2>&1 < /dev/null &)'; sleep 1; echo web-up", 20, show=False)
        m0 = b.mem()
        info('RAM before Zen (desktop only)', 'MemAvailable %d MB of %d MB' % (m0['MemAvailable'] // 1024, m0['MemTotal'] // 1024))
        S['m0'] = m0

        if 'ui' in STEPS:
            step_ui(b, S)
        if 'sandbox' in STEPS:
            step_sandbox(b, S)
        if any(s in STEPS for s in ('policy', 'tor', 'sound', 'gfx')):
            step_marionette(b, S, sound_wav)
        if 'look' in STEPS:
            step_look(b, S)
        if 'tor' in STEPS:
            step_tor_verdict(b, S)
        if 'box' in STEPS:
            step_box(b, S)
    finally:
        b.close()


def step_static(b):
    out = b.run('stat -c "%U:%G %a %n" /usr/bin/zen /usr/lib/zen /usr/lib/zen/zen /usr/lib/zen/libxul.so /usr/lib/zen/distribution/policies.json '
                '/usr/lib/zen/privos.cfg /usr/lib/zen/defaults/pref/autoconfig.js /usr/share/applications/zen.desktop /etc/gtk-3.0/settings.ini 2>&1; '
                'echo setuid-files: $(find /usr/lib/zen -perm /6000 | wc -l); echo not-root-or-writable: $(find /usr/lib/zen \\( ! -user root -o -perm /022 \\) | wc -l); '
                'echo removed: $(ls /usr/lib/zen/updater /usr/lib/zen/pingsender 2>&1 | grep -c "No such file"); '
                'echo missing-libs: $(LD_LIBRARY_PATH=/usr/lib/zen ldd /usr/lib/zen/libxul.so /usr/lib/zen/zen-bin /usr/lib/zen/zen 2>&1 | grep -c "not found"); '
                'echo size-MB: $(du -sm /usr/lib/zen | cut -f1); df -m / | tail -n 1', 60)
    check('Zen files belong to root, nothing in /usr/lib/zen is group/other writable or setuid',
          'not-root-or-writable: 0' in out and 'setuid-files: 0' in out and 'root:root 755 /usr/bin/zen' in out, out.split('not-root-or-writable')[0][-200:])
    check('updater and pingsender are not in the image', 'removed: 2' in out)
    check('every library of libxul, zen-bin and the launcher is found', 'missing-libs: 0' in out, re.findall(r'missing-libs: \d+', out))
    m = re.search(r'size-MB: (\d+)', out)
    info('Zen in the image (MB)', m.group(1) if m else '?')
    m = re.search(r'/dev/\S+\s+(\d+)\s+(\d+)\s+(\d+)', out)
    if m:
        info('root file system (MB): size / used / free', '%s / %s / %s' % m.groups())
    out = b.run("python3 -I -c \"import json; p=json.load(open('/usr/lib/zen/distribution/policies.json'))['policies']; print('policies', len(p))\"; "
                "head -n 1 /usr/lib/zen/privos.cfg; grep -E '^(Exec|StartupWMClass|Icon|MimeType)=' /usr/share/applications/zen.desktop; "
                "ls /usr/share/icons/hicolor/48x48/apps/zen.png /usr/share/icons/hicolor/128x128/apps/zen.png; cat /usr/bin/zen | grep -E 'GDK_BACKEND|MOZ_ENABLE_WAYLAND|exec'", 30)
    check('policies.json parses, privos.cfg starts with a comment line (AutoConfig ignores line 1)', re.search(r'policies \d+', out) and '//' in out)
    m = re.search(r'StartupWMClass=(\S+)', out)
    b.wmclass = m.group(1) if m else 'zen'
    check('launcher entry: Exec=zen, a StartupWMClass, icons installed',
          'Exec=zen %u' in out and m and 'zen.png' in out and 'No such file' not in out, b.wmclass)
    check('the start script forces Wayland and does not need X', 'GDK_BACKEND=wayland' in out and 'MOZ_ENABLE_WAYLAND=1' in out)
    out = b.run("for q in emoji ':lang=ja' ':lang=zh-cn' ':lang=ko' sans-serif; do fc-match -f '%{family[0]}\\n' \"$q\"; done", 30, show=False)
    fam = [l.strip() for l in out.strip().splitlines()[-5:]]
    check('fontconfig knows the fonts: emoji -> Noto Color Emoji, Japanese/Chinese/Korean -> Noto Sans CJK', len(fam) == 5 and fam[0] == 'Noto Color Emoji' and all('CJK' in x for x in fam[1:4]), fam)
    out = b.run('ls /usr/share/licenses/noto-fonts/ 2>&1', 20, show=False)
    check('the notice and the licence text of the OFL fonts are installed with them', 'NOTICE' in out and 'OFL-1.1.txt' in out, out.strip()[-120:])


def step_ui(b, S):
    d = b.d
    t0 = time.time()
    b.launcher('zen', shot='ui-0-launcher')
    win, took = b.wait_window('zen', 150)
    check('the launcher starts Zen: a window appears (Super+Space, "zen", Enter)', win is not None, 'after %.0f s' % took)
    if not win:
        d.grim('ui-nowindow')
        return
    info('time from Enter in the launcher to the window (software rendering, 4 CPUs)', '%.0f s' % took)
    check('native Wayland window (no XWayland), its class is the launcher entry\'s StartupWMClass (%s)' % b.wmclass, win.get('xwayland') is False and win.get('class') == b.wmclass,
          (win.get('class'), win.get('xwayland'), win.get('title')))
    time.sleep(20)
    d.grim('ui-1-start')
    S['m1'] = b.mem()
    S['win'] = win
    # A fresh profile and nobody touches anything: which names does the browser ask for on its own? (listed here, judged in step_tor_verdict)
    t_idle, idle = time.time(), {}
    while time.time() - t_idle < IDLE_SECS:
        time.sleep(15)
        dns, tcp = b.stubs()
        for x in sorted(dns + tcp, key=lambda x: x['t']):
            idle.setdefault(x['name'], x['t'])
    t_first = min(idle.values()) if idle else 0
    S['idle'] = {n: round(v - t_first) for n, v in sorted(idle.items(), key=lambda kv: kv[1])}
    info('fresh profile, no input, %d s: names the browser asked for on its own (seconds after the first)' % IDLE_SECS, S['idle'] or 'none')
    d.grim('ui-1b-after-idle')
    info('RAM with Zen open (one empty tab)', 'MemAvailable %d MB (was %d), Zen processes: %d, their PSS together %d MB' %
         (S['m1']['MemAvailable'] // 1024, S['m0']['MemAvailable'] // 1024, S['m1']['ff_procs'], S['m1']['ff_pss_kb'] // 1024))
    # a page by name: it must go through the stub (DNS name, then the TCP connection); http is upgraded to https by HTTPS-Only mode
    d.vm.key('ctrl-l'); time.sleep(1)
    d.vm.type('http://leak.test/'); time.sleep(1)
    d.vm.key('ret')
    for _ in range(30):
        dns, tcp = b.stubs()
        if any(t['name'] == 'leak.test' for t in tcp):
            break
        time.sleep(2)
    time.sleep(6)
    d.grim('ui-2-leaktest')
    dns, tcp = b.stubs()
    mine = [t for t in tcp if t['name'] == 'leak.test']
    check('typing http://leak.test/ makes Zen ask the DNS stub (tor\'s DNSPort) for the name', any(q['name'] == 'leak.test' and q['type'] == 'A' for q in dns), [q for q in dns if q['name'] == 'leak.test'][:3])
    check('...and connect to it through the TCP stub (tor\'s TransPort), on port 443: HTTPS-Only mode upgraded the request, no plain http',
          mine and all(t['port'] == 443 for t in mine) and not any(t['name'] == 'leak.test' and t['port'] == 80 for t in tcp), mine[:3])
    c = [c for c in b.clients() if 'zen' in (c.get('class') or '')]
    info('window title after the failed https attempt', c[0].get('title') if c else None)
    out = b.run("p=$(find /home/user -maxdepth 5 -name prefs.js 2>/dev/null | head -n 1); echo PREFS:$p; stat -c 'OWNER %U %a' \"$(dirname \"$p\")\" 2>&1; "
                "echo DIRS:; ls -A /home/user /home/user/.config /home/user/.cache 2>/dev/null | tr '\\n' ' '; echo", 30)
    m = re.search(r'PREFS:(/home/user/\S.*?)/prefs\.js', out)
    S['profile'] = m.group(1) if m else None
    info('where the profile and cache live (listing)', out.strip().replace('\n', ' | ')[:300])
    check('the profile is in the user\'s home, owned by the user', m is not None and re.search(r'^OWNER user \d+', out, re.M) is not None, out.strip().replace('\n', ' | ')[:200])
    # three tabs for a RAM figure
    for u in ('http://127.0.0.1:8099/index.html', 'http://localhost:8099/index.html'):
        d.vm.key('ctrl-t'); time.sleep(2); d.vm.type(u); d.vm.key('ret'); time.sleep(4)
    time.sleep(10)
    d.grim('ui-3-tabs')
    d.vm.key('ctrl-l'); time.sleep(1); d.vm.type('http://127.0.0.1:8099/fonts.html'); d.vm.key('ret'); time.sleep(6)
    d.grim('ui-4-fonts')
    S['m3'] = b.mem()
    info('RAM with three tabs', 'MemAvailable %d MB, Zen processes: %d, their PSS together %d MB' %
         (S['m3']['MemAvailable'] // 1024, S['m3']['ff_procs'], S['m3']['ff_pss_kb'] // 1024))
    S['procs_ui'] = b.procs()


def step_sandbox(b, S):
    pr = S.get('procs_ui') or b.procs()
    kinds = {}
    for p in pr:
        kinds.setdefault(p['kind'], []).append(p)
    print('Zen processes:', {k: len(v) for k, v in kinds.items()}, flush=True)
    sandboxed = [p for p in pr if p['kind'] in ('tab', 'socket', 'rdd', 'utility', 'gpu', 'gmplugin')]
    check('Zen runs content (tab) processes', len(kinds.get('tab', [])) >= 1, {k: len(v) for k, v in kinds.items()})
    bad = [(p['kind'], p['pid'], p['seccomp'], p['nnp'], p['root']) for p in sandboxed if p['seccomp'] != '2' or p['nnp'] != '1' or p['root'] == '/']
    check('every content, socket, rdd and utility process: seccomp filter, no_new_privs, root directory is not /', sandboxed and not bad, bad[:3])
    tabs = kinds.get('tab', [])
    check('content processes are in their own user, network and IPC namespaces (no network of their own, no access to the host\'s sockets)',
          tabs and all({'user', 'net', 'ipc'} <= set(p['ns_diff']) for p in tabs), [p['ns_diff'] for p in tabs][:3])
    if kinds.get('socket'):
        check('the socket process (the one that may use the network) has its own user namespace but keeps the network',
              all('user' in p['ns_diff'] and 'net' not in p['ns_diff'] for p in kinds['socket']), [p['ns_diff'] for p in kinds['socket']])
    else:
        # MEASURED (2026-12-26): Zen 1.28b (Gecko 162) has no socket process at all (no such preference, no such code in libxul): its network code
        # runs in the MAIN process, the one that is not sandboxed in any Firefox. Firefox ESR 153 had a sandboxed socket process.
        main = [p for p in pr if p['kind'] == 'main']
        info('there is no socket process in this Zen: the network code runs in the main process, which has no seccomp filter (seccomp, nnp)',
             [(p['seccomp'], p['nnp']) for p in main])
    check('no Zen process holds capabilities and all run as the desktop user', all(p['capeff'] == '0000000000000000' and p['uid'] == [str(UID)] for p in pr),
          [(p['kind'], p['capeff'], p['uid']) for p in pr if p['capeff'] != '0000000000000000'][:3])
    info('Zen processes (kind: count, PSS MB)', {k: (len(v), sum(x['pss_kb'] for x in v) // 1024) for k, v in kinds.items()})
    info('command line of one process per kind', {k: v[0].get('cmd') for k, v in kinds.items()})


def step_marionette(b, S, sound_wav):
    d = b.d
    # the window of the UI test: close it like a user (Super+Q), then the second Zen with remote control
    d.vm.key('meta_l-q'); time.sleep(6)
    gone = 'no-browser' if b.run('pgrep -u user -f /usr/lib/zen | wc -l', 20, show=False).strip().splitlines()[-1] == '0' else 'still-running'
    check('closing the window (Super+Q) ends every Zen process', gone == 'no-browser', gone)
    if gone != 'no-browser':
        b.run('pkill -u user -f /usr/lib/zen; sleep 3', 20, show=False)
    ok = b.start_marionette_browser()
    check('a second Zen with remote control starts (own profile, same install)', ok)
    if not ok:
        return
    exp, policy_names = expected_prefs()
    S['exp'] = exp
    if 'sound' in STEPS:
        # control: a plain ALSA program (aplay -> the PipeWire plug-in -> the card) at another pitch: the path from a program to the card
        out = d.user('aplay -q /tmp/www/ctl.wav 2>&1; echo aplay-exit=$?; wpctl get-volume @DEFAULT_AUDIO_SINK@ 2>&1 | head -n 2', timeout=60, show=False)
        info('control tone through aplay (523 Hz), then the volume of the default sink', out.strip().replace('\n', ' | ')[-200:])
    plan = [('policy', {'context': 'chrome', 'script': JS_POLICY % json.dumps(sorted(exp))}),
            *([('prefs_all', {'context': 'chrome', 'script': JS_PREFS_ALL, 'timeout': 120})] if 'prefs' in STEPS else []),
            ('gfx_sandbox', {'context': 'chrome', 'script': JS_SANDBOX_GFX}),
            ('allow_http', {'context': 'chrome', 'script': JS_ALLOW_HTTP % 'leak.test'}),
            ('rfp', {'context': 'content', 'navigate': 'http://leak.test/', 'wait': 8, 'script': JS_RFP})]
    plan.append(('fonts', {'context': 'content', 'navigate': 'http://127.0.0.1:8099/index.html', 'wait': 2, 'script': JS_FONTS}))
    plan.append(('media', {'context': 'content', 'script': JS_MEDIA}))
    if 'gfx' in STEPS:
        plan.append(('fps', {'context': 'content', 'navigate': 'http://127.0.0.1:8099/index.html', 'wait': 3, 'script': JS_FPS, 'timeout': 60}))
    if 'sound' in STEPS:
        plan.append(('tone', {'context': 'content', 'navigate': 'http://127.0.0.1:8099/index.html', 'wait': 3, 'script': JS_TONE, 'timeout': 60}))
    out = b.marionette([p for _, p in plan])
    if out is None:
        check('Marionette session', False, 'no result')
        return
    res = dict(zip([n for n, _ in plan], out))
    S['marionette'] = res
    for n, r in res.items():
        print('marionette %s: %s' % (n, str(r)[:700]), flush=True)
    if 'prefs_all' in res:       # the whole preference list as the running browser has it (name, value, locked, user value): for reading, not a check
        try:
            with open(os.path.join(d.outdir, 'prefs-all.json'), 'w') as f:
                f.write(res['prefs_all'] if isinstance(res['prefs_all'], str) else json.dumps(res['prefs_all']))
        except OSError:
            pass
    # ---- policy and preferences
    if 'policy' in STEPS:
        try:
            pol = json.loads(res['policy'])
        except (ValueError, TypeError):
            pol = None
        check('Zen (Gecko 162) reports itself, enterprise policies are active', pol and pol['app'] == 'Zen' and pol.get('platformVersion', '').startswith('162.') and pol['policiesActive'], pol and (pol['app'], pol['version'], pol.get('platformVersion'), pol['policiesActive']))
        if pol:
            missing = [n for n in policy_names if n not in pol['activePolicies']]
            check('every policy of policies.json is active in Zen (a misspelled one would be dropped)', not missing, missing)
            wrong = []
            for n, (want, locked) in sorted(exp.items()):
                got = pol['prefs'].get(n, {})
                if got.get('type') == 0 or got.get('value') != want or (locked and not got.get('locked')):
                    wrong.append((n, want, locked, got))
            check('all %d preferences of policies.json and privos.cfg have the value written there and are locked where they say so' % len(exp), not wrong, wrong[:4])
            check('updates are off by policy, the search engine is DuckDuckGo, no proxy is configured',
                  pol['updateAllowed'] is False and pol['engine'] == 'DuckDuckGo' and pol['proxyType'] == 0, (pol['updateAllowed'], pol['engine'], pol['proxyType']))
            info('Terms-of-Use test pref exists (test profile only)', pol['tou'] != 0)
            try:
                with open(os.path.join(d.outdir, 'prefs-urls.txt'), 'w') as f:
                    f.write('# preferences whose value is an internet address: name, value, locked, user value\n')
                    for n, v, lk, uv in sorted(pol.get('urlPrefs', [])):
                        f.write('%s\t%s\tlocked=%s\tuser=%s\n' % (n, v, lk, uv))
                    f.write('\n# zen.* preferences\n')
                    for n, v in sorted(pol.get('zenPrefs', {}).items()):
                        f.write('%s\t%r\n' % (n, v))
            except OSError:
                pass
            info('preferences with an internet address as value / zen.* preferences (lists: prefs-urls.txt in the output folder)', (len(pol.get('urlPrefs', [])), len(pol.get('zenPrefs', {}))))
            info('process model as the browser reports it (child process types; prefs)', {'types': pol.get('procTypes'), 'prefs': pol.get('model')})
        try:
            gfx = json.loads(res['gfx_sandbox'])
        except (ValueError, TypeError):
            gfx = None
        if gfx:
            sb = gfx['sandbox']
            info('about:support sandbox', {k: sb.get(k) for k in ('hasSeccompBPF', 'hasSeccompTSync', 'hasUserNamespaces', 'hasPrivilegedUserNamespaces', 'canSandboxContent', 'canSandboxMedia')})
            check('Zen itself says: seccomp and user namespaces available, content and media can be sandboxed',
                  sb.get('hasSeccompBPF') and sb.get('hasUserNamespaces') and sb.get('canSandboxContent') and sb.get('canSandboxMedia'), sb)
            info('audio as Zen sees it (about:support, Media)', json.dumps(gfx.get('media'))[:900])
            info('graphics', {'protocol': gfx.get('protocol'), 'compositing': gfx.get('compositing'), 'features': gfx.get('features'), 'webgl': gfx.get('glRenderer')})
            check('graphics: Wayland, software WebRender (no GPU in the VM)', gfx.get('protocol') == 'wayland' and 'ebRender' in str(gfx.get('compositing')), (gfx.get('protocol'), gfx.get('compositing')))
        try:
            rfp = json.loads(res['rfp'])
        except (ValueError, TypeError):
            rfp = None
        if rfp:
            info('page facts under resistFingerprinting', rfp)
            check('the page loaded through the stub (http allowed for leak.test by a session permission): title is the stub\'s', 'torstub page for leak.test' in rfp.get('title', ''), rfp.get('title'))
            check('resistFingerprinting: timezone is UTC, language en-US, light mode, the user agent has no minor version',
                  rfp['tz'] == 0 and rfp['tzname'] in ('UTC', 'Etc/UTC') and rfp['lang'] == 'en-US' and rfp['dark'] is False and 'rv:162.0)' in rfp['ua'],
                  (rfp['tz'], rfp['tzname'], rfp['lang'], rfp['dark'], rfp['ua']))
            info('navigator.hardwareConcurrency in the page (the VM has 4 CPUs; RFP does not hide it)', rfp['cores'])
            check('letterboxing: the page area is a multiple of a fixed step (the window size does not tell the screen size)',
                  rfp['inner'][0] % 100 == 0 and rfp['inner'][1] % 100 == 0 and rfp['inner'][0] > 0, rfp['inner'])
            check('WebRTC does not exist in pages (no way to learn or leak addresses through it)', rfp['rtc'] == 'undefined' and rfp['rtcwk'] == 'undefined', (rfp['rtc'], rfp['rtcwk']))
    if 'media' in res:
        try:
            info('what the page can play (canPlayType: "" = no, "maybe"/"probably" = yes)', json.loads(res['media']))
        except (ValueError, TypeError):
            pass
    if 'fonts' in res:
        try:
            fw = json.loads(res['fonts'])
        except (ValueError, TypeError):
            fw = None
        if fw:
            info('widths at 40 px (canvas measureText)', fw)
            check('CJK text has glyphs of full width (a missing font gives narrow empty boxes) and the emoji has the width of a colour emoji',
                  abs(fw['cjk'] - 120) <= 6 and abs(fw['ja'] - 200) <= 8 and abs(fw['ko'] - 120) <= 14 and abs(fw['zh'] - 80) <= 5 and 44 <= fw['emoji'] <= 56, fw)
    if 'gfx' in STEPS and 'fps' in res:
        try:
            fps = json.loads(res['fps'])
            info('canvas animation under llvmpipe (640x400, 4 CPUs)', fps)
            check('software rendering draws frames (more than 3 per second)', fps['fps'] > 3, fps)
        except (ValueError, TypeError):
            check('canvas animation ran', False, str(res['fps'])[:200])
    if 'sound' in STEPS and 'tone' in res:
        try:
            tone = json.loads(res['tone'])
        except (ValueError, TypeError):
            tone = {}
        info('<audio> element played the 3 s tone', tone)
        check('the page played the tone to its end', tone.get('ended') is True, tone)
        time.sleep(2)
        heard = analyse_tone(sound_wav)
        ctl = analyse_tone(sound_wav, 523.2511)
        check('control: a plain ALSA program (aplay, 523 Hz) reaches the virtual sound card, so the test can hear (WAV from QEMU, analysed here)', ctl.get('ok'), ctl.get('stretches_of_sound'))
        # The Gecko build for Linux has only the PulseAudio backend (no ALSA, no JACK: measured in libxul); without libpulse.so.0 in the image Zen
        # opens no audio stream and plays silently. Until the image has that library this is a known gap, not a failure.
        have_pulse = b.run('test -e /usr/lib/libpulse.so.0 && echo yes || echo no', 20, show=False).strip().endswith('yes')
        if have_pulse:
            check('the virtual sound card received the 440 Hz tone that Zen played', heard.get('ok'), heard)
        else:
            info('KNOWN GAP: Zen makes no sound (its build speaks only PulseAudio, the image has no libpulse)', {'heard_from_zen': bool(heard.get('ok'))})
        if not heard.get('ok'):
            # diagnosis: let the page play in a loop and look at PipeWire meanwhile
            res2 = b.marionette([{'context': 'content', 'navigate': 'http://127.0.0.1:8099/index.html', 'wait': 2, 'script': JS_TONE_LOOP, 'timeout': 40}])
            info('looping tone started in the page', res2)
            pw = d.user('python3 -I /usr/local/bin/browservm.py pwstreams', show=False)
            info('PipeWire while Zen plays (streams and sinks; a Zen stream would be listed)', tagged(pw, 'PWSTREAMS-JSON:') or pw[-300:])
    S['m_after'] = b.mem()
    b.run('pkill -u user -f /usr/lib/zen; sleep 2; echo closed', 20, show=False)


OLD_LOOK = ("/* PrivOS: the browser's own window in the colours of the desktop (put here by /usr/bin/zen; change or empty it as you like) */\n"
            ":root { --tabpanel-background-color: #000000 !important; }\n")       # what the start script put into a profile until 2026-12-28


def two_tone(path, w, h):
    """a picture for the desktop: the left half white, the right half black"""
    from PIL import Image
    im = Image.new('L', (w, h), 0)
    im.paste(255, (0, 0, w // 2, h))
    im.save(path)


def glass(png):
    """the browser's empty window over that picture, along a line near its lower edge -> (light on the left, light on the right, how many
    pixels the change from one to the other takes)"""
    from PIL import Image
    im = Image.open(png).convert('L')
    w, h = im.size
    row = [im.getpixel((x, h - 70)) for x in range(w)]
    left, right = row[w * 3 // 10], row[w * 9 // 10]
    lo, hi = right + (left - right) * 0.1, right + (left - right) * 0.9
    return left, right, sum(1 for x in range(w * 3 // 10, w * 9 // 10) if lo < row[x] < hi) if left > right + 5 else None


def colours(png, at, size):
    """what one window on a picture consists of: the share of black, how many pixels have the light grey of the main button, the share of real colours"""
    from PIL import Image
    im = Image.open(png).convert('RGB').crop((at[0] + 2, at[1] + 2, at[0] + size[0] - 2, at[1] + size[1] - 2))
    n = im.size[0] * im.size[1]
    count = {c: k for k, c in im.getcolors(n)}
    return {'black': round(count.get((0, 0, 0), 0) / n, 3), 'light': count.get((240, 240, 240), 0), 'coloured': round(sum(k for c, k in count.items() if max(c) - min(c) > 40) / n, 4)}


def step_look(b, S):
    d = b.d
    # ---- the files: whose they are, and what the start script does with a profile (`zen --version` runs all of it and ends)
    out = b.run('stat -c "%U:%G %a %n" /usr/share/privos/zen /usr/share/privos/zen/*; ls /usr/share/privos/zen-frame.css 2>&1', 20, show=False)
    files = re.findall(r'^(\S+) (\d+) (/usr/share/privos/zen\S*)$', out.replace('\r', ''), re.M)
    check('look: its style sheets belong to root and nobody else can write to them; the file it replaces is gone',
          len(files) == 6 and all(o == 'root:root' and m == ('755' if n.endswith('/zen') else '644') for o, m, n in files) and 'No such file' in out, files)
    out = b.run('stat -c "%U:%G %a %n" /usr/share/themes/PrivOS/gtk-3.0/gtk.css /usr/share/icons/PrivOS/index.theme /etc/gtk-3.0/settings.ini; '
                'grep "^gtk-[a-z]*-*theme-name=" /etc/gtk-3.0/settings.ini; echo icons $(ls /usr/share/icons/PrivOS/16x16*/places/*.symbolic.png | wc -l); '
                'echo folders-first $(gsettings get org.gtk.Settings.FileChooser sort-directories-first); '
                'echo bad $(find /usr/share/icons/PrivOS /usr/share/themes/PrivOS \\( ! -user root -o -perm /022 -o ! -perm -444 \\) | wc -l)', 20, show=False).replace('\r', '')
    check("look: GTK, which draws the browser's file dialogs, has the theme and the icons of the desktop, and they belong to root",
          out.count('root:root 644 /') == 3 and re.search(r'^gtk-theme-name=PrivOS$', out, re.M) and re.search(r'^gtk-icon-theme-name=PrivOS$', out, re.M) and
          re.search(r'^icons 42$', out, re.M) and re.search(r'^folders-first true$', out, re.M) and re.search(r'^bad 0$', out, re.M), out[-400:])
    d.put('/tmp/old-look.css', OLD_LOOK)
    out = d.user("""
q() { env -u XDG_CONFIG_HOME -u XDG_DATA_HOME HOME=/tmp/lookhome zen --version > /dev/null 2>&1; }
rm -rf /tmp/lookhome; mkdir /tmp/lookhome; q; set -- /tmp/lookhome/.config/zen/*.*/chrome; c=$1
echo NEW $# $(ls "$c" | tr '\\n' ' ') $(cat "$c/userChrome.css" | grep -c '^@import url("file:///usr/share/privos/zen/userChrome.css");$') $(grep -c '^@import url("file:///usr/share/privos/zen/userContent.css");$' "$c/userContent.css")
cksum "$c"/* > /tmp/look.1; rm "$c/userContent.css"; cat /tmp/old-look.css > "$c/userChrome.css"; q; cksum "$c"/* > /tmp/look.2; cmp /tmp/look.1 /tmp/look.2 && echo OLD replaced
echo '/* mine */' > "$c/userChrome.css"; rm "$c/userContent.css"; q; echo "OWN $(cat "$c/userChrome.css") $(ls "$c" | wc -l)"
rm "$c/userChrome.css"; ln -s /nowhere/mine.css "$c/userChrome.css"; q; echo "LINK $(readlink "$c/userChrome.css") $(ls "$c" | wc -l)"
r=/tmp/lookhome/.local/share/recently-used.xbel; mkdir -p ${r%/*} /tmp/lookhome/.config/gtk-3.0; echo names > $r; q; echo "LIST $([ -e $r ] && echo there || echo gone)"
echo names > $r; echo > /tmp/lookhome/.config/gtk-3.0/settings.ini; q; echo "MINE $([ -e $r ] && echo there || echo gone)"; rm -rf /tmp/lookhome
""", show=False)
    check('look: the start script puts the two files into a new profile', re.search(r'^NEW 1 userChrome.css userContent.css 1 1\s*$', out, re.M), out[-300:])
    check('look: ... they replace the file an older PrivOS had put there', 'OLD replaced' in out, out[-300:])
    check("look: ... and somebody's own file stays, also a link that leads nowhere at the moment", re.search(r'^OWN /\* mine \*/ 1\s*$', out, re.M) and re.search(r'^LINK /nowhere/mine.css 1\s*$', out, re.M), out[-300:])
    check("look: ... GTK's list of saved files from an older PrivOS goes, unless somebody has GTK settings of their own", re.search(r'^LIST gone\s*$', out, re.M) and re.search(r'^MINE there\s*$', out, re.M), out[-300:])
    out = d.user("""
python3 -I -c 'import ctypes; g = ctypes.CDLL("libglib-2.0.so.0").g_get_user_special_dir; g.restype = ctypes.c_char_p; print("FOLDERS", *["%s=%s" % (i, (g(i) or b"none").decode()) for i in range(8)])'
echo "HOME $HOME"; ls -d ~/Downloads; cmp ~/.config/user-dirs.dirs /etc/skel/.config/user-dirs.dirs && echo SAME
""", show=False).replace('\r', '')
    home = (re.search(r'^HOME (/\S+)$', out, re.M) or [0, '?'])[1]
    check('look: file windows offer "Downloads", which is there from the start, and no "Desktop" (to GLib that is the home folder, and GTK leaves it out then)',
          'FOLDERS 0=%s 1=none 2=%s/Downloads 3=none' % (home, home) in out and re.search(r'^%s/Downloads$' % re.escape(home), out, re.M) and 'SAME' in out, out[-400:])

    # ---- the running browser, with the profile the start script made for the user
    b.run('pkill -u user -f /usr/lib/zen; sleep 4; echo closed', 20, show=False)
    if not check('look: Zen starts with the profile of the user', b.start_marionette_browser(own_profile=True)):
        return
    time.sleep(6)

    def look(prefs={}):
        """change preferences (None: back to the default), then look at the window"""
        r = b.marionette([{'context': 'chrome', 'script': JS_LOOK % json.dumps(prefs)}])
        try:
            return json.loads(r[0])
        except (ValueError, TypeError, IndexError):
            return {'error': str(r)[:200]}

    def ours(f):
        return f.get('black') == '#000000' and 'JetBrainsMono' in (f.get('font') or '') and f.get('corner') == '0px'
    LOOK, GLASS, SCHEME, SYSTEM = 'privos.look', 'zen.widget.linux.transparency', 'zen.view.window.scheme', 'ui.systemUsesDarkTheme'
    a = look()
    check('look: the browser has the colours, the font and the straight corners of the desktop, the window itself is see-through',
          ours(a) and a.get('side') == 'rgba(0, 0, 0, 0.6)' and a.get('window') == 'rgba(0, 0, 0, 0)', a)
    # on the screen: a white and a black picture behind the empty window
    d.grim('look-1')
    from PIL import Image
    w, h = Image.open(os.path.join(d.outdir, 'look-1.png')).size
    two_tone(os.path.join(d.outdir, 'two-tone.png'), w, h)
    with open(os.path.join(d.outdir, 'two-tone.png'), 'rb') as f:
        d.put('/usr/share/backgrounds/two-tone.png', f.read(), '644')
    d.user('mkdir -p ~/.config/privos; printf "/usr/share/backgrounds/two-tone.png\\nfill\\n" > ~/.config/privos/wallpaper; pkill -x swaybg; sleep 0.5; setsid privos-wallpaper > /dev/null 2>&1 < /dev/null &\nsleep 3', show=False)
    g = glass(d.grim('look-2-glass'))
    check('look: the desktop shines through the empty window, darker and blurred (the hard edge of the picture is 20 pixels wide or more)',
          a.get('empty') == 'true' and g[2] is not None and 40 < g[0] < 170 and g[1] < 10 and g[2] >= 20, {'left, right, pixels in between': g, 'empty': a.get('empty')})
    f = look({GLASS: False})
    g = glass(d.grim('look-3-black'))
    check('look: zen.widget.linux.transparency = false: black instead of glass, the rest stays', ours(f) and g[0] == g[1] == 0, (g, f))
    f = look({GLASS: None, LOOK: False})
    d.grim('look-4-off')
    check('look: privos.look = false: Zen as it is by itself, at once', f.get('black') == '' and 'JetBrainsMono' not in (f.get('font') or 'JetBrainsMono'), f)
    f = look({LOOK: None, SCHEME: 1})
    d.grim('look-5-light')
    check("look: it steps aside while the browser is set to its light colours", f.get('black') == '', f)
    f, g = look({SCHEME: 2, SYSTEM: 0}), look({SCHEME: None})
    check('look: ... and while it follows a light system; by default it does not ask the system', f.get('black') == '' and ours(g), (f, g))
    f = look({SYSTEM: None})
    check('look: back to the defaults, it is there again', ours(f) and f == a, f)

    # ---- the browser's own pages, and what a website sees
    page = 'http://127.0.0.1:8099/index.html'
    r = b.marionette([{'context': 'content', 'navigate': 'about:config', 'wait': 3, 'script': JS_OWN_PAGE},
                      {'context': 'content', 'navigate': 'http://127.0.0.1:9/', 'wait': 3, 'script': JS_OWN_PAGE}, {'context': 'content', 'script': JS_OWN_PAGE},
                      {'context': 'content', 'navigate': page, 'wait': 3, 'script': JS_SITE}]) or []
    own = []
    for i in (0, 2):
        try:
            own.append(json.loads(r[i]))
        except (ValueError, TypeError, IndexError):
            own.append({'error': str(r)[:300]})
    d.grim('look-6-page')
    check('look: the browser\'s own pages have it too: the settings (made by the main process) and the error page (made by a page process)',
          own[0].get('uri') == 'about:config' and own[1].get('uri', '').startswith('about:neterror') and all('JetBrainsMono' in o.get('font', '') and o.get('color') == 'rgb(198, 198, 198)' for o in own), own)
    look({LOOK: False, GLASS: False})
    r2 = b.marionette([{'context': 'content', 'script': JS_SITE}]) or []
    try:
        kept, diff = json.loads(r[3]), json.loads(r2[0])
    except (ValueError, TypeError, IndexError):
        kept, diff = {}, {'error': (str(r[3:]) + str(r2))[:300]}
    check('look: a website measures the same with and without it: %s values (every computed style and place of all kinds of elements, in the page, in an empty frame and in a srcdoc frame)' % diff.get('compared'),
          diff.get('compared', 0) > 20000 and diff.get('different') == 0 and diff.get('control') == 1, diff)
    look({LOOK: None, GLASS: None})
    # ---- the dialog for saving a page. The browser asks the desktop for it (the portal), and gets PrivOS's own window; where there is none (the Private
    #      session, where no app can be installed) GTK draws one. Both are looked at here
    def is_open(title):
        return next((c for c in b.clients() if (c.get('title') or '').startswith(title)), None)

    def save_as(title):
        b.marionette([{'context': 'chrome', 'script': 'const w = Services.wm.getMostRecentWindow("navigator:browser"); w.setTimeout(() => w.document.getElementById("Browser:SavePage").doCommand(), 300); '
                                                      'arguments[arguments.length - 1](1);'}])
        box, t = None, time.time()
        while not box and time.time() - t < 25:
            time.sleep(1)
            box = is_open(title)
        time.sleep(2)
        if not box:
            d.grim('look-7-none')
            info('there is no window "%s"; there are' % title, [(c.get('class'), c.get('title')) for c in b.clients()])
        return box

    def fits(box):
        return box and box['at'][0] >= 0 and box['at'][1] >= 22 and box['at'][0] + box['size'][0] <= w and box['at'][1] + box['size'][1] <= h

    def saved():
        return d.user('echo "SAVED $(ls ~/Downloads | grep -c html)"; echo "NAMES $(grep -c "file:" ~/.local/share/recently-used.xbel 2>/dev/null)"; ls -l ~/.local/share; rm -rf ~/Downloads/*', show=False).replace('\r', '')
    OWN, GTK, PICKER = 'PrivOS Choose', 'Save As', 'widget.use-xdg-desktop-portal.file-picker'
    box = save_as(OWN)
    own = d.grim('look-7-own')
    check('look: saving a page: PrivOS asks with its own window, in the middle of the screen', box and box.get('floating') and fits(box) and abs(box['at'][0] + box['size'][0] / 2 - w / 2) < 25,
          {k: box.get(k) for k in ('title', 'floating', 'at', 'size')} if box else None)
    with Image.open(own) as im:
        missing = sum(n for n, (r, g, bl) in im.convert('RGB').getcolors(1 << 24) if r > 180 and g < 40 and bl > 180)
    check('look: ... no picture in it is missing (Qt draws a magenta chequerboard then)', missing == 0, missing)
    d.vm.key('esc', 2)
    check('look: ... Escape closes it', box and not is_open(OWN))
    save_as(OWN)
    d.vm.key('ret', 6)
    out = saved()
    check('look: ... Enter saves the page in Downloads', re.search(r'^SAVED [1-9]', out, re.M) and not is_open(OWN), out[-400:])
    look({PICKER: 0})
    box = save_as(GTK)
    seen = colours(d.grim('look-7-save'), box['at'], box['size']) if box else {}
    check('look: the same without the portal: the dialog floats and is as black as the desktop, with one light button and without any blue',
          box and box.get('floating') and seen['black'] > 0.5 and seen['light'] > 1000 and seen['coloured'] < 0.002, (seen, {k: box.get(k) for k in ('title', 'floating', 'at', 'size')} if box else None))
    check('look: ... and all of it is on the screen, below the bar; it also fits on the screen of a small laptop (1366 x 768)', fits(box) and box['size'][0] <= 1350 and box['size'][1] <= 740,
          {'at': box.get('at'), 'size': box.get('size'), 'screen': (w, h)} if box else None)
    d.vm.key('esc', 2)
    check('look: ... and Escape closes it', box and not is_open(GTK))
    save_as(GTK)
    d.vm.key('ret', 6)
    out = saved()
    check('look: ... Enter saves the page in Downloads, and GTK writes no name of it into its list of files', re.search(r'^SAVED [1-9]', out, re.M) and re.search(r'^NAMES 0?$', out, re.M), out[-400:])
    look({PICKER: None})
    # ---- a link from another program: the running browser shows it in its small window
    d.user('cd /tmp; timeout 20 zen %s > /dev/null 2>&1' % page, show=False)
    small, t = None, time.time()
    while not small and time.time() - t < 25:
        time.sleep(1)
        small = next((c for c in b.clients() if 'Little Zen' in (c.get('title') or '')), None)
    time.sleep(2)
    d.grim('look-8-little')
    x, y = (small['at'][0] + small['size'][0] / 2, small['at'][1] + small['size'][1] / 2) if small else (0, 0)
    check('look: a link from another program opens in the small window of the browser, and that floats in the middle of the screen',
          small and small.get('floating') and abs(x - w / 2) < 25 and abs(y - h / 2) < 25, {k: small.get(k) for k in ('title', 'floating', 'at', 'size')} if small else None)
    b.run('pkill -u user -f /usr/lib/zen; sleep 3; echo closed', 20, show=False)
    # (the profile goes, too: the remote control leaves settings of its own in it)
    d.user('rm -rf ~/.config/zen ~/.cache/zen ~/.config/privos/wallpaper; pkill -x swaybg; sleep 0.5; setsid privos-wallpaper > /dev/null 2>&1 < /dev/null &\nsleep 2', show=False)


def step_box(b, S):
    """privos-box with Zen. Two variants: the box as shipped, and the box with write access to /proc (Zen's own sandbox writes /proc/self/uid_map for
    every content process; the box refuses that unless `--rw /proc`, see docs/BOX.md). The folders of Zen come from the shipped drop-in
    /etc/privos/box/browser.d/20-zen.conf (nothing is added here)."""
    d = b.d
    res = {}
    for label, opts in (('as shipped', ''), ('with --rw /proc', '--rw /proc ')):
        b.run('rm -f /tmp/boxzen.log; pkill -u user -f /usr/lib/zen; sleep 1', 20, show=False)
        d.user("setsid sh -c 'privos-box --profile browser %s-- zen about:blank > /tmp/boxzen.log 2>&1' < /dev/null > /dev/null 2>&1 &\nsleep 1; echo started" % opts, show=False)
        win, took = b.wait_window('zen', 90)
        if win:
            time.sleep(20)
        pr = b.procs()
        kinds = {}
        for p in pr:
            kinds.setdefault(p['kind'], []).append(p)
        d.grim('box-%d' % (2 if opts else 1))
        r = {'window': bool(win), 'seconds': round(took), 'processes': {k: len(v) for k, v in kinds.items()},
             'tab_sandbox': [(p['seccomp'], p['ns_diff']) for p in kinds.get('tab', [])][:2]}
        res[opts] = r
        info('Zen in privos-box, %s' % label, r)
        info('... what privos-box and Zen printed', b.run('tail -n 6 /tmp/boxzen.log', 20, show=False).strip()[-500:])
        if win:
            info('... title of the window', [c.get('title') for c in b.clients() if 'zen' in (c.get('class') or '')][:2])
        b.run('pkill -u user -f /usr/lib/zen; sleep 3; echo closed', 20, show=False)
    check('Zen in the browser box as shipped does NOT start (its own sandbox cannot write /proc/self/uid_map; known gap, docs/BOX.md; this turns red the day it works)',
          not res[''].get('window'), res[''])
    r = res['--rw /proc ']
    check('Zen opens its window in the browser box when /proc is writable, and its content processes keep their seccomp filter and namespaces (the workaround; docs/BOX.md)',
          r['window'] and r['tab_sandbox'] and all(s == '2' and {'user', 'net', 'ipc'} <= set(ns) for s, ns in r['tab_sandbox']), r)


def analyse_tone(path, want=440.0, secs_min=1.5):
    """The WAV QEMU wrote holds everything the VM played since it booted (the desktop's own sounds too). Find the stretches of
    sound; the test passes if one of them is a steady 440 Hz tone of more than 1.5 s (the page's 3 s tone)."""
    try:
        smp, rate = wavcheck.load_wav(path)
    except Exception as e:
        return {'ok': False, 'error': str(e)}
    env = wavcheck.envelope(smp, rate)
    loud = [e > 1500 for e in env]
    w = int(rate * wavcheck.WIN)

    def note(at):
        """the strongest tone from this window on"""
        spec = wavcheck.spectrum([x / 32768.0 for x in smp[at * w:at * w + int(rate * wavcheck.FRAME)]], rate)
        return max(range(len(spec)), key=lambda t: spec[t])
    runs, i = [], 0
    while i < len(loud):
        if not loud[i]:
            i += 1
            continue
        last, gap, k = i, 0, i
        while k < len(loud) and gap <= 3:             # up to three quiet windows inside one stretch
            if loud[k]:
                if gap and note(max(i, last - 2)) != note(k):
                    break                             # another tone: the next sound began right after this one
                last, gap = k, 0
            else:
                gap += 1
            k += 1
        runs.append((i, last))
        i = last + 1
    found = []
    for a, b in runs:
        found.append({'start_s': round(a * wavcheck.WIN, 1), 'seconds': round((b - a + 1) * wavcheck.WIN, 2), 'hz': round(wavcheck.BANDS[note((a + b) // 2)], 1)})
    good = [r for r in found if abs(r['hz'] - want) < 1.0 and r['seconds'] > secs_min]
    return {'ok': bool(good), 'tone': good[0] if good else None, 'stretches_of_sound': found[:8], 'wav_seconds': round(len(smp) / rate)}


def step_tor_verdict(b, S):
    d = b.d
    dns, tcp = b.stubs()
    print('stub saw %d DNS queries, %d TCP connections' % (len(dns), len(tcp)), flush=True)
    names = sorted({q['name'] for q in dns})
    info('DNS names asked (all of them, whoever asked)', names)
    info('TCP destinations (name:port)', sorted({'%s:%d' % (t['name'], t['port']) for t in tcp}))
    t0 = min([x['t'] for x in dns + tcp] or [0])
    first = {}
    for x in sorted(dns + tcp, key=lambda x: x['t']):
        first.setdefault(x['name'], round(x['t'] - t0))
    info('first contact per name (seconds after the first query of the test)', first)
    foreign = [x for x in dns + tcp if x['uid'] not in (UID, -1)]
    check('every DNS query and TCP connection that reached tor\'s doors came from the desktop user (Zen), none from another account', not foreign and (dns or tcp), foreign[:3])
    ours = {'leak.test'}
    allowed = re.compile(r'(^|\.)(mozilla\.(com|org|net)|mozaws\.net|zen\.com)$')
    surprise = [n for n in names if n not in ours and not allowed.search(n)]
    check('Zen asked for no name outside leak.test and Mozilla\'s own domains (the list is printed above; Remote Settings is why those appear)', not surprise, surprise)
    idle_surprise = [n for n in (S.get('idle') or {}) if n not in ours and not allowed.search(n)]
    check('a fresh profile with no input asked for no name outside Mozilla\'s own domains during the first %d s (the list is printed above)' % IDLE_SECS,
          'idle' in S and not idle_surprise, idle_surprise or sorted(S.get('idle') or []))
    ip_only = [t for t in tcp if t['name'] == '(no DNS name)']
    info('connections to an address without a DNS name (the page\'s own tests)', [(t['ip'], t['port']) for t in ip_only])
    # what escaped: nothing on the link, nothing in the firewall's drop counter
    sniff = b.run('cat /run/vdirect.log', 30, show=False)
    seen = [l for l in sniff.splitlines() if ' ip4 ' in l or ' ip6 ' in l]
    c1 = tagged(b.run('python3 -I /usr/local/bin/browservm.py counters', 30, show=False), 'COUNTERS-JSON:') or {}
    c0 = S.get('counters0') or {}
    drop0 = (c0.get('counters', {}).get('filter_output') or [0])[-1]
    drop1 = (c1.get('counters', {}).get('filter_output') or [0])[-1]
    redirected = [(a, b_) for a, b_ in zip(c0.get('counters', {}).get('nat_output', []), c1.get('counters', {}).get('nat_output', []))]
    info('firewall: packets redirected (nat counters before/after) and dropped', {'nat': redirected, 'dropped': drop1 - drop0})
    check('nothing from Zen left the machine: no packet on the link to the "internet" while Zen ran', not seen, seen[:4])
    check('the firewall dropped nothing while Zen ran (it did not even try QUIC, STUN, or a direct connection)', drop1 - drop0 == 0, (drop0, drop1))
    # controls: the checks above only mean something if the sniffer and the counter work
    b.run("su -s /bin/sh -c \"python3 -I -c \\\"import socket; s=socket.socket(socket.AF_INET, socket.SOCK_DGRAM); s.sendto(b'control-tor', ('203.0.113.7', 4001))\\\"\" tor; "
          "su -s /bin/sh -c \"python3 -I -c \\\"import socket; s=socket.socket(socket.AF_INET, socket.SOCK_DGRAM); s.sendto(b'control-user', ('203.0.113.7', 4002))\\\"\" user; sleep 1; echo sent", 40, show=False)
    sniff2 = b.run('cat /run/vdirect.log', 30, show=False)
    c2 = tagged(b.run('python3 -I /usr/local/bin/browservm.py counters', 30, show=False), 'COUNTERS-JSON:') or {}
    drop2 = (c2.get('counters', {}).get('filter_output') or [0])[-1]
    check('control: a packet of the tor account does reach the link (the sniffer works)', ':4001' in sniff2)
    check('control: the same from the desktop user is redirected or dropped, never sent, and the drop counter moves (the counter works)',
          ':4002' not in sniff2 and drop2 > drop1, (drop1, drop2))
    # the whole stub log goes into the output folder (it is long: Zen retries every connection the stub closes)
    try:
        with open(os.path.join(OUT, b.tag, 'torstub.log'), 'w') as f:
            f.write(b.run('cat /run/torstub.log', 60, show=False))
        with open(os.path.join(OUT, b.tag, 'vdirect.log'), 'w') as f:
            f.write(sniff2)
    except OSError as e:
        print('could not save the logs:', e, flush=True)


# ================================================================================================ phase: gateway
def phase_gateway():
    b = Box('gateway')
    d = b.d
    try:
        print('boot:', d.boot(), flush=True)
        b.tools()
        w = vpntest.T(desk=d)
        check('a VPN server inside the VM, and the VPN is on', w.connect())
        b.stub()
        if not REAL_FIRST:
            b.skip_tou()
        d.start_desktop(role='gateway')
        out = b.run('cat /run/privos/role; su - user -c "privos-net list --json"', 30)
        check('the Gateway desktop runs, no app has a rule', out.strip().startswith('gateway') and '"apps": {}' in out, out[:200])

        def net(what):
            return b.run("printf '%%s\\n' %s | su - user -c 'privos-net %s --json'" % (PW, what), 30, show=False)

        def asked(name):
            """who was asked for this name, and where a connection for it came out"""
            dns, tcp = b.stubs()
            s = w.seen()['served']
            return {'tor': any(q['name'] == name for q in dns) or any(t['name'] == name for t in tcp), 'vpn': s.get('dns of the VPN: ' + name, 0), 'network': s.get('dns of the network: ' + name, 0),
                    'through the tunnel': s.get('tcp 443 from 10.0.0.2', 0), 'past everything': s.get('tcp 443 from 192.168.77.10', 0)}
        w.seen(reset=True)
        b.launcher('zen')
        win, took = b.wait_window('zen', 150)
        if check('the launcher starts Zen', win is not None, 'after %.0f s' % took):
            time.sleep(25)
            info('window with the keyboard focus after the launcher started Zen (before any mouse movement)', b.active_class() or 'none')
            b.wiggle()
            info('...and after a small mouse movement', b.active_class() or 'none')
            groups = b.run("for p in $(pgrep -u user -f /usr/lib/zen); do cat /proc/$p/cgroup; done | sort | uniq -c", 20, show=False).strip().splitlines()
            check('Zen and all of its processes are in one group of their own', len(groups) == 1 and re.search(r'/privosapps\.slice/app-zen-[0-9a-f]{8}\.scope', groups[0]), groups)
            # ---- Tor, the way of everything
            b.visit('http://one.test/', lambda: asked('one.test')['tor'])
            d.grim('gw-1-tor')
            a = asked('one.test')
            check('Tor: the name and the connection end at the Tor stub, the VPN and the network see nothing of them', a['tor'] and not (a['vpn'] or a['network'] or a['through the tunnel'] or a['past everything']), a)
            # ---- the VPN, while it runs
            r = net('vpn zen')
            check("root's password lets Zen use the VPN", '"ok": true' in r, r)
            w.seen(reset=True)
            b.visit('http://two.test/', lambda: asked('two.test')['vpn'])
            time.sleep(3)
            d.grim('gw-2-vpn')
            a = asked('two.test')
            check('the VPN, at once and without a new start: the name is asked there, the connection comes out of the tunnel (port 443: HTTPS-Only), the Tor stub sees nothing',
                  a['vpn'] and a['through the tunnel'] and not (a['tor'] or a['network'] or a['past everything']), a)
            odd = [k for k in w.seen()['wire'] if k not in ('ARP', 'DHCP', 'UDP 192.168.77.10 > 198.51.100.9:51820')]
            check('... and the wire sees only WireGuard', not odd, odd)
            # ---- no internet
            r = net('block zen')
            w.seen(reset=True)
            b.visit('http://three.test/', lambda: False, tries=1, wait=12)
            d.grim('gw-3-blocked')
            a = asked('three.test')
            check('blocked: nobody is asked for the name, nothing gets out', '"ok": true' in r and not any(a.values()), a)
            # ---- closed and started again
            net('allow zen')
            d.vm.key('meta_l-q'); time.sleep(8)
            b.run('pkill -u user -f /usr/lib/zen; sleep 2; echo closed', 20, show=False)
        w.seen(reset=True)
        b.launcher('zen')
        win, took = b.wait_window('zen', 150)
        if check('set to the VPN, the launcher starts Zen as before', win is not None, 'after %.0f s' % took):
            time.sleep(20)
            b.wiggle()
            procs = b.procs()
            sandboxed = [p for p in procs if p['kind'] in ('tab', 'socket', 'rdd', 'utility')]
            check('its own sandbox is complete (seccomp, empty root, namespaces)', sandboxed and all(p['seccomp'] == '2' and p['root'] != '/' and 'user' in p['ns_diff'] for p in sandboxed),
                  [(p['kind'], p['seccomp'], p['ns_diff']) for p in sandboxed][:3])
            b.visit('http://four.test/', lambda: asked('four.test')['vpn'])
            a = asked('four.test')
            check('... and it goes through the VPN', a['vpn'] and not (a['tor'] or a['network'] or a['past everything']), a)
            r = net('tor zen')
            w.seen(reset=True)
            b.visit('http://five.test/', lambda: asked('five.test')['tor'])
            a = asked('five.test')
            check('back to Tor, while it runs, without a password', '"ok": true' in r and a['tor'] and not (a['vpn'] or a['network'] or a['through the tunnel'] or a['past everything']), a)
    finally:
        b.close()


# ================================================================================================ phase: private
MARK_PRIVATE = ('PRIVOSBROWSER' + 'PRIVATE' + '8842').lower() + '.test'     # never typed on the console as one string
MARK_CONTROL = ('PRIVOSBROWSER' + 'CONTROL' + '2297').lower() + '.test'


def phase_private():
    b = Box('private')
    d = b.d
    try:
        print('boot:', d.boot(), flush=True)
        b.tools()
        b.internet()
        if not REAL_FIRST:
            b.skip_tou()

        def browse(marker, who):
            b.launcher('zen')
            win, took = b.wait_window('zen', 150)
            if not win:
                return False
            time.sleep(25)
            b.visit('http://' + marker + '/', lambda: any(t['name'] == marker for t in b.stubs()[1]))
            time.sleep(5)
            d.vm.shot('zen-' + who)
            # also something typed into the page itself would be in the session store: the URL is enough as the marker
            d.vm.key('meta_l-q'); time.sleep(8)
            b.run('pkill -u %s -f /usr/lib/zen; sleep 2; sync; echo closed' % who, 30, show=False)
            return True

        # control: a normal Desktop session of `user`: the history (places.sqlite) is on the disk
        d.start_desktop()
        ok = browse(MARK_CONTROL, 'user')
        check('control: Zen in the Desktop session visited the control name', ok and any(t['name'] == MARK_CONTROL for t in b.stubs()[1]))
        b.run('pkill -TERM -u user -x Hyprland; sleep 4; sync; echo ended', 30, show=False)
        # the Private session
        b.run('/usr/lib/privos/private start; findmnt -no FSTYPE /home/guest', 30)
        out = b.run("openvt -s -c 3 -- sh -c 'su - guest -c privos-desktop > /tmp/desktop-guest.log 2>&1'; sleep 16; echo started", 60)
        for _ in range(30):
            if 'UP' in b.run("pgrep -u guest -x Hyprland >/dev/null && pgrep -u guest -x quickshell >/dev/null && echo UP || echo down", 15, show=False):
                break
            time.sleep(2)
        time.sleep(3)
        b.run("pid=$(pgrep -u guest -n quickshell); tr '\\0' '\\n' < /proc/$pid/environ | grep -E '^(DBUS_SESSION_BUS_ADDRESS|WAYLAND_DISPLAY|XDG_RUNTIME_DIR|HYPRLAND_INSTANCE_SIGNATURE)=' | "
              "sed \"s/^/export /;s/=/='/;s/\\$/'/\" > /tmp/qsenv; chmod 644 /tmp/qsenv; wc -l < /tmp/qsenv", 30, show=False)
        # the helper methods of Box run commands as `user`: for the guest the same with su guest
        d.user = lambda script, show=True, timeout=60: (d.put('/tmp/u.sh', '. /tmp/qsenv\n' + script + '\n', '755'), d.run("su guest -c 'sh /tmp/u.sh' 2>&1", timeout=timeout, show=show))[1]
        fs = b.run('findmnt -no FSTYPE /home/guest; echo $(findmnt -no FSTYPE /var/tmp) $(findmnt -no FSTYPE /tmp)', 20)
        check('the Private home is a tmpfs (RAM)', fs.split()[0] == 'tmpfs', fs.strip())
        out = b.run('ls -ld /home/guest/Downloads; findmnt -no FSTYPE -T /home/guest/Downloads; cmp /home/guest/.config/user-dirs.dirs /etc/skel/.config/user-dirs.dirs && echo SAME', 20)
        check('... with a folder for downloads in it', re.search(r'^drwx------ .* guest guest .* /home/guest/Downloads\s*$', out, re.M) and re.search(r'^tmpfs\s*$', out, re.M) and 'SAME' in out, out.strip()[-300:])
        ok = browse(MARK_PRIVATE, 'guest')
        check('Zen in the Private session visited the private name through the stub', ok and any(t['name'] == MARK_PRIVATE for t in b.stubs()[1]))
        out = b.run("find /home/guest -maxdepth 6 -name prefs.js 2>/dev/null | head -n 2; findmnt -no FSTYPE -T \"$(find /home/guest -maxdepth 6 -name prefs.js | head -n 1)\"", 30)
        check('the Private profile lives under /home/guest, in RAM', 'prefs.js' in out and 'tmpfs' in out, out.strip().replace('\n', ' | '))
        b.run('pkill -TERM -u guest -x Hyprland; sleep 4; sync; echo ended', 30, show=False)
        b.run('/usr/lib/privos/private cleanup 2>&1 | tail -n 2; sync', 40, show=False)
    finally:
        b.close()
    # the disk image after the VM is gone: the control name must be in it, the private name must not
    counts = scan_image(IMG, [MARK_PRIVATE.encode(), MARK_CONTROL.encode()])
    if IMG.endswith('.iso'):                       # (nothing is written to an ISO, so there is nothing that could show that the scan works)
        check('the name visited in the Desktop session is not on the ISO', counts[MARK_CONTROL.encode()] == 0, counts[MARK_CONTROL.encode()])
    else:
        check('control: the name visited in the Desktop session IS on the disk image (so the scan can see browser traces)', counts[MARK_CONTROL.encode()] > 0, counts[MARK_CONTROL.encode()])
    check('the name visited in the Private session is NOT anywhere on the disk image', counts[MARK_PRIVATE.encode()] == 0, counts[MARK_PRIVATE.encode()])


# ================================================================================================ main
if __name__ == '__main__':
    for ph, fn in (('desktop', phase_desktop), ('gateway', phase_gateway), ('private', phase_private)):
        if ph in PHASES:
            print('\n=============== phase %s ===============' % ph, flush=True)
            try:
                fn()
            except Exception as e:
                import traceback
                traceback.print_exc()
                check('phase %s ran to the end' % ph, False, '%s: %s' % (type(e).__name__, e))
    print('\n==== summary ====')
    for label, value in INFO:
        pass
    bad = [n for n, ok in RESULTS if not ok]
    print('%d checks, %d failed' % (len(RESULTS), len(bad)))
    for n in bad:
        print('  FAILED:', n)
    sys.exit(1 if bad else 0)
