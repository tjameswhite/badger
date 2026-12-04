"""Tests for the autox app's calibration maths and run log format.

Run with: python3 tools/autox/test_autox.py
"""

import math
import os
import struct
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "..", "badge", "apps", "autox"))

import runlog  # noqa: E402
import vehicle  # noqa: E402


def rotate(v, axis, degrees):
    """Rotate vector v around a unit axis (Rodrigues)."""
    t = math.radians(degrees)
    c, s = math.cos(t), math.sin(t)
    k = axis
    kv = vehicle.cross(k, v)
    kd = vehicle.dot(k, v)
    return tuple(v[i] * c + kv[i] * s + k[i] * kd * (1 - c) for i in range(3))


def mounted(up, fwd):
    """Return a function that turns car-frame accel (fwd, left, up in g) into
    what a badge mounted with the given up/fwd axes would read."""
    left = vehicle.cross(up, fwd)

    def read(forward_g, left_g):
        # accelerometer reads specific force: kinematic accel + 1 g up
        return tuple(fwd[i] * forward_g + left[i] * left_g + up[i] for i in range(3))

    return read


def calibrate(read, still_frames=200, dt=11):
    level = vehicle.LevelStep()
    for _ in range(still_frames):
        if level.add(read(0, 0), dt):
            break
    assert level.result is not None, "level step did not finish"
    step = vehicle.ForwardStep(level.result)
    for _ in range(200):
        if step.add(read(0.25, 0), dt):
            break
    assert step.result is not None, "forward step did not finish"
    return step.result


MOUNTS = {
    "flat, screen up": ((0, 0, -1), (1, 0, 0)),
    "upright on dash": ((0, -1, 0), (0, 0, 1)),
    "tilted 30 deg, yawed 45 deg": (
        rotate(rotate((0, 0, 1), (1, 0, 0), 30), (0, 0, 1), 45),
        rotate(rotate((0, 1, 0), (1, 0, 0), 30), (0, 0, 1), 45),
    ),
}


class CalibrationTests(unittest.TestCase):
    def test_mounts(self):
        for name, (up, fwd) in MOUNTS.items():
            with self.subTest(name):
                read = mounted(up, fwd)
                cal = calibrate(read)
                for forward_g, left_g in ((0.8, 0), (-1.1, 0), (0, 1.2), (0, -0.9), (0.4, -0.6)):
                    lat, lon = cal.car_g(read(forward_g, left_g))
                    self.assertAlmostEqual(lon, forward_g, places=4)
                    self.assertAlmostEqual(lat, left_g, places=4)

    def test_level_rejects_shaking(self):
        level = vehicle.LevelStep()
        level.add((0, 0, 1), 11)
        level.add((0.2, 0, 1), 11)
        self.assertTrue(level.too_shaky)
        self.assertIsNone(level.result)

    def test_forward_ignores_small_motion(self):
        step = vehicle.ForwardStep((0, 0, 1))
        for _ in range(200):
            self.assertFalse(step.add((0.05, 0, 1), 11))

    def test_round_trip_list(self):
        cal = calibrate(mounted(*MOUNTS["upright on dash"]))
        again = vehicle.Calibration.from_list(cal.to_list())
        self.assertEqual(again.car_g((0.3, 0.2, 0.9)), cal.car_g((0.3, 0.2, 0.9)))
        self.assertIsNone(vehicle.Calibration.from_list([]))

    def test_peaks(self):
        peaks = vehicle.Peaks()
        for lat, lon in ((0.5, 0), (-0.7, 0), (0, 0.3), (0, -1.0)):
            peaks.add(lat, lon)
        self.assertEqual((peaks.left, peaks.right, peaks.accel, peaks.brake), (0.5, 0.7, 0.3, 1.0))

    def test_smoother_frame_rate_independent(self):
        a, b = vehicle.Smoother(), vehicle.Smoother()
        a.add((0, 0), 10)
        b.add((0, 0), 10)
        for _ in range(10):
            a.add((1, 1), 10)
        for _ in range(5):
            b.add((1, 1), 20)
        self.assertAlmostEqual(a.value[0], b.value[0], places=6)


class RelevelTests(unittest.TestCase):
    def tipped(self, up, fwd, axis, degrees):
        return rotate(up, axis, degrees), rotate(fwd, axis, degrees)

    def test_relevel_recovers_after_tip(self):
        up, fwd = MOUNTS["upright on dash"]
        cal = calibrate(mounted(up, fwd))
        left = vehicle.cross(up, fwd)
        for name, axis in (("pitch", left), ("roll", fwd)):
            with self.subTest(name):
                up2, fwd2 = self.tipped(up, fwd, axis, 25)
                read = mounted(up2, fwd2)
                # stale calibration leaks gravity into the readings
                self.assertGreater(max(abs(x) for x in cal.car_g(read(0, 0))), 0.3)
                fixed = vehicle.relevel(cal, vehicle.normalize(read(0, 0)))
                for forward_g, left_g in ((0.6, 0), (-0.9, 0), (0, 0.8), (0.3, -0.5)):
                    lat, lon = fixed.car_g(read(forward_g, left_g))
                    self.assertAlmostEqual(lon, forward_g, places=3)
                    self.assertAlmostEqual(lat, left_g, places=3)

    def test_calibration_list_with_gyro_bias(self):
        cal = vehicle.Calibration((0, 0, 1), (1, 0, 0), (185.0, -646.0, -248.0))
        again = vehicle.Calibration.from_list(cal.to_list())
        self.assertEqual(again.gyro_bias, (185.0, -646.0, -248.0))
        self.assertEqual(len(cal.axes()), 6)
        self.assertIsNone(vehicle.Calibration.from_list([0, 0, 1, 1, 0, 0]).gyro_bias)


class StillTrackerTests(unittest.TestCase):
    BIAS = (185.0, -646.0, -248.0)  # measured on the badge at rest

    def feed(self, tracker, accel, gyro, seconds=1.5, dt=23):
        t = 0
        i = 0
        while t < seconds * 1000:
            tracker.add(accel(i), gyro(i), dt)
            t += dt
            i += 1

    def idle_vibration(self, i):
        wobble = 0.03 * math.sin(i * 1.7)
        return (wobble, 0.0, 1.0 - wobble)

    def test_still_with_idle_vibration(self):
        tr = vehicle.StillTracker()
        self.feed(tr, self.idle_vibration, lambda i: self.BIAS)
        up = tr.still_up(self.BIAS)
        self.assertIsNotNone(up)
        self.assertLess(vehicle.angle_deg(up, (0, 0, 1)), 2)

    def test_steady_cornering_is_not_still(self):
        # 0.2 g lateral looks almost like gravity, but the car is turning at 30 dps
        yaw = vehicle.GYRO_COUNTS_PER_DPS * 30
        tr = vehicle.StillTracker()
        lean = vehicle.normalize((0.2, 0, 1.0))
        self.feed(tr, lambda i: lean, lambda i: (self.BIAS[0], self.BIAS[1], self.BIAS[2] + yaw))
        self.assertIsNone(tr.still_up(self.BIAS))

    def test_accelerating_is_not_still(self):
        tr = vehicle.StillTracker()
        self.feed(tr, lambda i: (0.3, 0, 1.0), lambda i: self.BIAS)
        self.assertIsNone(tr.still_up(self.BIAS))

    def test_bumps_are_not_still(self):
        tr = vehicle.StillTracker()
        self.feed(tr, lambda i: (0, 0, 1.0 + (0.3 if i % 7 == 0 else 0)), lambda i: self.BIAS)
        self.assertIsNone(tr.still_up(self.BIAS))

    def test_unknown_bias_uses_gyro_steadiness(self):
        tr = vehicle.StillTracker()
        self.feed(tr, self.idle_vibration, lambda i: self.BIAS)
        self.assertIsNotNone(tr.still_up(None))
        tr = vehicle.StillTracker()
        swing = vehicle.GYRO_COUNTS_PER_DPS * 20
        self.feed(tr, self.idle_vibration, lambda i: (self.BIAS[0] + swing * math.sin(i / 10), self.BIAS[1], self.BIAS[2]))
        self.assertIsNone(tr.still_up(None))

    def test_needs_a_full_second(self):
        tr = vehicle.StillTracker()
        self.feed(tr, self.idle_vibration, lambda i: self.BIAS, seconds=0.6)
        self.assertIsNone(tr.still_up(self.BIAS))


class LogFormatTests(unittest.TestCase):
    def header(self, cal=(0, 0, 1, 1, 0, 0), version=runlog.VERSION):
        return struct.pack(runlog.HEADER, runlog.MAGIC, version, *(list(cal) + [1234]))

    def test_decode_v2_with_gyro(self):
        data = self.header()
        for s in [(11, 100, -200, 16384, 185, -646, -248), (12, -32768, 32767, 0, 1, 2, 3)]:
            data += struct.pack(runlog.RECORD, *s)
        up, fwd, start, rows = runlog.decode(data)
        self.assertEqual((tuple(up), tuple(fwd), start), ((0, 0, 1), (1, 0, 0), 1234))
        self.assertEqual(rows, [(11, 100, -200, 16384, 185, -646, -248), (23, -32768, 32767, 0, 1, 2, 3)])
        self.assertEqual(runlog.RECORD_SIZE, 14)

    def test_decode_v1_still_works(self):
        data = self.header(version=1)
        for s in [(11, 100, -200, 16384), (12, -32768, 32767, 0)]:
            data += struct.pack(runlog.RECORD_V1, *s)
        _, _, _, rows = runlog.decode(data)
        self.assertEqual(rows, [(11, 100, -200, 16384, None, None, None), (23, -32768, 32767, 0, None, None, None)])

    def test_decode_rejects_other_files(self):
        with self.assertRaises(ValueError):
            runlog.decode(b"nope" + bytes(40))

    def test_writer_set_axes_rewrites_header(self):
        import tempfile
        with tempfile.TemporaryDirectory() as tmp:
            saved = (runlog.STATE_DIR, runlog.RUN_DIR, runlog.INDEX)
            runlog.STATE_DIR, runlog.RUN_DIR = tmp, tmp + "/autox"
            runlog.INDEX = runlog.RUN_DIR + "/index.json"
            try:
                w = runlog.RunWriter()
                n = w.start([0, 1, 0, 0, 0, -1], 99)
                for i in range(300):   # crosses a buffer flush
                    w.add(23, (i, 16384, -i, 185, -646, -248))
                self.assertTrue(w.set_axes([0, 1, 0, 0, 0, 1]))
                w.stop({"t": 1.0})
                with open(runlog.run_path(n), "rb") as f:
                    up, fwd, start, rows = runlog.decode(f.read())
                self.assertEqual((tuple(fwd), start, len(rows)), ((0, 0, 1), 99, 300))
                self.assertEqual(rows[5][1:], (5, 16384, -5, 185, -646, -248))
            finally:
                runlog.STATE_DIR, runlog.RUN_DIR, runlog.INDEX = saved


# Sensor layout measured on the badge (desk test, 2026-12-04): screen-up flat
# reads -z, standing up (pads at the bottom) reads -y, right edge up reads +x.
SENSOR_RIGHT, SENSOR_TOP, SENSOR_OUT = (1, 0, 0), (0, -1, 0), (0, 0, -1)
BIAS = (185.0, -646.0, -248.0)


def window_mount_reading(forward_g, left_g, yaw_dps):
    """Badge on a window mount: screen facing the driver, pads at the bottom.
    Forward is into the screen, up is the top of the badge."""
    up, fwd = SENSOR_TOP, vehicle.scale(SENSOR_OUT, -1)
    left = vehicle.cross(up, fwd)
    a = tuple((fwd[i] * forward_g + left[i] * left_g + up[i]) * vehicle.IMU_GRAVITY for i in range(3))
    g = tuple(BIAS[i] + up[i] * yaw_dps * vehicle.GYRO_COUNTS_PER_DPS for i in range(3))
    return a + g


class DirectionTests(unittest.TestCase):
    def test_measured_axes_are_right_handed(self):
        self.assertEqual(vehicle.cross(SENSOR_RIGHT, SENSOR_TOP), SENSOR_OUT)

    def test_yaw_positive_turning_left(self):
        cal = vehicle.Calibration(SENSOR_TOP, vehicle.scale(SENSOR_OUT, -1), BIAS)
        r = window_mount_reading(0, 0.8, 30)
        lat, lon = cal.car_g(vehicle.to_g(r[:3]))
        self.assertAlmostEqual(lat, 0.8, places=3)
        self.assertAlmostEqual(cal.yaw_dps(r[3:]), 30, places=3)

    def drive(self, cal, check):
        """Alternate left and right turns; returns the first verdict."""
        for k in range(40):
            left = 1 if k % 2 == 0 else -1
            for _ in range(20):
                r = window_mount_reading(0.1, 0.9 * left, 30 * left)
                lat, _ = cal.car_g(vehicle.to_g(r[:3]))
                if check.add(lat, cal.yaw_dps(r[3:]), 23) == "flipped":
                    return "flipped"
        return check.verdict

    def test_correct_calibration_is_confirmed(self):
        cal = vehicle.Calibration(SENSOR_TOP, vehicle.scale(SENSOR_OUT, -1), BIAS)
        self.assertEqual(self.drive(cal, vehicle.DirectionCheck()), "ok")

    def test_backwards_calibration_is_caught_and_flip_fixes_it(self):
        # what run 4 had: forward pointing out of the screen, toward the driver
        backwards = vehicle.Calibration(SENSOR_TOP, SENSOR_OUT, BIAS)
        r = window_mount_reading(-1.0, 0, 0)   # hard braking
        self.assertGreater(backwards.car_g(vehicle.to_g(r[:3]))[1], 0.9)   # reads as acceleration
        self.assertEqual(self.drive(backwards, vehicle.DirectionCheck()), "flipped")
        fixed = backwards.flipped()
        self.assertAlmostEqual(fixed.car_g(vehicle.to_g(r[:3]))[1], -1.0, places=3)
        self.assertEqual(self.drive(fixed, vehicle.DirectionCheck()), "ok")

    def test_no_verdict_without_gyro_bias_or_cornering(self):
        check = vehicle.DirectionCheck()
        self.assertIsNone(check.add(0.9, None, 5000))
        self.assertIsNone(check.add(0.1, 30, 5000))
        self.assertIsNone(check.verdict)

    def test_peaks_flip(self):
        p = vehicle.Peaks()
        p.add(1.19, 0); p.add(-1.12, 0); p.add(0, 1.07); p.add(0, -0.82)
        p.flip()
        self.assertEqual((p.left, p.right, p.brake, p.accel), (1.12, 1.19, 1.07, 0.82))

    def test_export_corrects_backwards_run(self):
        import tempfile
        sys.path.insert(0, HERE)
        import export
        backwards = list(SENSOR_TOP) + list(SENSOR_OUT)
        data = struct.pack(runlog.HEADER, runlog.MAGIC, 2, *(backwards + [0]))
        for _ in range(50):   # one still second at the line for the gyro bias
            data += struct.pack(runlog.RECORD, 23, *[int(v) for v in window_mount_reading(0, 0, 0)])
        for k in range(20):
            left = 1 if k % 2 == 0 else -1
            for _ in range(40):
                data += struct.pack(runlog.RECORD, 23, *[int(v) for v in window_mount_reading(-0.5, 0.9 * left, 30 * left)])
        with tempfile.TemporaryDirectory() as tmp:
            out = os.path.join(tmp, "run.csv")
            n, note = export.convert(data, out)
            self.assertIn("corrected", note)
            import csv as csvmod
            with open(out) as f:
                rows = list(csvmod.DictReader(f))
            self.assertLess(float(rows[-1]["long_g"]), -0.4)   # braking reads as braking


class ExportSafetyTests(unittest.TestCase):
    def setUp(self):
        sys.path.insert(0, HERE)
        import export
        self.export = export

    def test_run_names_from_badge_are_filtered(self):
        names = ["run-0001.axr", "../../evil.axr", "..run-0002.axr", "run-12.axr",
                 "run-0003.axr.part", 5, "run-0004.axr"]
        self.assertEqual(self.export.safe_run_names(names), ["run-0001.axr", "run-0004.axr"])

    def test_port_must_be_a_device(self):
        self.assertEqual(self.export.safe_port("/dev/cu.usbmodem101"), "/dev/cu.usbmodem101")
        self.assertEqual(self.export.safe_port("COM3"), "COM3")
        for bad in ("-x", "--help", "/dev/../etc"):
            with self.assertRaises(SystemExit):
                self.export.safe_port(bad)

    def test_out_dir_stays_inside_cwd(self):
        self.assertTrue(self.export.safe_out_dir("autox-runs").startswith(os.path.realpath(os.getcwd())))
        for bad in ("../evil", "/tmp/x"):
            with self.assertRaises(SystemExit):
                self.export.safe_out_dir(bad)


if __name__ == "__main__":
    unittest.main()
