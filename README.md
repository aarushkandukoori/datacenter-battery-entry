# Data center openings and battery storage entry - a first pass

A first-pass dataset of US data center openings built only from public sources, linked to battery
storage entry in EIA Form 860. Every data center row carries its own source URL, a location
confidence and a date confidence.

Explorer page - https://aarushkandukoori.github.io/datacenter-battery-entry/ (pick a site and a linking rule)

[![Explorer walk-through](docs/video/datacenter-battery-explorer-preview.gif)](https://aarushkandukoori.github.io/datacenter-battery-entry/video/)

![Map](figures/map.png)

## What is in it

| File | What it holds |
|---|---|
| `data/data_centers.csv` | 153 dated data center events (149 with a location), one row each, with source URL |
| `data/eia860_batteries.csv` | 1,645 battery units from EIA-860 2025: 1,038 that entered service by end of 2025 (44,057 MW) and 607 planned (74,097 MW) |
| `data/dc_with_ba.csv` | the located events plus a balancing authority (from the nearest EIA plant) |
| `data/links_long.csv` | every (data center, battery unit) pair that meets at least one linking rule |
| `data/link_summary.csv` | per site and rule - battery MW entering in the 3 years before the event vs the event year and 2 after |
| `data/event_time_panel.csv` | per site, rule and year 2015-2030 - MW entering and its share of the US total that year |
| `data/osm_datacenters_all.csv` | all 1,880 US data center features in OpenStreetMap (dated or not), the location layer |
| `results/key_numbers.json` | every number quoted in the write-up |
| `docs/index.html` | the explorer page (built by `scripts/make_explorer.py`) |

## The three sources of dates

No public list gives opening dates for every US data center. Each source below dates a different moment,
so each keeps its own `event_type`.

| event_type | Source | Rows | What the date means |
|---|---|---|---|
| `epoch_first_operational` | [Epoch AI, AI data centers](https://epoch.ai/data/data-centers) (CC BY) | 79 (61 observed, 18 projected) | first date in Epoch's timeline with a building operational or power above zero. At an older campus this can be a new AI building. |
| `meta_break_ground` | [Meta's data center list](https://datacenters.atmeta.com/all-locations/) | 28 | year the site broke ground, as Meta lists it |
| `osm_start_date` | [OpenStreetMap](https://www.openstreetmap.org) (ODbL) | 46 | the `start_date` tag on a data center feature, 2010 or later. Crowd-sourced, can be a building date. |

The PNNL IM3 Open Source Data Center Atlas (https://doi.org/10.57931/2550666) maps US data centers
from OpenStreetMap but carries no opening dates, so it is not a substitute.

Confidence columns:
- `location_confidence` - high = street address (Census geocoder) or the OSM feature itself; medium = the
  operator's own OSM feature near the named town; low = town or county centroid.
- `date_confidence` - high = the operator's own list; medium = Epoch AI's dated timeline; low = an OSM tag or
  an Epoch date still in the future.
- `same_site_other_source` lists rows from another source within 2 miles (the same campus can appear twice).

## Linking rules

All five are computed side by side, so the choice can be made later.

| Rule | Battery unit counts when |
|---|---|
| `r10`, `r25`, `r50` | the EIA plant is within 10, 25 or 50 miles (straight line) |
| `county` | same county (Census FIPS) |
| `ba` | same balancing authority; the data center takes the BA of the nearest EIA plant (median 3.2 miles away) |

Battery entry year = EIA Operating Year (operable and retired units) or planned year (proposed units).
Canceled units are dropped.

## First look

![Timing](figures/timing.png)

- 41 of the 61 Epoch AI sites that are already operating had at least one battery unit enter service
  within 50 miles in 2020-2025; 19 of 61 had one in the same county; 60 of 61 in the same BA.
- Within 50 miles of those sites, the share of all US battery MW entering each year rose from 0.35% three
  years before the first AI building came online to 0.70% the year before. This is descriptive: there is
  no comparison group yet, and these sites sit in regions (ERCOT, PJM, MISO) where batteries grew fast.
- Only 5 of the 61 openings have three full years of entered battery data after the event (EIA-860 runs
  through 2025), so the "after" side relies on EIA's planned units for now.

## What is missing

- Most openings before 2023, and most colocation and enterprise sites, have no public date here.
- Epoch AI covers frontier AI sites only (about 100 worldwide).
- 31 rows are placed at a town or county centroid (this matters for the 10-mile rule) and 4 planned sites have no location yet.
- Water use filings, permits and satellite imagery are not used yet (Epoch's water estimate is kept
  where it exists, `water_use_mgd_current`).

## Run it

```
pip install -r requirements.txt
./run_all.sh
```

Downloads go to `data/raw/` (about 60 MB, not committed). Census geocoder answers are cached in
`data/geocode_cache.json`, so a rerun gives the same rows.

## Data credits

EIA Form 860 (US Energy Information Administration, public domain). Epoch AI, "AI data centers",
published online at epoch.ai (CC BY). Map data from OpenStreetMap contributors, available under the Open
Database License; `data/osm_datacenters_all.csv` and the OSM rows are under the same license. US Census
Bureau Gazetteer, geocoder and cartographic boundary files. Meta's public data center list.

Made by Aarush Kandukoori
