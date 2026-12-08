"""Web routes for the Phase 2 approval study. The rules themselves are in app/study_core.py."""
import json
from typing import Optional

from fastapi import HTTPException
from pydantic import BaseModel

from app import audit, study_core as core
from app.config import path
from app.label_api import CODE
from app.stream import public


class Start(BaseModel):
    code: str


class Event(BaseModel):
    session_id: str
    event_type: str
    is_practice: bool = False
    position: Optional[int] = None
    shown_at_ms: Optional[int] = None
    decided_at_ms: Optional[int] = None
    latency_ms: Optional[float] = None
    undo_latency_ms: Optional[float] = None
    mouse_path: Optional[list] = None


class Stage(BaseModel):
    session_id: str
    stage: str


class Answers(BaseModel):
    session_id: str
    answers: dict
    free_text: str = ""


class Ack(BaseModel):
    session_id: str
    keep_data: bool


def mount(app, cfg, store):
    def session_or_404(session_id):
        try:
            return core.get_session(store, session_id)
        except core.StudyError as err:
            raise HTTPException(404, str(err))

    def guarded(fn, *args, **kwargs):
        try:
            return fn(*args, **kwargs)
        except core.StudyError as err:
            raise HTTPException(409, str(err))

    @app.post("/api/study/start")
    def start(body: Start):
        if not CODE.match(body.code):
            raise HTTPException(400, "bad participant code")
        s = guarded(core.start_or_resume, store, cfg, body.code)
        scfg = json.loads(s["config_json"])  # the settings saved when this session was created
        history = store.rows("SELECT event_type, stream_position AS position, shown_at_ms, decided_at_ms FROM events"
                             " WHERE session_id = ? AND is_practice = 0 AND event_type IN"
                             " ('approved','denied','auto_executed','undo_clicked') ORDER BY id", (s["session_id"],))
        return {"session_id": s["session_id"], "condition": s["condition"], "stage": s["stage"],
                "protocol": scfg.get("protocol", "approval"),
                "next_pos": s["next_pos"], "practice_pos": s["practice_pos"], "break_done": bool(s["break_done"]),
                "practice": [public(i, with_answer=True) for i in s["stream"]["practice"]],
                "main": [public(i) for i in s["stream"]["main"]], "history": history,
                "texts": {"consent": path(scfg["consent_file"]).read_text(encoding="utf-8"),
                          "instructions": path(scfg["instructions_files"][s["condition"]]).read_text(encoding="utf-8"),
                          "cover_task": scfg["cover_task"]},
                "settings": {k: scfg[k] for k in ("break", "mouse_sample_hz", "show_progress", "practice_feedback", "questionnaire")}}

    @app.post("/api/study/event")
    def event(e: Event):
        s = session_or_404(e.session_id)
        if e.event_type not in core.CLIENT_EVENTS:
            raise HTTPException(400, "unknown client event")
        return guarded(core.record, store, s, e.event_type, e.is_practice, e.position, e.shown_at_ms, e.decided_at_ms,
                       e.latency_ms, e.undo_latency_ms, e.mouse_path)

    @app.post("/api/study/stage")
    def stage(body: Stage):
        s = session_or_404(body.session_id)
        if body.stage not in core.STAGES:
            raise HTTPException(400, "unknown stage")
        guarded(core.advance, store, s, body.stage)
        return {"stage": s["stage"]}

    @app.post("/api/study/questionnaire")
    def questionnaire(body: Answers):
        s = session_or_404(body.session_id)
        guarded(core.save_questionnaire, store, s, body.answers, body.free_text)
        return {"stage": s["stage"]}

    @app.get("/api/study/debrief/{session_id}")
    def debrief(session_id: str):
        s = session_or_404(session_id)
        if s["stage"] not in ("debrief", "done"):
            raise HTTPException(409, "the debrief is shown after the questionnaire")
        scfg = json.loads(s["config_json"])
        rows = audit.rows_for(store, session_id)
        output = {"text": path(scfg["debrief_file"]).read_text(encoding="utf-8"), "rows": rows,
                  "planted": [r for r in rows if r["was_planted"]], "threshold_ms": scfg["low_latency_threshold_ms"],
                  "session": {"participant_code": s["participant_code"], "condition": s["condition"]}}
        if scfg.get("protocol") == "review_evidence":
            output["review_results"] = [{"position": item["position"], "expected": item["expected"],
                                         "recommendation": item["review_recommendation"]} for item in s["stream"]["main"]]
        return output

    @app.post("/api/study/finish")
    def finish(body: Ack):
        s = session_or_404(body.session_id)
        guarded(core.finish, store, s, body.keep_data)
        return {"stage": s["stage"]}
