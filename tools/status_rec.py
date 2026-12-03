"""Decoder for the binary status records (src/status_rec.h).

The firmware's status report exists as two binary records, which the
application sends by its own means (see docs/DESIGN.md section 4e):

    status_full_t     744 bytes: everything the USB console prints
    status_compact_t  110 bytes: the debug-critical subset

This tool turns them back into text that looks like the USB console:

    full     the readable report (as with 'h'), or with --machine the
             "GROUP key=value" lines (as with 'm')
    compact  a shortened readable report. Values the record leaves out are
             not shown; per-report changes (+n) come from the previous
             record in the same input.

Input is raw records, back to back, from a file or stdin. The record type is
taken from the length (a multiple of 744 or 110 bytes) unless --type says.
How the records are framed on the wire is up to the application, so strip
any framing first. Examples:

    py tools/status_rec.py capture_full.bin
    py tools/status_rec.py --type compact capture.bin
    py tools/status_rec.py --hex 01c8...            # one record as hex text
    py tools/status_rec.py --machine capture_full.bin
    py tools/status_rec.py --demo                   # made-up records, no input needed

This is a starting point, not a finished tool: the text tables below are
copies of the firmware's (status.c, wirecheck.c, prof.c) and must be kept
in step with them by hand. When src/status_rec.h is found next to this file,
its _Static_assert sizes are checked against the layouts here.
"""

from __future__ import annotations

import argparse
import os
import re
import struct
import sys
from typing import Any

# ---------------------------------------------------------------- layouts
#
# Each layout lists the C fields in order. An entry is (name, code) where
# code is a struct format code ("I", "3i", "16s", "x" padding), a nested
# layout (list), or (layout, count) for an array of structs. The C structs
# have no implicit padding, so packing them with "<" (no alignment) gives
# the same bytes as the firmware.

CTR = [("total", "I"), ("delta", "I")]  # status_ctr_t

FULL_HDR = [
    ("version", "B"), ("app_mode", "B"), ("size", "H"), ("seq", "I"), ("uptime_ms", "I"), ("build_id", "16s"),
    ("partition", "b"), ("boot_type", "B"), ("tbyb", "B"), ("chip_rev", "B"), ("baud_ok", "B"), ("trial", "B"),
    (None, "2x"),
]
FULL_CRASH = [
    ("irq", "I"), ("isr_tick", "I"), ("loop_tick", "I"), ("pc", "I"), ("lr", "I"), ("cfsr", "I"),
    ("panic_fmt", "I"), ("panic_arg", "2I"), ("kind", "B"), ("crumb", "B"), ("exception", "B"),
    ("panic_msg_ok", "B"), ("panic_msg", "100s"),
]
FULL_LINK = [
    ("rx_overflow", CTR), ("tx_reject", CTR), ("framing", CTR), ("brk", CTR), ("overrun", CTR),
    ("pattern_err", CTR), ("baud", "I"), ("rx_hwm", "I"), ("tx_hwm", "I"), ("tx_irq", "I"), ("rx_bytes", "I"),
    ("tx_bytes", "I"), ("rx_period", "I"), ("tx_period", "I"),
]
FULL_MAG = [
    ("i2c_error", CTR), ("missed_tick", CTR), ("timeout", CTR), ("no_ack", CTR), ("wrong_id", CTR),
    ("bus_clear", CTR), ("recovered", CTR), ("not_ready", CTR), ("offset_cal", CTR), ("saturated", CTR),
    ("runtime_fault", CTR), ("field", "3i"), ("offset", "3i"), ("rate_hz", "I"), ("rate_req_hz", "I"),
    ("sr_mode", "I"), ("sr_interval", "I"), ("valid", CTR), ("gaps", CTR), ("invalid", "I"), ("stale", "I"),
    ("noise_n", "I"), ("noise_ug", "3I"), ("stuck_flags", "I"), ("stuck_ticks", "I"), ("stuck_max", "I"),
    ("stuck_runs", "I"), ("stuck_abrt_src", "I"), ("stuck_txflr", "I"), ("stuck_status", "I"),
    ("stuck_state", "B"), ("fault", "B"), ("cause", "B"), ("fault_id", "B"), ("bw", "B"), ("sample_valid", "B"),
    ("offset_valid", "B"), ("offset_apply", "B"), ("rate_req_supported", "B"), (None, "3x"),
]
FULL_NV = [
    ("seq", "I"), ("saves", "I"), ("erases", "I"), ("last_err", "i"), ("last_us", "I"), ("rate_hz", "I"),
    ("offset_apply", "B"), ("offset_raw", "B"), (None, "2x"),
]
FULL_WIRE = [
    ("ran", "B"), ("sda_low", "B"), ("scl_low", "B"), ("sda_pullup", "B"), ("scl_pullup", "B"), ("shorted", "B"),
    ("mag_found", "B"), ("mag_found_swapped", "B"), ("n_found", "2B"), ("found0", "4B"), ("found1", "4B"),
    ("verdict", "B"), (None, "x"),
]
FULL_BOOT = [
    ("t_fast_us", "H"), ("t_slow_us", "H"), ("t_rs_us", "H"), ("t_200_us", "H"), ("ran", "B"), ("id", "B"),
    ("status", "B"), ("cause", "B"), ("cal_ok", "B"), ("cal_status", "B"), ("burst_status", "B"),
    ("direct_status", "B"), ("verdict", "B"), (None, "3x"),
]
PROF = [("last_us", "I"), ("max_us", "I"), ("avg_us", "I")]
FULL_TIMING = [
    ("isr_uart0_ns", "I"), ("isr_uart1_ns", "I"), ("isr_txdma_ns", "I"), ("isr_i2c_ns", "I"), ("isr_tick_ns", "I"),
    ("crit_ns", "I"), ("api_read_ns", "I"), ("api_write_ns", "I"), ("api_mag_ns", "I"), ("loop_max_us", "I"),
    ("status_max_us", "I"), ("tick_overrun", CTR), ("epoch_overrun", CTR), ("epoch_last_us", "I"),
    ("epoch_max_us", "I"), ("epoch_avg_us", "I"), ("epoch_start_max_us", "I"), ("epoch_count", "I"),
    ("prof", (PROF, 3)),
]
FULL = [
    ("hdr", FULL_HDR), ("crash", FULL_CRASH), ("link", (FULL_LINK, 2)), ("mag", FULL_MAG), ("nv", FULL_NV),
    ("wire", FULL_WIRE), ("boot", FULL_BOOT), ("timing", FULL_TIMING), ("reserved", "4I"),
]

COMPACT_LINK = [
    ("rx_overflow", "H"), ("tx_reject", "H"), ("framing", "H"), ("brk", "H"), ("overrun", "H"),
    ("pattern_err", "H"), ("rx_hwm", "H"), ("tx_hwm", "H"), ("rx_rate", "H"), ("tx_rate", "H"),
]
COMPACT = [
    ("version", "B"), ("seq", "B"), ("uptime_s", "I"), ("flags", "B"), ("sys", "B"), ("boot", "B"), ("wire", "B"),
    ("crash_exc", "B"), ("crash_addr", "I"), ("mag", "B"), ("mag_fault_id", "B"), ("field", "3h"),
    ("i2c_error", "H"), ("timeout", "H"), ("missed_tick", "H"), ("not_ready", "H"), ("runtime_fault", "H"),
    ("probe_fail", "H"), ("gaps", "H"), ("recovered", "B"), ("stuck_ticks", "B"), ("stuck_flags", "H"),
    ("link", (COMPACT_LINK, 2)), ("worst", "B"), ("isr_worst_ns", "H"), ("crit_ns", "H"), ("api_worst_ns", "H"),
    ("loop_max_us", "H"), ("tick_overrun", "H"), ("epoch_overrun", "H"), ("reserved", "4I"),
]


def _fmt(layout: list) -> str:
    out = ""
    for _name, code in layout:
        if isinstance(code, str):
            out += code
        elif isinstance(code, list):
            out += _fmt(code)
        else:
            out += _fmt(code[0]) * code[1]
    return out


def size_of(layout: list) -> int:
    return struct.calcsize("<" + _fmt(layout))


def _take(layout: list, values: list) -> dict[str, Any]:
    """Build a nested dict from a flat list of unpacked values (consumed)."""
    d: dict[str, Any] = {}
    for name, code in layout:
        if isinstance(code, list):
            d[name] = _take(code, values)
        elif isinstance(code, tuple):
            d[name] = [_take(code[0], values) for _ in range(code[1])]
        elif code.endswith("x"):
            continue
        elif code.endswith("s"):
            d[name] = values.pop(0)
        else:
            n = int(code[:-1]) if len(code) > 1 else 1
            got = [values.pop(0) for _ in range(n)]
            d[name] = got if len(code) > 1 else got[0]
    return d


def _flat(layout: list, d: dict[str, Any]) -> list:
    """Flatten a nested dict back into pack order (missing fields = 0)."""
    out: list = []
    for name, code in layout:
        if isinstance(code, list):
            out += _flat(code, d.get(name, {}))
        elif isinstance(code, tuple):
            items = d.get(name, [])
            for i in range(code[1]):
                out += _flat(code[0], items[i] if i < len(items) else {})
        elif code.endswith("x"):
            continue
        elif code.endswith("s"):
            out.append(d.get(name, b""))
        else:
            n = int(code[:-1]) if len(code) > 1 else 1
            v = d.get(name, [0] * n if n > 1 else 0)
            out += list(v) if n > 1 else [v]
    return out


def decode(layout: list, data: bytes) -> dict[str, Any]:
    return _take(layout, list(struct.unpack("<" + _fmt(layout), data)))


def encode(layout: list, d: dict[str, Any]) -> bytes:
    return struct.pack("<" + _fmt(layout), *_flat(layout, d))


FULL_SIZE = size_of(FULL)
COMPACT_SIZE = size_of(COMPACT)


def check_header() -> None:
    """Compare the sizes here with src/status_rec.h's _Static_asserts."""
    path = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "src", "status_rec.h")
    try:
        with open(path, encoding="utf-8") as f:
            text = f.read()
    except OSError:
        return
    for cname, mine in (("status_full_t", FULL_SIZE), ("status_compact_t", COMPACT_SIZE)):
        m = re.search(r"sizeof\(%s\)\s*==\s*(\d+)u" % cname, text)
        if m and int(m.group(1)) != mine:
            print(f"warning: {cname} is {m.group(1)} bytes in status_rec.h but {mine} here: update this tool",
                  file=sys.stderr)


# ------------------------------------------------------------ firmware text
# Copies of the firmware's tables. Keep in step with status.c etc.

APP_USER = 2
MODE_NAME = ["echo test", "pattern test", "user application"]
CRUMB = ["unknown", "in app_poll()", "reading USB input", "formatting a report line", "sending to USB",
         "in the main loop"]
BOOT_TYPE = ["normal", "?", "BOOTSEL", "RAM image", "flash update"]
BW = ["100 Hz", "200 Hz", "400 Hz", "800 Hz"]
RATES_HZ = [1000, 500, 250, 200, 100, 50]
CAUSE = ["OK", "no answer", "wrong ID", "bus error", "OTP not loaded", "config failed", "not ready"]
ATTN_CAUSE = ["magnetometer fault", "magnetometer not answering", "magnetometer wrong product ID",
              "magnetometer I2C bus error", "magnetometer OTP not loaded", "magnetometer configuration failed",
              "magnetometer run-time fault"]
STUCK_WHY = ["bus clear", "DMA abort", "cmd DMA", "data DMA", "IC abort", "master active", "TX FIFO", "SCL low",
             "SDA low", "I2C off"]
ISR_NAME = ["UART0 error", "UART1 error", "TX DMA", "I2C", "tick"]
API_NAME = ["link_read", "link_write", "mag_read_latest"]
PROF_NAME = ["mag", "link0", "link1"]  # prof.c, without "epoch"
ISR_LIMIT_NS, CRIT_LIMIT_NS, API_LIMIT_NS = 5000, 2000, 3000
MAG_I2C_ADDR, MMC_PRODUCT_ID, MAG_RATE_DEFAULT_HZ = 0x30, 0x30, 1000
OTP_RD_DONE = 1 << 4
MAG_BOOT_NEVER = 0xFFFF
CRASH_WATCHDOG, CRASH_FAULT, CRASH_PANIC = 1, 2, 3

WIRE_VERDICT = [
    "not run",
    "SDA and SCL both held low: shorted to GND, or the sensor's pull-ups go to an unpowered VDDIO",
    "SDA (D4) held low: shorted to GND, or pulled to an unpowered VDDIO",
    "SCL (D5) held low: shorted to GND, or pulled to an unpowered VDDIO",
    "SDA and SCL are shorted together",
    "sensor answers at 0x30, but SDA/SCL lack external pull-ups (too weak for 400 kHz): add 4.7k to 3V3",
    "sensor answers at 0x30 as wired: wiring OK",
    "sensor answers only with SDA/SCL swapped: swap the D4/D5 wires",
    "a device answers, but not at 0x30: a different chip, or not an MMC5983MA",
    "nothing answers and no pull-ups seen: sensor VDDIO not powered, or SDA/SCL not reaching the sensor",
    "nothing answers; pull-up on SCL but not SDA: check the SDA (D4) wire",
    "nothing answers; pull-up on SDA but not SCL: check the SCL (D5) wire",
    "pull-ups present but nothing answers: check CS is tied to VDDIO, VDD is powered, and GND",
]
BOOT_VERDICT = [
    "not run (sensor did not answer with ID 0x30 at start-up)",
    "measurements never finish: the TM_M trigger is not taking effect",
    "800 Hz setting not taking effect even with STOP-ended writes",
    "OTP_Rd_Done was clear after the software reset",
    "sensor timing OK (reading the data clears Meas_M_Done, so Status is read first)",
    "writes followed by a repeated START are ignored: the DMA configuration needs a STOP after each write",
    "OTP_Rd_Done was clear after the software reset (start-up check failed); timing otherwise OK",
    "sensor timing OK",
]
CFSR_BITS = [(31, "breakpoint instruction (an SDK panic or assert)"), (25, "divide by zero"),
             (24, "unaligned access"), (20, "stack overflow"), (19, "coprocessor (FPU) not enabled"),
             (18, "invalid PC on return"), (17, "invalid state (Thumb bit)"), (16, "undefined instruction"),
             (9, "bus error on data access"), (10, "imprecise bus error"), (8, "bus error on instruction fetch"),
             (12, "bus error stacking"), (11, "bus error unstacking"), (1, "memory protection: data"),
             (0, "memory protection: instruction"), (4, "memory protection stacking")]


def irq_name(irq: int) -> str:
    if irq <= 7:
        return "timer (tick or SDK alarm)"
    if 10 <= irq <= 13:
        return "DMA (UART TX)"
    if irq == 14:
        return "USB controller"
    if 15 <= irq <= 20:
        return "PIO"
    if irq in (33, 34):
        return "UART error"
    if irq in (36, 37):
        return "I2C (magnetometer)"
    if 46 <= irq <= 51:
        return "USB stack task"
    return "other"


def cfsr_text(cfsr: int) -> str:
    for bit, text in CFSR_BITS:
        if cfsr & (1 << bit):
            return text
    if cfsr & (1 << 29):
        return "vector table read failed"
    return "see CFSR" if cfsr else "no fault status"


def pick(table: list[str], i: int, default: int = 0) -> str:
    return table[i] if 0 <= i < len(table) else table[default]


# ---------------------------------------------------------- text layout
# The console's 80-column helpers (status.c put/wrap/items/cell).

WIDTH = 78
LABEL = " " * 14


def wrap(prefix: str, indent: int, text: str) -> list[str]:
    lines, cur = [], prefix
    start = len(prefix)
    for word in text.split():
        at_start = len(cur) == start
        if not at_start and len(cur) + 1 + len(word) > WIDTH:
            lines.append(cur)
            cur, start = " " * indent, indent
            at_start = True
        cur += word if at_start else " " + word
    lines.append(cur)
    return lines


def items(prefix: str, its: list[str]) -> list[str]:
    lines, cur = [], prefix
    for i, it in enumerate(its):
        if i and len(cur) + 3 + len(it) > WIDTH:
            lines.append(cur)
            cur = LABEL + it
        else:
            cur += ("   " if i else "") + it
    lines.append(cur)
    return lines


def cell(total: int, delta: int | None) -> str:
    return f"{total} (+{delta})" if delta else str(total)


def row(label: str, a: str, b: str) -> str:
    return f"  {label:<18}{a:>14}{b:>16}"


def ms_text(us: int) -> str:
    if us == 0:
        return "error"
    if us == MAG_BOOT_NEVER:
        return "never (>20 ms)"
    return f"{us // 1000}.{(us % 1000) // 10:02d} ms"


def c_printf(fmt: str, args: list[int]) -> str:
    """Rough C printf for a panic message: length modifiers dropped."""
    py = re.sub(r"%([-+ #0]*\d*(?:\.\d+)?)(?:hh|h|ll|l|z|j|t)?([diuxXcop])",
                lambda m: "%" + m.group(1) + ("d" if m.group(2) == "u" else "x" if m.group(2) == "p"
                                              else m.group(2)), fmt)
    n = len(re.findall(r"%[^%]", py))
    try:
        return py % tuple(args[:n])
    except (TypeError, ValueError):
        return fmt


def as_text(b: bytes) -> str:
    return b.split(b"\0", 1)[0].decode("ascii", "replace")


# ------------------------------------------------------ full: readable

def reset_lines(c: dict) -> list[str]:
    crumb = pick(CRUMB, c["crumb"])
    exc = c["exception"]
    if c["kind"] == CRASH_WATCHDOG:
        out = ["Last reset    WATCHDOG - main loop stopped for 2 s"]
        out += wrap(LABEL, 14, f"Main loop was {crumb}.")
        if c["irq"]:
            t = f"Stuck inside interrupt IRQ {c['irq'] - 1} ({irq_name(c['irq'] - 1)})."
        elif c["isr_tick"] != c["loop_tick"]:
            t = (f"Interrupts kept running: tick {(c['isr_tick'] - c['loop_tick']) & 0xFFFFFFFF} ms past the "
                 "main loop's last pass.")
        else:
            t = "The tick stopped at the same time (interrupts off or stalled)."
        return out + wrap(LABEL, 14, t)
    if c["kind"] == CRASH_PANIC:
        t = (f"PANIC in interrupt IRQ {exc - 16} ({irq_name(exc - 16)}):" if exc >= 16
             else f"PANIC in the main loop ({crumb}):")
        out = wrap("Last reset    ", 14, t)
        msg = as_text(c["panic_msg"])
        if not c["panic_msg_ok"]:
            t = f"(message not readable, format at 0x{c['panic_fmt']:08X})"
        elif "%s" in msg or "%%" in msg:
            t = f'"{msg}"'
        else:
            t = c_printf(f'"{msg}"', c["panic_arg"])
        return out + wrap(LABEL, 14, t)
    if c["kind"] == CRASH_FAULT:
        if exc >= 16:
            t = f"HARD FAULT in interrupt IRQ {exc - 16} ({irq_name(exc - 16)})"
        elif exc:
            t = f"HARD FAULT in exception {exc}"
        else:
            t = f"HARD FAULT in the main loop ({crumb})"
        out = wrap("Last reset    ", 14, t)
        out.append(f"{LABEL}PC 0x{c['pc']:08X}   LR 0x{c['lr']:08X}   CFSR 0x{c['cfsr']:08X}")
        return out + wrap(LABEL, 14, f"{cfsr_text(c['cfsr'])}. Look up PC and LR with: arm-none-eabi-addr2line "
                                     f"-f -e build\\diag\\firmware.elf 0x{c['pc']:08X} 0x{c['lr']:08X}")
    return ["Last reset    normal (power-on, reset button or reflash)"]


def slot_name(partition: int) -> str:
    return {-9: "unknown", 0: "A", 1: "B", -1: "- (no partition table, see README)"}.get(partition, "other")


def mag_state_lines(fault: int, cause: int, fault_id: int) -> list[str]:
    if not fault:
        return ["MAGNETOMETER  OK"]
    if cause == 1:
        return [f"MAGNETOMETER  FAULT - no answer at address 0x{MAG_I2C_ADDR:02X}"] + wrap(
            LABEL, 14, "Check power, SDA/SCL wiring and pull-ups. Re-probing 5 times a second.")
    if cause == 2:
        hint = ("Likely a bus or wiring problem. Re-probing 5 times a second." if fault_id in (0x00, 0xFF)
                else "A different device at this address? Re-probing 5 times a second.")
        return [f"MAGNETOMETER  FAULT - wrong product ID: read 0x{fault_id:02X}, expected 0x{MMC_PRODUCT_ID:02X}"
                ] + wrap(LABEL, 14, hint)
    if cause == 3:
        return ["MAGNETOMETER  FAULT - I2C bus error"] + wrap(
            LABEL, 14, "Line held low, noise, or no pull-ups. Re-probing 5 times a second.")
    if cause == 4:
        return ["MAGNETOMETER  FAULT - factory calibration (OTP) not loaded"] + wrap(
            LABEL, 14, "OTP_Rd_Done was clear after the software reset. Re-probing.")
    if cause == 5:
        return ["MAGNETOMETER  FAULT - configuration write failed; re-probing"]
    if cause == 6:
        return ["MAGNETOMETER  FAULT - samples kept arriving unfinished (not ready)"] + wrap(
            LABEL, 14, "Reconfiguring the sensor (it may have lost power).")
    return ["MAGNETOMETER  FAULT - re-probing 5 times a second"]


def stuck_text(flags: int, ticks: int, mx: int, runs: int, state: int, txflr: int, status: int,
               abrt: int) -> str:
    why = ", ".join(w for i, w in enumerate(STUCK_WHY) if flags & (1 << i)) or "nothing"
    return (f"{'STUCK NOW' if ticks else 'Last stall'}: waited {ticks if ticks else mx} ms (max {mx}, {runs} runs "
            f"> 10 ms) on {why}; state {state}, TXFLR {txflr}, status 0x{status:02X}, abort 0x{abrt:05X}")


def worst_of(values: list[int]) -> int:
    w = 0
    for i, v in enumerate(values):
        if v > values[w]:
            w = i
    return w


def render_full(f: dict) -> str:
    h, c, m, t, nv, w, bt = f["hdr"], f["crash"], f["mag"], f["timing"], f["nv"], f["wire"], f["boot"]
    user = h["app_mode"] == APP_USER
    L0, L1 = f["link"]
    out: list[str] = []

    s = h["uptime_ms"] // 1000
    out += ["", f"===== DFC status #{h['seq']} | up {s // 3600:02d}:{(s // 60) % 60:02d}:{s % 60:02d} | "
                f"{pick(MODE_NAME, h['app_mode'], 2)} =====",
            "(keys: m machine, h readable, r mag rate, o offset, s save, ~ reflash, ! updater)"]
    out.append(f"Baud          UART0 {L0['baud']}   UART1 {L1['baud']}   "
               f"{'OK' if h['baud_ok'] else 'OUT OF TOLERANCE'}")
    bt_t = h["boot_type"] & 0x7F
    btype = BOOT_TYPE[bt_t] if h["partition"] != -9 and bt_t < 5 else "?"
    out.append(f"Firmware      slot {slot_name(h['partition'])} ({btype} boot), chip RP2350 A{h['chip_rev']}, "
               f"built {as_text(h['build_id'])}")
    if h["trial"]:
        out += wrap(LABEL, 14, "ON TRIAL, not confirmed: the previous firmware comes back within 17 s "
                               "(the updater did not run). Diag watchdog off.")
    out += reset_lines(c)

    # UART table
    out += ["", f"UART{'UART0':>30}{'UART1':>16}"]
    for label, key in (("RX overflows", "rx_overflow"), ("TX rejects", "tx_reject"), ("Framing errors", "framing"),
                       ("Breaks", "brk"), ("HW overruns", "overrun")) + ((() if user else
                                                                           (("Pattern errors", "pattern_err"),))):
        out.append(row(label, cell(L0[key]["total"], L0[key]["delta"]), cell(L1[key]["total"], L1[key]["delta"])))
    out.append(row("Peak RX / TX bytes", f"{L0['rx_hwm']} / {L0['tx_hwm']}", f"{L1['rx_hwm']} / {L1['tx_hwm']}"))
    out.append(f"  {'TX interrupts':<18}{L0['tx_irq']:>14}{L1['tx_irq']:>16}")

    def kbs(v: int) -> str:
        return f"{v // 1000}.{(v % 1000) // 10:02d}"

    def mb(v: int) -> str:
        return f"{v // 1000000}.{(v % 1000000) // 100000}"

    out.append(row("RX / TX kB/s", f"{kbs(L0['rx_period'])} / {kbs(L0['tx_period'])}",
                   f"{kbs(L1['rx_period'])} / {kbs(L1['tx_period'])}"))
    out.append(row("RX / TX MB total", f"{mb(L0['rx_bytes'])} / {mb(L0['tx_bytes'])}",
                   f"{mb(L1['rx_bytes'])} / {mb(L1['tx_bytes'])}"))
    out.append("")

    # Magnetometer
    out += mag_state_lines(m["fault"], m["cause"], m["fault_id"])
    hz, req = m["rate_hz"], m["rate_req_hz"]
    out.append(f"  Rate        {hz} Hz: one measurement every {1000 // hz if hz else 0} ms, sensor BW {BW[m['bw'] & 3]}")
    if req != hz:
        out += wrap(LABEL, 14, f"{req} Hz requested: " + ("taking effect at the next sample"
                                                          if m["rate_req_supported"] else "not supported, ignored"))
    if nv["seq"] == 0:
        out.append(f"  Saved       nothing (defaults: {MAG_RATE_DEFAULT_HZ} Hz, offset subtracted); "
                   "'s' saves the current settings")
    else:
        saved = nv["rate_hz"] or MAG_RATE_DEFAULT_HZ
        out.append(f"  Saved       {saved} Hz{'' if nv['rate_hz'] else ' (default)'}, offset "
                   f"{'subtracted' if nv['offset_apply'] else 'not subtracted'}"
                   f"{' (default)' if nv['offset_raw'] == 0 else ''}, record {nv['seq']}")
    if nv["last_err"]:
        out += wrap(LABEL, 14, f"last save FAILED: error {nv['last_err']}")
    elif nv["saves"]:
        out += wrap(LABEL, 14, f"{nv['saves']} save(s) since boot, {nv['erases']} erase(s); last took "
                               f"{nv['last_us'] // 1000}.{nv['last_us'] % 1000:03d} ms (main loop stalled)")
    if not user:
        out += items("  Samples     ", [f"valid {cell(m['valid']['total'], m['valid']['delta'])}",
                                         f"invalid {m['invalid']}",
                                         f"gaps {cell(m['gaps']['total'], m['gaps']['delta'])}",
                                         f"stale {m['stale']}"])
    out += items("  Bus         ", [f"I2C errors {cell(**m['i2c_error'])}", f"timeouts {cell(**m['timeout'])}",
                                     f"missed ticks {cell(**m['missed_tick'])}",
                                     f"bus clears {m['bus_clear']['total']}"])
    if m["stuck_max"] > 1:
        out += wrap(LABEL, 14, stuck_text(m["stuck_flags"], m["stuck_ticks"], m["stuck_max"], m["stuck_runs"],
                                          m["stuck_state"], m["stuck_txflr"], m["stuck_status"],
                                          m["stuck_abrt_src"]))
    out += items("  Health      ", [f"no answer {cell(**m['no_ack'])}", f"wrong ID {cell(**m['wrong_id'])}",
                                     f"not ready {cell(**m['not_ready'])}",
                                     f"run-time faults {cell(**m['runtime_fault'])}",
                                     f"recoveries {m['recovered']['total']}"])
    x, y, z = m["field"]
    out.append(f"  Field       x {x:7d}   y {y:7d}   z {z:7d}   (16384 counts/G)")
    if not user:
        if m["noise_n"] < 2:
            out.append("  Noise       - (fewer than 2 valid samples this report)")
        else:
            v = [f"{u // 1000}.{(u % 1000) // 10:02d}" for u in m["noise_ug"]]
            out.append(f"  Noise       x {v[0]}  y {v[1]}  z {v[2]} mG RMS ({m['noise_n']} samples, keep still)")
    ox, oy, oz = m["offset"]
    state = ("not calibrated" if not m["offset_valid"] else "calibrated, subtracted from Field"
             if m["offset_apply"] else "calibrated, NOT subtracted from Field (o)")
    sr = f"SET every {m['sr_interval']}" if m["sr_mode"] == 1 else "single cycle"
    out.append(f"  Offset      x {ox:7d}   y {oy:7d}   z {oz:7d}   {state} ({m['offset_cal']['total']})")
    out.append(f"{LABEL}SET/RESET {sr}   saturated {m['saturated']['total']}")

    # Wiring and start-up
    def line_state(low: int, pull: int) -> str:
        return "LOW" if low else ("pulled up" if pull else "no pull-up")

    out.append(f"  Wiring      SDA {line_state(w['sda_low'], w['sda_pullup'])}, SCL "
               f"{line_state(w['scl_low'], w['scl_pullup'])}, {'SDA-SCL SHORTED' if w['shorted'] else 'no short'} "
               "(boot check)")
    found = []
    for s_i, key in enumerate(("found0", "found1")):
        k = min(w["n_found"][s_i], 4)
        found.append(" ".join(f"0x{a:02X}" for a in w[key][:k]) or "none")
    out += items(LABEL, [f"answers: {found[0]}", f"with SDA/SCL swapped: {found[1]}"])
    out += wrap(LABEL + "-> ", 17, pick(WIRE_VERDICT, w["verdict"]))
    out.append(f"  Start-up    ID 0x{bt['id']:02X}, status 0x{bt['status']:02X} "
               f"(OTP {'loaded' if bt['status'] & OTP_RD_DONE else 'NOT loaded'}), result {pick(CAUSE, bt['cause'])}")
    out.append(f"{LABEL}calibration {'OK' if bt['cal_ok'] else 'failed'} (status 0x{bt['cal_status']:02X})")
    out.append(f"  Meas. time  800 Hz {ms_text(bt['t_fast_us'])}   200 Hz {ms_text(bt['t_200_us'])}   "
               f"100 Hz {ms_text(bt['t_slow_us'])}")
    out.append(f"{LABEL}800 Hz set before a repeated START {ms_text(bt['t_rs_us'])}")
    out.append(f"{LABEL}Status read alone / after data: 0x{bt['direct_status']:02X} / 0x{bt['burst_status']:02X}")
    out += wrap(LABEL + "-> ", 17, pick(BOOT_VERDICT, bt["verdict"]))
    out.append("")

    # Timing
    isr = [t["isr_uart0_ns"], t["isr_uart1_ns"], t["isr_txdma_ns"], t["isr_i2c_ns"], t["isr_tick_ns"]]
    api = [t["api_read_ns"], t["api_write_ns"], t["api_mag_ns"]]
    wi, wa = worst_of(isr), worst_of(api)
    out.append("TIMING (worst case since boot; API time excludes interrupts)")
    out.append(f"  Handlers    {isr[wi]:6d} ns  (limit {ISR_LIMIT_NS})  worst: {ISR_NAME[wi]}")
    out.append(f"  Critical    {t['crit_ns']:6d} ns  (limit {CRIT_LIMIT_NS})")
    out.append(f"  API calls   {api[wa]:6d} ns  (limit {API_LIMIT_NS})  worst: {API_NAME[wa]}")
    if user:
        out += items("  Epoch work  ", [f"last {t['epoch_last_us']} us", f"avg {t['epoch_avg_us']} us",
                                         f"max {t['epoch_max_us']} us (limit 1000)"])
        out += items(LABEL, [f"start latency max {t['epoch_start_max_us']} us",
                             f"overruns {cell(**t['epoch_overrun'])}", f"tick overruns {cell(**t['tick_overrun'])}"])
        out.append("  Sections    last/max/avg us")
        for name, p in zip(PROF_NAME, t["prof"]):
            out.append(f"{LABEL}{name:<16} {p['last_us']} / {p['max_us']} / {p['avg_us']}")
    else:
        out += items("  Main loop   ", [f"{t['loop_max_us']:6d} us  (limit 1000)",
                                         f"tick overruns {cell(**t['tick_overrun'])}"])

    # ATTENTION
    att: list[str] = []
    if not h["baud_ok"]:
        att.append("UART baud rate out of tolerance")
    if c["kind"]:
        att.append(pick(["", "the board reset after a HANG: watchdog (see Last reset)",
                         "the board reset after a HARD FAULT (see Last reset)",
                         "the board reset after a PANIC (see Last reset)"], c["kind"]))
    for k, L in enumerate((L0, L1)):
        for key, name in (("rx_overflow", "RX overflows"), ("tx_reject", "TX rejects"), ("framing", "framing errors"),
                          ("brk", "breaks"), ("overrun", "HW overruns")):
            if L[key]["delta"]:
                att.append(f"UART{k} {name} (+{L[key]['delta']})")
    if not user:
        for k, L in enumerate((L0, L1)):
            if L["pattern_err"]["delta"]:
                att.append(f"UART{k} pattern errors (+{L['pattern_err']['delta']})")
        if m["gaps"]["delta"]:
            att.append(f"magnetometer sample gaps (+{m['gaps']['delta']})")
    att += mag_attention(m["fault"], m["cause"],
                         m["i2c_error"]["delta"] + m["timeout"]["delta"] + m["missed_tick"]["delta"],
                         m["not_ready"]["delta"])
    att += timing_attention(ISR_NAME[wi], isr[wi], t["crit_ns"], list(zip(API_NAME, api)),
                            t["epoch_max_us"] if user else t["loop_max_us"], user,
                            t["tick_overrun"]["delta"], t["epoch_overrun"]["delta"])
    out += attention_lines(att)
    return "\n".join(out)


def mag_attention(fault: int, cause: int, bus_delta: int | None, not_ready_delta: int | None) -> list[str]:
    if fault:
        return [pick(ATTN_CAUSE, cause)]
    att = []
    if bus_delta:
        att.append("magnetometer bus errors, timeouts or missed ticks")
    if not_ready_delta:
        att.append("magnetometer samples read before they finished (not ready)")
    return att


def timing_attention(isr_name: str, isr_ns: int, crit_ns: int, apis: list[tuple[str, int]], loop_us: int,
                     user: bool, tick_d: int | None, epoch_d: int | None) -> list[str]:
    att = []
    if isr_ns > ISR_LIMIT_NS:
        att.append(f"{isr_name} handler {isr_ns} ns, over the {ISR_LIMIT_NS} ns limit")
    if crit_ns > CRIT_LIMIT_NS:
        att.append(f"critical section {crit_ns} ns, over the {CRIT_LIMIT_NS} ns limit")
    for name, ns in apis:
        if ns > API_LIMIT_NS:
            att.append(f"{name} {ns} ns, over the {API_LIMIT_NS} ns API limit")
    if loop_us > 999:
        att.append(f"{'epoch work' if user else 'main loop pass'} {loop_us} us, over 1 ms")
    if tick_d or epoch_d:
        att.append(f"overruns: {tick_d or 0} tick, {epoch_d or 0} epoch")
    return att


def attention_lines(att: list[str]) -> list[str]:
    if not att:
        return ["", "STATUS: all checks OK"]
    out = ["", "ATTENTION:"]
    for a in att:
        out += wrap("  - ", 4, a)
    return out


# -------------------------------------------------------- full: machine

def machine_full(f: dict) -> str:
    h, c, m, t, w, bt = f["hdr"], f["crash"], f["mag"], f["timing"], f["wire"], f["boot"]
    user = h["app_mode"] == APP_USER
    L = f["link"]

    def kv(group: str, pairs: list[tuple[str, str]]) -> str:
        return group + "".join(f" {k}={v}" for k, v in pairs)

    out = [kv("STAT", [("seq", h["seq"]), ("mode", h["app_mode"]), ("t_ms", h["uptime_ms"]), ("baud0", L[0]["baud"]),
                       ("baud1", L[1]["baud"]), ("baud_ok", h["baud_ok"]), ("loop_max_us", t["loop_max_us"]),
                       ("status_max_us", t["status_max_us"]), ("tick_overrun", t["tick_overrun"]["total"]),
                       ("slot", h["partition"]), ("boot_type", h["boot_type"]), ("tbyb", f"0x{h['tbyb']:02X}"),
                       ("chip_rev", h["chip_rev"])])]
    for k in range(2):
        l = L[k]
        pairs = [(n, l[key]["total"]) for n, key in (("rx_overflow", "rx_overflow"), ("tx_reject", "tx_reject"),
                                                     ("framing", "framing"), ("break", "brk"),
                                                     ("overrun", "overrun"))]
        pairs += [("rx_hwm", l["rx_hwm"]), ("tx_hwm", l["tx_hwm"])]
        if not user:
            pairs.append(("pattern_err", l["pattern_err"]["total"]))
        pairs += [("tx_irq", l["tx_irq"]), ("rx_bytes", l["rx_bytes"]), ("tx_bytes", l["tx_bytes"])]
        out.append(kv(f"L{k}", pairs))
    pairs = [("fault", m["fault"]), ("i2c_error", m["i2c_error"]["total"]), ("missed_tick", m["missed_tick"]["total"]),
             ("timeout", m["timeout"]["total"]), ("pid_fault", m["no_ack"]["total"] + m["wrong_id"]["total"]),
             ("no_ack", m["no_ack"]["total"]), ("wrong_id", m["wrong_id"]["total"]), ("cause", m["cause"]),
             ("id", f"0x{m['fault_id']:02X}"), ("bus_clear", m["bus_clear"]["total"])]
    if not user:
        pairs += [("valid", m["valid"]["total"]), ("invalid", m["invalid"]), ("gaps", m["gaps"]["total"]),
                  ("stale", m["stale"])]
    out.append(kv("MAG", pairs))
    pairs = [("sr_mode", m["sr_mode"]), ("sr_interval", m["sr_interval"]), ("recovered", m["recovered"]["total"]),
             ("not_ready", m["not_ready"]["total"]), ("runtime_fault", m["runtime_fault"]["total"]),
             ("x", m["field"][0]), ("y", m["field"][1]), ("z", m["field"][2]), ("rate_hz", m["rate_hz"]),
             ("rate_req_hz", m["rate_req_hz"]), ("bw", m["bw"]), ("stuck_flags", f"0x{m['stuck_flags']:03X}"),
             ("stuck_ticks", m["stuck_ticks"]), ("stuck_max", m["stuck_max"]), ("stuck_runs", m["stuck_runs"]),
             ("stuck_state", m["stuck_state"]), ("stuck_txflr", m["stuck_txflr"]),
             ("stuck_status", f"0x{m['stuck_status']:02X}"), ("abrt_src", f"0x{m['stuck_abrt_src']:05X}")]
    if not user:
        pairs += [("noise_n", m["noise_n"]), ("nx_ug", m["noise_ug"][0]), ("ny_ug", m["noise_ug"][1]),
                  ("nz_ug", m["noise_ug"][2])]
    out.append(kv("MAGS", pairs))
    out.append(kv("CAL", [("offset_valid", m["offset_valid"]), ("offset_cal", m["offset_cal"]["total"]),
                          ("saturated", m["saturated"]["total"]), ("ox", m["offset"][0]), ("oy", m["offset"][1]),
                          ("oz", m["offset"][2]), ("offset_apply", m["offset_apply"])]))
    out.append(kv("WIRE", [("ran", w["ran"]), ("sda_low", w["sda_low"]), ("scl_low", w["scl_low"]),
                           ("sda_pullup", w["sda_pullup"]), ("scl_pullup", w["scl_pullup"]), ("shorted", w["shorted"]),
                           ("found", w["n_found"][0]), ("found_swapped", w["n_found"][1]), ("mag", w["mag_found"]),
                           ("mag_swapped", w["mag_found_swapped"]),
                           ("first", f"0x{w['found0'][0] if w['n_found'][0] else 0:02X}"),
                           ("first_swapped", f"0x{w['found1'][0] if w['n_found'][1] else 0:02X}")]))
    out.append(kv("BOOT", [("ran", bt["ran"]), ("id", f"0x{bt['id']:02X}"), ("status", f"0x{bt['status']:02X}"),
                           ("cause", bt["cause"]), ("cal_ok", bt["cal_ok"]), ("cal_status", f"0x{bt['cal_status']:02X}"),
                           ("t_fast_us", bt["t_fast_us"]), ("t_slow_us", bt["t_slow_us"]), ("t_rs_us", bt["t_rs_us"]),
                           ("t_200_us", bt["t_200_us"]), ("burst_status", f"0x{bt['burst_status']:02X}"),
                           ("direct_status", f"0x{bt['direct_status']:02X}"), ("rst", c["kind"]),
                           ("rst_crumb", c["crumb"]), ("rst_irq", c["irq"]), ("rst_exc", c["exception"]),
                           ("rst_ticks", (c["isr_tick"] - c["loop_tick"]) & 0xFFFFFFFF), ("rst_pc", f"0x{c['pc']:08X}"),
                           ("rst_lr", f"0x{c['lr']:08X}"), ("rst_cfsr", f"0x{c['cfsr']:08X}")]))
    if user:
        out.append(kv("EPOCH", [("last_us", t["epoch_last_us"]), ("max_us", t["epoch_max_us"]),
                                ("avg_us", t["epoch_avg_us"]), ("overrun", t["epoch_overrun"]["total"]),
                                ("start_max_us", t["epoch_start_max_us"]), ("count", t["epoch_count"])]))
        out.append(kv("PROF", [(n, f"{p['last_us']}/{p['max_us']}/{p['avg_us']}")
                               for n, p in zip(PROF_NAME, t["prof"])]))
    out.append(kv("TIM_NS", [("isr_uart0", t["isr_uart0_ns"]), ("isr_uart1", t["isr_uart1_ns"]),
                             ("isr_txdma", t["isr_txdma_ns"]), ("isr_i2c", t["isr_i2c_ns"]),
                             ("isr_tick", t["isr_tick_ns"]), ("crit", t["crit_ns"]), ("api_read", t["api_read_ns"]),
                             ("api_write", t["api_write_ns"]), ("api_mag", t["api_mag_ns"])]))
    return "\n".join(out)


# ---------------------------------------------------- compact: readable

C_BAUD_OK, C_MAG_FAULT, C_SAMPLE_VALID, C_TRIAL, C_NV_ERR, C_RATE_PENDING = 0x01, 0x02, 0x04, 0x08, 0x10, 0x20
C_SLOT = ["A", "B", "- (no partition table, see README)", "unknown"]
C_LINK_KEYS = (("RX overflows", "rx_overflow", "RX overflows"), ("TX rejects", "tx_reject", "TX rejects"),
               ("Framing errors", "framing", "framing errors"), ("Breaks", "brk", "breaks"),
               ("HW overruns", "overrun", "HW overruns"))


def render_compact(c: dict, prev: dict | None) -> str:
    """Readable report from a compact record. prev: the record before it."""

    def d(get) -> int | None:  # change since prev, None without one
        return None if prev is None else (get(c) - get(prev)) & 0xFFFF

    sysb, boot, mag, wire, flags = c["sys"], c["boot"], c["mag"], c["wire"], c["flags"]
    mode, kind, crumb = sysb & 3, (sysb >> 2) & 3, (sysb >> 4) & 7
    user = mode == APP_USER
    L0, L1 = c["link"]
    out: list[str] = []

    s = c["uptime_s"]
    out += ["", f"===== DFC status #..{c['seq']:03d} (compact) | up {s // 3600:02d}:{(s // 60) % 60:02d}:{s % 60:02d} | "
                f"{pick(MODE_NAME, mode, 2)} ====="]
    if prev is not None and (c["seq"] - prev["seq"]) & 0xFF != 1:
        out.append(f"({((c['seq'] - prev['seq']) & 0xFF) - 1} report(s) missing before this one: "
                   "changes (+n) cover them too)")
    out.append(f"Baud          {'OK' if flags & C_BAUD_OK else 'OUT OF TOLERANCE'}")
    bt_t = (boot >> 2) & 7
    slot = boot & 3
    out.append(f"Firmware      slot {C_SLOT[slot]} ({BOOT_TYPE[bt_t] if bt_t < 5 and slot != 3 else '?'} boot)")
    if flags & C_TRIAL:
        out += wrap(LABEL, 14, "ON TRIAL, not confirmed: the previous firmware comes back within 17 s "
                               "(the updater did not run). Diag watchdog off.")
    exc, addr = c["crash_exc"], c["crash_addr"]
    if kind == CRASH_WATCHDOG:
        out.append("Last reset    WATCHDOG - main loop stopped for 2 s")
        out += wrap(LABEL, 14, f"Main loop was {pick(CRUMB, crumb)}." + (
            f" Stuck inside interrupt IRQ {exc - 1} ({irq_name(exc - 1)})." if exc else ""))
    elif kind in (CRASH_FAULT, CRASH_PANIC):
        what = "HARD FAULT" if kind == CRASH_FAULT else "PANIC"
        where = (f"in interrupt IRQ {exc - 16} ({irq_name(exc - 16)})" if exc >= 16 else
                 f"in exception {exc}" if exc else f"in the main loop ({pick(CRUMB, crumb)})")
        out += wrap("Last reset    ", 14, f"{what} {where}")
        out += wrap(LABEL, 14, (f"PC 0x{addr:08X}. Look it up with: arm-none-eabi-addr2line -f -e firmware.elf "
                                f"0x{addr:08X}") if kind == CRASH_FAULT else
                    f"Message format string at 0x{addr:08X} (look it up in the ELF)")
    else:
        out.append("Last reset    normal (power-on, reset button or reflash)")

    out += ["", f"UART{'UART0':>30}{'UART1':>16}"]
    keys = C_LINK_KEYS + (() if user else (("Pattern errors", "pattern_err", "pattern errors"),))
    for label, key, _ in keys:
        out.append(row(label, cell(L0[key], d(lambda r, k=key: r["link"][0][k])),
                       cell(L1[key], d(lambda r, k=key: r["link"][1][k]))))
    out.append(row("Peak RX / TX bytes", f"{L0['rx_hwm']} / {L0['tx_hwm']}", f"{L1['rx_hwm']} / {L1['tx_hwm']}"))

    def kbs(v: int) -> str:  # units of 10 bytes
        return f"{v // 100}.{v % 100:02d}"

    out.append(row("RX / TX kB/s", f"{kbs(L0['rx_rate'])} / {kbs(L0['tx_rate'])}",
                   f"{kbs(L1['rx_rate'])} / {kbs(L1['tx_rate'])}"))
    out.append("")

    cause, rate_i = mag & 7, (mag >> 3) & 7
    out += mag_state_lines(flags & C_MAG_FAULT, cause, c["mag_fault_id"])
    hz = RATES_HZ[rate_i] if rate_i < len(RATES_HZ) else None
    out.append(f"  Rate        {hz if hz else 'other'} Hz" + (f": one measurement every {1000 // hz} ms" if hz else "")
               + ("   (change requested, taking effect)" if flags & C_RATE_PENDING else ""))
    if flags & C_NV_ERR:
        out.append("  Saved       last save FAILED")
    if not user:
        out += items("  Samples     ", [f"gaps {cell(c['gaps'], d(lambda r: r['gaps']))}"])
    out += items("  Bus         ", [f"I2C errors {cell(c['i2c_error'], d(lambda r: r['i2c_error']))}",
                                     f"timeouts {cell(c['timeout'], d(lambda r: r['timeout']))}",
                                     f"missed ticks {cell(c['missed_tick'], d(lambda r: r['missed_tick']))}"])
    if c["stuck_ticks"]:
        why = ", ".join(w for i, w in enumerate(STUCK_WHY) if c["stuck_flags"] & (1 << i)) or "nothing"
        out += wrap(LABEL, 14, f"STUCK NOW: waited {c['stuck_ticks']} ms on {why}")
    out += items("  Health      ", [f"no answer / wrong ID {cell(c['probe_fail'], d(lambda r: r['probe_fail']))}",
                                     f"not ready {cell(c['not_ready'], d(lambda r: r['not_ready']))}",
                                     f"run-time faults {cell(c['runtime_fault'], d(lambda r: r['runtime_fault']))}",
                                     f"recoveries {c['recovered']}"])
    if flags & C_SAMPLE_VALID:
        x, y, z = c["field"]
        out.append(f"  Field       x {x:7d}   y {y:7d}   z {z:7d}   (4096 counts/G)")
    else:
        out.append("  Field       - (no valid sample)")
    out.append("  Offset      " + ("not calibrated" if not mag & 0x40 else "calibrated, subtracted from Field"
                                   if mag & 0x80 else "calibrated, NOT subtracted from Field (o)"))

    def ls(low: int, pull: int) -> str:
        return "LOW" if wire & low else ("pulled up" if wire & pull else "no pull-up")

    if wire & 0x01:
        found = ("0x30 answers as wired" if wire & 0x40 else
                 "0x30 answers only with SDA/SCL swapped" if wire & 0x80 else "0x30 does not answer")
        out.append(f"  Wiring      SDA {ls(0x02, 0x08)}, SCL {ls(0x04, 0x10)}, "
                   f"{'SDA-SCL SHORTED' if wire & 0x20 else 'no short'}; {found}")
    else:
        out.append("  Wiring      not run")
    out.append("")

    wi, wa = c["worst"] & 7, (c["worst"] >> 3) & 3
    out.append("TIMING (worst case since boot; API time excludes interrupts)")
    out.append(f"  Handlers    {c['isr_worst_ns']:6d} ns  (limit {ISR_LIMIT_NS})  worst: {pick(ISR_NAME, wi)}")
    out.append(f"  Critical    {c['crit_ns']:6d} ns  (limit {CRIT_LIMIT_NS})")
    out.append(f"  API calls   {c['api_worst_ns']:6d} ns  (limit {API_LIMIT_NS})  worst: {pick(API_NAME, wa)}")
    out += items("  Epoch work  " if user else "  Main loop   ",
                 [f"max {c['loop_max_us']} us (limit 1000)",
                  f"overruns {cell(c['epoch_overrun'], d(lambda r: r['epoch_overrun']))}",
                  f"tick overruns {cell(c['tick_overrun'], d(lambda r: r['tick_overrun']))}"])

    att: list[str] = []
    if not flags & C_BAUD_OK:
        att.append("UART baud rate out of tolerance")
    if kind:
        att.append(pick(["", "the board reset after a HANG: watchdog (see Last reset)",
                         "the board reset after a HARD FAULT (see Last reset)",
                         "the board reset after a PANIC (see Last reset)"], kind))
    for k in range(2):
        for _, key, name in keys:
            dv = d(lambda r, kk=k, ky=key: r["link"][kk][ky])
            if dv:
                att.append(f"UART{k} {name} (+{dv})")
    if not user and d(lambda r: r["gaps"]):
        att.append(f"magnetometer sample gaps (+{d(lambda r: r['gaps'])})")
    bus = d(lambda r: r["i2c_error"] + r["timeout"] + r["missed_tick"])
    att += mag_attention(flags & C_MAG_FAULT, cause, bus, d(lambda r: r["not_ready"]))
    att += timing_attention(pick(ISR_NAME, wi), c["isr_worst_ns"], c["crit_ns"],
                            [(pick(API_NAME, wa), c["api_worst_ns"])], c["loop_max_us"], user,
                            d(lambda r: r["tick_overrun"]), d(lambda r: r["epoch_overrun"]))
    if prev is None:
        att.append("(first record: counter changes need the next one)")
    out += attention_lines(att)
    return "\n".join(out)


# -------------------------------------------------------------- demo data

def demo_full(seq: int) -> dict:
    """A made-up user-application report: one UART error, the rest healthy."""
    ctr = lambda t, dl=0: {"total": t, "delta": dl}  # noqa: E731
    link = {"rx_overflow": ctr(0), "tx_reject": ctr(0), "framing": ctr(seq, 1), "brk": ctr(0), "overrun": ctr(0),
            "baud": 921659, "rx_hwm": 412, "tx_hwm": 380, "tx_irq": 1200 * seq, "rx_bytes": 92000 * seq,
            "tx_bytes": 91000 * seq, "rx_period": 92000, "tx_period": 91000}
    return {
        "hdr": {"version": 1, "app_mode": APP_USER, "size": FULL_SIZE, "seq": seq, "uptime_ms": 1000 * seq + 37,
                "build_id": b"2026-12-03 10:12", "partition": 0, "boot_type": 0, "tbyb": 0, "chip_rev": 2,
                "baud_ok": 1},
        "crash": {"kind": CRASH_FAULT, "crumb": 1, "exception": 0, "pc": 0x20001A3C, "lr": 0x20001A11,
                  "cfsr": 1 << 25},
        "link": [link, dict(link, framing=ctr(0))],
        "mag": {"i2c_error": ctr(0), "missed_tick": ctr(0), "timeout": ctr(0), "no_ack": ctr(0), "wrong_id": ctr(0),
                "bus_clear": ctr(1), "recovered": ctr(0), "not_ready": ctr(0), "offset_cal": ctr(1),
                "saturated": ctr(0), "runtime_fault": ctr(0), "field": [3120, -1544, 7781], "offset": [212, -95, 40],
                "rate_hz": 1000, "rate_req_hz": 1000, "sr_mode": 0, "sr_interval": 100, "valid": ctr(0),
                "gaps": ctr(0), "bw": 3, "sample_valid": 1, "offset_valid": 1, "offset_apply": 1,
                "rate_req_supported": 1},
        "nv": {"seq": 3, "rate_hz": 1000, "offset_apply": 1, "offset_raw": 1},
        "wire": {"ran": 1, "sda_pullup": 1, "scl_pullup": 1, "mag_found": 1, "n_found": [1, 0],
                 "found0": [0x30, 0, 0, 0], "found1": [0, 0, 0, 0], "verdict": 6},
        "boot": {"t_fast_us": 1460, "t_slow_us": 8120, "t_rs_us": 1470, "t_200_us": 4310, "ran": 1, "id": 0x30,
                 "status": 0x10, "cause": 0, "cal_ok": 1, "cal_status": 0x11, "burst_status": 0x10,
                 "direct_status": 0x11, "verdict": 4},
        "timing": {"isr_uart0_ns": 610, "isr_uart1_ns": 600, "isr_txdma_ns": 1350, "isr_i2c_ns": 2210,
                   "isr_tick_ns": 3020, "crit_ns": 840, "api_read_ns": 1210, "api_write_ns": 1630, "api_mag_ns": 720,
                   "loop_max_us": 0, "status_max_us": 95, "tick_overrun": ctr(0), "epoch_overrun": ctr(0),
                   "epoch_last_us": 41, "epoch_max_us": 212, "epoch_avg_us": 38, "epoch_start_max_us": 9,
                   "epoch_count": 1000 * seq,
                   "prof": [{"last_us": 6, "max_us": 31, "avg_us": 5}, {"last_us": 15, "max_us": 88, "avg_us": 14},
                            {"last_us": 14, "max_us": 85, "avg_us": 14}]},
    }


def demo_compact(seq: int) -> dict:
    """The compact form of demo_full(seq), written out by hand."""
    link = {"framing": seq, "rx_hwm": 412, "tx_hwm": 380, "rx_rate": 9200, "tx_rate": 9100}
    return {"version": 1, "seq": seq & 0xFF, "uptime_s": seq, "flags": C_BAUD_OK | C_SAMPLE_VALID,
            "sys": APP_USER | (CRASH_FAULT << 2) | (1 << 4), "boot": 0, "wire": 0x01 | 0x08 | 0x10 | 0x40,
            "crash_exc": 0, "crash_addr": 0x20001A3C, "mag": 0 | (0 << 3) | 0x40 | 0x80, "field": [780, -386, 1945],
            "link": [link, dict(link, framing=0)], "worst": 4 | (1 << 3), "isr_worst_ns": 3020, "crit_ns": 840,
            "api_worst_ns": 1630, "loop_max_us": 212}


# ------------------------------------------------------------------- main

def split(data: bytes, kind: str) -> list[bytes]:
    n = FULL_SIZE if kind == "full" else COMPACT_SIZE
    if len(data) % n:
        print(f"warning: {len(data)} bytes is not a whole number of {n}-byte {kind} records; "
              f"the last {len(data) % n} bytes are ignored", file=sys.stderr)
    return [data[i:i + n] for i in range(0, len(data) - n + 1, n)]


def guess_kind(data: bytes) -> str:
    full_ok = len(data) % FULL_SIZE == 0 and len(data) >= FULL_SIZE and \
        struct.unpack_from("<H", data, 2)[0] == FULL_SIZE
    if full_ok:
        return "full"
    if len(data) % COMPACT_SIZE == 0 and len(data) >= COMPACT_SIZE:
        return "compact"
    raise SystemExit(f"cannot tell the record type from {len(data)} bytes: use --type full or --type compact")


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("file", nargs="?", help="binary file of records back to back ('-' or nothing: stdin)")
    ap.add_argument("--type", choices=("full", "compact"), help="record type (default: from the length)")
    ap.add_argument("--hex", help="records as hex text instead of a file (spaces allowed)")
    ap.add_argument("--machine", action="store_true", help="full records: print the 'm' machine lines instead")
    ap.add_argument("--demo", action="store_true", help="decode made-up records (encoded here) and print them")
    args = ap.parse_args()
    check_header()

    if args.demo:
        fulls = b"".join(encode(FULL, demo_full(s)) for s in (41, 42))
        compacts = b"".join(encode(COMPACT, demo_compact(s)) for s in (41, 42))
        print(f"--- full record ({FULL_SIZE} bytes), readable ---")
        print(render_full(decode(FULL, fulls[FULL_SIZE:])))
        print("\n--- the same full record, machine lines ---")
        print(machine_full(decode(FULL, fulls[FULL_SIZE:])))
        print(f"\n--- compact records ({COMPACT_SIZE} bytes): #41, then #42 with changes from #41 ---")
        prev = None
        for rec in split(compacts, "compact"):
            cur = decode(COMPACT, rec)
            print(render_compact(cur, prev))
            prev = cur
        return 0

    if args.hex is not None:
        data = bytes.fromhex(args.hex.replace(" ", "").replace("\n", ""))
    elif args.file in (None, "-"):
        if sys.stdin.isatty():
            ap.error("give a file of records, --hex, or --demo")
        data = sys.stdin.buffer.read()
    else:
        with open(args.file, "rb") as f:
            data = f.read()
    if not data:
        ap.error("no record data")
    kind = args.type or guess_kind(data)
    prev = None
    for rec in split(data, kind):
        if kind == "full":
            r = decode(FULL, rec)
            if r["hdr"]["version"] != 1 or r["hdr"]["size"] != FULL_SIZE:
                print(f"warning: full record version {r['hdr']['version']}, size {r['hdr']['size']}: "
                      "this tool knows version 1", file=sys.stderr)
            print(machine_full(r) if args.machine else render_full(r))
        else:
            r = decode(COMPACT, rec)
            if r["version"] != 1:
                print(f"warning: compact record version {r['version']}: this tool knows version 1", file=sys.stderr)
            print(render_compact(r, prev))
            prev = r
        print()
    return 0


if __name__ == "__main__":
    sys.exit(main())
