"""Pretest 02. Use app:create_app() with Gunicorn."""

import csv, hmac, io, itertools, os, re
from collections import Counter, defaultdict
from flask import Flask, jsonify, render_template, request, Response
from werkzeug.exceptions import BadRequest, HTTPException
import psycopg
from materials import Catalog, TOPICS, CODES, GROUPS, ORDERS, VERSION
from store import Store, Problem


def topic(value):
    if isinstance(value, str):
        value = value.strip()
    if type(value) in (float, int) and value in TOPICS:
        return TOPICS[value][0]
    if type(value) == str and value in ("1", "2", "3", "4"):
        return TOPICS[int(value)][0]
    raise Problem("INVALID_TOPIC_CODE", "Use topic codes 1 to 4.")


def check(value, pattern, code):
    if not isinstance(value, str) or not re.fullmatch(pattern, value):
        raise Problem(code, "Check the request field.")
    return value


def hexid(v):
    return check(v, r"[a-f0-9]{64}", "INVALID_ID")


def valid_choice(v, choices):
    if not isinstance(v, str) or v not in choices:
        raise Problem("INVALID_CONDITION", "Check group or order code.")
    return v


def equal(a, b):
    return hmac.compare_digest(a.encode(), b.encode())


def body(*keys):
    if request.args:
        raise Problem("UNEXPECTED_PARAMETER", "Do not pass data in the URL.")
    if not request.is_json:
        raise Problem("JSON_REQUIRED", "Use application/json.", 415)
    try:
        d = request.get_json()
    except BadRequest:
        raise Problem("MALFORMED_JSON", "Invalid JSON.") from None
    if not isinstance(d, dict):
        raise Problem("INVALID_JSON_OBJECT", "Expected a JSON object.")
    if "non_preferred" in d:
        raise Problem("LEGACY_PARAMETER", "Use rarely_read.")
    if set(keys) - d.keys():
        raise Problem("MISSING_PARAMETER", "Missing required field.")
    if d.keys() - set(keys):
        raise Problem("UNEXPECTED_PARAMETER", "Unexpected field.")
    if any(isinstance(v, str) and ("$" + "{" in v or "{{" in v) for v in d.values()):
        raise Problem("UNRESOLVED_REFERENCE", "Unresolved piped text.")
    return d


def summary(rows, catalog):
    count = defaultdict(Counter)
    shown = Counter()
    completed = set()
    assigned = set()
    validated = set()
    for r in rows:
        a = r["aid"]
        assigned.add(a)
        if r["order_id"]:
            validated.add(a)
        if r["completed_at"]:
            completed.add(a)
        if r["shown_at"]:
            shown[a] += 1
        count[r["stratum"]][r["article"]] += int(bool(r["shown_at"]))
    stats = []
    held = Counter((r["stratum"], r["article"]) for r in rows if r["held"])
    for a, b in itertools.permutations(CODES, 2):
        for u, share in itertools.product(("LowU", "HighU"), ("LowP", "HighP")):
            key = f"{a}{b}_{u}_{share}"
            for k, ids in enumerate(catalog.buckets(a + b)):
                if k and k != (1 if u == "LowU" else 2):
                    continue
                for i in ids:
                    stats.append(
                        dict(
                            profile=a + b,
                            level=u,
                            proportion=share,
                            kind="Cross" if k else "Regular",
                            article=i,
                            shown=count[key][i],
                            held=held[key, i],
                        )
                    )
    metrics = {
        "Assigned": len(assigned),
        "Confirmed lists": len(validated),
        "Shown articles": sum(shown.values()),
        "In reserve": sum(held.values()),
        "Six shown": sum(x == 6 for x in shown.values()),
        "Submitted": len(completed),
        "Submitted with gaps": sum(shown[a] < 6 for a in completed),
    }
    return metrics, stats


def download(data, fields=None, filename="pt02_exposure.csv"):
    buf = io.StringIO()
    w = csv.DictWriter(buf, fieldnames=fields or data[0].keys())
    w.writeheader()
    w.writerows(data)
    return Response(
        buf.getvalue(),
        mimetype="text/csv",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


def create_app(config=None):
    cfg = os.environ if config is None else config
    mode = cfg.get("PT02_MODE", "test")
    if mode not in ("test", "live") or not re.fullmatch(
        "[a-z0-9_-]{1,48}", cfg.get("PT02_RUN", "")
    ):
        raise RuntimeError("Set PT02_MODE and PT02_RUN.")
    keys = [
        cfg.get("PT02_" + name + "_KEY", "") for name in ("API", "ADMIN", "SIGNING")
    ]
    if len(set(keys)) != 3 or not all(
        re.fullmatch("[a-zA-Z0-9_-]{32,128}", v) and len(set(v)) >= 10 for v in keys
    ):
        raise RuntimeError("Use three distinct random keys.")
    if not cfg.get("DATABASE_URL"):
        raise RuntimeError("Database required.")
    origins = {s.strip() for s in cfg.get("PT02_ORIGINS", "").split(",")}
    if not all(
        re.fullmatch(r"https://[A-Za-z0-9.-]+(?::[0-9]{1,5})?", v) for v in origins
    ):
        raise RuntimeError("Set explicit HTTPS survey origins.")
    cat = Catalog()
    store = Store(cat, {**cfg, "PT02_MODE": mode})
    app = Flask(__name__)
    app.config["MAX_CONTENT_LENGTH"] = 16384
    app.json.sort_keys = False
    app.json.ensure_ascii = False

    @app.before_request
    def guard():
        if request.path.startswith("/admin"):
            auth = request.authorization
            if not (
                auth
                and auth.type == "basic"
                and auth.username == "review"
                and equal(auth.password or "", keys[1])
            ):
                return Response(
                    status=401, headers={"WWW-Authenticate": 'Basic realm="Pretest 02"'}
                )
        elif request.path == "/exposure":
            if request.headers.get("Origin") not in origins:
                raise Problem("ORIGIN_DENIED", "Unknown survey origin.", 403)
        elif request.method == "POST" and not equal(
            request.headers.get("X-API-Key", ""), keys[0]
        ):
            raise Problem("UNAUTHORIZED", "Server authentication required.", 401)

    @app.after_request
    def headers(r):
        r.headers.update(
            {
                "Cache-Control": "no-store",
                "X-Content-Type-Options": "nosniff",
                "Referrer-Policy": "no-referrer",
                "Content-Security-Policy": "default-src 'none'; style-src 'unsafe-inline'; frame-ancestors 'none'",
            }
        )
        if request.path == "/exposure" and request.headers.get("Origin") in origins:
            r.headers.update(
                {
                    "Access-Control-Allow-Origin": request.headers["Origin"],
                    "Vary": "Origin",
                    "Access-Control-Allow-Headers": "Content-Type",
                    "Access-Control-Allow-Methods": "POST, OPTIONS",
                }
            )
        return r

    @app.errorhandler(Exception)
    def failed(err):
        if isinstance(err, HTTPException):
            err = Problem("HTTP_" + str(err.code), err.name, err.code)
        if isinstance(err, psycopg.Error):
            app.logger.warning("Database failure %s", type(err).__name__)
            err = Problem("DATABASE_UNAVAILABLE", "Temporary database failure.", 503)
        if not isinstance(err, Problem):
            app.logger.error("Service failure %s", type(err).__name__)
            err = Problem("SERVICE_ERROR", "Unable to assemble a validated list.", 500)
        return jsonify(
            Status="error", Error_Code=err.code, Error_Message=err.message
        ), err.status

    @app.get("/")
    @app.get("/health")
    def health():
        store.execute(store.ready)
        return jsonify(
            Status="ready",
            Deployment_ID=VERSION,
            Pool_SHA256=cat.sha,
            **{k + "_Count": v for k, v in cat.counts.items()},
            Mode=mode,
        )

    @app.post("/generate-recommendation")
    @app.post("/session/precheck")
    def preflight():
        session_mode = request.path == "/session/precheck"
        extra = ("session_id",) if session_mode else ()
        d = body("preferred", "rarely_read", "participant_id", *extra)
        a = topic(d["preferred"])
        b = topic(d["rarely_read"])
        if a == b:
            raise Problem("SAME_TOPICS", "Topics must differ.")
        pid = d["participant_id"]
        pid = check(
            pid.strip() if isinstance(pid, str) else pid,
            r"[a-zA-Z0-9._:-]{1,128}",
            "INVALID_PARTICIPANT_ID",
        )
        sid = d.get("session_id", "")
        if sid not in (None, ""):
            sid = check(sid, r"[a-zA-Z0-9._:-]{1,128}", "INVALID_SESSION_ID")
        elif session_mode and mode != "test":
            raise Problem("MISSING_SESSION", "A study session is required.")
        return jsonify(store.execute(store.preflight, a + b, pid, sid))

    @app.post("/reserve")
    @app.post("/session/reserve")
    def reserve():
        d = body("precheck_id", "group")
        return jsonify(
            store.execute(
                store.reserve, hexid(d["precheck_id"]), valid_choice(d["group"], GROUPS),
                request.path == "/session/reserve",
            )
        )

    @app.post("/confirm-list")
    @app.post("/session/confirm-list")
    def confirm():
        fields = [f"read_{j:02}_id" for j in range(1, 7)]
        d = body("assignment_id", "group", "order_id", *fields)
        return jsonify(
            store.execute(
                store.confirm,
                hexid(d["assignment_id"]),
                valid_choice(d["group"], GROUPS),
                valid_choice(d["order_id"], ORDERS),
                [d[k] for k in fields],
                request.path == "/session/confirm-list",
            )
        )

    @app.post("/exposure")
    def exposure():
        d = body("display_token", "position", "article_id", "content_sha256")
        ticket = check(
            d["display_token"], r"[a-f0-9]{64}\.[a-f0-9]{64}", "INVALID_TOKEN"
        )
        aid, sig = ticket.split(".")
        if not equal(sig, store.sign("display", aid)):
            raise Problem("INVALID_TOKEN", "Invalid display ticket.", 403)
        pos = d["position"]
        if type(pos) != int or not 1 <= pos <= 6:
            raise Problem("INVALID_POSITION", "Use 1 to 6.")
        return jsonify(
            store.execute(
                store.show, aid, pos, d["article_id"], hexid(d["content_sha256"])
            )
        )

    @app.post("/complete")
    def complete():
        return jsonify(
            store.execute(store.complete, hexid(body("assignment_id")["assignment_id"]))
        )

    @app.get("/admin")
    @app.get("/admin/coverage.csv")
    @app.get("/admin/displays.csv")
    @app.get("/admin/assignments.csv")
    def report():
        rows = store.execute(store.report)
        if request.path.endswith("/assignments.csv"):
            metadata = [
                "aid",
                "profile",
                "arm",
                "order_id",
                "reserved_at",
                "completed_at",
            ]
            assignments = {}
            for r in rows:
                record = assignments.setdefault(
                    r["aid"], {**{k: r[k] for k in metadata}, "shown": 0, "held": 0}
                )
                record["shown"] += int(bool(r["shown_at"]))
                record["held"] += int(r["held"])
            for record in assignments.values():
                record["review_required"] = int(
                    bool(record["completed_at"]) and record["shown"] != 6
                )
            return download(
                list(assignments.values()),
                metadata + ["shown", "held", "review_required"],
                "pt02_assignments.csv",
            )
        if request.path.endswith("/displays.csv"):
            fields = [
                "aid",
                "profile",
                "arm",
                "order_id",
                "pos",
                "article",
                "shown_at",
                "completed_at",
            ]
            return download(
                [{k: r[k] for k in fields} for r in rows if r["shown_at"]],
                fields,
                "pt02_displays.csv",
            )
        metrics, data = summary(rows, cat)
        if request.path.endswith(".csv"):
            return download(data)
        return render_template(
            "admin.html", scope=store.scope, metrics=metrics, rows=data
        )

    return app


if __name__ == "__main__":
    create_app().run(host="127.0.0.1", port=8080, debug=False)
