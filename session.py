"""Stationary-point session engine, independent of hardware and UI."""
from dataclasses import dataclass, field, asdict
import datetime as dt
import time
from policy import Policy, MatchWindow, Decision, InterTestGate
from radio_io import RadioError


@dataclass
class Sample:
    at: float
    transmitting: bool
    frequency_hz: int
    swr_raw: int
    forward_raw: int
    observed_watts: float | None = None


@dataclass
class PointResult:
    band: str
    frequency_hz: int
    requested_watts: int = 10
    outcome: str = "not_started"
    duration_seconds: float = 0
    samples: list = field(default_factory=list)
    error: str | None = None


@dataclass
class RunResult:
    simulated: bool
    selected_points: int
    started_local: str = field(default_factory=lambda: dt.datetime.now().astimezone().isoformat(timespec="seconds"))
    outcome: str = "running"
    restored: bool = False
    points: list = field(default_factory=list)
    errors: list = field(default_factory=list)

    def to_dict(self): return asdict(self)


def run_points(radio, points, *, policy=Policy(), clock=time.monotonic,
               wait=time.sleep, cancelled=lambda: False, emit=lambda event: None):
    """Every frequency change follows verified RX plus a full off interval."""
    points=list(points)
    report=RunResult(radio.simulated,len(points))
    original=None
    gate=InterTestGate(policy)
    def check_cancel():
        if cancelled(): raise KeyboardInterrupt()
    def off_interval(since):
        while clock()-since < policy.minimum_off_seconds:
            wait(max(.000001,min(.05,policy.minimum_off_seconds-(clock()-since))))
    try:
        if not points: raise RadioError("No points selected")
        original=radio.snapshot()
        radio.prepare()
        gate.confirm_off(clock(),radio.is_transmitting())
        for index,point in enumerate(points,1):
            check_cancel()
            off_interval(gate.off_since)
            check_cancel()
            gate.allow_frequency_change(clock(),radio.is_transmitting())
            actual=radio.set_frequency(point.carrier_hz)
            gate.confirm_frequency(clock(),point.carrier_hz,actual,radio.is_transmitting())
            result=PointResult(point.band,point.carrier_hz,point.requested_watts)
            report.points.append(result)
            emit({"event":"point","index":index,"count":len(points),"phase":"transmitting", "frequency_hz":point.carrier_hz,"simulated":radio.simulated})
            started=clock()
            window=MatchWindow(started,policy)
            try:
                gate.begin_transmit(clock(),radio.is_transmitting())
                radio.start_carrier()
                while True:
                    check_cancel()
                    if clock()-started >= policy.maximum_seconds-.000001:
                        result.outcome="timed_out";break
                    sample=radio.sample()
                    if sample.frequency_hz != point.carrier_hz:
                        raise RadioError("Transmit frequency does not match the reviewed point")
                    if sample.transmitting is not True:
                        raise RadioError("Transmit stopped before the matching cycle completed")
                    result.samples.append(asdict(sample))
                    decision=window.observe(sample.at,sample.swr_raw,sample.forward_raw,sample.transmitting)
                    if decision is not Decision.CONTINUE:
                        result.outcome=decision.value;break
                    wait(.2)
            except KeyboardInterrupt:
                result.outcome="aborted";raise
            except Exception as exc:
                result.outcome="error";result.error=str(exc);raise
            finally:
                result.duration_seconds=max(0,clock()-started)
                try:
                    radio.stop_carrier()
                    gate.confirm_off(clock(),radio.is_transmitting())
                except Exception as exc:
                    result.outcome="error";result.error="Stop: "+str(exc);raise
                emit({"event":"point","index":index,"count":len(points),"phase":result.outcome,"frequency_hz":point.carrier_hz,"simulated":radio.simulated})
        report.outcome="completed"
    except KeyboardInterrupt:
        report.outcome="cancelled"
    except Exception as exc:
        report.outcome="error";report.errors.append(str(exc))
    finally:
        if original is not None:
            try:
                radio.stop_carrier()
                if radio.is_transmitting() is not False:
                    raise RadioError("Cannot restore settings without confirmed receive")
                off_interval(clock())
                radio.restore(original)
                report.restored=True
            except Exception as exc:
                report.outcome="error";report.errors.append("Restoration: "+str(exc))
        try: radio.close()
        except Exception as exc:
            report.outcome="error";report.errors.append("Close: "+str(exc))
    return report
