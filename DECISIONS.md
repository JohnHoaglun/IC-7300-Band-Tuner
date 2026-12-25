# Decisions

## Retain inhibit and isolate USB control signals

Context: USB connection settling and SEND/keying assignments affect carrier onset. Options were to disable the existing inhibit safeguard or prepare an idle isolated connection. Retain the safeguard, temporarily isolate USB SEND, idle control signals and allow setup time separately. Restore assignments only after verified idle signals. The five-second setup wait is a chosen preparation interval, not a claimed manufacturer-specified exact inhibit duration.

## Separate empirical diagnostic compensation from production policy

Context: the reference operator observed a shorter carrier than the host control interval. A repeated 5.5-second command was accepted as approximately five seconds or slightly over on the radio. Adopt that setting for the fixed diagnostic only. Do not invent a physical cause or add half a second to SWR stability or maximum-cutoff timers. Production matches depend on five measured seconds of valid samples, not the fixed-hold command duration.

## Ship a compiled interface with standard-library Python backend

Context: native AppKit provides a simple Mac interface while the tested radio/session code uses Python. Bundle the backend scripts and discover a compatible local Python rather than embedding a runtime. This keeps the release small but requires Python 3.10+ on the user's machine; documentation must state that dependency explicitly.

## Publish clean source history and separate app assets

Context: development records include private station notes and results. Publish a clean public main with product documentation; retain private history locally without pushing it. Distribute the signed app ZIP and checksum through GitHub Releases, with source tracked separately. This preserves privacy and gives users a practical download without committing binaries or station reports.
