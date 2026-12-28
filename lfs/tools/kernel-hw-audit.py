#!/usr/bin/env python3
"""Compares the PrivOS kernel configuration with the configuration of a mainstream distribution kernel and writes a Kconfig
fragment with the hardware drivers that PrivOS is missing.

    python3 -I tools/kernel-hw-audit.py --reference CONFIG[.gz] --mine CONFIG --kernel-src DIR [-o FRAGMENT] [--final CONFIG]

Why: "works on any PC" cannot be tested on every PC. What a mainstream distribution enables is the best available list of the
drivers that real laptops, desktops and servers need (SD card readers, USB-C display output, Thunderbolt hot-plug, touch pads on
the newest laptops, sound DSPs, vendor hot keys, ...). Nothing here is copied from the reference blindly:

  * only options that exist in OUR kernel source and that a user can select (they have a prompt in Kconfig);
  * only the directories / names listed in ALLOW_DIRS and ALLOW_NAMES below (hardware drivers - no file systems, network
    protocols, debugging, tracing, ARM boards, FireWire, parallel port, /dev/mem ...);
  * names matching DENY are never taken;
  * a driver is a module (=m) - only a few boolean options are built in;
  * with --final (the .config after `make olddefconfig`) the options that Kconfig dropped (an unmet dependency) are listed and,
    with --prune, left out of the fragment.

The reference is only read, never copied: the fragment holds option names only."""
import argparse
import collections
import gzip
import os
import re
import sys

# Directories (the directory of the Kconfig file that defines the option; prefix match): everything the reference enables there.
ALLOW_DIRS = '''
drivers/ata drivers/bluetooth drivers/hid drivers/mmc drivers/memstick drivers/scsi drivers/thunderbolt
drivers/net/ethernet drivers/net/usb drivers/net/wireless
drivers/platform/x86 drivers/platform/surface drivers/platform/chrome
drivers/usb/serial drivers/usb/storage drivers/usb/typec drivers/usb/roles drivers/usb/dwc3
drivers/hwmon drivers/input/touchscreen drivers/input/tablet drivers/thermal drivers/powercap drivers/leds/trigger
drivers/char/ipmi drivers/char/tpm drivers/edac
drivers/iio/accel drivers/iio/gyro drivers/iio/light drivers/iio/magnetometer drivers/iio/orientation drivers/iio/position
drivers/iio/pressure drivers/iio/proximity drivers/iio/imu drivers/iio/common drivers/iio/buffer drivers/iio/temperature
drivers/iio/humidity
sound
'''.split()

# Directories inside the allowed ones that stay out.
DENY_DIRS = '''
drivers/hwmon/pmbus drivers/hwmon/occ drivers/platform/mellanox drivers/platform/x86/siemens drivers/scsi/pcmcia
drivers/net/ethernet/chelsio/inline_crypto sound/firewire sound/xen sound/isa sound/pcmcia sound/oss sound/parisc sound/sparc
sound/mips sound/ppc sound/sh sound/aoa sound/ac97
drivers/platform/x86/intel/ifs
sound/soc/xilinx sound/soc/xtensa sound/soc/hisilicon sound/soc/google sound/soc/mediatek sound/soc/fsl sound/soc/adi
drivers/iio/common/ssp_sensors
drivers/net/ethernet/mellanox/mlxsw drivers/net/ethernet/marvell/prestera drivers/net/ethernet/marvell/octeon_ep
drivers/net/ethernet/marvell/octeon_ep_vf drivers/net/ethernet/rocker drivers/net/ethernet/netronome drivers/net/ethernet/pensando
drivers/net/ethernet/fungible drivers/net/ethernet/huawei drivers/net/ethernet/hisilicon drivers/net/ethernet/cavium
drivers/net/ethernet/microsoft drivers/net/ethernet/meta drivers/net/ethernet/mucse drivers/net/ethernet/engleder
drivers/net/ethernet/ni drivers/net/ethernet/qualcomm/rmnet drivers/net/ethernet/wiznet drivers/net/ethernet/vertexcom
drivers/net/ethernet/microchip/lan865x drivers/net/ethernet/microchip/vcap drivers/net/ethernet/adi drivers/net/ethernet/altera
drivers/net/ethernet/xilinx drivers/net/ethernet/ti drivers/net/ethernet/samsung drivers/net/ethernet/silan
drivers/net/ethernet/synopsys drivers/net/ethernet/google drivers/net/ethernet/amazon
drivers/net/wireless/ath/wcn36xx drivers/net/wireless/ath/wil6210 drivers/net/wireless/ti drivers/net/wireless/st
drivers/net/wireless/silabs drivers/net/wireless/microchip drivers/net/wireless/purelifi drivers/net/wireless/quantenna
drivers/net/wireless/rsi
'''.split()

# Single options (any directory). Grouped by what they are for.
ALLOW_NAMES = '''
NVME_HWMON NVME_VERBOSE_ERRORS
PCIEAER PCIE_DPC PCIE_EDR PCIE_PTM PCI_IOV PCI_P2PDMA PCI_STUB PCI_PF_STUB PCI_NPEM HOTPLUG_PCI_PCIE HOTPLUG_PCI_ACPI
HOTPLUG_PCI_ACPI_IBM HOTPLUG_PCI_SHPC
USB_XHCI_PCI_RENESAS USB_CDNS_SUPPORT USB_CDNS3 USB_CDNS3_PCI_WRAP USB_CDNS3_HOST USB_CDNSP_PCI USB_TMC USB_LEDS_TRIGGER_USBPORT
USB_LJCA USB_USBIO APPLE_MFI_FASTCHARGE USB_CONN_GPIO
I2C_CHARDEV I2C_AMD_ASF I2C_SCMI I2C_NVIDIA_GPU I2C_LJCA I2C_USBIO I2C_DESIGNWARE_AMDISP I2C_DESIGNWARE_BAYTRAIL I2C_CHT_WC
I2C_ISCH I2C_ISMT I2C_NFORCE2 I2C_SIS5595 I2C_SIS630 I2C_SIS96X I2C_VIA I2C_VIAPRO I2C_ALI1535 I2C_ALI1563 I2C_ALI15X3 I2C_AMD756
I2C_AMD8111 I2C_DIOLAN_U2C I2C_TINY_USB I2C_CP2615 I2C_VIPERBOARD I2C_MUX_PCA954x I2C_MUX_GPIO I2C_MUX_REG I2C_I801_MUX
GPIO_AMD_FCH GPIO_AMDPT GPIO_DWAPB GPIO_ICH GPIO_SCH GPIO_SCH311X GPIO_ELKHARTLAKE GPIO_TANGIER GPIO_CRYSTAL_COVE GPIO_LJCA
GPIO_PCA953X GPIO_PCA953X_IRQ
SPI_INTEL SPI_INTEL_PCI SPI_INTEL_PLATFORM SPI_DESIGNWARE SPI_DW_DMA SPI_DW_MMIO SPI_DW_PCI SPI_LJCA SPI_AMD SPI_MEM SPI_BITBANG
SPI_GPIO SPI_MUX
PINCTRL_DENVERTON PINCTRL_EMMITSBURG PINCTRL_LEWISBURG PINCTRL_INTEL_PLATFORM PINCTRL_AMDISP
SERIAL_8250_DW SERIAL_8250_FINTEK SERIAL_8250_RT288X SERIAL_8250_PCI1XXXX SERIAL_JSM
LPC_ICH LPC_SCH INTEL_SOC_PMIC INTEL_SOC_PMIC_BXTWC INTEL_SOC_PMIC_CHTWC INTEL_SOC_PMIC_CHTDC_TI INTEL_SOC_PMIC_MRFLD
MFD_INTEL_PMC_BXT MFD_CROS_EC_DEV
MISC_RTSX MISC_RTSX_PCI MISC_RTSX_USB MISC_ALCOR_PCI CB710_CORE TIFM_CORE TIFM_7XX1 ENCLOSURE_SERVICES
INTEL_MEI_CSC INTEL_MEI_GSC INTEL_MEI_GSC_PROXY INTEL_MEI_HDCP INTEL_MEI_PXP INTEL_MEI_LB INTEL_MEI_TXE INTEL_MEI_VSC INTEL_MEI_VSC_HW
EEPROM_AT24 EEPROM_EE1004 SENSORS_LIS3_I2C PVPANIC PVPANIC_PCI PVPANIC_MMIO NTSYNC
ACPI_SBS ACPI_DPTF DPTF_POWER DPTF_PCH_FIVR ACPI_TAD ACPI_FPDT ACPI_PROCESSOR_AGGREGATOR ACPI_VIOT ACPI_PFRUT ACPI_PCI_SLOT
ACPI_APEI ACPI_APEI_GHES ACPI_APEI_PCIEAER ACPI_APEI_MEMORY_FAILURE ACPI_EXTLOG ACPI_FFH ACPI_HED ACPI_WATCHDOG
BXT_WC_PMIC_OPREGION BYTCRC_PMIC_OPREGION CHTCRC_PMIC_OPREGION CHT_DC_TI_PMIC_OPREGION CHT_WC_PMIC_OPREGION PMIC_OPREGION
TPS68470_PMIC_OPREGION XPOWER_PMIC_OPREGION
CPU_FREQ_GOV_CONSERVATIVE CPU_FREQ_GOV_POWERSAVE CPU_FREQ_STAT X86_PCC_CPUFREQ X86_POWERNOW_K8 CPU_IDLE_GOV_TEO
KVM KVM_INTEL KVM_AMD VIRTIO_IOMMU
HW_RANDOM_INTEL HW_RANDOM_AMD
CRYPTO_DEV_CCP CRYPTO_DEV_CCP_DD CRYPTO_DEV_SP_CCP CRYPTO_DEV_SP_PSP CRYPTO_DEV_PADLOCK CRYPTO_DEV_PADLOCK_AES CRYPTO_DEV_PADLOCK_SHA
DMI_SYSFS
ITCO_WDT ITCO_VENDOR_SUPPORT SP5100_TCO WDAT_WDT I6300ESB_WDT
DRM_LOAD_EDID_FIRMWARE DRM_PANIC DRM_DISPLAY_DP_AUX_CHARDEV DRM_DISPLAY_DP_AUX_CEC DRM_GMA500 DRM_AMD_ISP DRM_AMD_ACP DRM_AMD_DC_SI
DRM_I915_PXP
INPUT_JOYDEV JOYSTICK_XPAD_FF JOYSTICK_XPAD_LEDS JOYSTICK_IFORCE JOYSTICK_IFORCE_USB
KEYBOARD_APPLESPI KEYBOARD_CROS_EC KEYBOARD_GPIO
MOUSE_APPLETOUCH MOUSE_BCM5970 MOUSE_BCM5974 MOUSE_CYAPA MOUSE_PS2_SENTELIC MOUSE_PS2_TOUCHKIT MOUSE_PS2_VMMOUSE MOUSE_SYNAPTICS_I2C
MOUSE_SYNAPTICS_USB
INPUT_IDEAPAD_SLIDEBAR INPUT_ATLAS_BTNS INPUT_APANEL INPUT_ATI_REMOTE2 INPUT_KEYSPAN_REMOTE INPUT_POWERMATE INPUT_YEALINK INPUT_CM109
INPUT_IMS_PCU INPUT_SOC_BUTTON_ARRAY
LEDS_CLASS_FLASH LEDS_BRIGHTNESS_HW_CHANGED LEDS_GPIO
BACKLIGHT_APPLE BACKLIGHT_GPIO BACKLIGHT_PWM
PWM PWM_LPSS PWM_LPSS_PCI PWM_LPSS_PLATFORM PWM_CRC PWM_DWC PWM_DWC_CORE PWM_CROS_EC
IIO IIO_BUFFER IIO_TRIGGER IIO_TRIGGERED_BUFFER IIO_KFIFO_BUF IIO_TRIGGERED_EVENT IIO_CONFIGFS IIO_SW_DEVICE IIO_SW_TRIGGER
HID_SENSOR_HUB
'''.split()

# Never, wherever they are: debugging, tracing, tests, simulators, other architectures and boards, risky interfaces.
DENY = re.compile(r'(DEBUG|TRACING|TRACER|TRACE_|_TEST$|_TESTS$|SELFTEST|KUNIT|FAULT_INJ|MOCKUP|^GPIO_SIM$|_UT$|PARPORT|PCMCIA|FIREWIRE'
                  r'|^XEN|_XEN|XEN_|HYPERV_?DBG|INFINIBAND|RDMA|^DEVMEM$|^DEVPORT$|^PPDEV$|^PRINTER$|_OF$|_AHB$|SPECTRAL|COREDUMP'
                  r'|^DRM_PANEL_|^TINYDRM|^DRM_ST7|^DRM_SSD130X|^DRM_VKMS$|^DRM_VGEM$|^DRM_HISI|^DRM_GUD$|^DRM_GM12U320$'
                  r'|SECURE_DISPLAY|^IPMB_|^SSIF_IPMI_BMC|^IPMI_IPMB|USBIP|^ISCSI|ISCSI|^SCSI_DEBUG|^SCSI_FC_|FCOE|^TCM_|_DCB$'
                  r'|^NVME_TARGET|^HL_|HABANA|^NITROX|_VF$|SRIOV|^SND_SOC_SOF_(DEBUG|FORCE)|^SND_SOC_SOF_.*_(TEST|DEV)|^SND_PCMTEST'
                  r'|^SND_USB_AUDIO_QMI|^SND_SOC_AMD_(CZ|ST|RV|VANGOGH)_.*_MACH$|^SND_SOC_AMD_(ACP3x|ACP5x)$|^ZRAM|^HIDRAW$'
                  r'|^SURFACE_AGGREGATOR_TABLET_SWITCH$|^HID_BPF$|OSS$|_OSS_|OSSEMUL|FC$|_FC_|EFCT|QEDF|QEDI|CSIOSTOR|LPFC|BFA'
                  r'|^TCG_SVSM$|^TCG_VTPM_PROXY$|^SND_UTIMER$|^PCI_P2PDMA$)')

# Options that are not modules: what a boot or a keyboard needs before the root file system is mounted stays built in elsewhere
# (kernel-hw.fragment); in this fragment a bool is set to y, a tristate to m.
EXTRA_Y = set()


def load_config(path):
    opener = gzip.open if path.endswith('.gz') else open
    d = {}
    with opener(path, 'rt', errors='replace') as f:
        for line in f:
            m = re.match(r'CONFIG_(\w+)=(.*)$', line)
            if m:
                d[m.group(1)] = m.group(2).strip()
                continue
            m = re.match(r'# CONFIG_(\w+) is not set', line)
            if m:
                d[m.group(1)] = 'n'
    return d


def scan_kconfig(src):
    """symbol -> (directory, type, has_prompt) for the first definition of every option in the kernel source."""
    info = {}
    for root, dirs, files in os.walk(src):
        rel = os.path.relpath(root, src)
        if rel.startswith(('Documentation', 'tools', 'scripts', 'samples', 'rust', 'usr')):
            dirs[:] = []
            continue
        if rel == 'arch':
            dirs[:] = [d for d in dirs if d == 'x86']
        for f in files:
            if not f.startswith('Kconfig'):
                continue
            cur = None
            try:
                lines = open(os.path.join(root, f), errors='replace').read().split('\n')
            except OSError:
                continue
            for line in lines:
                m = re.match(r'^\s*(?:menuconfig|config)\s+(\w+)\s*$', line)
                if m:
                    sym = m.group(1)
                    if sym in info:
                        cur = None
                    else:
                        info[sym] = [rel, None, False]
                        cur = sym
                    continue
                if cur is None:
                    continue
                s = line.strip()
                if re.match(r'^(config|menuconfig|choice|endchoice|menu|endmenu|if|endif|source|comment|mainmenu)\b', s) and not line.startswith((' ', '\t')):
                    cur = None
                    continue
                m = re.match(r'^(tristate|bool|int|hex|string|def_tristate|def_bool)\b(.*)$', s)
                if m:
                    if info[cur][1] is None:
                        info[cur][1] = m.group(1).replace('def_', '')
                    if m.group(2).strip()[:1] in ('"', "'"):
                        info[cur][2] = True
                    continue
                if re.match(r'^prompt\s+["\']', s):
                    info[cur][2] = True
    return info


def under(path, prefixes):
    return any(path == p or path.startswith(p + '/') for p in prefixes)


def main():
    ap = argparse.ArgumentParser(description=__doc__.split('\n')[0])
    ap.add_argument('--reference', required=True, help='kernel .config of a mainstream distribution (x86-64), .gz allowed')
    ap.add_argument('--mine', required=True, help='the .config of the PrivOS kernel (what we have now)')
    ap.add_argument('--kernel-src', required=True, help='the kernel source tree (Kconfig files)')
    ap.add_argument('-o', '--output', help='write the fragment here')
    ap.add_argument('--final', help='.config after `make olddefconfig` with the fragment: list the options that were dropped')
    ap.add_argument('--prune', action='store_true', help='with --final: leave the dropped options out of the fragment')
    ap.add_argument('--report', action='store_true', help='print the number of options per directory')
    a = ap.parse_args()

    ref, mine = load_config(a.reference), load_config(a.mine)
    info = scan_kconfig(a.kernel_src)
    allow_names = set(ALLOW_NAMES)
    picked = collections.OrderedDict()
    for sym in sorted(ref):
        v = ref[sym]
        if v not in ('y', 'm') or mine.get(sym) in ('y', 'm'):
            continue
        if sym not in info:
            continue                                        # does not exist in our kernel
        d, typ, prompt = info[sym]
        if not prompt or typ not in ('tristate', 'bool'):
            continue                                        # not selectable (it is switched on by another option) or not on/off
        if DENY.search(sym):
            continue
        if sym not in allow_names:
            if not under(d, ALLOW_DIRS) or under(d, DENY_DIRS):
                continue
        picked[sym] = ('m' if typ == 'tristate' and sym not in EXTRA_Y else 'y', d)
    if a.final:
        final = load_config(a.final)
        dropped = [s for s in picked if final.get(s) not in ('y', 'm')]
        print('%d of %d options were dropped by Kconfig (unmet dependency)' % (len(dropped), len(picked)), file=sys.stderr)
        if a.prune:
            for s in dropped:
                del picked[s]
        elif dropped:
            print('dropped: ' + ' '.join(dropped), file=sys.stderr)
    if a.report:
        c = collections.Counter(d for _, d in picked.values())
        for d, n in sorted(c.items()):
            print('%5d  %s' % (n, d))
    print('%d options' % len(picked), file=sys.stderr)
    if a.output:
        with open(a.output, 'w') as f:
            f.write('# PrivOS kernel, part 3: more hardware drivers (merged after kernel-hw.fragment by stage2/10-kernel.sh).\n'
                    '#\n'
                    '# Made with tools/kernel-hw-audit.py: the hardware drivers that a mainstream distribution kernel has and PrivOS\n'
                    '# lacked, restricted to the directories and names in that tool (no debugging, no tracing, no FireWire, no parallel\n'
                    '# port, no /dev/mem). Drivers are modules; the udev rules of the system load them from the modalias of the hardware.\n'
                    '# Options whose dependencies are not met are dropped by Kconfig and listed in the build log by stage2/kcheck.py.\n'
                    '# Do not edit by hand: change the tool, run it again (keep the --reference config of your choice out of the tree).\n\n')
            last = None
            for sym, (val, d) in sorted(picked.items(), key=lambda kv: (kv[1][1], kv[0])):
                grp = d.split('/')
                grp = '/'.join(grp[:3] if grp[0] == 'drivers' and len(grp) > 2 else grp[:2])
                if grp != last:
                    f.write('\n# %s\n' % grp)
                    last = grp
                f.write('CONFIG_%s=%s\n' % (sym, val))
        print('written: ' + a.output, file=sys.stderr)


if __name__ == '__main__':
    sys.exit(main())
