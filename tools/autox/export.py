#!/usr/bin/env python3
"""Copy AutoX runs off a connected badge and convert them to CSV.

Usage (from the repository root, badge connected over USB):
    python3 tools/autox/export.py               # writes ./autox-runs/run-0001.csv ...
    python3 tools/autox/export.py --out runs     # choose the output folder
    python3 tools/autox/export.py --delete       # remove runs from the badge after copying
    python3 tools/autox/export.py --convert FILE.axr   # convert a file already copied

Needs mpremote (python3 -m pip install mpremote).
"""

import argparse
import ast
import csv
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "..", "badge", "apps", "autox"))

import runlog  # noqa: E402
import vehicle  # noqa: E402

BADGE_VID_PID = "2e8a:1101"


def find_mpremote():
    exe = shutil.which("mpremote")
    if exe:
        return [exe]
    try:
        import mpremote  # noqa: F401
        return [sys.executable, "-m", "mpremote"]
    except ImportError:
        sys.exit("mpremote not found. Install it with: python3 -m pip install mpremote")


def find_port(mp):
    out = subprocess.run(mp + ["connect", "list"], capture_output=True, text=True, check=True).stdout
    ports = [line.split()[0] for line in out.splitlines() if BADGE_VID_PID in line]
    if not ports:
        sys.exit("No badge found. Connect it over USB and close other serial tools.")
    return ports[0]


PORT_PATTERN = re.compile(r"^(/dev/[A-Za-z0-9._-]+|COM[0-9]+)$")
RUN_NAME_PATTERN = re.compile(r"^%s[0-9]{4,}%s$" % (re.escape(runlog.PREFIX), re.escape(runlog.KEPT)))


def safe_port(port):
    """Only accept real serial device names, never something mpremote could read as an option."""
    if not PORT_PATTERN.match(port):
        sys.exit("Invalid serial port: %r" % port)
    return port


def safe_run_names(names):
    """Keep only file names the app itself writes (run-0001.axr); they come from the badge."""
    return sorted(n for n in names if isinstance(n, str) and RUN_NAME_PATTERN.match(n))


def safe_out_dir(path):
    """Resolve the output folder and keep it inside the current directory."""
    base = os.path.realpath(os.getcwd())
    out = os.path.realpath(os.path.join(base, path))
    if os.path.commonpath([base, out]) != base:
        sys.exit("Output folder must be inside the current directory: %s" % path)
    return out


def safe_input_file(path):
    """Resolve a local run file to convert; it must be an existing .axr file."""
    resolved = os.path.realpath(path)
    if not resolved.endswith(runlog.KEPT) or not os.path.isfile(resolved):
        sys.exit("Not an .axr run file: %s" % path)
    return resolved


def remote(mp, port, *args):
    return subprocess.run(mp + ["connect", safe_port(port)] + list(args), capture_output=True, text=True)


def gyro_bias(rows):
    """Estimate the gyro offset from the first second (the car is at the line)."""
    first = [r[4:7] for r in rows if r[0] <= 1000 and r[4] is not None]
    if not first:
        return None
    return tuple(sum(g[i] for g in first) / len(first) for i in range(3))


def check_direction(cal, rows):
    """For runs with gyro data: "ok", "flipped" or None (not enough cornering)."""
    if cal.gyro_bias is None:
        return None
    check = vehicle.DirectionCheck()
    smooth = vehicle.Smoother()
    prev = 0
    for r in rows:
        lat, _ = smooth.add(cal.car_g(vehicle.to_g(r[1:4])), r[0] - prev)
        if check.add(lat, cal.yaw_dps(r[4:7]), r[0] - prev) == "flipped":
            return "flipped"
        prev = r[0]
    return check.verdict


def convert(data, path_out, flip=False):
    """Write a CSV. Returns (samples, note). Runs with gyro data are checked
    and corrected if forward was learned backwards; `flip` forces a reversal."""
    up, fwd, _start, rows = runlog.decode(data)
    cal = vehicle.Calibration.from_list(list(up) + list(fwd))
    has_gyro = bool(rows) and rows[0][4] is not None
    if has_gyro:
        cal.gyro_bias = gyro_bias(rows)
    note = ""
    if flip:
        cal = cal.flipped()
        note = "forward reversed (--flip)"
    elif has_gyro and check_direction(cal, rows) == "flipped":
        cal = cal.flipped()
        note = "forward was backwards; corrected using the gyro"
    with open(path_out, "w", newline="") as f:
        writer = csv.writer(f)
        writer.writerow(["t_s", "lat_g", "long_g", "yaw_dps", "ax_g", "ay_g", "az_g"])
        for r in rows:
            a = vehicle.to_g(r[1:4])
            lat, lon = cal.car_g(a)
            yaw = cal.yaw_dps(r[4:7]) if has_gyro else None
            writer.writerow(["%.3f" % (r[0] / 1000), "%.4f" % lat, "%.4f" % lon,
                             "" if yaw is None else "%.2f" % yaw,
                             "%.4f" % a[0], "%.4f" % a[1], "%.4f" % a[2]])
    return len(rows), note


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--out", default="autox-runs", help="output folder (default: autox-runs)")
    parser.add_argument("--delete", action="store_true", help="delete runs from the badge after copying")
    parser.add_argument("--port", help="serial port (default: auto-detect)")
    parser.add_argument("--convert", metavar="FILE", help="convert a local .axr file instead of using the badge")
    parser.add_argument("--flip", action="store_true",
                        help="reverse forward (swaps braking/accel and left/right) for older runs recorded backwards")
    args = parser.parse_args()

    if args.convert:
        source = safe_input_file(args.convert)
        out = source[:-len(runlog.KEPT)] + ".csv"
        with open(source, "rb") as f:
            n, note = convert(f.read(), out, args.flip)
        print("%s: %d samples -> %s%s" % (source, n, out, " (%s)" % note if note else ""))
        return

    out_dir = safe_out_dir(args.out)
    mp = find_mpremote()
    port = safe_port(args.port) if args.port else find_port(mp)
    listing = remote(mp, port, "exec", "import os\ntry:\n print(os.listdir('%s'))\nexcept OSError:\n print([])" % runlog.RUN_DIR)
    if listing.returncode:
        sys.exit(listing.stderr.strip() or "could not read the badge")
    names = safe_run_names(ast.literal_eval(listing.stdout.strip().splitlines()[-1]))
    if not names:
        print("No saved runs on the badge.")
        return

    os.makedirs(out_dir, exist_ok=True)
    summaries = {}
    index = remote(mp, port, "fs", "cat", ":" + runlog.INDEX)
    if index.returncode == 0:
        try:
            summaries = json.loads(index.stdout)
        except ValueError:
            pass

    copied = []
    with tempfile.TemporaryDirectory() as tmp:
        for name in names:
            local = os.path.join(tmp, name)
            result = remote(mp, port, "fs", "cp", ":%s/%s" % (runlog.RUN_DIR, name), local)
            if result.returncode:
                print("  skipped %s: %s" % (name, result.stderr.strip()))
                continue
            with open(local, "rb") as f:
                data = f.read()
            shutil.copy(local, os.path.join(out_dir, name))
            csv_path = os.path.join(out_dir, name[:-len(runlog.KEPT)] + ".csv")
            n, note = convert(data, csv_path, args.flip)
            info = summaries.get(str(runlog.run_number(name)), {})
            peak = " max %.2f g" % info["t"] if "t" in info else ""
            print("  %s: %d samples%s -> %s%s" % (name, n, peak, csv_path, " (%s)" % note if note else ""))
            copied.append(name)

    if args.delete and copied:
        for name in copied:
            remote(mp, port, "fs", "rm", ":%s/%s" % (runlog.RUN_DIR, name))
        left = [n for n in names if n not in copied]
        if not left:
            remote(mp, port, "fs", "rm", ":" + runlog.INDEX)
        print("Deleted %d run(s) from the badge." % len(copied))
    print("Done: %d run(s) in %s" % (len(copied), out_dir))


if __name__ == "__main__":
    main()
