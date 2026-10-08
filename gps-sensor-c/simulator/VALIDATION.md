# Validation — 2026-10-08

The complete default ride was exercised through the real C parser and encoder on
the Pi, using pseudo-terminal NMEA input and strace instrumentation:

| Measurement | Observed |
|---|---:|
| GPS points fed / received | 432 / 432 |
| Duration | 431.004 s |
| Emission rate | 0.9999997 Hz |
| Peak sampled app RSS | 1.5625 MiB |
| Peak sampled app CPU | 0.9992% of one core |
| App process storage-write bytes | 0 |
| Traced SQLite-file write calls | 0 |
| Changed files in app working directory | None |

Full report: [jamsil-1hz-report.json](../build/monitor-qa/jamsil-1hz-report.json).
These are instrumented measurements for this synthetic run, not hardware field-test
results or a general performance guarantee. No physical GPS receiver was attached.
SQLite application recording remained disabled per the prior project requirement.

The automated tests check the route/table, exact endpoints, stop dwell, NMEA
checksums, real 1 Hz serial replay, zero application disk writes, and preservation
of preexisting files. A separate positive-control Python process writes a temporary
SQLite database and confirms that the trace classifier actually detects writes.
Existing protobuf interoperability and no-file-write tests also pass.

## Monitoring screen verification

The frontend uses static HTML/CSS/SVG served by the Python monitor to avoid adding
a Node/React build to this small C/Pi project. A full-screen Image Gen concept was
created using the built-in tool before frontend implementation. Its brief asked
for a white/teal ARGOS Jamsil monitoring dashboard with run controls, frequency/speed/
stop settings, four app metrics, a route coordinate plot, CPU/RAM timelines, and a
process write-audit table. It explicitly prohibited invented street maps and metrics.

Concept: [concept.png](../build/monitor-qa/concept.png).
Browser captures: [desktop](../build/monitor-qa/desktop.png),
[mobile](../build/monitor-qa/mobile.png). These captures and the full-run report are
retained as monitoring evidence in ignored build storage.

Browser/IAB tools were unavailable, so Playwright used the installed Chromium.
Desktop was checked at the concept's native 1505×1045 viewport; mobile at 390×844.
Full-page captures extend vertically to include the audit details. Both the concept
and final renders were inspected with view_image. Start/Stop, settings, disabled
states, log disclosure and report download work; no browser errors or page-level
horizontal overflow occurred. Cross-origin control and invalid frequency requests
were rejected with 403 and 400 respectively.

| Comparison | Evidence and disposition |
|---|---|
| Layout | Preserved header, settings strip, four open metric groups, 60/40 plot columns, bottom audit table. Mobile stacks plots and retains a horizontally scrollable data table. |
| Typography | Preserved system-sans hierarchy and monospaced numerical metrics. Fixed mobile SVG scaling so chart text remains readable. |
| Palette | White backgrounds, thin gray borders, teal controls/traces, gray monitor series match the concept. |
| Controls and copy | Jamsil title, route codes, Start ride, Stop, Download report, Frequency, Speed, Stop and SQLite mode retained. Removed the concept's decorative gear. SQLite mode is read-only because recording is disabled. |
| Chart integrity | Replaced illustrative concept geometry/axes with the actual cached Jamsil route and measured process data. Outbound and return overlap; this is stated explicitly. |
| Added requested data | Added queue, serial-buffer, protobuf-capacity, file-backed RAM, and system-cache values, plus metric definitions and trace evidence. These intentionally increase page height. |

Above-the-fold copy was checked; additions are measurement scope labels and sampling
status required to interpret the data. Frequency shows an unclipped '1 Hz'. No fake
numeric metrics or static screenshot UI are used. The visual structure was verified
faithfully against the concept with the data-driven and scope-driven deviations
listed above; no known blocking visual or interaction mismatches remain.
