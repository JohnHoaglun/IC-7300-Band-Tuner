# Tasks

## Completed

- [x] Reviewed 85-point schedule, exclusive serial transport and read-only preflight.
- [x] CW/power verification, bounded keying/watchdog, receive/off-gap interlocks and saved-state restoration.
- [x] Five-second measured low-SWR stability, cancellation and truthful partial reports.
- [x] Explicit simulator, JSON-lines CLI and native Mac interface.
- [x] Reference-station fixed diagnostic acceptance, one-point check and real 85-point backend run.
- [x] Public GUI fixes: compatible Python selection and first-point/argument handling for selected bands.
- [x] Clean public documentation; private station records/history excluded.

## Release verification and publication

- [x] Strict tests, import orders, full simulation and native bundle self-check.
- [x] Verify extracted app ZIP, architecture, checksum and test/code ratio.
- [ ] Commit clean public main; create public repository and push main only.
- [ ] Publish app release and verify remote source/assets.
- [ ] Update private project note with repository/download links.

## Limits

The full hardware validation used the packaged backend; native GUI buttons were not used for that run. Other operators must verify their own stations. No further RF, capture or installed-app replacement is part of publication.

Release checks: 43 tests passed; 85 simulated points; extracted arm64 bundle signature/self-check passed; hand-maintained tests/production 545/1530 lines (35.6%).
