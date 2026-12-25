# Architecture

```mermaid
flowchart LR
  UI[Swift AppKit interface] --> CLI[JSON-lines Python CLI]
  CLI --> Plan[Reviewed schedule]
  CLI --> Sim[Explicit simulator]
  CLI --> Radio[Exclusive CI-V / USB adapter]
  Sim --> Engine[Stationary session engine]
  Radio --> Engine
  Engine --> Reports[JSON / CSV / Markdown]
```

| Component | Files | Contract |
|---|---|---|
| Schedule and transport | tuner.py, radio_io.py | Integer-Hz plan, exclusive serial ownership, addressed bounded replies |
| Session and policy | session.py, policy.py | Five-second valid match, 30-second limit, RX/off-gap interlocks, cancellation/restoration |
| Hardware and watchdog | hardware.py, probe.py | Preflight, CW/power/PTT/keying, independent cutoff and unconditional stop attempts |
| Fixed diagnostic timing | timing.py | Empirical 5.5-second command; no change to production timing |
| Simulator | simulator.py | Virtual time and labelled synthetic readings; no device opens |
| Reports | reports.py | Preserve raw samples, partial failures and requested-versus-measured power distinction |
| CLI | band_tuner.py | JSON events; explicit transmit consent; single-point and band selection contracts |
| Native UI/build | BandTunerApp.swift, build_app.py | Review/progress/Stop, compatible Python discovery, bundled scripts, signed self-check |

Radio lifecycle: snapshot → prepare → confirmed RX/off interval → set/read frequency → start carrier → bounded sampling → stop/confirm RX → next point → restore → close. Frequency changes while keyed and progression after unknown shutdown are forbidden. The single-point adapter refuses a second point or carrier.

Samples include monotonic time, transmit state, actual frequency and raw SWR/PO. JSON retains all samples; CSV and Markdown summarize recorded outcomes. Watts remain absent without calibration. Cancellation and errors preserve partial results and restoration failures.

One process owns the exclusive serial connection. A child watchdog bounds carrier control and attempts key release/PTT-off if the parent disappears. Serial connection setup isolates USB SEND, idles control signals and allows settling without disabling the inhibit safeguard. Diagnostic output must not block shutdown.

The installed app contains its own Python modules and uses a compatible local interpreter. It does not depend on the source checkout or NAS. Reports go to the chosen folder. Startup invokes only plan/capabilities; no radio or network access. Build scratch belongs in temporary storage. No credentials are required or bundled.
