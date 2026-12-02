"""Endpoints that APs call. The emulator uses them now; a real AP (or a small bridge
program next to it) can use the same ones later.

  GET  /ap/v1/poll?ap_id=AP-S001-1&store=S001   -> pictures to show
  POST /ap/v1/result  {"ap_id": "...", "results": [{"job_id": 1, "ok": true, "battery": 97}]}

Send header X-AP-Key (AP_KEY, or DEMO_PASSWORD if AP_KEY is empty).
"""
import secrets

from fastapi import APIRouter, Depends, Header, HTTPException
from pydantic import BaseModel
from sqlalchemy.orm import Session

from . import config, services
from .db import get_session

router = APIRouter(prefix="/ap/v1", tags=["AP (access point)"])


def ap_key_check(x_ap_key: str | None = Header(default=None)):
    key = config.AP_KEY or config.DEMO_PASSWORD
    if key and not secrets.compare_digest(x_ap_key or "", key):
        raise HTTPException(401, "Wrong or missing X-AP-Key")


class Result(BaseModel):
    job_id: int
    ok: bool
    battery: int | None = None
    error: str = ""


class ResultsIn(BaseModel):
    ap_id: str
    results: list[Result]


@router.get("/poll", dependencies=[Depends(ap_key_check)])
def poll(ap_id: str, store: str = "", info: str = "", s: Session = Depends(get_session)):
    """The AP asks: anything new for my labels?"""
    if not ap_id.strip():
        raise HTTPException(400, "ap_id is required")
    jobs = services.ap_poll(s, ap_id.strip(), store.strip(), info)
    return {"ap_id": ap_id, "jobs": jobs, "poll_again_in": 2}


@router.post("/result", dependencies=[Depends(ap_key_check)])
def result(body: ResultsIn, s: Session = Depends(get_session)):
    """The AP reports which labels updated."""
    return services.ap_results(s, body.ap_id, [r.model_dump() for r in body.results])
