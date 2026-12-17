"""Revenue close: the month's stages 1-3 as one flow.

The month's files are dropped into slots as they arrive. Each stage runs as soon as its files (and the earlier stage)
are in, with the existing stage use cases; a replaced file re-runs its stage and every stage after it, and the
decisions already made carry over to the new runs. The maker submits the month once and the checker approves it once,
which signs off all three runs together."""

import re
from datetime import datetime, timezone

from fastapi import HTTPException, status
from sqlalchemy import insert, select
from sqlalchemy.orm import Session

from app import audit
from app.models import (
    AuditLog,
    KeyReview,
    RevenueClose,
    Run,
    RunKey,
    Stage2Item,
    Stage2Review,
    Stage2Run,
    Stage3Item,
    Stage3Proposal,
    Stage3Review,
    Stage3Run,
    Upload,
    User,
)
from app.services import revenue as stage1_svc
from app.services import revenue_stage2 as stage2_svc
from app.services import revenue_stage3 as stage3_svc
from app.services.uploads import HANDLERS, checked_path, upload_view
from recon_core.revenue.stage1 import DEFAULT_TOLERANCE_PAISE
from recon_core.revenue.stage2 import fiscal_period, sap_file_summary
from recon_core.sources.base import load_source
from recon_core.sources.revenue import SAP_REV

SLOTS = {"obr": "obr", "emsis": "emsis", "sap": "sap_revenue", "ptoc": "ptoc"}  # slot -> upload source
SLOT_NAME = {"obr": "OBR", "emsis": "EMSIS", "sap": "SAP revenue dump", "ptoc": "PTOC report",
             "trackers": "manual entry trackers"}
RUN_MODELS = {1: Run, 2: Stage2Run, 3: Stage3Run}
CARRIED = re.compile(r"\s*· carried from run #\d+$")


def month_label(month: str) -> str:
    return datetime.strptime(month, "%Y%m").strftime("%b %Y")


def get(db: Session, month: str, lock: bool = False) -> RevenueClose:
    query = select(RevenueClose).where(RevenueClose.month == month)
    close = db.scalars(query.with_for_update() if lock else query).first()
    if close is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, f"No revenue close for {month_label(month)}")
    return close


def close_of_run(db: Session, run) -> RevenueClose | None:
    """The close of the run's month, if the month has one."""
    return db.scalars(select(RevenueClose).where(RevenueClose.month == run.month)).first()


def guard_sign_off(db: Session, stage: int, run) -> None:
    """A run in a month with a close is signed off with the month, not on its own."""
    close = close_of_run(db, run)
    if close is None:
        return
    current = getattr(close, f"stage{stage}_run_id")
    where = f"Revenue close · {month_label(close.month)}"
    if current == run.id:
        raise HTTPException(status.HTTP_409_CONFLICT, f"This run is signed off with the month: open {where}")
    raise HTTPException(status.HTTP_409_CONFLICT,
                        f"This run was replaced by run #{current} in {where}" if current else
                        f"This month is signed off on {where}")


def run_close_view(db: Session, stage: int, run) -> dict | None:
    """For the stage pages: the month's close and whether this run is its current one."""
    close = close_of_run(db, run)
    if close is None:
        return None
    return {"month": close.month, "state": close.state, "current": getattr(close, f"stage{stage}_run_id") == run.id,
            "current_run_id": getattr(close, f"stage{stage}_run_id")}


def start(db: Session, user: User, month: str) -> RevenueClose:
    if db.scalars(select(RevenueClose).where(RevenueClose.month == month)).first() is not None:
        raise HTTPException(status.HTTP_409_CONFLICT, f"{month_label(month)} is already started")
    close = RevenueClose(month=month, tracker_upload_ids=[], tolerance_paise=DEFAULT_TOLERANCE_PAISE, state="draft",
                         created_by=user.id)
    db.add(close)
    db.flush()
    audit.record(db, user, "revenue_close_started", "revenue_close", close.id, month=month)
    db.commit()
    return close


def _editable(close: RevenueClose) -> None:
    if close.state != "draft":
        raise HTTPException(status.HTTP_409_CONFLICT,
                            f"{month_label(close.month)} is {close.state}; files and settings can change only on a draft")


def _upload(db: Session, upload_id: int, source: str, slot: str) -> Upload:
    upload = db.get(Upload, upload_id)
    if upload is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, f"No upload with id {upload_id}")
    if upload.source != source:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT,
                            f"{upload.file_name} is a {HANDLERS[upload.source].label}, not the {SLOT_NAME[slot]}")
    errors = [p for p in upload.problems if p["level"] == "error"]
    if errors:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT,
                            {"message": f"{upload.file_name} has errors", "problems": errors})
    return upload


def _check_month(close: RevenueClose, upload: Upload, slot: str) -> None:
    month = (upload.month or "").replace("-", "")  # uploads give "202607" (sometimes "2026-07")
    if slot in ("obr", "emsis") and month and month != close.month:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT,
                            f"This {SLOT_NAME[slot]} is for {month_label(month)}, not {month_label(close.month)}")
    if slot == "sap":
        period = fiscal_period(close.month)
        periods = sap_file_summary(load_source(checked_path(upload), SAP_REV))["periods"]
        if period not in periods:
            found = ", ".join(p for p in periods if p != "unreadable") or "none"
            raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT,
                                f"The SAP dump has no lines for period {period} ({month_label(close.month)}); "
                                f"periods in the file: {found}")


def attach(db: Session, user: User, close: RevenueClose, slot: str, upload_ids: list[int]) -> RevenueClose:
    """Put a file in its slot (trackers, one or several, are added to the list), then run what can run once."""
    _editable(close)
    if slot == "trackers":
        added = []
        for upload_id in upload_ids:
            upload = _upload(db, upload_id, "manual_tracker", slot)
            have = [db.get(Upload, i) for i in [*close.tracker_upload_ids, *(u.id for u in added)]]
            if any(u.sha256 == upload.sha256 for u in have):
                raise HTTPException(status.HTTP_409_CONFLICT, f"{upload.file_name}: the same tracker file is already in this month")
            added.append(upload)
        close.tracker_upload_ids = [*close.tracker_upload_ids, *(u.id for u in added)]
        for upload in added:
            audit.record(db, user, "revenue_close_file", "revenue_close", close.id, month=close.month, slot=slot,
                         upload=upload.id, file_name=upload.file_name)
        names = ", ".join(u.file_name for u in added)
        advance(db, user, close, f"tracker{'s' if len(added) > 1 else ''} added: {names}")
        return close
    if len(upload_ids) != 1:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, f"The {SLOT_NAME.get(slot, slot)} slot takes one file")
    upload_id = upload_ids[0]
    if slot in SLOTS:
        upload = _upload(db, upload_id, SLOTS[slot], slot)
        _check_month(close, upload, slot)
        previous = getattr(close, f"{slot}_upload_id")
        if previous == upload.id:
            return close
        setattr(close, f"{slot}_upload_id", upload.id)
        reason = f"{SLOT_NAME[slot]} {'replaced' if previous else 'added'}: {upload.file_name}"
    else:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, f"Unknown slot {slot!r}")
    audit.record(db, user, "revenue_close_file", "revenue_close", close.id, month=close.month, slot=slot,
                 upload=upload.id, file_name=upload.file_name)
    advance(db, user, close, reason)
    return close


def remove_tracker(db: Session, user: User, close: RevenueClose, upload_id: int) -> RevenueClose:
    _editable(close)
    if upload_id not in close.tracker_upload_ids:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "That tracker is not in this month")
    upload = db.get(Upload, upload_id)
    close.tracker_upload_ids = [i for i in close.tracker_upload_ids if i != upload_id]
    audit.record(db, user, "revenue_close_tracker_removed", "revenue_close", close.id, month=close.month,
                 upload=upload_id, file_name=upload.file_name)
    advance(db, user, close, f"tracker removed: {upload.file_name}")
    return close


def change_settings(db: Session, user: User, close: RevenueClose, tolerance_paise: int,
                    start_serial: int | None) -> RevenueClose:
    _editable(close)
    before = {"tolerance_paise": close.tolerance_paise, "start_serial": close.start_serial}
    close.tolerance_paise, close.start_serial = tolerance_paise, start_serial
    audit.record(db, user, "revenue_close_settings", "revenue_close", close.id, month=close.month, before=before,
                 after={"tolerance_paise": tolerance_paise, "start_serial": start_serial})
    advance(db, user, close, "settings changed")
    return close


# ---------- running the stages ----------

def start_serial(db: Session, close: RevenueClose) -> tuple[int | None, str]:
    """The final file's first Sl.No.: the close's own setting, else after the latest earlier month's final file."""
    if close.start_serial is not None:
        return close.start_serial, "set on this page"
    earlier = db.scalars(select(Stage3Run).where(Stage3Run.month < close.month)
                         .order_by(Stage3Run.month.desc(), (Stage3Run.state == "approved").desc(), Stage3Run.id.desc())
                         .limit(1)).first()
    if earlier is None:
        return None, "no earlier month's final file: enter the first Sl.No."
    return (stage3_svc.next_serial(db, close.month),
            f"after {month_label(earlier.month)}'s final file (run #{earlier.id})")


def _inputs(db: Session, close: RevenueClose, stage: int) -> tuple[dict | None, list[str]]:
    """What the stage would run on now, or the files / stage it still waits for."""
    if stage == 1:
        missing = [SLOT_NAME[s] for s in ("obr", "emsis") if getattr(close, f"{s}_upload_id") is None]
        return (None, missing) if missing else ({"obr": close.obr_upload_id, "emsis": close.emsis_upload_id,
                                                 "tolerance": close.tolerance_paise}, [])
    if stage == 2:
        missing = [SLOT_NAME[s] for s in ("sap", "ptoc") if getattr(close, f"{s}_upload_id") is None]
        if close.stage1_run_id is None or not _current(db, close, 1):
            missing.insert(0, "stage 1")
        return (None, missing) if missing else ({"stage1": close.stage1_run_id, "sap": close.sap_upload_id,
                                                 "ptoc": close.ptoc_upload_id, "tolerance": close.tolerance_paise}, [])
    missing = [] if close.tracker_upload_ids else [SLOT_NAME["trackers"]]
    if close.stage2_run_id is None or not _current(db, close, 2):
        missing.insert(0, "stage 2")
    serial, _ = start_serial(db, close)
    if serial is None:
        missing.append("the first Sl.No.")
    return (None, missing) if missing else ({"stage2": close.stage2_run_id, "trackers": list(close.tracker_upload_ids),
                                             "serial": serial, "tolerance": close.tolerance_paise}, [])


def _ran_on(run, stage: int) -> dict:
    if stage == 1:
        return {"obr": run.obr_upload_id, "emsis": run.emsis_upload_id, "tolerance": run.tolerance_paise}
    if stage == 2:
        return {"stage1": run.stage1_run_id, "sap": run.sap_upload_id, "ptoc": run.ptoc_upload_id,
                "tolerance": run.tolerance_paise}
    return {"stage2": run.stage2_run_id, "trackers": list(run.tracker_upload_ids), "serial": run.start_serial,
            "tolerance": run.tolerance_paise}


def _current(db: Session, close: RevenueClose, stage: int) -> bool:
    """The stage's run is built on the close's files, settings and earlier stage as they are now."""
    run_id = getattr(close, f"stage{stage}_run_id")
    if run_id is None:
        return False
    wanted, _ = _inputs(db, close, stage)
    return wanted is not None and _ran_on(db.get(RUN_MODELS[stage], run_id), stage) == wanted


def _create(db: Session, user: User, stage: int, inputs: dict):
    if stage == 1:
        return stage1_svc.create_run(db, user, inputs["obr"], inputs["emsis"], inputs["tolerance"], commit=False)
    if stage == 2:
        return stage2_svc.create_run(db, user, inputs["stage1"], inputs["sap"], inputs["ptoc"], inputs["tolerance"],
                                     commit=False)
    return stage3_svc.create_run(db, user, inputs["stage2"], inputs["trackers"], inputs["serial"], inputs["tolerance"],
                                 commit=False)


def _carried(comment: str, old_id: int) -> str:
    return f"{CARRIED.sub('', comment or '')} · carried from run #{old_id}".lstrip(" ·")


def carry_decisions(db: Session, stage: int, old_id: int, new_run) -> int:
    """Copy the old run's decisions to the new run, for every item the new run still has. Returns how many."""
    if stage == 1:
        keys = set(db.scalars(select(RunKey.key).where(RunKey.run_id == new_run.id)))
        old = [r for r in db.scalars(select(KeyReview).where(KeyReview.run_id == old_id)) if r.key in keys]
        rows = [{"run_id": new_run.id, "key": r.key, "decision": r.decision, "comment": _carried(r.comment, old_id),
                 "reviewed_by": r.reviewed_by, "reviewed_at": r.reviewed_at} for r in old]
        if rows:
            db.execute(insert(KeyReview), rows)
        return len(rows)
    if stage == 2:
        targets = {f"{p}:{c}" for p, c in db.execute(select(Stage2Item.param, Stage2Item.code)
                                                      .where(Stage2Item.run_id == new_run.id))}
        old = [r for r in db.scalars(select(Stage2Review).where(Stage2Review.run_id == old_id)) if r.target in targets]
        rows = [{"run_id": new_run.id, "target": r.target, "decision": r.decision,
                 "comment": _carried(r.comment, old_id), "reviewed_by": r.reviewed_by, "reviewed_at": r.reviewed_at}
                for r in old]
        if rows:
            db.execute(insert(Stage2Review), rows)
        return len(rows)
    targets = {stage3_svc.target(d, p) for d, p in db.execute(select(Stage3Item.document_no, Stage3Item.profit_center)
                                                               .where(Stage3Item.run_id == new_run.id))}
    old = [r for r in db.scalars(select(Stage3Review).where(Stage3Review.run_id == old_id)) if r.target in targets]
    rows = [{"run_id": new_run.id, "target": r.target, "decision": r.decision, "comment": _carried(r.comment, old_id),
             "reviewed_by": r.reviewed_by, "reviewed_at": r.reviewed_at} for r in old]
    if rows:
        db.execute(insert(Stage3Review), rows)
    decided = {p.proposal_id: p for p in db.scalars(select(Stage3Proposal).where(Stage3Proposal.run_id == old_id,
                                                                                Stage3Proposal.decision.is_not(None)))}
    proposals = 0
    for p in db.scalars(select(Stage3Proposal).where(Stage3Proposal.run_id == new_run.id)):
        if (was := decided.get(p.proposal_id)) is not None:
            p.decision, p.comment = was.decision, _carried(was.comment, old_id)
            p.decided_by, p.decided_at = was.decided_by, was.decided_at
            proposals += 1
    if proposals:
        db.flush()
        stage3_svc.refresh_final(db, new_run)
    return len(rows) + proposals


def advance(db: Session, user: User, close: RevenueClose, reason: str, force: int | None = None) -> RevenueClose:
    """Run, in order, every stage whose inputs are in and whose run is missing or out of date (or `force`, a stage
    to run again), all in one transaction while the close row is locked. A stage that cannot run is recorded on the
    close with its problems; the stages after it wait."""
    db.flush()
    close.last_error = None
    for stage in (1, 2, 3):
        inputs, _ = _inputs(db, close, stage)
        if inputs is None or (_current(db, close, stage) and force != stage):
            continue
        old_id = getattr(close, f"stage{stage}_run_id")
        try:
            run = _create(db, user, stage, inputs)
        except HTTPException as exc:
            detail = exc.detail if isinstance(exc.detail, dict) else {"message": str(exc.detail)}
            close.last_error = {"stage": stage, "message": detail.get("message", ""),
                                "problems": detail.get("problems", [])}
            break
        setattr(close, f"stage{stage}_run_id", run.id)
        carried = carry_decisions(db, stage, old_id, run) if old_id else 0
        audit.record(db, user, "revenue_close_stage_run", "revenue_close", close.id, month=close.month, stage=stage,
                     old_run=old_id, new_run=run.id, reason=reason, decisions_carried=carried)
    db.commit()
    return close


def run_again(db: Session, user: User, close: RevenueClose, stage: int) -> RevenueClose:
    _editable(close)
    if _inputs(db, close, stage)[0] is None:
        raise HTTPException(status.HTTP_409_CONFLICT, f"Stage {stage} is still waiting for its files")
    return advance(db, user, close, f"stage {stage} run again", force=stage)


# ---------- what the page shows ----------

def _names(db: Session, *ids) -> dict[int, str]:
    wanted = {i for i in ids if i}
    return {u.id: u.display_name for u in db.scalars(select(User).where(User.id.in_(wanted)))} if wanted else {}


def _pending(db: Session, stage: int, run) -> dict:
    """Decisions still to make in the run: {"count": n, "detail": text}."""
    from app.routes import revenue_stage2 as s2, revenue_stage3 as s3, runs as s1  # the stage pages' own counts

    if stage == 1:
        n = int(s1._pending_decisions(db, run.id))
        return {"count": n, "detail": f"{n} amount or duration difference{'s' if n != 1 else ''}"}
    if stage == 2:
        n = sum(s2._pending_by_param(db, run).values())
        return {"count": n, "detail": f"{n} item{'s' if n != 1 else ''}"}
    p = s3._pending(db, run.id)
    return {"count": p["items"] + p["proposals"],
            "detail": f"{p['items']} manual entry item{'s' if p['items'] != 1 else ''}, "
                      f"{p['proposals']} adjustment{'s' if p['proposals'] != 1 else ''}"}


def _facts(stage: int, run) -> list[dict]:
    """The stage's headline numbers, from the run's stored summary."""
    s = run.summary
    if stage == 1:
        statuses = s["statuses"]
        diff = sum(statuses.get(k, {}).get("keys", 0) for k in ("Amount difference", "Duration difference"))
        only = sum(statuses.get(k, {}).get("keys", 0) for k in ("Only in OBR", "Only in EMSIS"))
        emsis = s["sides"]["emsis"]["included"]
        return [{"label": "Final EMSIS", "value": emsis["net_paise"], "kind": "money"},
                {"label": "Keys matched", "value": statuses.get("Matched", {}).get("keys", 0)
                 + statuses.get("Rounding", {}).get("keys", 0), "kind": "count"},
                {"label": "Differences", "value": diff, "kind": "count"},
                {"label": "Only on one side", "value": only, "kind": "count"}]
    if stage == 2:
        t = s["totals"]
        return [{"label": "Final EMSIS", "value": t["emsis"]["net_paise"], "kind": "money"},
                {"label": "SAP revenue (period)", "value": t["sap_period"]["revenue_paise"], "kind": "money"},
                {"label": "EMSIS − SAP", "value": t["difference_paise"], "kind": "money"},
                {"label": "SAP manual entries", "value": t["sap_manual"]["revenue_paise"], "kind": "money"}]
    final = s["final"]
    return [{"label": "Final revenue", "value": final["total_paise"], "kind": "money"},
            {"label": "SAP revenue", "value": s["sap_total_paise"], "kind": "money"},
            {"label": "Final file rows", "value": sum(b["rows"] for b in final["blocks"].values()), "kind": "count"},
            {"label": "Stations not tied", "value": int(final.get("residuals") or 0), "kind": "count"}]


def _stage_view(db: Session, close: RevenueClose, stage: int) -> dict:
    inputs, waiting = _inputs(db, close, stage)
    run_id = getattr(close, f"stage{stage}_run_id")
    run = db.get(RUN_MODELS[stage], run_id) if run_id else None
    error = close.last_error if close.last_error and close.last_error["stage"] == stage else None
    if run is None:
        status_ = "failed" if error else "waiting"
    elif not _current(db, close, stage):
        status_ = "failed" if error else ("stale" if inputs is not None else "waiting")
    else:
        status_ = "built"
    view = {"stage": stage, "status": status_, "waiting_for": waiting, "error": error, "run": None}
    if run is not None:
        pending = _pending(db, stage, run)
        view["run"] = {"id": run.id, "state": run.state, "controls_ok": run.controls_ok,
                       "created_at": run.created_at.isoformat(), "pending": pending["count"],
                       "pending_detail": pending["detail"], "facts": _facts(stage, run)}
    return view


def _history(db: Session, close: RevenueClose) -> list[dict]:
    """Every stage run the month has made, newest first, with why."""
    entries = db.scalars(select(AuditLog).where(AuditLog.action == "revenue_close_stage_run",
                                                AuditLog.entity == "revenue_close", AuditLog.entity_id == str(close.id))
                         .order_by(AuditLog.id.desc())).all()
    names = _names(db, *(e.user_id for e in entries))
    return [{"stage": e.details["stage"], "old_run": e.details.get("old_run"), "new_run": e.details["new_run"],
             "reason": e.details.get("reason", ""), "carried": e.details.get("decisions_carried", 0),
             "by": names.get(e.user_id), "at": e.at.isoformat()} for e in entries]


def checks(db: Session, close: RevenueClose, stages: list[dict] | None = None) -> list[dict]:
    """What must hold before the month can be submitted (the API enforces each)."""
    stages = stages or [_stage_view(db, close, s) for s in (1, 2, 3)]
    out = [{"label": "All three stages are built on this month's files",
            "ok": all(s["status"] == "built" for s in stages)}]
    for s in stages:
        run = s["run"]
        out.append({"label": f"Stage {s['stage']}: control totals tie", "ok": bool(run and run["controls_ok"])})
        out.append({"label": f"Stage {s['stage']}: every difference decided"
                    + (f" ({run['pending_detail']} to go)" if run and run["pending"] else ""),
                    "ok": bool(run and run["pending"] == 0)})
    return out


def view(db: Session, close: RevenueClose, full: bool = True) -> dict:
    names = _names(db, close.created_by, close.submitted_by, close.approved_by)
    stages = [_stage_view(db, close, s) for s in (1, 2, 3)]
    out = {
        "id": close.id, "month": close.month, "state": close.state,
        "created_by": names.get(close.created_by), "created_at": close.created_at.isoformat(),
        "submitted_by": names.get(close.submitted_by),
        "submitted_at": close.submitted_at.isoformat() if close.submitted_at else None,
        "approved_by": names.get(close.approved_by),
        "approved_at": close.approved_at.isoformat() if close.approved_at else None,
        "stages": stages,
        "pending": sum((s["run"] or {}).get("pending", 0) for s in stages),
        "controls_ok": all(s["run"]["controls_ok"] for s in stages if s["run"]),
        "checks": checks(db, close, stages),
    }
    if full:
        serial, serial_source = start_serial(db, close)
        out["files"] = {slot: upload_view(db.get(Upload, getattr(close, f"{slot}_upload_id")))
                        if getattr(close, f"{slot}_upload_id") else None for slot in SLOTS}
        out["files"]["trackers"] = [upload_view(db.get(Upload, i)) for i in close.tracker_upload_ids]
        out["settings"] = {"tolerance_paise": close.tolerance_paise, "start_serial": close.start_serial,
                           "effective_start_serial": serial, "start_serial_source": serial_source}
        out["history"] = _history(db, close)
    return out


# ---------- one sign-off for the month ----------

def _runs(db: Session, close: RevenueClose) -> list:
    return [db.get(RUN_MODELS[s], getattr(close, f"stage{s}_run_id")) for s in (1, 2, 3)]


def submit(db: Session, user: User, close: RevenueClose, comment: str) -> RevenueClose:
    if close.state != "draft":
        raise HTTPException(status.HTTP_409_CONFLICT, f"The month is {close.state}, only a draft can be submitted")
    blocking = [c["label"] for c in checks(db, close) if not c["ok"]]
    if blocking:
        raise HTTPException(status.HTTP_409_CONFLICT, "Before submitting: " + "; ".join(blocking))
    now = datetime.now(timezone.utc)
    for stage, run in zip((1, 2, 3), _runs(db, close)):
        if run.state == "draft":  # a run approved on its own before the month page stays approved
            run.state, run.submitted_by, run.submitted_at = "submitted", user.id, now
    close.state, close.submitted_by, close.submitted_at = "submitted", user.id, now
    audit.record(db, user, "revenue_close_submitted", "revenue_close", close.id, month=close.month, comment=comment,
                 runs=[close.stage1_run_id, close.stage2_run_id, close.stage3_run_id])
    db.commit()
    return close


def approve(db: Session, user: User, close: RevenueClose, comment: str) -> RevenueClose:
    if close.state != "submitted":
        raise HTTPException(status.HTTP_409_CONFLICT, f"The month is {close.state}, only a submitted month can be approved")
    runs = _runs(db, close)
    makers = {close.created_by, close.submitted_by, *(r.created_by for r in runs)}
    if user.id in makers:
        raise HTTPException(status.HTTP_403_FORBIDDEN,
                            "The checker must be a different person from the maker (of the month and of each stage run)")
    now = datetime.now(timezone.utc)
    for run in runs:
        if run.state == "submitted":
            run.state, run.approved_by, run.approved_at = "approved", user.id, now
    close.state, close.approved_by, close.approved_at = "approved", user.id, now
    audit.record(db, user, "revenue_close_approved", "revenue_close", close.id, month=close.month, comment=comment,
                 runs=[r.id for r in runs])
    db.commit()
    return close


def send_back(db: Session, user: User, close: RevenueClose, comment: str) -> RevenueClose:
    if close.state != "submitted":
        raise HTTPException(status.HTTP_409_CONFLICT, "Only a submitted month can be sent back")
    if not comment.strip():
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Say why the month is sent back")
    for run in _runs(db, close):
        if run.state == "submitted":
            run.state, run.submitted_by, run.submitted_at = "draft", None, None
    close.state, close.submitted_by, close.submitted_at = "draft", None, None
    audit.record(db, user, "revenue_close_sent_back", "revenue_close", close.id, month=close.month,
                 comment=comment.strip())
    db.commit()
    return close
