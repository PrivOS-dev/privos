import QtQuick

// A QR code: rows of "0" and "1" from the helper (qr.py). Black on white with a white rim whatever the colours of the desktop are: every camera reads that.
Rectangle {
    id: pic
    property var rows: []
    property int most: 300                     // it is as large as fits into this
    readonly property int count: rows.length + 8
    readonly property int dot: rows.length === 0 ? 1 : Math.max(1, Math.floor(most / count))
    implicitWidth: rows.length === 0 ? most : count * dot
    implicitHeight: implicitWidth
    color: "white"
    onRowsChanged: canvas.requestPaint()

    Canvas {
        id: canvas
        anchors.fill: parent
        antialiasing: false
        smooth: false
        onPaint: {
            const c = getContext("2d"), d = pic.dot;
            c.fillStyle = "#ffffff";
            c.fillRect(0, 0, width, height);
            c.fillStyle = "#000000";
            pic.rows.forEach((r, y) => {
                for (let x = 0; x < r.length; ++x) {
                    const from = x;
                    while (x < r.length && r.charAt(x) === "1") ++x;
                    if (x > from) c.fillRect((from + 4) * d, (y + 4) * d, (x - from) * d, d);
                }
            });
        }
    }
}
