"""PrivOS start screen: the loading screen while the system boots, the first-start setup (passwords), and the menu where
you choose Desktop, Terminal or Gateway with the arrow keys. Runs as root on tty1 instead of a text login (see
stage2/82-start.sh) and hands the console over to `login` / `agetty` when you have chosen.

Safety: whatever goes wrong here ends in the plain text login (fallback()), never in a dead console."""
import ctypes, fcntl, glob, hmac, os, socket, struct, subprocess, sys, termios, time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import fbui
from fbui import rgb

# the colours of the desktop (branding/shell/Theme.qml): black, greys, thin lines, straight corners
BG, CARD, CARD_SEL = rgb('#000000'), rgb('#0c0c0c'), rgb('#191919')
LINE, TEXT, SUB, DIM = rgb('#2a2a2a'), rgb('#c6c6c6'), rgb('#9b9b9b'), rgb('#747474')
ACCENT, SOFT = rgb('#f0f0f0'), rgb('#b2b2b2')
RED, GREEN, AMBER = rgb('#cf7078'), rgb('#9cc3a4'), rgb('#d8b36a')


def mix(a, b, k):
    """The colour between a (k = 0) and b (k = 1)."""
    return tuple(int(a[i] + (b[i] - a[i]) * k + 0.5) for i in range(3))


def ease_out(t):
    """Quick start, soft landing (t and the result run from 0 to 1)."""
    return 1.0 - (1.0 - t) ** 3


def animations_wanted():
    """The movements of the start screen: on, unless the kernel command line says privos.noanim (or a frame turns out to be slow, see Menu)."""
    try:
        return 'privos.noanim' not in open('/proc/cmdline').read().split()
    except OSError:
        return True

RUN = '/run/privos'
BOOT_DONE = RUN + '/boot-done'
SPLASH_SEEN = RUN + '/splash-seen'
ROLE_FILE = RUN + '/role'
MODE_FILE = RUN + '/mode'
ROLE_TOOL = '/usr/lib/privos/role'
PRIVATE_TOOL = '/usr/lib/privos/private'
TRIES = RUN + '/start-tries'
LAST = '/var/lib/privos/start-last'
LAST_RAM = RUN + '/start-last'            # the Private session is only remembered here (RAM), see remember_choice()
NOLOGIN = '/run/nologin'
LIVE_MARK = '/etc/privos/live'              # this system is also the installation medium (made by stage2/85-install.sh)
ISO = '/run/initramfs/privos/medium'        # it was started from the ISO: nothing is kept (iso/init)
INSTALLER = '/usr/sbin/privos-install'
MIN_PW = 6
ACCOUNTS = ('root', 'user')

STR = {
    'en': {
        'starting': 'Starting PrivOS', 'version': 'PrivOS 0.1.0', 'choose': 'How do you want to start?',
        'desktop': 'Desktop', 'desktop_sub': 'Everything goes through Tor, unless you let an app use the VPN.',
        'terminal': 'Terminal', 'terminal_sub': 'Text console for administration and repairs.',
        'gateway': 'Gateway', 'gateway_sub': 'The desktop with a Tor control centre: circuits, bridges, a new identity.',
        'private': 'Private', 'private_sub': 'Nothing is saved: lives in RAM, erased when you leave.',
        'no_gateway_client': 'This VM sits behind a Tor gateway VM: Tor runs there.',
        'hint_menu': '← →  choose      Enter  start      R  restart      P  power off',
        'net': 'Network', 'standalone': 'standalone', 'behind': 'behind a Tor gateway',
        'tor_ok': 'Tor connected', 'tor_boot': 'Tor connecting %d%%', 'tor_wait': 'Tor starting', 'tor_off': 'no local Tor',
        'welcome': 'Welcome to PrivOS', 'welcome_a': 'Your private system: everything goes through Tor.',
        'welcome_b': 'Two quick steps: choose a password for root (the administrator) and one for user (your everyday account).',
        'press_enter': 'Press Enter to continue',
        'pw_title': 'Password for %s',
        'pw_root': 'root is the administrator. You need this password for changes to the system (su -).',
        'pw_user': 'user is your everyday account. You log in with this password and unlock the screen with it.',
        'new_pw': 'New password', 'again_pw': 'Repeat password',
        'too_short': 'Use at least %d characters.', 'mismatch': 'The two passwords do not match.',
        'save_failed': 'The password could not be saved.',
        'weak': 'weak', 'okay': 'okay', 'strong': 'strong',
        'hint_pw': 'Enter  next      Tab  switch field      Ctrl+U  clear',
        'hint_pw_back': 'Enter  next      Tab  switch field      Ctrl+U  clear      Esc  back',
        'done': 'All set', 'done_a': 'The passwords are saved. Next you choose how to start PrivOS.',
        'auth_title': 'Log in as user', 'auth_sub': 'Password for user', 'wrong': 'Wrong password.',
        'hint_auth': 'Enter  log in      Esc  back',
        'restarting': 'Restarting…', 'powering_off': 'Powering off…',
        'ask_restart': 'Restart now?', 'ask_off': 'Power off now?', 'hint_ask': 'Enter  yes      Esc  no',
        'starting_private': 'Preparing the private session…', 'private_failed': 'The private session could not be prepared.',
        'no_private_tool': 'Private sessions are not installed in this image.',
        'boot_slow': 'Starting is taking long. Esc  shows the text console',
        'install': 'Install', 'install_sub': 'Put PrivOS on a disk of this computer.',
        'welcome_i': 'Press I to install PrivOS on a disk instead.',
        'welcome_iso': 'This is PrivOS from the ISO: nothing is kept, everything you do here is gone when the computer is switched off. '
                       'To try it, choose two passwords for this time: one for root (the administrator) and one for user.',
        'inst_crashed': 'The installer stopped unexpectedly.',
    },
    'de': {
        'starting': 'PrivOS startet', 'version': 'PrivOS 0.1.0', 'choose': 'Wie soll PrivOS starten?',
        'desktop': 'Desktop', 'desktop_sub': 'Alles läuft über Tor, außer Apps, denen du das VPN erlaubst.',
        'terminal': 'Terminal', 'terminal_sub': 'Textkonsole für Verwaltung und Reparaturen.',
        'gateway': 'Gateway', 'gateway_sub': 'Der Desktop mit Tor-Kontrollzentrum: Verbindungen, Brücken, neue Identität.',
        'private': 'Private', 'private_sub': 'Nichts wird gespeichert: nur im RAM, beim Verlassen gelöscht.',
        'no_gateway_client': 'Diese VM hängt hinter einem Tor-Gateway: Tor läuft dort.',
        'hint_menu': '← →  wählen      Enter  starten      R  neu starten      P  ausschalten',
        'net': 'Netz', 'standalone': 'eigenständig', 'behind': 'hinter einem Tor-Gateway',
        'tor_ok': 'Tor verbunden', 'tor_boot': 'Tor verbindet %d%%', 'tor_wait': 'Tor startet', 'tor_off': 'kein lokales Tor',
        'welcome': 'Willkommen bei PrivOS', 'welcome_a': 'Dein privates System: alles läuft über Tor.',
        'welcome_b': 'Zwei kurze Schritte: ein Passwort für root (den Administrator) und eins für user (dein Alltagskonto).',
        'press_enter': 'Enter zum Fortfahren',
        'pw_title': 'Passwort für %s',
        'pw_root': 'root ist der Administrator. Du brauchst dieses Passwort für Änderungen am System (su -).',
        'pw_user': 'user ist dein Alltagskonto. Mit diesem Passwort meldest du dich an und entsperrst den Bildschirm.',
        'new_pw': 'Neues Passwort', 'again_pw': 'Passwort wiederholen',
        'too_short': 'Mindestens %d Zeichen.', 'mismatch': 'Die beiden Passwörter sind verschieden.',
        'save_failed': 'Das Passwort konnte nicht gespeichert werden.',
        'weak': 'schwach', 'okay': 'ok', 'strong': 'stark',
        'hint_pw': 'Enter  weiter      Tab  Feld wechseln      Strg+U  leeren',
        'hint_pw_back': 'Enter  weiter      Tab  Feld wechseln      Strg+U  leeren      Esc  zurück',
        'done': 'Fertig', 'done_a': 'Die Passwörter sind gespeichert. Als Nächstes wählst du, wie PrivOS starten soll.',
        'auth_title': 'Als user anmelden', 'auth_sub': 'Passwort für user', 'wrong': 'Falsches Passwort.',
        'hint_auth': 'Enter  anmelden      Esc  zurück',
        'restarting': 'Starte neu…', 'powering_off': 'Schalte aus…',
        'ask_restart': 'Jetzt neu starten?', 'ask_off': 'Jetzt ausschalten?', 'hint_ask': 'Enter  ja      Esc  nein',
        'starting_private': 'Bereite die private Sitzung vor…', 'private_failed': 'Die private Sitzung konnte nicht vorbereitet werden.',
        'no_private_tool': 'Private Sitzungen sind in diesem Image nicht installiert.',
        'boot_slow': 'Der Start dauert lange. Esc  zeigt die Textkonsole',
        'install': 'Installieren', 'install_sub': 'PrivOS auf einer Festplatte dieses Computers installieren.',
        'welcome_i': 'Mit I installierst du PrivOS stattdessen auf einer Festplatte.',
        'welcome_iso': 'Das ist PrivOS von der ISO: Nichts bleibt gespeichert, nach dem Ausschalten ist alles weg, was du hier machst. '
                       'Zum Ausprobieren wählst du zwei Passwörter für dieses Mal: eins für root (den Administrator) und eins für user.',
        'inst_crashed': 'Der Installer ist unerwartet beendet worden.',
    },
}


def read(path, default=''):
    try:
        with open(path) as f:
            return f.read().strip()
    except OSError:
        return default


def language():
    for line in read('/etc/locale.conf').splitlines():
        if line.startswith('LANG=') and line[5:].strip('"\'').lower().startswith('de'):
            return 'de'
    return 'en'


def reset_tries():
    """The screen is up: crashes from here on are handled by fallback(), not by the restart counter."""
    try:
        os.unlink(TRIES)
    except OSError:
        pass


def last_choice():
    v = read(LAST_RAM) or read(LAST)
    return {'desktop': 0, 'terminal': 1, 'gateway': 2, 'private': 3}.get(v, 0)


def remember_choice(name):
    """The entry the menu preselects next time. The Private session is never written to the disk (not even that it was
    chosen): it is only remembered in RAM, for the rest of this boot."""
    try:
        if name == 'private':
            with open(LAST_RAM, 'w') as f:
                f.write(name + '\n')
            return
        try:
            os.unlink(LAST_RAM)
        except OSError:
            pass
        os.makedirs(os.path.dirname(LAST), exist_ok=True)
        with open(LAST, 'w') as f:
            f.write(name + '\n')
    except OSError:
        pass


# --------------------------------------------------------------------------------------------------- accounts
def shadow_hash(user):
    try:
        with open('/etc/shadow') as f:
            for line in f:
                p = line.rstrip('\n').split(':')
                if p[0] == user:
                    return p[1]
    except OSError:
        pass
    return None


def needs_password(user):
    return shadow_hash(user) == ''


def verify_password(user, pw):
    h = shadow_hash(user)
    if not h or h[0] in '!*':
        return False
    lib = None
    for name in ('libcrypt.so.2', 'libcrypt.so.1', 'libcrypt.so'):
        try:
            lib = ctypes.CDLL(name)
            break
        except OSError:
            continue
    if lib is None:
        return False
    lib.crypt.restype, lib.crypt.argtypes = ctypes.c_char_p, [ctypes.c_char_p, ctypes.c_char_p]
    r = lib.crypt(pw.encode(), h.encode())
    return r is not None and hmac.compare_digest(r, h.encode())


def set_password(user, pw):
    r = subprocess.run(['/usr/sbin/chpasswd'], input='%s:%s\n' % (user, pw), text=True, capture_output=True)
    return r.returncode == 0


def strength(pw):
    classes = sum(any(f(c) for c in pw) for f in (str.islower, str.isupper, str.isdigit, lambda c: not c.isalnum()))
    if len(pw) >= 14 or (len(pw) >= 10 and classes >= 3):
        return 3
    if len(pw) >= 8 and classes >= 2:
        return 2
    return 1


# --------------------------------------------------------------------------------------------------- status
def tor_status():
    """(progress 0..100 or None) from the local Tor's control socket; None if there is no Tor (yet)."""
    path = '/run/tor/control'
    if not os.path.exists(path):
        return None
    try:
        s = socket.socket(socket.AF_UNIX)
        s.settimeout(0.4)
        s.connect(path)
        s.sendall(b'AUTHENTICATE ""\r\nGETINFO status/bootstrap-phase\r\nQUIT\r\n')
        data = b''
        while True:
            chunk = s.recv(4096)
            if not chunk:
                break
            data += chunk
        s.close()
        for part in data.decode('latin-1').replace('"', ' ').split():
            if part.startswith('PROGRESS='):
                return int(part[9:])
    except (OSError, ValueError):
        pass
    return None


# --------------------------------------------------------------------------------------------------- the UI
class FbReplaced(BaseException):
    """The graphics driver took the screen over (see fbui.FB.alive). A BaseException: no `except Exception` may swallow it."""


class UI:
    def __init__(self, fb, con, lang):
        self.fb, self.con, self.lang = fb, con, lang
        self.s = max(0.5, min(fb.w / 1280.0, fb.h / 800.0, 2.6))
        self._logos = {}
        self.t0 = time.time()
        self.animate = animations_wanted()
        self.can_install = os.path.exists(LIVE_MARK) and os.path.exists(INSTALLER) and os.path.exists('/usr/lib/privos/ui/install_ui.py')

    def T(self, key, *args):
        text = STR[self.lang].get(key) or STR['en'][key]
        return text % args if args else text

    def px(self, n):
        """A length: n pixels at 1280x800, scaled to this screen."""
        return max(1, int(round(n * self.s)))

    def fs(self, n):
        """A font size."""
        return max(10, int(round(n * self.s)))

    # ---- pieces
    def logo(self, cx, cy, target_h, alpha=1.0):
        """Draws the logo (with its glow) centred on (cx, cy); target_h = height of the logo itself; alpha < 1: faded towards the background."""
        heights = (96, 128, 160, 200, 256, 320, 400)
        lh = min(heights, key=lambda v: abs(v - target_h))
        img = self._logos.get(lh)
        if img is None:
            img = self._logos[lh] = self.fb.load_image('logo-%d' % lh)
        w, h, m, data = img
        if alpha < 1.0:
            data = self.fb.faded(data, BG, alpha)
        self.fb.blit(cx - w // 2, cy - h // 2, w, h, data)
        return h

    def wrap(self, text, size, width, bold=False):
        lines, cur = [], ''
        for word in text.split():
            trial = (cur + ' ' + word).strip()
            if cur and self.fb.measure(trial, size, bold)[0] > width:
                lines.append(cur)
                cur = word
            else:
                cur = trial
        if cur:
            lines.append(cur)
        return lines

    def paragraph(self, x, y, text, size, width, fg, anchor='c', gap=1.45, bold=False):
        for ln in self.wrap(text, size, width, bold):
            self.fb.text(x, y, ln, size, fg, BG, bold, anchor)
            y += int(size * gap)
        return y

    def bar_track(self, x, y, w, h):
        self.fb.rect(x, y, w, h, LINE)

    def bar_shimmer(self, x, y, w, h, t):
        """The moving highlight inside the track (x, y, w, h) at time t."""
        fb = self.fb
        seg = w // 3
        inner = w
        pos = int(((t * 0.9) % 1.0) * (inner + seg)) - seg
        row = bytearray()
        for i in range(inner):
            d = (i - pos) / float(seg)
            k = max(0.0, 1.0 - abs(d * 2 - 1)) if 0 <= d <= 1 else 0.0
            c = tuple(int(LINE[j] + ((SOFT[j] if k > 0.5 else ACCENT[j]) - LINE[j]) * min(1.0, k * 1.6)) for j in range(3))
            row += fb.px(c)
        data = bytes(row) * h
        fb.blit(x, y, inner, h, data)

    # ---- overlays and messages
    def message(self, text, fg=TEXT, size=22):
        """Replaces the whole screen with one centred message (short moments: starting the gateway, restarting)."""
        fb = self.fb
        fb.clear(BG)
        self.logo(fb.w // 2, int(fb.h * 0.30), int(fb.h * 0.16))
        fb.text(fb.w // 2, int(fb.h * 0.56), text, self.fs(size), fg, BG, False, 'c')

    # ---- scene loop
    def run(self, scene, drawn=False):
        if not drawn:
            scene.draw()
        while True:
            keys = self.con.read(scene.interval)
            if not self.fb.alive():
                raise FbReplaced()
            if self.con.dirty and self.con.active:
                self.con.dirty = False
                scene.draw()
            if not self.con.active:
                continue
            for k in keys:
                r = scene.key(k)
                if r is not None:
                    return r
            r = scene.tick()
            if r is not None:
                return r


class Scene:
    interval = 0.5

    def __init__(self, ui):
        self.ui, self.fb = ui, ui.fb

    def draw(self): pass
    def tick(self): return None
    def key(self, k): return None


class Splash(Scene):
    """The loading screen: the logo, a moving bar, and a hint after a long wait."""
    interval = 0.033
    MIN_SECONDS, GIVE_UP = 2.0, 45.0

    def __init__(self, ui):
        super().__init__(ui)
        fb, s = self.fb, ui.s
        self.cx = fb.w // 2
        self.logo_cy = int(fb.h * 0.43)
        self.lh = int(fb.h * 0.32)
        self.bw, self.bh = ui.px(300), max(4, ui.px(6))
        self.by = self.logo_cy + int(self.lh * 0.5) + ui.px(52)
        self.t0 = time.time()
        self.slow = False
        self.entered = False

    def draw(self):
        ui, fb = self.ui, self.fb
        fb.clear(BG)
        if ui.animate and not self.entered:
            self.entered = True                                   # the first time: the logo fades in (0.5 s), unless this screen is slow
            started = time.time()
            for f in range(1, 13):
                ui.logo(self.cx, self.logo_cy, self.lh, ease_out(f / 12.0))
                if f == 2 and time.time() - started > 0.12:
                    ui.animate = False                              # too slow here: no animations on this screen at all
                    break
                time.sleep(0.01)
        ui.logo(self.cx, self.logo_cy, self.lh)
        ui.bar_track(self.cx - self.bw // 2, self.by, self.bw, self.bh)
        fb.text(self.cx, self.by + self.bh + ui.px(22), ui.T('starting'), ui.fs(16), DIM, BG, False, 'c')
        fb.text(self.cx, fb.h - ui.px(40), ui.T('version'), ui.fs(14), DIM, BG, False, 'c')
        self.slow = False

    def tick(self):
        t = time.time() - self.t0
        self.ui.bar_shimmer(self.cx - self.bw // 2, self.by, self.bw, self.bh, t)
        if t > 12 and not self.slow:
            self.slow = True
            self.fb.text(self.cx, self.fb.h - self.ui.px(90), self.ui.T('boot_slow'), self.ui.fs(14), AMBER, BG, False, 'c')
        if os.path.exists(BOOT_DONE) and t >= self.MIN_SECONDS:
            return 'done'
        if t > self.GIVE_UP:
            return 'done'
        return None

    def key(self, k):
        if k == 'esc':
            return 'text'


class Field:
    """A password field: the text stays hidden, only dots show."""

    def __init__(self):
        self.value = ''

    def key(self, k):
        if len(k) == 1 and k >= ' ' and len(self.value) < 64:
            self.value += k
        elif k == 'backspace':
            self.value = self.value[:-1]
        elif k == 'ctrl-u':
            self.value = ''

    def draw(self, ui, x, y, w, h, focus, error=False):
        """The box with the dots (the label is drawn by the caller)."""
        fb = ui.fb
        border = RED if error else (ACCENT if focus else LINE)
        fb.card(x, y, w, h, 0, CARD, border, ui.px(1), BG)
        d, pitch, pad = ui.px(8), ui.px(18), ui.px(22)
        room = (w - 2 * pad) // pitch
        shown = min(len(self.value), room)
        cy = y + h // 2
        for i in range(shown):
            fb.rect(x + pad + i * pitch, cy - d // 2, d, d, TEXT)
        if focus:
            ch = ui.px(24)
            fb.rect(x + pad + shown * pitch, cy - ch // 2, max(2, ui.px(2)), ch, SOFT)


class Welcome(Scene):
    def __init__(self, ui, title_key='welcome', a_key='welcome_a', b_key='welcome_b', installer=False):
        super().__init__(ui)
        self.keys = (title_key, a_key, b_key)
        self.installer = installer and ui.can_install          # the installation medium: "I" starts the installer

    def draw(self):
        ui, fb = self.ui, self.fb
        fb.clear(BG)
        cx = fb.w // 2
        ui.logo(cx, int(fb.h * 0.23), int(fb.h * 0.17))
        fb.text(cx, int(fb.h * 0.43), ui.T(self.keys[0]), ui.fs(34), TEXT, BG, True, 'c')
        y = ui.paragraph(cx, int(fb.h * 0.53), ui.T(self.keys[1]), ui.fs(20), ui.px(760), SUB)
        if self.keys[2]:
            ui.paragraph(cx, y + ui.px(10), ui.T(self.keys[2]), ui.fs(18), ui.px(700), DIM)
        fb.text(cx, fb.h - ui.px(56), ui.T('press_enter'), ui.fs(15), SOFT, BG, False, 'c')
        if self.installer:
            fb.text(cx, fb.h - ui.px(92), ui.T('welcome_i'), ui.fs(15), SUB, BG, False, 'c')

    def key(self, k):
        if k == 'enter':
            return 'next'
        if k in ('i', 'I') and self.installer:
            return 'install'


class PasswordPage(Scene):
    """Choose a password for an account: two fields, strength meter, rules."""
    interval = 0.5

    def __init__(self, ui, account, commit=None, title=None, desc=None, min_len=MIN_PW, back=False):
        super().__init__(ui)
        self.account, self.back = account, back                 # back: Esc returns 'back' (the installer; the first start has no way out)
        self.commit, self.title, self.desc, self.min_len = commit, title, desc, min_len     # commit(account, pw) -> bool
        self.f = [Field(), Field()]
        self.focus, self.error = 0, ''

    def layout(self):
        ui, fb = self.ui, self.fb
        fw, fh = ui.px(460), ui.px(52)
        x, y1 = (fb.w - fw) // 2, int(fb.h * 0.50)
        y2 = y1 + fh + ui.px(78)
        return x, fw, fh, y1, y2

    def draw(self):
        ui, fb = self.ui, self.fb
        fb.clear(BG)
        cx = fb.w // 2
        ui.logo(cx, int(fb.h * 0.15), int(fb.h * 0.12))
        fb.text(cx, int(fb.h * 0.285), self.title or ui.T('pw_title', self.account), ui.fs(30), TEXT, BG, True, 'c')
        ui.paragraph(cx, int(fb.h * 0.285) + ui.px(52), self.desc or ui.T('pw_' + self.account), ui.fs(17), ui.px(720), SUB)
        fb.text(cx, fb.h - ui.px(56), ui.T('hint_pw_back' if self.back else 'hint_pw'), ui.fs(14), DIM, BG, False, 'c')
        self.dynamic()

    def dynamic(self):
        """The part that changes while typing (redrawn alone: no flicker of the whole screen)."""
        ui, fb = self.ui, self.fb
        x, fw, fh, y1, y2 = self.layout()
        top = y1 - ui.px(34)
        fb.rect(x - ui.px(10), top, fw + ui.px(20), (y2 + fh + ui.px(50)) - top, BG)
        pw = self.f[0].value
        level = strength(pw) if pw else 0
        colors = (RED, AMBER, GREEN)
        fb.text(x, y1 - ui.px(30), ui.T('new_pw'), ui.fs(15), SUB, BG)
        if level:
            fb.text(x + fw, y1 - ui.px(30), ui.T(('weak', 'okay', 'strong')[level - 1]), ui.fs(15), colors[level - 1], BG, False, 'r')
        self.f[0].draw(ui, x, y1, fw, fh, self.focus == 0)
        gap = ui.px(8)
        seg = (fw - 2 * gap) // 3
        for i in range(3):
            c = colors[level - 1] if i < level else LINE
            fb.rect(x + i * (seg + gap), y1 + fh + ui.px(14), seg, max(3, ui.px(3)), c)
        fb.text(x, y2 - ui.px(30), ui.T('again_pw'), ui.fs(15), SUB, BG)
        self.f[1].draw(ui, x, y2, fw, fh, self.focus == 1, self.error == 'mismatch')
        if self.error:
            msg = {'short': ui.T('too_short', self.min_len), 'mismatch': ui.T('mismatch'), 'save': ui.T('save_failed')}[self.error]
            fb.text(fb.w // 2, y2 + fh + ui.px(18), msg, ui.fs(16), RED, BG, False, 'c')

    def key(self, k):
        f = self.f[self.focus]
        if k == 'esc' and self.back:
            return 'back'
        if k == 'tab':
            self.focus = 1 - self.focus
        elif k in ('up', 'down'):
            self.focus = 0 if k == 'up' else 1
        elif k == 'enter':
            if self.focus == 0:
                if len(self.f[0].value) < self.min_len:
                    self.error = 'short'
                else:
                    self.error, self.focus = '', 1
            else:
                if len(self.f[0].value) < self.min_len:
                    self.error, self.focus = 'short', 0
                elif self.f[0].value != self.f[1].value:
                    self.error = 'mismatch'
                    self.f[1].value = ''
                else:
                    if (self.commit or set_password)(self.account, self.f[0].value):
                        return 'saved'
                    self.error = 'save'
        else:
            f.key(k)
            if self.error in ('short', 'mismatch'):
                self.error = ''
        self.dynamic()


class Auth(Scene):
    """Asks for the password of `user` before the Desktop or the Gateway starts."""

    def __init__(self, ui, title, sub):
        super().__init__(ui)
        self.field, self.error = Field(), False
        self.title, self.sub = title, sub

    def layout(self):
        ui, fb = self.ui, self.fb
        fw, fh = ui.px(420), ui.px(52)
        return (fb.w - fw) // 2, fw, fh, int(fb.h * 0.56)

    def draw(self):
        ui, fb = self.ui, self.fb
        fb.clear(BG)
        cx = fb.w // 2
        ui.logo(cx, int(fb.h * 0.22), int(fb.h * 0.16))
        fb.text(cx, int(fb.h * 0.43), self.title, ui.fs(30), TEXT, BG, True, 'c')
        fb.text(cx, fb.h - ui.px(56), ui.T('hint_auth'), ui.fs(14), DIM, BG, False, 'c')
        self.dynamic()

    def dynamic(self):
        ui, fb = self.ui, self.fb
        x, fw, fh, y = self.layout()
        fb.rect(x - ui.px(10), y - ui.px(36), fw + ui.px(20), fh + ui.px(90), BG)
        fb.text(x, y - ui.px(30), self.sub, ui.fs(15), SUB, BG)
        self.field.draw(ui, x, y, fw, fh, True, self.error)
        if self.error:
            fb.text(fb.w // 2, y + fh + ui.px(18), ui.T('wrong'), ui.fs(16), RED, BG, False, 'c')

    def key(self, k):
        if k == 'esc':
            return 'back'
        if k == 'enter':
            pw = self.field.value
            if pw and verify_password('user', pw):
                return 'ok'
            time.sleep(1.0)                                         # slows down guessing
            self.con_flush()
            self.field.value, self.error = '', True
        else:
            self.field.key(k)
            self.error = False
        self.dynamic()

    def con_flush(self):
        """Keys typed during the delay are dropped."""
        con = self.ui.con
        if con is not None:
            try:
                termios.tcflush(con.fd, termios.TCIFLUSH)
            except (OSError, termios.error):
                pass
            con.buf = b''


class Ask(Scene):
    """A yes/no question (restart, power off)."""

    def __init__(self, ui, question):
        super().__init__(ui)
        self.q = question

    def draw(self):
        ui, fb = self.ui, self.fb
        fb.clear(BG)
        cx = fb.w // 2
        ui.logo(cx, int(fb.h * 0.28), int(fb.h * 0.16))
        fb.text(cx, int(fb.h * 0.52), self.q, ui.fs(30), TEXT, BG, True, 'c')
        fb.text(cx, int(fb.h * 0.62), ui.T('hint_ask'), ui.fs(16), SUB, BG, False, 'c')

    def key(self, k):
        if k == 'enter':
            return True
        if k in ('esc', 'n'):
            return False


class Menu(Scene):
    """Desktop / Terminal / Gateway / Private."""
    interval = 0.5

    def __init__(self, ui, sel=0):
        super().__init__(ui)
        self.sel = sel
        self.entries = [('desktop', 'desktop'), ('terminal', 'terminal'), ('gateway', 'gateway'), ('private', 'private')]
        if ui.can_install:
            self.entries.append(('install', 'harddisk'))
        self.tor_at = 0.0
        self._wrapped = {}
        self.entered = False
        self.refresh_state()

    def refresh_state(self):
        self.mode = read(MODE_FILE, 'standalone')

    def disabled(self, name):
        """-> reason text, or '' when the entry can be chosen."""
        return self.ui.T('no_gateway_client') if name == 'gateway' and self.mode == 'gateway' else ''

    def line_h(self):
        """Line spacing of the small texts: never tighter than the font needs (on small screens the font has a minimum size)."""
        return max(self.ui.px(21), int(self.ui.fs(14) * 1.5))

    def sub_lines(self, name, cw):
        """The explanation under a card, wrapped to the card (cached: geometry() is called all the time)."""
        key = (name, cw, self.ui.lang)
        if key not in self._wrapped:
            self._wrapped[key] = self.ui.wrap(self.ui.T(name + '_sub'), self.ui.fs(14), cw - self.ui.px(40))
        return self._wrapped[key]

    def geometry(self):
        """-> (card width, card height, gap, x of the first card, y of the cards). The four cards always fit on the screen,
        and a card grows when its text needs more lines than the 3 of a big screen."""
        ui, fb = self.ui, self.fb
        n = len(self.entries)
        margin = max(ui.px(16), fb.w // 40)
        gap = ui.px(24)
        cw = min(ui.px(250), (fb.w - 2 * margin - (n - 1) * gap) // n)
        if cw < ui.px(250):
            gap = max(8, gap // 2)
            cw = min(ui.px(250), (fb.w - 2 * margin - (n - 1) * gap) // n)
        most = max(len(self.sub_lines(name, cw)) for name, _ in self.entries)
        ch = max(ui.px(268), int(ui.px(268) * 0.68) + most * self.line_h() + ui.px(16))
        total = n * cw + (n - 1) * gap
        x0, y0 = (fb.w - total) // 2, int(fb.h * 0.40)
        return cw, ch, gap, x0, y0

    def draw(self):
        ui, fb = self.ui, self.fb
        self.refresh_state()
        fb.clear(BG)
        ui.logo(fb.w // 2, int(fb.h * 0.165), int(fb.h * 0.14))
        cw, ch, gap, x0, y0 = self.geometry()
        fb.text(fb.w // 2, y0 - ui.px(50), ui.T('choose'), ui.fs(18), SUB, BG, False, 'c')
        if ui.animate and not self.entered:
            self.entered = True
            self.enter()                                         # the cards fade in one after the other
        for i in range(len(self.entries)):
            self.draw_card(i)
        self.draw_detail()
        fb.text(fb.w // 2, fb.h - ui.px(78), ui.T('hint_menu'), ui.fs(14), SUB, BG, False, 'c')
        self.draw_status(force=True)

    def draw_card(self, i, k=None, alpha=1.0):
        """Card i. k = how much it is the chosen one (0..1) while the highlight glides; alpha < 1: it is fading in (towards the background)."""
        ui, fb = self.ui, self.fb
        cw, ch, gap, x0, y0 = self.geometry()
        name, icon = self.entries[i]
        x = x0 + i * (cw + gap)
        off = bool(self.disabled(name))
        if k is None:
            k = 1.0 if i == self.sel else 0.0
        fade = (lambda c: mix(c, BG, 1.0 - alpha)) if alpha < 1.0 else (lambda c: c)
        fill = fade(mix(CARD, CARD if off else CARD_SEL, k))
        border = fade(mix(LINE, ACCENT, k))
        fb.rect(x - ui.px(6), y0 - ui.px(6), cw + ui.px(12), ch + ui.px(12), BG)
        fb.card(x, y0, cw, ch, 0, fill, border, ui.px(1), BG)
        ic = fade(DIM if off else mix(SUB, SOFT, k))
        base = ui.px(268)
        fb.icon(icon, x + cw // 2, y0 + int(base * 0.28), ui.px(80), ic, fill)
        fb.text(x + cw // 2, y0 + int(base * 0.50), ui.T(name), ui.fs(26), fade(DIM if off else TEXT), fill, True, 'c')
        yy = y0 + int(base * 0.68)
        for ln in self.sub_lines(name, cw):
            fb.text(x + cw // 2, yy, ln, ui.fs(14), fade(DIM if off else SUB), fill, False, 'c')
            yy += self.line_h()

    def enter(self):
        """The cards come in one after the other (about 0.4 s). A slow screen skips it: the first frame is timed."""
        n = len(self.entries)
        frames = 9
        started = time.time()
        for f in range(1, frames + 1):
            for i in range(n):
                a = ease_out(max(0.0, min(1.0, f / float(frames) * 1.7 - i * 0.18)))
                self.draw_card(i, None, a)
            if f == 1 and time.time() - started > 0.25:
                self.ui.animate = False
                return
            time.sleep(0.008)

    def glide(self, old, new):
        """The highlight moves from card `old` to card `new` in a few frames; on a slow screen it just jumps."""
        if self.ui.animate:
            started = time.time()
            for f in range(1, 6):
                k = ease_out(f / 5.0)
                self.draw_card(old, 1.0 - k)
                self.draw_card(new, k)
                if f == 1 and time.time() - started > 0.1:
                    self.ui.animate = False
                    break
                time.sleep(0.01)
        self.draw_card(old)
        self.draw_card(new)

    def draw_detail(self):
        ui, fb = self.ui, self.fb
        cw, ch, gap, x0, y0 = self.geometry()
        y = y0 + ch + ui.px(34)
        fb.rect(0, y - ui.px(4), fb.w, ui.px(34), BG)
        reason = self.disabled(self.entries[self.sel][0])
        if reason:
            fb.text(fb.w // 2, y, reason, ui.fs(17), AMBER, BG, False, 'c')

    def draw_status(self, force=False):
        ui, fb = self.ui, self.fb
        now = time.time()
        if not force and now - self.tor_at < 2.0:
            return
        self.tor_at = now
        p = tor_status()
        if self.mode == 'gateway':
            left, col = '%s: %s' % (ui.T('net'), ui.T('behind')), GREEN
        else:
            base = '%s: %s' % (ui.T('net'), ui.T('standalone'))
            if p is None:
                left, col = base + '  ·  ' + ui.T('tor_wait'), AMBER
            elif p >= 100:
                left, col = base + '  ·  ' + ui.T('tor_ok'), GREEN
            else:
                left, col = base + '  ·  ' + ui.T('tor_boot', p), AMBER
        y = fb.h - ui.px(36)
        fb.rect(0, y - ui.px(2), fb.w, ui.px(26), BG)
        fb.text(ui.px(32), y, left, ui.fs(14), col, BG)
        fb.text(fb.w - ui.px(32), y, ui.T('version'), ui.fs(14), DIM, BG, False, 'r')

    def tick(self):
        self.draw_status()

    def key(self, k):
        old = self.sel
        n = len(self.entries)
        if k in ('left', 'up'):
            self.sel = (self.sel - 1) % n
        elif k in ('right', 'down', 'tab'):
            self.sel = (self.sel + 1) % n
        elif k == 'home':
            self.sel = 0
        elif k == 'end':
            self.sel = n - 1
        elif k in ('1', '2', '3', '4', '5') and int(k) <= n:
            self.sel = int(k) - 1
        elif k in ('d', 't', 'g', 'v', 'i') and 'dtgvi'.index(k) < n:
            self.sel = 'dtgvi'.index(k)
        elif k == 'enter':
            name = self.entries[self.sel][0]
            if not self.disabled(name):
                return name
            return None
        elif k in ('r', 'R'):
            return 'restart'
        elif k in ('p', 'P'):
            return 'poweroff'
        if self.sel != old:
            self.glide(old, self.sel)
            self.draw_detail()
        return None


# --------------------------------------------------------------------------------------------------- hand-over
def tty_stderr():
    """login (shadow) quits silently unless stdin, stdout AND stderr are terminals; the unit sends stderr to the journal."""
    try:
        os.dup2(0, 2)
    except OSError:
        pass


def fallback():
    """The plain text login, like a normal getty. Never returns."""
    tty_stderr()
    os.execv('/sbin/agetty', ['agetty', '-o', '-p -- \\u', '--noclear', '-', os.environ.get('TERM') or 'linux'])


def login_as_user(start):
    """Hands the screen to the session: `login -f user` (Desktop, Gateway) or `login -f guest` (Private)."""
    remember_choice(start)
    for _ in range(100):                                    # systemd-user-sessions removes it early in the boot
        if not os.path.exists(NOLOGIN):
            break
        time.sleep(0.1)
    tty_stderr()
    env = {'PATH': '/usr/local/bin:/usr/bin:/usr/sbin', 'TERM': 'linux', 'PRIVOS_START': start}
    lang = read('/etc/locale.conf')
    for line in lang.splitlines():
        if line.startswith('LANG='):
            env['LANG'] = line[5:].strip('"\'')
    os.execve('/bin/login', ['login', '-p', '-f', 'guest' if start == 'private' else 'user'], env)


def busy(ui, text, args):
    """Runs a helper while the screen shows text and a moving bar. -> (returncode, output)"""
    fb = ui.fb
    ui.message(text)
    bw, bh = ui.px(300), max(4, ui.px(6))
    bx, by = (fb.w - bw) // 2, int(fb.h * 0.56) + ui.px(56)
    ui.bar_track(bx, by, bw, bh)
    proc = subprocess.Popen(args, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
    t0 = time.time()
    while proc.poll() is None:
        if ui.con.active:
            ui.bar_shimmer(bx, by, bw, bh, time.time() - t0)
        time.sleep(0.04)
        ui.con.read(0)                                          # keys typed meanwhile are dropped
    return proc.returncode, proc.stdout.read()


def set_role(role):
    """-> did it work? "gateway" or "desktop" (the Private session too): the desktop looks at it (branding/gateway/role.py)"""
    return subprocess.run([ROLE_TOOL, 'start', role], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL).returncode == 0


def prepare_private(ui):
    """-> '' when the guest's RAM home is ready, else a message why not."""
    if not os.path.exists(PRIVATE_TOOL):
        return ui.T('no_private_tool')
    rc, out = busy(ui, ui.T('starting_private'), [PRIVATE_TOOL, 'start'])
    if rc != 0:
        print('privos-start: private start: rc=%d %s' % (rc, out.strip()), file=sys.stderr)
        return ui.T('private_failed')
    return ''


# ---- the end. PrivOS can run from a stick or a disc that somebody has taken out by then: the last page of the installer asks for exactly that
LIBC = ctypes.CDLL(None)


def hold():
    """Keeps all of this program in memory (mlockall, MCL_CURRENT): when the medium is out, nothing can be read from it any more"""
    LIBC.mlockall(1)


def medium():
    """'major:minor' of the device that PrivOS runs from: the ISO, the stick that it lies on as a file, or the partition of the disk image"""
    try:
        with open('/proc/self/mountinfo') as f:
            dev = {l.split()[4]: l.split()[2] for l in f}
    except OSError:
        return ''
    return dev.get(os.path.dirname(ISO) + '/stick') or dev.get(ISO) or dev.get('/', '')


def drive(dev):
    return os.open('/dev/sr' + dev[3:], os.O_RDONLY | os.O_NONBLOCK)


def medium_out(dev):
    """has it been taken out? A stick is gone then; the drive of a disc stays, and says that it is empty or open"""
    if not dev or dev.startswith('0:'):
        return False
    if not os.path.exists('/sys/dev/block/' + dev):
        return True
    try:
        if dev.startswith('11:'):
            fd = drive(dev)
            try:
                return fcntl.ioctl(fd, 0x5326, 0x7fffffff) in (1, 2)         # CDROM_DRIVE_STATUS: CDS_NO_DISC, CDS_TRAY_OPEN
            finally:
                os.close(fd)
    except OSError:
        pass
    return False


def take_out(dev):
    """Opens the drive of the disc; a virtual machine takes the ISO out of it. The kernel refuses that (CDROMEJECT) while something on the disc is in use, so the
    drive is asked directly (SG_IO): not to lock its door any more, then to open it. -> did it?"""
    done = False
    sense = ctypes.create_string_buffer(32)
    try:
        fd = drive(dev)
        try:
            for cmd in (b'\x1e\0\0\0\0\0', b'\x1b\0\0\0\2\0'):
                c = ctypes.create_string_buffer(cmd, 6)
                h = bytearray(struct.pack('iiBBHIPPPIIiPBBBBHHiII4x', ord('S'), -1, 6, 32, 0, 0, 0, ctypes.addressof(c), ctypes.addressof(sense), 10000, *[0] * 12))
                fcntl.ioctl(fd, 0x2285, h)
                done = h[64] == 0 and h[68:72] == bytes(4)                  # what the drive says (status), the host adapter and the driver
        finally:
            os.close(fd)
    except OSError:
        return False
    return done


def end(what, installed=False):
    """Restarts the computer or switches it off. The usual way needs programs (systemctl, and those that systemd starts at the end). When the medium is out, the
    kernel does it alone: whatever is mounted has been written then. installed: this is the end of the installer. A disc comes out of its drive then, because many
    computers would start from it again, and there the installer would be once more."""
    dev = medium()
    if medium_out(dev) or installed and dev.startswith('11:') and take_out(dev):
        os.sync()
        LIBC.reboot(0x01234567 if what == 'restart' else 0x4321fedc)          # (RB_AUTOBOOT, RB_POWER_OFF; it does not come back)
    subprocess.run(['/usr/bin/systemctl', 'reboot' if what == 'restart' else 'poweroff'])


def power(ui, what, dry, installed=False):
    """Restart or power off, with a word on the screen."""
    ui.message(ui.T('restarting' if what == 'restart' else 'powering_off'))
    if not dry:
        end(what, installed)
        time.sleep(60)


def run_installer(ui):
    """The installer screens (install_ui.py). -> 'restart' | 'poweroff' | 'back'"""
    try:
        import install_ui
        hold()
        return install_ui.run(ui)
    except Exception:
        import traceback
        traceback.print_exc()
        ui.message(ui.T('inst_crashed'), AMBER, 18)
        time.sleep(4)
        return 'back'


def udev_busy():
    """udev has events to process (it is loading drivers): /run/udev/queue exists exactly then."""
    return os.path.exists('/run/udev/queue')


def monitors_off():
    """A graphics driver is there and has connectors, but no monitor is switched on at any of them (as in privos-gfxwatch)."""
    states = []
    for p in glob.glob('/sys/class/drm/card*-*/status'):
        try:
            with open(p) as f:
                states.append('off' if '-Writeback-' in p else f.read().strip())
        except OSError:
            pass
    return any(s != 'off' for s in states) and all(s in ('off', 'disconnected') for s in states)


def open_fb(font, dev):
    """The framebuffer. On a real computer it can be missing for a while: without a firmware framebuffer (a BIOS computer in text mode)
    it comes with the graphics driver that udev loads some seconds into the boot, and when that driver replaces the firmware one there is
    a moment with none. So wait while udev is busy (at most 40 s, then the text login is better than a black wait), and a few seconds
    when it is not (a driver that was just loaded may still be starting). A computer without any graphics gets the text login.
    While no monitor is switched on there is no framebuffer either: it comes with the first monitor, whenever that is."""
    t0 = time.time()
    while True:
        try:
            return fbui.FB(font, dev)
        except OSError:
            if monitors_off():
                time.sleep(0.5)
                t0 = time.time()
                continue
            waited = time.time() - t0
            if waited > (40 if udev_busy() else 4):
                raise
            time.sleep(0.2)


def main(argv):
    """The whole flow: loading screen -> first-start setup -> menu -> hand-over. Returns what to start:
    'desktop', 'gateway', 'private', 'terminal' (or 'restart' / 'poweroff' after the system call)."""
    opts = dict(a.split('=', 1) if '=' in a else (a, '1') for a in argv)
    dry = '--dry' in opts                    # tests: say what would happen instead of rebooting
    font = fbui.Font()
    fb = open_fb(font, opts.get('--fb', '/dev/fb0'))
    con = fbui.Console(opts.get('--tty', '/dev/tty1'))
    ui = UI(fb, con, language())
    con.start()
    try:
        splash_first = '--no-splash' not in opts and not os.path.exists(SPLASH_SEEN)
        if splash_first:
            scene = Splash(ui)
            scene.draw()
            reset_tries()                    # the screen is up
            r = ui.run(scene, drawn=True)
            try:
                open(SPLASH_SEEN, 'w').close()
            except OSError:
                pass
            if r == 'text':
                return 'terminal'
        else:
            reset_tries()
        just_set = False                     # the owner has just chosen the passwords here: no second login question
        todo = [a for a in ACCOUNTS if needs_password(a)]
        if todo:
            while True:
                r = ui.run(Welcome(ui, b_key='welcome_iso' if os.path.isdir(ISO) else 'welcome_b', installer=True))
                if r != 'install':
                    break
                out = run_installer(ui)
                if out in ('restart', 'poweroff'):
                    power(ui, out, dry, True)
                    return out
            for acct in todo:
                ui.run(PasswordPage(ui, acct))
            ui.run(Welcome(ui, 'done', 'done_a', ''))
            just_set = 'user' in todo
        role = read(ROLE_FILE)
        sel = {'gateway': 2}.get(role, last_choice())
        while True:
            menu = Menu(ui, sel)
            choice = ui.run(menu)
            sel = menu.sel                   # the cursor stays where it was after a question or a wrong password
            if choice in ('restart', 'poweroff'):
                if ui.run(Ask(ui, ui.T('ask_restart' if choice == 'restart' else 'ask_off'))):
                    power(ui, choice, dry)
                    return choice
                continue
            if choice == 'install':
                out = run_installer(ui)
                if out in ('restart', 'poweroff'):
                    power(ui, out, dry, True)
                    return out
                continue
            if choice == 'terminal':
                remember_choice('terminal')
                return 'terminal'
            sel = {'desktop': 0, 'gateway': 2, 'private': 3}[choice]
            # the guest of a Private session has no password and no data: nothing to protect, nothing to ask
            if choice != 'private' and not just_set and ui.run(Auth(ui, ui.T('auth_title'), ui.T('auth_sub'))) != 'ok':
                continue
            why = prepare_private(ui) if choice == 'private' else ''
            if not why and not set_role('gateway' if choice == 'gateway' else 'desktop') and choice == 'gateway':
                why = ui.T('no_gateway_client')
            if why:
                ui.message(why, AMBER, 18)
                time.sleep(4)
                continue
            return choice
    finally:
        con.stop()


def run(argv):
    """Entry point of the launcher: never returns (exec into login / agetty)."""
    result = 'fallback'
    try:
        result = main(argv)
    except SystemExit:
        raise
    except FbReplaced:
        # Start again on the new screen (main() has given the console back). A scene in the middle of a task is rare here: the
        # replacement happens in the first seconds of the boot.
        print('privos-start: the framebuffer was replaced by the graphics driver; starting again on the new one', file=sys.stderr, flush=True)
        os.environ['PRIVOS_UI_RESTART'] = '1'
        os.execv(sys.executable, [sys.executable, '-I', os.path.join(os.path.dirname(os.path.abspath(__file__)), 'main.py')] + argv)
    except BaseException:
        import traceback
        traceback.print_exc()
    if '--dry' in argv:
        print('RESULT', result)
        return result
    if result in ('desktop', 'gateway', 'private'):
        login_as_user(result)
    fallback()
