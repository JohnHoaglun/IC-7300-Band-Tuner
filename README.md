# IC-7300 Band Tuner

A Mac app that helps populate an **SGC SG-237 automatic antenna tuner's memories** using an Icom IC-7300 connected over USB. The SG-237 tunes automatically when RF is applied; the app controls the radio and records the results.

[Download the Mac app](https://github.com/JohnHoaglun/IC-7300-Band-Tuner/releases/latest) · [IC-7300 Clock companion project](https://github.com/JohnHoaglun/IC-7300-Clock)

![IC-7300 Band Tuner app showing the reviewed frequency plan and controls](assets/ic-7300-band-tuner.png)

*App v0.0.14 on the initial review screen, before choosing a report folder or connecting to the radio.*

## Requirements and installation

- Apple Silicon Mac, macOS 13 or newer. The prebuilt download is arm64.
- **Python 3.10 or newer**, installed at `/opt/homebrew/bin/python3`, `/usr/local/bin/python3` or `/usr/bin/python3`. Installers are available from [Python.org](https://www.python.org/downloads/macos/).
- IC-7300, USB cable, working USB serial driver/port, and an appropriate external tuner/antenna.

Download the app ZIP from Releases, expand it and drag **IC-7300 Band Tuner.app** into Applications. The interface is compiled Swift/AppKit; its Python backend is bundled, but the Python interpreter is not. The installed app runs from its own bundle without the source checkout.

The download is ad-hoc signed and **not Apple notarized**. macOS may block the first launch; follow [Apple's instructions for opening an app from an identified source you trust](https://support.apple.com/en-us/102445). Do not disable system protection globally. `SHA256SUMS` accompanies each release.

## Set up the radio

Connect the USB serial port and close other applications using it, such as RUMlogNG. This version expects CI-V address **94h**, **19200 baud**, and the **internal tuner, split, RIT, XIT, USB CW keying and USB RTTY keying initially OFF**. It temporarily configures USB keying and restores the saved controls afterward. The radio's USB connection inhibit safeguard remains enabled if already enabled.

Find the actual serial device, typically `/dev/cu.SLAB_USBtoUART`; enter your own device path in the app. For radio settings, consult the [Icom advanced manual](https://www.icomuk.co.uk/files/icom/PDF/advancedManuals/IC-7300_ENG_FM_12.pdf).

## Use it

1. Open the app, choose a report folder and select a permitted band. Review every displayed carrier frequency. **All bands** includes all 85 points.
2. Run **Simulation** first. It uses no radio and labels its reports as simulated.
3. With your station ready, use **Test ~5s Carrier…** at your current frequency. After confirmation/countdown, it commands a 5.5-second hold at the nominal 10 W setting. Approximately five seconds was accepted on the development station; this empirical adjustment is confined to this diagnostic.
4. Use **Verify First Point…** to test just the first point of the selected band and inspect its report and restoration result.
5. Click **Start Live Tuning** for the reviewed selection. Stay at the radio; **Stop** cancels, dekeys and saves partial results. **Open Report** opens the saved Markdown report.

Each point uses CW at a **requested 10 W** setting. It stays on one frequency until valid SWR remains below **1.5:1 for five measured seconds**, or reaches the **30-second cutoff**. It stops, confirms receive and waits at least one second before changing frequency. It never transmits while sweeping frequencies or increases drive to compensate for foldback. Completion, cancellation and errors all attempt receive and saved-state restoration; check the report and radio after an error.

The fixed, U.S.-oriented schedule has eight equally spaced points per ordinary band, from 10 kHz above the lower edge to 10 kHz below the upper edge, plus five familiar 60 m frequencies. It does **not** determine your country's rules, license privileges, channel permissions, occupancy or identification requirements. Nominal transmitter power is not an ERP measurement; 60 m permissions and radiated-power limits require particular attention. Select only frequencies you may use.

## Reports and validation

Each run saves JSON samples plus CSV and Markdown summaries. Requested power and raw forward-power readings remain separate; calibrated actual watts are left unmeasured. A timeout is recorded rather than called a match.

Development validation completed all 85 real points: **79 matched, six timed out, no failed/aborted points**, with receive and saved settings restored. That run exercised the packaged backend, not every native GUI button. Release checks also exercise selected-band GUI/CLI argument contracts. Reference-station readiness flags do not certify another station; verify your own setup first.

## Run or build from source

Python uses only the standard library; no pip packages are needed.

```sh
git clone https://github.com/JohnHoaglun/IC-7300-Band-Tuner.git
cd IC-7300-Band-Tuner
python3 band_tuner.py plan
python3 band_tuner.py simulate --band "20 m" --report-dir /tmp/band-tuner-reports
python3 -W error -m unittest -v
```

For a Mac app build, install Apple's Xcode Command Line Tools, then choose a **new** output path:

```sh
python3 build_app.py --output "/private/tmp/band-tuner-build/IC-7300 Band Tuner.app"
```

The builder compiles for the host architecture, ad-hoc signs, verifies and self-checks the bundle. It never installs or transmits. `VERSION` is the canonical release version. See [SPEC.md](SPEC.md) and [ARCHITECTURE.md](ARCHITECTURE.md) for the control contract and limitations.
