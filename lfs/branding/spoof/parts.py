"""PrivOS "Hardware Spoof": which other hardware fits this one, so that hardly anything changes for programs.

Never more than there is: another processor has the same cores, the same abilities and no larger cache; a graphics card is a weaker one of the same
generation; the memory is at most what is there. What fits is looked up by the exact name. Hardware that is not in these lists stays as it is.
"""
import re

# ---- processors: groups that a program cannot tell apart except by name, speed and cache (same family, model, cores, threads)
#      name | basic MHz | highest MHz | KiB of one L3 cache | KiB of all of them
_CPUS = """
AMD Ryzen 7 1800X Eight-Core Processor|3600|4000|8192|16384
AMD Ryzen 7 1700X Eight-Core Processor|3400|3800|8192|16384
AMD Ryzen 7 1700 Eight-Core Processor|3000|3700|8192|16384

AMD Ryzen 5 1600X Six-Core Processor|3600|4000|8192|16384
AMD Ryzen 5 1600 Six-Core Processor|3200|3600|8192|16384

AMD Ryzen 7 2700X Eight-Core Processor|3700|4300|8192|16384
AMD Ryzen 7 2700 Eight-Core Processor|3200|4100|8192|16384

AMD Ryzen 5 2600X Six-Core Processor|3600|4200|8192|16384
AMD Ryzen 5 2600 Six-Core Processor|3400|3900|8192|16384

AMD Ryzen 9 3900XT 12-Core Processor|3800|4700|16384|65536
AMD Ryzen 9 3900X 12-Core Processor|3800|4600|16384|65536
AMD Ryzen 9 3900 12-Core Processor|3100|4300|16384|65536

AMD Ryzen 7 3800XT 8-Core Processor|3900|4700|16384|32768
AMD Ryzen 7 3800X 8-Core Processor|3900|4500|16384|32768
AMD Ryzen 7 3700X 8-Core Processor|3600|4400|16384|32768

AMD Ryzen 5 3600XT 6-Core Processor|3800|4500|16384|32768
AMD Ryzen 5 3600X 6-Core Processor|3800|4400|16384|32768
AMD Ryzen 5 3600 6-Core Processor|3600|4200|16384|32768

AMD Ryzen 9 5950X 16-Core Processor|3400|4900|32768|65536
AMD Ryzen 9 5900XT 16-Core Processor|3300|4800|32768|65536

AMD Ryzen 9 5900X 12-Core Processor|3700|4800|32768|65536
AMD Ryzen 9 5900 12-Core Processor|3000|4700|32768|65536

AMD Ryzen 7 5800X3D 8-Core Processor|3400|4500|98304|98304
AMD Ryzen 7 5700X3D 8-Core Processor|3000|4100|98304|98304
AMD Ryzen 7 5800XT 8-Core Processor|3800|4800|32768|32768
AMD Ryzen 7 5800X 8-Core Processor|3800|4700|32768|32768
AMD Ryzen 7 5700X 8-Core Processor|3400|4600|32768|32768

AMD Ryzen 5 5600X3D 6-Core Processor|3300|4400|98304|98304
AMD Ryzen 5 5500X3D 6-Core Processor|3000|4000|98304|98304
AMD Ryzen 5 5600X 6-Core Processor|3700|4600|32768|32768
AMD Ryzen 5 5600 6-Core Processor|3500|4400|32768|32768

AMD Ryzen 9 5900HX with Radeon Graphics|3300|4600|16384|16384
AMD Ryzen 7 5800H with Radeon Graphics|3200|4400|16384|16384
AMD Ryzen 7 5800HS with Radeon Graphics|2800|4400|16384|16384

AMD Ryzen 9 4900H with Radeon Graphics|3300|4400|4096|8192
AMD Ryzen 7 4800H with Radeon Graphics|2900|4200|4096|8192
AMD Ryzen 7 4800HS with Radeon Graphics|2900|4200|4096|8192

AMD Ryzen 9 6900HX with Radeon Graphics|3300|4900|16384|16384
AMD Ryzen 7 6800H with Radeon Graphics|3200|4700|16384|16384
AMD Ryzen 7 6800HS with Radeon Graphics|3200|4700|16384|16384

AMD Ryzen 9 7950X3D 16-Core Processor|4200|5700|98304|131072
AMD Ryzen 9 7950X 16-Core Processor|4500|5700|32768|65536

AMD Ryzen 9 7900X3D 12-Core Processor|4400|5600|98304|131072
AMD Ryzen 9 7900X 12-Core Processor|4700|5600|32768|65536
AMD Ryzen 9 7900 12-Core Processor|3700|5400|32768|65536

AMD Ryzen 7 7800X3D 8-Core Processor|4200|5000|98304|98304
AMD Ryzen 7 7700X 8-Core Processor|4500|5400|32768|32768
AMD Ryzen 7 7700 8-Core Processor|3800|5300|32768|32768

AMD Ryzen 5 7600X 6-Core Processor|4700|5300|32768|32768
AMD Ryzen 5 7600 6-Core Processor|3800|5100|32768|32768
AMD Ryzen 5 7500F 6-Core Processor|3700|5000|32768|32768

AMD Ryzen 9 9950X3D 16-Core Processor|4300|5700|98304|131072
AMD Ryzen 9 9950X 16-Core Processor|4300|5700|32768|65536

AMD Ryzen 9 9900X3D 12-Core Processor|4400|5500|98304|131072
AMD Ryzen 9 9900X 12-Core Processor|4400|5600|32768|65536

AMD Ryzen 7 9800X3D 8-Core Processor|4700|5200|98304|98304
AMD Ryzen 7 9700X 8-Core Processor|3800|5500|32768|32768

AMD Ryzen 5 9600X 6-Core Processor|3900|5400|32768|32768
AMD Ryzen 5 9600 6-Core Processor|3800|5200|32768|32768

Intel(R) Core(TM) i7-6700K CPU @ 4.00GHz|4000|4200|8192|8192
Intel(R) Core(TM) i7-6700 CPU @ 3.40GHz|3400|4000|8192|8192

Intel(R) Core(TM) i5-6600K CPU @ 3.50GHz|3500|3900|6144|6144
Intel(R) Core(TM) i5-6600 CPU @ 3.30GHz|3300|3900|6144|6144
Intel(R) Core(TM) i5-6500 CPU @ 3.20GHz|3200|3600|6144|6144
Intel(R) Core(TM) i5-6400 CPU @ 2.70GHz|2700|3300|6144|6144

Intel(R) Core(TM) i7-7700K CPU @ 4.20GHz|4200|4500|8192|8192
Intel(R) Core(TM) i7-7700 CPU @ 3.60GHz|3600|4200|8192|8192

Intel(R) Core(TM) i5-7600K CPU @ 3.80GHz|3800|4200|6144|6144
Intel(R) Core(TM) i5-7600 CPU @ 3.50GHz|3500|4100|6144|6144
Intel(R) Core(TM) i5-7500 CPU @ 3.40GHz|3400|3800|6144|6144
Intel(R) Core(TM) i5-7400 CPU @ 3.00GHz|3000|3500|6144|6144

Intel(R) Core(TM) i7-8700K CPU @ 3.70GHz|3700|4700|12288|12288
Intel(R) Core(TM) i7-8700 CPU @ 3.20GHz|3200|4600|12288|12288

Intel(R) Core(TM) i5-8600K CPU @ 3.60GHz|3600|4300|9216|9216
Intel(R) Core(TM) i5-8500 CPU @ 3.00GHz|3000|4100|9216|9216
Intel(R) Core(TM) i5-8400 CPU @ 2.80GHz|2800|4000|9216|9216

Intel(R) Core(TM) i9-9900K CPU @ 3.60GHz|3600|5000|16384|16384
Intel(R) Core(TM) i9-9900KF CPU @ 3.60GHz|3600|5000|16384|16384
Intel(R) Core(TM) i9-9900 CPU @ 3.10GHz|3100|5000|16384|16384

Intel(R) Core(TM) i7-9700K CPU @ 3.60GHz|3600|4900|12288|12288
Intel(R) Core(TM) i7-9700KF CPU @ 3.60GHz|3600|4900|12288|12288
Intel(R) Core(TM) i7-9700 CPU @ 3.00GHz|3000|4700|12288|12288
Intel(R) Core(TM) i7-9700F CPU @ 3.00GHz|3000|4700|12288|12288

Intel(R) Core(TM) i5-9600K CPU @ 3.70GHz|3700|4600|9216|9216
Intel(R) Core(TM) i5-9600KF CPU @ 3.70GHz|3700|4600|9216|9216
Intel(R) Core(TM) i5-9500 CPU @ 3.00GHz|3000|4400|9216|9216
Intel(R) Core(TM) i5-9400 CPU @ 2.90GHz|2900|4100|9216|9216
Intel(R) Core(TM) i5-9400F CPU @ 2.90GHz|2900|4100|9216|9216

Intel(R) Core(TM) i7-8750H CPU @ 2.20GHz|2200|4100|9216|9216
Intel(R) Core(TM) i7-9750H CPU @ 2.60GHz|2600|4500|12288|12288

Intel(R) Core(TM) i9-10900K CPU @ 3.70GHz|3700|5300|20480|20480
Intel(R) Core(TM) i9-10900KF CPU @ 3.70GHz|3700|5300|20480|20480
Intel(R) Core(TM) i9-10850K CPU @ 3.60GHz|3600|5200|20480|20480
Intel(R) Core(TM) i9-10900 CPU @ 2.80GHz|2800|5200|20480|20480

Intel(R) Core(TM) i7-10700K CPU @ 3.80GHz|3800|5100|16384|16384
Intel(R) Core(TM) i7-10700KF CPU @ 3.80GHz|3800|5100|16384|16384
Intel(R) Core(TM) i7-10700 CPU @ 2.90GHz|2900|4800|16384|16384
Intel(R) Core(TM) i7-10700F CPU @ 2.90GHz|2900|4800|16384|16384

Intel(R) Core(TM) i5-10600K CPU @ 4.10GHz|4100|4800|12288|12288
Intel(R) Core(TM) i5-10600KF CPU @ 4.10GHz|4100|4800|12288|12288
Intel(R) Core(TM) i5-10500 CPU @ 3.10GHz|3100|4500|12288|12288
Intel(R) Core(TM) i5-10400 CPU @ 2.90GHz|2900|4300|12288|12288
Intel(R) Core(TM) i5-10400F CPU @ 2.90GHz|2900|4300|12288|12288

11th Gen Intel(R) Core(TM) i9-11900K @ 3.50GHz|3500|5300|16384|16384
11th Gen Intel(R) Core(TM) i7-11700K @ 3.60GHz|3600|5000|16384|16384
11th Gen Intel(R) Core(TM) i7-11700KF @ 3.60GHz|3600|5000|16384|16384
11th Gen Intel(R) Core(TM) i9-11900 @ 2.50GHz|2500|5200|16384|16384
11th Gen Intel(R) Core(TM) i7-11700 @ 2.50GHz|2500|4900|16384|16384
11th Gen Intel(R) Core(TM) i7-11700F @ 2.50GHz|2500|4900|16384|16384

11th Gen Intel(R) Core(TM) i5-11600K @ 3.90GHz|3900|4900|12288|12288
11th Gen Intel(R) Core(TM) i5-11600KF @ 3.90GHz|3900|4900|12288|12288
11th Gen Intel(R) Core(TM) i5-11500 @ 2.70GHz|2700|4600|12288|12288
11th Gen Intel(R) Core(TM) i5-11400 @ 2.60GHz|2600|4400|12288|12288
11th Gen Intel(R) Core(TM) i5-11400F @ 2.60GHz|2600|4400|12288|12288

11th Gen Intel(R) Core(TM) i7-1165G7 @ 2.80GHz|2800|4700|12288|12288
11th Gen Intel(R) Core(TM) i5-1135G7 @ 2.40GHz|2400|4200|8192|8192

12th Gen Intel(R) Core(TM) i9-12900K|3200|5200|30720|30720
12th Gen Intel(R) Core(TM) i9-12900KF|3200|5200|30720|30720
12th Gen Intel(R) Core(TM) i9-12900|2400|5100|30720|30720

12th Gen Intel(R) Core(TM) i7-12700K|3600|5000|25600|25600
12th Gen Intel(R) Core(TM) i7-12700KF|3600|5000|25600|25600
12th Gen Intel(R) Core(TM) i7-12700|2100|4900|25600|25600
12th Gen Intel(R) Core(TM) i7-12700F|2100|4900|25600|25600

12th Gen Intel(R) Core(TM) i5-12600K|3700|4900|20480|20480
12th Gen Intel(R) Core(TM) i5-12600KF|3700|4900|20480|20480

12th Gen Intel(R) Core(TM) i5-12600|3300|4800|18432|18432
12th Gen Intel(R) Core(TM) i5-12500|3000|4600|18432|18432
12th Gen Intel(R) Core(TM) i5-12400|2500|4400|18432|18432
12th Gen Intel(R) Core(TM) i5-12400F|2500|4400|18432|18432

12th Gen Intel(R) Core(TM) i9-12900H|2500|5000|24576|24576
12th Gen Intel(R) Core(TM) i7-12700H|2300|4700|24576|24576

12th Gen Intel(R) Core(TM) i7-1260P|2100|4700|18432|18432
12th Gen Intel(R) Core(TM) i5-1240P|1700|4400|12288|12288

12th Gen Intel(R) Core(TM) i7-1255U|1700|4700|12288|12288
12th Gen Intel(R) Core(TM) i5-1235U|1300|4400|12288|12288

13th Gen Intel(R) Core(TM) i9-13900K|3000|5800|36864|36864
13th Gen Intel(R) Core(TM) i9-13900KF|3000|5800|36864|36864
13th Gen Intel(R) Core(TM) i9-13900|2000|5600|36864|36864
13th Gen Intel(R) Core(TM) i9-13900F|2000|5600|36864|36864

Intel(R) Core(TM) i9-14900K|3200|6000|36864|36864
Intel(R) Core(TM) i9-14900KF|3200|6000|36864|36864
Intel(R) Core(TM) i9-14900|2000|5800|36864|36864
Intel(R) Core(TM) i9-14900F|2000|5800|36864|36864

13th Gen Intel(R) Core(TM) i7-13700K|3400|5400|30720|30720
13th Gen Intel(R) Core(TM) i7-13700KF|3400|5400|30720|30720
13th Gen Intel(R) Core(TM) i7-13700|2100|5200|30720|30720
13th Gen Intel(R) Core(TM) i7-13700F|2100|5200|30720|30720

Intel(R) Core(TM) i7-14700K|3400|5600|33792|33792
Intel(R) Core(TM) i7-14700KF|3400|5600|33792|33792
Intel(R) Core(TM) i7-14700|2100|5400|33792|33792
Intel(R) Core(TM) i7-14700F|2100|5400|33792|33792

13th Gen Intel(R) Core(TM) i5-13600K|3500|5100|24576|24576
13th Gen Intel(R) Core(TM) i5-13600KF|3500|5100|24576|24576

Intel(R) Core(TM) i5-14600K|3500|5300|24576|24576
Intel(R) Core(TM) i5-14600KF|3500|5300|24576|24576

13th Gen Intel(R) Core(TM) i5-13400|2500|4600|20480|20480
13th Gen Intel(R) Core(TM) i5-13400F|2500|4600|20480|20480

Intel(R) Core(TM) i5-14400|2500|4700|20480|20480
Intel(R) Core(TM) i5-14400F|2500|4700|20480|20480

13th Gen Intel(R) Core(TM) i9-13900H|2600|5400|24576|24576
13th Gen Intel(R) Core(TM) i7-13700H|2400|5000|24576|24576

13th Gen Intel(R) Core(TM) i7-1355U|1700|5000|12288|12288
13th Gen Intel(R) Core(TM) i5-1335U|1300|4600|12288|12288

Intel(R) Core(TM) Ultra 9 285K|3700|5700|36864|36864
Intel(R) Core(TM) Ultra 9 285|2500|5600|36864|36864

Intel(R) Core(TM) Ultra 7 265K|3900|5500|30720|30720
Intel(R) Core(TM) Ultra 7 265KF|3900|5500|30720|30720
Intel(R) Core(TM) Ultra 7 265|2400|5300|30720|30720
Intel(R) Core(TM) Ultra 7 265F|2400|5300|30720|30720

Intel(R) Core(TM) Ultra 5 245K|4200|5200|24576|24576
Intel(R) Core(TM) Ultra 5 245KF|4200|5200|24576|24576
Intel(R) Core(TM) Ultra 5 245|3500|5100|24576|24576
"""


def _groups(text):
    out = []
    for block in text.strip().split("\n\n"):
        g = []
        for line in block.split("\n"):
            name, mhz, most, l3, whole = line.split("|")
            g.append({"id": name, "name": name, "mhz": int(mhz), "max": int(most), "l3": int(l3), "l3all": int(whole)})
        out.append(g)
    return out


CPUS = _groups(_CPUS)


def cpu_choices(name, asked, l3=0):
    """-> (what fits, the best of them or None). asked: what of the CPUID instruction can be answered by the kernel: "all" | "name" | "no".
    When the cache still tells the truth there, only processors with the same cache fit."""
    for group in CPUS:
        me = next((c for c in group if c["name"] == name), None)
        if me is None:
            continue
        fit = [c for c in group if c is not me and c["l3"] <= max(me["l3"], l3) and (asked == "all" or c["l3"] == me["l3"])]
        # one that is said to be slower before a faster one, another model before the same one without its graphics unit (the F of Intel), then the
        # nearest speed
        def far(c):
            return (c["max"] > me["max"] and me["l3"] == c["l3"], _no_f(c["name"]) == _no_f(name), (_no_f(c["name"]) == c["name"]) != (_no_f(name) == name),
                    abs(c["mhz"] - me["mhz"]) + abs(c["max"] - me["max"]))
        return fit, min(fit, key=far) if fit else None
    return [], None


def _no_f(name):
    return re.sub(r"(-\d{4,5}K?|Ultra \d \d{3}K?)F\b", r"\1", name)


# ---- graphics cards: the generations, from the strongest to the weakest. (what a card is called in OpenGL and Vulkan: name and chip)
_GPUS = """
NVIDIA GeForce RTX 5090|GB202, NVIDIA GeForce RTX 5080|GB203, NVIDIA GeForce RTX 5070 Ti|GB203, NVIDIA GeForce RTX 5070|GB205, NVIDIA GeForce RTX 5060 Ti|GB206, NVIDIA GeForce RTX 5060|GB206, NVIDIA GeForce RTX 5050|GB207
NVIDIA GeForce RTX 4090|AD102, NVIDIA GeForce RTX 4080 SUPER|AD103, NVIDIA GeForce RTX 4080|AD103, NVIDIA GeForce RTX 4070 Ti SUPER|AD103, NVIDIA GeForce RTX 4070 Ti|AD104, NVIDIA GeForce RTX 4070 SUPER|AD104, NVIDIA GeForce RTX 4070|AD104, NVIDIA GeForce RTX 4060 Ti|AD106, NVIDIA GeForce RTX 4060|AD107
NVIDIA GeForce RTX 3090 Ti|GA102, NVIDIA GeForce RTX 3090|GA102, NVIDIA GeForce RTX 3080 Ti|GA102, NVIDIA GeForce RTX 3080|GA102, NVIDIA GeForce RTX 3070 Ti|GA104, NVIDIA GeForce RTX 3070|GA104, NVIDIA GeForce RTX 3060 Ti|GA104, NVIDIA GeForce RTX 3060|GA106, NVIDIA GeForce RTX 3050|GA107
NVIDIA GeForce RTX 2080 Ti|TU102, NVIDIA GeForce RTX 2080 SUPER|TU104, NVIDIA GeForce RTX 2080|TU104, NVIDIA GeForce RTX 2070 SUPER|TU104, NVIDIA GeForce RTX 2070|TU106, NVIDIA GeForce RTX 2060 SUPER|TU106, NVIDIA GeForce RTX 2060|TU106
NVIDIA GeForce GTX 1660 Ti|TU116, NVIDIA GeForce GTX 1660 SUPER|TU116, NVIDIA GeForce GTX 1660|TU116, NVIDIA GeForce GTX 1650 SUPER|TU116, NVIDIA GeForce GTX 1650|TU117
NVIDIA GeForce RTX 5090 Laptop GPU|GB203, NVIDIA GeForce RTX 5080 Laptop GPU|GB203, NVIDIA GeForce RTX 5070 Ti Laptop GPU|GB205, NVIDIA GeForce RTX 5070 Laptop GPU|GB206, NVIDIA GeForce RTX 5060 Laptop GPU|GB206, NVIDIA GeForce RTX 5050 Laptop GPU|GB207
NVIDIA GeForce RTX 4090 Laptop GPU|AD103, NVIDIA GeForce RTX 4080 Laptop GPU|AD104, NVIDIA GeForce RTX 4070 Laptop GPU|AD106, NVIDIA GeForce RTX 4060 Laptop GPU|AD107, NVIDIA GeForce RTX 4050 Laptop GPU|AD107
NVIDIA GeForce RTX 3080 Ti Laptop GPU|GA103, NVIDIA GeForce RTX 3080 Laptop GPU|GA104, NVIDIA GeForce RTX 3070 Ti Laptop GPU|GA104, NVIDIA GeForce RTX 3070 Laptop GPU|GA104, NVIDIA GeForce RTX 3060 Laptop GPU|GA106, NVIDIA GeForce RTX 3050 Ti Laptop GPU|GA107, NVIDIA GeForce RTX 3050 Laptop GPU|GA107
AMD Radeon RX 9070 XT|NAVI48, AMD Radeon RX 9070|NAVI48, AMD Radeon RX 9060 XT|NAVI44, AMD Radeon RX 9060|NAVI44
AMD Radeon RX 7900 XTX|NAVI31, AMD Radeon RX 7900 XT|NAVI31, AMD Radeon RX 7900 GRE|NAVI31, AMD Radeon RX 7800 XT|NAVI32, AMD Radeon RX 7700 XT|NAVI32, AMD Radeon RX 7600 XT|NAVI33, AMD Radeon RX 7600|NAVI33
AMD Radeon RX 6950 XT|NAVI21, AMD Radeon RX 6900 XT|NAVI21, AMD Radeon RX 6800 XT|NAVI21, AMD Radeon RX 6800|NAVI21, AMD Radeon RX 6750 XT|NAVI22, AMD Radeon RX 6700 XT|NAVI22, AMD Radeon RX 6700|NAVI22, AMD Radeon RX 6650 XT|NAVI23, AMD Radeon RX 6600 XT|NAVI23, AMD Radeon RX 6600|NAVI23, AMD Radeon RX 6500 XT|NAVI24, AMD Radeon RX 6400|NAVI24
AMD Radeon RX 5700 XT|NAVI10, AMD Radeon RX 5700|NAVI10, AMD Radeon RX 5600 XT|NAVI10, AMD Radeon RX 5500 XT|NAVI14, AMD Radeon RX 5500|NAVI14
AMD Radeon RX 590 Series|POLARIS10, AMD Radeon RX 580 Series|POLARIS10, AMD Radeon RX 570 Series|POLARIS10, AMD Radeon RX 560 Series|POLARIS11, AMD Radeon RX 550 Series|POLARIS12
Intel(R) Arc(tm) A770 Graphics|DG2, Intel(R) Arc(tm) A750 Graphics|DG2, Intel(R) Arc(tm) A580 Graphics|DG2
Intel(R) Arc(tm) B580 Graphics|BMG G21, Intel(R) Arc(tm) B570 Graphics|BMG G21
"""
GPUS = [[dict(zip(("id", "chip"), e.strip().split("|"))) for e in line.split(", ")] for line in _GPUS.strip().split("\n")]


def _has(text, name):
    """is it this card, and not one whose name only begins with it (RTX 4070 / RTX 4070 Ti, RTX 4070 Laptop GPU)?"""
    m = re.search(re.escape(name) + r"(?![A-Za-z0-9])(?! (?:Ti|SUPER|XT|XTX|GRE|Laptop|Series)\b)", text)
    return m is not None


def _renamed(text, real, other):
    """the text that OpenGL or Vulkan tells about the card, with the other name and chip in it"""
    if not text:
        return ""
    out = text.replace(real["id"], other["id"])
    return out.replace(real["chip"], other["chip"]).replace(real["chip"].lower(), other["chip"].lower())


def gpu_known(gl, vk):
    return any(_has(vk or gl, c["id"]) for line in GPUS for c in line)


def gpu_choices(gl, vk):
    """gl, vk: what the card is called there -> (weaker cards of the same generation, each with its texts; the best of them or None)"""
    text = vk or gl
    for line in GPUS:
        for i, me in enumerate(line):
            if not _has(text, me["id"]):
                continue
            fit = [{"id": c["id"], "name": c["id"], "gl": _renamed(gl, me, c), "vk": _renamed(vk, me, c)} for c in line[i + 1:]]
            return fit, fit[0] if fit else None
    return [], None


# ---- memory: the usual sizes (GiB). A system shows a little less than the size that was bought; everybody with the same choice shows exactly the same
SIZES = (2, 4, 6, 8, 12, 16, 24, 32, 48, 64, 96, 128, 192, 256, 384, 512)


def ram_choices(total):
    """total: KiB that the system shows -> (sizes that are not larger, the best of them or None)"""
    fit = []
    for n in reversed(SIZES):
        kb = n * 1048576 * 31 // 32
        if total >= kb:
            fit.append({"id": str(n), "name": "%d GB" % n, "kb": kb})
        elif not fit and total > n * 1048576 * 0.88:           # (a graphics unit in the processor has taken some of it)
            kb = total // 262144 * 262144
            fit.append({"id": str(n), "name": "%d GB" % n, "kb": kb})
    return fit, fit[0] if fit else None


# ---- mainboards: common ones, by the socket that the processor sits in
_MSI = "Micro-Star International Co., Ltd."
_GIGA = "Gigabyte Technology Co., Ltd."
#      socket | chipset | maker | board | version of the firmware | its date | its release
_BOARDS = """
AM4|B450|MSI|B450 TOMAHAWK MAX (MS-7C02)|3.H0|07/22/2023|5.14
AM4|B450|MSI|B450-A PRO MAX (MS-7B86)|M.H0|07/27/2023|5.14
AM4|B450|ASUS|TUF GAMING B450-PLUS II|4402|10/12/2023|44.2
AM4|B450|ASUS|PRIME B450M-A|4402|10/12/2023|44.2
AM4|B450|GIGABYTE|B450 AORUS ELITE|F65|09/20/2023|5.14
AM4|B450|GIGABYTE|B450M DS3H|F67|09/20/2023|5.14
AM4|B450|ASRock|B450M Pro4|P7.30|10/13/2023|5.14
AM4|B550|MSI|MAG B550 TOMAHAWK (MS-7C91)|A.G0|03/12/2024|5.17
AM4|B550|MSI|B550-A PRO (MS-7C56)|A.G0|03/12/2024|5.17
AM4|B550|MSI|MPG B550 GAMING PLUS (MS-7C56)|1.G0|03/12/2024|5.17
AM4|B550|ASUS|TUF GAMING B550-PLUS|3607|03/22/2024|36.7
AM4|B550|ASUS|ROG STRIX B550-F GAMING|3607|03/22/2024|36.7
AM4|B550|GIGABYTE|B550 AORUS ELITE V2|F18|01/08/2024|5.17
AM4|B550|GIGABYTE|B550M DS3H|F19|01/08/2024|5.17
AM4|B550|ASRock|B550M Pro4|P3.40|02/02/2024|5.17
AM4|X570|MSI|MPG X570 GAMING PLUS (MS-7C37)|A.L0|04/16/2024|5.17
AM4|X570|MSI|X570-A PRO (MS-7C37)|H.L0|04/16/2024|5.17
AM4|X570|ASUS|TUF GAMING X570-PLUS (WI-FI)|5013|03/22/2024|50.13
AM4|X570|ASUS|PRIME X570-P|5013|03/22/2024|50.13
AM4|X570|GIGABYTE|X570 AORUS ELITE|F39|01/08/2024|5.17
AM4|X570|ASRock|X570 Phantom Gaming 4|P5.60|01/18/2024|5.17
AM5|B650|MSI|MAG B650 TOMAHAWK WIFI (MS-7D75)|1.J0|09/19/2024|5.35
AM5|B650|MSI|PRO B650-P WIFI (MS-7D78)|1.N0|09/19/2024|5.35
AM5|B650|MSI|B650 GAMING PLUS WIFI (MS-7E26)|1.B0|09/19/2024|5.35
AM5|B650|ASUS|TUF GAMING B650-PLUS WIFI|3057|10/29/2024|30.57
AM5|B650|ASUS|ROG STRIX B650E-F GAMING WIFI|3057|10/29/2024|30.57
AM5|B650|GIGABYTE|B650 AORUS ELITE AX|F33|10/30/2024|5.35
AM5|B650|GIGABYTE|B650M GAMING X AX|F33|10/30/2024|5.35
AM5|B650|ASRock|B650M Pro RS WiFi|3.16|11/15/2024|5.35
AM5|X670|MSI|MAG X670E TOMAHAWK WIFI (MS-7E12)|1.93|09/19/2024|5.35
AM5|X670|MSI|PRO X670-P WIFI (MS-7D67)|1.K0|09/19/2024|5.35
AM5|X670|ASUS|TUF GAMING X670E-PLUS WIFI|3057|10/29/2024|30.57
AM5|X670|GIGABYTE|X670 AORUS ELITE AX|F33|10/30/2024|5.35
AM5|X870|MSI|MAG X870 TOMAHAWK WIFI (MS-7E51)|1.A50|05/14/2025|5.35
AM5|X870|MSI|PRO X870-P WIFI (MS-7E47)|1.A50|05/14/2025|5.35
AM5|X870|ASUS|TUF GAMING X870-PLUS WIFI|1605|05/12/2025|16.5
AM5|X870|GIGABYTE|X870 AORUS ELITE WIFI7|F7|05/20/2025|5.35
AM5|B850|MSI|MAG B850 TOMAHAWK MAX WIFI (MS-7E62)|2.A50|05/14/2025|5.35
AM5|B850|ASUS|TUF GAMING B850-PLUS WIFI|1605|05/12/2025|16.5
AM5|B850|GIGABYTE|B850 AORUS ELITE WIFI7|F6|05/20/2025|5.35
LGA1151|Z170|ASUS|Z170 PRO GAMING|3805|05/16/2018|5.11
LGA1151|Z170|MSI|Z170A GAMING M5 (MS-7977)|1.F0|07/05/2018|5.11
LGA1151|Z270|ASUS|PRIME Z270-A|1302|03/15/2018|5.12
LGA1151|Z270|MSI|Z270 GAMING PRO CARBON (MS-7A63)|1.80|06/14/2018|5.12
LGA1151|Z390|MSI|Z390-A PRO (MS-7B98)|1.D0|10/29/2021|5.13
LGA1151|Z390|MSI|MPG Z390 GAMING PLUS (MS-7B51)|A.E0|10/29/2021|5.13
LGA1151|Z390|ASUS|PRIME Z390-A|2004|11/02/2021|5.13
LGA1151|Z390|ASUS|TUF Z390-PLUS GAMING|3006|11/02/2021|5.13
LGA1151|Z390|GIGABYTE|Z390 GAMING X|F10|11/05/2021|5.13
LGA1151|B360|MSI|B360-A PRO (MS-7B22)|1.70|10/29/2021|5.13
LGA1151|B360|ASUS|PRIME B360M-A|3202|11/02/2021|5.13
LGA1151|B360|GIGABYTE|B360M DS3H|F14|11/05/2021|5.13
LGA1200|Z490|MSI|Z490-A PRO (MS-7C75)|2.B0|12/14/2022|5.19
LGA1200|Z490|ASUS|PRIME Z490-P|2701|02/08/2023|27.1
LGA1200|Z490|GIGABYTE|Z490 AORUS ELITE AC|F22|01/11/2023|5.19
LGA1200|B460|MSI|MAG B460M MORTAR (MS-7C82)|1.70|12/14/2022|5.19
LGA1200|B460|ASUS|PRIME B460M-A|1801|02/08/2023|18.1
LGA1200|B460|GIGABYTE|B460M DS3H|F6|01/11/2023|5.19
LGA1200|B560|MSI|MAG B560M MORTAR WIFI (MS-7D17)|1.90|12/14/2022|5.19
LGA1200|B560|ASUS|TUF GAMING B560M-PLUS WIFI|2001|02/08/2023|20.1
LGA1200|B560|GIGABYTE|B560M DS3H|F10|01/11/2023|5.19
LGA1200|Z590|MSI|Z590-A PRO (MS-7D09)|1.A0|12/14/2022|5.19
LGA1200|Z590|ASUS|PRIME Z590-P|2001|02/08/2023|20.1
LGA1200|Z590|GIGABYTE|Z590 AORUS ELITE AX|F9|01/11/2023|5.19
LGA1700|Z690|MSI|PRO Z690-A WIFI DDR4 (MS-7D25)|1.J0|08/22/2024|5.27
LGA1700|Z690|ASUS|TUF GAMING Z690-PLUS WIFI D4|3801|09/12/2024|38.1
LGA1700|Z690|GIGABYTE|Z690 AORUS ELITE AX DDR4|F30|09/20/2024|5.27
LGA1700|B660|MSI|PRO B660M-A WIFI DDR4 (MS-7D43)|1.J0|08/22/2024|5.27
LGA1700|B660|ASUS|PRIME B660M-A D4|3801|09/12/2024|38.1
LGA1700|B660|GIGABYTE|B660M DS3H AX DDR4|F29|09/20/2024|5.27
LGA1700|B760|MSI|MAG B760 TOMAHAWK WIFI DDR4 (MS-7D96)|1.D0|08/22/2024|5.27
LGA1700|B760|MSI|PRO B760-P WIFI DDR4 (MS-7D98)|1.D0|08/22/2024|5.27
LGA1700|B760|ASUS|TUF GAMING B760-PLUS WIFI D4|1810|09/12/2024|18.10
LGA1700|B760|GIGABYTE|B760M DS3H AX DDR4|F19|09/20/2024|5.27
LGA1700|Z790|MSI|MAG Z790 TOMAHAWK WIFI (MS-7D91)|1.F0|08/22/2024|5.27
LGA1700|Z790|MSI|PRO Z790-P WIFI (MS-7E06)|1.F0|08/22/2024|5.27
LGA1700|Z790|ASUS|PRIME Z790-P WIFI|1810|09/12/2024|18.10
LGA1700|Z790|GIGABYTE|Z790 AORUS ELITE AX|F13|09/20/2024|5.27
LGA1851|Z890|MSI|PRO Z890-A WIFI (MS-7E32)|1.A60|05/21/2025|5.35
LGA1851|Z890|ASUS|TUF GAMING Z890-PLUS WIFI|1802|05/16/2025|18.2
LGA1851|Z890|ASUS|PRIME Z890-P WIFI|1802|05/16/2025|18.2
LGA1851|Z890|GIGABYTE|Z890 AORUS ELITE WIFI7|F15|05/22/2025|5.35
"""
BOARDS = [dict(zip(("socket", "chipset", "maker", "id", "bios", "date", "release"), line.split("|"))) for line in _BOARDS.strip().split("\n")]
SHOWN = {"MSI": "MSI", "ASUS": "ASUS", "GIGABYTE": "Gigabyte", "ASRock": "ASRock"}
AMI, AMI_NEW = "American Megatrends Inc.", "American Megatrends International, LLC."
OEM, DEFAULT = "To be filled by O.E.M.", "Default string"


def board_fields(b):
    """what /sys/class/dmi/id shows on a computer with this board"""
    f = {"bios_version": b["bios"], "bios_date": b["date"], "bios_release": b["release"], "chassis_type": "3", "ec_firmware_release": "0.0"}
    if b["maker"] == "MSI":
        f.update(bios_vendor=AMI_NEW, sys_vendor=_MSI, product_name=re.search(r"MS-\w+", b["id"])[0], product_version="1.0", product_sku=OEM, product_family=OEM,
                 board_vendor=_MSI, board_name=b["id"], board_version="1.0", board_asset_tag=OEM, chassis_vendor=_MSI, chassis_version="1.0", chassis_asset_tag=OEM)
    elif b["maker"] == "ASUS":
        f.update(bios_vendor=AMI, sys_vendor="ASUS", product_name="System Product Name", product_version="System Version", product_sku="SKU", product_family=OEM,
                 board_vendor="ASUSTeK COMPUTER INC.", board_name=b["id"], board_version="Rev X.0x", board_asset_tag=DEFAULT, chassis_vendor=DEFAULT,
                 chassis_version=DEFAULT, chassis_asset_tag=DEFAULT)
    elif b["maker"] == "GIGABYTE":
        f.update(bios_vendor=AMI_NEW, sys_vendor=_GIGA, product_name=b["id"], product_version=DEFAULT, product_sku=DEFAULT, product_family=b["chipset"] + " MB",
                 board_vendor=_GIGA, board_name=b["id"], board_version="x.x", board_asset_tag=DEFAULT, chassis_vendor=DEFAULT, chassis_version=DEFAULT,
                 chassis_asset_tag=DEFAULT)
    else:
        f.update(bios_vendor=AMI_NEW, sys_vendor=OEM, product_name=b["id"], product_version=OEM, product_sku=OEM, product_family=OEM, board_vendor="ASRock",
                 board_name=b["id"], board_version=OEM, board_asset_tag=OEM, chassis_vendor=OEM, chassis_version=OEM, chassis_asset_tag=OEM)
    return f


def socket_of(cpu):
    """the socket, from the name of the processor (desktop processors only)"""
    m = re.search(r"Ryzen \d (\d)\d{3}(X3D|XT|X|G|GE|F)?\b(?! w/| with)|Ryzen \d (\d)\d{3}GE?\b", cpu)
    if m:
        n = m[1] or m[3]
        return "AM4" if n in "12345" else "AM5" if n in "789" else ""
    m = re.search(r"i[3579]-(\d{1,2})\d{3}(KF|KS|K|F|T)?\b", cpu)
    if m:
        n = int(m[1])
        return "LGA1151" if 6 <= n <= 9 else "LGA1200" if n in (10, 11) else "LGA1700" if n in (12, 13, 14) else ""
    return "LGA1851" if re.search(r"Ultra [579] 2\d5(KF|K|F|T)?\b", cpu) else ""


def maker_of(vendor):
    v = vendor.lower()
    return "MSI" if "micro-star" in v or v.startswith("msi") else "ASUS" if "asus" in v else "GIGABYTE" if "gigabyte" in v else "ASRock" if "asrock" in v else ""


def is_laptop(fields):
    return fields.get("chassis_type") in ("8", "9", "10", "11", "14", "30", "31", "32")


def board_choices(fields, cpu):
    """-> (boards for this processor, the best of them or None). The best one has the maker of the real board: his number stays visible in the devices on it."""
    socket, name, maker = socket_of(cpu), fields.get("board_name", ""), maker_of(fields.get("board_vendor", ""))
    if not socket or is_laptop(fields):
        return [], None                                        # (a laptop is one thing: keys and touchpad are set up by its name)
    m = re.search(r"\b([ABHWXZ]\d{3})", name)
    chip = m[1] if m else ""
    fit = [b for b in BOARDS if b["socket"] == socket and b["id"] != name and b["id"].split(" (")[0] != name]
    if socket == "LGA1151":                                    # (two sockets with one name: 6 and 7 are not 8 and 9)
        old = re.search(r"i[3579]-[67]", cpu) is not None
        fit = [b for b in fit if (b["chipset"] in ("Z170", "Z270")) == old]
    order = sorted(range(len(fit)), key=lambda i: (fit[i]["maker"] != maker, fit[i]["chipset"] != chip, i))
    fit = [{"id": fit[i]["id"], "name": SHOWN[fit[i]["maker"]] + " " + fit[i]["id"].split(" (")[0], "fields": board_fields(fit[i])} for i in order]
    return fit, fit[0] if fit else None
