# sj-speed-cams-data (public)

Public data for the SJ Speed Cam Alerts iPhone app.

- `cameras.json`: the camera list the app downloads. **Only edited by hand.**
- `privacy.md`: privacy policy (published with GitHub Pages for the App Store listing).
- `.github/workflows/check-city-cameras.yml`: weekly check against the City of San Jose's official camera list.

## How the weekly check works
Every Monday morning (about 7:17 AM Pacific) it reads the city's official camera list, the public GIS data behind the city's camera map ("Speed Safety Cameras" layer on geo.sanjoseca.gov), and compares it with `cameras.json`. (The city's web pages refuse requests from GitHub's servers, so the data service is used instead.)

- **A camera added, removed, or more than 50 m from the city's location** → it opens a **pull request** with the edited `cameras.json` (new version date) and a plain-English list of what changed. GitHub emails it to sjspeedcamalerts@gmail.com. **To approve, tap the "Tap here to review and merge this update" link at the top of the email**, scroll down and tap **Merge pull request**, then **Confirm merge**. To reject, tap **Close pull request**; the same changes won't be proposed again unless the city's list changes. Nothing goes live until you merge.
- **The city's data couldn't be read** (a timeout, for example) → the run shows as **failed** in the Actions tab, and the app keeps using the current list. If it happens **two weeks in a row**, it also opens an **issue** (emailed), then reminds about once a month. To try again sooner, use **Run workflow**, not **Re-run jobs**.
- A proposal must pass the same safety check the app uses (no empty list, no duplicate IDs, nothing outside San Jose), and it is held back if it would remove more than a quarter of the cameras. New cameras get IDs like `auto-20270118-1`; the city's data has no speed limits, so a new speed camera's limit is called out in the email for you to fill in.

It never commits to `cameras.json` on `main` by itself. Each run saves a small snapshot commit in `monitor/`, which also stops GitHub from switching the schedule off after 60 days of inactivity.

Run it any time: **Actions › Weekly city camera check › Run workflow**.

## Editing the camera list by hand
1. Edit `cameras.json` here on GitHub (pencil icon).
2. Change `"version"` to today's date, for example `"2027-01-15"`. Lists with an older version are ignored.
3. Each camera needs: `id` (unique), `type` (`speed` or `redLight`), `street`, `crossStreet`, `district`, `direction`, `speedLimit` (number, or `null` for red light), `latitude`, `longitude`.
4. Commit. The app checks for a new list at launch and when it's reopened, at most every 6 hours (GitHub's file cache can add a few minutes). It rejects a list that's empty, has duplicate IDs or has points outside San Jose, and keeps the previous list.
