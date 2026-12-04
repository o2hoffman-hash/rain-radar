#!/usr/bin/env python3
"""Collect open IMS (Israel Meteorological Service) data for the rain-radar page.

  python collect.py obs <outdir>   # station rain (every ~10 min)
  python collect.py fc  <outdir>   # IMS hourly forecast per town (every ~3 h)

Data source: Israel Meteorological Service (ims.gov.il). IMS is not responsible
for the data and is not a party to its publication.
"""
import gzip, json, math, os, sys, time, urllib.request
from datetime import datetime, timedelta, timezone

BASE = "https://ims.gov.il/he"
UA = {"User-Agent": "rain-radar personal page (github actions)", "Accept": "application/json"}


def get(path, tries=3, timeout=90):
    for i in range(tries):
        try:
            req = urllib.request.Request(BASE + path, headers=UA)
            with urllib.request.urlopen(req, timeout=timeout) as r:
                return json.loads(r.read().decode("utf-8"))["data"]
        except Exception as e:  # noqa
            if i == tries - 1:
                raise
            time.sleep(5 * (i + 1))


def num(v):
    try:
        f = float(v)
        return None if math.isnan(f) else f
    except (TypeError, ValueError):
        return None


def wjson(path, obj, gz=False):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    data = json.dumps(obj, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    if gz:
        data = gzip.compress(data)
    with open(path, "wb") as f:
        f.write(data)


def rjson(path, default):
    try:
        with open(path, "rb") as f:
            raw = f.read()
        if path.endswith(".gz"):
            raw = gzip.decompress(raw)
        return json.loads(raw)
    except Exception:
        return default


# ---------------------------------------------------------------- stations
def collect_obs(out):
    meta = {}
    for param in get("/all_observation_stations_data/").values():
        for s in param.values():
            meta.setdefault(s["sid"], {"name": s["name"], "lat": num(s["lat"]), "lon": num(s["lon"]), "alt": num(s.get("hight"))})

    d = get("/hourly_observations_full")
    m = d["hourly_observations_map"]
    times = sorted(m)
    latest = {}
    for t in times:                      # later times overwrite earlier ones
        for sid, v in m[t].items():
            if v.get("R24") is not None or v.get("Rain") is not None:
                latest[sid] = (t, v)

    stations = []
    for sid, (t, v) in latest.items():
        mt = meta.get(sid)
        if not mt or mt["lat"] is None:
            continue
        stations.append({
            "id": int(sid), "name": mt["name"], "lat": mt["lat"], "lon": mt["lon"], "alt": mt["alt"],
            "t": t,  # Israel standard time (UTC+2)
            "r10": num(v.get("Rain")), "r1": num(v.get("R01")), "r3": num(v.get("R03")),
            "r6": num(v.get("R06")), "r12": num(v.get("R12")), "r24": num(v.get("R24")), "r48": num(v.get("R48")),
            "td": num(v.get("TD")), "rh": num(v.get("RH")), "ws": num(v.get("WS")), "wsmax": num(v.get("WSmax")), "wd": num(v.get("WD")),  # m/s, degrees (from)
        })
    stations.sort(key=lambda s: s["id"])

    # hourly archive: sum 10-minute Rain into the hour it ends in, per station
    hourly = {}
    for sid, ch in d.get("hourly_observations_charts", {}).items():
        series = ((ch or {}).get("parameters") or {}).get("Rain", {}).get("times") or {}
        for ts, val in series.items():
            r = num(val)
            if r is None:
                continue
            # 10-min value stamped at end of interval: 12:10..13:00 -> hour "12"
            dt = datetime.strptime(ts, "%Y-%m-%d %H:%M:%S") - timedelta(minutes=10)
            key = dt.strftime("%Y-%m-%d %H")
            h = hourly.setdefault(key, {}).setdefault(sid, [0.0, 0])
            h[0] += r
            h[1] += 1
    by_month = {}
    for key, sts in hourly.items():
        for sid, (tot, n) in sts.items():
            if n == 6:  # only complete hours
                by_month.setdefault(key[:7], {}).setdefault(sid, {})[key[8:]] = round(tot, 1)
    for month, sts in by_month.items():
        path = f"{out}/obs_hourly/{month}.json"
        arc = rjson(path, {"note": "mm per hour, key 'DD HH' = hour starting HH, Israel standard time", "stations": {}})
        for sid, hrs in sts.items():
            arc["stations"].setdefault(sid, {}).update(hrs)
        wjson(path, arc)
    # ---- rain days 08:00 -> 08:00 (Israel standard time, the IMS convention) ----
    if times:
        # rain day = 08:00 -> 08:00 Israel standard time, decided by the clock (not by the
        # newest IMS reading, which lags ~20-30 min), so the counter resets right at 08:00
        now = datetime.now(timezone.utc).replace(tzinfo=None) + timedelta(hours=2)
        day0 = now.replace(hour=8, minute=0, second=0, microsecond=0)
        if now < day0:
            day0 -= timedelta(days=1)
        months = {(day0 - timedelta(days=k)).strftime("%Y-%m") for k in range(9)}
        arcs = {m: rjson(f"{out}/obs_hourly/{m}.json", {"stations": {}})["stations"] for m in months}
        charts = d.get("hourly_observations_charts", {})

        for st in stations:
            sid = str(st["id"])
            series = (((charts.get(sid) or {}).get("parameters") or {}).get("Rain") or {}).get("times") or {}
            slots = {}
            for ts, val in series.items():
                r = num(val)
                if r is not None:
                    slots[datetime.strptime(ts, "%Y-%m-%d %H:%M:%S")] = r

            def hour_mm(t):  # hour starting t: from the 10-min series when complete, else the archive
                vals = [slots.get(t + timedelta(minutes=10 * k)) for k in range(1, 7)]
                if all(v is not None for v in vals):
                    return sum(vals)
                return (arcs.get(t.strftime("%Y-%m")) or {}).get(sid, {}).get(t.strftime("%d %H"))

            after = [v for t, v in slots.items() if t > day0]
            st["rd0"] = round(sum(after), 1) if after else None   # since 08:00 today (None = no reading yet)
            days = []
            for k in range(1, 8):                                  # last 7 complete rain days
                start = day0 - timedelta(days=k)
                vals = [hour_mm(start + timedelta(hours=h)) for h in range(24)]
                got = [v for v in vals if v is not None]
                days.append([start.strftime("%Y-%m-%d"), round(sum(got), 1) if got else None, len(got) == 24])
            st["rd1"] = days[0][1]
            st["days"] = days
        rain_day_start = day0.strftime("%Y-%m-%d %H:%M")
    else:
        rain_day_start = None
    wjson(f"{out}/latest_obs.json", {"updated": datetime.now(timezone.utc).isoformat(timespec="seconds"),
                                       "time_zone": "IST (UTC+2)", "rain_day": "08:00-08:00 IST", "rain_day_start": rain_day_start, "stations": stations})
    print(f"obs: {len(stations)} stations, latest {times[-1] if times else '-'}")
    try:
        collect_alerts(out)
    except Exception as e:  # warnings must never break the station update
        print("alerts failed", e)


def collect_alerts(out):
    a = get("/ims_alerts")
    types = {k: v.get("name") for k, v in ((a.get("warnings_metadata") or {}).get("ims_warning_type") or {}).items()}
    alerts = []
    for x in a.get("alerts") or []:
        text = " ".join((x.get("full_he") or "").split())
        if not text:
            continue
        alerts.append({"sev": int(x.get("severity_id") or 0), "type": types.get(str(x.get("warning_type_id"))),
                       "from": x.get("valid_from"), "to": x.get("valid_to"), "sent": x.get("sent"), "text": text})
    alerts.sort(key=lambda z: (-z["sev"], z["to"] or ""))
    wjson(f"{out}/alerts.json", {"updated": datetime.now(timezone.utc).isoformat(timespec="seconds"),
                                  "time_zone": "Israel local time", "alerts": alerts})
    print(f"alerts: {len(alerts)}")


# ---------------------------------------------------------------- forecasts
def collect_fc(out):
    from concurrent.futures import ThreadPoolExecutor
    t0 = time.time()
    first = get("/city_portal/1")
    locs = first["locations"]
    wdir = {k: num(v.get("direction")) for k, v in (first.get("wind_directions") or {}).items()}

    def one(item):
        lid, li = item
        if time.time() - t0 > 600:          # stay well inside the job time limit
            return None
        try:
            d = first if lid == "1" else get(f"/city_portal/{lid}", tries=2, timeout=30)
        except Exception as e:  # skip a town that fails, keep going
            print("skip", lid, e)
            return None
        hrs, created, daily = [], None, []
        for day in sorted(d.get("forecast_data", {})):
            for hh, v in sorted((d["forecast_data"][day].get("hourly") or {}).items()):
                hrs.append([v.get("forecast_time", f"{day} {hh}:00")[:16], num(v.get("rain")), num(v.get("rain_chance")),
                            num(v.get("wind_speed")), num(v.get("gust_speed")), wdir.get(str(v.get("wind_direction_id"))),
                            num(v.get("precise_temperature") or v.get("temperature"))])
                created = created or v.get("created")
            dd = d["forecast_data"][day].get("daily") or {}
            if dd:
                daily.append([day, dd.get("weather_code"), num(dd.get("minimum_temperature")), num(dd.get("maximum_temperature"))])
        return {"id": int(lid), "name": li.get("name"), "lat": num(li.get("lat")), "lon": num(li.get("lon")), "h": hrs, "d": daily, "_c": created}

    with ThreadPoolExecutor(6) as ex:
        result = [r for r in ex.map(one, locs.items()) if r]
    issued = next((r["_c"] for r in result if r["_c"]), None)
    for r in result:
        r.pop("_c", None)
    print(f"fc fetch took {time.time() - t0:.0f}s")
    stamp = datetime.now(timezone.utc)
    codes = {k: (v or {}).get("desc") for k, v in (first.get("weather_codes") or {}).items()}
    country = {day: ((first["forecast_data"][day].get("country") or {}).get("description") or "").strip()
               for day in sorted(first.get("forecast_data") or {})}
    obj = {"codes": codes, "country": country, "updated": stamp.isoformat(timespec="seconds"), "issued": issued,
           "time_zone": "Israel local time", "fields": ["time", "rain_mm", "rain_chance_pct", "wind_kmh", "gust_kmh", "wind_from_deg", "temp_c"],
           "daily_fields": ["date", "weather_code", "min_c", "max_c"], "locations": result}
    wjson(f"{out}/ims_fc.json", obj)
    wjson(f"{out}/ims_fc_archive/{stamp:%Y-%m}/{stamp:%Y-%m-%d_%H}.json.gz", obj, gz=True)
    print(f"fc: {len(result)} towns, issued {issued}")
    try:
        collect_coasts(out, locs)
    except Exception as e:
        print("coasts failed", e)


def collect_coasts(out, locs):
    d = get("/coasts_forecasts_map/")
    coasts = {}
    for period in sorted(d):
        for cid, it in (d[period].get("items") or {}).items():
            f, ex = it.get("forecast") or {}, it.get("extra") or {}
            li = locs.get(str(ex.get("lid"))) or {}
            c = coasts.setdefault(cid, {"id": int(cid), "name": li.get("name"), "lat": num(li.get("lat")), "lon": num(li.get("lon")), "periods": []})
            c["periods"].append({"from": f.get("valid_from"), "to": f.get("valid_to"), "sea_temp": num(f.get("sea_temp")),
                                 "wave_cm": [num(f.get("wave_height_from")), num(f.get("wave_height_to"))],
                                 "wind_kmh": [num(f.get("wind_speed_from")), num(f.get("wind_speed_to"))],
                                 "wind_from_deg": [num(f.get("wind_dir_from")), num(f.get("wind_dir_to"))]})
    wjson(f"{out}/coasts.json", {"updated": datetime.now(timezone.utc).isoformat(timespec="seconds"),
                                 "time_zone": "Israel local time", "coasts": list(coasts.values())})
    print(f"coasts: {len(coasts)}")


if __name__ == "__main__":
    mode, out = sys.argv[1], sys.argv[2]
    {"obs": collect_obs, "fc": collect_fc}[mode](out)
