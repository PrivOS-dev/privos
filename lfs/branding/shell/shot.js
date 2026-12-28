.pragma library
// The arithmetic of the screenshot editor (tools/logictest.py runs it on the host). What was done to a picture is a list of steps, all of them in
// the pixels of the original picture. Cutting is a step like the others: so it can be undone like the others.

function clamp(v, lo, hi) { return Math.max(lo, Math.min(hi, v)); }
// two corners -> a rectangle on whole pixels, not outside of `v`
function rect(x1, y1, x2, y2, v) {
    const a = Math.round(clamp(Math.min(x1, x2), v.x, v.x + v.w)), b = Math.round(clamp(Math.min(y1, y2), v.y, v.y + v.h));
    const c = Math.round(clamp(Math.max(x1, x2), v.x, v.x + v.w)), d = Math.round(clamp(Math.max(y1, y2), v.y, v.y + v.h));
    return { x: a, y: b, w: c - a, h: d - b };
}
// what is left of a picture of w x h after the steps
function view(steps, w, h) {
    for (let i = steps.length - 1; i >= 0; --i)
        if (steps[i].kind === "crop") return { x: steps[i].x, y: steps[i].y, w: steps[i].w, h: steps[i].h };
    return { x: 0, y: 0, w: w, h: h };
}
function shapes(steps) { return steps.filter(s => s.kind !== "crop"); }
// the zoom that shows all of it; small pictures are enlarged a little
function fit(w, h, maxW, maxH) { return w > 0 && h > 0 && maxW > 0 && maxH > 0 ? Math.min(maxW / w, maxH / h, 2) : 1; }
// how thick a line and how large a letter is (size 0, 1, 2): in proportion to the picture, so that it looks the same on a small cut-out and on a 4K screen
function stroke(size, w, h) { return Math.max(2, Math.round(Math.sqrt(w * h) / 480)) * [1, 2, 4][size]; }
function letter(size, w, h) { return Math.max(13, Math.round(Math.sqrt(w * h) / 80)) * [1, 1.6, 2.6][size]; }
// is it worth keeping? A click without a movement makes no box
function real(s) {
    switch (s.kind) {
    case "crop": return s.w >= 8 && s.h >= 8;
    case "arrow": return Math.hypot(s.x2 - s.x1, s.y2 - s.y1) >= 6;
    case "pen": return s.points.length > 1;
    case "text": return s.text.trim() !== "";
    default: return s.w >= 3 && s.h >= 3;
    }
}
// an arrow from 1 to 2: the end of the line and the three corners of the head
function arrow(x1, y1, x2, y2, width) {
    const len = Math.hypot(x2 - x1, y2 - y1);
    if (len === 0) return { x: x2, y: y2, head: [{ x: x2, y: y2 }, { x: x2, y: y2 }, { x: x2, y: y2 }] };
    const ux = (x2 - x1) / len, uy = (y2 - y1) / len, l = Math.min(len, Math.max(12, width * 4)), half = l * 0.45;
    const bx = x2 - ux * l, by = y2 - uy * l;
    return { x: x2 - ux * l * 0.8, y: y2 - uy * l * 0.8, head: [{ x: x2, y: y2 }, { x: bx - uy * half, y: by + ux * half }, { x: bx + uy * half, y: by - ux * half }] };
}
// the name of the edited picture. A screenshot of PrivOS is replaced (what was blacked out must not stay behind in the old one),
// any other picture stays as it is and gets a neighbour
function isShot(path) { return /\/screenshot-\d{4}-\d\d-\d\d-\d{6}(-\d+)?\.png$/.test(path); }
function target(path, word) { return isShot(path) ? path : path.replace(/\.[^./]*$/, "") + " (" + word + ").png"; }
