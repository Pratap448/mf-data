"""MSCI index levels (INR, net total return) from MSCI's public end-of-day data service.

Indices are listed in config/msci_indices.csv (name, MSCI code, variant NETR/GRTD/STRD, currency).
Fetched year by year from config.HISTORY_START; returned as (index, date, tri) rows for the benchmark file.
"""
import time, datetime as dt
import pandas as pd, requests
from . import config as C

URL = ("https://app2.msci.com/products/service/index/indexmaster/getLevelDataForGraph?currency_symbol={cur}"
       "&index_variant={var}&start_date={s}&end_date={e}&data_frequency=DAILY&index_codes={code}")


def fetch(code, variant="NETR", currency="INR", start=None, end=None):
    start = pd.Timestamp(start or C.HISTORY_START)
    end = pd.Timestamp(end or dt.date.today())
    rows = []
    y = start
    while y <= end:
        e = min(pd.Timestamp(y.year, 12, 31), end)
        url = URL.format(cur=currency, var=variant, s=y.strftime("%Y%m%d"), e=e.strftime("%Y%m%d"), code=code)
        for i in range(4):
            try:
                r = requests.get(url, headers=C.HTTP_HEADERS, timeout=60)
                r.raise_for_status()
                js = r.json()
                break
            except Exception:
                if i == 3:
                    raise
                time.sleep(5 * (i + 1))
        for ix in js.get("indexes", {}).get("INDEX_LEVELS", []) or []:
            rows.append((str(ix.get("calc_date")), ix.get("level_eod")))
        y = e + pd.Timedelta(days=1)
        time.sleep(0.5)
    df = pd.DataFrame(rows, columns=["date", "tri"])
    df["date"] = pd.to_datetime(df["date"], format="%Y%m%d", errors="coerce")
    df["tri"] = pd.to_numeric(df["tri"], errors="coerce")
    return df.dropna().drop_duplicates("date").sort_values("date")


def table():
    f = C.CONFIG / "msci_indices.csv"
    return pd.read_csv(f) if f.exists() else pd.DataFrame(columns=["name", "code", "variant", "currency"])


def _previous(name):
    """Series already in data/benchmark_tri.csv.gz (so the daily run only fetches the last few days)."""
    f = C.OUT / "benchmark_tri.csv.gz"
    if not f.exists():
        return None
    try:
        d = pd.read_csv(f)
        d = d[d["index"] == name]
        if d.empty:
            return None
        d["date"] = pd.to_datetime(d["date"])
        return d.set_index("date").tri.sort_index()
    except Exception:
        return None


def series(name, log=print):
    """INR net-total-return level for an index listed in config/msci_indices.csv, or None."""
    t = table()
    t = t[t.name.str.upper() == str(name).upper()]
    if t.empty:
        return None
    r = t.iloc[0]
    prev = _previous(r["name"])
    start = None if prev is None or len(prev) < 250 else prev.index[-1] - pd.Timedelta(days=10)
    try:
        new = fetch(r.code, r.variant, r.currency, start=start)
        new = new.set_index("date").tri
    except Exception as e:
        log(f"  Benchmark {name}: MSCI fetch failed ({e}); keeping previous data")
        return prev
    if prev is None or start is None or new.empty:
        return new if len(new) else prev
    base = new.index[0]
    if base in prev.index and prev[base] > 0:
        new = new / new[base] * prev[base]  # MSCI restates rarely; keep the stored chain continuous
    return pd.concat([prev[prev.index < base], new]).sort_index()
