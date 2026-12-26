"""SQLite FTS5 candidate retrieval, followed by literal checks inside each thread."""
import math
import re
import sqlite3
import unicodedata
from pathlib import Path

from clean import clean

SCHEMA = 5
HAN = r"\u3400-\u9fff\uf900-\ufaff"
PART = re.compile(f"[{HAN}]+|[^{HAN}\\W_]+")
WORDS = re.compile(r"[a-z]{4,48}", re.ASCII)
DAY = re.compile(r"(?<!\d)(\d{4})[-./年](\d{1,2})(?:[-./月](\d{1,2})日?)?月?")


def grams(s):
    # Store each overlapping pair once per thread. No token frequency or offsets.
    for word in PART.findall(s):
        for j in range(len(word)-1):
            yield word[j:j+2]


def terms(query):
    q = DAY.sub(lambda m: m[1] + "-" + m[2].zfill(2)
                + ("-" + m[3].zfill(2) if m[3] else ""),
                unicodedata.normalize("NFKC", query).lower())
    # Dates are checked as a unit, so a month cannot match arbitrary message digits.
    return list(dict.fromkeys(re.findall(r"\d{4}-\d{2}(?:-\d{2})?|" + PART.pattern, q)))


def fuzzy_word(t):
    return 5 <= len(t) <= 32 and t.isascii() and t.isalpha()


def candidate_query(tokens):
    groups = []
    for t in tokens:
        gs = list(dict.fromkeys(grams(t)))
        if not gs:
            continue
        # Allow an edit, or a boundary between two Chinese words. Full validation below.
        if fuzzy_word(t) or (len(t) >= 4 and re.fullmatch(f"[{HAN}]+", t)):
            gs = [gs[0], gs[-1]] if len(t) >= 6 or not fuzzy_word(t) else gs
            join = " OR " if fuzzy_word(t) else " AND "
        else:
            join = " AND "
        groups.append("(" + join.join('"' + g + '"' for g in gs) + ")")
    return " AND ".join(groups)


def one_edit(a,b):
    if abs(len(a)-len(b)) > 1:
        return False
    if len(b) > len(a):
        a,b = b,a
    for i, (x,y) in enumerate(zip(a,b)):
        if x != y:
            if len(a) != len(b):
                return a[i+1:] == b[i:]
            return (a[i+1:] == b[i+1:] or
                    (a[i:i+2] == b[i:i+2][::-1] and a[i+2:] == b[i+2:]))
    return True


def split_han(t, doc):
    # Prefer the fewest components. Never turn an absent two-character term
    # into two unrelated single-character matches.
    if len(t) < 4 or len(t) > 32 or not re.fullmatch(f"[{HAN}]+", t):
        return None
    best = {0: []}
    for stop in range(2, len(t)+1):
        for start in range(stop-1):
            if start in best and t[start:stop] in doc:
                trial = best[start] + [t[start:stop]]
                if stop not in best or len(best[stop]) > len(trial):
                    best[stop] = trial
    return best.get(len(t))


def excerpt(body, lower, hits):
    locations = [(pos,len(t)) for t in hits if (pos := lower.find(t)) >= 0]
    if not locations:
        return ""
    locations.sort()
    # Show disjoint context from two turns when the query spans messages.
    start = locations[0][0]
    segments = [start]
    if locations[-1][0] - start > 44 or "\n" in body[start:locations[-1][0]]:
        segments.append(locations[-1][0])
    pieces = []
    for pos in segments:
        begin = max(body.rfind("\n",0,pos)+1, pos-(9 if len(segments)>1 else 18))
        end = min(len(body),begin+(28 if len(segments)>1 else 66))
        line = body.find("\n",pos,end)
        if line >= 0:
            end = line
        pieces.append(body[begin:end].strip())
    return ("…" if start > 18 else "") + " … ".join(pieces) + ("…" if end < len(body) else "")


def rank(row, tokens):
    title,project,date,body = (row[k] for k in ("title","project","date","body"))
    lower = body.lower() if any(t.lower() != t.upper() for t in tokens) else body
    doc = "\n".join([title.lower(),project.lower(),date,lower])
    hits = []
    score = 0
    for t in tokens:
        if t in doc:
            parts = [t]
            score += 12
        elif (parts := split_han(t,doc)):
            score += 9 - len(parts)
        elif fuzzy_word(t):
            match = next((m[0] for m in WORDS.finditer(doc)
                          if one_edit(t,m[0])), None)
            if not match:
                return None
            parts = [match]
            score += 3
        else:
            return None
        hits.extend(parts)
        score += sum((21 if p in title.lower() else 0)
                     + (12 if p in project.lower() else 0)
                     + (14 if p in date else 0)
                     + min(8,lower.count(p))*1.5 for p in parts) / len(parts)
    # A dedicated short conversation is often more relevant than a long passing mention.
    score -= math.log2(1+len(body)/3000)
    display = {k:row[k] for k in ("id","title","project","date")}
    display.update(archived=bool(row["archived"]), snippet=excerpt(body,lower,hits), highlights=hits)
    return score,display


def connect(path):
    db = sqlite3.connect(path, timeout=8)
    try:
        db.row_factory = sqlite3.Row
        db.execute("PRAGMA temp_store=MEMORY")
        db.execute("PRAGMA cache_size=-3000")
        db.execute("PRAGMA secure_delete=ON")
        return db
    except Exception:
        db.close()
        raise


def prepare(path: Path):
    """Only the account's own rebuildable cache is ever replaced."""
    if path.is_symlink():
        raise ValueError("Unexpected link")
    path.parent.mkdir(parents=True, exist_ok=True)
    for attempt in range(2):
        db = None
        try:
            db = connect(path)
            db.execute("PRAGMA journal_mode=WAL")
            db.execute("PRAGMA journal_size_limit=2097152")
            db.execute("PRAGMA wal_autocheckpoint=256")
            ver = db.execute("PRAGMA user_version").fetchone()[0]
            if ver not in (0,SCHEMA):
                raise ValueError("Schema changed")
            db.executescript("""
                CREATE TABLE IF NOT EXISTS docs(
                  id TEXT UNIQUE NOT NULL, title TEXT, project TEXT, date TEXT,
                  archived INTEGER, version TEXT, body TEXT);
                CREATE VIRTUAL TABLE IF NOT EXISTS hits USING fts5(
                  pairs, content='', contentless_delete=1, detail=none
                );
            """)
            db.execute(f"PRAGMA user_version={SCHEMA}")
            db.execute("SELECT id,body,version FROM docs LIMIT 0")
            db.execute("SELECT rowid FROM hits WHERE hits MATCH 'ok' LIMIT 1")
            if db.execute("PRAGMA quick_check(1)").fetchone()[0] != "ok":
                raise ValueError("Damaged index")
            db.execute("INSERT INTO hits(hits) VALUES('integrity-check')")
            if (db.execute("SELECT rowid FROM docs EXCEPT SELECT rowid FROM hits LIMIT 1").fetchone()
                    or db.execute("SELECT rowid FROM hits EXCEPT SELECT rowid FROM docs LIMIT 1").fetchone()):
                raise ValueError("Incomplete full-text index")
            db.commit()
            return db
        except (sqlite3.DatabaseError,ValueError) as exc:
            if db is not None:
                db.close()
            if attempt or (isinstance(exc,sqlite3.DatabaseError) and
                           getattr(exc,"sqlite_errorcode",0) & 255 not in
                           (sqlite3.SQLITE_CORRUPT, sqlite3.SQLITE_NOTADB)):
                raise
            for suffix in ("","-wal","-shm"):
                Path(str(path)+suffix).unlink(missing_ok=True)


def refresh(db, source, check=lambda:None, ready=lambda:None):
    rows = {r["id"]:r for r in source.catalog()}
    check()
    cached = {r["id"]:r for r in db.execute("SELECT rowid,id,title,project,date,archived,version FROM docs")}
    changed = []
    with db:
        for key,item in cached.items():
            if key not in rows:
                db.execute("DELETE FROM hits WHERE rowid=?", (item["rowid"],))
                db.execute("DELETE FROM docs WHERE id=?", (key,))
    ready()
    for key,r in rows.items():
        old = cached.get(key)
        title = clean(r["title"]) or "未命名对话"
        project = clean(r["project"])
        meta = (title,project,r["date"],bool(r["archived"]))
        if old and old["version"] == r["version"] and meta == tuple(old[k] for k in ("title","project","date","archived")):
            continue
        check()
        if old and old["version"] == r["version"]:
            body = db.execute("SELECT body FROM docs WHERE id=?",(key,)).fetchone()[0]
        else:
            body = "\n".join(line for msg in source.messages(r) if (line:=clean(msg)))
        pairs = " ".join(set(grams("\n".join([title,project,r["date"],body]).lower())))
        check()
        with db:
            if old:
                db.execute("DELETE FROM hits WHERE rowid=?", (old["rowid"],))
                db.execute("DELETE FROM docs WHERE id=?", (key,))
            rid = db.execute("INSERT INTO docs VALUES (?,?,?,?,?,?,?)",
                             (key,*meta,r["version"],body)).lastrowid
            db.execute("INSERT INTO hits(rowid,pairs) VALUES (?,?)", (rid,pairs))
        changed.append(key)
    return len(changed),len(cached.keys()-rows.keys())


def search(db, query, limit=30):
    parts = terms(query)
    if not parts or len(parts) > 32:
        return []
    match = candidate_query(parts)
    rows = db.execute("SELECT d.* FROM hits JOIN docs d ON d.rowid=hits.rowid WHERE hits MATCH ?",(match,)) if match else db.execute("SELECT * FROM docs")
    ranked = [hit for row in rows if (hit:=rank(row,parts))]
    ranked.sort(key=lambda hit:(hit[0],hit[1]["date"]),reverse=True)
    return [item for _,item in ranked[:limit]]
