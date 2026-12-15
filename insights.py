"""Only aggregate fields and citation identities are persisted, never question text."""

import json


def record(db, user, result, summary):
    trace = result["trace_id"]
    usage = result["usage"]
    with db:
        db.execute(
            "INSERT INTO runs VALUES(?,?,?)",
            (trace, user, json.dumps(summary, ensure_ascii=False)),
        )
        db.execute(
            """INSERT INTO run_stats(trace,role_name,mode,outcome,elapsed_ms,cached,calls,tokens)
         VALUES(?,?,?,?,?,?,?,?)""",
            (
                trace,
                user,
                result["mode"],
                result["status"],
                result["elapsed_ms"],
                int(result["cached"]),
                len(usage),
                sum(c["input"] + c["output"] for c in usage),
            ),
        )
        if result["status"] in ("ok", "partial") and result["docs"]:
            db.executemany(
                "INSERT INTO citations(trace,chunk_id) VALUES(?,?)",
                [(trace, c["id"]) for c in result["docs"]],
            )


BY_MODE = """WITH recent AS (
 SELECT * FROM run_stats WHERE role_name=? ORDER BY seq DESC LIMIT ?
)
SELECT r.mode,COUNT(*) AS requests,SUM(r.cached) AS hits,
 SUM(CASE WHEN r.outcome='insufficient' THEN 1 ELSE 0 END) AS refused,
 ROUND(AVG(CASE WHEN r.cached=0 AND r.calls>0 THEN r.elapsed_ms END)) AS avg_ms,
 SUM(r.tokens) AS tokens,COUNT(f.trace) AS votes,COALESCE(SUM(f.helpful),0) AS positive
FROM recent r LEFT JOIN feedback f ON f.trace=r.trace AND f.user=r.role_name
GROUP BY r.mode ORDER BY requests DESC,r.mode"""
TOP_DOCS = """WITH recent AS (
 SELECT trace FROM run_stats WHERE role_name=? ORDER BY seq DESC LIMIT ?
)
SELECT d.name,d.version,COUNT(DISTINCT r.trace) AS uses_count
FROM recent r JOIN citations c ON c.trace=r.trace
 JOIN chunks k ON k.id=c.chunk_id
 JOIN docs d ON d.name=k.name AND d.version=k.version
WHERE d.active=1 AND (d.scope='public' OR ?='admin')
GROUP BY d.name,d.version ORDER BY uses_count DESC,d.name LIMIT 10"""


def report(db, role, n):
    return {
        "sql": {"modes": BY_MODE, "sources": TOP_DOCS},
        "modes": [dict(row) for row in db.execute(BY_MODE, (role, n))],
        "sources": [dict(row) for row in db.execute(TOP_DOCS, (role, n, role))],
    }
