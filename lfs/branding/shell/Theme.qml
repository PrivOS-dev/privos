pragma Singleton
import QtQuick
import Quickshell

// PrivOS shell: colors match the Hyprland / kitty configuration
Singleton {
    // the "clean" look of Plume: black, greys, straight corners, thin lines, one flat bar over the whole width
    readonly property color bg: "#000000"
    readonly property color bgAlt: "#0c0c0c"
    readonly property color line: "#2a2a2a"
    readonly property color text: "#c6c6c6"
    readonly property color sub: "#9b9b9b"
    readonly property color dim: "#747474"
    readonly property color accent: plain ? "#f0f0f0" : Prefs.get("accent", "#f0f0f0")          // Settings > Appearance
    readonly property bool plain: ["#f0f0f0", "#ebebf0"].includes(String(Prefs.get("accent", "#f0f0f0")))     // the grey (#ebebf0: how it was saved before)
    readonly property color soft: plain ? "#b2b2b2" : String(Prefs.get("accent", "")) === "#8c5cff" ? "#b98cff" : Qt.lighter(accent, 1.35)   // next to the accent
    readonly property int radius: 0       // every corner of the shell: straight
    // text and icons that sit ON a solid accent fill (a light grey accent needs dark ink, the coloured ones white)
    readonly property color accentInk: (0.299 * accent.r + 0.587 * accent.g + 0.114 * accent.b) > 0.6 ? "#000000" : "#ffffff"
    // what something means keeps a colour, but a quiet one
    readonly property color red: "#cf7078"
    readonly property color green: "#9cc3a4"
    readonly property color amber: "#d8b36a"
    readonly property color teal: "#86bdb7"       // the Gateway desktop (wallpaper, panel)
    readonly property color pink: "#cf93b2"       // the Private session (wallpaper, bar)
    readonly property color panel: Qt.rgba(0, 0, 0, 0.88)         // windows and cards of the shell: black, the picture shines through a little
    readonly property color edge: Qt.rgba(accent.r, accent.g, accent.b, 0.2)
    function tint(alpha) { return Qt.rgba(accent.r, accent.g, accent.b, alpha); }     // the accent colour, see-through (selected rows)

    readonly property string font: "JetBrainsMono Nerd Font"
    readonly property int fontSize: 13
    readonly property int gap: 8          // distance to the screen edge
    readonly property bool bigBar: Prefs.get("bigBar", false)      // Settings > Appearance: a larger bar, for eyes or screens that want it
    readonly property int bar: bigBar ? 30 : 22                    // height of the bar
    readonly property int barFont: bigBar ? 13 : 10

    // Nerd Font (Material Design Icons) glyphs by code point
    function glyph(cp) { return String.fromCodePoint(cp); }
    readonly property string iconLock: glyph(0xF033E)
    readonly property string iconShield: glyph(0xF0499)
    readonly property string iconShieldOff: glyph(0xF099D)
    readonly property string iconMemory: glyph(0xF035B)
    readonly property string iconSearch: glyph(0xF0349)
    readonly property string iconApps: glyph(0xF003B)
    readonly property string iconPower: glyph(0xF0425)
    readonly property string iconRestart: glyph(0xF0709)
    readonly property string iconLogout: glyph(0xF0343)
    readonly property string iconRouter: glyph(0xF1087)
    readonly property string iconGhost: glyph(0xF02A0)
    readonly property string iconPlay: glyph(0xF040A)
    readonly property string iconSleep: glyph(0xF0904)
    readonly property string iconMusic: glyph(0xF075A)
    readonly property string iconPause: glyph(0xF03E4)
    readonly property string iconNext: glyph(0xF04AD)
    readonly property string iconPrevious: glyph(0xF04AE)
    // battery: the glyph for a charge in tens of percent (index 0 .. 10); with the plug when it is charging
    readonly property var iconBattery: [glyph(0xF008E), glyph(0xF007A), glyph(0xF007B), glyph(0xF007C), glyph(0xF007D), glyph(0xF007E),
                                        glyph(0xF007F), glyph(0xF0080), glyph(0xF0081), glyph(0xF0082), glyph(0xF0079)]
    readonly property var iconBatteryCharging: [glyph(0xF089C), glyph(0xF089C), glyph(0xF0086), glyph(0xF0087), glyph(0xF0088), glyph(0xF089D),
                                                glyph(0xF0089), glyph(0xF089E), glyph(0xF008A), glyph(0xF008B), glyph(0xF0085)]
    readonly property string iconBatteryAlert: glyph(0xF0083)
    readonly property string iconBatteryUnknown: glyph(0xF0091)
    readonly property string iconBrightness: glyph(0xF00E0)
    readonly property string iconVolumeHigh: glyph(0xF057E)
    readonly property string iconVolumeMedium: glyph(0xF0580)
    readonly property string iconVolumeLow: glyph(0xF057F)
    readonly property string iconVolumeOff: glyph(0xF0581)
    readonly property string iconMic: glyph(0xF036C)
    readonly property string iconMicOff: glyph(0xF036D)
    readonly property string iconCast: glyph(0xF1483)            // a screen with an arrow: somebody sees it
    readonly property var iconWifi: [glyph(0xF091F), glyph(0xF0922), glyph(0xF0925), glyph(0xF0928)]     // Wi-Fi with 1 to 4 bars
    readonly property string iconWifiNone: glyph(0xF092F)       // Wi-Fi on, not connected
    readonly property string iconWifiOff: glyph(0xF092D)        // Wi-Fi off

    // ---- animations (Settings > Appearance): "full", "reduced" or "off"; "auto" (the default) takes "full" when the graphics
    // card draws or the computer has four or more processor cores, and "reduced" on a smaller one where the processor draws everything.
    // hyprland.lua makes the same choice for the windows (privos_animations). Old settings: true was "full", false was "off".
    readonly property string animSetting: {            // what Settings holds: auto, full, reduced or off
        const v = Prefs.get("animations", "auto");
        if (v === true) return "full";
        if (v === false) return "off";
        return v === "full" || v === "reduced" || v === "off" ? v : "auto";
    }
    readonly property string animProfile: animSetting !== "auto" ? animSetting : Quickshell.env("PRIVOS_DRAW") === "card" || Number(Quickshell.env("PRIVOS_CPUS") ?? 2) >= 4 ? "full" : "reduced"
    readonly property real animScale: animProfile === "off" ? 0 : animProfile === "reduced" ? 0.55 : 1
    function dur(ms) { return Math.round(ms * animScale); }
    // quick start, soft landing (the same curve the windows use): control points for Easing.BezierSpline
    readonly property var easeOut: [0.16, 1.0, 0.3, 1.0, 1.0, 1.0]
}
