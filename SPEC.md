# IC-7300 Band Tuner specification

## Outcome

Populate SGC SG-237 automatic tuner memories by applying RF at a reviewed set of IC-7300 carrier frequencies. Provide a native Mac interface, explicit simulation, supervised live controls and auditable reports. The external tuner receives no software commands.

## Requirements

- Fixed 85-point schedule: eight points on each of 160/80/40/30/20/17/15/12/10/6 m, lower edge plus 10 kHz through upper edge minus 10 kHz, plus five familiar 60 m frequencies. Operators review authorization and occupancy themselves; the schedule is not a regulatory engine.
- Requested 10 W on every point; never increase drive to counter foldback. Raw meter readings are not calibrated watts or ERP.
- Select and verify CW, power control and frequency before each carrier. Keep the internal tuner off.
- Stay at one frequency while transmitting. Stop after five contiguous seconds of valid positive-power SWR below 1.5:1 or the 30-second limit. Receive-state, zero-power, stale or wrong-frequency samples cannot establish a match.
- Confirm receive and wait at least one second before changing frequency. Stop on unknown state or failed verification.
- Save and restore relevant controls after completion, cancellation or error. Attempt dekey and emergency receive even when telemetry fails. Provide a visible Stop action and partial reports.
- Opening the app must not open a serial device or transmit. Explicit user actions/CLI consent are required for radio operations. Simulation never accesses devices.
- Provide fixed-carrier diagnostics, single-point verification of the selected band's first point, band-selected runs, and labelled JSON/CSV/Markdown reports.
- macOS 13+, compatible Python 3.10+; source builds use host architecture. No network service, credentials or background agent is required.

## Validation and limits

The reference station accepted a 5.5-second command for approximately five observed seconds in the fixed diagnostic only. Production stability and cutoff remain five and 30 seconds. One-point and full-plan backend validation passed; the real full plan recorded 79 matches and six timeouts with saved-state restoration. Native GUI interaction has not been exhaustively hardware-tested. Other stations require their own setup verification.
