"""Timing and stationary-frequency requirements."""
import unittest
from policy import Policy, Decision, MatchWindow, InterTestGate
from radio_io import RadioError


class TimingTests(unittest.TestCase):
    def test_requires_five_seconds_of_valid_low_swr(self):
        window = MatchWindow(0)
        for i in range(20):
            self.assertEqual(window.observe(i/4, 47, 20, True), Decision.CONTINUE)
        self.assertEqual(window.observe(5, 47, 20, True), Decision.MATCHED)

    def test_threshold_or_zero_power_resets_stability(self):
        for bad_swr, bad_power, tx in [(48,20,True),(0,0,True),(0,20,False)]:
            window = MatchWindow(0)
            for i in range(20): window.observe(i/4,20,20,True)
            self.assertEqual(window.observe(5,bad_swr,bad_power,tx),Decision.CONTINUE)
            self.assertEqual(window.observe(5.25,20,20,True),Decision.CONTINUE)
            self.assertEqual(window.low_since,5.25)

    def test_stale_samples_cannot_establish_a_match(self):
        window=MatchWindow(0)
        window.observe(0,10,20,True)
        self.assertEqual(window.observe(5,10,20,True),Decision.CONTINUE)

    def test_hard_deadline_wins_over_reading(self):
        window=MatchWindow(0)
        self.assertEqual(window.observe(30,0,20,True),Decision.TIMED_OUT)

    def test_frequency_only_changes_with_verified_rx(self):
        gate=InterTestGate()
        with self.assertRaises(RadioError): gate.allow_frequency_change(0,False)
        gate.confirm_off(0,False)
        with self.assertRaises(RadioError): gate.allow_frequency_change(.999,False)
        gate.allow_frequency_change(1,False)
        gate.confirm_frequency(1,1810000,1810000,False)
        with self.assertRaises(RadioError): gate.begin_transmit(.999,False)
        gate.begin_transmit(1,False)
        with self.assertRaises(RadioError): gate.allow_frequency_change(2,True)
        with self.assertRaises(RadioError): gate.confirm_off(3,True)
        gate.confirm_off(3,False)
        with self.assertRaises(RadioError): gate.confirm_frequency(3.99,1835714,1835714,False)
        gate.confirm_frequency(4,1835714,1835714,False)
        with self.assertRaises(RadioError): gate.begin_transmit(3.99,False)
        gate.begin_transmit(4,False)

    def test_nonfinite_clock_cannot_enable_transmission(self):
        with self.assertRaises(RadioError): MatchWindow(float("nan"))
        gate=InterTestGate()
        gate.confirm_off(0,False)
        gate.confirm_frequency(1,1810000,1810000,False)
        with self.assertRaises(RadioError): gate.begin_transmit(float("nan"),False)
        self.assertFalse(gate.keyed)

    def test_policy_rejects_short_gaps_and_long_transmissions(self):
        for kwargs in ({"minimum_off_seconds":.5},{"maximum_seconds":31},
                       {"stable_seconds":float("nan")}):
            with self.assertRaises(RadioError): Policy(**kwargs)


if __name__=='__main__': unittest.main()
