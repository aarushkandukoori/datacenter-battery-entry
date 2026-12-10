"""Build data/eia860_batteries.csv: every battery storage generator in EIA Form 860 (2025 final data),
with the plant's latitude, longitude, county and balancing authority.

  entry_year  - Operating Year for operable and retired units (when the unit entered service);
                Current Year (planned) for proposed units.
  entry_kind  - "operating" (entered by end of 2025, still operable), "retired" (entered, later retired),
                "planned" (proposed; EIA status code kept in eia_status).
Canceled units are dropped: they never entered.
"""
import os

import pandas as pd

from build_datacenters import Census

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
EIA = os.path.join(ROOT, "data", "raw", "eia860")
OUT = os.path.join(ROOT, "data")


def county_fips_table():
    co = pd.read_csv(os.path.join(ROOT, "data", "raw", "census", "2024_Gaz_counties_national.txt"),
                     sep="\t", dtype=str)
    co.columns = [c.strip() for c in co.columns]
    co["key"] = co.USPS + "|" + co.NAME.map(norm_county)
    return dict(zip(co.key, co.GEOID))


def norm_county(s):
    s = str(s).lower().replace("saint ", "st. ").replace("st ", "st. ").replace("'", "")
    for suf in (" county", " parish", " borough", " census area", " city and borough", " municipality", " city"):
        if s.endswith(suf):
            s = s[: -len(suf)]
    return s.strip()


def main():
    f = os.path.join(EIA, "3_4_Energy_Storage_Y2025.xlsx")
    op = pd.read_excel(f, "Operable", header=1)
    pr = pd.read_excel(f, "Proposed", header=1)
    rc = pd.read_excel(f, "Retired and Canceled", header=1)

    op = op.assign(entry_kind="operating", entry_year=op["Operating Year"], entry_month=op["Operating Month"])
    pr = pr.assign(entry_kind="planned", entry_year=pr["Current Year"], entry_month=pr["Current Month"])
    rc = rc[rc["Status"].astype(str).str.upper().str.startswith("RE")]
    rc = rc.assign(entry_kind="retired", entry_year=rc["Operating Year"], entry_month=rc["Operating Month"])

    keep = ["Utility ID", "Utility Name", "Plant Code", "Plant Name", "State", "County", "Generator ID",
            "Status", "Technology", "Nameplate Capacity (MW)", "Nameplate Energy Capacity (MWh)",
            "entry_kind", "entry_year", "entry_month"]
    b = pd.concat([op[keep], pr[keep], rc[keep]], ignore_index=True)
    b = b[b["Technology"].astype(str).str.contains("Batter")]
    b = b.dropna(subset=["entry_year"])
    b["entry_year"] = b["entry_year"].astype(int)

    plant = pd.read_excel(os.path.join(EIA, "2___Plant_Y2025.xlsx"), header=1)
    plant = plant[["Plant Code", "Latitude", "Longitude", "Balancing Authority Code", "NERC Region"]]
    b = b.merge(plant, on="Plant Code", how="left")

    fips = county_fips_table()
    b["county_fips"] = [fips.get(f"{s}|{norm_county(c)}") for s, c in zip(b.State, b.County)]
    # names the Gazetteer does not have (e.g. Connecticut's new planning regions): ask the Census
    # geocoder which county the plant's point falls in
    census = Census()
    miss = b.county_fips.isna() & b.Latitude.notna()
    b.loc[miss, "county_fips"] = [census.county_of(la, lo)[0] for la, lo in zip(b.Latitude[miss], b.Longitude[miss])]
    census.save()

    b = b.rename(columns={
        "Utility ID": "utility_id", "Utility Name": "utility_name", "Plant Code": "plant_code",
        "Plant Name": "plant_name", "State": "state", "County": "county", "Generator ID": "generator_id",
        "Status": "eia_status", "Technology": "technology", "Nameplate Capacity (MW)": "mw",
        "Nameplate Energy Capacity (MWh)": "mwh", "Latitude": "lat", "Longitude": "lon",
        "Balancing Authority Code": "ba_code", "NERC Region": "nerc_region"})
    b["mw"] = pd.to_numeric(b["mw"], errors="coerce")
    b["mwh"] = pd.to_numeric(b["mwh"], errors="coerce")
    b.to_csv(os.path.join(OUT, "eia860_batteries.csv"), index=False)

    print(b.groupby("entry_kind").agg(units=("mw", "size"), mw=("mw", "sum")).round(1))
    print("missing lat/lon:", int(b.lat.isna().sum()), " missing county FIPS:", int(b.county_fips.isna().sum()),
          " missing BA:", int(b.ba_code.isna().sum()))


if __name__ == "__main__":
    main()
