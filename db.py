"""Database layer (Supabase / Postgres) - online version."""
import hashlib, io, re, secrets, sqlite3, tempfile, zipfile
from contextlib import contextmanager
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

import psycopg
import streamlit as st
from psycopg.rows import dict_row
from psycopg_pool import ConnectionPool

IST = timezone(timedelta(hours=5, minutes=30))
PAPER_TYPES = ["Registration (RC)", "Fitness", "Insurance", "Permit (State)",
               "National Permit", "PUC", "Road Tax"]
TABLES = {  # restore me isi kram se data jata hai
    "settings": "k v", "trucks": "id number owner model chassis engine capacity highlight",
    "materials": "name", "drivers": "name",
    "trips": "id date vehicle material net_wt time driver challan remark",
    "papers": "id truck_id type number issue expiry agency amount remark file active saved_at"}


class SetupError(Exception):
    pass


def now():
    return datetime.now(IST).replace(tzinfo=None)


def today():
    return now().date()


def secret(k, default=""):
    try:
        return str(st.secrets.get(k, default)).strip()
    except FileNotFoundError:
        return default


SCHEMA = secret("SCHEMA") or "truck_trip"
if not re.fullmatch(r"[a-z_][a-z0-9_]*", SCHEMA):
    raise SetupError("SCHEMA me sirf chhote akshar, ank aur _ likhein.")
_pool = None
_cache = {}


def _sql(s):
    s = re.sub(r"\b(FROM|INTO|UPDATE|JOIN)\s+(settings|trucks|materials|drivers|trips|papers|paper_files)\b",
               rf"\1 {SCHEMA}.\2", s)
    return s.replace("?", "%s")


class _Conn:
    """? wali SQL ko Postgres ke hisab se chalata hai."""
    def __init__(self, c):
        self.c = c

    def execute(self, sql, a=()):
        return self.c.execute(_sql(sql), a)

    def executemany(self, sql, rows):
        rows = list(rows)
        if rows:
            self.c.cursor().executemany(_sql(sql), rows)


@contextmanager
def conn():
    """Sab kuch ek saath save hota hai, ya kuch bhi nahi."""
    with _pool.connection() as c, c.transaction():
        yield _Conn(c)


def q(sql, *a):
    with _pool.connection() as c:
        return c.execute(_sql(sql), a).fetchall()


def x(sql, *a):
    with _pool.connection() as c:
        c.execute(_sql(sql), a)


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
    global _pool
    if _pool:
        return
    url = secret("DATABASE_URL")
    if not url or not secret("APP_PASSWORD"):
        raise SetupError("Streamlit ke Secrets me DATABASE_URL, DB_PASSWORD aur APP_PASSWORD bharein.")
    kw = dict(autocommit=True, prepare_threshold=None, row_factory=dict_row, connect_timeout=15)
    if secret("DB_PASSWORD"):
        kw["password"] = secret("DB_PASSWORD")
    try:
        with psycopg.connect(url, **kw) as c:
            ok = c.execute("SELECT to_regclass(%s) t", (SCHEMA + ".paper_files",)).fetchone()["t"]
    except psycopg.Error as e:
        raise SetupError("Supabase se connection nahi hua. Secrets me DATABASE_URL (Session pooler wala) "
                         "aur DB_PASSWORD check karein.") from e
    if not ok:
        raise SetupError("Supabase me tables nahi mili. SQL Editor me supabase_setup.sql chalayein.")
    _pool = ConnectionPool(url, kwargs=kw, min_size=1, max_size=4, max_idle=300,
                           check=ConnectionPool.check_connection, open=True)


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
                      [(n,) for n in sorted({t[key] for t in rows})])


FIELDS = ("date", "vehicle", "material", "net_wt", "time", "driver", "challan", "remark")


def _norm(t):
    return {**t, "vehicle": clean_vehicle(t["vehicle"]), "material": clean(t["material"]),
            "driver": clean(t["driver"]), "net_wt": round(float(t["net_wt"]), 3),
            "challan": str(t.get("challan") or "").strip(),
            "remark": str(t.get("remark") or "").strip()}


def find_dup(d, vehicle, time, skip_id=0):
    return q("SELECT * FROM trips WHERE date=? AND vehicle=? AND time=? AND id<>?",
             str(d), clean_vehicle(vehicle), time, skip_id)


def trip_keys():
    return {(r["date"], r["vehicle"], r["time"]) for r in q("SELECT date, vehicle, time FROM trips")}


def add_trips(rows):
    rows = [_norm(t) for t in rows]
    with conn() as c:
        _ensure(c, rows)
        c.executemany(f"INSERT INTO trips({','.join(FIELDS)}) VALUES(?,?,?,?,?,?,?,?)",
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
    """kind: materials | drivers | trucks. Purani trips me bhi naam badal jata hai."""
    col = {"materials": "material", "drivers": "driver", "trucks": "vehicle"}[kind]
    with conn() as c:
        if kind == "trucks":
            c.execute("UPDATE trucks SET number=? WHERE number=?", (new, old))
        else:
            c.execute(f"INSERT INTO {kind} VALUES(?) ON CONFLICT DO NOTHING", (new,))
            c.execute(f"DELETE FROM {kind} WHERE name=?", (old,))
        c.execute(f"UPDATE trips SET {col}=? WHERE {col}=?", (new, old))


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
    r = q("SELECT data FROM paper_files WHERE name=?", name) if name else []
    return bytes(r[0]["data"]) if r else None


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
                got = {t: src.execute(f"SELECT {','.join(c.split())} FROM {t}").fetchall()
                       for t, c in TABLES.items()}
            finally:
                src.close()
        files = [(Path(n).name, z.read(n)) for n in z.namelist() if n.startswith("docs/") and not n.endswith("/")]
        got["settings"] = [r for r in got["settings"] if r[0] not in ("pw", "seeded")]
        with conn() as c:
            c.execute("DELETE FROM paper_files")
            for t in reversed(TABLES):
                c.execute(f"DELETE FROM {t}" + (" WHERE k<>'pw'" if t == "settings" else ""))
            for t, cols in TABLES.items():
                cols = cols.split()
                c.executemany(f"INSERT INTO {t}({','.join(cols)}) VALUES({','.join('?' * len(cols))})", got[t])
            c.executemany("INSERT INTO paper_files VALUES(?,?)", files)
            for t in ("trucks", "trips", "papers"):
                c.execute(f"SELECT setval(pg_get_serial_sequence('{SCHEMA}.{t}','id'),"
                          f" (SELECT COALESCE(MAX(id),0)+1 FROM {t}), false)")
    except (zipfile.BadZipFile, KeyError, sqlite3.DatabaseError, psycopg.DataError, psycopg.IntegrityError) as e:
        raise ValueError("Yeh is software ki sahi backup file nahi hai.") from e
    finally:
        _cache.clear()
