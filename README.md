# POTA Activation Plugin for Ragtime

A [Ragtime](https://github.com/baitisj/ragtime) plugin that logs and activates a POTA (Parks on the Air) entity:
It grabs the Ragtime location, lists the nearest POTA parks, and keeps a
per-park QSO log with a 10-contact activation goal.

## What it does

- Shows the nearest POTA parks (from the fancy CSV, refreshed when it is
  stale) with per-park activation progress (`3/10`, or `Activated` once a
  park reaches 10 contacts).
- The operator can click a park row in the nearest-parks table (a single
  click, or a double-click) to make it the current park. The current
  park's count shows in the status line, e.g. `POTA: Not Activated (3/10)`
  or `POTA: Activated · 10 contacts`.
- "Log QSO" (the menu) adds a contact to the log. Entries are unique per
  callsign per park per UTC day: the same callsign at a different park is
  allowed, the same callsign at the same park is rejected for that UTC day.
- Contacts log with the date, call, freq and SNR(RST) columns filled in from the
  station state when it can be read (dial for freq, gear path SNR for RST
  sent, heard-station SNR for RST rcvd); anything unknown is left empty.
- "Export ADIF" writes one ADIF file per park in the log (e.g.
  `20261128_US-TEST1_AG7EW.adi`), then clears the log.
