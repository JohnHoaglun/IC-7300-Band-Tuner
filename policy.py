"""Five-second matching and dekeyed inter-test timing policies. No radio IO."""
from dataclasses import dataclass
from enum import Enum
import math

from radio_io import RadioError


@dataclass(frozen=True)
class Policy:
    requested_watts: int = 10
    stable_seconds: float = 5.0
    maximum_seconds: float = 30.0
    minimum_off_seconds: float = 1.0
    maximum_sample_gap: float = 0.5

    def __post_init__(self):
        if self.requested_watts != 10:
            raise RadioError("This reviewed plan requires the 10 W setting")
        values = (self.stable_seconds, self.maximum_seconds,
                  self.minimum_off_seconds, self.maximum_sample_gap)
        if not all(math.isfinite(x) and x > 0 for x in values):
            raise RadioError("Timing values must be finite and positive")
        if self.maximum_seconds > 30 or self.stable_seconds > self.maximum_seconds:
            raise RadioError("Invalid carrier/stability duration")
        if self.minimum_off_seconds < 1:
            raise RadioError("The off interval must be at least one second")


class Decision(Enum):
    CONTINUE = "continue"
    MATCHED = "matched"
    TIMED_OUT = "timed_out"


class MatchWindow:
    def __init__(self, started_at, policy=Policy()):
        if not math.isfinite(started_at):
            raise RadioError("Invalid start timestamp")
        self.started_at = started_at
        self.policy = policy
        self.last_at = None
        self.low_since = None

    def observe(self, now, swr_raw, forward_raw, transmitting):
        if not math.isfinite(now) or now < self.started_at:
            raise RadioError("Invalid sample timestamp")
        if self.last_at is not None and now < self.last_at:
            raise RadioError("Sample clock moved backward")
        if now - self.started_at >= self.policy.maximum_seconds:
            return Decision.TIMED_OUT
        if self.last_at is not None and now - self.last_at > self.policy.maximum_sample_gap:
            self.low_since = None
        self.last_at = now
        valid = (transmitting is True and isinstance(swr_raw, int)
                 and isinstance(forward_raw, int) and 0 <= swr_raw <= 255
                 and 0 < forward_raw <= 255)
        # Icom's documented raw value 48 corresponds to SWR 1.5:1.
        if not valid or swr_raw >= 48:
            self.low_since = None
            return Decision.CONTINUE
        if self.low_since is None:
            self.low_since = now
        if now - self.low_since >= self.policy.stable_seconds:
            return Decision.MATCHED
        return Decision.CONTINUE


class InterTestGate:
    """Require one second of confirmed RX before frequency changes or TX."""
    def __init__(self, policy=Policy()):
        self.policy = policy
        self.off_since = None
        self.keyed = False
        self.frequency_verified = False

    def confirm_off(self, now, transmitting):
        if transmitting is not False or not math.isfinite(now):
            raise RadioError("Receive state was not confirmed")
        self.off_since = now
        self.keyed = False
        self.frequency_verified = False

    def allow_frequency_change(self, now, transmitting):
        if self.keyed or self.off_since is None or transmitting is not False:
            raise RadioError("Frequency changes require confirmed receive state")
        if not math.isfinite(now) or now - self.off_since < self.policy.minimum_off_seconds:
            raise RadioError("One-second receive interval has not elapsed")

    def confirm_frequency(self, now, expected_hz, actual_hz, transmitting):
        self.allow_frequency_change(now, transmitting)
        if expected_hz != actual_hz:
            raise RadioError("Frequency readback mismatch")
        self.frequency_verified = True

    def begin_transmit(self, now, transmitting):
        if not math.isfinite(now):
            raise RadioError("Invalid transmit timestamp")
        self.allow_frequency_change(now, transmitting)
        if not self.frequency_verified:
            raise RadioError("Frequency has not been verified")
        if now - self.off_since < self.policy.minimum_off_seconds:
            raise RadioError("One-second receive interval has not elapsed")
        self.keyed = True
