"""Operator-supervised CW/PTT probe at the unchanged current frequency."""
import argparse
import array
import fcntl
import termios
import json
import os
from pathlib import Path
import datetime as dt
import select
import time
from radio_io import SerialPort, ReadOnlyCIV, RadioError, bcd
from tuner import preflight, scalar


class ProbeCIV(ReadOnlyCIV):
    def allowed_write(self, payload):
        return (payload in (bytes.fromhex("1c 00 00"), bytes.fromhex("1c 00 01"))
                   or payload in (bytes.fromhex("16 47 00"),bytes.fromhex("16 47 01"),bytes.fromhex("16 47 02"),
                                  bytes.fromhex("1a 05 00 78 00"),bytes.fromhex("1a 05 00 78 01"),bytes.fromhex("1a 05 00 78 02"),
                                  bytes.fromhex("1a 05 00 79 00"),bytes.fromhex("1a 05 00 79 01"))
                   or (payload[:1] == b"\x06" and len(payload) in (2, 3))
                   or (payload[:2] in (b"\x14\x0a", b"\x1a\x06") and len(payload) == 4))

    def write(self, payload):
        if not self.allowed_write(payload):
            raise RadioError("Probe write outside allowed controls")
        outgoing = bytes.fromhex("fe fe 94 e0") + payload + b"\xfd"
        self.transport.send(outgoing)
        end = time.monotonic() + 2
        buffer = b""
        while time.monotonic() < end:
            buffer += self.transport.receive(end-time.monotonic())
            if len(buffer) > 65536:
                raise RadioError("Excessive input")
            while b"\xfd" in buffer:
                frame, buffer = buffer.split(b"\xfd",1)
                start = frame.rfind(b"\xfe\xfe")
                if start < 0: continue
                frame = frame[start:] + b"\xfd"
                if frame == outgoing or frame[:4] != bytes.fromhex("fe fe e0 94"): continue
                if frame[4:-1] == b"\xfb": return
                raise RadioError("Probe write rejected or unexpected response")
        raise RadioError("Probe write acknowledgment timed out")


def guardian(fd, key_down=False, events_fd=None, await_tx=False, explicit_ptt=False, hold_seconds=2, live_watchdog=False):
    """Independent cutoff. Diagnostics can fail, but must never bypass stop attempts."""
    if hold_seconds not in (2,5,5.5) and not (live_watchdog and hold_seconds==30):
        raise RadioError("Unreviewed key/watchdog duration")
    reader,writer=os.pipe()
    pid=os.fork()
    if pid==0:
        os.close(writer)
        armed=key_touched=key_asserted=ptt_ack=False
        started=None;reason="not_armed";errors=[]
        def event(name,read_status=True,**extra):
            if events_fd is None: return True
            item={"event":name,"at":time.monotonic(),"wall_time":time.time(),**extra}
            status_ok=True
            if read_status:
                try:
                    state=array.array("i",[0]);fcntl.ioctl(fd,termios.TIOCMGET,state,True)
                    item.update(dtr=bool(state[0]&termios.TIOCM_DTR),rts=bool(state[0]&termios.TIOCM_RTS))
                except OSError as exc:
                    item["status_read_error"]=str(exc);status_ok=False
            try:
                payload=(json.dumps(item)+"\n").encode()
                return os.write(events_fd,payload)==len(payload) and status_ok
            except OSError: return False
        def emergency_receive():
            # If key release itself failed, disable its radio-side source as well.
            commands=(bytes.fromhex("fe fe 94 e0 1a 05 00 79 00 fd") if errors else b"")
            commands+=bytes.fromhex("fe fe 94 e0 1c 00 00 fd")
            deadline=time.monotonic()+1
            try:
                while commands:
                    remaining=deadline-time.monotonic()
                    if remaining<=0 or not select.select([],[fd],[],remaining)[1]:
                        raise RadioError("Emergency receive write timed out")
                    count=os.write(fd,commands)
                    if count<=0: raise RadioError("Emergency receive write did not advance")
                    commands=commands[count:]
                event("emergency_ptt_off",read_status=False)
            except (OSError,ValueError,RadioError) as exc: errors.append(str(exc))
        try:
            if events_fd is not None: os.set_blocking(events_fd,False)
            if os.read(reader,1)==b"A":
                armed=True
                if key_down:
                    key_touched=True
                    fcntl.ioctl(fd,termios.TIOCMBIS,array.array("i",[termios.TIOCM_DTR]))
                    key_asserted=True
                started=time.monotonic()
                if not event("asserted",key_down=key_down):
                    raise RadioError("Watchdog assertion diagnostic failed")
                deadline=started+(2 if await_tx else hold_seconds)
                confirmed=not await_tx
                reason="deadline"
                while True:
                    remaining=deadline-time.monotonic()
                    if remaining<=0: break
                    if not select.select([reader],[],[],remaining)[0]: continue
                    command=os.read(reader,1)
                    if command==b"T" and not confirmed:
                        confirmed=True;deadline=time.monotonic()+hold_seconds
                        if not event("tx_confirmed"): raise RadioError("Watchdog confirmation diagnostic failed")
                    elif command==b"P":
                        ptt_ack=True;reason="parent_receive_confirmed";break
                    elif command==b"D": reason="parent_cancel";break
                    elif not command: reason="parent_lost";break
                    else: raise RadioError("Unexpected watchdog control byte")
                if not confirmed and reason=="deadline":
                    raise RadioError("Transmit with forward power was not confirmed before startup cutoff")
        except BaseException as exc:
            errors.append(str(exc));reason="error"
        finally:
            if key_touched:
                try: fcntl.ioctl(fd,termios.TIOCMBIC,array.array("i",[termios.TIOCM_DTR]))
                except BaseException as exc: errors.append("Key release: "+str(exc))
            if armed and (key_asserted or not key_down):
                if not event("released",held_seconds=0 if started is None else time.monotonic()-started,reason=reason):
                    errors.append("Watchdog release diagnostic failed")
            if armed and (explicit_ptt or not key_down or errors):
                if explicit_ptt and not ptt_ack and not errors and reason!="parent_lost":
                    try:
                        if select.select([reader],[],[],.5)[0]: ptt_ack=os.read(reader,1)==b"P"
                    except (OSError,ValueError) as exc: errors.append(str(exc))
                if not ptt_ack or errors: emergency_receive()
            if errors: event("error",read_status=False,detail="; ".join(errors))
            os.close(reader)
            if events_fd is not None: os.close(events_fd)
            os._exit(1 if errors else 0)
    os.close(reader)
    return pid,writer


def prepare_usb(client, fd, wait=time.sleep):
    """Isolate USB SEND and leave both control bits idle through inhibit settling."""
    client.write(bytes.fromhex("1a 05 00 78 00"))
    if client.read(bytes.fromhex("1a 05 00 78")) != b"\x00":
        raise RadioError("USB SEND could not be isolated")
    client.write(bytes.fromhex("16 47 00"))
    if client.read(bytes.fromhex("16 47")) != b"\x00":
        raise RadioError("Break-in could not be disabled during preparation")
    mask=termios.TIOCM_DTR | termios.TIOCM_RTS
    fcntl.ioctl(fd,termios.TIOCMBIC,array.array("i",[mask]))
    state=array.array("i",[0]);fcntl.ioctl(fd,termios.TIOCMGET,state,True)
    if state[0] & mask: raise RadioError("USB control signals are not idle")
    # Retain the radio inhibit setting. This is setup time, not key-down time.
    wait(5)
    if client.read(bytes.fromhex("1c 00")) != b"\x00":
        raise RadioError("Receive was lost while USB keying was isolated")


def shutdown(client):
    """Disable the keying source before checking RX; PTT-off alone is insufficient."""
    errors=[]
    for command in ("1a 05 00 79 00", "1c 00 00"):
        try: client.write(bytes.fromhex(command))
        except (RadioError,OSError) as exc: errors.append(str(exc))
    deadline=time.monotonic()+2
    while True:
        key=client.read(bytes.fromhex("1a 05 00 79"))
        tx=client.read(bytes.fromhex("1c 00"))
        if key == b"\x00" and tx == b"\x00": return errors
        if time.monotonic() >= deadline:
            raise RadioError("USB CW key off and receive could not both be verified")
        time.sleep(.05)


def countdown(client,seconds,emit=lambda event:None,wait=time.sleep,frequency_hz=None):
    """Visible receive-only lead-in after all USB keying configuration is finished."""
    if seconds not in (5,10): raise RadioError("Diagnostic countdown must be five or ten seconds")
    for remaining in range(seconds,0,-1):
        if client.read(bytes.fromhex("1c 00"))!=b"\x00":
            raise RadioError("Radio entered transmit during the receive-only countdown")
        emit({"event":"diagnostic","phase":"countdown","remaining":remaining,"frequency_hz":frequency_hz})
        wait(1)
    if client.read(bytes.fromhex("1c 00"))!=b"\x00":
        raise RadioError("Receive was not confirmed at countdown completion")


def save_probe_result(result,directory):
    directory=Path(directory);directory.mkdir(parents=True,exist_ok=True)
    target=directory/("probe-"+dt.datetime.now().strftime("%Y%m%d-%H%M%S-%f")+".json")
    target.write_text(json.dumps(result,indent=2,allow_nan=False)+"\n")
    return str(target)


def run(port, result, hold_seconds=2, emit=lambda event:None, countdown_seconds=5):
    if hold_seconds not in (2,5,5.5): raise RadioError("Probe hold must be two, five or five-and-a-half seconds")
    client=ProbeCIV(port)
    emit({"event":"diagnostic","phase":"preparing"})
    original=preflight(client)
    result.update(before=original,method=f"explicit CI-V transmit with held USB CW key; {hold_seconds}-second confirmed hold", requested_hold_seconds=hold_seconds,samples=[],events=[])
    controls=original["controls_raw"]
    if any(controls[k] != "00" for k in ("split","xit","usb_cw_keying","usb_rtty_keying")):
        raise RadioError("Probe requires split, XIT and USB keying initially off")
    mode=bytes.fromhex(original["mode_bytes"])
    data=bytes.fromhex(controls["data_mode"])
    power=original["rf_power_control_raw"]
    pid=pipe=events_reader=events_writer=None
    try:
        prepare_usb(client,port.fd)
        result["usb_settle_seconds"]=5
        client.write(bytes.fromhex("14 0a 00 26"))
        if scalar(client.read(bytes.fromhex("14 0a")),"RF control") != 26:
            raise RadioError("Power-control readback mismatch")
        client.write(bytes.fromhex("06 03 01"))
        if client.read(b"\x04") != bytes.fromhex("03 01"):
            raise RadioError("CW mode was not verified")
        if client.read(bytes.fromhex("1c 00")) != b"\x00":
            raise RadioError("Radio unexpectedly transmitting before test")
        fcntl.ioctl(port.fd,termios.TIOCMBIC,array.array("i",[termios.TIOCM_DTR]))
        client.write(bytes.fromhex("1a 05 00 79 01"))
        client.write(bytes.fromhex("16 47 00"))
        if client.read(bytes.fromhex("1a 05 00 79")) != b"\x01" or client.read(bytes.fromhex("16 47")) != b"\x00":
            raise RadioError("USB CW keying or break-in readback mismatch")
        if client.read(bytes.fromhex("1c 00")) != b"\x00":
            raise RadioError("Radio keyed before the timed key-down; abort")
        countdown(client,countdown_seconds,emit,frequency_hz=original["frequency_hz"])
        result["countdown_seconds"]=countdown_seconds
        events_reader,events_writer=os.pipe()
        pid,pipe=guardian(port.fd,key_down=True,events_fd=events_writer,await_tx=True,explicit_ptt=True,hold_seconds=hold_seconds)
        os.close(events_writer);events_writer=None
        started=time.monotonic()
        os.write(pipe,b"A")
        client.write(bytes.fromhex("1c 00 01"))
        confirmed_at=None
        while confirmed_at is None or time.monotonic()-confirmed_at < hold_seconds:
            if time.monotonic()-started >= 2+hold_seconds:
                raise RadioError("Transmit confirmation/hold exceeded the total cutoff")
            read_started=time.monotonic()
            tx=client.read(bytes.fromhex("1c 00"))
            tx_read_at=time.monotonic()
            po=scalar(client.read(bytes.fromhex("15 11")),"PO")
            result["samples"].append({"elapsed":round(time.monotonic()-started,3),
                "read_started":read_started,"tx_read_at":tx_read_at,
                "wall_time":time.time(),"tx":tx.hex(),"po_raw":po})
            if confirmed_at is None and tx == b"\x01" and po > 0:
                confirmed_at=time.monotonic()
                result["tx_confirmed_at"]=confirmed_at
                os.write(pipe,b"T")
            elif confirmed_at is not None and (tx != b"\x01" or po == 0):
                if time.monotonic()-confirmed_at < hold_seconds:
                    raise RadioError("Transmit or forward power stopped before the full hold elapsed")
                break
            emit({"event":"diagnostic","phase":"transmitting",
                  "elapsed":0 if confirmed_at is None else time.monotonic()-confirmed_at,
                  "requested_hold_seconds":hold_seconds,"tx_reported":tx==b"\x01","po_raw":po})
            time.sleep(.1)
        client.write(bytes.fromhex("1c 00 00"))
        result["immediate_post_key_tx"]=client.read(bytes.fromhex("1c 00")).hex()
        result["immediate_post_key_at"]=time.monotonic()
        if result["immediate_post_key_tx"] != "00":
            raise RadioError("Explicit PTT-off did not confirm receive")
        os.write(pipe,b"P")
        _,status=os.waitpid(pid,0);pid=None
        if status != 0: raise RadioError("Keying watchdog exited abnormally")
    except BaseException as exc:
        result["failure"]=str(exc)
        raise
    finally:
        cleanup_error=None
        try:
            if pipe is not None and pid is not None:
                try: os.write(pipe,b"D")
                except OSError as exc: result["guardian_notice_error"]=str(exc)
            result["shutdown_warnings"]=shutdown(client)
            if pipe is not None and pid is not None:
                try: os.write(pipe,b"P")
                except OSError as exc: result["guardian_notice_error"]=str(exc)
        except BaseException as exc:
            cleanup_error=exc
        finally:
            if pipe is not None: os.close(pipe)
            if pid is not None: os.waitpid(pid,0)
            if events_writer is not None: os.close(events_writer)
        # Capture evidence even when shutdown fails; parsing cannot skip shutdown.
        try:
            if events_reader is not None:
                with os.fdopen(events_reader) as stream:
                    result["events"]=[json.loads(line) for line in stream if line.strip()]
        except Exception as exc:
            result["event_log_error"]=str(exc)
        if cleanup_error is not None: raise cleanup_error
        client.write(bytes.fromhex("16 47")+bytes.fromhex(controls["break_in"]))
        client.write(b"\x06"+mode)
        client.write(b"\x1a\x06"+data)
        client.write(b"\x14\x0a"+bytes((bcd(power//100),bcd(power%100))))
        # Restoring USB SEND is safe only after its signal is proven idle.
        idle=array.array("i",[0]);fcntl.ioctl(port.fd,termios.TIOCMGET,idle,True)
        if idle[0] & (termios.TIOCM_DTR | termios.TIOCM_RTS):
            raise RadioError("Control signal not idle; leave USB SEND disabled")
        client.write(bytes.fromhex("1a 05 00 78")+bytes.fromhex(controls["usb_send"]))
        restored=preflight(client)
        for key in ("frequency_hz","mode_bytes","rf_power_control_raw","controls_raw"):
            if restored[key] != original[key]:
                raise RadioError("Restoration mismatch: "+key)
        result.update(restored=True,after=restored)
        emit({"event":"diagnostic","phase":"receive","restored":True})
    return result


if __name__ == "__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port",required=True)
    parser.add_argument("--run",action="store_true",required=True)
    parser.add_argument("--hold-seconds",type=float,choices=(2,5,5.5),default=2)
    args=parser.parse_args()
    result={"verified_carrier":False}
    status=0
    try:
        with SerialPort(args.port,19200) as connection: run(connection,result,args.hold_seconds)
    except BaseException as exc:
        result["failure"]=str(exc);status=1
    finally:
        # Preserve partial evidence and cleanup failures, not only successful runs.
        save_probe_result(result,Path(__file__).parent/"results")
        print(json.dumps(result,indent=2))
    raise SystemExit(status)
