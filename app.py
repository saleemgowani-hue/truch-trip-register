import base64
import calendar
import importlib
import re
import time
from datetime import date, datetime, timedelta
from html import escape
from pathlib import Path
from urllib.parse import quote

import pandas as pd
import streamlit as st

import db
import reports as R

# GitHub par naya code aane ke baad Streamlit purane db.py / reports.py ko memory me rakh sakta hai.
# Code badalne par VERSION teeno file me ek saath badhayein.
VERSION = 3
if getattr(db, "VERSION", 0) != VERSION or getattr(R, "VERSION", 0) != VERSION:
    db = importlib.reload(db)
    R = importlib.reload(R)

st.set_page_config(page_title="Truck Trip Register", page_icon="🚛", layout="wide", initial_sidebar_state="collapsed")
try:
    db.init()
except db.SetupError as e:
    st.error(str(e))
    if e.update:
        st.write("Neeche ka code copy karke Supabase ke SQL Editor me paste karein, **Ctrl + A** dabakar "
                 "**RUN** karein. Phir yeh page refresh karein.")
        st.code(Path(__file__).with_name("supabase_update.sql").read_text(encoding="utf-8"), language="sql")
    st.stop()
S = st.session_state
CC = st.column_config

PAGES = [("dash", "1. Dashboard", "#1257B0"), ("entry", "2. Daily Trip Entry", "#2E7D32"),
         ("expense", "3. Vehicle Expense", "#B45309"), ("driver", "4. Driver Ledger", "#6A1B9A"),
         ("staff", "5. Staff Payment", "#00697A"), ("owner", "6. Vehicle Owner Payment", "#AD1457"),
         ("papers", "7. Truck Papers", "#C62828"), ("report", "8. Trip Report", "#3949AB"),
         ("master", "9. Master & Setup", "#455A64")]
MODES = ["Cash", "UPI", "Bank", "Cheque", "Udhaar"]
CATS = ["Diesel", "Driver Bhatta", "Toll", "Tyre", "Repair / Service", "Loading / Unloading", "RTO / Challan", "Other"]
st.html("<style>.block-container{padding-top:3.2rem;padding-bottom:2rem}"
        "[data-testid=stSidebar],[data-testid=stSidebarCollapsedControl]{display:none}"
        ".hd{background:#16204A;color:#fff;padding:12px 18px;border-radius:8px;display:flex;gap:16px;align-items:center}"
        ".hd img{height:64px;max-width:150px;object-fit:contain;background:#fff;border-radius:4px;padding:3px}"
        ".hd b{font-size:22px;display:block;line-height:1.25}.hd span{color:#8FD3FF;font-size:13px;display:block}"
        ".hd i{color:#FFC04D;font-size:13px}"
        ".cards{display:grid;grid-template-columns:repeat(auto-fit,minmax(165px,1fr));gap:10px}"
        ".cd{border:2px solid;border-radius:6px;padding:9px 6px;text-align:center;background:#fff}"
        ".cd small{color:#444;display:block;font-size:12px}.cd b{font-size:17px}"
        + "".join(f".st-key-nav_{k} button{{background:{c};color:#fff;border:0}}"
                  f".st-key-nav_{k} button:hover{{background:{c};color:#fff;filter:brightness(1.15)}}"
                  f".st-key-nav_{k} button p{{font-weight:600;font-size:14px}}" for k, _, c in PAGES)
        + f".st-key-nav_{S.get('page', 'dash')} button{{background:#16204A;box-shadow:inset 0 -4px #FFC04D}}"
        ".st-key-save_trip button{background:#0B8043;color:#fff;border:0}"
        ".st-key-del_trip button:not(:disabled){background:#C62828;color:#fff;border:0}</style>")
COLORS = ["#1A3FB0", "#00697A", "#C62828", "#3949AB", "#B45309", "#6A1B9A", "#2E7D32", "#AD1457"]


def flash(msg):
    S.flash = msg
    st.rerun()


def go(page):
    S.page = page


def pick(label, options, value=None, **kw):
    """Dropdown jisme naya naam bhi type kar sakte hain."""
    kw.setdefault("placeholder", "Chunein ya naya likhein")
    return st.selectbox(label, options, index=options.index(value) if value in options else None,
                        accept_new_options=True, **kw)


def rs(n, dec=0):
    return "₹ " + db.inr(n, dec)


def cards(items):
    """items: (naam, value, rang)"""
    st.html("<div class=cards>" + "".join(
        f"<div class=cd style='border-color:{c}'><small>{escape(a)}</small><b style='color:{c}'>{escape(str(b))}</b></div>"
        for a, b, c in items) + "</div>")


def mname(m):
    return date.fromisoformat(m + "-01").strftime("%B %Y")


def period(key, default_all=False):
    """Mahina, sabhi, ya date se date tak -> (d1, d2, naam)"""
    this = db.today().strftime("%Y-%m")
    opts = sorted({this, *db.months(), *S.get("xmonths", [])}, reverse=True) + ["ALL", "RANGE"]
    c = st.columns(3)
    m = c[0].selectbox("Mahina", opts, index=opts.index("ALL") if default_all else opts.index(this), key="pm" + key,
                       format_func=lambda o: {"ALL": "Sabhi mahine", "RANGE": "Date se date tak"}.get(o) or mname(o))
    if m == "ALL":
        return "2000-01-01", "2100-12-31", "Sabhi mahine"
    if m != "RANGE":
        return m + "-01", m + "-31", mname(m)
    a = c[1].date_input("Kab se", db.today().replace(day=1), format="DD-MM-YYYY", key="pa" + key)
    b = c[2].date_input("Kab tak", db.today(), format="DD-MM-YYYY", key="pb" + key)
    if a > b:
        st.error("'Kab se' ki date 'Kab tak' se pehle honi chahiye.")
        st.stop()
    return str(a), str(b), f"{a:%d-%m-%Y} se {b:%d-%m-%Y}"


def csv_bytes(df):
    return df.to_csv(index=False).encode("utf-8-sig")


def grid(rows, cfg, key, table, pk="id", height="auto", deletable=True, check=None):
    """Table jisme seedha sudhar aur delete ho sake. cfg: field -> column_config"""
    df = pd.DataFrame(rows)[[pk] + [f for f in cfg if f != pk]] if rows else None
    if df is None:
        return
    for f in ("date", "licence_expiry"):
        if f in df:
            df[f] = pd.to_datetime(df[f]).dt.date
    if deletable:
        df.insert(0, "del", False)
    sig = f"{key}{hash(tuple(r[pk] for r in rows))}{S.get('gn', 0)}"
    ed = st.data_editor(df, hide_index=True, width="stretch", key=sig, height=height,
                        column_config={pk: None, "del": CC.CheckboxColumn("Delete"), **cfg})
    old = {r[pk]: r for r in rows}
    ups, dels = [], []
    for r in ed.to_dict("records"):
        if r.pop("del", False):
            dels.append(r[pk])
            continue
        for f, v in r.items():
            if v is None or (not isinstance(v, str) and pd.isna(v)):
                r[f] = old[r[pk]][f] if isinstance(old[r[pk]][f], (int, float)) and f not in ("litres",) else (
                    None if f in ("litres", "licence_expiry") else "")
            elif isinstance(v, (date, pd.Timestamp)):
                r[f] = str(v)[:10]
        if any(r[f] != old[r[pk]][f] for f in r):
            ups.append(r)
    if st.button(f"Badlav save karein ({len(ups)} sudhar, {len(dels)} delete)", key="b" + sig, disabled=not (ups or dels)):
        err = check(ups, dels) if check else None
        if err:
            st.error(err)
            return
        db.save_rows(table, ups, dels, pk)
        S.gn = S.get("gn", 0) + 1
        flash("Badlav save ho gaye.")


# ---------- login ----------
if not S.get("ok"):
    _, mid, _ = st.columns([1, 1.3, 1])
    with mid:
        st.title("🚛 Truck Trip Register")
        with st.form("login"):
            pw = st.text_input("Password", type="password")
            if st.form_submit_button("Login", type="primary", width="stretch"):
                if db.check_password(pw):
                    S.ok = True
                    st.rerun()
                time.sleep(1.5)
                st.error("Password galat hai.")
        st.caption("SSG Softech Solution | 9993199719")
    st.stop()

page = S.setdefault("page", "dash")
company = db.get("company")


@st.cache_data(show_spinner=False, max_entries=5)
def logo_uri(name):
    b = db.read_file(name)
    return f"data:image/{'png' if name.endswith('png') else 'jpeg'};base64," + base64.b64encode(b).decode() if b else ""


logo = logo_uri(db.get("logo")) if db.get("logo") else ""
info = " | ".join(f"{a}{db.get(k)}" for a, k in (("GSTIN: ", "gstin"), ("Mob: ", "mobile"), ("", "address")) if db.get(k))
hc = st.columns([8, 1], vertical_alignment="center")
hc[0].html("<div class=hd>" + (f"<img src='{logo}'>" if logo else "") + f"<div><b>{escape(company or 'Truck Trip Register')}</b>"
           + (f"<span>{escape(info)}</span>" if info else "")
           + f"<i>{escape(db.get('tagline') or 'Trip, Diesel, Freight, Driver, Staff aur Owner Ledger')}</i></div></div>")
if hc[1].button("Logout", width="stretch"):
    S.clear()
    st.rerun()
with st.container(horizontal=True, gap="small"):
    for k, label, _ in PAGES:
        st.button(label, key=f"nav_{k}", on_click=go, args=(k,))
if S.get("flash"):
    st.success(S.pop("flash"))

all_papers = db.papers()
due = [p for p in all_papers if p["status"] != "OK"]
if due and page != "papers":
    ex = sum(p["status"] == "EXPIRED" for p in due)
    st.error(f"⚠️ Truck papers: {ex} expire ho chuke, {len(due) - ex} jaldi expire honge.")


def paper_rows(rows):
    df = pd.DataFrame([{"Truck": p["truck"], "Paper": p["type"], "Number": p["number"],
                        "Expiry": R.dmy(p["expiry"]), "Halat": db.days_text(p["days"]),
                        "Status": R.STATUS[p["status"]][1]} for p in rows])
    col = {v[1]: v[0] for v in R.STATUS.values()}
    st.dataframe(df.style.map(lambda v: f"color:{col[v]};font-weight:700", subset=["Status"]),
                 hide_index=True, width="stretch")


MONEY = CC.NumberColumn(format="₹ %.2f")


def money(label, **kw):
    return CC.NumberColumn(label, format="₹ %.2f", **kw)


# ---------- dashboard ----------
if page == "dash":
    d1, d2, title = period("dash")
    data = db.by_vehicle(d1, d2)
    trucks = db.q("SELECT * FROM trucks ORDER BY number")
    T = {k: sum(v[k] for v in data.values()) for k in ("trips", "weight", "freight", "expense", "norate")}
    today_n = db.q("SELECT COUNT(*) n FROM trips WHERE date=?", str(db.today()))[0]["n"]
    cards([("AAJ KI TRIPS", today_n, "#2E7D32"), ("KUL TRIPS", T["trips"], "#1A3FB0"),
           ("KUL WEIGHT", f"{T['weight']:,.3f} MT", "#00697A"), ("KUL FREIGHT", rs(T["freight"]), "#3949AB"),
           ("GAADI KHARCHA", rs(T["expense"]), "#C62828"),
           ("FREIGHT - KHARCHA", rs(T["freight"] - T["expense"]), "#6A1B9A"), ("PAPERS RENEW", len(due), "#B45309")])
    if T["norate"]:
        st.warning(f"{T['norate']} trips me rate nahi hai, unka freight 0 gina gaya hai. "
                   "Rate 'Daily Trip Entry' ki table me bhar sakte hain.")
    if data:
        own = {t["number"]: t["owner"] for t in trucks}
        st.subheader(f"Gaadi ka hisab: {title}")
        st.dataframe(pd.DataFrame([{"Vehicle": k, "Owner": own.get(k, ""), "Trips": v["trips"], "Weight (MT)": v["weight"],
                                    "Freight": v["freight"], "Kharcha": v["expense"], "Bachat": v["freight"] - v["expense"]}
                                   for k, v in sorted(data.items(), key=lambda z: -z[1]["trips"])]),
                     hide_index=True, width="stretch",
                     column_config={"Weight (MT)": CC.NumberColumn(format="%.3f"), "Freight": MONEY, "Kharcha": MONEY, "Bachat": MONEY})
    st.subheader("Kisko kitna dena baaki hai (aaj tak)")
    total_data, dues = db.by_vehicle("2000-01-01", "2100-12-31"), []
    paid = {}
    for r in db.ledger("owner"):
        paid[r["party"]] = r["bal"]
    for o in sorted({t["owner"] for t in trucks if t["owner"]} | set(paid)):
        dues.append(("Vehicle Owner", o, sum(z["net"] for z in db.owner_lines(o, None, None, trucks, total_data)) + paid.get(o, 0)))
    for kind, label in (("driver", "Driver"), ("staff", "Staff")):
        dues += [(label, k, v) for k, v in {r["party"]: r["bal"] for r in db.ledger(kind)}.items()]
    dues = [z for z in dues if abs(z[2]) >= 0.005]
    if dues:
        st.dataframe(pd.DataFrame([{"Kaun": a, "Naam": b, "Dena baaki": max(v, 0), "Zyada diya (advance)": max(-v, 0)} for a, b, v in dues]),
                     hide_index=True, width="stretch", column_config={"Dena baaki": MONEY, "Zyada diya (advance)": MONEY})
    else:
        st.info("Abhi kisi ka hisab baaki nahi hai.")
    st.subheader("Papers jinhe renew karna hai")
    if due:
        paper_rows(due)
    else:
        st.info("Bhare hue sabhi papers valid hain." if all_papers else "Abhi kisi truck ke papers nahi bhare.")
    lim = str(db.today() + timedelta(days=int(db.get("remind_days", "30"))))
    lic = db.q("SELECT name, licence_expiry FROM drivers WHERE licence_expiry<=? ORDER BY licence_expiry", lim)
    if lic:
        st.warning("Driver licence renew karein: " + ", ".join(f"{r['name']} ({R.dmy(r['licence_expiry'])})" for r in lic))

# ---------- trip entry ----------
elif page == "entry":
    top = st.container()
    n = S.setdefault("entry_n", 0)
    last = S.get("last", {})
    now = db.now()
    start = int(db.get("day_start", "7"))
    work_day = (now - timedelta(days=1)).date() if now.hour < start else now.date()
    V, M, D = db.names("trucks"), db.names("materials"), db.names("drivers")
    with st.form("entry", border=True):
        st.markdown("**Nayi trip likhein**")
        c = st.columns(4)
        d = c[0].date_input("Date", last.get("date", work_day), format="DD-MM-YYYY", key=f"d{n}")
        with c[1]:
            v = pick("Vehicle No.", V, last.get("vehicle"), key=f"v{n}")
        with c[2]:
            dr = pick("Driver Name", D, last.get("driver"), key=f"dr{n}")
        with c[3]:
            mt = pick("Coal Material", M, last.get("material"), key=f"m{n}")
        c = st.columns([1, 1, 1, 1, 1.2, 1.2])
        lr = c[0].text_input("LR No.", key=f"lr{n}")
        w = c[1].number_input("Net Weight (MT)", 0.0, value=None, step=0.01, format="%.3f", placeholder="32.820", key=f"w{n}")
        rate = c[2].number_input("Rate/MT (₹)", 0.0, value=None, step=1.0, placeholder="Master wala", key=f"rt{n}",
                                 help="Khali chhodne par Master & Setup me likha material ka rate lagega.")
        t = c[3].text_input("Time", placeholder="14:03 ya 1403", key=f"t{n}")
        ch = c[4].text_input("Challan no.", key=f"c{n}")
        rm = c[5].text_input("Remarks", key=f"r{n}")
        c = st.columns([1, 3], vertical_alignment="center")
        ok = c[0].form_submit_button("+ Trip Save", key="save_trip", width="stretch")
        force = c[1].checkbox("Aisi hi trip pehle se ho to bhi save karein", key=f"f{n}")
    if ok:
        tm = db.parse_time(t) if t.strip() else ""
        if not (d and db.clean_vehicle(v) and db.clean(mt) and w):
            st.error("Date, vehicle, material aur weight bharna zaroori hai.")
        elif tm is None:
            st.error("Time sahi nahi hai. Aise likhein: 14:03, ya khali chhod dein.")
        elif w > 100:
            st.error("Weight 100 MT se zyada hai. KG nahi, MT me likhein (jaise 32.820).")
        elif not force and (same := db.find_lr(lr)):
            st.warning(f"LR No. {db.clean(lr)} pehle se likha hai: {same[0]['vehicle']}, {R.dmy(same[0]['date'])}. "
                       "Phir bhi save karna ho to tick lagakar dobara save karein.")
        elif not force and db.find_dup(d, v, tm, w):
            st.warning("Aisi trip pehle se likhi hai (same truck, date aur " + ("time" if tm else "weight") + "). "
                       "Phir bhi save karni ho to tick lagakar dobara save karein.")
        else:
            if rate is None:
                got = db.q("SELECT rate FROM materials WHERE name=?", db.clean(mt))
                rate = got[0]["rate"] if got else 0
            db.add_trips([dict(date=str(d), vehicle=v, material=mt, net_wt=w, time=tm, driver=dr, challan=ch, remark=rm, rate=rate, lr_no=lr)])
            S.last = dict(date=d, vehicle=db.clean_vehicle(v), material=db.clean(mt), driver=db.clean(dr))
            S.entry_n = n + 1
            flash(f"Trip save ho gayi: {db.clean_vehicle(v)}, {w:.3f} MT, freight {rs(round(w * rate, 2), 2)}")
    st.caption(f"Raat 12 se subah {start} baje tak date apne aap pichhle din ki aati hai. Yeh samay Master & Setup me badal sakte hain.")

    fk = str(S.get("fn", 0))
    d1, d2, title = period("trip" + fk)
    c = st.columns([2, 2, 2, 1], vertical_alignment="bottom")
    fv = c[0].multiselect("Vehicle", V, placeholder="ALL", key="fv" + fk)
    fd = c[1].multiselect("Driver", D, placeholder="ALL", key="fd" + fk)
    fm = c[2].multiselect("Material", M, placeholder="ALL", key="fm" + fk)
    if c[3].button("Reset", width="stretch"):
        S.fn = int(fk) + 1
        st.rerun()
    asc = db.trips(d1, d2, fv, fm, fd)
    with top:
        big = R.summary(asc, "material")
        cards([(a + " LIFTED", f"{wt:,.3f} MT ({k} Trips)", COLORS[i % len(COLORS)]) for i, (a, k, wt) in enumerate(big[:5])]
              + [("TOTAL WEIGHT", f"{R.total(asc):,.3f} MT ({len(asc)} Tr)", "#16204A"),
                 ("TOTAL FREIGHT", rs(sum(r["freight"] for r in asc)), "#0B8043")])
        st.caption(title + (" | " + ", ".join(fv + fd + fm) if fv or fd or fm else ""))
    if not asc:
        st.info("Is chunav me koi trip nahi hai.")
    else:
        rows = asc[::-1]
        df = pd.DataFrame([{"sel": False, "id": r["id"], "lr_no": r["lr_no"] or "", "date": date.fromisoformat(r["date"]), "vehicle": r["vehicle"],
                            "driver": r["driver"], "material": r["material"], "net_wt": r["net_wt"], "rate": r["rate"],
                            "freight": r["freight"], "time": r["time"], "challan": r["challan"] or "", "remark": r["remark"] or ""}
                           for r in rows])
        btn = st.container(horizontal=True)
        ed = st.data_editor(df, hide_index=True, width="stretch", height=460,
                            key=f"ed{hash(tuple(df['id']))}{S.get('ed_n', 0)}", disabled=["id", "freight"], column_config={
            "sel": CC.CheckboxColumn("Chunein", width="small"), "id": CC.NumberColumn("ID", format="%d", width="small"),
            "date": CC.DateColumn("Date", format="DD-MM-YYYY", required=True),
            "vehicle": CC.SelectboxColumn("Vehicle No.", options=V, required=True),
            "driver": CC.SelectboxColumn("Driver Name", options=[""] + D),
            "material": CC.SelectboxColumn("Coal Material", options=M, required=True),
            "net_wt": CC.NumberColumn("Weight (MT)", format="%.3f", min_value=0.001, max_value=100, required=True),
            "rate": money("Rate/MT", min_value=0, required=True), "freight": money("Freight"),
            "lr_no": "LR No.", "time": "Time", "challan": "Challan", "remark": "Remarks"})
        old = {r["id"]: r for r in rows}
        recs = [{**r, "date": str(r["date"])[:10], **{k: r[k] or "" for k in ("lr_no", "driver", "time", "challan", "remark")}}
                for r in ed.to_dict("records")]
        chosen = [r["id"] for r in recs if r["sel"]]
        ups = [r for r in recs if any(r[k] != (old[r["id"]][k] or ("" if isinstance(r[k], str) else 0)) for k in db.FIELDS)]

        def done(msg):
            S.ed_n = S.get("ed_n", 0) + 1
            flash(msg)
        with btn:
            if st.button(f"Badlav save ({len(ups)})", type="primary", disabled=not ups):
                bad = [r["time"] for r in ups if r["time"] and not db.parse_time(r["time"])]
                if bad:
                    st.error("Time sahi nahi hai: " + ", ".join(bad))
                else:
                    db.save_edits([{**r, "time": db.parse_time(r["time"]) or ""} for r in ups], [])
                    done("Badlav save ho gaye.")
            with st.popover(f"Assign Driver ({len(chosen)})", disabled=not chosen):
                nd = st.selectbox("Driver", D, index=None, placeholder="Chunein")
                if st.button("Chuni hui trips me lagayein", disabled=not nd):
                    db.save_rows("trips", [{"id": i, "driver": nd} for i in chosen])
                    done(f"{len(chosen)} trips me driver {nd} lag gaya.")
            with st.popover(f"Rate lagayein ({len(chosen)})", disabled=not chosen):
                nr = st.number_input("Rate/MT (₹)", 0.0, value=None)
                if st.button("Chuni hui trips me rate lagayein", disabled=nr is None):
                    db.save_rows("trips", [{"id": i, "rate": nr} for i in chosen])
                    done(f"{len(chosen)} trips me rate lag gaya.")
            with st.popover(f"Delete ({len(chosen)})", disabled=not chosen):
                st.write(f"{len(chosen)} trips hamesha ke liye delete hongi.")
                if st.button("Haan, delete karein", key="del_trip"):
                    db.save_edits([], chosen)
                    done(f"{len(chosen)} trips delete ho gayi.")
            has = [k for k in ("lr_no", "rate", "freight", "challan", "remark") if any(r[k] for r in asc)]
            hl = {r["number"] for r in db.q("SELECT number FROM trucks WHERE highlight=1")}
            tt = title + "".join(" | " + ", ".join(f) for f in (fv, fm, fd) if f)
            st.download_button("Print / PDF", R.pdf(asc, tt, has, hl, company), "Trip Report.pdf", "application/pdf")
            st.download_button("Export CSV", csv_bytes(pd.DataFrame([{x[1]: R.cell(r, x[0]).replace(",", "") if x[0] in ("rate", "freight")
                               else R.cell(r, x[0]) for x in R.cols_for(["lr_no", "rate", "freight", "challan", "remark"])} for r in asc])), "Trips.csv", "text/csv")

    with st.expander("Purani Excel sheet se trips import karein"):
        st.write("Sheet me yeh column hone chahiye: DATE, VEHICLE, MATERIAL, NET WT, TIME, DRIVER. LR NO ka column ho to woh bhi aa jayega. Rate Master wala lagega.")
        up = st.file_uploader("Excel file (.xlsx)", type=["xlsx"])
        if up:
            KEYS = [("date", "DATE"), ("vehicle", "VE"), ("material", "MATERIAL"),
                    ("net_wt", "NET"), ("time", "TIME"), ("driver", "DRIVER")]
            good, bad, dup = [], [], 0
            have = db.trip_keys()
            rates = {r["name"]: r["rate"] for r in db.q("SELECT name, rate FROM materials")}
            try:
                sheets = pd.read_excel(up, sheet_name=None, header=None, dtype=object)
            except Exception:
                sheets = {}
                st.error("File khul nahi rahi. .xlsx file daalein.")
            for name, raw in sheets.items():
                cmap = {}
                for i, row in enumerate(raw.itertuples(index=False)):
                    head = [str(z).strip().upper() for z in row]
                    if not cmap:
                        found = {k: next((j for j, h in enumerate(head) if h.startswith(p)), None) for k, p in KEYS}
                        if None not in found.values():
                            cmap = found
                            lr_col = next((j for j, h in enumerate(head) if h.startswith(("LR", "L.R"))), None)
                        continue
                    g = {k: row[j] for k, j in cmap.items()}
                    if pd.isna(g["date"]) or pd.isna(g["net_wt"]):
                        continue  # khali line ya TOTAL line
                    g["driver"] = "" if pd.isna(g["driver"]) else g["driver"]
                    try:
                        dt = g["date"] if isinstance(g["date"], (datetime, pd.Timestamp)) else pd.to_datetime(
                            str(g["date"]).strip(), dayfirst=True)
                        wt = float(re.sub(r"\s", "", str(g["net_wt"])))
                        tm = db.parse_time(g["time"].strftime("%H:%M") if hasattr(g["time"], "strftime") else g["time"])
                        if not (tm and 0 < wt <= 100 and 2000 <= dt.year <= 2100
                                and db.clean_vehicle(g["vehicle"]) and not pd.isna(g["material"])):
                            raise ValueError
                    except (ValueError, TypeError, OverflowError):
                        bad.append(f"{name}, line {i + 1}")
                        continue
                    if (str(dt.date()), db.clean_vehicle(g["vehicle"]), tm) in have:
                        dup += 1
                    else:
                        good.append({**g, "date": str(dt.date()), "net_wt": wt, "time": tm, "lr_no": "" if lr_col is None or pd.isna(row[lr_col]) else re.sub(r"\.0$", "", str(row[lr_col])),
                                     "rate": rates.get(db.clean(g["material"]), 0)})
            st.write(f"Nayi trips: **{len(good)}**, pehle se maujood: **{dup}**, galat line: **{len(bad)}**")
            if bad:
                st.warning("Yeh lines import nahi hongi, inhe sheet me sudharein: " + "; ".join(bad[:30]))
            if good and st.button(f"{len(good)} trips import karein", type="primary"):
                db.add_trips(good)
                flash(f"{len(good)} trips import ho gayi.")

# ---------- vehicle expense ----------
elif page == "expense":
    top = st.container()
    n = S.setdefault("exp_n", 0)
    V = db.names("trucks")
    cats = CATS + sorted({r["category"] for r in db.q("SELECT DISTINCT category FROM expenses")} - set(CATS))
    with st.form("exp", border=True):
        st.markdown("**Naya kharcha likhein**")
        c = st.columns(4)
        d = c[0].date_input("Date", S.get("exp_d", db.today()), format="DD-MM-YYYY", key=f"xd{n}")
        v = c[1].selectbox("Vehicle No.", V, index=V.index(S.exp_v) if S.get("exp_v") in V else None, placeholder="Chunein", key=f"xv{n}")
        with c[2]:
            cat = pick("Kharcha", cats, "Diesel", key=f"xc{n}")
        mode = c[3].selectbox("Kaise diya", MODES, key=f"xm{n}")
        c = st.columns(4)
        lt = c[0].number_input("Litre (diesel ke liye)", 0.0, value=None, key=f"xl{n}")
        lr = c[1].number_input("Rate / litre (₹)", 0.0, value=None, key=f"xr{n}")
        am = c[2].number_input("Amount (₹)", 0.0, value=None, placeholder="Khali = litre x rate", key=f"xa{n}")
        vn = c[3].text_input("Pump / dukaan ka naam", key=f"xn{n}")
        c = st.columns([2, 2, 1], vertical_alignment="bottom")
        rm = c[0].text_input("Remarks", key=f"xk{n}")
        co = c[1].checkbox("Vehicle owner ke hisab se kaatein", True, key=f"xo{n}")
        ok = c[2].form_submit_button("+ Kharcha Save", type="primary", width="stretch")
    if ok:
        calc = round(lt * lr, 2) if lt and lr else None
        amt = am or calc
        cat = " ".join((cat or "").split())
        if not v or not cat or not amt:
            st.error("Vehicle, kharcha aur amount bharna zaroori hai. Vehicle list me nahi hai to Master & Setup me jodein.")
        elif am and calc and abs(am - calc) > 1:
            st.error(f"Litre x rate = {rs(calc, 2)} hota hai, par amount {rs(am, 2)} likha hai. Ek theek karein.")
        else:
            db.insert("expenses", date=str(d), vehicle=v, category=cat, litres=lt, amount=float(amt), mode=mode,
                      vendor=vn.strip(), remark=rm.strip(), charge_owner=int(co))
            S.exp_d, S.exp_v, S.exp_n = d, v, n + 1
            flash(f"Kharcha save ho gaya: {v}, {cat}, {rs(amt, 2)}")
    S.xmonths = [r["m"] for r in db.q("SELECT DISTINCT substr(date,1,7) m FROM expenses")]
    d1, d2, title = period("exp")
    c = st.columns(2)
    fv = c[0].multiselect("Vehicle", V, placeholder="ALL")
    fc = c[1].multiselect("Kharcha", cats, placeholder="ALL")
    rows = db.expenses(d1, d2, fv, fc)
    by, tot = {}, sum(r["amount"] for r in rows)
    for r in rows:
        by[r["category"]] = by.get(r["category"], 0) + r["amount"]
    ltr = sum(r["litres"] or 0 for r in rows)
    with top:
        cards([(a.upper() + (f" ({ltr:,.2f} L)" if a == "Diesel" and ltr else ""), rs(b), COLORS[i % len(COLORS)])
               for i, (a, b) in enumerate(sorted(by.items(), key=lambda z: -z[1])[:6])] + [("KUL KHARCHA", rs(tot), "#16204A")])
        st.caption(title)
    if rows:
        heads = ["Date", "Vehicle", "Kharcha", "Litre", "Amount", "Mode", "Pump / dukaan", "Remarks"]
        body = [[R.dmy(r["date"]), r["vehicle"], r["category"], f"{r['litres']:.2f}" if r["litres"] else "", f"{r['amount']:.2f}",
                 r["mode"], r["vendor"], r["remark"]] for r in rows[::-1]]
        with st.container(horizontal=True):
            st.download_button("Print / PDF", R.table_pdf("Vehicle Expense: " + title + (" | " + ", ".join(fv + fc) if fv or fc else ""), heads,
                               body + [["TOTAL", "", "", f"{ltr:.2f}" if ltr else "", db.inr(tot, 2), "", "", ""]],
                               [20, 26, 30, 16, 24, 16, 34, 34], company, (3, 4)), "Vehicle Expense.pdf", "application/pdf")
            st.download_button("Export CSV", csv_bytes(pd.DataFrame(body, columns=heads)), "Vehicle Expense.csv", "text/csv")
        for r in rows:
            r["charge_owner"] = bool(r["charge_owner"])
        grid(rows, {"date": CC.DateColumn("Date", format="DD-MM-YYYY", required=True), "vehicle": CC.SelectboxColumn("Vehicle", options=V, required=True),
                    "category": CC.SelectboxColumn("Kharcha", options=cats, required=True), "litres": CC.NumberColumn("Litre", format="%.2f"),
                    "amount": money("Amount", min_value=0.01, required=True), "mode": CC.SelectboxColumn("Mode", options=MODES),
                    "vendor": "Pump / dukaan", "remark": "Remarks", "charge_owner": CC.CheckboxColumn("Owner se kaatein")}, "exp", "expenses")
    else:
        st.info("Is chunav me koi kharcha nahi likha.")

# ---------- driver / staff / owner ledger ----------
elif page in ("driver", "staff", "owner"):
    label = {"driver": "Driver", "staff": "Staff", "owner": "Vehicle Owner"}[page]
    trucks = db.q("SELECT * FROM trucks ORDER BY number") if page == "owner" else []
    everyone = db.ledger(page)
    base = [t["owner"] for t in trucks if t["owner"]] if page == "owner" else db.names("drivers" if page == "driver" else "staff")
    people = sorted(set(base) | {r["party"] for r in everyone})
    if not people:
        st.info({"driver": "Pehle Master & Setup me driver jodein, ya trip entry me driver ka naam likhein.",
                 "staff": "Pehle Master & Setup > Staff me naam jodein.",
                 "owner": "Pehle Master & Setup > Vehicles me gaadi ke malik ka naam likhein."}[page])
        st.button("Master & Setup kholein", on_click=go, args=("master",))
        st.stop()
    every = db.by_vehicle("2000-01-01", "2100-12-31") if page == "owner" else {}
    bal = {p: 0.0 for p in people}
    for r in everyone:
        bal[r["party"]] = r["bal"]
    if page == "owner":
        for p in people:
            bal[p] = round(bal[p] + sum(z["net"] for z in db.owner_lines(p, None, None, trucks, every)), 2)
    cards([("KUL DENA BAAKI", rs(sum(v for v in bal.values() if v > 0)), "#C62828"),
           ("ZYADA DIYA (ADVANCE)", rs(-sum(v for v in bal.values() if v < 0)), "#B45309"),
           (label.upper() + " KI GINTI", len(people), "#1A3FB0")])
    with st.expander(f"Sabhi {label} ka baaki", expanded=False):
        st.dataframe(pd.DataFrame([{label: p, "Baaki": v, "Halat": "Dena hai" if v > 0 else "Advance nikla" if v < 0 else "Barabar"}
                                   for p, v in bal.items()]), hide_index=True, width="stretch", column_config={"Baaki": MONEY})
    who = st.selectbox(label, people, key="who" + page)
    n = S.setdefault("led_n", 0)

    if page != "owner":
        info_row = db.q(f"SELECT * FROM {'drivers' if page == 'driver' else 'staff'} WHERE name=?", who)
        P = info_row[0] if info_row else {}
        with st.container(border=True):
            st.markdown("**Mahine ki kamai / salary jodein**")
            c = st.columns([1, 2, 1, 1], vertical_alignment="bottom")
            this = db.today().strftime("%Y-%m")
            mon = c[0].selectbox("Mahina", sorted({this, *db.months(), (db.today().replace(day=1) - timedelta(days=1)).strftime("%Y-%m")}, reverse=True),
                                 format_func=mname, key="mon" + page)
            if page == "staff":
                sug, why = P.get("salary", 0), "Mahine ki salary"
            elif P.get("pay_type") == "Monthly":
                sug, why = P["pay_rate"], "Mahine ki salary"
            else:
                k = db.q("SELECT COUNT(*) n FROM trips WHERE driver=? AND date BETWEEN ? AND ?", who, mon + "-01", mon + "-31")[0]["n"]
                sug, why = round(k * P.get("pay_rate", 0), 2), f"{k} trips x {rs(P.get('pay_rate', 0))}"
            c[1].write(why + ("" if sug else ". Rate / salary Master & Setup me bharein, ya amount yahan likhein."))
            amt = c[2].number_input("Amount (₹)", 0.0, value=float(sug), key=f"ka{page}{who}{mon}{sug}")
            if any(r["party"] == who and r["month"] == mon for r in everyone):
                c[3].write("✅ Jud chuki hai")
            elif c[3].button("Hisab me jodein", type="primary", disabled=not amt, width="stretch"):
                y, m = map(int, mon.split("-"))
                dt = min(date(y, m, calendar.monthrange(y, m)[1]), db.today())
                db.insert("ledger", date=str(dt), party_type=page, party=who, entry="Kamai / Salary", amount=float(amt), month=mon, remark=f"{mname(mon)}: {why}")
                flash(f"{who} ki {mname(mon)} ki kamai {rs(amt)} jud gayi.")
    ENT = ["Payment", "Advance", "Katauti"] + (["Anya jama"] if page == "owner" else ["Bhatta / Bonus", "Kamai / Salary"])
    HELP = "Payment, Advance aur Katauti se baaki ghatta hai. Kamai, Bhatta aur Anya jama se baaki badhta hai."
    with st.form("led", border=True):
        st.markdown(f"**{escape(who)}: payment / entry likhein**")
        c = st.columns([1, 1.2, 1, 1, 2, 1], vertical_alignment="bottom")
        d = c[0].date_input("Date", db.today(), format="DD-MM-YYYY", key=f"ld{n}")
        en = c[1].selectbox("Entry", ENT, key=f"le{page}{n}", help=HELP)
        am = c[2].number_input("Amount (₹)", 0.0, value=None, key=f"la{n}")
        mo = c[3].selectbox("Kaise", MODES[:4], key=f"lm{n}")
        rm = c[4].text_input("Remarks", key=f"lr{n}")
        if c[5].form_submit_button("+ Save", type="primary", width="stretch"):
            if not am:
                st.error("Amount likhein.")
            else:
                db.insert("ledger", date=str(d), party_type=page, party=who, entry=en, amount=float(am),
                          mode=mo if en in ("Payment", "Advance", "Bhatta / Bonus") else "", month="", remark=rm.strip())
                S.led_n = n + 1
                flash(f"{who}: {en} {rs(am, 2)} save ho gaya.")

    S.xmonths = [r["date"][:7] for r in everyone]
    d1, d2, title = period("led" + page, default_all=page != "owner")
    mine = [r for r in everyone if r["party"] == who]
    before = [r for r in mine if r["date"] < d1]
    rows = [r for r in mine if d1 <= r["date"] <= d2]
    opening = before[-1]["bal"] if before else 0.0
    notes = []
    if page == "owner":
        prev = (date.fromisoformat(d1) - timedelta(days=1)).isoformat()
        opening += sum(z["net"] for z in db.owner_lines(who, "2000-01-01", prev, trucks))
        lines = db.owner_lines(who, d1, d2, trucks)
        net = round(sum(z["net"] for z in lines), 2)
        plus = sum(r["amount"] for r in rows if r["entry"] in db.CREDIT)
        minus = sum(r["amount"] for r in rows if r["entry"] not in db.CREDIT)
        close = round(opening + net + plus - minus, 2)
        cards([("PICHHLA BAAKI", rs(opening), "#455A64"), ("FREIGHT", rs(sum(z["freight"] for z in lines)), "#1A3FB0"),
               ("KHARCHA KATA", rs(sum(z["own_exp"] for z in lines)), "#C62828"), ("COMMISSION KATA", rs(sum(z["commission"] for z in lines)), "#B45309"),
               ("PAYMENT DIYA", rs(minus - plus), "#6A1B9A"), ("AB DENA BAAKI" if close >= 0 else "ADVANCE NIKLA", rs(abs(close)), "#0B8043")])
        miss = sum(z["norate"] for z in lines)
        if miss:
            st.warning(f"{miss} trips me rate nahi hai, unka freight 0 gina gaya hai.")
        if lines:
            st.dataframe(pd.DataFrame([{"Vehicle": z["vehicle"], "Trips": z["trips"], "Weight (MT)": z["weight"], "Freight": z["freight"],
                                        "Kharcha": z["own_exp"], "Commission": z["commission"], "Net": z["net"]} for z in lines]), hide_index=True,
                         width="stretch", column_config={"Weight (MT)": CC.NumberColumn(format="%.3f"), **{k: MONEY for k in ("Freight", "Kharcha", "Commission", "Net")}})
        heads = ["Vivran", "Trips", "Weight", "Freight", "Kharcha", "Commission", "Net / Amount"]
        body = [["Pichhla baaki", "", "", "", "", "", db.inr(opening, 2)]] + [
            [z["vehicle"], z["trips"], f"{z['weight']:.3f}", db.inr(z["freight"], 2), db.inr(z["own_exp"], 2), db.inr(z["commission"], 2), db.inr(z["net"], 2)] for z in lines] + [
            [f"{R.dmy(r['date'])} {r['entry']} {r['mode']} {r['remark']}".strip(), "", "", "", "", "", db.inr(r["amount"] * (1 if r["entry"] in db.CREDIT else -1), 2)] for r in rows]
        body.append(["TOTAL", "", "", "", "", "", db.inr(close, 2)])
        widths, right = [62, 13, 20, 24, 24, 22, 26], (1, 2, 3, 4, 5, 6)
    else:
        close = rows[-1]["bal"] if rows else opening
        heads = ["Date", "Entry", "Kamai (+)", "Diya / Kata (-)", "Baaki", "Mode / Remarks"]
        body = [["", "Pichhla baaki", "", "", db.inr(opening, 2), ""]] + [
            [R.dmy(r["date"]), r["entry"], db.inr(r["amount"], 2) if r["entry"] in db.CREDIT else "", "" if r["entry"] in db.CREDIT else db.inr(r["amount"], 2),
             db.inr(r["bal"], 2), f"{r['mode']} {r['remark']}".strip()] for r in rows]
        body.append(["TOTAL", "", db.inr(sum(r["amount"] for r in rows if r["entry"] in db.CREDIT), 2),
                     db.inr(sum(r["amount"] for r in rows if r["entry"] not in db.CREDIT), 2), db.inr(close, 2), ""])
        widths, right = [22, 32, 25, 27, 25, 55], (2, 3, 4)
    notes.append(("Dena baaki: Rs. " if close >= 0 else "Advance nikla: Rs. ") + db.inr(abs(close), 2))
    if page != "owner":
        st.write(f"**{title}** | " + notes[0].replace("Rs.", "₹"))
    fn = re.sub(r"[^\w .-]+", " ", f"{who} Hisab")
    with st.container(horizontal=True):
        st.download_button("Print / PDF", R.table_pdf(f"{label} Hisab: {who} | {title}", heads, body, widths, company, right, notes), fn + ".pdf", "application/pdf")
        st.download_button("Export CSV", csv_bytes(pd.DataFrame(body, columns=heads)), fn + ".csv", "text/csv")
    if rows:
        grid(rows[::-1], {"date": CC.DateColumn("Date", format="DD-MM-YYYY", required=True), "entry": CC.SelectboxColumn("Entry", options=ENT, required=True),
                          "amount": money("Amount", min_value=0.01, required=True), "mode": CC.SelectboxColumn("Mode", options=[""] + MODES[:4]),
                          "remark": "Remarks"}, "led" + page, "ledger")
    else:
        st.info("Is samay me koi payment / entry nahi likhi.")

# ---------- report ----------
elif page == "report":
    st.header("Trip Report")
    c = st.columns(3)
    mode = c[0].radio("Report", ["Mahine ki", "Date se date tak"], horizontal=True)
    if mode == "Mahine ki":
        ms = db.months() or [db.today().strftime("%Y-%m")]
        mon = c[1].selectbox("Mahina", ms, format_func=lambda s: date.fromisoformat(s + "-01").strftime("%B %Y"))
        d1, d2 = mon + "-01", mon + "-31"
        title = date.fromisoformat(d1).strftime("%B %Y")
    else:
        d1 = c[1].date_input("Kab se", db.today().replace(day=1), format="DD-MM-YYYY")
        d2 = c[2].date_input("Kab tak", db.today(), format="DD-MM-YYYY")
        title = f"{d1:%d-%m-%Y} se {d2:%d-%m-%Y}"
        if d1 > d2:
            st.error("'Kab se' ki date 'Kab tak' se pehle honi chahiye.")
            st.stop()
    c = st.columns(3)
    fv = c[0].multiselect("Vehicle", db.names("trucks"), placeholder="Sabhi")
    fm = c[1].multiselect("Material", db.names("materials"), placeholder="Sabhi")
    fd = c[2].multiselect("Driver", db.names("drivers"), placeholder="Sabhi")
    c = st.columns(3)
    order = c[0].radio("Kram", ["Entry ke hisab se", "Time ke hisab se"], horizontal=True)
    look = c[1].radio("PDF / Excel ka rang", ["White (print)", "Black (sheet jaisa)"], horizontal=True)
    extra = c[2].multiselect("Aur column jodein", ["lr_no", "rate", "freight", "challan", "remark"], placeholder="Koi nahi",
                             default=["lr_no"] if any(db.q("SELECT id FROM trips WHERE lr_no<>'' LIMIT 1")) else [],
                             format_func={"lr_no": "LR No.", "rate": "Rate/MT", "freight": "Freight", "challan": "Challan no.", "remark": "Remark"}.get)
    rows = db.trips(d1, d2, fv, fm, fd, order.startswith("Time"))
    if not rows:
        st.info("Is chunav me koi trip nahi mili.")
        st.stop()
    for f in (fv, fm, fd):
        if f:
            title += " | " + ", ".join(f)
    hl = {r["number"] for r in db.q("SELECT number FROM trucks WHERE highlight=1")}
    dark = look.startswith("Black")
    fn = "Trip Report " + re.sub(r"[^\w .-]+", " ", title)[:80].strip()
    c = st.columns(4)
    c[0].download_button("⬇️ PDF download", R.pdf(rows, title, extra, hl, company, dark), fn + ".pdf",
                         "application/pdf", type="primary", width="stretch")
    c[1].download_button("⬇️ Excel download", R.excel(rows, title, extra, hl, company, dark), fn + ".xlsx", width="stretch")
    st.html(R.html(rows, title, extra, hl))
    st.subheader("Summary")
    for col, (k, label) in zip(st.columns(3), (("vehicle", "Truck"), ("material", "Material"), ("driver", "Driver"))):
        col.dataframe(pd.DataFrame(R.summary(rows, k), columns=[label, "Trips", "Weight (MT)"]), hide_index=True,
                      width="stretch", column_config={"Weight (MT)": st.column_config.NumberColumn(format="%.3f")})

# ---------- trucks & papers ----------
elif page == "papers":
    st.header("Trucks aur Papers")
    trucks = db.q("SELECT * FROM trucks ORDER BY number")
    tab1, tab2 = st.tabs(["Sabhi papers ki halat", "Papers bharein / renew karein"])
    with tab1:
        if not trucks:
            st.info("Pehle Master & Setup > Vehicles me truck jodein.")
        else:
            types = db.PAPER_TYPES + sorted({p["type"] for p in all_papers} - set(db.PAPER_TYPES))
            look = {(p["truck"], p["type"]): p for p in all_papers}
            h = ["<style>.pp{border-collapse:collapse;width:100%;font:14px Arial}.pp td,.pp th{border:1px solid #ccc;"
                 "padding:7px;text-align:center;white-space:nowrap}.pp th{background:#1257B0;color:#fff}</style><div style='overflow-x:auto'>"
                 "<table class=pp><tr><th>TRUCK</th>" + "".join(f"<th>{escape(t)}</th>" for t in types) + "</tr>"]
            for t in trucks:
                h.append(f"<tr><td><b>{escape(t['number'])}</b></td>")
                for ty in types:
                    p = look.get((t["number"], ty))
                    if p:
                        h.append(f"<td style='background:{R.STATUS[p['status']][0]};color:#fff'><b>{R.dmy(p['expiry'])}</b>"
                                 f"<br><small>{db.days_text(p['days'])}</small></td>")
                    else:
                        h.append("<td style='color:#666'>Nahi bhara</td>")
                h.append("</tr>")
            st.html("".join(h) + "</table></div>")
            st.caption(f"Laal = expire, narangi = {db.get('remind_days', '30')} din ke andar expire, hara = OK")
        if all_papers:
            only = st.checkbox("Sirf renew karne wale dikhayein", value=bool(due))
            show = due if only else all_papers
            if show:
                paper_rows(show)
                msg = "*Truck papers reminder*\n" + "\n".join(
                    f"{p['truck']} - {p['type']}: {R.dmy(p['expiry'])} ({db.days_text(p['days'])})" for p in show)
                c = st.columns(3)
                c[0].download_button("⬇️ Expiry report PDF", R.papers_pdf(show, db.days_text, company),
                                     f"Truck Papers {db.today():%d-%m-%Y}.pdf", "application/pdf", width="stretch")
                c[1].link_button("WhatsApp par reminder bhejein",
                                 f"https://wa.me/{db.get('whatsapp')}?text={quote(msg)}", width="stretch")
            else:
                st.success("Koi paper renew nahi karna hai.")
    with tab2:
        if not trucks:
            st.info("Pehle Master & Setup > Vehicles me truck jodein.")
        else:
            c = st.columns(2)
            tk = c[0].selectbox("Truck", trucks, format_func=lambda t: t["number"])
            mine = {p["type"]: p for p in all_papers if p["truck_id"] == tk["id"]}
            opts = db.PAPER_TYPES + sorted({p["type"] for p in all_papers} - set(db.PAPER_TYPES))
            ty = c[1].selectbox("Paper (list me na ho to naya likhein)", opts, accept_new_options=True)
            ty = (ty or "").strip()
            cur = mine.get(ty)
            fix = False
            if cur:
                st.info(f"Abhi ka {ty}: expiry {R.dmy(cur['expiry'])} ({db.days_text(cur['days'])})")
                fix = st.radio("Kya karna hai?", ["Renew (naya paper aaya hai)", "Galti sudharni hai"],
                               horizontal=True).startswith("Galti")
                copy = db.read_file(cur["file"])
                if copy:
                    st.download_button("Lagi hui copy download karein", copy,
                                       f"{tk['number']} {re.sub(r'[^A-Za-z0-9 ]', '', ty)}.{cur['file'].rsplit('.', 1)[-1]}")
            pre = cur if fix else {}
            k = f"{tk['id']}{ty}{fix}{S.get('pn', 0)}"
            with st.form("paper" + k):
                c = st.columns(3)
                num = c[0].text_input("Paper / policy number", pre.get("number") or (cur or {}).get("number", ""), key="a" + k)
                iss = c[1].date_input("Kab se valid (zaroori nahi)", pre.get("issue") or None, format="DD-MM-YYYY",
                                      min_value=date(1990, 1, 1), max_value=date(2100, 1, 1), key="b" + k)
                exp = c[2].date_input("Expiry date", pre.get("expiry") or None, format="DD-MM-YYYY",
                                      min_value=date(1990, 1, 1), max_value=date(2100, 1, 1), key="c" + k)
                c = st.columns(3)
                ag = c[0].text_input("Insurance company / RTO / agent", pre.get("agency") or "", key="d" + k)
                am = c[1].number_input("Kharcha (Rs.)", 0.0, value=pre.get("amount"), key="e" + k)
                rk = c[2].text_input("Remark", pre.get("remark") or "", key="g" + k)
                fl = st.file_uploader("Paper ki photo / PDF", type=["pdf", "jpg", "jpeg", "png"], key="h" + k)
                ok = st.form_submit_button("Sudhar save karein" if fix else "Renew save karein" if cur else "Paper save karein",
                                           type="primary")
            if ok:
                if not ty or not exp:
                    st.error("Paper ka naam aur expiry date zaroori hai.")
                elif iss and iss > exp:
                    st.error("Expiry date shuru ki date ke baad honi chahiye.")
                elif cur and not fix and str(exp) <= cur["expiry"]:
                    st.error(f"Nayi expiry purani ({R.dmy(cur['expiry'])}) ke baad ki honi chahiye. "
                             "Purani date galat thi to 'Galti sudharni hai' chunein.")
                else:
                    db.save_paper(tk["id"], dict(type=ty, number=num, issue=iss, expiry=exp, agency=ag, amount=am, remark=rk),
                                  fl, cur["id"] if fix else None)
                    S.pn = S.get("pn", 0) + 1
                    flash(f"{tk['number']} ka {ty} save ho gaya. Expiry {exp:%d-%m-%Y}.")
            if cur:
                with st.expander("Yeh paper delete karein"):
                    if st.checkbox("Haan, delete karna hai", key="dc" + k) and st.button("Paper delete", key="db" + k):
                        db.x("DELETE FROM papers WHERE id=?", cur["id"])
                        flash(f"{ty} delete ho gaya.")
            hist = db.papers(tk["id"], 0)
            if hist:
                st.subheader("Purane papers (history)")
                st.dataframe(pd.DataFrame([{"Paper": p["type"], "Number": p["number"], "Expiry": R.dmy(p["expiry"]),
                                            "Kharcha": p["amount"], "Company / RTO": p["agency"]} for p in hist]),
                             hide_index=True, width="stretch")

# ---------- master ----------
else:
    tabs = st.tabs(["Vehicles", "Drivers", "Staff", "Material aur Rate", "Naam Sudharein", "Company", "Backup / Password"])
    trucks = db.q("SELECT * FROM trucks ORDER BY number")
    with tabs[0]:
        sel = st.selectbox("Truck chunein", [None] + trucks, format_func=lambda t: t["number"] if t else "+ Naya truck jodein")
        t = sel or {}
        k = str(t.get("id", "new")) + str(S.get("tn", 0))
        with st.form("truck" + k):
            c = st.columns(3)
            no = c[0].text_input("Truck number", t.get("number", ""), key="ta" + k)
            with c[1]:
                ow = pick("Vehicle Owner (malik)", db.owners(), t.get("owner"), key="tb" + k)
            mo = c[2].text_input("Company / model", t.get("model", ""), key="tc" + k)
            c = st.columns(3)
            cs = c[0].text_input("Chassis number", t.get("chassis", ""), key="td" + k)
            en = c[1].text_input("Engine number", t.get("engine", ""), key="te" + k)
            cp = c[2].number_input("Capacity (MT)", 0.0, value=t.get("capacity"), key="tf" + k)
            cm = st.number_input("Hamara commission (freight ka %)", 0.0, 100.0, float(t.get("commission") or 0), key="tm" + k,
                                 help="Owner ke hisab me freight se itna kata jayega. Commission nahi lete to 0 rakhein.")
            hi = st.checkbox("Report me is truck ka number rangeen (highlight) dikhayein", bool(t.get("highlight")), key="tg" + k)
            ok = st.form_submit_button("Truck save karein", type="primary")
        if ok:
            no = db.clean_vehicle(no)
            if not no:
                st.error("Truck number likhein.")
            elif no != t.get("number") and no in [z["number"] for z in trucks]:
                st.error("Yeh truck number pehle se hai.")
            else:
                if not sel:
                    db.x("INSERT INTO trucks(number) VALUES(?)", no)
                elif no != t["number"]:
                    db.rename("trucks", t["number"], no)
                db.x("UPDATE trucks SET owner=?,model=?,chassis=?,engine=?,capacity=?,highlight=?,commission=? WHERE number=?",
                     db.clean(ow), mo.strip(), cs.strip().upper(), en.strip().upper(), cp, int(hi), cm, no)
                S.tn = S.get("tn", 0) + 1
                flash(f"Truck {no} save ho gaya.")
        if sel:
            used = db.q("SELECT (SELECT COUNT(*) FROM trips WHERE vehicle=?) + (SELECT COUNT(*) FROM expenses WHERE vehicle=?) n",
                        t["number"], t["number"])[0]["n"]
            with st.expander("Truck delete karein"):
                if used:
                    st.write(f"Is truck ki {used} trips / kharche likhe hain, isliye delete nahi ho sakta.")
                elif st.checkbox("Haan, truck aur uske sabhi papers delete karein") and st.button("Truck delete"):
                    db.x("DELETE FROM trucks WHERE id=?", t["id"])
                    flash("Truck delete ho gaya.")

    def add_name(kind, label):
        with st.form("add" + kind, clear_on_submit=True):
            c = st.columns([3, 1], vertical_alignment="bottom")
            nm = db.clean(c[0].text_input(f"Naya {label}"))
            if c[1].form_submit_button("+ Jodein", type="primary", width="stretch"):
                if not nm or nm in db.names(kind):
                    st.error("Naya naam likhein jo list me na ho.")
                else:
                    db.insert(kind, name=nm)
                    flash(f"{label} {nm} jud gaya.")

    def unused(kind):
        col, party = {"drivers": ("driver", "driver"), "staff": (None, "staff"), "materials": ("material", None)}[kind]

        def check(ups, dels):
            for d in dels:
                if (col and db.q(f"SELECT 1 a FROM trips WHERE {col}=? LIMIT 1", d)) or (
                        party and db.q("SELECT 1 a FROM ledger WHERE party_type=? AND party=? LIMIT 1", party, d)):
                    return f"{d} ki entry likhi hain, isliye delete nahi ho sakta."
        return check
    NAME = CC.TextColumn("Naam", disabled=True)
    with tabs[1]:
        add_name("drivers", "Driver")
        st.caption("Per trip: rate = ek trip ka paisa. Monthly: rate = mahine ki salary.")
        rows = db.q("SELECT * FROM drivers ORDER BY name")
        grid([{**r, "naam": r["name"]} for r in rows], {
            "naam": NAME, "mobile": "Mobile", "licence": "Licence no.", "licence_expiry": CC.DateColumn("Licence expiry", format="DD-MM-YYYY"),
            "pay_type": CC.SelectboxColumn("Paisa kaise", options=["Per trip", "Monthly"], required=True), "pay_rate": money("Rate / salary", min_value=0)},
             "drv", "drivers", "name", check=unused("drivers"))
    with tabs[2]:
        add_name("staff", "Staff")
        rows = db.q("SELECT * FROM staff ORDER BY name")
        grid([{**r, "naam": r["name"]} for r in rows], {"naam": NAME, "role": "Kaam", "mobile": "Mobile", "salary": money("Mahine ki salary", min_value=0)},
             "stf", "staff", "name", check=unused("staff"))
    with tabs[3]:
        add_name("materials", "Material")
        st.caption("Yahan ka rate nayi trip me apne aap lagta hai. Purani trips ka rate nahi badalta.")
        rows = db.q("SELECT * FROM materials ORDER BY name")
        grid([{**r, "naam": r["name"]} for r in rows], {"naam": NAME, "rate": money("Rate/MT", min_value=0)}, "mat", "materials", "name", check=unused("materials"))
    with tabs[4]:
        st.write("Naam badalne par purani trips aur hisab me bhi badal jayega. Do naam ek jaise kar denge to dono jud jayenge.")
        cs = st.columns(4)
        for col, (kind, label, opts) in zip(cs, (("drivers", "Driver", db.names("drivers")), ("staff", "Staff", db.names("staff")),
                                                 ("materials", "Material", db.names("materials")), ("owners", "Vehicle Owner", db.owners()))):
            with col, st.form("rn" + kind):
                old = st.selectbox(label, opts, index=None, placeholder="Chunein")
                new = db.clean(st.text_input("Sahi naam"))
                if st.form_submit_button("Badlein", type="primary"):
                    if not old or not new or new == old:
                        st.error("Naam chunein aur naya naam likhein.")
                    else:
                        try:
                            db.rename(kind, old, new)
                        except db.DbError as e:
                            if e.code != "23505":
                                raise
                            st.error("Dono naam me ek hi mahine ki kamai judi hai. Pehle ledger se ek hatayein, phir jodein.")
                        else:
                            flash(f"{old} ab {new} ho gaya.")
    with tabs[5]:
        with st.form("set"):
            c = st.columns(2)
            co = c[0].text_input("Company ka naam (report ke upar aayega)", company)
            wa = c[1].text_input("Reminder ka WhatsApp number (10 ank)", db.get("whatsapp")[-10:])
            gs = c[0].text_input("GSTIN", db.get("gstin"))
            mb = c[1].text_input("Mobile number (header me dikhega)", db.get("mobile"))
            ad = c[0].text_input("Pata", db.get("address"))
            tg = c[1].text_input("Tagline", db.get("tagline"))
            lg = c[0].file_uploader("Company logo (PNG / JPG)", type=["png", "jpg", "jpeg"])
            rd = c[0].number_input("Kitne din pehle paper ka reminder dein", 1, 365, int(db.get("remind_days", "30")))
            ds = c[1].number_input("Naya din subah kitne baje se ginein", 0, 12, int(db.get("day_start", "7")))
            if st.form_submit_button("Save karein", type="primary"):
                wa = re.sub(r"\D", "", wa)[-10:]
                if wa and len(wa) != 10:
                    st.error("WhatsApp number 10 ank ka hona chahiye.")
                else:
                    if lg:
                        ln = "logo_" + format(abs(hash(lg.getvalue())), "x") + (".png" if lg.name.lower().endswith("png") else ".jpg")
                        db.x("INSERT INTO paper_files VALUES(?,?) ON CONFLICT DO NOTHING", ln, lg.getvalue())
                        db.put("logo", ln)
                    for k, v in (("gstin", gs.strip().upper()), ("mobile", mb.strip()), ("address", ad.strip()), ("tagline", tg.strip()),
                                 ("company", co.strip()), ("whatsapp", "91" + wa if wa else ""), ("remind_days", rd), ("day_start", ds)):
                        db.put(k, v)
                    flash("Settings save ho gayi.")
    with tabs[6]:
        with st.expander("Password badlein"), st.form("pw", clear_on_submit=True):
            o, a, b = (st.text_input(z, type="password") for z in ("Purana password", "Naya password", "Naya password dobara"))
            if st.form_submit_button("Password badlein"):
                if not db.check_password(o):
                    st.error("Purana password galat hai.")
                elif len(a) < 4 or a != b:
                    st.error("Naya password dono jagah same aur kam se kam 4 akshar ka ho.")
                else:
                    db.set_password(a)
                    flash("Password badal gaya.")
        st.subheader("Backup")
        st.write("Backup me trips, kharche, sabka hisab, trucks, papers aur unki photo sab aata hai. Ise pen drive ya Drive me rakhein.")
        if st.button("Backup taiyar karein"):
            S.bk = db.backup_bytes()
        if S.get("bk"):
            st.download_button("⬇️ Backup download", S.bk, f"TruckTrip Backup {db.today():%d-%m-%Y}.zip", type="primary")
        with st.expander("Backup se data wapas layein"):
            up = st.file_uploader("Backup zip", type=["zip"])
            if up and st.checkbox("Haan, abhi ka data hatakar backup ka data laayein (offline wali backup bhi chalegi)") and st.button("Restore karein"):
                try:
                    db.restore(up.getvalue())
                except ValueError as e:
                    st.error(str(e))
                else:
                    flash("Backup ka data aa gaya.")
        with st.expander("Sabhi trips delete karein"):
            if st.text_input("Pakka karne ke liye DELETE likhein") == "DELETE" and st.button("Sabhi trips delete"):
                db.x("DELETE FROM trips")
                flash("Sabhi trips delete ho gayi.")
