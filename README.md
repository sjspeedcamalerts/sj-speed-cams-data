# sj-speed-cams-data (public)

Public data for the SJ Speed Cam Alerts iPhone app.

- `cameras.json`: the camera list the app downloads. **Only edited by hand.**
- `privacy.md`: privacy policy (published with GitHub Pages for the App Store listing).
- `.github/workflows/check-city-cameras.yml`: weekly check of the City of San José camera pages.

## How the weekly check works
Every Monday morning it reads the city's speed camera and red light camera pages, plus the pins on any Google map embedded in them, and compares them with last week.

- **Map pins added, moved or removed** → it opens a **pull request** with the edited `cameras.json` (new version date, cameras added/moved/removed) and a plain-English list of what changed. GitHub emails it to sjspeedcamalerts@gmail.com. **To approve, tap the "Tap here to review and merge this update" link at the top of the email** — it opens that exact update (in the GitHub iPhone app if installed); scroll down and tap **Merge pull request**, then **Confirm merge**. To reject, click Close. Nothing goes live until you merge.
- **Only page text changed, or the site couldn't be reached two weeks in a row** → it opens an **issue** (also emailed). Paste it into Claude and say "update the camera list", or ignore it if it's nothing.
- A proposal is only made when every page and map was read successfully, and only if the edited list passes the same safety check the app uses (no empty list, no duplicate IDs, nothing outside San José). New cameras get IDs like `auto-20270118-1`; anything it couldn't read from the map (speed limit, direction, district) is called out in the email so you can glance at it before merging.

It never commits to `cameras.json` on `main` by itself. Each run saves a small snapshot commit in `monitor/`, which also stops GitHub from switching the schedule off after 60 days of inactivity.

**One-time setting** (Friday): Settings › Actions › General › Workflow permissions › tick **"Allow GitHub Actions to create and approve pull requests"**.

Run it any time: **Actions › Weekly city camera check › Run workflow**.

## Editing the camera list by hand
1. Edit `cameras.json` here on GitHub (pencil icon).
2. Change `"version"` to today's date, for example `"2027-01-15"`. Lists with an older version are ignored.
3. Each camera needs: `id` (unique), `type` (`speed` or `redLight`), `street`, `crossStreet`, `district`, `direction`, `speedLimit` (number, or `null` for red light), `latitude`, `longitude`.
4. Commit. The app checks for a new list at launch and when it's reopened, at most every 6 hours (GitHub's file cache can add a few minutes). It rejects a list that's empty, has duplicate IDs or has points outside San José, and keeps the previous list.
