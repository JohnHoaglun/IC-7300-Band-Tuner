"""Integrated stationary-session and report checks. All radios are in-memory models."""
import csv
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch
from hardware import LiveRadio
from radio_io import RadioError
from reports import save_report
from session import run_points
from simulator import SimulatedRadio,VirtualClock
from tuner import schedule


class SessionTests(unittest.TestCase):
    def run_model(self,scenario="matched",count=1,cancelled=lambda:False):
        clock=VirtualClock();radio=SimulatedRadio(clock,scenario)
        report=run_points(radio,schedule()[:count],clock=clock,wait=clock.sleep,cancelled=cancelled)
        return report,radio,clock

    def test_full_reviewed_plan_never_changes_frequency_while_keyed(self):
        report,radio,clock=self.run_model(count=85)
        self.assertEqual(report.outcome,"completed")
        self.assertTrue(report.restored)
        self.assertEqual(len(report.points),85)
        self.assertTrue(all(p.outcome=="matched" for p in report.points))
        transmitting=False;off_at=0
        for call in radio.calls:
            if call[0]=="on": transmitting=True
            if call[0]=="off": transmitting=False;off_at=call[1]
            if call[0]=="frequency":
                self.assertFalse(transmitting)
                self.assertGreaterEqual(call[1]-off_at,1)
        for result in report.points:
            low=[s for s in result.samples if s["swr_raw"]<48 and s["forward_raw"]>0]
            self.assertGreaterEqual(low[-1]["at"]-low[0]["at"],5)

    def test_high_swr_or_no_forward_power_cannot_match(self):
        for scenario in ("timeout","zero-power"):
            report,radio,clock=self.run_model(scenario)
            self.assertEqual(report.points[0].outcome,"timed_out")
            self.assertLessEqual(report.points[0].duration_seconds,30.00001)
            self.assertTrue(report.restored)
            self.assertFalse(radio.tx)

    def test_wrong_frequency_or_failed_sample_stops_and_restores(self):
        for scenario in ("wrong-frequency","disconnect"):
            report,radio,clock=self.run_model(scenario,count=2)
            self.assertEqual(report.outcome,"error")
            self.assertEqual(len(report.points),1)
            self.assertEqual(report.points[0].outcome,"error")
            self.assertTrue(report.restored)
            self.assertFalse(radio.tx)

    def test_cancellation_stops_before_restore_and_preserves_partial_run(self):
        clock=VirtualClock();radio=SimulatedRadio(clock)
        report=run_points(radio,schedule()[:2],clock=clock,wait=clock.sleep,cancelled=lambda:clock()>3)
        self.assertEqual(report.outcome,"cancelled")
        self.assertEqual(report.points[0].outcome,"aborted")
        self.assertTrue(report.restored)
        operations=[call[0] for call in radio.calls]
        self.assertLess(operations.index("off"),operations.index("restore"))

    def test_failed_stop_blocks_next_point_and_is_not_a_success(self):
        clock=VirtualClock()
        class StopFailure(SimulatedRadio):
            failed=False
            def stop_carrier(self):
                if self.tx and not self.failed:
                    self.failed=True;raise RadioError("simulated stop failure")
                return super().stop_carrier()
        radio=StopFailure(clock)
        report=run_points(radio,schedule()[:2],clock=clock,wait=clock.sleep)
        self.assertEqual(report.outcome,"error")
        self.assertEqual(len(report.points),1)
        self.assertEqual(report.points[0].outcome,"error")
        self.assertTrue(report.restored)

    def test_reports_label_simulation_and_keep_unmeasured_watts_empty(self):
        report,radio,clock=self.run_model()
        with tempfile.TemporaryDirectory() as directory:
            paths=save_report(report,directory)
            data=json.loads(Path(paths["json"]).read_text())
            self.assertIs(data["simulated"],True)
            self.assertIn("SIMULATED",Path(paths["md"]).read_text())
            with Path(paths["csv"]).open() as stream: rows=list(csv.DictReader(stream))
            self.assertEqual(rows[0]["simulated"],"True")
            self.assertEqual(rows[0]["observed_watts"],"")
            self.assertEqual(rows[0]["requested_watts"],"10")

    def test_diagnostic_without_consent_never_opens_the_radio(self):
        import band_tuner,io
        with patch("sys.argv",["band_tuner.py","diagnostic","--port","/dev/cu.never-open"]), patch("band_tuner.SerialPort",side_effect=AssertionError("device access forbidden")), patch("sys.stdout",new_callable=io.StringIO) as output:
            self.assertEqual(band_tuner.main(),2)
            self.assertIn("explicit transmit permission",json.loads(output.getvalue())["message"])

    def test_accepted_fixed_hold_does_not_change_production_timers(self):
        from timing import FIXED_HOLD_COMMAND_SECONDS,FIXED_HOLD_OPERATOR_ACCEPTED
        from policy import Policy
        from hardware import READINESS
        self.assertEqual(FIXED_HOLD_COMMAND_SECONDS,5.5)
        self.assertTrue(FIXED_HOLD_OPERATOR_ACCEPTED)
        self.assertTrue(READINESS["keying_accepted"])
        self.assertTrue(READINESS["point_tuning_verified"])
        self.assertEqual((Policy().stable_seconds,Policy().maximum_seconds),(5,30))

    def test_verification_refuses_second_point_or_carrier_before_io(self):
        radio=LiveRadio.__new__(LiveRadio)
        radio.verification_only=True;radio.starts=1
        with self.assertRaises(RadioError): radio.set_frequency(1810000)
        with self.assertRaises(RadioError): radio.start_carrier()

    def test_verification_requires_consent_and_exactly_one_point(self):
        import band_tuner,io
        cases=[['verify-point','--point-index','1'],
               ['verify-point','--allow-transmit','--port','/dev/cu.never-open'],
               ['verify-point','--allow-transmit','--port','/dev/cu.never-open','--point-index','1','--limit','2'],
               ['run','--point-index','1']]
        for arguments in cases:
            with patch('sys.argv',['band_tuner.py']+arguments), patch('band_tuner.LiveRadio',side_effect=AssertionError('hardware must not open')), patch('sys.stdout',new_callable=io.StringIO):
                self.assertEqual(band_tuner.main(),2)

    def test_verification_selects_only_the_requested_reviewed_point(self):
        import band_tuner,io
        from session import RunResult,PointResult
        result=RunResult(False,1,outcome='completed',restored=True,points=[PointResult('160 m',1810000,outcome='matched')])
        arguments=['band_tuner.py','verify-point','--allow-transmit','--port','/dev/cu.never-open','--point-index','1']
        with patch('sys.argv',arguments), patch('band_tuner.LiveRadio') as adapter, patch('band_tuner.run_points',return_value=result) as runner, patch('band_tuner.save_report',return_value={}), patch('sys.stdout',new_callable=io.StringIO) as output:
            self.assertEqual(band_tuner.main(),0)
            adapter.assert_called_once_with('/dev/cu.never-open',verification_only=True)
            selected=runner.call_args.args[1]
            self.assertEqual([p.carrier_hz for p in selected],[1810000])
            self.assertTrue(json.loads(output.getvalue())['verification_passed'])

    def test_live_gate_rejects_before_opening_any_serial_port(self):
        with patch("hardware.LIVE_READY",False), patch("hardware.SerialPort",side_effect=AssertionError("radio access prohibited")):
            with self.assertRaises(RadioError): LiveRadio("/dev/cu.never-open")
        command=[sys.executable,"-W","error",str(Path(__file__).with_name("band_tuner.py")),"run","--port","/dev/cu.never-open"]
        result=subprocess.run(command,capture_output=True,text=True,check=False)
        self.assertEqual(result.returncode,2)
        self.assertEqual(json.loads(result.stdout)["event"],"error")


if __name__=="__main__": unittest.main()
