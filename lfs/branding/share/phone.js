// ChaCha20-Poly1305 (RFC 8439) for the page that the phone shows. That page comes without HTTPS: a computer at home has no certificate that a phone would
// believe, and without HTTPS a browser gives a page no encryption of its own (crypto.subtle). tools/sharetest.py compares every size with OpenSSL.
"use strict";

// XORs `data` with the key stream, in place. key: 32 bytes, nonce: 12 bytes, data: Uint8Array that begins at the start of its buffer
function chacha(key, nonce, counter, data) {
    const k = new DataView(key.buffer, key.byteOffset, 32), n = new DataView(nonce.buffer, nonce.byteOffset, 12);
    const s = new Int32Array(16), w = new Int32Array(16), stream = new Uint8Array(w.buffer);
    s[0] = 0x61707865; s[1] = 0x3320646e; s[2] = 0x79622d32; s[3] = 0x6b206574;
    for (let i = 0; i < 8; ++i) s[4 + i] = k.getInt32(4 * i, true);
    s[12] = counter;
    for (let i = 0; i < 3; ++i) s[13 + i] = n.getInt32(4 * i, true);
    const words = new Int32Array(data.buffer, 0, data.length >>> 2);
    for (let at = 0; at < data.length; at += 64) {
        let a = s[0], b = s[1], c = s[2], d = s[3], e = s[4], f = s[5], g = s[6], h = s[7], i = s[8], j = s[9], l = s[10], m = s[11], o = s[12], p = s[13], q = s[14], r = s[15];
        for (let round = 0; round < 10; ++round) {
            a = a + e | 0; o ^= a; o = o << 16 | o >>> 16; i = i + o | 0; e ^= i; e = e << 12 | e >>> 20; a = a + e | 0; o ^= a; o = o << 8 | o >>> 24; i = i + o | 0; e ^= i; e = e << 7 | e >>> 25;
            b = b + f | 0; p ^= b; p = p << 16 | p >>> 16; j = j + p | 0; f ^= j; f = f << 12 | f >>> 20; b = b + f | 0; p ^= b; p = p << 8 | p >>> 24; j = j + p | 0; f ^= j; f = f << 7 | f >>> 25;
            c = c + g | 0; q ^= c; q = q << 16 | q >>> 16; l = l + q | 0; g ^= l; g = g << 12 | g >>> 20; c = c + g | 0; q ^= c; q = q << 8 | q >>> 24; l = l + q | 0; g ^= l; g = g << 7 | g >>> 25;
            d = d + h | 0; r ^= d; r = r << 16 | r >>> 16; m = m + r | 0; h ^= m; h = h << 12 | h >>> 20; d = d + h | 0; r ^= d; r = r << 8 | r >>> 24; m = m + r | 0; h ^= m; h = h << 7 | h >>> 25;
            a = a + f | 0; r ^= a; r = r << 16 | r >>> 16; l = l + r | 0; f ^= l; f = f << 12 | f >>> 20; a = a + f | 0; r ^= a; r = r << 8 | r >>> 24; l = l + r | 0; f ^= l; f = f << 7 | f >>> 25;
            b = b + g | 0; o ^= b; o = o << 16 | o >>> 16; m = m + o | 0; g ^= m; g = g << 12 | g >>> 20; b = b + g | 0; o ^= b; o = o << 8 | o >>> 24; m = m + o | 0; g ^= m; g = g << 7 | g >>> 25;
            c = c + h | 0; p ^= c; p = p << 16 | p >>> 16; i = i + p | 0; h ^= i; h = h << 12 | h >>> 20; c = c + h | 0; p ^= c; p = p << 8 | p >>> 24; i = i + p | 0; h ^= i; h = h << 7 | h >>> 25;
            d = d + e | 0; q ^= d; q = q << 16 | q >>> 16; j = j + q | 0; e ^= j; e = e << 12 | e >>> 20; d = d + e | 0; q ^= d; q = q << 8 | q >>> 24; j = j + q | 0; e ^= j; e = e << 7 | e >>> 25;
        }
        w[0] = a + s[0]; w[1] = b + s[1]; w[2] = c + s[2]; w[3] = d + s[3]; w[4] = e + s[4]; w[5] = f + s[5]; w[6] = g + s[6]; w[7] = h + s[7];
        w[8] = i + s[8]; w[9] = j + s[9]; w[10] = l + s[10]; w[11] = m + s[11]; w[12] = o + s[12]; w[13] = p + s[13]; w[14] = q + s[14]; w[15] = r + s[15];
        s[12] = s[12] + 1 | 0;
        const left = data.length - at;
        if (left >= 64) { const x = at >>> 2; for (let y = 0; y < 16; ++y) words[x + y] ^= w[y]; }
        else for (let y = 0; y < left; ++y) data[at + y] ^= stream[y];
    }
    return data;
}

// the 16 bytes that nobody can make without the key. The numbers are kept in six parts of 22 bits: a product of two and the sum of six of them still fit
// exactly into a number of JavaScript (53 bits); 2^132 is 20 (mod 2^130 - 5)
function poly1305(key, data) {
    const t = new DataView(key.buffer, key.byteOffset, 32), v = new DataView(data.buffer, data.byteOffset, data.length), M = 0x3fffff, Q = 4194304;
    const k0 = t.getUint32(0, true) & 0x0fffffff, k1 = t.getUint32(4, true) & 0x0ffffffc, k2 = t.getUint32(8, true) & 0x0ffffffc, k3 = t.getUint32(12, true) & 0x0ffffffc;
    const r0 = k0 & M, r1 = (k0 >>> 22 | k1 << 10) & M, r2 = (k1 >>> 12 | k2 << 20) & M, r3 = k2 >>> 2 & M, r4 = (k2 >>> 24 | k3 << 8) & M, r5 = k3 >>> 14;
    const s1 = 20 * r1, s2 = 20 * r2, s3 = 20 * r3, s4 = 20 * r4, s5 = 20 * r5;
    let h0 = 0, h1 = 0, h2 = 0, h3 = 0, h4 = 0, h5 = 0;
    for (let at = 0; at < data.length; at += 16) {
        let t0, t1, t2, t3, one = 1 << 18;
        if (data.length - at >= 16) { t0 = v.getUint32(at, true); t1 = v.getUint32(at + 4, true); t2 = v.getUint32(at + 8, true); t3 = v.getUint32(at + 12, true); }
        else {
            const last = new Uint8Array(16), z = new DataView(last.buffer);
            last.set(data.subarray(at));
            last[data.length - at] = 1;
            one = 0;
            t0 = z.getUint32(0, true); t1 = z.getUint32(4, true); t2 = z.getUint32(8, true); t3 = z.getUint32(12, true);
        }
        h0 += t0 & M; h1 += (t0 >>> 22 | t1 << 10) & M; h2 += (t1 >>> 12 | t2 << 20) & M; h3 += t2 >>> 2 & M; h4 += (t2 >>> 24 | t3 << 8) & M; h5 += t3 >>> 14 | one;
        let d0 = h0 * r0 + h1 * s5 + h2 * s4 + h3 * s3 + h4 * s2 + h5 * s1, c = d0 / Q | 0;
        let d1 = h0 * r1 + h1 * r0 + h2 * s5 + h3 * s4 + h4 * s3 + h5 * s2 + c; d0 -= c * Q; c = d1 / Q | 0;
        let d2 = h0 * r2 + h1 * r1 + h2 * r0 + h3 * s5 + h4 * s4 + h5 * s3 + c; d1 -= c * Q; c = d2 / Q | 0;
        let d3 = h0 * r3 + h1 * r2 + h2 * r1 + h3 * r0 + h4 * s5 + h5 * s4 + c; d2 -= c * Q; c = d3 / Q | 0;
        let d4 = h0 * r4 + h1 * r3 + h2 * r2 + h3 * r1 + h4 * r0 + h5 * s5 + c; d3 -= c * Q; c = d4 / Q | 0;
        let d5 = h0 * r5 + h1 * r4 + h2 * r3 + h3 * r2 + h4 * r1 + h5 * r0 + c; d4 -= c * Q; c = d5 / Q | 0;
        d5 -= c * Q; d0 += c * 20; c = d0 / Q | 0; d0 -= c * Q; d1 += c;
        h0 = d0; h1 = d1; h2 = d2; h3 = d3; h4 = d4; h5 = d5;
    }
    // everything into its place, then once less 2^130 - 5 if it is still that large
    let h = [h0, h1, h2, h3, h4, h5];
    const carry = x => { for (let i = 0; i < 5; ++i) { const c = Math.floor(x[i] / Q); x[i] -= c * Q; x[i + 1] += c; } return x; };
    for (let i = 0; i < 2; ++i) { carry(h); const top = Math.floor(h[5] / 1048576); h[5] -= top * 1048576; h[0] += top * 5; }
    carry(h);
    const g = carry([h[0] + 5, h[1], h[2], h[3], h[4], h[5]]);
    if (g[5] >= 1048576) { g[5] -= 1048576; h = g; }
    const word = [h[0] | h[1] << 22, h[1] >>> 10 | h[2] << 12, h[2] >>> 20 | h[3] << 2 | h[4] << 24, h[4] >>> 8 | h[5] << 14], out = new Uint8Array(16), o = new DataView(out.buffer);
    for (let i = 0, c = 0; i < 4; ++i) { c += (word[i] >>> 0) + t.getUint32(16 + 4 * i, true); o.setUint32(4 * i, c >>> 0, true); c = c > 0xffffffff ? 1 : 0; }
    return out;
}

function mark(key, nonce, sealed) {
    const pad = (16 - sealed.length % 16) % 16, all = new Uint8Array(sealed.length + pad + 16), v = new DataView(all.buffer);
    all.set(sealed);
    v.setUint32(sealed.length + pad + 8, sealed.length, true);
    return poly1305(chacha(key, nonce, 0, new Uint8Array(32)), all);
}
// -> the encrypted bytes and the mark behind them
function seal(key, nonce, data) {
    const out = new Uint8Array(data.length + 16), text = chacha(key, nonce, 1, new Uint8Array(data));
    out.set(text);
    out.set(mark(key, nonce, text), data.length);
    return out;
}
// -> the bytes, or null when the mark is wrong
function unseal(key, nonce, sealed) {
    if (sealed.length < 16) return null;
    const text = new Uint8Array(sealed.subarray(0, sealed.length - 16)), good = mark(key, nonce, text);
    let bad = 0;
    for (let i = 0; i < 16; ++i) bad |= good[i] ^ sealed[text.length + i];
    return bad === 0 ? chacha(key, nonce, 1, text) : null;
}
