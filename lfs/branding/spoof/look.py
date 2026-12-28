"""What this computer tells every program about its hardware: read the way a program reads it, without any rights.

    machine(node)   processor, graphics card, memory, mainboard. /usr/lib/privos/spoof takes them before it changes anything: the real hardware
    look(node)      that, and everything with a serial number, and the network cards: what privos-hardware shows, as the user who starts it
"""
import glob
import json
import os
import re
import subprocess

ROOT = os.environ.get("PRIVOS_ROOT", "")                       # (tests)
HWLOOK = os.environ.get("PRIVOS_HWLOOK", "/usr/lib/privos/hwlook")
DMI = ("bios_vendor", "bios_version", "bios_date", "bios_release", "ec_firmware_release", "sys_vendor", "product_name", "product_version", "product_sku",
       "product_family", "board_vendor", "board_name", "board_version", "board_asset_tag", "chassis_vendor", "chassis_type", "chassis_version",
       "chassis_asset_tag")


def read(path, most=4096):
    try:
        with open(ROOT + path, "rb") as f:
            return f.read(most).decode("utf-8", "replace").strip("\0\n ")
    except OSError:
        return ""


def _files(pattern):
    n = len(ROOT)
    return [p[n:] for p in sorted(glob.glob(ROOT + pattern))]


def processor():
    out = {"name": "", "vendor": "", "family": 0, "model": 0, "stepping": 0, "threads": 0, "cores": 0, "l3": 0, "l3all": 0, "trap": False}
    text = read("/proc/cpuinfo", 1 << 20)
    first = {}
    for line in text.split("\n\n")[0].split("\n"):
        k, _, v = line.partition(":")
        first[k.strip()] = v.strip()
    out["name"], out["vendor"] = first.get("model name", ""), first.get("vendor_id", "")
    for k, n in (("family", "cpu family"), ("model", "model"), ("stepping", "stepping"), ("cores", "cpu cores")):
        if first.get(n, "").isdigit():
            out[k] = int(first[n])
    out["threads"] = len(re.findall(r"^processor\s*:", text, re.M))
    flags = first.get("flags", "").split()
    out["trap"], out["vm"] = "cpuid_fault" in flags, "hypervisor" in flags
    seen = {}
    for d in _files("/sys/devices/system/cpu/cpu[0-9]*/cache/index3"):
        size = read(d + "/size")
        if re.match(r"\d+K\Z", size):
            seen[read(d + "/shared_cpu_list")] = int(size[:-1])
    if seen:
        out["l3"], out["l3all"] = max(seen.values()), sum(seen.values())
    return out


def memory():
    m = re.search(r"^MemTotal:\s+(\d+) kB", read("/proc/meminfo"), re.M)
    return int(m[1]) if m else 0


def board():
    out = {}
    for k in DMI:
        if os.path.exists(ROOT + "/sys/class/dmi/id/" + k):
            out[k] = read("/sys/class/dmi/id/" + k)
    return out


def _clean(s):
    return " ".join("".join(c if c.isprintable() else " " for c in s).split())[:120]


def _udev(dev):
    out = {}
    for line in read("/run/udev/data/b" + dev, 65536).split("\n"):
        if line.startswith("E:") and "=" in line:
            k, v = line[2:].split("=", 1)
            out[k] = v
    return out


def disks():
    out = []
    for d in _files("/sys/block/*"):
        name = os.path.basename(d)
        if re.match(r"(loop|ram|zram|dm-|md|sr|fd|nbd)", name) or not os.path.exists(ROOT + d + "/device"):
            continue
        model = _clean(read(d + "/device/model")) or _clean(read(d + "/device/name"))
        serial = read(d + "/device/serial") or read(d + "/serial")
        if not serial:
            u = _udev(read(d + "/dev"))
            serial = u.get("ID_SERIAL_SHORT") or u.get("ID_SERIAL", "")
        if serial:
            out.append({"kind": "disk", "name": model or name, "number": _clean(serial)})
    return out


def usb():
    out = []
    for d in _files("/sys/bus/usb/devices/*"):
        base = os.path.basename(d)
        if ":" in base or base.startswith("usb"):              # (an interface, or the controller itself)
            continue
        serial = read(d + "/serial")
        if serial:
            out.append({"kind": "usb", "name": _clean(read(d + "/product")) or "USB", "number": _clean(serial)})
    return out


def _edid(raw):
    """-> (maker, model name, serial number)"""
    if len(raw) < 128 or raw[:8] != b"\0\xff\xff\xff\xff\xff\xff\0":
        return "", "", ""
    v = raw[8] << 8 | raw[9]
    maker = "".join(chr(64 + (v >> s & 31)) for s in (10, 5, 0))
    name, serial = "", str(int.from_bytes(raw[12:16], "little"))
    for i in range(54, 126, 18):
        d = raw[i:i + 18]
        if d[:3] == b"\0\0\0" and d[3] in (0xfc, 0xff):
            s = _clean(d[5:18].split(b"\n")[0].decode("latin-1"))
            if d[3] == 0xfc:
                name = s
            elif s:
                serial = s
    return maker, name, serial if serial.strip("0") else ""


def monitors():
    out = []
    for d in _files("/sys/class/drm/card*-*"):
        try:
            with open(ROOT + d + "/edid", "rb") as f:
                raw = f.read(4096)
        except OSError:
            continue
        maker, name, serial = _edid(raw)
        if serial:
            out.append({"kind": "monitor", "name": (maker + " " + name).strip(), "number": serial})
    return out


def batteries():
    out = []
    for d in _files("/sys/class/power_supply/*"):
        serial = read(d + "/serial_number")
        if serial.strip("0 "):
            out.append({"kind": "battery", "name": _clean(read(d + "/model_name")) or os.path.basename(d), "number": _clean(serial)})
    return out


def network():
    """the cards that are really there (no tunnels, no bridges)"""
    out = []
    for d in _files("/sys/class/net/*"):
        if os.path.exists(ROOT + d + "/device") and re.match(r"([0-9a-f]{2}:){5}[0-9a-f]{2}\Z", read(d + "/address")):
            out.append({"name": os.path.basename(d), "address": read(d + "/address"), "wifi": os.path.isdir(ROOT + d + "/wireless") or os.path.exists(ROOT + d + "/phy80211")})
    return out


def cards():
    """the graphics cards that are really there, as the bus calls them: ["10de:2d05", ...] (with or without a driver)"""
    out = []
    for d in _files("/sys/bus/pci/devices/*"):
        v, m = read(d + "/vendor"), read(d + "/device")
        if read(d + "/class").startswith("0x03") and v.startswith("0x") and m.startswith("0x"):
            out.append(v[2:] + ":" + m[2:])
    return sorted(out)


def node():
    """the card that draws (/usr/lib/privos/graphics has tried it), or """""
    try:
        with open(ROOT + "/run/privos/graphics.json") as f:
            for c in json.load(f)["cards"]:
                if c["result"] == "ok" and re.match(r"renderD\d+\Z", c["render"] or ""):
                    return "/dev/dri/" + c["render"]
    except (OSError, ValueError, KeyError, TypeError):
        pass
    return ""


def asked(node, **who):
    """what the hardware itself answers (hwlook). who: another user for it (subprocess: user, group, extra_groups)"""
    try:
        r = subprocess.run([HWLOOK, *([node] if node else [])], stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, timeout=20,
                           env={"PATH": "/usr/bin", "HOME": os.environ.get("HOME", "/"), "MESA_SHADER_CACHE_DISABLE": "true"}, **who)
        text = r.stdout.decode("utf-8", "replace").strip()
        if text and not text.endswith("}"):                    # (the driver has died on the way: the processor has answered before)
            text += "}"
        got = json.loads(text)
        return got if isinstance(got, dict) else {}
    except (OSError, ValueError, subprocess.SubprocessError):
        return {}


def machine(node="", **who):
    return {"cpu": processor(), "asked": asked(node, **who), "ram": memory(), "board": board(), "cards": cards()}


def numbers():
    return disks() + usb() + monitors() + batteries()


def look(node="", **who):
    return machine(node, **who) | {"numbers": numbers(), "net": network()}
