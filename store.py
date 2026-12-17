"""Separate claims from reported display events. All writes are replayable."""

from collections import Counter
import hashlib, hmac, time
import psycopg
from psycopg.rows import dict_row
from materials import ROOT, VERSION, selected, ordered, content_hash


class Problem(Exception):
    def __init__(self, code, message, status=400):
        self.code, self.message, self.status = code, message, status


# The same predicate drives the allocator and the dashboard. Unused claims
# stop contributing after 30 minutes. Actual displays never expire.
ACTIVE = """s.shown_at IS NULL AND a.completed_at IS NULL
          AND a.reserved_at > clock_timestamp()-interval '30 minutes'"""


class Store:
    def __init__(self, catalog, cfg):
        self.catalog = catalog
        self.url = cfg["DATABASE_URL"]
        self.scope = cfg["PT02_MODE"] + ":" + cfg["PT02_RUN"]
        self.secret = cfg["PT02_SIGNING_KEY"].encode()
        self.fingerprint = self.sign("release", VERSION, catalog.fingerprint)
        with self.connect() as db:
            db.execute("SELECT pg_advisory_xact_lock(818420741)")
            db.execute((ROOT / "schema.sql").read_text("utf8"))
            db.execute(
                "INSERT INTO pt02_runs(scope,fingerprint) VALUES(%s,%s) ON CONFLICT DO NOTHING",
                (self.scope, self.fingerprint),
            )
            self.ready(db)

    def connect(self):
        return psycopg.connect(
            self.url,
            connect_timeout=3,
            row_factory=dict_row,
            options="-c statement_timeout=3500 -c lock_timeout=2200 -c timezone=UTC",
        )

    def sign(self, *parts):
        return hmac.new(
            self.secret, "\0".join((self.scope, *parts)).encode(), hashlib.sha256
        ).hexdigest()

    def ready(self, db):
        r = db.execute(
            "SELECT fingerprint FROM pt02_runs WHERE scope=%s", (self.scope,)
        ).fetchone()
        if not r or r["fingerprint"] != self.fingerprint:
            raise RuntimeError("Run material or signing key mismatch")
        db.execute(
            "SELECT 1 FROM pt02_assignments a JOIN pt02_slots s USING(scope,aid) LIMIT 0"
        )

    def execute(self, fn, *args):
        for attempt in range(2):
            try:
                with self.connect() as db:
                    return fn(db, *args)
            except (
                psycopg.OperationalError,
                psycopg.errors.SerializationFailure,
                psycopg.errors.DeadlockDetected,
                psycopg.errors.LockNotAvailable,
            ):
                if attempt:
                    raise
                time.sleep(0.08)

    def preflight(self, db, p, pid, session_id=None):
        # A fresh Qualtrics response can still belong to the same study session.
        # Persist only a keyed, run-specific digest of the session identifier.
        pre = self.sign("session", session_id) if session_id else self.sign("precheck", pid)
        db.execute(
            "INSERT INTO pt02_assignments(scope,pre,profile) VALUES (%s,%s,%s) ON CONFLICT DO NOTHING",
            (self.scope, pre, p),
        )
        row = db.execute(
            "SELECT profile,completed_at FROM pt02_assignments WHERE scope=%s AND pre=%s",
            (self.scope, pre),
        ).fetchone()
        if session_id and row["completed_at"]:
            raise Problem("ALREADY_COMPLETED", "This study session is complete.", 409)
        if p != row["profile"]:
            raise Problem(
                "PROFILE_CONFLICT", "Use the original profile for this response.", 409
            )
        return self.catalog.payload(p, self.catalog.precheck(p, pre), pre)

    def row(self, db, key, initial=False):
        col = "pre" if initial else "aid"
        r = db.execute(
            f"""SELECT *, reserved_at < clock_timestamp()-interval '6 hours' AS expired
            FROM pt02_assignments WHERE scope=%s AND {col}=%s FOR UPDATE""",
            (self.scope, key),
        ).fetchone()
        if not r:
            raise Problem(
                "UNKNOWN_ASSIGNMENT", "Assignment not found in this run.", 404
            )
        return r

    def reserve(self, db, pre, group, session_mode=False):
        row = self.row(db, pre, True)
        profile = row["profile"]
        if row["aid"]:
            if session_mode and row["completed_at"]:
                raise Problem("ALREADY_COMPLETED", "This study session is complete.", 409)
            if row["arm"] != group and not session_mode:
                raise Problem("GROUP_CONFLICT", "Group already assigned.", 409)
            if row["expired"]:
                raise Problem("EXPIRED", "Display session expired.", 410)
            return self.catalog.payload(profile, row["ids"], row["aid"])
        stratum = profile + "_" + group.split("_", 1)[1]
        # All three profiles with the same preferred topic share eight regulars.
        db.execute(
            "SELECT pg_advisory_xact_lock(hashtextextended(%s,0))",
            (self.scope + "/" + profile[0],),
        )
        counts = db.execute(
            f"""SELECT s.article,count(*) AS shared,
              count(*) FILTER (WHERE a.stratum=%s) AS n,
              count(*) FILTER (WHERE a.profile=%s AND a.arm=%s) AS context
              FROM pt02_slots s
              JOIN pt02_assignments a USING(scope,aid)
              WHERE s.scope=%s AND left(a.profile,1)=%s AND (s.shown_at IS NOT NULL OR ({ACTIVE}))
              GROUP BY s.article""",
            (stratum, profile, group, self.scope, profile[0]),
        ).fetchall()
        load = Counter({r["article"]: r["n"] for r in counts})
        shared = Counter({r["article"]: r["shared"] for r in counts})
        context = Counter({r["article"]: r["context"] for r in counts})
        ids = self.catalog.choose(profile, group, load, shared, context)
        aid = self.sign("final", pre, group, *ids)
        answer = self.catalog.payload(profile, ids, aid)
        db.execute(
            """UPDATE pt02_assignments SET aid=%s,arm=%s,stratum=%s,ids=%s,reserved_at=clock_timestamp()
                 WHERE scope=%s AND pre=%s""",
            (aid, group, stratum, ids, self.scope, pre),
        )
        db.execute(
            """INSERT INTO pt02_slots(scope,aid,article) SELECT %s,%s,unnest(%s::text[])""",
            (self.scope, aid, selected(ids, group)),
        )
        return answer

    def confirm(self, db, aid, group, order, ids, session_mode=False):
        r = self.row(db, aid)
        if r["expired"]:
            raise Problem("EXPIRED", "Display session expired.", 410)
        if session_mode and r["completed_at"]:
            raise Problem("ALREADY_COMPLETED", "This study session is complete.", 409)
        # Always verify the six proposed IDs, even if a restart randomized again.
        # Only the session endpoint can replace a new proposal with a pinned list.
        conflict = r["arm"] != group or r["order_id"] not in (None, order)
        if (conflict and not session_mode) or ordered(r["ids"], group, order) != ids:
            raise Problem(
                "LIST_MISMATCH", "Check group, order and all six displayed IDs.", 409
            )
        group, order = r["arm"], r["order_id"] or order
        ids = ordered(r["ids"], group, order)
        if not r["order_id"]:
            db.execute(
                """UPDATE pt02_assignments SET order_id=%s,confirmed_at=clock_timestamp()
                    WHERE scope=%s AND aid=%s""",
                (order, self.scope, aid),
            )
            if (
                db.execute(
                    """UPDATE pt02_slots SET pos=array_position(%s::text[],article)
                    WHERE scope=%s AND aid=%s""",
                    (ids, self.scope, aid),
                ).rowcount
                != 6
            ):
                raise RuntimeError("Missing display slots")
        result = dict(
            List_Status="ok",
            Display_Token=aid + "." + self.sign("display", aid),
            List_Count=6,
        )
        if session_mode:
            result.update(Group=group, Order_ID=order)
            for pos, article in enumerate(ids, 1):
                for field, value in self.catalog.items[article].items():
                    result[f"__js_Read_{pos:02}_{field}"] = value
        return result

    def show(self, db, aid, pos, article, checksum):
        r = self.row(db, aid)
        if not r["order_id"]:
            raise Problem("NOT_CONFIRMED", "List not validated.", 409)
        if ordered(r["ids"], r["arm"], r["order_id"])[pos - 1] != article:
            raise Problem(
                "POSITION_MISMATCH", "Article and position do not match.", 409
            )
        item = self.catalog.items[article]
        if checksum != content_hash(item["Title"], item["Text"]):
            raise Problem("CONTENT_MISMATCH", "Rendered material mismatch.", 409)
        if r["expired"]:
            raise Problem("EXPIRED", "Display session expired.", 410)
        res = db.execute(
            """UPDATE pt02_slots SET shown_at=COALESCE(shown_at,clock_timestamp())
                   WHERE scope=%s AND aid=%s AND article=%s AND pos=%s""",
            (self.scope, aid, article, pos),
        )
        if res.rowcount != 1:
            raise RuntimeError("Missing position")
        return dict(Status="ok", Position=pos)

    def complete(self, db, aid):
        r = self.row(db, aid)
        if not r["order_id"]:
            raise Problem("NOT_CONFIRMED", "List not validated.", 409)
        db.execute(
            """UPDATE pt02_assignments SET completed_at=COALESCE(completed_at,clock_timestamp())
                   WHERE scope=%s AND aid=%s""",
            (self.scope, aid),
        )
        n = db.execute(
            "SELECT count(shown_at) AS n FROM pt02_slots WHERE scope=%s AND aid=%s",
            (self.scope, aid),
        ).fetchone()["n"]
        return dict(
            Completion_Status="COMPLETED", Shown_Count=n, Review_Required=int(n != 6)
        )

    def report(self, db):
        return db.execute(
            f"""SELECT a.aid,a.profile,a.arm,a.stratum,a.order_id,a.reserved_at,a.completed_at,
                    s.article,s.pos,s.shown_at,({ACTIVE}) AS held
               FROM pt02_assignments a JOIN pt02_slots s USING(scope,aid)
               WHERE a.scope=%s ORDER BY a.created_at,a.aid,s.pos,s.article""",
            (self.scope,),
        ).fetchall()
