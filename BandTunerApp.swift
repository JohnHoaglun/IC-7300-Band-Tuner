import Cocoa

func pythonURL() throws -> URL {
    for path in ["/opt/homebrew/bin/python3", "/usr/local/bin/python3", "/usr/bin/python3"] {
        guard FileManager.default.isExecutableFile(atPath: path) else { continue }
        let check = Process(); check.executableURL = URL(fileURLWithPath: path)
        check.arguments = ["-c", "import sys; sys.exit(0 if sys.version_info >= (3,10) else 1)"]
        check.standardOutput = FileHandle.nullDevice; check.standardError = FileHandle.nullDevice
        do { try check.run(); check.waitUntilExit(); if check.terminationStatus == 0 { return URL(fileURLWithPath: path) } } catch { continue }
    }
    throw NSError(domain: "BandTuner", code: 1, userInfo: [NSLocalizedDescriptionKey: "Install Python 3.10 or newer, then reopen this app."])
}

func commandArguments(_ action: String, folder: URL, band: String?, port: String, pointIndex: Int) -> [String] {
    var result = [action, "--report-dir", folder.path]
    if (action == "simulate" || action == "run"), let band = band, band != "All bands" { result += ["--band", band] }
    if action != "simulate" { result += ["--port", port, "--allow-transmit"] }
    if action == "verify-point" { result += ["--point-index", String(pointIndex)] }
    return result
}

func firstPointIndex(_ points: [[String: Any]], band: String?) -> Int? {
    points.firstIndex { point in band == nil || band == "All bands" || point["band"] as? String == band }.map { $0 + 1 }
}

func backendProcess(_ arguments: [String], _ pipe: Pipe) throws -> Process {
    guard let resources = Bundle.main.resourceURL else {
        throw NSError(domain: "BandTuner", code: 2, userInfo: [NSLocalizedDescriptionKey: "Application resources are missing."])
    }
    let process = Process()
    process.executableURL = try pythonURL()
    process.arguments = ["-W", "error", resources.appendingPathComponent("band_tuner.py").path] + arguments
    var environment = ProcessInfo.processInfo.environment
    environment["PYTHONDONTWRITEBYTECODE"] = "1"
    process.environment = environment
    process.standardOutput = pipe
    process.standardError = pipe
    return process
}

func capture(_ arguments: [String]) throws -> [String: Any] {
    let pipe = Pipe()
    let process = try backendProcess(arguments, pipe)
    try process.run()
    let data = pipe.fileHandleForReading.readDataToEndOfFile()
    process.waitUntilExit()
    guard process.terminationStatus == 0, let result = try JSONSerialization.jsonObject(with: data) as? [String: Any] else {
        throw NSError(domain: "BandTuner", code: 3, userInfo: [NSLocalizedDescriptionKey: "The backend check failed."])
    }
    return result
}

final class AppDelegate: NSObject, NSApplicationDelegate, NSTableViewDataSource, NSTableViewDelegate {
    var window: NSWindow!
    let bands = NSPopUpButton()
    let table = NSTableView()
    let status = NSTextField(labelWithString: "Loading the reviewed frequency plan…")
    let notice = NSTextField(wrappingLabelWithString: "Hardware support was tested on a reference station. Select your permitted band and verify your own setup before live tuning. Simulation does not access the radio.")
    let folderLabel = NSTextField(labelWithString: "Choose a folder for reports.")
    let serial = NSTextField(string: "")
    let simulate = NSButton(title: "Run Simulation", target: nil, action: nil)
    let live = NSButton(title: "Start Live Tuning", target: nil, action: nil)
    let stop = NSButton(title: "Stop", target: nil, action: nil)
    let diagnostic = NSButton(title: "Test ~5s Carrier…", target: nil, action: nil)
    let verifyPoint = NSButton(title: "Verify First Point…", target: nil, action: nil)
    let openReport = NSButton(title: "Open Report", target: nil, action: nil)
    let log = NSTextView()
    var points: [[String: Any]] = []
    var reportFolder: URL?
    var lastReport: URL?
    var process: Process?
    var liveReady = false
    var quitting = false
    var stopping = false
    var lastOutcome: String?
    var verificationPointIndex = 1
    var filtered: [[String: Any]] {
        guard let band = bands.titleOfSelectedItem, band != "All bands" else { return points }
        return points.filter { $0["band"] as? String == band }
    }

    func applicationDidFinishLaunching(_ notification: Notification) {
        let menu = NSMenu()
        let item = NSMenuItem(); menu.addItem(item)
        let appMenu = NSMenu(); item.submenu = appMenu
        appMenu.addItem(withTitle: "Quit IC-7300 Band Tuner", action: #selector(NSApplication.terminate(_:)), keyEquivalent: "q")
        NSApp.mainMenu = menu
        window = NSWindow(contentRect: NSRect(x: 0, y: 0, width: 940, height: 800), styleMask: [.titled, .closable, .miniaturizable, .resizable], backing: .buffered, defer: false)
        window.title = "IC-7300 Band Tuner"
        window.minSize = NSSize(width: 900, height: 780)
        let stack = NSStackView(); stack.orientation = .vertical; stack.alignment = .leading; stack.spacing = 12
        stack.translatesAutoresizingMaskIntoConstraints = false
        window.contentView!.addSubview(stack)
        NSLayoutConstraint.activate([
            stack.leadingAnchor.constraint(equalTo: window.contentView!.leadingAnchor, constant: 20),
            stack.trailingAnchor.constraint(equalTo: window.contentView!.trailingAnchor, constant: -20),
            stack.topAnchor.constraint(equalTo: window.contentView!.topAnchor, constant: 20),
            stack.bottomAnchor.constraint(equalTo: window.contentView!.bottomAnchor, constant: -20)
        ])
        let title = NSTextField(labelWithString: "IC-7300 Band Tuner")
        title.font = .systemFont(ofSize: 25, weight: .semibold); stack.addArrangedSubview(title)
        notice.textColor = .secondaryLabelColor; stack.addArrangedSubview(notice)
        status.font = .systemFont(ofSize: 14, weight: .medium); stack.addArrangedSubview(status)
        bands.addItem(withTitle: "All bands"); bands.target = self; bands.action = #selector(changeBand)
        bands.setAccessibilityLabel("Band selection")
        let selection = NSStackView(views: [NSTextField(labelWithString: "Reviewed points:"), bands])
        selection.spacing = 10; stack.addArrangedSubview(selection)
        for (id, title, width) in [("band", "Band", 100.0), ("frequency", "Carrier, MHz", 190.0), ("power", "Requested setting", 180.0)] {
            let column = NSTableColumn(identifier: NSUserInterfaceItemIdentifier(id)); column.title = title; column.width = width; table.addTableColumn(column)
        }
        table.dataSource = self; table.delegate = self; table.rowHeight = 23
        let planScroll = NSScrollView(); planScroll.documentView = table; planScroll.hasVerticalScroller = true; planScroll.borderType = .bezelBorder
        stack.addArrangedSubview(planScroll)
        planScroll.heightAnchor.constraint(greaterThanOrEqualToConstant: 210).isActive = true
        planScroll.widthAnchor.constraint(equalTo: stack.widthAnchor).isActive = true
        let choose = NSButton(title: "Choose Report Folder…", target: self, action: #selector(chooseFolder))
        let folderRow = NSStackView(views: [choose, folderLabel]); folderRow.spacing = 10; stack.addArrangedSubview(folderRow)
        serial.placeholderString = "USB serial port — required for radio test or tuning"
        serial.isEnabled = false; serial.widthAnchor.constraint(equalToConstant: 480).isActive = true
        stack.addArrangedSubview(serial)
        simulate.target = self; simulate.action = #selector(startSimulation)
        live.target = self; live.action = #selector(startLive)
        stop.target = self; stop.action = #selector(stopRun)
        diagnostic.target = self; diagnostic.action = #selector(startDiagnostic)
        verifyPoint.target = self; verifyPoint.action = #selector(startPointCheck)
        openReport.target = self; openReport.action = #selector(showReport)
        let actions = NSStackView(views: [simulate, diagnostic, verifyPoint, live, stop, openReport]); actions.spacing = 10; stack.addArrangedSubview(actions)
        log.isEditable = false; log.font = .monospacedSystemFont(ofSize: 11, weight: .regular)
        let logScroll = NSScrollView(); logScroll.documentView = log; logScroll.hasVerticalScroller = true; logScroll.borderType = .bezelBorder
        stack.addArrangedSubview(logScroll)
        logScroll.heightAnchor.constraint(equalToConstant: 125).isActive = true
        logScroll.widthAnchor.constraint(equalTo: stack.widthAnchor).isActive = true
        updateButtons(); window.center(); window.makeKeyAndOrderFront(nil); NSApp.activate(ignoringOtherApps: true)
        DispatchQueue.global(qos: .userInitiated).async {
            do {
                let plan = try capture(["plan"])
                let capabilities = try capture(["capabilities"])
                DispatchQueue.main.async {
                    self.points = plan["points"] as? [[String: Any]] ?? []
                    var seen = Set<String>()
                    for point in self.points {
                        if let band = point["band"] as? String, seen.insert(band).inserted { self.bands.addItem(withTitle: band) }
                    }
                    self.liveReady = capabilities["live_ready"] as? Bool ?? false
                    self.serial.isEnabled = true
                    self.changeBand(); self.updateButtons()
                }
            } catch { DispatchQueue.main.async { self.status.stringValue = error.localizedDescription } }
        }
    }
    func updateButtons() {
        let idle = process == nil
        simulate.isEnabled = idle && reportFolder != nil && !points.isEmpty
        live.isEnabled = idle && liveReady && reportFolder != nil
        diagnostic.isEnabled = idle && reportFolder != nil && !points.isEmpty
        verifyPoint.isEnabled = idle && reportFolder != nil && !points.isEmpty
        stop.isEnabled = !idle && !stopping; openReport.isEnabled = lastReport != nil; bands.isEnabled = idle
    }
    @objc func changeBand() { table.reloadData(); status.stringValue = "\(filtered.count) reviewed points · 10 W requested · 5 seconds of low SWR · 30-second maximum" }
    @objc func chooseFolder() {
        let panel = NSOpenPanel(); panel.canChooseDirectories = true; panel.canChooseFiles = false; panel.canCreateDirectories = true
        if panel.runModal() == .OK, let url = panel.url { reportFolder = url; folderLabel.stringValue = url.lastPathComponent; updateButtons() }
    }
    @objc func startDiagnostic() {
        let alert = NSAlert()
        alert.messageText = "Run the accepted fixed-carrier test?"
        alert.informativeText = "Command 5.5 seconds for the accepted approximately five-second observed hold, at the current frequency and requested 10 W. A countdown precedes transmit; Stop cancels and settings are restored."
        alert.addButton(withTitle: "Run Test"); alert.addButton(withTitle: "Cancel")
        if alert.runModal() == .alertFirstButtonReturn { start("diagnostic") }
    }
    @objc func startPointCheck() {
        guard let index = firstPointIndex(points, band: bands.titleOfSelectedItem),
              let hz = points[index - 1]["carrier_hz"] as? Int else { return }
        verificationPointIndex = index
        let alert = NSAlert()
        alert.messageText = String(format: "Verify one reviewed point at %.6f MHz?", Double(hz)/1e6)
        alert.informativeText = "Requested 10 W. Hold one frequency until SWR stays below 1.5:1 for five seconds, or stop at 30 seconds. Check the radio power setting. Then return to receive and restore the original settings. No second point will run."
        alert.addButton(withTitle: "Run One Point"); alert.addButton(withTitle: "Cancel")
        if alert.runModal() == .alertFirstButtonReturn { start("verify-point") }
    }
    @objc func startSimulation() { start("simulate") }
    @objc func startLive() { if liveReady { start("run") } }
    @objc func stopRun() {
        guard !stopping else { return }
        stopping = true; updateButtons()
        status.stringValue = "Stopping and saving the partial report…"; process?.interrupt()
    }
    @objc func showReport() { if let url = lastReport { NSWorkspace.shared.open(url) } }
    func start(_ action: String) {
        guard process == nil, let folder = reportFolder else { return }
        if action != "simulate" && serial.stringValue.trimmingCharacters(in: .whitespaces).isEmpty { status.stringValue = "Choose a USB serial port first."; return }
        let arguments = commandArguments(action, folder: folder, band: bands.titleOfSelectedItem,
                                         port: serial.stringValue, pointIndex: verificationPointIndex)
        do {
            let pipe = Pipe(); let job = try backendProcess(arguments, pipe)
            process = job; stopping = false; lastOutcome = nil; log.string = ""; updateButtons()
            status.stringValue = action == "simulate" ? "SIMULATION — no radio access" : "Preparing reviewed live points…"
            try job.run()
            DispatchQueue.global(qos: .userInitiated).async {
                var pending = Data()
                while true {
                    let chunk = pipe.fileHandleForReading.availableData
                    if chunk.isEmpty { break }
                    pending.append(chunk)
                    while let index = pending.firstIndex(of: 10) {
                        let line = pending.prefix(upTo: index); pending.removeSubrange(...index)
                        if let object = try? JSONSerialization.jsonObject(with: Data(line)) as? [String: Any] {
                            DispatchQueue.main.async { self.handle(object) }
                        }
                    }
                }
                job.waitUntilExit()
                DispatchQueue.main.async {
                    self.process = nil; self.updateButtons()
                    if self.lastOutcome == nil { self.status.stringValue = "The run stopped before a report was returned." }
                    if self.quitting { NSApp.reply(toApplicationShouldTerminate: true) }
                }
            }
        } catch { process = nil; updateButtons(); status.stringValue = error.localizedDescription }
    }
    func handle(_ event: [String: Any]) {
        switch event["event"] as? String {
        case "point":
            let index = event["index"] as? Int ?? 0, count = event["count"] as? Int ?? 0
            let hz = event["frequency_hz"] as? Int ?? 0, phase = event["phase"] as? String ?? ""
            let message = String(format: "%d/%d · %.6f MHz · %@", index, count, Double(hz)/1e6, phase)
            status.stringValue = message; log.string += message + "\n"; log.scrollToEndOfDocument(nil)
        case "result":
            let outcome = event["outcome"] as? String ?? "error"; lastOutcome = outcome
            let simulated = event["simulated"] as? Bool ?? false
            status.stringValue = "\(simulated ? "Simulation" : "Run") \(outcome). Report saved."
            if let checked = event["verification_passed"] as? Bool { status.stringValue = checked ? "One-point check passed; settings restored. Report saved." : "One-point check did not pass. Review its report." }
            if let reports = event["reports"] as? [String: String], let path = reports["md"] { lastReport = URL(fileURLWithPath: path) }
        case "diagnostic":
            switch event["phase"] as? String {
            case "countdown": status.stringValue = "RF OFF — starts in \(event["remaining"] as? Int ?? 0) seconds"
            case "transmitting": status.stringValue = String(format: "TX %.1f / %.1f commanded seconds", event["elapsed"] as? Double ?? 0, event["requested_hold_seconds"] as? Double ?? 5.5)
            case "receive": status.stringValue = "Receive — original settings restored"
            default: status.stringValue = "Preparing — RF OFF"
            }
        case "diagnostic_result":
            lastOutcome = event["outcome"] as? String ?? "error"
            status.stringValue = event["restored"] as? Bool == true ? "Diagnostic finished — settings restored; physical duration awaits your observation" : "Diagnostic failed — check the radio"
            if let path = event["report"] as? String { lastReport = URL(fileURLWithPath: path) }
        case "error": lastOutcome = "error"; status.stringValue = event["message"] as? String ?? "Run failed."
        default: break
        }
    }
    func numberOfRows(in tableView: NSTableView) -> Int { filtered.count }
    func tableView(_ tableView: NSTableView, viewFor tableColumn: NSTableColumn?, row: Int) -> NSView? {
        let point = filtered[row]; let text: String
        switch tableColumn?.identifier.rawValue {
        case "band": text = point["band"] as? String ?? ""
        case "frequency": text = String(format: "%.6f", Double(point["carrier_hz"] as? Int ?? 0)/1e6)
        default: text = "10 W"
        }
        return NSTextField(labelWithString: text)
    }
    func applicationShouldTerminate(_ sender: NSApplication) -> NSApplication.TerminateReply {
        if process != nil { quitting = true; if !stopping { stopRun() }; return .terminateLater }
        return .terminateNow
    }
    func applicationShouldTerminateAfterLastWindowClosed(_ sender: NSApplication) -> Bool { true }
}

final class DiagnosticDelegate: NSObject, NSApplicationDelegate, NSWindowDelegate {
    var window: NSWindow!
    let phase = NSTextField(labelWithString: "Preparing — RF OFF")
    let detail = NSTextField(wrappingLabelWithString: "One 5.5-second command for approximately five observed seconds, at the current frequency and requested 10 W.")
    var job: Process?
    var stopButton: NSButton!
    var stopping = false
    var quitting = false
    var outcomeReceived = false
    func argument(_ name: String) -> String? {
        guard let index = CommandLine.arguments.firstIndex(of: name), index + 1 < CommandLine.arguments.count else { return nil }
        return CommandLine.arguments[index + 1]
    }
    func applicationDidFinishLaunching(_ notification: Notification) {
        window = NSWindow(contentRect: NSRect(x: 0, y: 0, width: 650, height: 270), styleMask: [.titled, .closable], backing: .buffered, defer: false)
        window.title = "IC-7300 — single accepted carrier test"; window.delegate = self
        phase.font = .monospacedDigitSystemFont(ofSize: 31, weight: .semibold)
        phase.alignment = .center
        detail.alignment = .center
        stopButton = NSButton(title: "Stop and Restore", target: self, action: #selector(stop))
        let stack = NSStackView(views: [phase, detail, stopButton]); stack.orientation = .vertical; stack.spacing = 24
        stack.translatesAutoresizingMaskIntoConstraints = false
        window.contentView!.addSubview(stack)
        NSLayoutConstraint.activate([stack.leadingAnchor.constraint(equalTo: window.contentView!.leadingAnchor, constant: 22), stack.trailingAnchor.constraint(equalTo: window.contentView!.trailingAnchor, constant: -22), stack.centerYAnchor.constraint(equalTo: window.contentView!.centerYAnchor)])
        window.center(); window.makeKeyAndOrderFront(nil); NSApp.activate(ignoringOtherApps: true)
        DispatchQueue.main.asyncAfter(deadline: .now() + 1) { self.start() }
    }
    func start() {
        guard !stopping, job == nil else { return }
        guard let port = argument("--port"), let folder = argument("--report-dir") else { phase.stringValue = "No test — arguments missing"; stopButton.isEnabled = false; return }
        do {
            let pipe = Pipe()
            let process = try backendProcess(["diagnostic", "--port", port, "--report-dir", folder, "--allow-transmit"], pipe)
            job = process; try process.run()
            DispatchQueue.global(qos: .userInitiated).async {
                var pending = Data()
                while true {
                    let chunk = pipe.fileHandleForReading.availableData
                    if chunk.isEmpty { break }
                    pending.append(chunk)
                    while let index = pending.firstIndex(of: 10) {
                        let line = pending.prefix(upTo: index); pending.removeSubrange(...index)
                        if let event = try? JSONSerialization.jsonObject(with: Data(line)) as? [String: Any] {
                            DispatchQueue.main.async { self.handle(event) }
                        }
                    }
                }
                process.waitUntilExit()
                DispatchQueue.main.async {
                    self.job = nil; self.stopButton.isEnabled = false
                    if !self.outcomeReceived { self.phase.stringValue = "Test failed — check radio" }
                    if self.quitting { NSApp.reply(toApplicationShouldTerminate: true) }
                }
            }
        } catch { job = nil; phase.stringValue = "No test — launch failed"; detail.stringValue = error.localizedDescription; stopButton.isEnabled = false }
    }
    func handle(_ event: [String: Any]) {
        switch event["event"] as? String {
        case "diagnostic":
            switch event["phase"] as? String {
            case "countdown":
                phase.stringValue = "RF OFF — starts in \(event["remaining"] as? Int ?? 0)"
                if let hz = event["frequency_hz"] as? Int { detail.stringValue = String(format: "Current frequency: %.6f MHz · Requested 10 W · Watch the radio now", Double(hz)/1e6) }
            case "transmitting":
                phase.textColor = .systemRed
                phase.stringValue = String(format: "TX %.1f / %.1f commanded s", event["elapsed"] as? Double ?? 0, event["requested_hold_seconds"] as? Double ?? 5.5)
            case "receive": phase.textColor = .systemGreen; phase.stringValue = "Receive — restored"
            default: phase.stringValue = "Preparing — RF OFF"
            }
        case "diagnostic_result":
            outcomeReceived = true
            if event["restored"] as? Bool == true {
                phase.textColor = .systemGreen; phase.stringValue = "Receive — restored"
                detail.stringValue = "Test finished. Physical carrier duration still needs your observation. No repeat will run."
            } else {
                phase.textColor = .systemRed; phase.stringValue = "Check radio — test failed"
                detail.stringValue = event["failure"] as? String ?? "Restoration was not confirmed."
            }
        case "error": outcomeReceived = true; phase.textColor = .systemRed; phase.stringValue = "No test — blocked"; detail.stringValue = event["message"] as? String ?? "Diagnostic rejected."
        default: break
        }
    }
    @objc func stop() {
        guard !stopping else { return }
        stopping = true; stopButton.isEnabled = false
        if job == nil { phase.stringValue = "Cancelled — RF OFF"; return }
        phase.stringValue = "Stopping and restoring…"; job?.interrupt()
    }
    func windowShouldClose(_ sender: NSWindow) -> Bool { if job != nil { stop(); return false }; return true }
    func applicationShouldTerminate(_ sender: NSApplication) -> NSApplication.TerminateReply {
        if job != nil { quitting = true; stop(); return .terminateLater }; return .terminateNow
    }
    func applicationShouldTerminateAfterLastWindowClosed(_ sender: NSApplication) -> Bool { true }
}

if CommandLine.arguments.contains("--self-check") {
    do {
        let plan = try capture(["plan"]), capabilities = try capture(["capabilities"])
        guard let points = plan["points"] as? [[String: Any]], points.count == 85,
              points.allSatisfy({ $0["requested_watts"] as? Int == 10 }),
              capabilities["live_ready"] as? Bool == (capabilities["readiness"] as? [String: Bool] ?? [:]).values.allSatisfy({ $0 }),
              capabilities["fixed_hold_command_seconds"] as? Double == 5.5,
              capabilities["stable_seconds"] as? Double == 5,
              capabilities["maximum_seconds"] as? Double == 30 else { throw NSError(domain: "BandTuner", code: 4) }
        let folder = FileManager.default.temporaryDirectory
        let verify = commandArguments("verify-point", folder: folder, band: "6 m", port: "not-opened", pointIndex: 78)
        let diagnostic = commandArguments("diagnostic", folder: folder, band: "6 m", port: "not-opened", pointIndex: 78)
        guard firstPointIndex(points, band: "6 m") == 78,
              !verify.contains("--band"), verify.last == "78", !diagnostic.contains("--band"),
              commandArguments("run", folder: folder, band: "6 m", port: "not-opened", pointIndex: 78).contains("--band") else {
            throw NSError(domain: "BandTuner", code: 5)
        }
        print("Bundle self-check passed: 85 points, selected-band GUI/CLI contracts, compatible Python and consistent readiness; no radio access.")
        exit(0)
    } catch { fputs("Bundle self-check failed: \(error.localizedDescription)\n", stderr); exit(1) }
}
let app = NSApplication.shared
let delegate: NSApplicationDelegate = CommandLine.arguments.contains("--authorized-diagnostic") ? DiagnosticDelegate() : AppDelegate()
app.delegate = delegate
app.setActivationPolicy(.regular)
app.run()
