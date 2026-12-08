"""CSV export. Phase 2 results require completed sessions and reconfirmed consent."""
import csv
import io

from fastapi import HTTPException
from fastapi.responses import Response

KEPT = "session_id IN (SELECT session_id FROM sessions WHERE stage = 'done' AND data_kept = 1)"
QUERIES = {
    "events": f"SELECT * FROM events WHERE {KEPT} ORDER BY id",
    "sessions": f"SELECT session_id, participant_code, condition, stage, started_at_ms, ended_at_ms, data_kept "
                f"FROM sessions WHERE {KEPT} ORDER BY started_at_ms",
    "questionnaire": f"SELECT * FROM questionnaire WHERE {KEPT} ORDER BY submitted_at_ms",
    "labels": "SELECT participant_code, action_id, risk_label, reversibility_label, latency_ms, risk_latency_ms, "
              "reversibility_latency_ms, labelled_at_ms FROM labels ORDER BY id",
}


def table_csv(store, name):
    rows = store.rows(QUERIES[name])
    cols = list(rows[0]) if rows else store.columns(QUERIES[name])
    out = io.StringIO()
    writer = csv.DictWriter(out, fieldnames=cols)
    writer.writeheader()
    writer.writerows(rows)
    return out.getvalue()


def mount(app, cfg, store):
    @app.get("/api/export/{name}.csv")
    def export(name: str):
        if name not in QUERIES:
            raise HTTPException(404, "unknown table")
        return Response(table_csv(store, name), media_type="text/csv",
                        headers={"Content-Disposition": f'attachment; filename="{name}.csv"'})
