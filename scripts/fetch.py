"""Download every public input into data/raw/.

Run once:  python3 scripts/fetch.py
Files already on disk are kept (delete one to download it again).
"""
import io
import json
import os
import urllib.parse
import urllib.request
import zipfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
RAW = os.path.join(ROOT, "data", "raw")
UA = {"User-Agent": "datacenter-battery-entry/0.1 (research dataset)"}

SOURCES = {
    # EIA Form 860, 2025 final annual data (released Sep 2026)
    "eia8602025.zip": "https://www.eia.gov/electricity/data/eia860/xls/eia8602025.zip",
    # Epoch AI, "AI data centers" (CC BY)
    "epoch/data_centers.csv": "https://epoch.ai/data/data_centers/data_centers.csv",
    "epoch/data_center_timelines.csv": "https://epoch.ai/data/data_centers/data_center_timelines.csv",
    # Meta's own list of its data centers, with the year each broke ground
    "meta/all_locations.html": "https://datacenters.atmeta.com/all-locations/",
    # Census Gazetteer (place and county centroids) and state outlines for the map
    "census/2024_Gaz_place_national.zip": "https://www2.census.gov/geo/docs/maps-data/data/gazetteer/2024_Gazetteer/2024_Gaz_place_national.zip",
    "census/2024_Gaz_counties_national.zip": "https://www2.census.gov/geo/docs/maps-data/data/gazetteer/2024_Gazetteer/2024_Gaz_counties_national.zip",
    "census/cb_2024_us_state_20m.zip": "https://www2.census.gov/geo/tiger/GENZ2024/shp/cb_2024_us_state_20m.zip",
}

OVERPASS_QUERY = """[out:json][timeout:180];
area["ISO3166-1"="US"][admin_level=2]->.us;
(
  nwr["telecom"="data_center"](area.us);
  nwr["building"="data_center"](area.us);
);
out center tags;
"""


def get(url, data=None):
    req = urllib.request.Request(url, data=data, headers=UA)
    with urllib.request.urlopen(req, timeout=300) as r:
        return r.read()


def main():
    for rel, url in SOURCES.items():
        path = os.path.join(RAW, rel)
        if os.path.exists(path):
            print("have", rel)
            continue
        os.makedirs(os.path.dirname(path), exist_ok=True)
        print("get ", rel)
        with open(path, "wb") as f:
            f.write(get(url))

    eia_dir = os.path.join(RAW, "eia860")
    if not os.path.isdir(eia_dir):
        zipfile.ZipFile(os.path.join(RAW, "eia8602025.zip")).extractall(eia_dir)

    osm = os.path.join(RAW, "osm", "osm_datacenters.json")
    if not os.path.exists(osm):
        os.makedirs(os.path.dirname(osm), exist_ok=True)
        print("get  OpenStreetMap data centers (Overpass)")
        body = urllib.parse.urlencode({"data": OVERPASS_QUERY}).encode()
        raw = get("https://overpass-api.de/api/interpreter", data=body)
        json.loads(raw)  # fail loudly on a bad answer
        with open(osm, "wb") as f:
            f.write(raw)
    print("done")


if __name__ == "__main__":
    main()
