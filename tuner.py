#!/usr/bin/env python3
"""IC-7300 Band Tuner: reviewed schedule and read-only preflight."""

import argparse
from dataclasses import dataclass
import datetime as dt
import json
from pathlib import Path
import sys

from radio_io import RadioError, ReadOnlyCIV, SerialPort, unbcd

EDGES = (
    ("160 m", 1800000, 2000000), ("80 m", 3500000, 4000000),
    ("40 m", 7000000, 7300000), ("30 m", 10100000, 10150000),
    ("20 m", 14000000, 14350000), ("17 m", 18068000, 18168000),
    ("15 m", 21000000, 21450000), ("12 m", 24890000, 24990000),
    ("10 m", 28000000, 29700000), ("6 m", 50000000, 54000000))
CHANNELS = (5332000, 5348000, 5358500, 5373000, 5405000)


@dataclass(frozen=True)
class Point:
    band: str
    carrier_hz: int
    requested_watts: int = 10


def schedule():
    points = []
    for band, low, high in EDGES:
        if band == "40 m":
            points.extend(Point("60 m", f) for f in CHANNELS)
        first, span = low + 10000, high - low - 20000
        points.extend(Point(band, first + (span * i + 3) // 7) for i in range(8))
    if len(points) != 85 or len({p.carrier_hz for p in points}) != 85:
        raise RadioError("Reviewed schedule is inconsistent")
    return points


def plan_markdown():
    lines = ["# IC-7300 Band Tuner — proposed schedule", "",
             "Not executed. Each point requests the 10 W setting; actual output may vary.", "",
             "| Point | Band | Carrier, MHz | Requested setting |",
             "|---:|---|---:|---:|"]
    for number, point in enumerate(schedule(), 1):
        lines.append(f"| {number} | {point.band} | {point.carrier_hz / 1000000:.6f} | 10 W |")
    return "\n".join(lines) + "\n"


def scalar(data, name):
    if len(data) != 2:
        raise RadioError(f"Invalid {name} response length")
    value = unbcd(data[0]) * 100 + unbcd(data[1])
    if value > 255:
        raise RadioError(f"Invalid {name} meter/control value")
    return value


def frequency(data):
    if len(data) != 5:
        raise RadioError("Invalid frequency response length")
    return sum(unbcd(value) * (100 ** index) for index, value in enumerate(data))


def preflight(client):
    client.identify()
    tx = client.read(bytes.fromhex("1c 00"))
    if tx not in (b"\x00", b"\x01"):
        raise RadioError("Unknown transmit state")
    if tx != b"\x00":
        raise RadioError("Radio is already transmitting; read-only preflight stopped")
    mode = client.read(bytes.fromhex("04"))
    if not 1 <= len(mode) <= 2:
        raise RadioError("Invalid mode response")
    controls = {}
    for name, command in (
        ("internal_tuner", "1c 01"), ("split", "0f"),
        ("data_mode", "1a 06"), ("usb_send", "1a 05 00 78"),
        ("usb_cw_keying", "1a 05 00 79"), ("usb_rtty_keying", "1a 05 00 80"),
        ("break_in", "16 47"), ("rit", "21 01"), ("xit", "21 02"),
        ("usb_inhibit_timer", "1a 05 01 97")):
        controls[name] = client.read(bytes.fromhex(command)).hex(" ")
    rf = scalar(client.read(bytes.fromhex("14 0a")), "RF power setting")
    po = scalar(client.read(bytes.fromhex("15 11")), "PO meter")
    swr = scalar(client.read(bytes.fromhex("15 12")), "SWR meter")
    return {
        "checked_at_local": dt.datetime.now().astimezone().isoformat(timespec="seconds"),
        "model": "IC-7300", "transmitting": False,
        "frequency_hz": frequency(client.read(b"\x03")),
        "mode_bytes": mode.hex(" "), "controls_raw": controls,
        "rf_power_control_raw": rf,
        "rf_power_control_percent_approx": round(rf * 100 / 255, 2),
        "po_meter_raw_receive": po, "swr_meter_raw_receive": swr,
        "valid_transmit_swr": None,
        "note": "Receive-state meter values are not tuning results. No radio settings changed."
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("plan", "preflight"), nargs="?", default="plan")
    parser.add_argument("--port", help="Actual macOS /dev/cu. USB serial port")
    parser.add_argument("--baud", type=int, choices=(9600,19200,38400,115200), default=19200)
    parser.add_argument("--version", action="version", version=Path(__file__).with_name("VERSION").read_text().strip())
    args = parser.parse_args()
    try:
        if args.action == "plan":
            print(plan_markdown(), end="")
        else:
            if not args.port:
                parser.error("preflight requires --port")
            with SerialPort(args.port, args.baud) as port:
                result = preflight(ReadOnlyCIV(port))
            print(json.dumps(result, indent=2))
        return 0
    except (RadioError, OSError, ValueError) as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
