"""Weekly check of the City of San Jose's official camera list. Standard library only.

Reads the city's public GIS layer "Speed Safety Cameras" (the data behind the city's
camera map), saves a snapshot in monitor/, and compares it with cameras.json.
If the city's list differs (a camera added, removed, or more than MOVE_METERS away),
it writes a proposed cameras.json for a pull request. Never edits cameras.json itself.

(The city's web pages refuse requests from GitHub's servers, so the official
GIS data service is used instead; it is published for public use.)
"""
import hashlib, json, math, os, re, sys, urllib.parse, urllib.request
from datetime import datetime, timezone
from pathlib import Path

LAYER = "https://geo.sanjoseca.gov/server/rest/services/DOT/DOT_TrafficSignalsParkingOpsLayers/MapServer/26"
MAP_PAGE = "https://www.sanjoseca.gov/your-government/departments-offices/transportation/projects/speed-cameras-project"
MOVE_METERS = 50          # ignore smaller differences (the app alerts from 150-400 m away)
MATCH_METERS = 800        # a city camera this close to one of ours (same type) is the same site
FAIL_ALERT_AFTER = 2      # consecutive failed weeks before emailing about it
ROOT = Path("monitor")
SNAPSHOT = ROOT / "city-cameras.json"
STATE = ROOT / "state.json"
REPORT = ROOT / "report.md"
UA = "SJSpeedCamAlerts-weekly-check/2.0 (+https://github.com/sjspeedcamalerts/sj-speed-cams-data)"


def fetch_json(url, timeout=30):
    req = urllib.request.Request(url, headers={"User-Agent": UA, "Accept": "application/json"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.loads(r.read().decode("utf-8"))


def city_cameras():
    query = urllib.parse.urlencode({"where": "1=1", "outFields": "*", "outSR": "4326",
                                    "returnGeometry": "true", "f": "json"})
    data = fetch_json(f"{LAYER}/query?{query}")
    if "error" in data:
        raise ValueError(f"city data service error: {data['error']}")
    cams = []
    for f in data.get("features", []):
        a, g = f.get("attributes", {}), f.get("geometry") or {}
        if g.get("x") is None or g.get("y") is None:
            continue
        kind = (a.get("CAMERATYPE") or "").lower()
        cams.append({
            "cityId": str(a.get("ENTERPRISEID") or a.get("OBJECTID")),
            "type": "redLight" if "red" in kind else "speed",
            "location": (a.get("LOCATION") or a.get("NAME") or "(no name)").strip(),
            "direction": (a.get("TRAVELDIRECTION") or "").strip(),
            "district": a.get("COUNCILDISTRICT"),
            "latitude": round(float(g["y"]), 5),
            "longitude": round(float(g["x"]), 5),
        })
    if len(cams) < 5:
        raise ValueError(f"city data came back with only {len(cams)} cameras (possibly an outage)")
    return sorted(cams, key=lambda c: c["cityId"])


def meters(a_lat, a_lon, b_lat, b_lon):
    p1, p2 = math.radians(a_lat), math.radians(b_lat)
    dp, dl = p2 - p1, math.radians(b_lon - a_lon)
    h = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2 * 6371000 * math.asin(math.sqrt(h))


def validation_problem(feed):
    """Same rules the app uses before accepting a list."""
    cams = feed.get("cameras", [])
    if not cams:
        return "it has no cameras"
    if len({c["id"] for c in cams}) != len(cams):
        return "two cameras share an id"
    for c in cams:
        if not (37.10 <= c["latitude"] <= 37.50 and -122.10 <= c["longitude"] <= -121.60):
            return f"{c['id']} is outside the San Jose area"
    return None


def new_camera(city, new_id):
    parts = re.split(r"\s+(?:near|at|&|and|/|@)\s+", city["location"], maxsplit=1, flags=re.I)
    district = city["district"] if isinstance(city["district"], int) else 0
    return {"id": new_id, "type": city["type"],
            "street": parts[0].strip(), "crossStreet": parts[1].strip() if len(parts) > 1 else "(check name)",
            "district": district,
            "direction": city["direction"] or ("Unknown" if city["type"] == "redLight" else "NB/SB"),
            "speedLimit": None,
            "latitude": city["latitude"], "longitude": city["longitude"]}


def propose(city, feed, today):
    """Match the city's cameras to ours and return (proposed feed or None, notes)."""
    ours = [dict(c) for c in feed["cameras"]]
    pairs = sorted(((meters(o["latitude"], o["longitude"], c["latitude"], c["longitude"]), i, j)
                    for i, o in enumerate(ours) for j, c in enumerate(city)
                    if o.get("type", "speed") == c["type"]), key=lambda t: t[0])
    used_o, used_c, matched = set(), set(), []
    for d, i, j in pairs:  # closest pairs first, one-to-one
        if d > MATCH_METERS:
            break
        if i in used_o or j in used_c:
            continue
        used_o.add(i); used_c.add(j); matched.append((d, i, j))

    notes = []
    for d, i, j in sorted(matched, key=lambda t: ours[t[1]]["id"]):
        o, c = ours[i], city[j]
        if d > MOVE_METERS:
            notes.append(f"Moved **{o['id']}** ({o['street']} / {o['crossStreet']}) about {d:.0f} m "
                         f"to the city's location for \"{c['location']}\".")
            o["latitude"], o["longitude"] = c["latitude"], c["longitude"]

    removed = [ours[i] for i in range(len(ours)) if i not in used_o]
    for o in removed:
        notes.append(f"Removed **{o['id']}** ({o['street']} / {o['crossStreet']}): the city's list has no "
                     f"{'red light' if o.get('type') == 'redLight' else 'speed'} camera near it.")
    kept = [o for i, o in enumerate(ours) if i in used_o]

    n = 0
    for j, c in enumerate(city):
        if j in used_c:
            continue
        n += 1
        entry = new_camera(c, f"auto-{today.replace('-', '')}-{n}")
        kept.append(entry)
        check = "speed limit" if c["type"] == "speed" else "street names"
        notes.append(f"Added **{entry['id']}**: {'red light' if c['type'] == 'redLight' else 'speed'} camera "
                     f"\"{c['location']}\" ({c['direction'] or 'direction unknown'}) at {c['latitude']}, "
                     f"{c['longitude']}. Check: the {check} isn't in the city's data.")

    if not notes:
        return None, []
    proposed = dict(feed, version=today, cameras=kept)
    problem = validation_problem(proposed)
    if problem:
        return None, notes + [f"**Not proposed:** the edited list would fail the app's safety check ({problem})."]
    if len(removed) > max(3, len(ours) // 4):
        return None, notes + ["**Not proposed:** more than a quarter of the cameras would be removed, "
                              "which looks like a problem with the city's data. Please look at the city's map."]
    return proposed, notes


def set_output(key, value):
    path = os.environ.get("GITHUB_OUTPUT")
    if path:
        with open(path, "a") as f:
            f.write(f"{key}={value}\n")
    print(f"{key}={value}")


def main():
    ROOT.mkdir(parents=True, exist_ok=True)
    REPORT.unlink(missing_ok=True)  # never leave last week's report behind
    state = json.loads(STATE.read_text()) if STATE.exists() else {}
    state.setdefault("failures", 0)
    if not isinstance(state["failures"], int):  # older format
        state["failures"] = 0
    state.pop("pages", None)
    now = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC")
    out_dir = Path(os.environ.get("RUNNER_TEMP", "/tmp"))
    proposal_file = out_dir / "proposed-cameras.json"
    proposal_file.unlink(missing_ok=True)
    state["last_run"] = now

    try:
        city = city_cameras()
    except Exception as e:
        state["failures"] += 1
        n = state["failures"]
        STATE.write_text(json.dumps(state, indent=2) + "\n")
        print(f"FAILED reading the city's camera data: {e} (failure #{n})")
        # The workflow's last step turns the run red. Don't exit with an error here: the count in
        # state.json has to be committed first, or "two weeks in a row" would never be reached.
        set_output("read_failed", "true")
        if n == FAIL_ALERT_AFTER or (n > FAIL_ALERT_AFTER and n % 4 == 0):  # then remind monthly
            REPORT.write_text("\n".join([
                f"Weekly check run {now}.", "",
                "## Couldn't read the city's camera list",
                f"It failed {n} weeks in a row: `{e}`", "",
                f"The app keeps using the current list. You can check the city's map yourself: {MAP_PAGE}", "",
                "_Close this issue once you've read it._"]) + "\n")
            set_output("notify", "true")
            set_output("proposal", "false")
            set_output("title", f"Weekly camera check couldn't read the city's list ({now[:10]})")
        else:
            set_output("notify", "false")
        return

    state["failures"] = 0
    old_city = SNAPSHOT.read_text() if SNAPSHOT.exists() else None
    new_city = json.dumps(city, indent=1) + "\n"
    SNAPSHOT.write_text(new_city)
    feed = json.loads(Path("cameras.json").read_text())
    proposal, notes = propose(city, feed, now[:10])
    print(f"{now}: city lists {len(city)} cameras; we have {len(feed['cameras'])}; {len(notes)} differences")

    # Don't re-open the same proposal every week after it was closed without merging.
    digest = hashlib.sha256(json.dumps(proposal["cameras"] if proposal else notes, sort_keys=True).encode()).hexdigest()
    already = state.get("last_proposal") == digest
    state["last_proposal"] = digest if notes else None
    STATE.write_text(json.dumps(state, indent=2) + "\n")

    if not notes or already:
        print("no changes" if not notes else "same differences as last time; not proposing again")
        set_output("notify", "false")
        return

    lines = [f"Weekly check run {now}. The city's official camera list has {len(city)} cameras; "
             f"the app's list has {len(feed['cameras'])}.", ""]
    if proposal:
        proposal_file.write_text(json.dumps(proposal, indent=2, ensure_ascii=False) + "\n")
        lines += ["## Proposed update — click **Merge** to publish it",
                  "Nothing is live until you merge. Merging updates `cameras.json`; users' apps pick it up within about 6 hours.",
                  "If something looks wrong, close this without merging. It won't be proposed again unless the city's list changes.", ""]
    lines += ["### What's different from the city's list", *[f"- {n}" for n in notes], "",
              f"City map: {MAP_PAGE}", ""]
    if not proposal:
        lines.append("_Close this issue once you've reviewed it._")
    REPORT.write_text("\n".join(lines) + "\n")
    set_output("notify", "true")
    set_output("proposal", "true" if proposal else "false")
    title = "Camera list update ready — review and merge" if proposal else "City camera list changed — review needed"
    set_output("title", f"{title} ({now[:10]})")


if __name__ == "__main__":
    sys.exit(main())
