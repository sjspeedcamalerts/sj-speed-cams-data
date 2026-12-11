"""Weekly check of City of San José camera pages. Standard library only.

Saves a cleaned text snapshot of each page (plus the placemarks of any embedded
Google My Maps map) in monitor/, compares with last week, and writes
monitor/report.md when something changed. Never edits cameras.json.
"""
import difflib, hashlib, json, os, re, sys, urllib.request
from datetime import datetime, timezone
from html.parser import HTMLParser
from pathlib import Path

PAGES = {
    "speed-camera-page": "https://www.sanjoseca.gov/your-government/departments-offices/transportation/projects/speed-cameras-project",
    "red-light-camera-page": "https://www.sanjoseca.gov/your-government/departments-offices/transportation/projects/red-light-running-camera-system",
}
FAIL_ALERT_AFTER = 2          # consecutive failed weeks before emailing about it
MAX_DIFF_LINES = 150
ROOT = Path("monitor")
SNAP = ROOT / "snapshots"
STATE = ROOT / "state.json"
REPORT = ROOT / "report.md"
UA = "Mozilla/5.0 (compatible; SJSpeedCamAlerts-weekly-check/1.0; +mailto:sjspeedcamalerts@gmail.com)"

# Lines that change on every visit and would cause false alarms.
NOISE = re.compile(r"(©|copyright|\bloading\b|cookie|javascript|skip to main|sign in|log in|"
                   r"translate|^\s*(search|menu|home|share|print|email)\s*$)", re.I)


class TextExtractor(HTMLParser):
    SKIP = {"script", "style", "noscript", "svg", "head", "nav", "footer", "header", "form", "select"}
    BLOCK = {"p", "div", "li", "tr", "br", "h1", "h2", "h3", "h4", "h5", "h6", "td", "th", "section", "article"}

    def __init__(self):
        super().__init__()
        self.depth = 0
        self.parts = []

    def handle_starttag(self, tag, attrs):
        if tag in self.SKIP:
            self.depth += 1
        elif tag in self.BLOCK:
            self.parts.append("\n")

    def handle_endtag(self, tag):
        if tag in self.SKIP and self.depth:
            self.depth -= 1
        elif tag in self.BLOCK:
            self.parts.append("\n")

    def handle_data(self, data):
        if not self.depth:
            self.parts.append(data)


def fetch(url, timeout=30):
    req = urllib.request.Request(url, headers={"User-Agent": UA, "Accept": "text/html,application/xml,*/*"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return r.read().decode("utf-8", errors="replace")


def clean_text(html):
    p = TextExtractor()
    p.feed(html)
    lines = []
    for line in "".join(p.parts).splitlines():
        line = re.sub(r"\s+", " ", line).strip()
        if len(line) < 3 or NOISE.search(line):
            continue
        if not lines or lines[-1] != line:
            lines.append(line)
    return "\n".join(lines) + "\n"


def strip_cdata(text):
    return re.sub(r"<!\[CDATA\[|\]\]>|<[^>]+>", " ", text or "").strip()


def parse_pins(kml, mid):
    """Pins from a Google My Maps KML file, with the layer (folder) each one is in."""
    pins = []
    folders = re.findall(r"<Folder>(.*?)</Folder>", kml, re.S) or [kml]
    for folder in folders:
        layer = re.search(r"<name>(.*?)</name>", folder, re.S)
        layer = strip_cdata(layer.group(1)) if layer and folder is not kml else ""
        for pm in re.findall(r"<Placemark>(.*?)</Placemark>", folder, re.S):
            name = re.search(r"<name>(.*?)</name>", pm, re.S)
            desc = re.search(r"<description>(.*?)</description>", pm, re.S)
            coords = re.search(r"<coordinates>\s*([-\d.]+),([-\d.]+)", pm)
            if not coords:
                continue
            pins.append({"map": mid, "layer": layer,
                         "name": strip_cdata(name.group(1)) if name else "(unnamed)",
                         "desc": re.sub(r"\s+", " ", strip_cdata(desc.group(1)))[:300] if desc else "",
                         "lat": round(float(coords.group(2)), 5), "lon": round(float(coords.group(1)), 5)})
    return pins


def map_pins(html):
    """All pins from any Google My Maps map embedded in the page."""
    mids = sorted(set(re.findall(r"google\.com/maps/d/[^\"'\s]*?[?&]mid=([A-Za-z0-9_\-]+)", html)))
    pins, errors = [], []
    for mid in mids:
        try:
            pins += parse_pins(fetch(f"https://www.google.com/maps/d/kml?mid={mid}&forcekml=1"), mid)
        except Exception as e:
            errors.append(f"[map {mid}: could not download ({e.__class__.__name__})]")
    return pins, errors


# ---------- Proposed camera list (opened as a pull request; never merged automatically) ----------

def meters(a_lat, a_lon, b_lat, b_lon):
    import math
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
            return f"{c['id']} is outside the San José area"
    return None


def new_camera_from_pin(pin, new_id):
    blob = f"{pin['layer']} {pin['name']} {pin['desc']}"
    parts = re.split(r"\s+(?:&|and|at|near|/|@)\s+", pin["name"], maxsplit=1, flags=re.I)
    limit = re.search(r"\b(\d{2})\s*mph", blob, re.I)
    direction = re.search(r"\b([NSEW]B(?:\s*/\s*[NSEW]B)?)\b", blob)
    district = re.search(r"District\s*(\d{1,2})", blob, re.I)
    is_red = re.search(r"red[\s-]*light", blob, re.I) is not None
    return {"id": new_id, "type": "redLight" if is_red else "speed",
            "street": parts[0].strip(), "crossStreet": parts[1].strip() if len(parts) > 1 else "(check name)",
            "district": int(district.group(1)) if district else 0,
            "direction": direction.group(1).replace(" ", "") if direction else ("Unknown" if is_red else "NB/SB"),
            "speedLimit": None if is_red else (int(limit.group(1)) if limit else None),
            "latitude": pin["lat"], "longitude": pin["lon"]}


def propose_camera_list(old_pins, new_pins, feed, today):
    """Turn map-pin changes into an edited copy of cameras.json, plus plain-English notes."""
    if old_pins is None:
        return None, []
    key = lambda p: (p["map"], p["layer"], p["name"], p["lat"], p["lon"])
    old_keys, new_keys = {key(p) for p in old_pins}, {key(p) for p in new_pins}
    removed = [p for p in old_pins if key(p) not in new_keys]
    added = [p for p in new_pins if key(p) not in old_keys]

    # Same name, nearby, in both lists = the pin moved.
    moves = []
    for r in list(removed):
        match = next((a for a in added if a["name"] == r["name"] and a["layer"] == r["layer"]
                      and meters(r["lat"], r["lon"], a["lat"], a["lon"]) < 600), None)
        if match:
            moves.append((r, match)); removed.remove(r); added.remove(match)

    cams = [dict(c) for c in feed["cameras"]]
    notes = []

    def nearest(lat, lon):
        best = min(cams, key=lambda c: meters(lat, lon, c["latitude"], c["longitude"]), default=None)
        return (best, meters(lat, lon, best["latitude"], best["longitude"])) if best else (None, 1e9)

    for old, new in moves:
        cam, d = nearest(old["lat"], old["lon"])
        moved = meters(old["lat"], old["lon"], new["lat"], new["lon"])
        if cam and d < 150 and moved > 25:
            cam["latitude"], cam["longitude"] = new["lat"], new["lon"]
            notes.append(f"Moved **{cam['id']}** ({cam['street']} / {cam['crossStreet']}) about {moved:.0f} m, to match the city map pin \"{new['name']}\".")
        elif moved > 25:
            notes.append(f"City pin \"{new['name']}\" moved {moved:.0f} m, but no camera in the list is near it. Not changed.")

    for pin in removed:
        cam, d = nearest(pin["lat"], pin["lon"])
        if cam and d < 150:
            cams.remove(cam)
            notes.append(f"Removed **{cam['id']}** ({cam['street']} / {cam['crossStreet']}): its pin \"{pin['name']}\" is gone from the city map.")
        else:
            notes.append(f"City pin \"{pin['name']}\" was removed, but no camera in the list matched it. Not changed.")

    n = 0
    for pin in added:
        cam, d = nearest(pin["lat"], pin["lon"])
        if cam and d < 120:
            notes.append(f"New city pin \"{pin['name']}\" is already in the list as **{cam['id']}**. Not changed.")
            continue
        n += 1
        entry = new_camera_from_pin(pin, f"auto-{today.replace('-', '')}-{n}")
        cams.append(entry)
        guessed = [f for f in ("speedLimit", "direction", "district") if entry[f] in (None, 0, "Unknown")]
        extra = f" Check: {', '.join(guessed)} couldn't be read from the map." if guessed else ""
        notes.append(f"Added **{entry['id']}**: {entry['type']} camera, {entry['street']} / {entry['crossStreet']} "
                     f"at {entry['latitude']}, {entry['longitude']}.{extra}")

    if cams == feed["cameras"]:
        return None, notes
    proposed = dict(feed, version=today, cameras=cams)
    problem = validation_problem(proposed)
    if problem:
        notes.append(f"**Not proposed:** the edited list would fail the app's safety check ({problem}).")
        return None, notes
    return proposed, notes


def set_output(key, value):
    path = os.environ.get("GITHUB_OUTPUT")
    if path:
        with open(path, "a") as f:
            f.write(f"{key}={value}\n")
    print(f"{key}={value}")


def main():
    SNAP.mkdir(parents=True, exist_ok=True)
    REPORT.unlink(missing_ok=True)  # never leave last week's report behind
    state = json.loads(STATE.read_text()) if STATE.exists() else {"failures": {}, "pages": {}}
    now = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC")
    changes, failures, first_run = [], [], []
    all_pins, maps_ok, pages_ok = [], True, True

    for name, url in PAGES.items():
        snap_file = SNAP / f"{name}.txt"
        try:
            html = fetch(url)
            text = clean_text(html)
            pins, pin_errors = map_pins(html)
            lines = sorted(f"[map {p['map']}] {p['layer']} | {p['name']} @ {p['lat']:.5f}, {p['lon']:.5f}" for p in pins)
            if lines or pin_errors:
                text += "\n--- Embedded map placemarks ---\n" + "\n".join(lines + pin_errors) + "\n"
            all_pins.extend(pins)
            maps_ok = maps_ok and not pin_errors
            if len(text) < 200:
                raise ValueError("page came back nearly empty (possibly blocked)")
        except Exception as e:
            n = state["failures"].get(name, 0) + 1
            state["failures"][name] = n
            print(f"FAILED {name}: {e} (failure #{n})")
            pages_ok = False
            if n == FAIL_ALERT_AFTER or (n > FAIL_ALERT_AFTER and n % 4 == 0):  # remind monthly
                failures.append((name, url, str(e), n))
            continue

        state["failures"][name] = 0
        old = snap_file.read_text() if snap_file.exists() else None
        digest = hashlib.sha256(text.encode()).hexdigest()
        state["pages"][name] = {"url": url, "sha256": digest, "checked": now}
        if old is None:
            first_run.append(name)
        elif old != text:
            diff = list(difflib.unified_diff(old.splitlines(), text.splitlines(),
                                             "last week", "this week", lineterm="", n=1))
            changes.append((name, url, diff))
        snap_file.write_text(text)

    state["last_run"] = now
    STATE.write_text(json.dumps(state, indent=2) + "\n")

    # Pin changes -> proposed cameras.json (only when every page and map was read; no partial guesses).
    proposal, notes = None, []
    pins_file = ROOT / "pins.json"
    if pages_ok and maps_ok:
        unique = {json.dumps(p, sort_keys=True): p for p in all_pins}
        all_pins = sorted(unique.values(), key=lambda p: (p["map"], p["layer"], p["name"], p["lat"], p["lon"]))
        old_pins = json.loads(pins_file.read_text()) if pins_file.exists() else None
        feed = json.loads(Path("cameras.json").read_text())
        proposal, notes = propose_camera_list(old_pins, all_pins, feed, now[:10])
        pins_file.write_text(json.dumps(all_pins, indent=1) + "\n")
    out_dir = Path(os.environ.get("RUNNER_TEMP", "/tmp"))
    proposal_file = out_dir / "proposed-cameras.json"
    proposal_file.unlink(missing_ok=True)
    if proposal:
        proposal_file.write_text(json.dumps(proposal, indent=2) + "\n")

    if not changes and not failures and not notes:
        msg = "first snapshot saved" if first_run else "no changes"
        print(f"{now}: {msg}")
        set_output("notify", "false")
        return

    lines = [f"Weekly check run {now}.", ""]
    if proposal:
        lines += ["## Proposed update — click **Merge** to publish it",
                  "Nothing is live until you merge. Merging updates `cameras.json`; users' apps pick it up within about 6 hours.",
                  "If something looks wrong, close this without merging, or edit `cameras.json` on this branch first.", ""]
    if notes:
        lines += ["### What the city map changed", *[f"- {n}" for n in notes], ""]
    if changes:
        lines += ["## Page text that changed", ""]
        if not proposal:
            lines += ["**Nothing in the app was changed.** The map pins didn't change, so there's no ready-made update. "
                      "If this text means cameras were added, moved or removed, paste this email into Claude and say "
                      "\"update the camera list\" — or edit `cameras.json` yourself and set `\"version\"` to today's date.", ""]
        for name, url, diff in changes:
            shown = diff[:MAX_DIFF_LINES]
            lines += [f"### {name}", url, "", "```diff", *shown, "```"]
            if len(diff) > MAX_DIFF_LINES:
                lines.append(f"_…{len(diff) - MAX_DIFF_LINES} more lines; see monitor/snapshots/{name}.txt_")
            lines.append("")
    if failures:
        lines += ["## Couldn't check some pages", ""]
        for name, url, err, n in failures:
            lines += [f"- **{name}** failed {n} weeks in a row: `{err}` — {url}",
                      "  Open the page yourself to see whether it moved or is blocking automated checks."]
        lines.append("")
    lines.append("_Close this issue once you've reviewed it._")
    REPORT.write_text("\n".join(lines) + "\n")

    if proposal:
        title = "Camera list update ready — review and merge"
    elif changes or notes:
        title = "City camera pages changed — review needed"
    else:
        title = "Weekly camera check couldn't reach the city site"
    set_output("notify", "true")
    set_output("proposal", "true" if proposal else "false")
    set_output("title", f"{title} ({now[:10]})")


if __name__ == "__main__":
    sys.exit(main())
