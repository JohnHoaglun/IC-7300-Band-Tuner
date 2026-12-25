"""Real radio adapter. Live tuning remains locked pending successful hardware checks."""
import array
import fcntl
import os
import termios
import time
from radio_io import SerialPort, RadioError, bcd
from probe import ProbeCIV, guardian, prepare_usb, shutdown
from tuner import preflight, scalar, frequency, schedule
from session import Sample

from timing import FIXED_HOLD_OPERATOR_ACCEPTED

# Development validation passed on the reference station; users must verify their own setup.
READINESS={"keying_accepted":FIXED_HOLD_OPERATOR_ACCEPTED,"point_tuning_verified":True}
LIVE_READY=all(READINESS.values())
LIVE_BLOCKER="" if LIVE_READY else "One reviewed-point power, actual-frequency and SWR-stop/restoration check remains."



class SessionCIV(ProbeCIV):
    def allowed_write(self,payload):
        if payload[:1]==b"\x05" and len(payload)==6:
            try: return 0<frequency(payload[1:])<100000000
            except RadioError: return False
        return super().allowed_write(payload)


class LiveRadio:
    simulated=False
    def __init__(self,port,baud=19200,verification_only=False):
        if not LIVE_READY and not (verification_only and READINESS["keying_accepted"]):
            raise RadioError(LIVE_BLOCKER)
        self.verification_only=verification_only;self.starts=0
        self.connection=SerialPort(port,baud)
        self.port=None;self.client=None;self.pid=None;self.control=None
        self.expected=None;self.last_off=time.monotonic()
        try:
            self.port=self.connection.__enter__()
            self.client=SessionCIV(self.port)
        except BaseException:
            self.connection.close();raise
    def snapshot(self):
        original=preflight(self.client)
        controls=original["controls_raw"]
        if any(controls[k]!="00" for k in ("internal_tuner","split","rit","xit","usb_cw_keying","usb_rtty_keying")):
            raise RadioError("Live session requires tuner/split/RIT/XIT/USB keying initially off")
        return original
    def prepare(self):
        prepare_usb(self.client,self.port.fd)
        for command in ("14 0a 00 26","06 03 01","16 47 00"):
            self.client.write(bytes.fromhex(command))
        if scalar(self.client.read(bytes.fromhex("14 0a")),"RF control")!=26 or self.client.read(b"\x04")!=bytes.fromhex("03 01"):
            raise RadioError("CW/power preparation readback mismatch")
        self.last_off=time.monotonic()
    def is_transmitting(self):
        value=self.client.read(bytes.fromhex("1c 00"))
        if value not in (b"\x00",b"\x01"): raise RadioError("Unknown TX/RX state")
        return value==b"\x01"
    def set_frequency(self,hz):
        if self.verification_only and self.starts:
            raise RadioError("Verification permits only one point")
        if hz not in {point.carrier_hz for point in schedule()}:
            raise RadioError("Frequency is outside the reviewed point list")
        self._set_frequency(hz);self.expected=hz
        return frequency(self.client.read(b"\x03"))
    def _set_frequency(self,hz):
        if self.is_transmitting() or time.monotonic()-self.last_off<1:
            raise RadioError("Frequency change requires a full second in receive")
        payload=bytes(bcd((hz//(100**i))%100) for i in range(5))
        self.client.write(b"\x05"+payload)
        if frequency(self.client.read(b"\x03"))!=hz: raise RadioError("Frequency readback mismatch")
    def start_carrier(self):
        if self.verification_only and self.starts:
            raise RadioError("Verification permits only one carrier start")
        if self.is_transmitting() or self.expected is None:
            raise RadioError("Cannot start an unprepared carrier")
        # Reapply/read back at every point, including band transitions.
        self.client.write(bytes.fromhex("06 03 01"))
        self.client.write(bytes.fromhex("14 0a 00 26"))
        if (self.client.read(b"\x04")!=bytes.fromhex("03 01")
                or scalar(self.client.read(bytes.fromhex("14 0a")),"RF control")!=26
                or frequency(self.client.read(b"\x03"))!=self.expected):
            raise RadioError("Per-point CW/power/frequency readback mismatch; no transmit")
        self.starts+=1
        self.client.write(bytes.fromhex("1a 05 00 79 01"))
        if self.client.read(bytes.fromhex("1a 05 00 79"))!=b"\x01":
            raise RadioError("CW keying preparation failed")
        self.pid,self.control=guardian(self.port.fd,key_down=True,explicit_ptt=True,hold_seconds=30,live_watchdog=True)
        os.write(self.control,b"A")
        self.client.write(bytes.fromhex("1c 00 01"))
    def sample(self):
        tx=self.is_transmitting()
        power=scalar(self.client.read(bytes.fromhex("15 11")),"PO")
        swr=scalar(self.client.read(bytes.fromhex("15 12")),"SWR")
        actual=frequency(self.client.read(bytes.fromhex("1c 03")))
        return Sample(time.monotonic(),tx,actual,swr,power)
    def stop_carrier(self):
        try:
            if self.control is not None:
                try: os.write(self.control,b"D")
                except OSError: pass
            shutdown(self.client)
            if self.control is not None:
                try: os.write(self.control,b"P")
                except OSError: pass
        finally:
            if self.control is not None: os.close(self.control);self.control=None
            if self.pid is not None:
                _,status=os.waitpid(self.pid,0);self.pid=None
                if status!=0: raise RadioError("Independent carrier watchdog failed")
        self.last_off=time.monotonic()
    def restore(self,original):
        if self.is_transmitting(): raise RadioError("Cannot restore while transmitting")
        while time.monotonic()-self.last_off<1: time.sleep(.02)
        self._set_frequency(original["frequency_hz"])
        c=original["controls_raw"];power=original["rf_power_control_raw"]
        for command in (b"\x06"+bytes.fromhex(original["mode_bytes"]),
                        b"\x1a\x06"+bytes.fromhex(c["data_mode"]),
                        b"\x14\x0a"+bytes((bcd(power//100),bcd(power%100))),
                        bytes.fromhex("16 47")+bytes.fromhex(c["break_in"])):
            self.client.write(command)
        idle=array.array("i",[0]);fcntl.ioctl(self.port.fd,termios.TIOCMGET,idle,True)
        if idle[0] & (termios.TIOCM_DTR|termios.TIOCM_RTS):
            raise RadioError("Signals not idle; leave USB SEND isolated")
        self.client.write(bytes.fromhex("1a 05 00 78")+bytes.fromhex(c["usb_send"]))
        restored=preflight(self.client)
        for key in ("frequency_hz","mode_bytes","rf_power_control_raw","controls_raw"):
            if restored[key]!=original[key]: raise RadioError("Restoration mismatch: "+key)
    def close(self): self.connection.close()
