"""Relay explicit operator answers between the local web viewer and episode worker."""
import json
from pathlib import Path
import queue
import time
import uuid


def save(path, value):
    temporary = path.with_suffix(path.suffix + ".tmp")
    temporary.write_text(json.dumps(value))
    temporary.replace(path)


def request_clarification(folder, trace, question, timeout=45, cancel_event=None):
    folder = Path(folder)
    request = {"id": uuid.uuid4().hex, "episode_index": trace.state["episode_index"],
               "question": question, "pending": True, "deadline": time.time() + timeout}
    save(folder / "clarification-request.json", request)
    trace.emit("clarification", phase="clarification", summary=question)
    answer = None
    try:
        while time.time() < request["deadline"]:
            if cancel_event is not None and cancel_event.is_set():
                return None
            try:
                reply = json.loads((folder / "clarification-answer.json").read_text())
                if reply.get("id") == request["id"] and isinstance(reply.get("text"), str):
                    answer = reply["text"].strip()
                    if answer:
                        trace.emit("clarification_answer", phase="planning", summary="Operator clarification received.", answer=answer)
                        return answer
            except (OSError, ValueError):
                pass
            time.sleep(0.2)
        trace.emit("clarification_timeout", phase="failed", summary="No operator answer arrived before the clarification deadline.")
        return None
    finally:
        save(folder / "clarification-request.json", {**request, "pending": False, "answered": bool(answer)})


def relay_clarification(folder, viewer, report):
    request = None
    try:
        candidate = json.loads((folder / "clarification-request.json").read_text())
        if (report["status"] == "running" and report.get("current")
                and candidate.get("episode_index") == report["current"]["index"]
                and candidate.get("pending") and candidate["deadline"] > time.time()):
            request = candidate
    except (OSError, ValueError):
        pass
    while True:
        try:
            reply = viewer.answers.get_nowait()
        except queue.Empty:
            break
        if request and reply.get("id") == request["id"]:
            save(folder / "clarification-answer.json", reply)
            request = {**request, "submitted": True}
    if request:
        try:
            reply = json.loads((folder / "clarification-answer.json").read_text())
            if reply.get("id") == request["id"]:
                request = {**request, "submitted": True}
        except (OSError, ValueError):
            pass
    viewer.telemetry.state["clarification"] = request
