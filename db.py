"""Database layer (Supabase API) - online version."""
import base64, hashlib, io, re, secrets, sqlite3, tempfile, zipfile
from contextlib import contextmanager
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

import requests
import streamlit as st

VERSION = 3
IST = timezone(timedelta(hours=5, minutes=30))
PAPER_TYPES = ["Registration (RC)", "Fitness", "Insurance", "Permit (State)",
               "National Permit", "PUC", "Road Tax"]
TABLES = {  # restore me isi kram se data jata hai
    "settings": "k v", "trucks": "id number owner model chassis engine capacity highlight commission",
    "materials": "name rate", "drivers": "name mobile licence licence_expiry pay_type pay_rate",
    "staff": "name role mobile salary",
    "trips": "id date vehicle material net_wt time driver challan remark rate lr_no",
    "papers": "id truck_id type number issue expiry agency amount remark file active saved_at",
    "expenses": "id date vehicle category litres amount mode vendor remark charge_owner",
    "ledger": "id date party_type party entry amount mode month remark"}
CREDIT = ("Kamai / Salary", "Bhatta / Bonus", "Anya jama")  # inse dena badhta hai


class SetupError(Exception):
    update = False


def now():
    return datetime.now(IST).replace(tzinfo=None)


def today():
    return now().date()


def secret(k, default=""):
    try:
        return str(st.secrets.get(k, default)).strip()
    except FileNotFoundError:
        return default


FLOATS = ("net_wt", "capacity", "amount", "rate", "commission", "pay_rate", "salary", "litres", "freight")


class DbError(Exception):
    def __init__(self, code, msg):
        super().__init__(msg)
        self.code = code


def _lit(sql, a):
    """? ki jagah surakshit parameter. Value kabhi SQL ke andar nahi likhi jati."""
    vals, parts = [], sql.split("?")
    if len(parts) != len(a) + 1:
        raise ValueError("SQL parameter count")
    out = parts[0]
    for v, rest in zip(a, parts[1:]):
        n = len(vals)
        v = int(v) if isinstance(v, bool) else v
        if isinstance(v, (bytes, bytearray)):
            v, cast = base64.b64encode(v).decode(), f"decode($1->>{n}, 'base64')"
        elif isinstance(v, float):
            cast = f"($1->>{n})::float8"
        elif isinstance(v, int):
            cast = f"($1->>{n})::bigint"
        else:
            cast = f"($1->>{n})::text"
        if v is None:
            cast = "NULL"
        vals.append(v)
        out += cast + rest
    return {"q": out, "p": vals}


def _call(fn, body):
    key = secret("SUPABASE_KEY")
    head = {"apikey": key}
    if key.startswith("eyJ"):  # purani service_role key
        head["Authorization"] = "Bearer " + key
    try:
        r = _http.post(_url() + "/rest/v1/rpc/" + fn, json=body, headers=head, timeout=60)
    except requests.RequestException as e:
        raise DbError("NET", "Supabase tak connection nahi pahuncha.") from e
    if r.ok:
        return r.json() if r.content else None
    try:
        j = r.json()
    except ValueError:
        j = {}
    raise DbError(str(j.get("code") or r.status_code), str(j.get("message") or r.reason))


def _url():
    m = re.match(r"https?://[^/]+", secret("SUPABASE_URL"))
    return m[0] if m else ""


_http = requests.Session()
_ready = False
_cache = {}


class _Batch:
    def __init__(self):
        self.jobs = []

    def execute(self, sql, a=()):
        self.jobs.append(_lit(sql, a))

    def executemany(self, sql, rows):
        for r in rows:
            self.execute(sql, r)


@contextmanager
def conn():
    """Sab kuch ek saath save hota hai, ya kuch bhi nahi."""
    b = _Batch()
    yield b
    if b.jobs:
        _call("truck_trip_write", {"jobs": b.jobs})


def q(sql, *a):
    rows = _call("truck_trip_read", _lit(sql, a))
    for r in rows:
        for k in FLOATS:
            if r.get(k) is not None:
                r[k] = float(r[k])
    return rows


def x(sql, *a):
    with conn() as c:
        c.execute(sql, a)


def get(k, default=""):
    if k == "pw":
        r = q("SELECT v FROM settings WHERE k='pw'")
        return r[0]["v"] if r else default
    if not _cache:
        _cache.update({"_": ""}, **{r["k"]: r["v"] for r in q("SELECT k, v FROM settings WHERE k<>'pw'")})
    return _cache.get(k, default)


def put(k, v):
    x("INSERT INTO settings VALUES(?,?) ON CONFLICT(k) DO UPDATE SET v=excluded.v", k, str(v))
    _cache.clear()


def init():
    global _ready
    if _ready:
        return
    if not _url() or not secret("SUPABASE_KEY") or not secret("APP_PASSWORD"):
        raise SetupError("Streamlit ke Secrets me SUPABASE_URL, SUPABASE_KEY aur APP_PASSWORD bharein.")
    try:
        q("SELECT COUNT(*) n FROM paper_files")
    except DbError as e:
        if e.code in ("401", "403", "42501"):
            raise SetupError("SUPABASE_KEY sahi nahi hai. Supabase ki Secret key (sb_secret_...) daalein, "
                             "Publishable key nahi.") from e
        if e.code in ("PGRST202", "42P01"):
            raise SetupError("Supabase me tables nahi mili. SQL Editor me supabase_setup.sql chalayein.") from e
        raise SetupError(f"Supabase se connection nahi hua. SUPABASE_URL check karein. ({e.code})") from e
    try:
        q("SELECT COUNT(*) n FROM ledger")
    except DbError as e:
        err = SetupError("Naye format ke liye Supabase me ek baar neeche wala SQL chalana hai.")
        err.update = True
        raise err from e
    _ready = True


# ---------- helpers ----------
def clean(s):
    return re.sub(r"\s+", " ", str(s or "")).strip().upper()


def clean_vehicle(s):
    return re.sub(r"[^A-Z0-9]", "", str(s or "").upper())


def parse_time(s):
    """14:03, 14.03, 1403, 2:33 -> 'HH:MM'; galat ho to None."""
    s = str(s or "").strip()
    m = (re.fullmatch(r"(\d{1,2})[:. ](\d{2})(?::\d{2})?", s)
         or re.fullmatch(r"(\d{1,2})(\d{2})", s))
    if not m:
        return None
    h, mi = int(m[1]), int(m[2])
    return f"{h:02d}:{mi:02d}" if h < 24 and mi < 60 else None


# ---------- trips ----------
def _ensure(c, rows):
    for table, key in (("trucks", "vehicle"), ("materials", "material"), ("drivers", "driver")):
        col = "number" if table == "trucks" else "name"
        c.executemany(f"INSERT INTO {table}({col}) VALUES(?) ON CONFLICT DO NOTHING",
                      [(n,) for n in sorted({t[key] for t in rows} - {""})])


FIELDS = ("date", "vehicle", "material", "net_wt", "time", "driver", "challan", "remark", "rate", "lr_no")


def _norm(t):
    return {**t, "vehicle": clean_vehicle(t["vehicle"]), "material": clean(t["material"]),
            "driver": clean(t.get("driver")), "time": t.get("time") or "",
            "rate": float(t.get("rate") or 0), "net_wt": round(float(t["net_wt"]), 3),
            "lr_no": clean(t.get("lr_no")), "challan": str(t.get("challan") or "").strip(),
            "remark": str(t.get("remark") or "").strip()}


def find_dup(d, vehicle, time, wt):
    """Time likha ho to time se, warna weight se milata hai."""
    col, val = ("time", time) if time else ("net_wt", round(float(wt), 3))
    return q(f"SELECT id FROM trips WHERE date=? AND vehicle=? AND {col}=?", str(d), clean_vehicle(vehicle), val)


def find_lr(lr):
    return q("SELECT date, vehicle FROM trips WHERE lr_no=? LIMIT 1", clean(lr)) if clean(lr) else []


def trip_keys():
    return {(r["date"], r["vehicle"], r["time"]) for r in q("SELECT date, vehicle, time FROM trips")}


def add_trips(rows):
    rows = [_norm(t) for t in rows]
    with conn() as c:
        _ensure(c, rows)
        c.executemany(f"INSERT INTO trips({','.join(FIELDS)}) VALUES({','.join('?' * len(FIELDS))})",
                      [tuple(t[f] for f in FIELDS) for t in rows])


def save_edits(updates, deletes):
    rows = [_norm(t) for t in updates]
    with conn() as c:
        _ensure(c, rows)
        c.executemany("UPDATE trips SET " + ",".join(f + "=?" for f in FIELDS) + " WHERE id=?",
                      [tuple(t[f] for f in FIELDS) + (int(t["id"]),) for t in rows])
        c.executemany("DELETE FROM trips WHERE id=?", [(int(i),) for i in deletes])


def trips(d1, d2, vehicles=(), materials=(), drivers=(), by_time=False):
    sql, a = "SELECT * FROM trips WHERE date BETWEEN ? AND ?", [str(d1), str(d2)]
    for col, vals in (("vehicle", vehicles), ("material", materials), ("driver", drivers)):
        if vals:
            sql += f" AND {col} IN ({','.join('?' * len(vals))})"
            a += list(vals)
    rows = q(sql + " ORDER BY date, id", *a)
    for t in rows:
        t["freight"] = round(t["net_wt"] * t["rate"], 2)
    if by_time:  # raat 12 ke baad ki trip usi din ke end me aati hai
        start = f"{int(get('day_start', '7')):02d}:00"
        rows.sort(key=lambda r: (r["date"], r["time"] < start, r["time"], r["id"]))
    return rows


def months():
    return [r["m"] for r in q("SELECT DISTINCT substr(date,1,7) m FROM trips ORDER BY m DESC")]


def names(table):
    col = "number" if table == "trucks" else "name"
    return [r["n"] for r in q(f"SELECT {col} n FROM {table} ORDER BY 1")]


def rename(kind, old, new):
    """Purani trips, kharche aur hisab me bhi naam badal jata hai."""
    party = {"drivers": "driver", "staff": "staff", "owners": "owner"}.get(kind)
    with conn() as c:
        if kind == "owners":
            c.execute("UPDATE trucks SET owner=? WHERE owner=?", (new, old))
        elif kind == "trucks":
            c.execute("UPDATE trucks SET number=? WHERE number=?", (new, old))
            c.execute("UPDATE expenses SET vehicle=? WHERE vehicle=?", (new, old))
        elif new in names(kind):
            c.execute(f"DELETE FROM {kind} WHERE name=?", (old,))
        else:
            c.execute(f"UPDATE {kind} SET name=? WHERE name=?", (new, old))
        col = {"materials": "material", "drivers": "driver", "trucks": "vehicle"}.get(kind)
        if col:
            c.execute(f"UPDATE trips SET {col}=? WHERE {col}=?", (new, old))
        if party:
            c.execute("UPDATE ledger SET party=? WHERE party_type=? AND party=?", (new, party, old))


def owners():
    return [r["owner"] for r in q("SELECT DISTINCT owner FROM trucks WHERE owner<>'' ORDER BY owner")]


def save_rows(table, updates=(), deletes=(), key="id"):
    """Table ki lines sudharna / delete karna. Column naam sirf TABLES se aate hain."""
    fields = [f for f in TABLES[table].split() if f != key]
    with conn() as c:
        for u in updates:
            use = [f for f in fields if f in u]
            c.execute(f"UPDATE {table} SET " + ",".join(f + "=?" for f in use) + f" WHERE {key}=?",
                      [u[f] for f in use] + [u[key]])
        c.executemany(f"DELETE FROM {table} WHERE {key}=?", [(k,) for k in deletes])


def insert(table, **v):
    assert set(v) <= set(TABLES[table].split())
    x(f"INSERT INTO {table}({','.join(v)}) VALUES({','.join('?' * len(v))})", *v.values())


# ---------- kharcha aur hisab ----------
def expenses(d1, d2, vehicles=(), cats=()):
    sql, a = "SELECT * FROM expenses WHERE date BETWEEN ? AND ?", [str(d1), str(d2)]
    for col, vals in (("vehicle", vehicles), ("category", cats)):
        if vals:
            sql += f" AND {col} IN ({','.join('?' * len(vals))})"
            a += list(vals)
    return q(sql + " ORDER BY date DESC, id DESC", *a)


def ledger(kind, party=None):
    """Purane se naye kram me; har line me 'bal' = us samay tak kitna dena baaki."""
    sql, a = "SELECT * FROM ledger WHERE party_type=?", [kind]
    if party:
        sql += " AND party=?"
        a.append(party)
    rows, bal = q(sql + " ORDER BY date, id", *a), {}
    for r in rows:
        sign = 1 if r["entry"] in CREDIT else -1
        bal[r["party"]] = r["bal"] = round(bal.get(r["party"], 0) + sign * r["amount"], 2)
    return rows


def by_vehicle(d1, d2):
    """{vehicle: trips, weight, freight, norate, expense, own_exp}"""
    out = {}
    base = dict(trips=0, weight=0.0, freight=0.0, norate=0, expense=0.0, own_exp=0.0)
    for r in q("SELECT vehicle, COUNT(*) trips, SUM(net_wt) weight, "
               "SUM(ROUND((net_wt*rate)::numeric,2)) freight, SUM(CASE WHEN rate=0 THEN 1 ELSE 0 END) norate "
               "FROM trips WHERE date BETWEEN ? AND ? GROUP BY vehicle", str(d1), str(d2)):
        out[r["vehicle"]] = {**base, **{k: r[k] for k in ("trips", "norate")},
                             "weight": round(float(r["weight"]), 3), "freight": float(r["freight"])}
    for r in q("SELECT vehicle, SUM(amount) e, SUM(CASE WHEN charge_owner=1 THEN amount ELSE 0 END) o "
               "FROM expenses WHERE date BETWEEN ? AND ? GROUP BY vehicle", str(d1), str(d2)):
        v = out.setdefault(r["vehicle"], dict(base))
        v["expense"], v["own_exp"] = round(float(r["e"]), 2), round(float(r["o"]), 2)
    return out


def owner_lines(owner, d1, d2, trucks, data=None):
    """Owner ki har gaadi: freight - kharcha - commission = net."""
    data = by_vehicle(d1, d2) if data is None else data
    out = []
    for t in trucks:
        v = data.get(t["number"])
        if t["owner"] == owner and v:
            com = round(v["freight"] * t["commission"] / 100, 2)
            out.append({**v, "vehicle": t["number"], "commission": com,
                        "net": round(v["freight"] - v["own_exp"] - com, 2)})
    return out


# ---------- papers ----------
def papers(truck_id=None, active=1):
    sql = ("SELECT p.*, t.number truck FROM papers p JOIN trucks t ON t.id=p.truck_id "
           "WHERE p.active=?")
    a = [active]
    if truck_id:
        sql += " AND p.truck_id=?"
        a.append(truck_id)
    rows = q(sql + " ORDER BY p.expiry, t.number", *a)
    for r in rows:
        r["days"] = (date.fromisoformat(r["expiry"]) - today()).days
        r["status"] = status(r["days"])
    return rows


def status(days):
    return "EXPIRED" if days < 0 else "RENEW" if days <= int(get("remind_days", "30")) else "OK"


def days_text(n):
    if n < 0:
        return f"{-n} din pehle expire ho gaya"
    return "Aaj expire" if n == 0 else f"{n} din baaki"


def save_paper(truck_id, p, file=None, paper_id=None):
    """paper_id ho to usi record ko sudharta hai; warna naya paper, aur purana history me."""
    fname = ""
    if file is not None:
        ext = re.sub(r"[^a-z0-9.]", "", Path(file.name).suffix.lower())
        fname = f"{truck_id}_{secrets.token_hex(6)}{ext}"
    v = (p["number"].strip(), str(p["issue"]) if p["issue"] else None, str(p["expiry"]),
         p["agency"].strip(), p["amount"], p["remark"].strip())
    with conn() as c:
        if fname:
            c.execute("INSERT INTO paper_files VALUES(?,?)", (fname, file.getvalue()))
        if paper_id:
            c.execute("UPDATE papers SET number=?,issue=?,expiry=?,agency=?,amount=?,remark=?"
                      + (",file=?" if fname else "") + " WHERE id=?",
                      v + ((fname,) if fname else ()) + (paper_id,))
        else:
            c.execute("UPDATE papers SET active=0 WHERE truck_id=? AND type=?", (truck_id, p["type"]))
            c.execute("INSERT INTO papers(number,issue,expiry,agency,amount,remark,file,truck_id,"
                      "type,saved_at) VALUES(?,?,?,?,?,?,?,?,?,?)",
                      v + (fname, truck_id, p["type"], now().isoformat(" ", "minutes")))


def read_file(name):
    r = q("SELECT encode(data, 'base64') data FROM paper_files WHERE name=?", name) if name else []
    return base64.b64decode(r[0]["data"]) if r else None


# ---------- password ----------
def set_password(pw):
    salt = secrets.token_hex(16)
    put("pw", salt + ":" + hashlib.pbkdf2_hmac("sha256", pw.encode(), salt.encode(), 200_000).hex())


def check_password(pw):
    if not get("pw"):  # pehli baar: Secrets wala APP_PASSWORD
        return secrets.compare_digest(pw.encode(), secret("APP_PASSWORD").encode())
    salt, h = get("pw").split(":")
    return secrets.compare_digest(
        h, hashlib.pbkdf2_hmac("sha256", pw.encode(), salt.encode(), 200_000).hex())


# ---------- backup (offline version ki backup file bhi chalti hai) ----------
def backup_bytes():
    with tempfile.TemporaryDirectory() as td:
        tmp = Path(td) / "trips.db"
        d = sqlite3.connect(tmp)
        for t, cols in TABLES.items():
            cols = cols.split()
            d.execute(f"CREATE TABLE {t}({','.join(cols)})")
            d.executemany(f"INSERT INTO {t} VALUES({','.join('?' * len(cols))})",
                          [tuple(r[c] for c in cols) for r in q(f"SELECT * FROM {t}") if r.get("k") != "pw"])
        d.commit()
        d.close()
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
            z.write(tmp, "trips.db")
            for r in q("SELECT name FROM paper_files"):
                z.writestr("docs/" + r["name"], read_file(r["name"]))
        return buf.getvalue()


def restore(data):
    """Galat file ho to ValueError, aur maujooda data ko haath nahi lagta. Password nahi badalta."""
    try:
        with tempfile.TemporaryDirectory() as td:
            tmp = Path(td) / "trips.db"
            z = zipfile.ZipFile(io.BytesIO(data))
            tmp.write_bytes(z.read("trips.db"))
            src = sqlite3.connect(tmp)
            try:
                got, have = {}, {}
                for t, c in TABLES.items():  # purani backup me naye column nahi hote
                    cols = [z[1] for z in src.execute(f"PRAGMA table_info({t})")]
                    if not cols and t in ("settings", "trucks", "trips", "papers"):
                        raise KeyError(t)
                    have[t] = [z for z in c.split() if z in cols]
                    got[t] = src.execute(f"SELECT {','.join(have[t])} FROM {t}").fetchall() if cols else []
            finally:
                src.close()
        files = [(Path(n).name, z.read(n)) for n in z.namelist() if n.startswith("docs/") and not n.endswith("/")]
        got["settings"] = [r for r in got["settings"] if r[0] not in ("pw", "seeded")]
        with conn() as c:
            c.execute("DELETE FROM paper_files")
            for t in reversed(TABLES):
                c.execute(f"DELETE FROM {t}" + (" WHERE k<>'pw'" if t == "settings" else ""))
            for t, cols in have.items():
                c.executemany(f"INSERT INTO {t}({','.join(cols)}) VALUES({','.join('?' * len(cols))})", got[t])
            c.executemany("INSERT INTO paper_files VALUES(?,?)", files)
            for t in ("trucks", "trips", "papers", "expenses", "ledger"):
                c.execute(f"SELECT setval(pg_get_serial_sequence('truck_trip.{t}','id'),"
                          f" (SELECT COALESCE(MAX(id),0)+1 FROM {t}), false)")
    except (zipfile.BadZipFile, KeyError, sqlite3.DatabaseError, DbError) as e:
        if isinstance(e, DbError) and e.code[:2] not in ("22", "23"):
            raise
        raise ValueError("Yeh is software ki sahi backup file nahi hai.") from e
    finally:
        _cache.clear()


def inr(n, dec=0):
    """1234567 -> 12,34,567"""
    a, _, d = f"{abs(n):.{dec}f}".partition(".")
    h, t = a[:-3], a[-3:]
    while h:
        t, h = h[-2:] + "," + t, h[:-2]
    return ("-" if n < 0 and float(a + "." + (d or "0")) > 0 else "") + t + ("." + d if d else "")
