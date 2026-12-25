"""Explicit in-memory radio model. Never imports or opens a serial device."""
from session import Sample
from radio_io import RadioError


class VirtualClock:
    def __init__(self): self.now=0.0
    def __call__(self): return self.now
    def sleep(self,seconds): self.now+=max(0,seconds)


class SimulatedRadio:
    simulated=True
    def __init__(self,clock,scenario="matched"):
        self.clock=clock;self.scenario=scenario;self.tx=False
        self.frequency=7074000;self.started=0;self.stopped=clock()
        self.calls=[];self.reads=0
    def snapshot(self): return {"frequency":self.frequency,"transmitting":False}
    def prepare(self): self.calls.append(("prepare",self.clock()))
    def is_transmitting(self): return self.tx
    def set_frequency(self,hz):
        if self.tx or self.clock()-self.stopped < 1:
            raise RadioError("Simulation detected frequency change before the RX gap")
        self.frequency=hz;self.calls.append(("frequency",self.clock(),hz));return hz
    def start_carrier(self):
        if self.tx: raise RadioError("Simulation already transmitting")
        self.tx=True;self.started=self.clock();self.calls.append(("on",self.clock()))
    def sample(self):
        self.reads+=1
        if self.scenario=="disconnect" and self.reads>=3:
            raise RadioError("Simulated connection failure")
        elapsed=self.clock()-self.started
        swr=80 if self.scenario=="timeout" or elapsed<.6 else 20
        power=0 if self.scenario=="zero-power" else (30 if elapsed<.6 else 60)
        frequency=self.frequency+(1000 if self.scenario=="wrong-frequency" else 0)
        return Sample(self.clock(),self.tx,frequency,swr,power)
    def stop_carrier(self):
        if self.tx:
            self.tx=False;self.stopped=self.clock();self.calls.append(("off",self.clock()))
    def restore(self,original):
        if self.tx: raise RadioError("Cannot restore while transmitting")
        self.frequency=original["frequency"];self.calls.append(("restore",self.clock()))
    def close(self): self.calls.append(("close",self.clock()))
