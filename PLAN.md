# Delivery plan

## Scope and ownership

Maintain the reviewed schedule, fixed-frequency radio lifecycle, truthful reports and native Mac interface. Work is sequential because the CLI/UI contracts, release manifest and version share one owner. Independent verification commands may run together; no concurrent edits or hardware sessions.

| Order | Scope | Dependencies and stop conditions |
|---|---|---|
| 1 | Preserve private development history locally; prepare clean public main | Stop on unexpected files or private material in public content |
| 2 | Public GUI/CLI usability fixes | Selected-band verification selects the correct global point; diagnostics omit unsupported band arguments; no RF-engine change |
| 3 | README and release app | Strict tests, signed bundle self-check, simulation, privacy scan and test/code cap must pass |
| 4 | Public repository and release | Push main and release tag only; ZIP/checksum verified; no private-history push |
| 5 | Verify remote content and update private project note | Record actual URLs and installed-versus-release versions accurately |

## Invariants

No automatic transmit or device access on startup. No frequency changes while keyed. Five measured seconds of valid low SWR, a 30-second maximum and one-second confirmed-RX gap remain independent of the fixed diagnostic adjustment. Never substitute requested power for measured power. Stop on hardware uncertainty and retain partial results. Release preparation involves no RF, screen capture or installed-app replacement.

## Verification

Run Python tests with warnings as errors, both module import orders with device opens forbidden, an 85-point labelled simulation, native selected-band argument checks, signed-bundle verification and archive extraction/self-check. Measure hand-maintained test/production lines before committing. Source and app assets must exclude station reports, research and private development history.

## README application screenshot

The user requested an application screen capture in the public README. Work is sequential because capture, image inspection and the README reference depend on each other. Open the existing released app normally, capture only its window, inspect the result for readability/private content, add the asset and README reference, verify and push. No radio action or installed-app replacement. Stop if screen capture is unavailable or the intended window cannot be isolated.
