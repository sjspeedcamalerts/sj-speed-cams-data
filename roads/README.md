# Road data for SJ Speed Cam Alerts

`roads.json` is the exact road file bundled in the SJ Speed Cam Alerts iPhone app (from version 1.1). For each camera it holds the road the camera is on, one line per direction of travel, in driving order, about 2,400 ft each side of the camera's map spot. The app uses it to alert drivers only on the camera's road, heading toward it.

## Source and licence
- Road shapes: © OpenStreetMap contributors, https://www.openstreetmap.org/copyright
- This file is made available under the Open Database License (ODbL) 1.0: https://opendatacommons.org/licenses/odbl/1-0/
- Map data fetched December 24, 2026. Camera points come from `cameras.json` in this repository (version 2026-12-21).

## Format
- `sites`: keyed by camera id (as in `cameras.json`).
  - `lat`, `lon`: the camera's map spot.
  - `approaches`: lines of `[lat, lon]` points in driving order. `spot` is the index of the point nearest the map spot. `heading` is the direction of travel there, when known.
  - `corridorFt`, `note`: present where a site needs a wider match or has a remark.
