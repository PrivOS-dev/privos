#!/usr/bin/env python3
"""Makes the PrivOS sound theme: short, soft, synthesised sounds (no samples from anywhere, nothing to license).

    python3 -I assets/make-sounds.py            writes lfs/branding/sounds/*.wav (48 kHz, 16 bit, stereo) and a short report
    python3 -I assets/make-sounds.py --preview DIR   also draws the waveforms of all sounds into DIR/sounds.png

The sounds are named after the freedesktop.org sound naming specification, so programs that use libcanberra find them too:
system-boot (start screen), desktop-login, desktop-logout (shutdown), screen-lock / screen-unlock, message-new-instant,
dialog-error, dialog-warning, bell, device-added, device-removed, power-plug, power-unplug, battery-low, screen-capture,
audio-volume-change, microphone-on, microphone-off.

Everything is in D major / B minor (one key, so that sounds that follow each other never clash). A voice is a "glass bell" (a
sine with a few weaker partials and a soft attack) or a "pluck" (shorter, fewer partials); the start-up and shut-down sounds also
carry a slow pad. A small stereo reverb gives every sound a little room. Only the Python standard library is used."""
import array
import math
import os
import random
import sys
import wave

SR = 48000
HERE = os.path.dirname(os.path.abspath(__file__))
OUT = os.path.normpath(os.path.join(HERE, '..', 'lfs', 'branding', 'sounds'))
TWO_PI = 2.0 * math.pi


def hz(name):
    """'D5' -> 587.33 (equal temperament, A4 = 440 Hz)"""
    steps = {'C': 0, 'D': 2, 'E': 4, 'F': 5, 'G': 7, 'A': 9, 'B': 11}
    n = steps[name[0]]
    i = 1
    if name[i] == '#':
        n += 1; i += 1
    elif name[i] == 'b':
        n -= 1; i += 1
    midi = 12 * (int(name[i:]) + 1) + n
    return 440.0 * 2 ** ((midi - 69) / 12.0)


class Mix:
    """a stereo buffer of floats"""
    def __init__(self, seconds):
        self.n = int(seconds * SR)
        self.l = [0.0] * self.n
        self.r = [0.0] * self.n

    def add(self, sig, start, pan=0.0, gain=1.0):
        """pan -1 (left) .. 1 (right), constant power"""
        a = (pan + 1.0) * math.pi / 4.0
        gl, gr = math.cos(a) * gain, math.sin(a) * gain
        i0 = int(start * SR)
        end = min(self.n, i0 + len(sig))
        l, r = self.l, self.r
        for k in range(i0, end):
            v = sig[k - i0]
            l[k] += v * gl
            r[k] += v * gr


def tone(freq, dur, partials, decay, attack=0.005, release=0.03):
    """sum of sines: partials = [(ratio, amplitude, decay factor), ...]; amplitude falls off exponentially with `decay` seconds."""
    n = int(dur * SR)
    out = [0.0] * n
    na = max(1, int(attack * SR))
    nr = max(1, int(release * SR))
    for ratio, amp, df in partials:
        w = TWO_PI * freq * ratio / SR
        if freq * ratio > 18000:
            continue
        tau = max(1e-3, decay * df)
        k = math.exp(-1.0 / (tau * SR))
        e = amp
        for i in range(n):
            out[i] += e * math.sin(w * i)
            e *= k
    for i in range(min(na, n)):
        out[i] *= 0.5 - 0.5 * math.cos(math.pi * i / na)
    for i in range(min(nr, n)):
        out[n - 1 - i] *= 0.5 - 0.5 * math.cos(math.pi * i / nr)
    return out


BELL = [(1.0, 1.00, 1.00), (2.0, 0.30, 0.55), (3.0, 0.12, 0.40), (4.2, 0.06, 0.25), (5.4, 0.03, 0.15)]
PLUCK = [(1.0, 1.00, 1.00), (2.0, 0.22, 0.45), (3.0, 0.07, 0.25)]
SOFT = [(1.0, 1.00, 1.00), (2.0, 0.10, 0.50)]


def bell(note, dur=1.2, decay=0.5, parts=BELL):
    return tone(hz(note), dur, parts, decay, attack=0.004)


def pad(notes, dur, attack, release):
    """a slow, soft chord: every note is two slightly detuned sines + a quiet octave; swells in and out"""
    n = int(dur * SR)
    out = [0.0] * n
    for nm in notes:
        f = hz(nm)
        for det, amp in ((0.0, 1.0), (0.0035, 0.8), (-0.0035, 0.8)):
            w = TWO_PI * f * (1.0 + det) / SR
            w2 = 2.0 * w
            for i in range(n):
                out[i] += amp * math.sin(w * i) + 0.12 * amp * math.sin(w2 * i)
    na, nr = int(attack * SR), int(release * SR)
    for i in range(n):
        g = 1.0
        if i < na:
            g = 0.5 - 0.5 * math.cos(math.pi * i / na)
        if i > n - nr:
            g *= 0.5 + 0.5 * math.cos(math.pi * (i - (n - nr)) / nr)
        out[i] *= g / (3.0 * len(notes))
    return out


def thud(f0, f1, dur, decay):
    """a short soft knock: a sine that falls from f0 to f1"""
    n = int(dur * SR)
    out = [0.0] * n
    ph = 0.0
    for i in range(n):
        t = i / SR
        f = f1 + (f0 - f1) * math.exp(-t / 0.035)
        ph += TWO_PI * f / SR
        out[i] = (math.sin(ph) + 0.25 * math.sin(2 * ph)) * math.exp(-t / decay) * min(1.0, i / (0.003 * SR))
    for i in range(min(200, n)):
        out[n - 1 - i] *= i / 200.0
    return out


def noise_burst(dur, decay, cutoff, seed):
    rnd = random.Random(seed)
    n = int(dur * SR)
    a = 1.0 - math.exp(-TWO_PI * cutoff / SR)
    y = 0.0
    out = [0.0] * n
    for i in range(n):
        y += a * (rnd.uniform(-1.0, 1.0) - y)
        out[i] = y * math.exp(-i / (decay * SR)) * min(1.0, i / (0.0008 * SR))
    for i in range(min(100, n)):
        out[n - 1 - i] *= i / 100.0
    return out


def reverb(m, wet, size=1.0, damp=0.35):
    """Schroeder reverb: four damped combs and two all-passes per side, slightly different left and right"""
    def side(x, delays, fb):
        n = len(x)
        acc = [0.0] * n
        for d in delays:
            d = int(d * size)
            buf = [0.0] * d
            lp = 0.0
            idx = 0
            for i in range(n):
                y = buf[idx]
                lp = y * (1.0 - damp) + lp * damp
                buf[idx] = x[i] + lp * fb
                acc[i] += y
                idx += 1
                if idx == d:
                    idx = 0
        for d, g in ((225, 0.5), (556, 0.5)):
            buf = [0.0] * d
            idx = 0
            for i in range(n):
                y = buf[idx]
                v = acc[i] + g * y
                buf[idx] = v
                acc[i] = y - g * v
                idx += 1
                if idx == d:
                    idx = 0
        return acc
    tail = int(1.2 * SR * size)
    for ch in (m.l, m.r):
        ch.extend([0.0] * tail)
    m.n += tail
    wl = side(m.l, (1557, 1617, 1491, 1422), 0.80)
    wr = side(m.r, (1580, 1640, 1514, 1445), 0.80)
    for i in range(m.n):
        m.l[i] += wet * wl[i] * 0.25
        m.r[i] += wet * wr[i] * 0.25


def finish(m, peak_db):
    """trim the silence at the end, fade out the last 20 ms, scale so that the highest peak is `peak_db` dBFS"""
    n = m.n
    while n > 1 and abs(m.l[n - 1]) < 1e-4 and abs(m.r[n - 1]) < 1e-4:
        n -= 1
    n = min(m.n, n + int(0.05 * SR))
    m.l, m.r, m.n = m.l[:n], m.r[:n], n
    f = min(n, int(0.02 * SR))
    for i in range(f):
        g = i / f
        m.l[n - 1 - i] *= g
        m.r[n - 1 - i] *= g
    peak = max(max(abs(v) for v in m.l), max(abs(v) for v in m.r), 1e-9)
    k = (10 ** (peak_db / 20.0)) / peak
    data = array.array('h')
    for a, b in zip(m.l, m.r):
        data.append(max(-32767, min(32767, int(round(a * k * 32767)))))
        data.append(max(-32767, min(32767, int(round(b * k * 32767)))))
    return data


# ---------------------------------------------------------------------------------------------------------------- the sounds
def s_boot():
    m = Mix(4.0)
    m.add(pad(['D3', 'A3', 'F#4', 'E5'], 3.4, 0.7, 1.6), 0.0, 0.0, 0.55)
    for i, (nm, t) in enumerate((('A4', 0.00), ('D5', 0.20), ('F#5', 0.40), ('A5', 0.60), ('D6', 0.95))):
        m.add(bell(nm, 2.2 if nm == 'D6' else 1.3, 0.7 if nm == 'D6' else 0.45), t, -0.35 + 0.18 * i, 0.55)
    reverb(m, 0.55, 1.1)
    return finish(m, -6.0)


def s_login():
    m = Mix(2.4)
    m.add(pad(['A3', 'D4', 'F#4'], 1.6, 0.25, 0.9), 0.0, 0.0, 0.5)
    for nm, t, p in (('D5', 0.00, -0.2), ('F#5', 0.11, 0.0), ('A5', 0.22, 0.2), ('D6', 0.33, 0.0)):
        m.add(bell(nm, 1.0, 0.35), t, p, 0.55)
    reverb(m, 0.4, 0.9)
    return finish(m, -9.0)


def s_logout():
    m = Mix(3.0)
    m.add(pad(['D3', 'A3', 'F#4'], 2.0, 0.15, 1.4), 0.0, 0.0, 0.45)
    for nm, t, p in (('D6', 0.00, 0.2), ('A5', 0.20, 0.1), ('F#5', 0.40, 0.0), ('D5', 0.60, -0.1), ('A4', 0.85, -0.2)):
        m.add(bell(nm, 1.4, 0.4), t, p, 0.5)
    reverb(m, 0.5, 1.0)
    return finish(m, -8.0)


def two(a, b, gap, decay, parts, wet, peak, third=None):
    m = Mix(1.2)
    seq = [a, b] + ([third] if third else [])
    for i, nm in enumerate(seq):
        m.add(bell(nm, 1.0, decay, parts), i * gap, -0.15 + 0.15 * i, 0.6)
    reverb(m, wet, 0.7)
    return finish(m, peak)


def s_lock():
    return two('A5', 'E5', 0.075, 0.12, PLUCK, 0.12, -14.0)


def s_unlock():
    return two('E5', 'A5', 0.075, 0.14, PLUCK, 0.12, -14.0)


def s_message():
    return two('A5', 'E6', 0.13, 0.30, BELL, 0.25, -10.0)


def s_added():
    return two('G5', 'B5', 0.075, 0.26, BELL, 0.2, -10.0, third='D6')


def s_removed():
    return two('D6', 'B5', 0.075, 0.26, BELL, 0.2, -11.0, third='G5')


def s_plug():
    return two('C#6', 'A6', 0.07, 0.16, PLUCK, 0.12, -12.0)


def s_unplug():
    return two('A6', 'C#6', 0.07, 0.16, PLUCK, 0.12, -13.0)


def s_battery_low():
    m = Mix(2.0)
    for rep in range(2):
        for i, nm in enumerate(('E5', 'C#5', 'A4')):
            m.add(bell(nm, 0.9, 0.22, PLUCK), rep * 0.6 + i * 0.14, 0.0, 0.6)
    reverb(m, 0.2, 0.8)
    return finish(m, -10.0)


def s_error():
    m = Mix(0.8)
    m.add(thud(190, 125, 0.30, 0.09), 0.00, -0.1, 0.8)
    m.add(thud(165, 105, 0.34, 0.10), 0.14, 0.1, 0.8)
    reverb(m, 0.12, 0.5)
    return finish(m, -9.0)


def s_warning():
    m = Mix(1.0)
    for i in range(2):
        m.add(bell('B4', 0.5, 0.14, PLUCK), i * 0.17, 0.0, 0.7)
    reverb(m, 0.15, 0.6)
    return finish(m, -11.0)


def s_bell():
    m = Mix(0.8)
    m.add(bell('A5', 0.7, 0.16, PLUCK), 0.0, 0.0, 0.7)
    reverb(m, 0.1, 0.5)
    return finish(m, -16.0)


def s_capture():
    m = Mix(0.5)
    m.add(noise_burst(0.07, 0.018, 7000, 11), 0.00, -0.1, 0.9)
    m.add(noise_burst(0.10, 0.030, 4200, 12), 0.075, 0.1, 0.55)
    m.add(tone(hz('D4'), 0.12, SOFT, 0.03), 0.00, 0.0, 0.18)
    reverb(m, 0.08, 0.4)
    return finish(m, -10.0)


def s_volume():
    m = Mix(0.3)
    m.add(bell('D6', 0.2, 0.05, SOFT), 0.0, 0.0, 0.8)
    return finish(m, -17.0)


def s_mic_on():
    return two('E5', 'B5', 0.06, 0.10, PLUCK, 0.08, -13.0)


def s_mic_off():
    return two('B5', 'E5', 0.06, 0.10, PLUCK, 0.08, -14.0)


SOUNDS = [
    ('system-boot', s_boot), ('desktop-login', s_login), ('desktop-logout', s_logout),
    ('screen-lock', s_lock), ('screen-unlock', s_unlock), ('message-new-instant', s_message),
    ('dialog-error', s_error), ('dialog-warning', s_warning), ('bell', s_bell),
    ('device-added', s_added), ('device-removed', s_removed), ('power-plug', s_plug), ('power-unplug', s_unplug),
    ('battery-low', s_battery_low), ('screen-capture', s_capture), ('audio-volume-change', s_volume),
    ('microphone-on', s_mic_on), ('microphone-off', s_mic_off),
]


def write_wav(path, data):
    with wave.open(path, 'wb') as w:
        w.setnchannels(2)
        w.setsampwidth(2)
        w.setframerate(SR)
        w.writeframes(data.tobytes())


def main():
    preview = sys.argv[sys.argv.index('--preview') + 1] if '--preview' in sys.argv else None
    os.makedirs(os.path.join(OUT, 'stereo'), exist_ok=True)
    rows = []
    for name, fn in SOUNDS:
        data = fn()
        write_wav(os.path.join(OUT, 'stereo', name + '.wav'), data)
        n = len(data) // 2
        peak = max(abs(v) for v in data) / 32767.0
        rms = math.sqrt(sum(v * v for v in data) / len(data)) / 32767.0
        dc = sum(data[0::2]) / n / 32767.0
        rows.append((name, n / SR, 20 * math.log10(peak), 20 * math.log10(max(rms, 1e-9)), dc, data))
    with open(os.path.join(OUT, 'index.theme'), 'w') as f:
        f.write('[Sound Theme]\nName=PrivOS\nComment=The sounds of PrivOS\nDirectories=stereo\n\n[stereo]\nOutputProfile=stereo\n')
    print('%-22s %7s %8s %8s %9s' % ('sound', 'length', 'peak dB', 'rms dB', 'DC offset'))
    total = 0
    for name, dur, pk, rms, dc, _ in rows:
        sz = os.path.getsize(os.path.join(OUT, 'stereo', name + '.wav'))
        total += sz
        print('%-22s %6.2fs %8.1f %8.1f %9.5f   %4d KB' % (name, dur, pk, rms, dc, sz // 1024))
    print('%d sounds, %d KB in %s' % (len(rows), total // 1024, OUT))
    if preview:
        from PIL import Image, ImageDraw
        os.makedirs(preview, exist_ok=True)
        W, H, RH = 1200, 70, 70
        img = Image.new('RGB', (W, RH * len(rows)), (12, 8, 22))
        d = ImageDraw.Draw(img)
        longest = max(r[1] for r in rows)
        for i, (name, dur, pk, rms, dc, data) in enumerate(rows):
            y0 = i * RH
            d.text((6, y0 + 4), '%s  %.2fs  peak %.1f dB' % (name, dur, pk), fill=(180, 172, 208))
            n = len(data) // 2
            px = int((W - 20) * dur / longest)
            for x in range(px):
                a = int(n * x / px)
                b = max(a + 1, int(n * (x + 1) / px))
                seg = data[2 * a:2 * b:2]
                hi, lo = max(seg) / 32767.0, min(seg) / 32767.0
                yc = y0 + 42
                d.line([(10 + x, yc - hi * 26), (10 + x, yc - lo * 26)], fill=(140, 92, 255))
        img.save(os.path.join(preview, 'sounds.png'))
        print('picture: ' + os.path.join(preview, 'sounds.png'))


if __name__ == '__main__':
    main()
