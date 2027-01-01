#!/usr/bin/env python3
"""EmuFlight definition converter (Python edition, standard library only).

Converts a Betaflight config.h into an EmuFlight target.h. It maintains the
same inputs and the same definitions as convert.sh; tests/parity.sh compares
the two. Run with: python3 -I convert.py [-f|--force] <targetName> [targetFolder]

TARGET_CONVERT_CONFIG_DIR may name a local checkout of betaflight/config; the
converter then reads configs/<MFR>/<BOARD>/config.h from it and uses no network.
"""

import json
import os
import re
import shutil
import subprocess
import sys
import urllib.request

TREE_URL = "https://api.github.com/repos/betaflight/config/git/trees/master?recursive=1"
RAW_URL = "https://github.com/betaflight/config/raw/master/configs/{mfr}/{board}/config.h"
GENERATED_MESSAGE = "This resource file generated using https://github.com/nerdCopter/target-convert"

LICENSE = """/*
 * This file is part of EmuFlight. It is derived from Cleanflight and Betaflight.
 *
 * This is free software. You can redistribute this software
 * and/or modify this software under the terms of the GNU General
 * Public License as published by the Free Software Foundation,
 * either version 3 of the License, or (at your option) any later
 * version.
 *
 * This software is distributed in the hope that it will be useful,
 * but WITHOUT ANY WARRANTY; without even the implied warranty of
 * MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE.
 *
 * See the GNU General Public License for more details.
 *
 * You should have received a copy of the GNU General Public
 * License along with this software.
 *
 * If not, see <http://www.gnu.org/licenses/>.
 */
"""

# MCU groups EmuFlight master builds.
SUPPORTED_MCU = {
    "STM32F405", "STM32F411", "STM32F446", "STM32F7X2", "STM32F722", "STM32F745",
    "STM32H723", "STM32H725", "STM32H730", "STM32H743", "STM32H750",
    "AT32F435G", "AT32F435M",
}

# Defines EmuFlight needs per MCU group but does not default: the Betaflight generic board identifier of the AT32,
# H730 and H750 groups and the AT32 flash page size.
GROUP_DEFINES = {
    "AT32F435G": ['#define TARGET_BOARD_IDENTIFIER "A435"', "#define FLASH_PAGE_SIZE ((uint32_t)0x0800) // 2K sectors"],
    "AT32F435M": ['#define TARGET_BOARD_IDENTIFIER "A435"', "#define FLASH_PAGE_SIZE ((uint32_t)0x1000) // 4K sectors"],
    "STM32H730": ['#define TARGET_BOARD_IDENTIFIER "S730"'],
    "STM32H750": ['#define TARGET_BOARD_IDENTIFIER "S750"'],
}
H750_FLASH_NOTE = ("The H750 has 128 KB of internal flash; the firmware does not fit. Run it from external flash: "
                   "set FC_VMA_ADDRESS and CONFIG_IN_EXTERNAL_FLASH as the SPRACINGH7NANO target does.")

# USE_ defines EmuFlight has no driver for: written as a comment.
UNSUPPORTED_USE = re.compile(
    r"USE_(ACCGYRO_(LSM6DSV16X|LSM6DSK320X|LSM6DSO|ICM40609D|ICM42686P|ICM45605|ICM45686"
    r"|IIM42652|IIM42653)|GYRO_CLKIN|OCTOSPI(_DEVICE_[0-9]+)?)")

# Flash chips: (search pattern, define written)
NOR_FLASH = [("USE_FLASH_W25Q128FV", "#define USE_FLASH_W25Q128FV"),
             ("USE_FLASH_W25M512", "#define USE_FLASH_W25M512")]
NAND_FLASH = [("USE_FLASH_W25M02G", "#define USE_FLASH_W25M02G"),
              ("USE_FLASH_W25N01G", "#define USE_FLASH_W25N01G"),
              ("USE_FLASH_W25N02K", "#define USE_FLASH_W25N02K")]

# Gyro drivers: (trigger regex, define lines written before the GYRO_1 lines,
# comment lines, GYRO_1 line templates {a}=align {cs}=CS pin {spi}=SPIDEV bus, log name)
GYRO_DRIVERS = [
    ("SPI_MPU9250", [], [],
     ["#define ACC_MPU9250_ALIGN        {a}", "#define GYRO_MPU9250_ALIGN       {a}",
      "#define MPU9250_CS_PIN           {cs}", "#define MPU9250_SPI_BUS          {spi}"]),
    ("SPI_MPU6000", [], [],
     ["#define ACC_MPU6000_ALIGN        {a}", "#define GYRO_MPU6000_ALIGN       {a}",
      "#define MPU6000_CS_PIN           {cs}", "#define MPU6000_SPI_BUS          {spi}"]),
    ("SPI_MPU6500|SPI_ICM2060[1-2]", [], [("SPI_ICM2060[1-2]", "// ICM2060x detected by MPU6500 driver")],
     ["#define ACC_MPU6500_ALIGN        {a}", "#define GYRO_MPU6500_ALIGN       {a}",
      "#define MPU6500_CS_PIN           {cs}", "#define MPU6500_SPI_BUS          {spi}"]),
    ("SPI_ICM20689", [], [],
     ["#define ACC_ICM20689_ALIGN       {a}", "#define GYRO_ICM20689_ALIGN      {a}",
      "#define ICM20689_CS_PIN          {cs}", "#define ICM20689_SPI_BUS         {spi}"]),
    ("SPI_ICM42688P", [], [],
     ["#define ACC_ICM42688P_ALIGN      {a}", "#define GYRO_ICM42688P_ALIGN     {a}",
      "#define ICM42688P_CS_PIN         {cs}", "#define ICM42688P_SPI_BUS        {spi}"]),
    ("ACCGYRO_BMI270", ["#define USE_SPI_GYRO"], [],
     ["#define ACC_BMI270_ALIGN         {a}", "#define GYRO_BMI270_ALIGN        {a}",
      "#define BMI270_CS_PIN            {cs}", "#define BMI270_SPI_BUS           {spi}"]),
    ("ACCGYRO_BMI160", ["#define USE_SPI_GYRO", "#define USE_MPU_DATA_READY_SIGNAL"], [],
     ["#define ACC_BMI160_ALIGN         {a}", "#define GYRO_BMI160_ALIGN        {a}",
      "#define BMI160_CS_PIN            {cs}", "#define BMI160_SPI_BUS           {spi}",
      "#define BMI160_INT_EXTI          {exti}", "#define BMI160_SPI_DIVISOR       16"]),
]

RECOGNIZED_GYRO = re.compile(
    r"^[ \t\r\f\v]*#[ \t\r\f\v]*define[ \t\r\f\v]+USE_(GYRO_SPI_(MPU6000|MPU6500|MPU9250|ICM20689"
    r"|ICM20601|ICM20602|ICM42688P)|ACCGYRO_BMI(270|160))([ \t\r\f\v]|$)")

S = r"[ \t\r\f\v]"
NOTICE_SDIO = "SDIO: define SDIO_DMA DMAx_StreamX in target.h and verify it."


def awk_fields(line):
    return [f for f in re.split(r"[ \t\n]+", line) if f != ""]


def awk3(lines):
    """awk '{print $3}' over lines, as $(...) returns it (trailing newlines removed)."""
    vals = []
    for line in lines:
        f = awk_fields(line)
        vals.append(f[2] if len(f) > 2 else "")
    return "\n".join(vals).rstrip("\n")


def continued(line):
    return re.search(r"\\" + S + r"*$", line) is not None


class Converter:
    def __init__(self, board, dest, force):
        self.board = board
        self.dest = dest
        self.force = force
        self.resources = os.path.join(dest, "resources")
        self.config_path = os.path.join(self.resources, "config.h")
        self.target_h = os.path.join(dest, "target.h")
        self.open_items_path = os.path.join(self.resources, "open-items.txt")
        self.created_dest = False
        self.cfg = []
        self.h = ""
        self.items = []

    # -- config queries (grep equivalents) ---------------------------------
    def grep(self, pat):
        rx = re.compile(pat)
        return [ln for ln in self.cfg if rx.search(ln)]

    def grepw(self, word):
        rx = re.compile(r"(?<![A-Za-z0-9_])" + re.escape(word) + r"(?![A-Za-z0-9_])")
        return [ln for ln in self.cfg if rx.search(ln)]

    def has(self, pat):
        return bool(self.grep(pat))

    def cfg_value(self, name):
        """Value of the first '#define NAME VALUE' line; different values on several lines are an open item."""
        head = re.compile(r"^" + S + r"*#" + S + r"*define" + S + r"+" + re.escape(name) + r"(" + S + r"|$)")
        strip = re.compile(r"^" + S + r"*#" + S + r"*define" + S + r"+" + re.escape(name) + S + r"*")
        vals = [re.split(r"[ \t]+", strip.sub("", ln, count=1))[0] for ln in self.cfg if head.search(ln)]
        if len({v for v in vals if v}) > 1:
            self.notice(f"{name} has different values in config.h ({' '.join(vals)}); the first is used.")
        return vals[0] if vals else ""

    # -- output helpers -----------------------------------------------------
    def w(self, text=""):
        self.h += text + "\n"

    def copy(self, lines):
        for ln in lines:
            self.w(ln)

    def translate(self, search, output):
        if self.has(search):
            self.w(output)

    def notice(self, text):
        self.items.append(text)

    def sed_lines(self, fn):
        lines = self.h.split("\n")
        last = lines.pop()
        out = []
        for ln in lines:
            r = fn(ln)
            if r is not None:
                out.append(r)
        self.h = "".join(x + "\n" for x in out) + last

    # -- steps --------------------------------------------------------------
    def abort_cleanup(self):
        if self.created_dest:
            shutil.rmtree(self.dest, ignore_errors=True)

    def fetch_config(self):
        local = os.environ.get("TARGET_CONVERT_CONFIG_DIR")
        board = self.board
        if local:
            root = os.path.join(local, "configs")
            mfr = None
            if os.path.isdir(root):
                for m in sorted(os.listdir(root)):
                    if re.fullmatch(r"[A-Za-z0-9]+", m) and \
                            os.path.isfile(os.path.join(root, m, board, "config.h")):
                        mfr = m
                        break
            if not mfr:
                print(f"board '{board}' not found in betaflight/config. aborting.")
                self.abort_cleanup()
                sys.exit(1)
            print(f"manufacturer: {mfr}")
            shutil.copyfile(os.path.join(root, mfr, board, "config.h"), self.config_path)
            return
        print("resolving manufacturer directory...")
        try:
            with urllib.request.urlopen(TREE_URL, timeout=60) as r:
                tree = r.read().decode("latin-1")
        except Exception:
            tree = ""
        if not tree:
            print("failed to query betaflight/config repo tree. aborting.")
            self.abort_cleanup()
            sys.exit(1)
        m = re.search(r"configs/([A-Za-z0-9]+)/" + re.escape(board) + r"/config\.h", tree)
        if not m:
            print(f"board '{board}' not found in betaflight/config. aborting.")
            self.abort_cleanup()
            sys.exit(1)
        mfr = m.group(1)
        print(f"manufacturer: {mfr}")
        print("downloading...")
        part = self.config_path + ".part"
        try:
            with urllib.request.urlopen(RAW_URL.format(mfr=mfr, board=board), timeout=60) as r, \
                    open(part, "wb") as f:
                f.write(r.read())
        except Exception:
            if os.path.exists(part):
                os.remove(part)
            print("download failed. aborting.")
            self.abort_cleanup()
            sys.exit(1)
        os.replace(part, self.config_path)

    def run(self):
        sha = subprocess.run(["git", "rev-parse", "--short", "HEAD"], capture_output=True,
                             text=True).stdout.strip("\n")
        diff = subprocess.run(["git", "diff", "--shortstat"], capture_output=True,
                              text=True).stdout.strip("\n")
        generated_sha = "Commit: " + sha
        if diff:
            generated_sha += " +" + diff
        print("")
        print(GENERATED_MESSAGE)
        print(generated_sha)
        print("")

        if os.path.exists(self.dest) and not self.force:
            print(f"'{self.dest}' already exists. aborting; use --force to overwrite.")
            sys.exit(1)
        print(f"creating {self.board}")
        self.created_dest = not os.path.exists(self.dest)
        os.makedirs(self.resources, exist_ok=True)

        self.fetch_config()
        with open(self.config_path, "r", encoding="latin-1", newline="") as f:
            self.cfg = f.read().split("\n")
        if self.cfg and self.cfg[-1] == "":
            self.cfg.pop()
        print(f"config.h: {self.config_path}")

        first = self.grep("FC_TARGET_MCU")[:1]
        mcu = awk3(first)
        print(f"MCU: {mcu}")
        if mcu not in SUPPORTED_MCU:
            print(" - not an STM32F4, F7, H7 or AT32F435 config.")
            print(" - aborting.")
            self.abort_cleanup()
            sys.exit(1)

        for stale in ("target.c", "target.mk"):
            p = os.path.join(self.dest, stale)
            if os.path.exists(p):
                os.remove(p)
        p = os.path.join(self.resources, "timers.txt")
        if os.path.exists(p):
            os.remove(p)

        print("skipping any VTX RTC6705; add the RTC6705 defines to target.h by hand if the board has one.")
        print(f"building {self.target_h}")
        self.build(mcu, generated_sha)
        self.finish()

    def build(self, mcu, generated_sha):
        w, grep, has, translate, copy = self.w, self.grep, self.has, self.translate, self.copy
        self.h = LICENSE + "\n"
        w("// " + GENERATED_MESSAGE)
        w("// " + generated_sha)
        w()
        w("#pragma once")
        w()
        copy(grep("BOARD_NAME"))
        copy(grep("MANUFACTURER_ID"))
        for ln in grep("define FC_TARGET_MCU"):
            w(re.sub(r"(FC_TARGET_MCU" + S + r"+)STM32F722", r"\1STM32F7X2", ln, count=1))
        for line in GROUP_DEFINES.get(mcu, []):
            w(line)
        if mcu == "STM32H750":
            self.notice(H750_FLASH_NOTE)
        w()

        # timers
        print("building TIMER_PIN_MAPPING")
        timer_start = re.compile(r"^" + S + r"*#" + S + r"*define" + S + r"+TIMER_PIN_MAPPING(" + S + r"|$)")
        tm = []
        on = False
        for ln in self.cfg:
            if timer_start.search(ln):
                on = True
            if on:
                tm.append(ln)
                if not continued(ln):
                    on = False
        timer_map = "\n".join(tm).rstrip("\n")
        if not timer_map:
            self.notice("TIMER_PIN_MAPPING not found in config.h; add the timer map to target.h manually.")
        else:
            w(timer_map)
        copy(grep(r"^" + S + r"*#" + S + r"*define" + S +
                  r"+(MOTOR[0-9]+_PIN|SERVO[0-9]+_PIN|RX_PWM[0-9]+_PIN|RX_PPM_PIN|LED_STRIP_PIN"
                  r"|TRANSPONDER_PIN|CAMERA_CONTROL_PIN|GYRO_[0-9]+_CLKIN_PIN|TIMUP[0-9]+_DMA_OPT)" + S))
        w()

        # USE_ definitions
        print("building USE_")
        for ln in grep("define USE_"):
            if UNSUPPORTED_USE.search(ln):
                w(f"// {ln} // not supported in EmuFlight")
            elif re.search(r"USE_ESCSERIAL(" + S + r"|$)", ln):
                pass
            else:
                w(ln)
        translate("USE_BARO", "#define USE_BARO")
        if has(r"^" + S + r"*#" + S + r"*define" + S + r"+USE_OCTOSPI"):
            self.notice("OctoSPI flash is not supported by EmuFlight; the USE_OCTOSPI defines are commented out in target.h.")
        w()

        w("#define USE_VCP")
        if has("USE_FLASH") or has("FLASH_CS_PIN"):
            w("#define USE_FLASHFS")
            has_nor = has(r"USE_FLASH_(W25Q128FV|M25P16|W25M512|PY25Q128HA)")
            has_nand = has(r"USE_FLASH_(W25N01G|W25N02K|W25M02G)")
            if has_nor or not has_nand:
                for search, out in NOR_FLASH:
                    translate(search, out)
                w("#define USE_FLASH_M25P16    // 16MB Micron M25P16 driver; drives all unless QSPI")
            for search, out in NAND_FLASH:
                translate(search, out)
        translate("USE_MAX7456", "#define USE_OSD")
        w()

        # led
        print("building LED")
        translate("LED[0-9]_PIN", "#define USE_LED")
        copy(grep("LED[0-9]_PIN"))
        translate("define" + S + "+LED_STRIP_PIN", "#define USE_LED_STRIP")

        # beeper, cam-control, usb
        print("building beeper, cam, usb")
        translate("BEEPER_", "#define USE_BEEPER")
        copy(grep(r"^" + S + r"*#" + S + r"*define" + S + r"+BEEPER_PIN" + S))
        copy(grep("BEEPER_INVERTED"))
        if has("USB_DETECT_PIN"):
            w("#define USE_USB_DETECT")
            copy(grep("USB_DETECT_PIN"))
        w()

        # spi
        print("building SPI")
        translate("SPI", "#define USE_SPI")
        for i in range(1, 7):
            translate(r"^" + S + r"*#" + S + r"*define" + S + rf"+SPI{i}_", f"#define USE_SPI_DEVICE_{i}")
            copy(grep(f"SPI{i}_SCK_PIN"))
            copy(grep(r"^" + S + r"*#" + S + r"*define" + S + rf"+SPI{i}_(TX|RX)_DMA_OPT" + S))
            for pin in ("SDI", "SDO"):
                v = self.cfg_value(f"SPI{i}_{pin}_PIN")
                if v:
                    w(f"#define SPI{i}_{pin}_PIN        {v}")
        w()

        # gyro
        print("building GYRO")
        if has("GYRO_SPI"):
            w("#define USE_SPI_GYRO")
        if has("GYRO_[1-2]_EXTI_PIN"):
            w("#define USE_EXTI")
            w("#define USE_GYRO_EXTI")
            w()
        if has("SPI_MPU"):
            w("#define USE_MPU_DATA_READY_SIGNAL")
            copy(grep("ENSURE_MPU_DATA_READY_IS_LOW"))
            w()

        g1_cs = self.cfg_value("GYRO_1_CS_PIN")
        g1_exti = self.cfg_value("GYRO_1_EXTI_PIN")
        g1_spi = re.sub(r"^SPI([1-6])$", r"SPIDEV_\1", self.cfg_value("GYRO_1_SPI_INSTANCE"))

        gyro2 = has("GYRO_2_") and has(r"^" + S + r"*#" + S + r"*define" + S + r"+GYRO_2_SPI_INSTANCE" + S + r"+[^ \t\r\f\v]")
        if not gyro2:
            if has("GYRO_1_EXTI_PIN"):
                w(f"#define MPU_INT_EXTI         {g1_exti}")
                w()

        g1_align = self.cfg_value("GYRO_1_ALIGN") or "CW0_DEG"

        def bus_sed(ln):
            ln = ln.replace("_SPI_INSTANCE", "_SPI_BUS", 1)
            return re.sub(r"\bSPI([1-6])\b", r"SPIDEV_\1", ln)

        if gyro2:
            w(f"#define ACC_1_ALIGN          {g1_align}")
            w(f"#define GYRO_1_ALIGN         {g1_align}")
            copy(grep("GYRO_1_CS_PIN"))
            copy(grep("GYRO_1_EXTI_PIN"))
            copy([bus_sed(ln) for ln in grep("GYRO_1_SPI_INSTANCE")])
            w()
            w("#define USE_DUAL_GYRO")
            w()
            v = self.cfg_value("DEFAULT_GYRO_TO_USE")
            if v:
                w(f"#define GYRO_CONFIG_USE_GYRO_DEFAULT {v}")
            g2_align = self.cfg_value("GYRO_2_ALIGN") or "CW0_DEG"
            w(f"#define ACC_2_ALIGN          {g2_align}")
            w(f"#define GYRO_2_ALIGN         {g2_align}")
            copy(grep("GYRO_2_CS_PIN"))
            copy(grep("GYRO_2_EXTI_PIN"))
            copy([bus_sed(ln) for ln in grep("GYRO_2_SPI_INSTANCE")])
            w()
        else:
            for trigger, pre, comments, templ in GYRO_DRIVERS:
                if not has(trigger):
                    continue
                for line in pre:
                    w(line)
                for cpat, ctext in comments:
                    if has(cpat):
                        w(ctext)
                if has("GYRO_1_SPI_INSTANCE"):
                    for t in templ:
                        if "{exti}" in t and not g1_exti:
                            self.notice("BMI160 needs GYRO_1_EXTI_PIN for BMI160_INT_EXTI; add it by hand.")
                            continue
                        w(t.format(a=g1_align, cs=g1_cs, spi=g1_spi, exti=g1_exti) + ("" if "_SPI_BUS" not in t else ""))
                w()

        if not any(RECOGNIZED_GYRO.search(ln) for ln in self.cfg):
            self.notice("no recognized gyro-enable define found in config.h (checked models: MPU6000, "
                        "MPU6500, MPU9250, ICM20689, ICM20601, ICM20602, ICM42688P, BMI270, BMI160); check the "
                        "gyro defines and add missing ones by hand.")

        # uarts, softserial
        print("building UART(RX/TX), VCP, and serial-count")
        hardserial = 0
        for i in range(1, 11):
            if has(f"UART{i}_[TR]X_PIN"):
                w(f"#define USE_UART{i}")
                copy(grep(r"^" + S + r"*#" + S + r"*define" + S + rf"+UART{i}_[TR]X_PIN" + S))
                hardserial += 1
        softserial = 0
        for i in range(1, 3):
            if has(f"SOFTSERIAL{i}_[TR]X_PIN"):
                w(f"#define USE_SOFTSERIAL{i}")
                copy(grep(f"SOFTSERIAL{i}_[TR]X_PIN"))
                softserial += 1
        copy(grep("INVERTER_PIN_UART"))
        copy(grep("USART"))
        for ln in grep(r"^" + S + r"*#" + S + r"*define" + S + r"+(SERIALRX_UART|SERIALRX_PROVIDER|ESC_SENSOR_UART)(" + S + r"|$)"):
            w(re.sub(r"SERIAL_PORT_UART([123678])\b", r"SERIAL_PORT_USART\1", ln))
        w(f"#define SERIAL_PORT_COUNT {1 + hardserial + softserial}")
        w()

        # RX SPI vs serial
        if has("RX_SPI_"):
            feature_rx = "FEATURE_RX_SPI"
            if has("RX_SPI_FRSKY_X"):
                w("#define RX_SPI_DEFAULT_PROTOCOL RX_SPI_FRSKY_X")
            if has("RX_SPI_FRSKY_D"):
                w("#define RX_SPI_DEFAULT_PROTOCOL RX_SPI_FRSKY_D")
            copy(grep("RX_SPI_"))
            copy(grep("RX_CC2500_SPI_"))
            self.sed_lines(lambda ln: ln.replace("RX_SPI_CC2500_", "RX_CC2500_SPI_"))
            copy(grep("USE_RX_FRSKY_SPI_TELEMETRY"))
            copy(grep("USE_TELEMETRY_FRSKY_HUB"))
            copy(grep("RX_FRSKY_SPI_LED_PIN_INVERTED"))
            if has("RX_SPI_A7105_FLYSKY_2A"):
                w("#define USE_RX_FLYSKY")
                w("#define RX_SPI_DEFAULT_PROTOCOL RX_SPI_A7105_FLYSKY_2A")
            if has("RX_SPI_EXPRESSLRS"):
                drop = re.compile(r"^" + S + r"*#" + S + r"*define" + S + r"+RX_SPI_(CS|EXTI|BIND|LED)(" + S + r"|$)")

                def elrs(ln):
                    ln = re.sub(r"\bRX_SPI_EXPRESSLRS_(RESET|BUSY)_PIN\b", r"RX_EXPRESSLRS_SPI_\1_PIN", ln, count=1)
                    return None if drop.search(ln) else ln

                self.sed_lines(elrs)
                copy(grep("RX_EXPRESSLRS_TIMER_INSTANCE"))
                self.notice("ExpressLRS: the receiver timer needs its clock enabled; map one pin of "
                            "RX_EXPRESSLRS_TIMER_INSTANCE in TIMER_PIN_MAPPING (spare entry, dmaopt -1) when "
                            "no motor, LED or PPM pad uses that timer.")
            print("skipping other SPI based RX (CC2500 and A7105 need hand-made defines).")
            w()
        else:
            feature_rx = "FEATURE_RX_SERIAL"

        # i2c, baro, mag
        print("building I2C (BARO, MAG, etc)")
        copy(grep("BARO_CS_PIN"))
        copy(grep("BARO_SPI_INSTANCE"))
        baro_cs = self.cfg_value("BARO_CS_PIN")
        baro_spi = self.cfg_value("BARO_SPI_INSTANCE")
        for drv in ("BMP280", "MS5611", "QMP6988", "DPS310", "LPS"):
            drv_rx = re.compile(r"^" + S + r"*#" + S + r"*define" + S + rf"+USE_BARO_SPI_{drv}(" + S + r"|$)")
            if any(drv_rx.search(ln) for ln in self.cfg):
                if baro_cs and baro_spi:
                    w(f"#define {drv}_CS_PIN       {baro_cs}")
                    w(f"#define {drv}_SPI_INSTANCE {baro_spi}")
                else:
                    if not baro_cs:
                        w(f"#define {drv}_CS_PIN       NONE")
                    if baro_spi:
                        w(f"#define {drv}_SPI_INSTANCE {baro_spi}")
                    self.notice(f"USE_BARO_SPI_{drv} is defined without BARO_CS_PIN or BARO_SPI_INSTANCE; "
                                f"add {drv}_CS_PIN and {drv}_SPI_INSTANCE by hand.")

        mag_align = self.cfg_value("MAG_ALIGN")
        if not mag_align and has("USE_MAG"):
            mag_align = "CW0_DEG"
        if has("USE_MAG_SPI_AK8963") and has(r"^" + S + r"*#" + S + r"*define" + S + r"+USE_SPI_MAG(" + S + r"|$)"):
            w("#define USE_SPI_MAG")
            v = self.cfg_value("MAG_CS_PIN")
            if v:
                w(f"#define AK8963_CS_PIN {v}")
            v = self.cfg_value("MAG_SPI_INSTANCE")
            if v:
                w(f"#define AK8963_SPI_INSTANCE {v}")
            w(f"#define MAG_AK8963_ALIGN   {mag_align}")
        if has("USE_MAG_HMC5883"):
            copy(grep("USE_MAG_HMC5883"))
            w(f"#define MAG_HMC5883_ALIGN  {mag_align}")
        if has("USE_MAG_QMC5883"):
            copy(grep("USE_MAG_QMC5883"))
            w(f"#define MAG_QMC5883L_ALIGN {mag_align}")

        translate(r"^" + S + r"*#" + S + r"*define" + S + r"+I2C[1-4]_", "#define USE_I2C")
        named = re.compile(r"^" + S + r"*#" + S + r"*define" + S + r"+[A-Z0-9_]*I2C[A-Z0-9_]*(" + S + r"|$)")
        pins = re.compile(r"^" + S + r"*#" + S + r"*define" + S + r"+I2C[1-4]_(SCL|SDA)_PIN(" + S + r"|$)")
        if any(named.search(ln) for ln in self.cfg) and not any(pins.search(ln) for ln in self.cfg):
            self.notice("config.h names an I2C bus but defines no I2Cn_SCL_PIN or I2Cn_SDA_PIN; no I2C device or "
                        "pin defines are written. Add USE_I2C_DEVICE_n and the pins by hand if the board needs them.")
        translate("USE_I2C[0-4]_PULLUP", "#define USE_I2C_PULLUP")
        for i in range(1, 5):
            if has(r"^" + S + r"*#" + S + r"*define" + S + rf"+I2C{i}_"):
                w(f"#define USE_I2C_DEVICE_{i}")
                w(f"#define I2C_DEVICE_{i}      (I2CDEV_{i})")
            copy(grep(f"I2CDEV_{i}"))
            translate(f"USE_I2C{i}_PULLUP ON", f"#define I2C{i}_PULLUP true")
            translate(f"I2C{i}_OVERCLOCK ON", f"#define I2C{i}_OVERCLOCK true")
            for pin in ("SCL", "SDA"):
                v = self.cfg_value(f"I2C{i}_{pin}_PIN")
                if v:
                    w(f"#define I2C{i}_{pin}_PIN {v}")
        w()

        # flash
        print("building FLASH")
        if has("USE_FLASH") or has("FLASH_CS_PIN"):
            copy(grep("FLASH_CS_PIN"))
            copy(grep("FLASH_SPI_INSTANCE"))
            translate("BLACKBOX_DEVICE_FLASH", "#define ENABLE_BLACKBOX_LOGGING_ON_SPIFLASH_BY_DEFAULT")
            w()

        # sdcard
        if has("USE_SDCARD"):
            if has("USE_SDCARD_SPI|SDCARD_SPI_INSTANCE|SDCARD_SPI_CS_PIN"):
                w("#define USE_SDCARD_SPI")
                copy(grep("SDCARD_SPI_CS_PIN"))
                copy(grep("SDCARD_SPI_INSTANCE"))
                w("#define SDCARD_SPI_FULL_SPEED_CLOCK_DIVIDER     4")
                w("#define SDCARD_SPI_INITIALIZATION_CLOCK_DIVIDER 256")
                self.notice("SDCARD_SPI_*_CLOCK_DIVIDER values are defaults; validate on hardware "
                            "(full speed: 2, 4, 8; initialization: 128, 256).")
            else:
                w("#define USE_SDCARD_SDIO")
                copy(grep(r"^" + S + r"*#" + S + r"*define" + S + r"+SDIO_(CK|CMD|D[0-3])_PIN(" + S + r"|$)|^" +
                          S + r"*#" + S + r"*define" + S + r"+SDIO_(DEVICE|USE_4BIT|CLOCK_DIV)(" + S + r"|$)"))
                if not mcu.startswith("STM32H7"):
                    self.notice(NOTICE_SDIO)
            self.notice("SD card: SDCARD_DMA_STREAM_TX_FULL, SDCARD_DMA_STREAM_TX, SDCARD_DMA_CLK and "
                        "SDCARD_DMA_CHANNEL_TX_COMPLETE_FLAG may be needed (rare).")
            translate("BLACKBOX_DEVICE_SDCARD", "#define ENABLE_BLACKBOX_LOGGING_ON_SDCARD_BY_DEFAULT")
            copy(grep("SDCARD_DETECT_INVERTED"))
            w()

        # max7456
        print("building MAX7456")
        if has("USE_MAX7456"):
            copy(grep("MAX7456_SPI_CS_PIN"))
            copy(grep("MAX7456_SPI_INSTANCE"))
            w()

        # adc
        print("building ADC")
        translate("ADC", "#define USE_ADC")
        for name, out in (("ADC_VBAT_PIN", "VBAT_ADC_PIN"), ("ADC_CURR_PIN", "CURRENT_METER_ADC_PIN"),
                          ("ADC_RSSI_PIN", "RSSI_ADC_PIN")):
            v = self.cfg_value(name)
            if v:
                w(f"#define {out} {v}")
        copy(grep("ADC[0-9]_DMA_OPT"))
        copy(grep("DEFAULT_VOLTAGE_METER_SOURCE"))
        scale = self.cfg_value("DEFAULT_VOLTAGE_METER_SCALE")
        if scale:
            w(f"#define DEFAULT_VOLTAGE_METER_SCALE {scale}")
        copy(grep("DEFAULT_CURRENT_METER_SOURCE"))
        curscale = self.cfg_value("DEFAULT_CURRENT_METER_SCALE")
        if curscale:
            w(f"#define DEFAULT_CURRENT_METER_SCALE {curscale}")
        copy(grep("ADC_INSTANCE"))
        w()

        # dshot
        print("building DMAR")
        if has("DSHOT_DMAR"):
            translate("DEFAULT_DSHOT_BURST DSHOT_DMAR_ON", "#define ENABLE_DSHOT_DMAR true")
            translate("DEFAULT_DSHOT_BURST DSHOT_DMAR_OFF", "#define ENABLE_DSHOT_DMAR false")
            w()

        # esc serial timer
        print("building ESC")
        if has("ESCSERIAL"):
            v = self.cfg_value("ESCSERIAL_PIN")
            if v:
                w(f"#define ESCSERIAL_TIMER_TX_PIN {v}")
            w()

        # pinio
        print("building PINIO")
        if has("PINIO[0-9]_"):
            copy(grep("PINIO[0-9]_"))
            w("#define USE_PINIOBOX")
            w()

        # button
        print("building button")
        if has("BUTTON_[AB]"):
            copy(grep("USB_MSC_BUTTON_PIN"))
            copy(grep("BUTTON_[AB]"))
            w()

        w()

        print("building static default FEATURES")
        feat = re.compile(r"^" + S + r"*#" + S + r"*define" + S + r"+DEFAULT_FEATURES" + S)
        on = False
        for ln in self.cfg:
            if feat.search(ln):
                on = True
            if on:
                w(ln)
                if not continued(ln):
                    on = False
        w(f"#define DEFAULT_RX_FEATURE     {feature_rx}")
        w()

        self.add_pin_aliases()

        print("cleaning files")
        self.sed_lines(lambda ln: None if '"TODO"' in ln else ln)
        self.dedup()
        self.check_timer_tokens(timer_map)
        self.check_hand_items()
        self.check_conflicts()

    def add_pin_aliases(self):
        """A pin define whose value is a name (SPI1_NSS_PIN, PERIPH_12V_EN) needs the reference's define of that name."""
        use = re.compile(r"^" + S + r"*#" + S + r"*define" + S + r"+[A-Z0-9_]+_(?:PIN|ALIGN|SPI_INSTANCE)" + S + r"+([A-Z][A-Z0-9_]*)" + S
                         + r"*(//.*)?$")
        for _ in range(3):
            lines = self.h.split("\n")
            used = []
            for ln in lines:
                m = use.search(ln)
                if m and not re.fullmatch(r"NONE|P[A-K][0-9]+", m.group(1)) and m.group(1) not in used:
                    used.append(m.group(1))
            added = False
            for tok in sorted(used):
                rx = re.compile(r"^" + S + r"*#" + S + r"*define" + S + r"+" + re.escape(tok) + r"(" + S + r"|$)")
                if any(rx.search(ln) for ln in lines):
                    continue
                v = self.cfg_value(tok)
                if v:
                    self.w(f"#define {tok} {v}")
                    added = True
            if not added:
                break

    def dedup(self):
        timer_start = re.compile(r"^" + S + r"*#" + S + r"*define" + S + r"+TIMER_PIN_MAPPING(" + S + r"|$)")
        seen = set()
        out = []
        in_map = False
        lines = self.h.split("\n")
        lines.pop()
        for ln in lines:
            if timer_start.search(ln):
                in_map = True
            if in_map:
                out.append(ln)
                if not continued(ln):
                    in_map = False
                continue
            if awk_fields(ln) and ln in seen:
                continue
            seen.add(ln)
            out.append(ln)
        self.h = "".join(x + "\n" for x in out)

    def check_timer_tokens(self, timer_map):
        toks = set()
        pin_rx = re.compile(r"^P[A-K][0-9]+$")
        for ln in timer_map.split("\n"):
            for m in re.finditer(r"TIMER_PIN_MAP" + S + r"*\([^,]*,[^,]*,", ln):
                field2 = m.group(0).split(",")[1]
                tok = re.sub(S, "", field2)
                if not pin_rx.search(tok):
                    toks.add(tok)
        for tok in sorted(toks):
            rx = re.compile(r"^" + S + r"*#" + S + r"*define" + S + r"+" + re.escape(tok) + S)
            if not any(rx.search(ln) for ln in self.h.split("\n")):
                self.notice(f"TIMER_PIN_MAPPING names {tok}, which target.h does not define.")

    def check_hand_items(self):
        def defined(name, tail=r"(" + S + r"|$)"):
            rx = re.compile(r"^" + S + r"*#" + S + r"*define" + S + r"+" + name + tail)
            return any(rx.search(ln) for ln in self.h.split("\n"))

        ext = re.compile(r"^" + S + r"*#" + S + r"*define" + S + r"+(USE_FIRMWARE_PARTITION|CONFIG_IN_EXTERNAL_FLASH|"
                         r"CONFIG_IN_MEMORY_MAPPED_FLASH)(" + S + r"|$)")
        if any(ext.search(ln) for ln in self.cfg):
            self.notice("config.h runs the firmware or the configuration from external flash, which EmuFlight supports "
                        "only through FC_VMA_ADDRESS and CONFIG_IN_EXTERNAL_FLASH in a hand-made target.h. The link "
                        "fails when the firmware does not fit the internal flash.")
        if self.has("GYRO_2_") and not defined("GYRO_2_SPI_BUS", S):
            self.notice("config.h has GYRO_2_ defines without GYRO_2_SPI_INSTANCE; no second gyro defines are "
                        "written. Add the second gyro bus by hand.")
        if defined("USE_RX_SPI") and not defined("(RX_SPI_CS_PIN|USE_RX_SOFTSPI)"):
            self.w("#define RX_SPI_CS_PIN NONE")
            self.notice("USE_RX_SPI is defined without RX_SPI_CS_PIN; EmuFlight needs the receiver chip select "
                        "pin. Add it by hand.")
        if defined("USE_MAG_SPI_AK8963") and not (defined("AK8963_CS_PIN", S) and defined("AK8963_SPI_INSTANCE", S)):
            self.notice("USE_MAG_SPI_AK8963 is defined without AK8963_CS_PIN or AK8963_SPI_INSTANCE; add both by hand.")

    def check_conflicts(self):
        rx = re.compile(r"^" + S + r"*#" + S + r"*define" + S + r"+([A-Z0-9_]+_PIN|MPU_INT_EXTI)" + S + r"+P[A-K][0-9]+")
        gyro_cs = re.compile(r"^(MPU|ICM|BMI|LSM|GYRO)[A-Z0-9_]*_CS_PIN$")
        baro_cs = re.compile(r"^(BARO|BMP|DPS|LPS|MS5611|QMP)[A-Z0-9_]*_CS_PIN$")
        seen = set()
        names = {}
        for ln in self.h.split("\n"):
            if not rx.search(ln):
                continue
            f = awk_fields(ln)
            role = f[1] if len(f) > 1 else ""
            pad = f[2] if len(f) > 2 else ""
            if gyro_cs.search(role):
                role = "GYRO_CS_PIN"
            elif baro_cs.search(role):
                role = "BARO_CS_PIN"
            elif role == "MPU_INT_EXTI":
                role = "GYRO_1_EXTI_PIN"
            if (pad, role) not in seen:
                seen.add((pad, role))
                names[pad] = names.get(pad, "") + " " + role
        found = []
        for pad, joined in names.items():
            if len(joined.split()) > 1 and re.search(r"(_CS_PIN|_EXTI_PIN|ADC_PIN|BEEPER_PIN|_BUSY_PIN|_RESET_PIN)", joined):
                found.append(f"{pad}:{joined}")
        for line in sorted(found):
            self.notice(f"pad shared by several roles, check the board before keeping it: {line}")

    def finish(self):
        with open(self.target_h, "w", encoding="latin-1", newline="") as f:
            f.write(self.h)
        print("")
        print("Task finished. No guarantees; Definitions are likely incomplete.")
        if self.items:
            with open(self.open_items_path, "w", encoding="latin-1", newline="") as f:
                f.write("".join(x + "\n" for x in self.items))
            print(f"Open items: {self.open_items_path}")
            for x in self.items:
                print(x)
        else:
            if os.path.exists(self.open_items_path):
                os.remove(self.open_items_path)
        print("Please cleanup target files before Pull-Requesting.")
        print("")
        print(f"Folder: {self.dest}")


def main(argv):
    prog = os.path.basename(argv[0])
    force = False
    args = []
    for a in argv[1:]:
        if a in ("-f", "--force"):
            force = True
        elif a.startswith("-"):
            print(f"unknown option '{a}'. aborting.")
            return 1
        else:
            args.append(a)
    if len(args) < 1 or len(args) > 2:
        print("EmuFlight partial target converter script.")
        print(f"Usage: {prog} [-f|--force] <targetName> [targetFolder]")
        print(f"   Ex: {prog} TUNERCF405")
        print(f"   Ex: {prog} TUNERCF405 ./")
        print(f"   Ex: {prog} MAMBAF722_2022B ../EmuFlight/src/main/target/")
        print("")
        print("note: config.h downloaded from https://github.com/betaflight/config/")
        print("      TIMER_PIN_MAPPING, named pins and DMA options are copied verbatim from config.h.")
        print("      An existing <targetFolder>/<targetName> aborts the run unless --force is given.")
        print("      Open items are written to <targetName>/resources/open-items.txt.")
        return 0
    board = args[0]
    dest = os.path.join(args[1] if len(args) > 1 else ".", board)
    Converter(board, dest, force).run()
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
