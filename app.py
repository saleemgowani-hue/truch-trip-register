import calendar
import re
from datetime import date, datetime, timedelta
from html import escape
from urllib.parse import quote

import pandas as pd
import streamlit as st

import db
import reports as R

st.set_page_config(page_title="Truck Trip Register", page_icon="🚛", layout="wide")
db.init()
S = st.session_state

PAGES = [("dash", "📊 Dashboard", "#1257B0"), ("entry", "➕ Trip Entry", "#2E7D32"),
         ("edit", "✏️ Trips Edit / Delete", "#B45309"), ("report", "📄 Trip Report", "#6A1B9A"),
         ("papers", "🚛 Trucks aur Papers", "#C62828"), ("names", "🏷️ Naam Sudharein", "#00697A"),
         ("settings", "⚙️ Settings / Backup", "#455A64")]
st.html("<style>.block-container{padding-top:2.6rem}" + "".join(
    f".st-key-nav_{k} button{{background:{c};color:#fff;border:0;justify-content:flex-start}}"
    f".st-key-nav_{k} button:hover{{background:{c};color:#fff;filter:brightness(1.15)}}"
    f".st-key-nav_{k} button p{{font-weight:600}}" for k, _, c in PAGES) + "</style>")


def flash(msg):
    S.flash = msg
    st.rerun()


def go(page):
    S.page = page


def pick(label, options, value=None, **kw):
    """Dropdown jisme naya naam bhi type kar sakte hain."""
    return st.selectbox(label, options, index=options.index(value) if value in options else None,
                        accept_new_options=True, placeholder="Chunein ya naya likhein", **kw)


# ---------- login ----------
if not S.get("ok"):
    _, mid, _ = st.columns([1, 1.3, 1])
    with mid:
        st.title("🚛 Truck Trip Register")
        first = not db.get("pw")
        with st.form("login"):
            if first:
                st.write("Pehli baar: apna password banaiye.")
            p1 = st.text_input("Password", type="password")
            p2 = st.text_input("Password dobara", type="password") if first else p1
            if st.form_submit_button("Password banayein" if first else "Login", type="primary", width="stretch"):
                if first and len(p1) < 4:
                    st.error("Password kam se kam 4 akshar ka rakhein.")
                elif p1 != p2:
                    st.error("Dono password alag hain.")
                elif first or db.check_password(p1):
                    if first:
                        db.set_password(p1)
                    S.ok = True
                    st.rerun()
                else:
                    st.error("Password galat hai.")
        st.caption("SSG Softech Solution | 9993199719")
    st.stop()

page = S.setdefault("page", "dash")
company = db.get("company")
with st.sidebar:
    st.subheader("🚛 " + (company or "Truck Trip Register"))
    for k, label, _ in PAGES:
        st.button(("▶ " if k == page else "") + label, key=f"nav_{k}", on_click=go, args=(k,), width="stretch")
    if st.button("Logout", width="stretch"):
        S.clear()
        st.rerun()
    st.caption("SSG Softech Solution | 9993199719")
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


# ---------- dashboard ----------
if page == "dash":
    st.header("Dashboard")
    today = date.today()
    m = db.trips(today.replace(day=1), today.replace(day=calendar.monthrange(today.year, today.month)[1]))
    c = st.columns(4)
    c[0].metric("Aaj ki trips", sum(r["date"] == str(today) for r in m))
    c[1].metric("Is mahine ki trips", len(m))
    c[2].metric("Is mahine ka weight (MT)", f"{R.total(m):,.3f}")
    c[3].metric("Papers renew karne hain", len(due))
    st.subheader("Papers jinhe renew karna hai")
    if due:
        paper_rows(due)
        st.button("Papers kholein", on_click=go, args=("papers",))
    elif all_papers:
        st.success("Bhare hue sabhi papers valid hain.")
    else:
        st.info("Abhi kisi truck ke papers nahi bhare. Papers bharne par reminder yahan dikhega.")
        st.button("Papers bharein", on_click=go, args=("papers",))
    if m:
        st.subheader("Is mahine ka hisab")
        for col, (k, label) in zip(st.columns(3), (("vehicle", "Truck"), ("material", "Material"), ("driver", "Driver"))):
            col.dataframe(pd.DataFrame(R.summary(m, k), columns=[label, "Trips", "Weight (MT)"]),
                          hide_index=True, width="stretch",
                          column_config={"Weight (MT)": st.column_config.NumberColumn(format="%.3f")})

# ---------- entry ----------
elif page == "entry":
    st.header("Trip Entry")
    n = S.setdefault("entry_n", 0)
    last = S.get("last", {})
    now = datetime.now()
    start = int(db.get("day_start", "7"))
    work_day = (now - timedelta(days=1)).date() if now.hour < start else now.date()
    with st.form("entry", border=True):
        c = st.columns(3)
        d = c[0].date_input("Date", last.get("date", work_day), format="DD-MM-YYYY", key=f"d{n}")
        with c[1]:
            v = pick("Vehicle", db.names("trucks"), last.get("vehicle"), key=f"v{n}")
        with c[2]:
            mt = pick("Material", db.names("materials"), last.get("material"), key=f"m{n}")
        c = st.columns(3)
        w = c[0].number_input("Net weight (MT)", 0.0, value=None, step=0.01, format="%.3f",
                              placeholder="32.820", key=f"w{n}")
        t = c[1].text_input("Time (24 ghante)", placeholder="14:03 ya 1403", key=f"t{n}")
        with c[2]:
            dr = pick("Driver", db.names("drivers"), last.get("driver"), key=f"dr{n}")
        c = st.columns(2)
        ch = c[0].text_input("Challan no. (zaroori nahi)", key=f"c{n}")
        rm = c[1].text_input("Remark (zaroori nahi)", key=f"r{n}")
        force = st.checkbox("Same truck, date aur time ki trip pehle se ho to bhi save karein", key=f"f{n}")
        ok = st.form_submit_button("Trip save karein", type="primary")
    st.caption(f"Raat 12 se subah {start} baje tak ki trip pichhle din ki date me likhi jaati hai, "
               "jaise aapki sheet me hai. Yeh samay Settings me badal sakte hain.")
    if ok:
        tm = db.parse_time(t)
        if not (d and db.clean_vehicle(v) and db.clean(mt) and w and db.clean(dr)):
            st.error("Date, vehicle, material, weight aur driver bharna zaroori hai.")
        elif not tm:
            st.error("Time sahi nahi hai. Aise likhein: 14:03")
        elif w > 100:
            st.error("Weight 100 MT se zyada hai. KG nahi, MT me likhein (jaise 32.820).")
        elif not force and db.find_dup(d, v, tm):
            st.warning("Yeh trip pehle se likhi hai (same truck, date, time). "
                       "Phir bhi save karni ho to upar tick lagayein.")
        else:
            db.add_trips([dict(date=str(d), vehicle=v, material=mt, net_wt=w, time=tm, driver=dr, challan=ch, remark=rm)])
            S.last = dict(date=d, vehicle=db.clean_vehicle(v), material=db.clean(mt), driver=db.clean(dr))
            S.entry_n = n + 1
            flash(f"Trip save ho gayi: {db.clean_vehicle(v)}, {w:.3f} MT, {tm}")
    recent = db.q("SELECT * FROM trips ORDER BY id DESC LIMIT 8")
    if recent:
        st.subheader("Pichhli entries")
        st.dataframe(pd.DataFrame([{x[1]: R.cell(r, x[0]) for x in R.COLS} for r in recent]),
                     hide_index=True, width="stretch")

    with st.expander("Purani Excel sheet se trips import karein"):
        st.write("Sheet me yeh column hone chahiye: DATE, VEHICLE, MATERIAL, NET WT, TIME, DRIVER.")
        up = st.file_uploader("Excel file (.xlsx)", type=["xlsx"])
        if up:
            KEYS = [("date", "DATE"), ("vehicle", "VE"), ("material", "MATERIAL"),
                    ("net_wt", "NET"), ("time", "TIME"), ("driver", "DRIVER")]
            good, bad, dup = [], [], 0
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
                        continue
                    g = {k: row[j] for k, j in cmap.items()}
                    if pd.isna(g["date"]) or pd.isna(g["driver"]):
                        continue  # khali line ya TOTAL line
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
                    if db.find_dup(dt.date(), g["vehicle"], tm):
                        dup += 1
                    else:
                        good.append({**g, "date": str(dt.date()), "net_wt": wt, "time": tm})
            st.write(f"Nayi trips: **{len(good)}**, pehle se maujood: **{dup}**, galat line: **{len(bad)}**")
            if bad:
                st.warning("Yeh lines import nahi hongi, inhe sheet me sudharein: " + "; ".join(bad[:30]))
            if good and st.button(f"{len(good)} trips import karein", type="primary"):
                db.add_trips(good)
                flash(f"{len(good)} trips import ho gayi.")

# ---------- edit ----------
elif page == "edit":
    st.header("Trips Edit / Delete")
    ms = db.months()
    if not ms:
        st.info("Abhi koi trip nahi hai.")
        st.stop()
    mon = st.selectbox("Mahina", ms, format_func=lambda s: date.fromisoformat(s + "-01").strftime("%B %Y"))
    rows = db.trips(mon + "-01", mon + "-31")
    df = pd.DataFrame(rows)
    df["date"] = pd.to_datetime(df["date"]).dt.date
    df.insert(0, "del", False)
    CC = st.column_config
    ed = st.data_editor(df, hide_index=True, width="stretch", height=560, key=f"ed{mon}{S.get('ed_n', 0)}", column_config={
        "id": None, "del": CC.CheckboxColumn("Delete"), "date": CC.DateColumn("Date", format="DD-MM-YYYY", required=True),
        "vehicle": CC.SelectboxColumn("Vehicle", options=db.names("trucks"), required=True),
        "material": CC.SelectboxColumn("Material", options=db.names("materials"), required=True),
        "net_wt": CC.NumberColumn("Net wt (MT)", format="%.3f", min_value=0.001, max_value=100, required=True),
        "time": CC.TextColumn("Time", required=True),
        "driver": CC.SelectboxColumn("Driver", options=db.names("drivers"), required=True),
        "challan": "Challan no.", "remark": "Remark"})
    old = {r["id"]: r for r in rows}
    new = [{**r, "date": str(r["date"])} for r in ed.to_dict("records")]
    dels = [r["id"] for r in new if r["del"]]
    ups = [r for r in new if not r["del"] and any(r[k] != old[r["id"]][k] for k in old[r["id"]])]
    if dels:
        st.warning(f"{len(dels)} trip hamesha ke liye delete hongi.")
    if st.button(f"Save karein ({len(ups)} badlav, {len(dels)} delete)", type="primary", disabled=not (ups or dels)):
        wrong = [r["time"] for r in ups if not db.parse_time(r["time"])]
        if wrong:
            st.error("Time sahi nahi hai: " + ", ".join(map(str, wrong)))
        else:
            db.save_edits([{**r, "time": db.parse_time(r["time"])} for r in ups], dels)
            S.ed_n = S.get("ed_n", 0) + 1
            flash("Badlav save ho gaye.")

# ---------- report ----------
elif page == "report":
    st.header("Trip Report")
    c = st.columns(3)
    mode = c[0].radio("Report", ["Mahine ki", "Date se date tak"], horizontal=True)
    if mode == "Mahine ki":
        ms = db.months() or [date.today().strftime("%Y-%m")]
        mon = c[1].selectbox("Mahina", ms, format_func=lambda s: date.fromisoformat(s + "-01").strftime("%B %Y"))
        d1, d2 = mon + "-01", mon + "-31"
        title = date.fromisoformat(d1).strftime("%B %Y")
    else:
        d1 = c[1].date_input("Kab se", date.today().replace(day=1), format="DD-MM-YYYY")
        d2 = c[2].date_input("Kab tak", date.today(), format="DD-MM-YYYY")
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
    extra = c[2].multiselect("Aur column jodein", ["challan", "remark"], placeholder="Koi nahi",
                             format_func={"challan": "Challan no.", "remark": "Remark"}.get)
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
    tab1, tab2, tab3 = st.tabs(["Sabhi papers ki halat", "Papers bharein / renew karein", "Truck details"])
    with tab1:
        if not trucks:
            st.info("Pehle 'Truck details' me truck jodein.")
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
                                     f"Truck Papers {date.today():%d-%m-%Y}.pdf", "application/pdf", width="stretch")
                c[1].link_button("WhatsApp par reminder bhejein",
                                 f"https://wa.me/{db.get('whatsapp')}?text={quote(msg)}", width="stretch")
            else:
                st.success("Koi paper renew nahi karna hai.")
    with tab2:
        if not trucks:
            st.info("Pehle 'Truck details' me truck jodein.")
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
                fp = db.DOCS / cur["file"]
                if cur["file"] and fp.exists():
                    st.download_button("Lagi hui copy download karein", fp.read_bytes(),
                                       f"{tk['number']} {re.sub(r'[^A-Za-z0-9 ]', '', ty)}{fp.suffix}")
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
    with tab3:
        sel = st.selectbox("Truck chunein", [None] + trucks, format_func=lambda t: t["number"] if t else "+ Naya truck jodein")
        t = sel or {}
        k = str(t.get("id", "new")) + str(S.get("tn", 0))
        with st.form("truck" + k):
            c = st.columns(3)
            no = c[0].text_input("Truck number", t.get("number", ""), key="ta" + k)
            ow = c[1].text_input("Malik ka naam", t.get("owner", ""), key="tb" + k)
            mo = c[2].text_input("Company / model", t.get("model", ""), key="tc" + k)
            c = st.columns(3)
            cs = c[0].text_input("Chassis number", t.get("chassis", ""), key="td" + k)
            en = c[1].text_input("Engine number", t.get("engine", ""), key="te" + k)
            cp = c[2].number_input("Capacity (MT)", 0.0, value=t.get("capacity"), key="tf" + k)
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
                db.x("UPDATE trucks SET owner=?,model=?,chassis=?,engine=?,capacity=?,highlight=? WHERE number=?",
                     ow.strip(), mo.strip(), cs.strip().upper(), en.strip().upper(), cp, int(hi), no)
                S.tn = S.get("tn", 0) + 1
                flash(f"Truck {no} save ho gaya.")
        if sel:
            used = db.q("SELECT COUNT(*) n FROM trips WHERE vehicle=?", t["number"])[0]["n"]
            with st.expander("Truck delete karein"):
                if used:
                    st.write(f"Is truck ki {used} trips likhi hain, isliye delete nahi ho sakta.")
                elif st.checkbox("Haan, truck aur uske sabhi papers delete karein") and st.button("Truck delete"):
                    db.x("DELETE FROM trucks WHERE id=?", t["id"])
                    flash("Truck delete ho gaya.")

# ---------- names ----------
elif page == "names":
    st.header("Naam Sudharein")
    st.write("Naam yahan badalne par purani sabhi trips me bhi badal jayega. "
             "Do naam ek jaise kar denge to dono jud jayenge.")
    for col, (kind, label) in zip(st.columns(2), (("drivers", "Driver"), ("materials", "Material"))):
        with col, st.form(kind):
            old = st.selectbox(label, db.names(kind))
            new = db.clean(st.text_input(f"Sahi naam"))
            if st.form_submit_button("Badlein", type="primary"):
                if old and new and new != old:
                    db.rename(kind, old, new)
                    flash(f"{old} ab {new} ho gaya.")
                st.error("Naya naam likhein.")

# ---------- settings ----------
else:
    st.header("Settings / Backup")
    with st.form("set"):
        c = st.columns(2)
        co = c[0].text_input("Company ka naam (report ke upar aayega)", company)
        wa = c[1].text_input("Reminder ka WhatsApp number (10 ank)", db.get("whatsapp")[-10:])
        rd = c[0].number_input("Kitne din pehle paper ka reminder dein", 1, 365, int(db.get("remind_days", "30")))
        ds = c[1].number_input("Naya din subah kitne baje se ginein", 0, 12, int(db.get("day_start", "7")))
        if st.form_submit_button("Save karein", type="primary"):
            wa = re.sub(r"\D", "", wa)[-10:]
            if wa and len(wa) != 10:
                st.error("WhatsApp number 10 ank ka hona chahiye.")
            else:
                for k, v in (("company", co.strip()), ("whatsapp", "91" + wa if wa else ""), ("remind_days", rd), ("day_start", ds)):
                    db.put(k, v)
                flash("Settings save ho gayi.")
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
    st.write("Backup me trips, trucks, papers aur unki photo sab aata hai. Ise pen drive ya Drive me rakhein.")
    if st.button("Backup taiyar karein"):
        S.bk = db.backup_bytes()
    if S.get("bk"):
        st.download_button("⬇️ Backup download", S.bk, f"TruckTrip Backup {date.today():%d-%m-%Y}.zip", type="primary")
    with st.expander("Backup se data wapas layein"):
        up = st.file_uploader("Backup zip", type=["zip"])
        if up and st.checkbox("Haan, abhi ka data hatakar backup ka data laayein") and st.button("Restore karein"):
            try:
                db.restore(up.getvalue())
            except ValueError as e:
                st.error(str(e))
            else:
                flash("Backup ka data aa gaya.")
    with st.expander("Sabhi trips delete karein (naye customer ko dene se pehle)"):
        if st.text_input("Pakka karne ke liye DELETE likhein") == "DELETE" and st.button("Sabhi trips delete"):
            db.x("DELETE FROM trips")
            flash("Sabhi trips delete ho gayi.")
