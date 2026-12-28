.pragma library
// The night light: which colour temperature belongs to a minute of the day. Pure functions (tools/logictest.py runs them on the host).

const NEUTRAL = 6500;           // kelvin: the colours as they are
const FADE = 30;                // minutes from neutral to warm in the evening, and back in the morning

// Settings speaks of warmth, 10 to 100 percent: 6050 to 2000 kelvin
function kelvinOf(warmth) { return Math.round(NEUTRAL - 45 * Math.max(10, Math.min(100, warmth))); }

// how many minutes the clock needs from a to b (minutes after midnight; b may be on the next day)
function minutes(a, b) { return ((b - a) % 1440 + 1440) % 1440; }

// mode: "off", "evening" (between from and to) or "always"
function at(mode, from, to, warmth, minute) {
    if (mode === "always") return kelvinOf(warmth);
    const night = minutes(from, to), t = minutes(from, minute);
    if (mode !== "evening" || t >= night) return NEUTRAL;
    const fade = Math.min(FADE, night / 2);
    const k = Math.min(1, (t + 1) / fade, (night - t) / fade);
    return Math.round(NEUTRAL + (kelvinOf(warmth) - NEUTRAL) * k);
}

// the picture filter for a card that cannot do it by itself; c: the factors for red, green and blue
function shader(c) {
    const v = c.map(x => Math.max(0, Math.min(1, Number(x) || 0)).toFixed(4)).join(", ");
    return "#version 300 es\nprecision highp float;\nin vec2 v_texcoord;\nlayout(location = 0) out vec4 fragColor;\nuniform sampler2D tex;\n"
        + "void main() {\n    vec4 c = texture(tex, v_texcoord);\n    fragColor = vec4(c.rgb * vec3(" + v + "), c.a);\n}\n";
}
