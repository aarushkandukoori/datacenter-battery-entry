"""Link each dated data center event to battery entry around it (EIA Form 860).

Five linking rules, all kept side by side so the choice can be made later:
  r10, r25, r50  - battery plant within 10 / 25 / 50 miles (straight line) of the data center
  county         - same county (Census FIPS)
  ba             - same balancing authority (the data center gets the BA of the nearest EIA plant)

Writes
  data/dc_with_ba.csv          data_centers.csv plus the assigned BA and the distance to that plant
  data/links_long.csv          one row per (data center, battery unit) pair that meets at least one rule
  data/link_summary.csv        per data center and rule: battery MW entering before vs after the event
  data/event_time_panel.csv    per data center, rule and calendar year: MW entering and its share of the
                               national total that year
"""
import os

import numpy as np
import pandas as pd

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DATA = os.path.join(ROOT, "data")
LAST_OBSERVED_YEAR = 2025  # EIA-860 2025: units that entered service by the end of 2025
RULES = ["r10", "r25", "r50", "county", "ba"]
WINDOW = 3  # years before the event, and the event year plus the 2 after


def miles_matrix(lat1, lon1, lat2, lon2):
    """Great-circle miles between every point in set 1 (rows) and set 2 (columns)."""
    lat1, lon1, lat2, lon2 = (np.asarray(x, dtype=float) for x in (lat1, lon1, lat2, lon2))
    p1, p2 = np.radians(lat1)[:, None], np.radians(lat2)[None, :]
    dl = np.radians(lon2)[None, :] - np.radians(lon1)[:, None]
    a = np.sin((p2 - p1) / 2) ** 2 + np.cos(p1) * np.cos(p2) * np.sin(dl / 2) ** 2
    return 2 * 3958.8 * np.arcsin(np.sqrt(np.clip(a, 0, 1)))


def assign_ba(dc):
    plant = pd.read_excel(os.path.join(DATA, "raw", "eia860", "2___Plant_Y2025.xlsx"), header=1)
    plant["Latitude"] = pd.to_numeric(plant.Latitude, errors="coerce")
    plant["Longitude"] = pd.to_numeric(plant.Longitude, errors="coerce")
    plant = plant.dropna(subset=["Latitude", "Longitude", "Balancing Authority Code"])
    d = miles_matrix(dc.lat.values, dc.lon.values, plant.Latitude.values, plant.Longitude.values)
    j = d.argmin(axis=1)
    dc = dc.copy()
    dc["ba_code"] = plant["Balancing Authority Code"].values[j]
    dc["ba_nearest_plant_code"] = plant["Plant Code"].values[j]
    dc["ba_nearest_plant_miles"] = d[np.arange(len(dc)), j].round(2)
    return dc


def main():
    dc = pd.read_csv(os.path.join(DATA, "data_centers.csv"), dtype={"county_fips": str})
    bat = pd.read_csv(os.path.join(DATA, "eia860_batteries.csv"), dtype={"county_fips": str})
    bat["county_fips"] = bat.county_fips.str.zfill(5)
    dc["county_fips"] = dc.county_fips.where(dc.county_fips.isna(), dc.county_fips.str.zfill(5))
    dc = dc.dropna(subset=["lat", "lon"]).reset_index(drop=True)
    dc = assign_ba(dc)
    dc.to_csv(os.path.join(DATA, "dc_with_ba.csv"), index=False)

    bat = bat.reset_index(drop=True)
    bat["battery_id"] = bat.plant_code.astype(str) + ":" + bat.generator_id.astype(str)
    dist = miles_matrix(dc.lat.values, dc.lon.values, bat.lat.values, bat.lon.values)

    rows = []
    for i, r in dc.iterrows():
        m = {
            "r10": dist[i] <= 10, "r25": dist[i] <= 25, "r50": dist[i] <= 50,
            "county": (bat.county_fips == r.county_fips).values,
            "ba": (bat.ba_code == r.ba_code).values,
        }
        any_rule = np.logical_or.reduce([m[k] for k in RULES])
        for j in np.where(any_rule)[0]:
            b = bat.iloc[j]
            rows.append({
                "dc_id": r.dc_id, "event_type": r.event_type, "event_year": int(r.event_year),
                "battery_id": b.battery_id, "plant_name": b.plant_name, "state": b.state,
                "entry_kind": b.entry_kind, "entry_year": int(b.entry_year), "mw": b.mw, "mwh": b.mwh,
                "rel_year": int(b.entry_year) - int(r.event_year), "miles": round(float(dist[i, j]), 2),
                **{k: bool(m[k][j]) for k in RULES},
            })
    links = pd.DataFrame(rows)
    links.to_csv(os.path.join(DATA, "links_long.csv"), index=False)

    # per data center and rule: MW entering in the 3 years before vs the event year and 2 after
    summ = []
    entered = links.entry_kind.isin(["operating", "retired"])
    for i, r in dc.iterrows():
        L = links[links.dc_id == r.dc_id]
        y = int(r.event_year)
        for k in RULES:
            Lk = L[L[k]]
            obs = Lk[Lk.entry_kind.isin(["operating", "retired"])]
            pln = Lk[Lk.entry_kind == "planned"]
            pre = obs[(obs.entry_year >= y - WINDOW) & (obs.entry_year <= y - 1)]
            post = obs[(obs.entry_year >= y) & (obs.entry_year <= y + WINDOW - 1)]
            post_pl = pln[(pln.entry_year >= y) & (pln.entry_year <= y + WINDOW - 1)]
            summ.append({
                "dc_id": r.dc_id, "event_type": r.event_type, "event_year": y, "event_status": r.event_status,
                "rule": k, "pre_mw": pre.mw.sum(), "pre_units": len(pre),
                "post_mw_observed": post.mw.sum(), "post_units_observed": len(post),
                "post_mw_planned": post_pl.mw.sum(), "post_units_planned": len(post_pl),
                "pre_window_complete": y - WINDOW >= 2010,
                "post_window_complete": y + WINDOW - 1 <= LAST_OBSERVED_YEAR,
                "mw_entered_2020_2025": obs[(obs.entry_year >= 2020) & (obs.entry_year <= 2025)].mw.sum(),
                "mw_planned_2026_on": pln[pln.entry_year >= 2026].mw.sum(),
            })
    pd.DataFrame(summ).to_csv(os.path.join(DATA, "link_summary.csv"), index=False)

    # event-time panel: MW entering each calendar year, and its share of the national total that year
    ent = bat[bat.entry_kind.isin(["operating", "retired"])]
    national = ent.groupby("entry_year").mw.sum()
    national_planned = bat[bat.entry_kind == "planned"].groupby("entry_year").mw.sum()
    panel = []
    for i, r in dc.iterrows():
        L = links[links.dc_id == r.dc_id]
        for k in RULES:
            Lk = L[L[k]]
            for yr in range(2015, 2031):
                kind = "observed" if yr <= LAST_OBSERVED_YEAR else "planned"
                sel = Lk[(Lk.entry_year == yr) & (Lk.entry_kind.isin(["operating", "retired"])
                                                  if kind == "observed" else Lk.entry_kind == "planned")]
                nat = (national if kind == "observed" else national_planned).get(yr, 0.0)
                panel.append({
                    "dc_id": r.dc_id, "event_type": r.event_type, "event_year": int(r.event_year),
                    "rule": k, "year": yr, "rel_year": yr - int(r.event_year), "kind": kind,
                    "mw": sel.mw.sum(), "units": len(sel), "national_mw": nat,
                    "share_of_national": sel.mw.sum() / nat if nat > 0 else np.nan,
                })
    pd.DataFrame(panel).to_csv(os.path.join(DATA, "event_time_panel.csv"), index=False)
    print("data centers linked:", len(dc), " pairs:", len(links))


if __name__ == "__main__":
    main()
