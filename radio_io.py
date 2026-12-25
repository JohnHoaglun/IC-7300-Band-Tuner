"""Exclusive macOS serial IO and a read-only IC-7300 CI-V client."""

import copy
import fcntl
import os
import select
import subprocess
import termios
import time

class RadioError(Exception):
    """An operation failed; success must not be reported."""


def bcd(value):
    if not 0 <= value <= 99:
        raise RadioError("BCD value outside 00–99")
    return (value // 10) * 16 + value % 10


def unbcd(value):
    if value >> 4 > 9 or value & 15 > 9:
        raise RadioError("Radio returned invalid BCD")
    return (value >> 4) * 10 + (value & 15)


def assert_port_free(port):
    alias = "/dev/tty." + port[len("/dev/cu."):]
    result = subprocess.run(
        ["/usr/sbin/lsof", "-Fp", port, alias], capture_output=True, text=True,
        timeout=5, check=False)
    if result.returncode not in (0, 1) or result.stderr.strip():
        raise RadioError("Cannot reliably determine serial-port ownership")
    owners = {int(line[1:]) for line in result.stdout.splitlines()
              if line.startswith("p") and line[1:].isdigit()}
    if owners - {os.getpid()}:
        raise RadioError("Serial port is in use; close the other radio application first")


class SerialPort:
    """Bounded serial IO; never explicitly manipulates RTS or DTR."""

    def __init__(self, port, baud):
        self.port, self.baud = port, baud
        self.fd = None
        self.original = None

    def __enter__(self):
        if not self.port.startswith("/dev/cu.") or "/" in self.port[len("/dev/cu."):]:
            raise RadioError("Use a macOS /dev/cu. serial port")
        assert_port_free(self.port)
        try:
            self.fd = os.open(self.port, os.O_RDWR | os.O_NOCTTY | os.O_NONBLOCK)
            fcntl.ioctl(self.fd, termios.TIOCEXCL)
            assert_port_free(self.port)
            self.original = termios.tcgetattr(self.fd)
            attrs = copy.deepcopy(self.original)
            attrs[0] = attrs[1] = attrs[3] = 0
            attrs[2] &= ~(termios.CSIZE | termios.PARENB | termios.CSTOPB | termios.CRTSCTS)
            attrs[2] |= termios.CS8 | termios.CLOCAL | termios.CREAD
            attrs[4] = attrs[5] = getattr(termios, "B" + str(self.baud))
            attrs[6][termios.VMIN] = attrs[6][termios.VTIME] = 0
            termios.tcsetattr(self.fd, termios.TCSANOW, attrs)
            termios.tcflush(self.fd, termios.TCIFLUSH)
            return self
        except BaseException:
            self.close()
            raise

    def close(self):
        if self.fd is not None:
            try:
                if self.original is not None:
                    termios.tcsetattr(self.fd, termios.TCSANOW, self.original)
            finally:
                os.close(self.fd)
                self.fd = None

    def __exit__(self, *_):
        self.close()

    def send(self, data):
        deadline = time.monotonic() + 2
        while data:
            remaining = deadline - time.monotonic()
            if remaining <= 0 or not select.select([], [self.fd], [], remaining)[1]:
                raise RadioError("Timed out sending a command")
            count = os.write(self.fd, data)
            if count <= 0:
                raise RadioError("Serial write did not advance")
            data = data[count:]

    def receive(self, timeout):
        if not select.select([self.fd], [], [], max(0, timeout))[0]:
            return b""
        return os.read(self.fd, 4096)


READ_COMMANDS = frozenset(bytes.fromhex(x) for x in (
    "19 00", "03", "04", "14 0a", "15 11", "15 12", "1c 00", "1c 01", "0f",
    "1a 06", "1a 05 00 78", "1a 05 00 79", "1a 05 00 80", "16 47", "21 01", "21 02", "1c 03", "1a 05 01 97"))


class ReadOnlyCIV:
    def __init__(self, transport):
        self.transport = transport

    def read(self, payload):
        if payload not in READ_COMMANDS:
            raise RadioError("Command is not an approved read-only preflight query")
        outgoing = bytes.fromhex("fe fe 94 e0") + payload + b"\xfd"
        self.transport.send(outgoing)
        end = time.monotonic() + 2
        buffer = b""
        while time.monotonic() < end:
            buffer += self.transport.receive(end - time.monotonic())
            if len(buffer) > 65536:
                raise RadioError("Excessive serial input")
            while b"\xfd" in buffer:
                frame, buffer = buffer.split(b"\xfd", 1)
                start = frame.rfind(b"\xfe\xfe")
                if start < 0:
                    continue
                frame = frame[start:] + b"\xfd"
                if frame == outgoing or frame[:4] != bytes.fromhex("fe fe e0 94"):
                    continue
                data = frame[4:-1]
                if data == b"\xfa":
                    raise RadioError("Radio rejected the preflight query")
                if not data.startswith(payload):
                    raise RadioError("Unexpected addressed preflight response")
                return data[len(payload):]
        raise RadioError("No valid preflight response; echo alone is not a reply")

    def identify(self):
        if self.read(bytes.fromhex("19 00")) != b"\x94":
            raise RadioError("The responding radio is not an IC-7300")
