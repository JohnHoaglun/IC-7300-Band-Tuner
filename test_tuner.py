"""Schedule, value validation, and read-only preflight checks."""
import unittest
from radio_io import RadioError, ReadOnlyCIV
import tuner


class FakeRadio:
    def __init__(self, transmitting=False):
        self.requests = []
        self.transmitting = transmitting

    def identify(self):
        self.requests.append(bytes.fromhex("19 00"))

    def read(self, request):
        self.requests.append(request)
        replies = {
            bytes.fromhex("1c 00"): bytes([int(self.transmitting)]),
            b"\x03": bytes.fromhex("00 40 07 07 00"),
            b"\x04": bytes.fromhex("01 01"),
            bytes.fromhex("14 0a"): bytes.fromhex("00 77"),
            bytes.fromhex("15 11"): b"\x00\x00",
            bytes.fromhex("15 12"): b"\x00\x00"}
        return replies.get(request, b"\x00")


class Tests(unittest.TestCase):
    def test_schedule_matches_reviewed_limits_and_channels(self):
        points = tuner.schedule()
        self.assertEqual(len(points), 85)
        self.assertEqual(len({p.carrier_hz for p in points}), 85)
        self.assertTrue(all(p.requested_watts == 10 for p in points))
        self.assertEqual([p.carrier_hz for p in points if p.band == "60 m"], list(tuner.CHANNELS))
        for name, low, high in tuner.EDGES:
            values = [p.carrier_hz for p in points if p.band == name]
            self.assertEqual(len(values), 8)
            self.assertEqual((values[0], values[-1]), (low+10000, high-10000))
            intervals = [b-a for a,b in zip(values, values[1:])]
            self.assertLessEqual(max(intervals)-min(intervals), 1)

    def test_receive_zero_is_not_a_match(self):
        radio = FakeRadio()
        result = tuner.preflight(radio)
        self.assertFalse(result["transmitting"])
        self.assertEqual(result["frequency_hz"], 7074000)
        self.assertIsNone(result["valid_transmit_swr"])
        self.assertEqual(result["swr_meter_raw_receive"], 0)
        self.assertEqual(result["rf_power_control_raw"], 77)

    def test_already_transmitting_stops_preflight(self):
        with self.assertRaisesRegex(RadioError, "already transmitting"):
            tuner.preflight(FakeRadio(True))

    def test_invalid_meter_and_frequency_bytes_rejected(self):
        for payload in [b"\x0a\x00", b"\x02\x56", b"\x00"]:
            with self.assertRaises(RadioError):
                tuner.scalar(payload, "test")
        with self.assertRaises(RadioError):
            tuner.frequency(b"\x00")

    def test_preflight_client_blocks_transmit_before_send(self):
        class NoTransport:
            def send(self, data):
                raise AssertionError("A write command reached transport")
        with self.assertRaises(RadioError):
            ReadOnlyCIV(NoTransport()).read(bytes.fromhex("1c 00 01"))

    def test_plan_labels_every_point_without_measurements(self):
        report = tuner.plan_markdown()
        self.assertEqual(report.count("| 10 W |"), 85)
        self.assertIn("Not executed", report)


if __name__ == "__main__":
    unittest.main()
