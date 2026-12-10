"""Build data/data_centers.csv: one row per dated data center event, with a source URL per row.

Three public sources, each kept as its own event type (they measure different moments):
  epoch_first_operational - Epoch AI "AI data centers": first date in Epoch's timeline with a building
                            operational or power above zero (frontier AI sites; at an older campus this
                            can be a new AI building, not the campus's first opening).
  meta_break_ground       - Meta's own data center list: the year each site broke ground.
  osm_start_date          - OpenStreetMap data center features that carry a start_date tag (2010 or later).

Also writes data/osm_datacenters_all.csv: every US data center feature in OpenStreetMap (dated or not),
the location layer used for coverage counts.

Confidence columns:
  location_confidence - high = street address or the OSM feature itself; medium = snapped to the operator's
                        own OSM feature near the named town; low = town or county centroid.
  date_confidence     - high = the operator's own list (Meta); medium = Epoch AI's dated timeline;
                        low = OSM start_date tag or an Epoch date that is still in the future.

Every point gets a county FIPS code from the Census geocoder (cached in data/geocode_cache.json).
"""
import html
import json
import math
import os
import re
import time
import urllib.parse
import urllib.request

import pandas as pd

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
RAW = os.path.join(ROOT, "data", "raw")
OUT = os.path.join(ROOT, "data")
CACHE = os.path.join(OUT, "geocode_cache.json")
FETCH_DATE = "2026-12-10"  # day the public inputs were downloaded
EPOCH_PAGE = "https://epoch.ai/data/data-centers"
META_PAGE = "https://datacenters.atmeta.com/all-locations/"

STATES = {
    "Alabama": "AL", "Arizona": "AZ", "Georgia": "GA", "Idaho": "ID", "Illinois": "IL", "Indiana": "IN",
    "Iowa": "IA", "Louisiana": "LA", "Minnesota": "MN", "Missouri": "MO", "Nebraska": "NE",
    "New Mexico": "NM", "North Carolina": "NC", "Ohio": "OH", "Oklahoma": "OK", "Oregon": "OR",
    "South Carolina": "SC", "Tennessee": "TN", "Texas": "TX", "Utah": "UT", "Virginia": "VA",
    "Wisconsin": "WI", "Wyoming": "WY", "Mississippi": "MS", "New Jersey": "NJ", "New York": "NY",
    "Pennsylvania": "PA", "Michigan": "MI", "Nevada": "NV",
}

# Epoch rows without a street address: the place or county the Epoch name points to.
EPOCH_NO_ADDRESS = {
    "Google Storey County": ("county", "Storey County", "NV"),
    "Google Mesa": ("place", "Mesa city", "AZ"),
    "Google Kansas City East": ("place", "Kansas City city", "MO"),
    "Amazon Madison Mega Site": ("place", "Canton city", "MS"),
    "AWS New Albany": ("place", "New Albany city", "OH"),
    "Stream Phoenix": ("place", "Goodyear city", "AZ"),  # 2950 S. Litchfield Road is in Goodyear
    # addresses the Census geocoder could not match, and whose town name differs in the Gazetteer
    "Google Pryor (North)": ("place", "Pryor Creek city", "OK"),  # Pryor's Census name
    "Google Papillion": ("place", "Papillion city", "NE"),
    "AWS Berwick": ("place", "Berwick borough", "PA"),
    "Meta Huntsville": ("place", "Huntsville city", "AL"),  # address is in Toney, north of Huntsville
    "Meta Hyperion": ("county", "Richland Parish", "LA"),  # address: Holly Ridge, LA
    "OpenAI Stargate Milam": ("county", "Milam County", "TX"),  # named for the county
}

# operator name patterns used to snap a centroid to the operator's own OpenStreetMap feature
OPERATOR_PATTERN = {
    "Google": "google", "Meta": "meta|facebook", "Microsoft": "microsoft", "Amazon": "amazon|aws",
    "CoreWeave": "coreweave", "SpaceXAI": "xai|x.ai", "Oracle": "oracle|crusoe", "QTS": "qts|quality technology",
}

# Meta sites named after a county, parish or business park rather than a city.
META_PLACE = {
    "Sarpy": ("county", "Sarpy County", "NE"),
    "Richland Parish": ("county", "Richland Parish", "LA"),
    "Stanton Springs": ("county", "Newton County", "GA"),
    "Henrico": ("county", "Henrico County", "VA"),
    "Los Lunas": ("place", "Los Lunas village", "NM"),
    "Forest City": ("place", "Forest City town", "NC"),
    "Eagle Mountain": ("place", "Eagle Mountain city", "UT"),
}
META_STATE = {
    "Huntsville": "AL", "Montgomery": "AL", "Mesa": "AZ", "Stanton Springs": "GA", "Kuna": "ID",
    "DeKalb": "IL", "Jeffersonville": "IN", "Lebanon": "IN", "Altoona": "IA", "Richland Parish": "LA",
    "Rosemount": "MN", "Kansas City": "MO", "Sarpy": "NE", "Los Lunas": "NM", "Forest City": "NC",
    "Bowling Green": "OH", "New Albany": "OH", "Tulsa": "OK", "Prineville": "OR", "Aiken": "SC",
    "Gallatin": "TN", "El Paso": "TX", "Fort Worth": "TX", "Temple": "TX", "Eagle Mountain": "UT",
    "Henrico": "VA", "Beaver Dam": "WI", "Cheyenne": "WY",
}


def miles(lat1, lon1, lat2, lon2):
    r = 3958.8
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp, dl = p2 - p1, math.radians(lon2 - lon1)
    a = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2 * r * math.asin(math.sqrt(a))


class Census:
    """Census geocoder (free, no key). Answers are cached so reruns make no calls."""

    BASE = "https://geocoding.geo.census.gov/geocoder/geographies/"

    def __init__(self):
        self.cache = json.load(open(CACHE)) if os.path.exists(CACHE) else {}

    def _call(self, key, url):
        if key not in self.cache:
            req = urllib.request.Request(url, headers={"User-Agent": "datacenter-battery-entry/0.1"})
            for attempt in range(3):
                try:
                    with urllib.request.urlopen(req, timeout=60) as r:
                        self.cache[key] = json.loads(r.read())
                    break
                except Exception:  # retry the free service a couple of times
                    time.sleep(2 + 3 * attempt)
            else:
                self.cache[key] = None
            time.sleep(0.3)
        return self.cache[key]

    def address(self, addr):
        q = urllib.parse.urlencode({"address": addr, "benchmark": "Public_AR_Current",
                                    "vintage": "Current_Current", "layers": "Counties", "format": "json"})
        js = self._call("addr|" + addr, self.BASE + "onelineaddress?" + q)
        try:
            m = js["result"]["addressMatches"][0]
            c = m["geographies"]["Counties"][0]
            return m["coordinates"]["y"], m["coordinates"]["x"], c["GEOID"], c["NAME"]
        except (TypeError, KeyError, IndexError):
            return None

    def county_of(self, lat, lon):
        q = urllib.parse.urlencode({"x": f"{lon:.6f}", "y": f"{lat:.6f}", "benchmark": "Public_AR_Current",
                                    "vintage": "Current_Current", "layers": "Counties", "format": "json"})
        js = self._call(f"pt|{lat:.5f}|{lon:.5f}", self.BASE + "coordinates?" + q)
        try:
            c = js["result"]["geographies"]["Counties"][0]
            return c["GEOID"], c["NAME"]
        except (TypeError, KeyError, IndexError):
            return None, None

    def save(self):
        json.dump(self.cache, open(CACHE, "w"), indent=0, sort_keys=True)


def gazetteer():
    g = os.path.join(RAW, "census")
    pl = pd.read_csv(os.path.join(g, "2024_Gaz_place_national.txt"), sep="\t", dtype=str)
    co = pd.read_csv(os.path.join(g, "2024_Gaz_counties_national.txt"), sep="\t", dtype=str)
    for d in (pl, co):
        d.columns = [c.strip() for c in d.columns]
        d["lat"] = d.INTPTLAT.astype(float)
        d["lon"] = d.INTPTLONG.astype(float)
    return pl, co


def centroid(kind, name, st, pl, co):
    d = pl if kind == "place" else co
    m = d[(d.USPS == st) & (d.NAME == name)]
    if len(m) != 1:
        raise ValueError(f"gazetteer: {kind} {name}, {st} matched {len(m)} rows")
    return float(m.lat.iloc[0]), float(m.lon.iloc[0])


def load_osm():
    els = json.load(open(os.path.join(RAW, "osm", "osm_datacenters.json")))["elements"]
    rows = []
    for e in els:
        t = e.get("tags", {})
        lat = e.get("lat", e.get("center", {}).get("lat"))
        lon = e.get("lon", e.get("center", {}).get("lon"))
        if lat is None:
            continue
        rows.append({
            "osm_id": f"{e['type']}/{e['id']}", "name": t.get("name"), "operator": t.get("operator"),
            "start_date": t.get("start_date"), "telecom": t.get("telecom"), "building": t.get("building"),
            "lat": lat, "lon": lon, "source_url": f"https://www.openstreetmap.org/{e['type']}/{e['id']}",
        })
    return pd.DataFrame(rows)


def snap_to_osm(lat, lon, osm, pattern, max_miles):
    """Nearest OSM data center whose operator or name matches pattern, if within max_miles."""
    hit = osm[osm.operator.fillna("").str.contains(pattern, case=False)
              | osm.name.fillna("").str.contains(pattern, case=False)]
    if hit.empty:
        return None
    dist = hit.apply(lambda r: miles(lat, lon, r.lat, r.lon), axis=1)
    i = dist.idxmin()
    if dist[i] > max_miles:
        return None
    return hit.loc[i], float(dist[i])


def first_url(md):
    m = re.search(r"\((https?://[^)\s]+)\)", str(md))
    return m.group(1) if m else ""


def clean_tag(s):
    return re.sub(r"\s*#\w+", "", str(s)).strip() if isinstance(s, str) else ""


def epoch_rows(census, pl, co, osm):
    dc = pd.read_csv(os.path.join(RAW, "epoch", "data_centers.csv"))
    tl = pd.read_csv(os.path.join(RAW, "epoch", "data_center_timelines.csv"))
    tl["Date"] = pd.to_datetime(tl["Date"])
    live = tl[(tl["Buildings operational"].fillna(0) > 0) | (tl["IT power (MW)"].fillna(0) > 0)
              | (tl["Power (MW)"].fillna(0) > 0)].sort_values("Date")
    first = live.groupby("Data center").first()
    rows = []
    for _, r in dc[dc.Country == "United States"].iterrows():
        name = r["Name"]
        if name not in first.index:
            continue
        f = first.loc[name]
        addr = r["Address"] if isinstance(r["Address"], str) else ""
        addr = addr.replace("\n", " ").strip()
        loc, prec, note = None, "", ""
        if addr:
            g = census.address(addr)
            if g:
                loc, prec = (g[0], g[1]), "street address (Census geocoder)"
        if loc is None and name in EPOCH_NO_ADDRESS:
            kind, nm, st = EPOCH_NO_ADDRESS[name]
            loc, prec = centroid(kind, nm, st, pl, co), f"{kind} centroid ({nm}, {st})"
        if loc is None and addr:
            m = re.search(r"([A-Za-z .'-]+),\s*([A-Z]{2})\b", addr)
            if m:
                city, st = m.group(1).strip(), m.group(2)
                cand = pl[(pl.USPS == st) & pl.NAME.str.match(re.escape(city) + r" (city|town|village|borough|CDP)$")]
                if len(cand) >= 1:
                    loc, prec = (float(cand.lat.iloc[0]), float(cand.lon.iloc[0])), f"place centroid ({city}, {st})"
        owner = clean_tag(r["Owner"])
        if loc is not None and not prec.startswith("street"):
            key = owner if owner in OPERATOR_PATTERN else ("QTS" if name.startswith("QTS") else None)
            snap = snap_to_osm(loc[0], loc[1], osm, OPERATOR_PATTERN[key], 10) if key else None
            if snap is not None:
                o, d = snap
                loc = (float(o.lat), float(o.lon))
                prec = f"nearest {key} feature in OpenStreetMap ({o.osm_id}, {d:.1f} mi from the {prec})"
        if loc is None:
            note = "no usable location in Epoch row"
        conf = "high" if prec.startswith("street") else ("medium" if prec.startswith("nearest") else "low")
        date = f["Date"]
        rows.append({
            "dc_id": "epoch:" + re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-"),
            "source_dataset": "Epoch AI", "event_type": "epoch_first_operational",
            "name": name, "operator": owner, "users": clean_tag(r["Users"]),
            "event_date": date.strftime("%Y-%m-%d"), "event_year": date.year,
            "event_status": "observed" if date.strftime("%Y-%m-%d") <= FETCH_DATE else "planned (Epoch projection)",
            "mw_at_event": f["Power (MW)"], "mw_current": r["Current power (MW)"],
            "water_use_mgd_current": tl[tl["Data center"] == name]["Water use (MGD)"].dropna().iloc[-1]
            if tl[tl["Data center"] == name]["Water use (MGD)"].notna().any() else None,
            "address": addr, "lat": loc[0] if loc else None, "lon": loc[1] if loc else None,
            "location_precision": prec, "location_confidence": conf,
            "date_confidence": "medium" if date.strftime("%Y-%m-%d") <= FETCH_DATE else "low",
            "source_url": first_url(r["Selected Sources"]) or EPOCH_PAGE, "dataset_url": EPOCH_PAGE,
            "notes": (note + "; " if note else "") + "event = first Epoch timeline date with a building operational "
                     "or power > 0 (can be a new AI building at an older campus)",
        })
    return rows


def meta_rows(pl, co, osm, epoch):
    t = open(os.path.join(RAW, "meta", "all_locations.html"), encoding="utf-8", errors="ignore").read()
    txt = re.sub(r"<script.*?</script>|<style.*?</style>", "", t, flags=re.S)
    lines = [l.strip() for l in html.unescape(re.sub(r"<[^>]+>", "\n", txt)).split("\n") if l.strip()]
    rows = []
    for i, l in enumerate(lines):
        if not l.startswith("Learn more about "):
            continue
        site = l[len("Learn more about "):]
        if site not in META_STATE:
            continue  # outside the US
        j = i
        while "break ground" not in lines[j]:
            j -= 1
        digits = re.sub(r"\D", "", "".join(lines[j - 2:j + 1]))
        year = int(digits[-4:])
        st = META_STATE[site]
        kind, nm, _ = META_PLACE.get(site, ("place", None, st))
        if nm is None:
            cand = pl[(pl.USPS == st) & pl.NAME.str.match(re.escape(site) + r" (city|town|village|CDP)$")]
            nm = cand.NAME.iloc[0]
        lat, lon = centroid(kind, nm, st, pl, co)
        prec = f"{kind} centroid ({nm}, {st})"
        conf = "low"
        snap = snap_to_osm(lat, lon, osm, r"meta|facebook", 25)
        if snap is not None:
            o, d = snap
            lat, lon, prec = o.lat, o.lon, f"nearest Meta/Facebook feature in OpenStreetMap ({o.osm_id}, {d:.1f} mi from {nm})"
            conf = "medium"
        ep = epoch[(epoch.operator == "Meta") & (epoch.name.str.contains(site, case=False))]
        if len(ep) and pd.notna(ep.lat.iloc[0]) and ep.location_precision.iloc[0].startswith("street"):
            lat, lon, prec, conf = ep.lat.iloc[0], ep.lon.iloc[0], "street address from the Epoch AI row", "high"
        rows.append({
            "dc_id": "meta:" + re.sub(r"[^a-z0-9]+", "-", site.lower()), "source_dataset": "Meta data center list",
            "event_type": "meta_break_ground", "name": f"Meta {site}", "operator": "Meta", "users": "",
            "event_date": "", "event_year": year,
            "event_status": "observed" if year <= 2026 else "planned",
            "mw_at_event": None, "mw_current": None, "water_use_mgd_current": None, "address": f"{site}, {st}",
            "lat": lat, "lon": lon, "location_precision": prec, "location_confidence": conf,
            "date_confidence": "high", "source_url": META_PAGE, "dataset_url": META_PAGE,
            "notes": "event = year the site broke ground, as listed by Meta (year only)",
        })
    return rows


def osm_rows(osm):
    rows = []
    for _, r in osm[osm.start_date.notna()].iterrows():
        m = re.match(r"(\d{4})(?:-(\d{2}))?", str(r.start_date))
        if not m or int(m.group(1)) < 2010:
            continue  # older dates describe the building, not a data center opening
        rows.append({
            "dc_id": "osm:" + r.osm_id.replace("/", "-"), "source_dataset": "OpenStreetMap",
            "event_type": "osm_start_date", "name": r["name"] or "(unnamed)", "operator": r.operator or "",
            "users": "", "event_date": str(r.start_date), "event_year": int(m.group(1)),
            "event_status": "observed" if str(r.start_date) <= FETCH_DATE else "planned",
            "mw_at_event": None, "mw_current": None, "water_use_mgd_current": None, "address": "",
            "lat": r.lat, "lon": r.lon, "location_precision": "OpenStreetMap feature (building or site)",
            "location_confidence": "high", "date_confidence": "low", "source_url": r.source_url, "dataset_url": "https://www.openstreetmap.org",
            "notes": "event = OpenStreetMap start_date tag (crowd-sourced; may be a building date)",
        })
    return rows


def main():
    census = Census()
    pl, co = gazetteer()
    osm = load_osm()
    ep = pd.DataFrame(epoch_rows(census, pl, co, osm))
    me = pd.DataFrame(meta_rows(pl, co, osm, ep))
    om = pd.DataFrame(osm_rows(osm))
    df = pd.concat([ep, me, om], ignore_index=True)

    fips, cname = [], []
    for _, r in df.iterrows():
        if pd.isna(r.lat):
            fips.append(None); cname.append(None); continue
        f, n = census.county_of(r.lat, r.lon)
        fips.append(f); cname.append(n)
    df["county_fips"], df["county_name"] = fips, cname

    # flag rows that may be the same place counted by two sources (within 2 miles)
    dup = []
    for i, r in df.iterrows():
        near = []
        if pd.notna(r.lat):
            for j, s in df.iterrows():
                if j != i and s.source_dataset != r.source_dataset and pd.notna(s.lat) \
                        and miles(r.lat, r.lon, s.lat, s.lon) <= 2:
                    near.append(s.dc_id)
        dup.append(";".join(near))
    df["same_site_other_source"] = dup
    census.save()

    df.to_csv(os.path.join(OUT, "data_centers.csv"), index=False)
    osm_all = osm.copy()
    osm_all.to_csv(os.path.join(OUT, "osm_datacenters_all.csv"), index=False)
    print(df.groupby(["event_type", "event_status"]).size())
    print("missing location:", int(df.lat.isna().sum()), " missing county:", int(df.county_fips.isna().sum()))
    print("OSM features (all):", len(osm_all))


if __name__ == "__main__":
    main()
