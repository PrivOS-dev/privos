#!/usr/bin/env python3
"""Finds the sounds of the PrivOS sound theme in a recording (stdlib only: no numpy on the build host).

QEMU cannot be listened to, so "it sounds right" is checked from the WAV file that QEMU's `-audiodev wav` writes: the recording is cut
into stretches that are not silent (loudness per 20 ms), and every stretch is recognised by its notes: a spectrum (Goertzel filters,
one per semitone) per 60 ms, compared with the same spectra of the files in branding/sounds/stereo. The header of QEMU's file is never
finished (sizes 0), so the reader here does not need it.

    python3 -I tools/wavcheck.py RECORDING.wav [NAME ...]      lists what was heard; with NAMEs: they must appear in this order
"""
import array, math, os, struct, sys

HERE = os.path.dirname(os.path.abspath(__file__))
THEME = os.path.normpath(os.path.join(HERE, '..', 'branding', 'sounds', 'stereo'))
WIN = 0.02                                       # seconds per envelope step


def load_wav(path):
    """-> (the samples of the first channel as array('h'), sample rate). 16 bit PCM only. A data chunk of size 0 (an unfinished file)
    means: everything up to the end of the file."""
    data = open(path, 'rb').read()
    if data[:4] != b'RIFF' or data[8:12] != b'WAVE':
        raise ValueError('not a WAVE file')
    pos, rate, ch, pcm = 12, None, None, None
    while pos + 8 <= len(data):
        cid, size = data[pos:pos + 4], struct.unpack_from('<I', data, pos + 4)[0]
        body = pos + 8
        if cid == b'fmt ' and body + 16 <= len(data):
            fmt, ch, rate, _, _, bits = struct.unpack_from('<HHIIHH', data, body)
            if fmt != 1 or bits != 16 or ch < 1:
                raise ValueError('only 16 bit PCM is understood (format %d, %d bit)' % (fmt, bits))
        elif cid == b'data':
            end = len(data) if size in (0, 0xFFFFFFFF) or body + size > len(data) else body + size
            pcm = data[body:end]
            break
        pos = body + size + (size & 1)
    if rate is None or pcm is None:
        raise ValueError('no format or no data in the file')
    a = array.array('h')
    a.frombytes(pcm[:len(pcm) - len(pcm) % 2])
    if sys.byteorder == 'big':
        a.byteswap()
    return (a[0::ch] if ch > 1 else a), rate


def envelope(samples, rate, win=WIN):
    """loudness curve: RMS per `win` seconds (every 4th sample is enough for an envelope). The window is a whole number of samples
    (882 at 44100 Hz, 960 at 48000 Hz), so window number i starts at i * win seconds, exactly."""
    w = max(4, int(round(rate * win)))
    return [math.sqrt(sum(x * x for x in seg) / len(seg)) for seg in (samples[i:i + w:4] for i in range(0, len(samples) - w + 1, w))]


BANDS = [220.0 * 2 ** (i / 12.0) for i in range(56)]      # A3 up to about 5.5 kHz, a semitone apart: the notes of the sounds
FRAME = 0.06                                                # seconds of sound per spectrum


def spectrum(frame, rate):
    """Goertzel filter for every band -> list of amplitudes. `frame` = samples (floats), `rate` = their sample rate."""
    n = len(frame)
    out = []
    for f in BANDS:
        w = 2.0 * math.cos(2.0 * math.pi * f / rate)
        s1 = s2 = 0.0
        for x in frame:
            s0 = x + w * s1 - s2
            s2, s1 = s1, s0
        out.append(math.sqrt(max(0.0, s1 * s1 + s2 * s2 - w * s1 * s2)) / n)
    return out


def fingerprint(samples, rate, start=0.0, length=None, frame=FRAME, hop=None):
    """-> [(loudness, unit vector of the band amplitudes)] per `frame` seconds (every `hop` seconds, default: one after the other),
    beginning `start` seconds into the samples. The samples are halved in rate first (mean of two: enough below 5.5 kHz and twice
    as fast)."""
    i0 = int(start * rate)
    i1 = len(samples) if length is None else min(len(samples), i0 + int(length * rate))
    half = [(samples[i] + samples[i + 1]) * 0.5 for i in range(i0 - i0 % 2, i1 - 1, 2)]
    r = rate / 2.0
    n = int(r * frame)
    step = n if hop is None else max(1, int(r * hop))
    i0, i1 = i0 % 2, len(half)
    out = []
    for i in range(i0, i1 - n + 1, step):
        fr = half[i:i + n]
        rms = math.sqrt(sum(x * x for x in fr) / n)
        v = spectrum(fr, r)
        norm = math.sqrt(sum(x * x for x in v))
        out.append((rms, [x / norm for x in v] if norm > 0 else v))
    return out


def theme_prints(folder=THEME):
    out = {}
    for f in sorted(os.listdir(folder)):
        if f.endswith('.wav'):
            smp, rate = load_wav(os.path.join(folder, f))
            out[f[:-4]] = fingerprint(smp, rate)
    return out


def segments(env, thresh=12.0, gap=0.5, minlen=0.12, win=WIN):
    """[(start_index, end_index)] of the stretches that are not silent (gaps shorter than `gap` seconds do not split a sound)"""
    segs, start, last = [], None, None
    for i, v in enumerate(env):
        if v > thresh:
            if start is None:
                start = i
            last = i
        elif start is not None and (i - last) * win > gap:
            segs.append((start, last + 1))
            start = None
    if start is not None:
        segs.append((start, last + 1))
    return [s for s in segs if (s[1] - s[0]) * win >= minlen]


def similarity(a, b):
    """how alike two fingerprints are (0..1): the cosine of the band amplitudes per frame, weighted by the loudness of the louder
    one, minus a penalty when the lengths differ"""
    n = min(len(a), len(b))
    if n < 1:
        return -1.0
    peak = max(x[0] for x in a[:n]) or 1.0
    num = den = 0.0
    for (la, va), (lb, vb) in zip(a[:n], b[:n]):
        w = (la / peak) ** 2
        num += w * sum(x * y for x, y in zip(va, vb))
        den += w
    cos = num / den if den > 0 else 0.0
    return cos - 0.35 * abs(len(a) - len(b)) / max(len(a), len(b))


def recognise(seg_print, themes):
    """-> (name of the best matching sound, its similarity, the runner-up's name and similarity)"""
    ranked = sorted(((similarity(seg_print, t), k) for k, t in themes.items()), reverse=True)
    (s1, n1), (s2, n2) = ranked[0], ranked[1]
    return n1, s1, n2, s2


def listen(path, themes=None):
    """-> (seconds, rate, peak, [(start seconds, length seconds, peak, name, similarity, runner-up, its similarity)])"""
    smp, rate = load_wav(path)
    themes = themes or theme_prints()
    env = envelope(smp, rate)
    out = []
    for s, e in segments(env):
        fp = fingerprint(smp, rate, s * WIN, (e - s) * WIN + 0.05)
        if len(fp) < 2:
            continue
        name, sc, n2, s2 = recognise(fp, themes)
        out.append((s * WIN, (e - s) * WIN, max(env[s:e]), name, sc, n2, s2))
    peak = max(map(abs, smp[::7])) if len(smp) else 0
    return len(smp) / rate, rate, peak, out


def head_lost(samples, rate, onset, theme, probe=0.4, most=0.5, frame=0.04, hop=0.02):
    """How much of the beginning of a sound is missing in a recording: -> seconds (0.0 = complete), found by sliding the first
    `probe` seconds of the recording (from `onset`) along the beginning of the theme file `theme` (a path) until they look alike.
    A sound that is played on a sleeping sound card can lose its first notes while the card wakes up."""
    rec = fingerprint(samples, rate, onset, probe, frame, hop)
    tsmp, trate = load_wav(theme)
    ref = fingerprint(tsmp, trate, 0.0, probe + most, frame, hop)
    if len(rec) < 3 or len(ref) < len(rec):
        return 0.0
    best, lost = -9.0, 0.0
    for k in range(0, min(len(ref) - len(rec), int(most / hop)) + 1):
        sc = similarity(rec, ref[k:k + len(rec)])
        if sc > best + 1e-9:
            best, lost = sc, k * hop
    return lost


def in_order(found, wanted):
    """how many of `wanted` appear in `found`, in this order (other sounds in between are fine)"""
    i = 0
    for name in found:
        if i < len(wanted) and name == wanted[i]:
            i += 1
    return i


def main():
    if len(sys.argv) < 2:
        print(__doc__)
        return 2
    secs, rate, peak, heard = listen(sys.argv[1])
    print('recording: %.1f s, %d Hz, peak %d' % (secs, rate, peak))
    for t, ln, pk, name, sc, n2, s2 in heard:
        print('  %6.1f s  %4.1f s long  peak %5.0f  looks like %-22s (%.2f; next: %s %.2f)' % (t, ln, pk, name, sc, n2, s2))
    wanted = sys.argv[2:]
    if wanted:
        n = in_order([h[3] for h in heard], wanted)
        print('%d of %d expected sounds appear in this order' % (n, len(wanted)))
        return 0 if n == len(wanted) else 1
    return 0


if __name__ == '__main__':
    sys.exit(main())
