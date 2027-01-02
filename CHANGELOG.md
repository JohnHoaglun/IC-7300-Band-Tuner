# Changelog

Canonical version: `VERSION`. Earlier development history remains private.

## 0.0.15

- Add a real application-window screenshot to the public README. Documentation-only update; downloadable app remains at the preceding release.

## 0.0.14

- Publish the first public source release and verified Apple Silicon Mac app ZIP/checksum with setup, operation, simulation and build instructions.
- Fix selected-band single-point verification to choose that band's first reviewed point.
- Keep unsupported band arguments out of fixed-carrier and single-point CLI actions.
- Select only a compatible Python 3.10+ interpreter and clarify reference-station versus user-station validation.
- Retain the hardware-tested RF engine, five-second SWR stability, 30-second cutoff and saved-state restoration.
- Reference validation: 85 real points, 79 matched and six timed out; no failed/aborted points, receive and settings restored. Full run used the packaged backend rather than native GUI-button automation.

- 0.0.16 — Added the shared Gitleaks check for pushes and pull requests.

- 0.0.17 — Added applicable dependency, container, or language-specific static checks through the shared hardening workflow.
