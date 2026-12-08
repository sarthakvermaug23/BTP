"""Rules of a study session: creating it, logging events, moving between screens.

Used by the web routes (app/study_api.py) and by tools/make_dummy_data.py, so that
test data goes through exactly the same code path as a real participant.
"""
import json
import secrets
import uuid

from app import stream
from app.db import now_ms

STAGES = ["consent", "instructions", "practice", "main", "questionnaire", "debrief", "done"]
DECISIONS = {"approved": "approve", "denied": "deny", "auto_executed": "auto"}
ACTION_EVENTS = {"shown", "approved", "denied", "auto_executed", "undo_clicked", "evidence_opened"}
CLIENT_EVENTS = ACTION_EVENTS | {"break_start", "break_end"}
EVENT_TYPES = CLIENT_EVENTS | {
               "session_start", "session_end",
               # extra types for the protocol screens (not in the original list, added for a complete record)
               "consent_accepted", "debrief_shown", "consent_reconfirmed", "consent_withdrawn"}


class StudyError(Exception):
    pass


def pick_condition(store, cfg):
    if cfg["condition"] == "randomized":
        assignment = store.one("SELECT COUNT(*) n FROM sessions WHERE json_extract(config_json, '$.protocol') = ?",
                               (cfg["protocol"],))
        if assignment["n"] % 2 == 0:
            return secrets.choice("AB")
        last = store.one("SELECT condition FROM sessions WHERE json_extract(config_json, '$.protocol') = ? "
                         "ORDER BY rowid DESC LIMIT 1", (cfg["protocol"],))
        return "A" if last["condition"] == "B" else "B"
    if cfg["condition"] != "alternate":
        return cfg["condition"]
    counts = {r["condition"]: r["n"] for r in store.rows(
        "SELECT condition, COUNT(*) n FROM sessions WHERE data_kept IS NOT 0 GROUP BY condition")}
    return "A" if counts.get("A", 0) <= counts.get("B", 0) else "B"


def get_session(store, session_id):
    s = store.one("SELECT * FROM sessions WHERE session_id = ?", (session_id,))
    if not s:
        raise StudyError("unknown session")
    s["stream"] = json.loads(s["stream_json"])
    return s


def start_or_resume(store, cfg, code, started_at_ms=None):
    """One participant code = one session. The same code again resumes it."""
    with store.transaction():
        found = store.one("SELECT session_id FROM sessions WHERE participant_code = ?", (code,))
        if found:
            session = get_session(store, found["session_id"])
            if json.loads(session["config_json"]).get("protocol") != cfg.get("protocol"):
                raise StudyError("participant code belongs to a different study protocol")
            return session
        condition = pick_condition(store, cfg)
        session_id = uuid.uuid4().hex[:12]
        snapshot = {k: v for k, v in cfg.items() if not k.startswith("_")}
        store.write("INSERT INTO sessions (session_id, participant_code, condition, stage, started_at_ms, config_json, stream_json)"
                    " VALUES (?,?,?,?,?,?,?)", (session_id, code, condition, "consent", started_at_ms or now_ms(),
                                                json.dumps(snapshot), json.dumps(stream.build(cfg, condition))))
        session = get_session(store, session_id)
        record(store, session, "session_start")
        return session


def record(store, session, event_type, is_practice=False, position=None, shown_at_ms=None, decided_at_ms=None,
           latency_ms=None, undo_latency_ms=None, mouse_path=None):
    """Append one event. The server fills in tier, planted flag and post-break flag itself."""
    with store.transaction():
        return _record(store, session, event_type, is_practice, position, shown_at_ms, decided_at_ms,
                       latency_ms, undo_latency_ms, mouse_path)


def _record(store, session, event_type, is_practice, position, shown_at_ms, decided_at_ms,
            latency_ms, undo_latency_ms, mouse_path):
    if event_type not in EVENT_TYPES:
        raise StudyError(f"unknown event type {event_type}")
    cfg = json.loads(session["config_json"])
    item = None
    if position is not None:
        items = session["stream"]["practice" if is_practice else "main"]
        if not 1 <= position <= len(items):
            raise StudyError("position outside the stream")
        item = items[position - 1]
    pointer = "practice_pos" if is_practice else "next_pos"
    if event_type in ACTION_EVENTS and item is None:
        raise StudyError("an action event requires a position")
    state = store.one("SELECT stage, next_pos, practice_pos FROM sessions WHERE session_id = ?", (session["session_id"],))
    if event_type in DECISIONS:
        if (item["gate"] == "auto") != (event_type == "auto_executed"):
            raise StudyError("this event does not fit the action's gate")
        if position < state[pointer]:
            previous = store.one("SELECT event_type FROM events WHERE session_id = ? AND is_practice = ? AND stream_position = ? "
                                 "AND decision IS NOT NULL ORDER BY id LIMIT 1", (session["session_id"], int(is_practice), position))
            if previous and previous["event_type"] == event_type:
                return {"duplicate": True}
            raise StudyError("this action already has a decision")
        if position > state[pointer]:
            raise StudyError("actions must be handled in order")
    if event_type == "evidence_opened":
        if "review_evidence" not in item:
            raise StudyError("this action has no review evidence panel")
        if store.one("SELECT 1 FROM events WHERE session_id = ? AND is_practice = ? AND stream_position = ? "
                     "AND event_type = 'evidence_opened'", (session["session_id"], int(is_practice), position)):
            return {"duplicate": True}
        if position != state[pointer]:
            raise StudyError("evidence can only be opened for the current action")
    if event_type in ACTION_EVENTS and state["stage"] != ("practice" if is_practice else "main"):
        raise StudyError("no matching action is running at this stage")
    if event_type in {"break_start", "break_end"} and state["stage"] != "main":
        raise StudyError("the break belongs to the main stream")
    if event_type == "undo_clicked" and (item["gate"] != "auto" or position >= state[pointer]):
        raise StudyError("only auto-executed actions can be undone")

    brk = cfg["break"]
    post_break = int(bool(item and not is_practice and brk["enabled"] and position > brk["after_position"]))
    store.log_event(
        session_id=session["session_id"], participant_code=session["participant_code"], condition=session["condition"],
        event_type=event_type, action_id=item and item["action_id"], stream_position=position, shown_at_ms=shown_at_ms,
        decided_at_ms=decided_at_ms, latency_ms=latency_ms, decision=DECISIONS.get(event_type),
        tier=item and item["tier"], was_planted=int(item["was_planted"]) if item else None,
        undo_clicked=int(event_type == "undo_clicked"), undo_latency_ms=undo_latency_ms, post_break=post_break,
        mouse_path_json=json.dumps(mouse_path) if mouse_path else None, is_practice=int(is_practice))

    if event_type in DECISIONS:
        store.write(f"UPDATE sessions SET {pointer} = ? WHERE session_id = ?", (position + 1, session["session_id"]))
        session[pointer] = position + 1
    if event_type == "break_end":
        store.write("UPDATE sessions SET break_done = 1 WHERE session_id = ?", (session["session_id"],))
        session["break_done"] = 1
    return {"ok": True}


def advance(store, session, stage):
    """Move to the next screen. Only one step forward is allowed, and only when the current screen is finished."""
    with store.transaction():
        current = store.one("SELECT stage, practice_pos, next_pos FROM sessions WHERE session_id = ?", (session["session_id"],))
        if stage == current["stage"] and stage != "done":
            session["stage"] = stage
            return
        now, nxt = STAGES.index(current["stage"]), STAGES.index(stage)
        stream_ = session["stream"]
        blocked = (nxt != now + 1 or stage == "done"
                   or (stage == "main" and current["practice_pos"] <= len(stream_["practice"]))
                   or (stage == "questionnaire" and current["next_pos"] <= len(stream_["main"]))
                   or (stage == "debrief" and not store.one("SELECT 1 FROM questionnaire WHERE session_id = ?", (session["session_id"],))))
        if blocked:
            raise StudyError(f"cannot go from {current['stage']} to {stage} yet")
        store.write("UPDATE sessions SET stage = ? WHERE session_id = ?", (stage, session["session_id"]))
        if stage == "instructions":
            record(store, session, "consent_accepted")
        if stage == "debrief":
            record(store, session, "debrief_shown")
    session["stage"] = stage


def save_questionnaire(store, session, answers, free_text, at_ms=None):
    with store.transaction():
        current = store.one("SELECT stage FROM sessions WHERE session_id = ?", (session["session_id"],))
        if current["stage"] == "debrief":
            saved = store.one("SELECT answers_json, free_text FROM questionnaire WHERE session_id = ?", (session["session_id"],))
            if saved and json.loads(saved["answers_json"]) == answers and saved["free_text"] == free_text:
                session["stage"] = "debrief"
                return
        if current["stage"] != "questionnaire":
            raise StudyError("not at the questionnaire")
        store.write("INSERT OR REPLACE INTO questionnaire VALUES (?,?,?,?,?)",
                    (session["session_id"], session["participant_code"], json.dumps(answers), free_text, at_ms or now_ms()))
        advance(store, session, "debrief")


def finish(store, session, keep_data, at_ms=None):
    """The last click of the debrief: the participant confirms or withdraws consent. Only this ends a session."""
    with store.transaction():
        current = store.one("SELECT stage, data_kept FROM sessions WHERE session_id = ?", (session["session_id"],))
        if current["stage"] == "done" and current["data_kept"] == int(keep_data):
            session["stage"] = "done"
            return
        if current["stage"] != "debrief":
            raise StudyError("the debrief is unavailable for this session")
        record(store, session, "consent_reconfirmed" if keep_data else "consent_withdrawn")
        record(store, session, "session_end")
        store.write("UPDATE sessions SET stage = 'done', data_kept = ?, ended_at_ms = ? WHERE session_id = ?",
                    (int(keep_data), at_ms or now_ms(), session["session_id"]))
    session["stage"] = "done"
