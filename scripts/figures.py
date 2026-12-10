"""Make the map, the timing figure and results/key_numbers.json from the saved CSVs.

Needs pyshp for the state outlines (pip install pyshp).
"""
import json
import os

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
import pandas as pd
import shapefile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DATA = os.path.join(ROOT, "data")
FIG = os.path.join(ROOT, "figures")
RES = os.path.join(ROOT, "results")
# Okabe-Ito colors (colorblind safe), each paired with its own marker shape
C_EPOCH, C_META, C_OSM = "#E69F00", "#0072B2", "#CC79A7"
C_RULE = {"r25": "#0072B2", "r50": "#E69F00", "county": "#CC79A7"}
M_RULE = {"r25": "s", "r50": "o", "county": "^"}
MIN_N = 10  # plot a point only when at least this many sites contribute
LABEL_RULE = {"r25": "within 25 miles", "r50": "within 50 miles", "county": "same county"}

plt.rcParams.update({"font.size": 9, "axes.spines.top": False, "axes.spines.right": False,
                     "axes.edgecolor": "#555555", "axes.labelcolor": "#222222",
                     "xtick.color": "#444444", "ytick.color": "#444444"})


def lower48(lat, lon):
    return (lat > 24) & (lat < 50) & (lon > -125) & (lon < -66)


def draw_states(ax):
    sf = shapefile.Reader(os.path.join(DATA, "raw", "census", "cb_2024_us_state_20m"))
    for shp, rec in zip(sf.shapes(), sf.records()):
        if rec["STUSPS"] in ("AK", "HI", "PR"):
            continue
        pts = np.array(shp.points)
        parts = list(shp.parts) + [len(pts)]
        for a, b in zip(parts[:-1], parts[1:]):
            ax.plot(pts[a:b, 0], pts[a:b, 1], color="#BBBBBB", lw=0.4, zorder=1)


def make_map(dc, bat):
    fig, ax = plt.subplots(figsize=(7.2, 4.3))
    draw_states(ax)
    b = bat[bat.entry_kind.isin(["operating", "retired"]) & (bat.entry_year >= 2020) & lower48(bat.lat, bat.lon)]
    ax.scatter(b.lon, b.lat, s=np.clip(b.mw, 1, 400) / 12 + 1, color="#9A9A9A", alpha=0.45, lw=0,
               zorder=2, label=f"battery units that entered 2020-2025 (size = MW)")
    d = dc[lower48(dc.lat, dc.lon) & (dc.event_status == "observed")]
    for src, col, mk, lab in [("OpenStreetMap", C_OSM, "o", "OpenStreetMap, dated (start_date tag)"),
                              ("Meta data center list", C_META, "s", "Meta sites (year broke ground)"),
                              ("Epoch AI", C_EPOCH, "^", "Epoch AI frontier AI sites (first operational)")]:
        x = d[d.source_dataset == src]
        ax.scatter(x.lon, x.lat, s=34, marker=mk, color=col, edgecolor="white", lw=0.8, zorder=4,
                   label=f"{lab}, n={len(x)}")
    ax.set_aspect(1 / np.cos(np.radians(38)))
    ax.set_xlim(-125, -66.5)
    ax.set_ylim(24.3, 49.6)
    ax.axis("off")
    ax.legend(loc="lower left", fontsize=7, frameon=False, bbox_to_anchor=(0.0, -0.06))
    ax.set_title("Dated data center events (observed) and battery storage entry, lower 48", fontsize=10)
    fig.tight_layout()
    fig.savefig(os.path.join(FIG, "map.png"), dpi=200)
    plt.close(fig)


def make_timing(panel, dc):
    obs = set(dc[dc.event_status == "observed"].dc_id)
    panel = panel[panel.dc_id.isin(obs)]
    fig, axes = plt.subplots(1, 2, figsize=(7.2, 3.1), sharey=True)
    out = {}
    for ax, (et, title) in zip(axes, [("epoch_first_operational", "Epoch AI sites, years from first operational"),
                                      ("meta_break_ground", "Meta sites, years from breaking ground")]):
        out[et] = {}
        for rule in ["r25", "r50", "county"]:
            x = panel[(panel.event_type == et) & (panel.rule == rule) & panel.rel_year.between(-6, 3)]
            g = x.groupby(["rel_year", "kind"]).agg(n=("dc_id", "size"), share=("share_of_national", "mean"))
            g = g.reset_index()
            o = g[(g.kind == "observed") & (g.n >= MIN_N)]
            p = g[(g.kind == "planned") & (g.n >= MIN_N)]
            ax.plot(o.rel_year, 100 * o.share, color=C_RULE[rule], marker=M_RULE[rule], ms=5, lw=1.6,
                    label=LABEL_RULE[rule] + " (entered)")
            ax.plot(p.rel_year, 100 * p.share, color=C_RULE[rule], marker=M_RULE[rule], ms=5, lw=1.0, ls="--",
                    mfc="white", label=LABEL_RULE[rule] + " (planned, EIA proposed)")
            out[et][rule] = g.assign(share_pct=(100 * g.share).round(3)).drop(columns="share").to_dict("records")
        nobs = panel[(panel.event_type == et) & (panel.rule == "r50") & (panel.kind == "observed")
                     & panel.rel_year.between(-6, 3)].groupby("rel_year").size()
        ax.set_xticklabels([f"{t}\nn={nobs.get(t, 0)}" for t in range(-6, 4)], fontsize=6.5)
        ax.axvline(0, color="#888888", lw=0.8, ls=":")
        ax.set_xticks(range(-6, 4))
        ax.set_title(title, fontsize=9)
        ax.grid(axis="y", color="#EEEEEE", lw=0.6)
    fig.supxlabel("years relative to the event (n = sites with entered-battery data that year)", fontsize=8.5, y=0.12)
    axes[0].set_ylabel("share of US battery MW entering\nthat year, near the site (%)")
    h, l = axes[0].get_legend_handles_labels()
    fig.legend(h, l, loc="lower center", ncol=3, fontsize=6.5, frameon=False)
    fig.tight_layout(rect=(0, 0.15, 1, 1))
    fig.savefig(os.path.join(FIG, "timing.png"), dpi=200)
    plt.close(fig)
    return out


def key_numbers(dc_all, dc, bat, summ, links, timing):
    k = {}
    k["events_by_source_status"] = dc_all.groupby(["source_dataset", "event_status"]).size().rename("n") \
        .reset_index().to_dict("records")
    k["events_total"] = int(len(dc_all))
    k["events_with_location"] = int(dc_all.lat.notna().sum())
    k["location_confidence"] = dc_all.location_confidence.value_counts().to_dict()
    k["osm_features_all"] = int(len(pd.read_csv(os.path.join(DATA, "osm_datacenters_all.csv"))))
    ent = bat[bat.entry_kind.isin(["operating", "retired"])]
    k["battery_units_entered_by_2025"] = int(len(ent))
    k["battery_mw_entered_by_2025"] = round(float(ent.mw.sum()), 1)
    k["battery_units_planned"] = int((bat.entry_kind == "planned").sum())
    k["battery_mw_planned"] = round(float(bat[bat.entry_kind == "planned"].mw.sum()), 1)
    k["battery_mw_entered_by_year"] = ent.groupby("entry_year").mw.sum().round(1).loc[2018:].to_dict()

    ep = summ[(summ.event_type == "epoch_first_operational") & (summ.event_status == "observed")]
    k["epoch_observed_sites_located"] = int(ep.dc_id.nunique())
    k["epoch_share_with_battery_entry_2020_2025"] = {
        r: {"sites_with_any": int((g.mw_entered_2020_2025 > 0).sum()), "sites": int(len(g)),
            "median_mw": round(float(g.mw_entered_2020_2025.median()), 1)}
        for r, g in ep.groupby("rule")}
    ids = set(ep.dc_id)
    L = links[links.dc_id.isin(ids) & links.r50 & links.entry_kind.isin(["operating", "retired"])
              & links.entry_year.between(2020, 2025)].drop_duplicates("battery_id")
    k["distinct_battery_mw_2020_2025_within_50mi_of_any_epoch_site"] = round(float(L.mw.sum()), 1)
    k["distinct_battery_units_2020_2025_within_50mi_of_any_epoch_site"] = int(len(L))
    k["epoch_post_window_complete_sites"] = int(ep[ep.rule == "r50"].post_window_complete.sum())
    k["epoch_sites_by_ba"] = dc[(dc.event_type == "epoch_first_operational") & (dc.event_status == "observed")] \
        .ba_code.value_counts().to_dict()
    k["ba_nearest_plant_miles_median"] = round(float(dc.ba_nearest_plant_miles.median()), 2)
    k["ba_nearest_plant_miles_max"] = round(float(dc.ba_nearest_plant_miles.max()), 2)
    k["timing_figure_points"] = timing
    return k


def main():
    os.makedirs(FIG, exist_ok=True)
    os.makedirs(RES, exist_ok=True)
    dc_all = pd.read_csv(os.path.join(DATA, "data_centers.csv"))
    dc = pd.read_csv(os.path.join(DATA, "dc_with_ba.csv"))
    bat = pd.read_csv(os.path.join(DATA, "eia860_batteries.csv"))
    summ = pd.read_csv(os.path.join(DATA, "link_summary.csv"))
    links = pd.read_csv(os.path.join(DATA, "links_long.csv"))
    panel = pd.read_csv(os.path.join(DATA, "event_time_panel.csv"))
    make_map(dc, bat)
    timing = make_timing(panel, dc)
    k = key_numbers(dc_all, dc, bat, summ, links, timing)
    with open(os.path.join(RES, "key_numbers.json"), "w") as f:
        json.dump(k, f, indent=1, default=lambda o: o.item() if hasattr(o, "item") else str(o))
    print(json.dumps({x: y for x, y in k.items() if x != "timing_figure_points"}, indent=1, default=str))


if __name__ == "__main__":
    main()
