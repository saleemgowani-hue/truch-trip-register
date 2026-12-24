"""Database layer (SQLite). Saara data 'data' folder me rehta hai."""
import csv, hashlib, io, os, re, secrets, sqlite3, sys, tempfile, zipfile
from contextlib import contextmanager
from datetime import date, datetime, timedelta
from pathlib import Path

BASE = Path(__file__).resolve().parent
DATA = Path(os.environ.get("TRIP_DATA_DIR", BASE / "data"))
DOCS = DATA / "docs"
DBF = DATA / "trips.db"

PAPER_TYPES = ["Registration (RC)", "Fitness", "Insurance", "Permit (State)",
               "National Permit", "PUC", "Road Tax"]

SCHEMA = """
CREATE TABLE IF NOT EXISTS settings(k TEXT PRIMARY KEY, v TEXT);
CREATE TABLE IF NOT EXISTS trucks(
  id INTEGER PRIMARY KEY, number TEXT UNIQUE NOT NULL, owner TEXT DEFAULT '',
  model TEXT DEFAULT '', chassis TEXT DEFAULT '', engine TEXT DEFAULT '',
  capacity REAL, highlight INTEGER DEFAULT 0);
CREATE TABLE IF NOT EXISTS materials(name TEXT PRIMARY KEY);
CREATE TABLE IF NOT EXISTS drivers(name TEXT PRIMARY KEY);
CREATE TABLE IF NOT EXISTS trips(
  id INTEGER PRIMARY KEY, date TEXT NOT NULL, vehicle TEXT NOT NULL,
  material TEXT NOT NULL, net_wt REAL NOT NULL, time TEXT NOT NULL,
  driver TEXT NOT NULL, challan TEXT DEFAULT '', remark TEXT DEFAULT '');
CREATE INDEX IF NOT EXISTS ix_trip_date ON trips(date);
CREATE TABLE IF NOT EXISTS papers(
  id INTEGER PRIMARY KEY,
  truck_id INTEGER NOT NULL REFERENCES trucks(id) ON DELETE CASCADE,
  type TEXT NOT NULL, number TEXT DEFAULT '', issue TEXT, expiry TEXT NOT NULL,
  agency TEXT DEFAULT '', amount REAL, remark TEXT DEFAULT '',
  file TEXT DEFAULT '', active INTEGER DEFAULT 1, saved_at TEXT);
CREATE UNIQUE INDEX IF NOT EXISTS ux_paper ON papers(truck_id, type) WHERE active=1;
"""


@contextmanager
def conn():
    c = sqlite3.connect(DBF, timeout=15)
    c.row_factory = sqlite3.Row
    c.execute("PRAGMA foreign_keys=ON")
    try:
        yield c
        c.commit()
    except BaseException:
        c.rollback()
        raise
    finally:
        c.close()


def q(sql, *a):
    with conn() as c:
        return [dict(r) for r in c.execute(sql, a)]


def x(sql, *a):
    with conn() as c:
        return c.execute(sql, a).lastrowid


def get(k, default=""):
    r = q("SELECT v FROM settings WHERE k=?", k)
    return r[0]["v"] if r else default


def put(k, v):
    x("INSERT INTO settings VALUES(?,?) ON CONFLICT(k) DO UPDATE SET v=excluded.v", k, str(v))


def init():
    DOCS.mkdir(parents=True, exist_ok=True)
    with conn() as c:
        c.executescript(SCHEMA)
    if not get("seeded"):
        f = BASE / "seed_trips.csv"
        if f.exists():
            with open(f, encoding="utf-8") as fh:
                add_trips(list(csv.DictReader(fh)))
            x("UPDATE trucks SET highlight=1 WHERE number='BR01GP9463'")
        put("seeded", "1")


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
def _ensure(c, t):
    c.execute("INSERT OR IGNORE INTO trucks(number) VALUES(?)", (t["vehicle"],))
    c.execute("INSERT OR IGNORE INTO materials VALUES(?)", (t["material"],))
    c.execute("INSERT OR IGNORE INTO drivers VALUES(?)", (t["driver"],))


def _norm(t):
    return {**t, "vehicle": clean_vehicle(t["vehicle"]), "material": clean(t["material"]),
            "driver": clean(t["driver"]), "net_wt": round(float(t["net_wt"]), 3),
            "challan": str(t.get("challan") or "").strip(),
            "remark": str(t.get("remark") or "").strip()}


def find_dup(d, vehicle, time, skip_id=0):
    return q("SELECT * FROM trips WHERE date=? AND vehicle=? AND time=? AND id<>?",
             str(d), clean_vehicle(vehicle), time, skip_id)


def add_trips(rows):
    with conn() as c:
        for t in map(_norm, rows):
            _ensure(c, t)
            c.execute("INSERT INTO trips(date,vehicle,material,net_wt,time,driver,challan,remark)"
                      " VALUES(:date,:vehicle,:material,:net_wt,:time,:driver,:challan,:remark)", t)


def save_edits(updates, deletes):
    with conn() as c:
        for t in map(_norm, updates):
            _ensure(c, t)
            c.execute("UPDATE trips SET date=:date,vehicle=:vehicle,material=:material,"
                      "net_wt=:net_wt,time=:time,driver=:driver,challan=:challan,"
                      "remark=:remark WHERE id=:id", t)
        c.executemany("DELETE FROM trips WHERE id=?", [(i,) for i in deletes])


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
            c.execute(f"INSERT OR IGNORE INTO {kind} VALUES(?)", (new,))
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
        r["days"] = (date.fromisoformat(r["expiry"]) - date.today()).days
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
        (DOCS / fname).write_bytes(file.getvalue())
    v = (p["number"].strip(), str(p["issue"]) if p["issue"] else None, str(p["expiry"]),
         p["agency"].strip(), p["amount"], p["remark"].strip())
    with conn() as c:
        if paper_id:
            c.execute("UPDATE papers SET number=?,issue=?,expiry=?,agency=?,amount=?,remark=?"
                      + (",file=?" if fname else "") + " WHERE id=?",
                      v + ((fname,) if fname else ()) + (paper_id,))
        else:
            c.execute("UPDATE papers SET active=0 WHERE truck_id=? AND type=?", (truck_id, p["type"]))
            c.execute("INSERT INTO papers(number,issue,expiry,agency,amount,remark,file,truck_id,"
                      "type,saved_at) VALUES(?,?,?,?,?,?,?,?,?,?)",
                      v + (fname, truck_id, p["type"], datetime.now().isoformat(" ", "minutes")))


# ---------- password ----------
def set_password(pw):
    salt = secrets.token_hex(16)
    put("pw", salt + ":" + hashlib.pbkdf2_hmac("sha256", pw.encode(), salt.encode(), 200_000).hex())


def check_password(pw):
    salt, h = get("pw").split(":")
    return secrets.compare_digest(
        h, hashlib.pbkdf2_hmac("sha256", pw.encode(), salt.encode(), 200_000).hex())


# ---------- backup ----------
def backup_bytes():
    with tempfile.TemporaryDirectory() as td:
        tmp = Path(td) / "trips.db"
        src, dst = sqlite3.connect(DBF), sqlite3.connect(tmp)
        src.backup(dst)
        src.close(); dst.close()
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
            z.write(tmp, "trips.db")
            for f in DOCS.iterdir():
                z.write(f, f"docs/{f.name}")
        return buf.getvalue()


def restore(data):
    """Galat file ho to ValueError, aur maujooda data ko haath nahi lagta."""
    with tempfile.TemporaryDirectory() as td:
        tmp = Path(td) / "trips.db"
        try:
            z = zipfile.ZipFile(io.BytesIO(data))
            tmp.write_bytes(z.read("trips.db"))
            src = sqlite3.connect(tmp)
            try:
                for t in ("trips", "trucks", "papers", "settings"):
                    src.execute(f"SELECT 1 FROM {t} LIMIT 1")
                files = {Path(n).name: z.read(n) for n in z.namelist()
                         if n.startswith("docs/") and not n.endswith("/")}
                dst = sqlite3.connect(DBF)
                src.backup(dst)
                dst.close()
            finally:
                src.close()
        except (zipfile.BadZipFile, KeyError, sqlite3.DatabaseError) as e:
            raise ValueError("Yeh is software ki backup file nahi hai.") from e
        for n, b in files.items():
            (DOCS / n).write_bytes(b)


if __name__ == "__main__" and sys.argv[1:] == ["reset-password"]:
    init()
    x("DELETE FROM settings WHERE k='pw'")
    print("Password hat gaya. Ab software kholkar naya password banaiye.")
