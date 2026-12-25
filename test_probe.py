"""Regression checks from the failed supervised keying probe; no radio IO."""
import json
import os
import select
import termios
import time
import unittest
from unittest.mock import patch
from probe import guardian, shutdown, prepare_usb, countdown
from radio_io import RadioError


class ProbeTests(unittest.TestCase):
    def child_events(self, ioctl):
        reader,writer=os.pipe()
        with patch("probe.fcntl.ioctl",side_effect=ioctl):
            pid,control=guardian(-1,key_down=True,events_fd=writer)
        os.close(writer)
        try:
            os.write(control,b"A")
            _,status=os.waitpid(pid,0)
            with os.fdopen(reader) as stream:
                events=[json.loads(line) for line in stream]
            return status,events
        finally:
            os.close(control)

    def test_guardian_records_full_two_second_hold(self):
        status,events=self.child_events(lambda *args: 0)
        self.assertEqual(status,0)
        self.assertEqual([e["event"] for e in events],["asserted","released"])
        self.assertGreaterEqual(events[1]["at"]-events[0]["at"],2)
        self.assertLess(events[1]["held_seconds"],2.5)

    def test_keying_driver_failure_is_not_reported_as_success(self):
        def fail(*args): raise OSError("simulated keying failure")
        status,events=self.child_events(fail)
        self.assertNotEqual(status,0)
        self.assertEqual(events[0]["event"],"error")

    def test_startup_delay_does_not_consume_the_confirmed_hold(self):
        reader,writer=os.pipe()
        with patch("probe.fcntl.ioctl",return_value=0):
            pid,control=guardian(-1,key_down=True,events_fd=writer,await_tx=True)
        os.close(writer)
        try:
            os.write(control,b"A")
            with os.fdopen(reader) as stream:
                asserted=json.loads(stream.readline())
                time.sleep(.25)
                os.write(control,b"T")
                events=[json.loads(line) for line in stream]
            _,status=os.waitpid(pid,0)
            self.assertEqual(status,0)
            confirmed,released=events
            self.assertEqual(confirmed["event"],"tx_confirmed")
            self.assertGreaterEqual(released["at"]-confirmed["at"],2)
            self.assertGreaterEqual(released["at"]-asserted["at"],2.25)
        finally: os.close(control)

    def test_missing_confirmation_releases_key_at_startup_cutoff(self):
        reader,writer=os.pipe()
        with patch("probe.fcntl.ioctl",return_value=0):
            pid,control=guardian(-1,key_down=True,events_fd=writer,await_tx=True)
        os.close(writer)
        try:
            os.write(control,b"A")
            with os.fdopen(reader) as stream: events=[json.loads(line) for line in stream]
            _,status=os.waitpid(pid,0)
            self.assertNotEqual(status,0)
            self.assertEqual([e["event"] for e in events],["asserted","released","error"])
            self.assertLess(events[1]["held_seconds"],2.5)
        finally: os.close(control)

    def test_parent_loss_releases_key_and_sends_explicit_receive(self):
        radio_reader,radio_writer=os.pipe()
        reader,writer=os.pipe()
        with patch("probe.fcntl.ioctl",return_value=0):
            pid,control=guardian(radio_writer,key_down=True,events_fd=writer,explicit_ptt=True)
        os.close(writer)
        try:
            os.write(control,b"A");os.close(control)
            self.assertTrue(select.select([radio_reader],[],[],1)[0])
            self.assertEqual(os.read(radio_reader,100),bytes.fromhex("fe fe 94 e0 1c 00 00 fd"))
            with os.fdopen(reader) as stream: events=[json.loads(line) for line in stream]
            _,status=os.waitpid(pid,0)
            self.assertEqual(status,0)
            self.assertIn("released",[e["event"] for e in events])
            self.assertIn("emergency_ptt_off",[e["event"] for e in events])
        finally:
            os.close(radio_reader);os.close(radio_writer)

    def test_verified_ptt_off_avoids_unsolicited_serial_stop(self):
        radio_reader,radio_writer=os.pipe()
        reader,writer=os.pipe()
        with patch("probe.fcntl.ioctl",return_value=0):
            pid,control=guardian(radio_writer,key_down=True,events_fd=writer,explicit_ptt=True)
        os.close(writer)
        try:
            os.write(control,b"A")
            with os.fdopen(reader) as stream:
                self.assertEqual(json.loads(stream.readline())["event"],"asserted")
                self.assertEqual(json.loads(stream.readline())["event"],"released")
                os.write(control,b"P")
                self.assertEqual(stream.read(),"")
            _,status=os.waitpid(pid,0)
            self.assertEqual(status,0)
            self.assertFalse(select.select([radio_reader],[],[],0)[0])
        finally:
            os.close(control);os.close(radio_reader);os.close(radio_writer)

    def test_five_second_diagnostic_uses_the_requested_hold(self):
        reader,writer=os.pipe()
        with patch("probe.fcntl.ioctl",return_value=0):
            pid,control=guardian(-1,key_down=True,events_fd=writer,hold_seconds=5)
        os.close(writer)
        try:
            os.write(control,b"A")
            with os.fdopen(reader) as stream: events=[json.loads(line) for line in stream]
            _,status=os.waitpid(pid,0)
            self.assertEqual(status,0)
            self.assertGreaterEqual(events[1]["held_seconds"],5)
            self.assertLess(events[1]["held_seconds"],5.5)
        finally: os.close(control)

    def test_explicit_half_second_compensation_is_not_rounded(self):
        reader,writer=os.pipe()
        with patch("probe.fcntl.ioctl",return_value=0):
            pid,control=guardian(-1,key_down=True,events_fd=writer,hold_seconds=5.5)
        os.close(writer)
        try:
            os.write(control,b"A")
            with os.fdopen(reader) as stream: events=[json.loads(line) for line in stream]
            _,status=os.waitpid(pid,0)
            self.assertEqual(status,0)
            self.assertGreaterEqual(events[1]["held_seconds"],5.5)
            self.assertLess(events[1]["held_seconds"],5.8)
        finally: os.close(control)

    def test_probe_rejects_unreviewed_hold_values(self):
        for value in (0,1,30,float("nan")):
            with self.assertRaises(RadioError): guardian(-1,hold_seconds=value)

    def test_status_read_failure_still_releases_key_and_forces_receive(self):
        ar,aw=os.pipe();er,ew=os.pipe()
        def ioctl(fd,request,value,*args):
            if request==termios.TIOCMBIS: os.write(aw,b"KEY_ON\n")
            elif request==termios.TIOCMBIC: os.write(aw,b"KEY_OFF\n")
            elif request==termios.TIOCMGET: raise OSError("simulated status failure")
        with patch("probe.fcntl.ioctl",side_effect=ioctl):
            pid,control=guardian(aw,key_down=True,events_fd=ew,explicit_ptt=True)
        os.close(ew);os.write(control,b"A")
        _,status=os.waitpid(pid,0);os.close(control);os.close(aw)
        with os.fdopen(ar,"rb") as stream: actions=stream.read()
        with os.fdopen(er) as stream: events=[json.loads(line) for line in stream]
        self.assertNotEqual(status,0)
        self.assertIn(b"KEY_OFF",actions)
        self.assertIn(bytes.fromhex("fe fe 94 e0 1a 05 00 79 00 fd"),actions)
        self.assertIn(bytes.fromhex("fe fe 94 e0 1c 00 00 fd"),actions)
        self.assertEqual(events[-1]["event"],"error")

    def test_early_receive_acknowledgment_is_not_discarded(self):
        ar,aw=os.pipe();er,ew=os.pipe()
        with patch("probe.fcntl.ioctl",return_value=0):
            pid,control=guardian(aw,key_down=True,events_fd=ew,explicit_ptt=True)
        os.close(ew)
        try:
            os.write(control,b"A")
            with os.fdopen(er) as stream:
                json.loads(stream.readline())
                started=time.monotonic();os.write(control,b"P")
                events=[json.loads(line) for line in stream]
            _,status=os.waitpid(pid,0)
            self.assertLess(time.monotonic()-started,.5)
            self.assertEqual(status,0)
            self.assertEqual(events[0]["reason"],"parent_receive_confirmed")
            self.assertFalse(select.select([ar],[],[],0)[0])
        finally:
            os.close(control);os.close(ar);os.close(aw)

    def test_full_diagnostic_pipe_cannot_block_emergency_cleanup(self):
        ar,aw=os.pipe();er,ew=os.pipe();os.set_blocking(ew,False)
        try:
            while True: os.write(ew,b"x"*1024)
        except BlockingIOError: pass
        def ioctl(fd,request,value,*args):
            if request==termios.TIOCMBIC: os.write(aw,b"KEY_OFF\n")
        with patch("probe.fcntl.ioctl",side_effect=ioctl):
            pid,control=guardian(aw,key_down=True,events_fd=ew,explicit_ptt=True)
        os.close(ew);os.write(control,b"A")
        self.assertTrue(select.select([ar],[],[],1)[0])
        _,status=os.waitpid(pid,0);os.close(control);os.close(aw)
        with os.fdopen(ar,"rb") as stream: actions=stream.read()
        os.close(er)
        self.assertNotEqual(status,0)
        self.assertIn(b"KEY_OFF",actions)
        self.assertIn(bytes.fromhex("fe fe 94 e0 1c 00 00 fd"),actions)

    def test_countdown_stays_in_receive_and_finishes_before_keying(self):
        events=[];waits=[]
        class Receiver:
            def read(self,payload): return b"\x00"
        countdown(Receiver(),5,emit=events.append,wait=waits.append,frequency_hz=7074000)
        self.assertEqual([e["remaining"] for e in events],[5,4,3,2,1])
        self.assertEqual(waits,[1]*5)
        self.assertTrue(all(e["phase"]=="countdown" for e in events))

    def test_unexpected_transmit_during_countdown_aborts(self):
        class UnexpectedTX:
            def read(self,payload): return b"\x01"
        with self.assertRaises(RadioError):
            countdown(UnexpectedTX(),5,wait=lambda n:self.fail("must abort before waiting"))

    def test_preparation_isolates_send_before_control_signal_changes(self):
        order=[]
        class Radio:
            def write(self,p): order.append(p.hex())
            def read(self,p): return b"\x00"
        def ioctl(fd,request,value,*args):
            self.assertEqual(order[:2],["1a05007800","164700"])
            if request==termios.TIOCMGET: value[0]=0
        with patch("probe.fcntl.ioctl",side_effect=ioctl):
            prepare_usb(Radio(),-1,wait=lambda seconds: order.append(seconds))
        self.assertEqual(order[-1],5)

    def test_preparation_rejects_asserted_control_bit_before_waiting(self):
        class Radio:
            def write(self,p): pass
            def read(self,p): return b"\x00"
        def ioctl(fd,request,value,*args):
            if request==termios.TIOCMGET: value[0]=termios.TIOCM_RTS
        with patch("probe.fcntl.ioctl",side_effect=ioctl):
            with self.assertRaises(RadioError):
                prepare_usb(Radio(),-1,wait=lambda seconds: self.fail("unsafe wait"))

    def test_shutdown_disables_key_before_ptt_and_receive_check(self):
        class KeyedRadio:
            def __init__(self): self.keyed=True;self.calls=[]
            def write(self,payload):
                self.calls.append(payload.hex())
                if payload==bytes.fromhex("1a 05 00 79 00"): self.keyed=False
            def read(self,payload):
                if self.keyed: raise AssertionError("RX queried before key-source disable")
                return b"\x00"
        radio=KeyedRadio()
        self.assertEqual(shutdown(radio),[])
        self.assertEqual(radio.calls,["1a05007900","1c0000"])

    def test_shutdown_still_attempts_ptt_off_after_key_disable_error(self):
        class RecoveredRadio:
            def __init__(self): self.stopped=False
            def write(self,payload):
                if payload==bytes.fromhex("1a 05 00 79 00"): raise OSError("lost ack")
                self.stopped=True
            def read(self,payload):
                assert self.stopped
                return b"\x00"
        self.assertEqual(shutdown(RecoveredRadio()),["lost ack"])


if __name__ == "__main__": unittest.main()
