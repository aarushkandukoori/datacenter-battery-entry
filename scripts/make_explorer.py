"""Write docs/index.html: a small explorer page for the linked data (no server, no outside scripts).

Pick a data center and a linking rule; the page shows the linked battery units on the map and the battery
MW entering each year around the event. It uses the same rules as link.py.
"""
import json
import os

import numpy as np
import pandas as pd
import shapefile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DATA = os.path.join(ROOT, "data")
DOCS = os.path.join(ROOT, "docs")


def states():
    sf = shapefile.Reader(os.path.join(DATA, "raw", "census", "cb_2024_us_state_20m"))
    paths = []
    for shp, rec in zip(sf.shapes(), sf.records()):
        if rec["STUSPS"] in ("AK", "HI", "PR"):
            continue
        pts = np.array(shp.points)
        parts = list(shp.parts) + [len(pts)]
        for a, b in zip(parts[:-1], parts[1:]):
            ring = pts[a:b]
            if len(ring) < 8:
                continue
            step = max(1, len(ring) // 120)
            paths.append([[round(x, 2), round(y, 2)] for x, y in ring[::step]])
    return paths


def main():
    os.makedirs(DOCS, exist_ok=True)
    dc = pd.read_csv(os.path.join(DATA, "dc_with_ba.csv"), dtype={"county_fips": str})
    bat = pd.read_csv(os.path.join(DATA, "eia860_batteries.csv"), dtype={"county_fips": str})
    bat["county_fips"] = bat.county_fips.str.zfill(5)
    dc["county_fips"] = dc.county_fips.str.zfill(5)
    keep = (dc.lat.between(24, 50)) & (dc.lon.between(-125, -66))
    dc = dc[keep]
    order = {"epoch_first_operational": 0, "meta_break_ground": 1, "osm_start_date": 2}
    dc = dc.assign(o=dc.event_type.map(order)).sort_values(["o", "name"])
    label = {"epoch_first_operational": "first operational", "meta_break_ground": "broke ground",
             "osm_start_date": "OSM start date"}
    sites = [{
        "id": r.dc_id, "name": r["name"], "src": r.source_dataset, "ev": label[r.event_type],
        "y": int(r.event_year), "st": r.event_status, "lat": round(r.lat, 4), "lon": round(r.lon, 4),
        "cty": r.county_fips, "cn": r.county_name, "ba": r.ba_code, "url": r.source_url,
    } for _, r in dc.iterrows()]
    bats = [[round(r.lat, 4), round(r.lon, 4), round(float(r.mw), 1), int(r.entry_year),
             0 if r.entry_kind in ("operating", "retired") else 1, r.county_fips,
             r.ba_code if isinstance(r.ba_code, str) else ""] for _, r in bat.iterrows()]
    payload = json.dumps({"sites": sites, "bats": bats, "states": states()}, separators=(",", ":"))
    html = TEMPLATE.replace("__DATA__", payload)
    with open(os.path.join(DOCS, "index.html"), "w") as f:
        f.write(html)
    print("wrote docs/index.html", len(html) // 1024, "KB,", len(sites), "sites,", len(bats), "battery units")


TEMPLATE = r"""<!DOCTYPE html>
<html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Data center openings and battery entry - explorer</title>
<style>
 body{font-family:-apple-system,"Segoe UI",Helvetica,Arial,sans-serif;margin:0;color:#222;background:#fff}
 header{padding:14px 22px 6px} h1{font-size:20px;margin:0 0 4px} p.sub{margin:0;color:#555;font-size:13px}
 .controls{display:flex;gap:14px;align-items:center;flex-wrap:wrap;padding:8px 22px}
 select{font-size:14px;padding:4px 6px;max-width:440px}
 .rules button{font-size:13px;padding:5px 10px;margin-right:4px;border:1px solid #999;background:#fff;border-radius:4px;cursor:pointer}
 .rules button.on{background:#0072B2;color:#fff;border-color:#0072B2}
 .wrap{display:flex;gap:16px;padding:0 22px;flex-wrap:wrap}
 #map{width:640px;height:380px;border:1px solid #ddd;border-radius:4px}
 .side{flex:1;min-width:380px}
 #stats{font-size:14px;line-height:1.5;margin:4px 0 8px}
 #stats b{font-size:16px}
 #bars{width:100%;height:250px}
 .meta{font-size:12px;color:#555;margin-top:6px} .meta a{color:#0072B2}
 footer{font-size:12px;color:#666;padding:10px 22px 16px}
</style></head><body>
<header><h1>Data center openings and battery storage entry</h1>
<p class="sub">Pick a site and a linking rule. Gray dots are all EIA-860 battery units; orange ones are linked to the site under the rule.</p></header>
<div class="controls">
 <label>Site <select id="site"></select></label>
 <span class="rules" id="rules">
  <button data-r="r10">10 miles</button><button data-r="r25">25 miles</button><button data-r="r50" class="on">50 miles</button><button data-r="county">same county</button><button data-r="ba">same BA</button>
 </span>
</div>
<div class="wrap">
 <svg id="map" viewBox="0 0 640 380"></svg>
 <div class="side">
  <div id="stats"></div>
  <svg id="bars" viewBox="0 0 460 250"></svg>
  <div class="meta" id="meta"></div>
 </div>
</div>
<footer>Sources - EIA Form 860 (2025 final data), Epoch AI "AI data centers" (CC BY), Meta's data center list, OpenStreetMap contributors (ODbL). Entered = in service by the end of 2025; planned = EIA proposed units.<br>Made by Aarush Kandukoori</footer>
<script>
const D = __DATA__;
const W=640,H=380,X0=-125,X1=-66.5,Y0=24.3,Y1=49.6;
const k=Math.cos(38*Math.PI/180);
const sc=Math.min(W/((X1-X0)*k),H/(Y1-Y0));
const ox=(W-(X1-X0)*k*sc)/2, oy=(H-(Y1-Y0)*sc)/2;
const px=lon=>ox+(lon-X0)*k*sc, py=lat=>H-oy-(lat-Y0)*sc;
const NS="http://www.w3.org/2000/svg";
function el(t,a,p){const e=document.createElementNS(NS,t);for(const q in a)e.setAttribute(q,a[q]);p.appendChild(e);return e}
function miles(a,b,c,d){const r=Math.PI/180,p1=a*r,p2=c*r,dp=(c-a)*r,dl=(d-b)*r;
 const h=Math.sin(dp/2)**2+Math.cos(p1)*Math.cos(p2)*Math.sin(dl/2)**2;return 2*3958.8*Math.asin(Math.sqrt(h))}
let rule="r50", site=null;
const sel=document.getElementById("site");
D.sites.forEach((s,i)=>{const o=document.createElement("option");o.value=i;
 o.textContent=`${s.name} - ${s.ev} ${s.y}${s.st==="observed"?"":" (projected)"}`;sel.appendChild(o)});
function linked(s){return D.bats.filter(b=>{
 if(rule==="county")return b[5]===s.cty; if(rule==="ba")return b[6]===s.ba;
 const m={r10:10,r25:25,r50:50}[rule]; return miles(s.lat,s.lon,b[0],b[1])<=m})}
function draw(){
 const s=D.sites[+sel.value]; site=s;
 const map=document.getElementById("map"); map.innerHTML="";
 D.states.forEach(r=>el("polyline",{points:r.map(p=>px(p[0])+","+py(p[1])).join(" "),fill:"none",stroke:"#c8c8c8","stroke-width":0.6},map));
 D.bats.forEach(b=>{if(b[0]>24&&b[0]<50&&b[1]>-125&&b[1]<-66)el("circle",{cx:px(b[1]),cy:py(b[0]),r:1.4,fill:"#bdbdbd"},map)});
 const L=linked(s);
 if(rule in {r10:1,r25:1,r50:1}){const m={r10:10,r25:25,r50:50}[rule];
  el("ellipse",{cx:px(s.lon),cy:py(s.lat),rx:m/69/Math.cos(s.lat*Math.PI/180)*k*sc,ry:m/69*sc,fill:"none",stroke:"#0072B2","stroke-dasharray":"3 2"},map)}
 L.forEach(b=>el("circle",{cx:px(b[1]),cy:py(b[0]),r:2+Math.sqrt(b[2])/4,fill:b[4]?"#fff":"#E69F00",stroke:"#E69F00","stroke-width":1.2,"fill-opacity":b[4]?0:0.85},map));
 const x=px(s.lon),y=py(s.lat);
 el("path",{d:`M${x},${y-8} L${x+7},${y+5} L${x-7},${y+5} Z`,fill:"#0072B2",stroke:"#fff","stroke-width":1.2},map);
 // yearly MW
 const yrs=[];for(let t=2015;t<=2030;t++)yrs.push(t);
 const ent={},pl={};yrs.forEach(t=>{ent[t]=0;pl[t]=0});
 L.forEach(b=>{if(b[3]>=2015&&b[3]<=2030){if(b[4])pl[b[3]]+=b[2];else ent[b[3]]+=b[2]}});
 const pre=L.filter(b=>!b[4]&&b[3]>=s.y-3&&b[3]<=s.y-1).reduce((a,b)=>a+b[2],0);
 const post=L.filter(b=>!b[4]&&b[3]>=s.y&&b[3]<=s.y+2).reduce((a,b)=>a+b[2],0);
 const postp=L.filter(b=>b[4]&&b[3]>=s.y&&b[3]<=s.y+2).reduce((a,b)=>a+b[2],0);
 const f=v=>Math.round(v).toLocaleString();
 const rn={r10:"within 10 miles",r25:"within 25 miles",r50:"within 50 miles",county:"in "+(s.cn||"the same county"),ba:"in the same BA ("+s.ba+")"}[rule];
 document.getElementById("stats").innerHTML=
  `<b>${s.name}</b>, ${s.ev} ${s.y}<br>Battery MW ${rn}:<br>`+
  `3 years before - <b>${f(pre)} MW</b> entered &nbsp; event year + 2 after - <b>${f(post)} MW</b> entered, ${f(postp)} MW planned`;
 const bars=document.getElementById("bars"); bars.innerHTML="";
 const mx=Math.max(1,...yrs.map(t=>ent[t]+pl[t]));const bw=24,l=44,bt=210,hh=180;
 [0,0.5,1].forEach(q=>{const yy=bt-q*hh;el("line",{x1:l,x2:l+yrs.length*26,y1:yy,y2:yy,stroke:"#eee"},bars);
  el("text",{x:l-4,y:yy+4,"text-anchor":"end","font-size":10,fill:"#555"},bars).textContent=f(q*mx)});
 yrs.forEach((t,i)=>{const x0=l+i*26+1;
  const h1=ent[t]/mx*hh,h2=pl[t]/mx*hh;
  if(h1>0)el("rect",{x:x0,y:bt-h1,width:bw,height:h1,fill:t<s.y?"#56B4E9":"#E69F00",rx:2},bars);
  if(h2>0)el("rect",{x:x0,y:bt-h1-h2,width:bw,height:h2,fill:"#fff",stroke:"#E69F00","stroke-dasharray":"3 2",rx:2},bars);
  if(i%3===0)el("text",{x:x0+bw/2,y:bt+14,"text-anchor":"middle","font-size":10,fill:"#555"},bars).textContent=t});
 const ex=l+(s.y-2015)*26; if(s.y>=2015&&s.y<=2030){el("line",{x1:ex,x2:ex,y1:bt-hh-6,y2:bt,stroke:"#0072B2","stroke-dasharray":"3 2"},bars);
  el("text",{x:ex+3,y:bt-hh-8,"font-size":10,fill:"#0072B2"},bars).textContent="event "+s.y}
 el("text",{x:l,y:bt+32,"font-size":10,fill:"#555"},bars).textContent="MW entering each year: blue before the event, orange after, dashed = planned";
 document.getElementById("meta").innerHTML=`Source for this site: <a href="${s.url}">${s.src}</a> &middot; ${L.length} linked battery units`;
}
document.querySelectorAll("#rules button").forEach(b=>b.addEventListener("click",()=>{
 document.querySelectorAll("#rules button").forEach(c=>c.classList.remove("on"));b.classList.add("on");rule=b.dataset.r;draw()}));
sel.addEventListener("change",draw);
window.pickSite=id=>{const i=D.sites.findIndex(s=>s.id===id);if(i>=0){sel.value=i;draw()}};
draw();
</script></body></html>
"""

if __name__ == "__main__":
    main()
