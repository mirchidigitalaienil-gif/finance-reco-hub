"""Revenue reco stage 3 use cases: manual entry trackers vs SAP (on a stage 2 run) and the final revenue file."""

from dataclasses import dataclass, replace
from pathlib import Path

from fastapi import HTTPException, status
from sqlalchemy import insert, select
from sqlalchemy.orm import Session

from app import audit
from app.models import RuleSet, Run, Stage2Run, Stage3Item, Stage3Line, Stage3Proposal, Stage3Run, Upload, User
from app.services import revenue_stage2 as stage2_svc
from app.services.uploads import checked_path, problem_dicts
from recon_core.revenue.final_revenue import FinalRevenue, build_final_revenue
from recon_core.revenue.stage3 import Stage3Result, reconcile_stage3
from recon_core.sources.manual_tracker import load_tracker

SAP_LINE_DATA = ("excel_row", "doc_type", "document_no", "profit_center", "account", "header_text", "text", "order",
                 "user_name", "posting_date", "pair_level", "sign_reversed", "tracker_amount")
TRACKER_LINE_DATA = ("file_name", "excel_row", "document_no", "profit_center", "gl_code", "is_revenue", "entry_type",
                     "release_order", "agr_id", "internal_order", "client", "agency", "brand", "comm_type", "remark",
                     "b_basis", "missing", "pair_level", "duplicate", "aligned_paise")


@dataclass
class Built:
    stage3: Stage3Result
    final: FinalRevenue
    emsis_path: Path


def target(document_no: str, profit_center: str) -> str:
    return f"{document_no}|{profit_center}"


def get_tracker_uploads(db: Session, ids: list[int]) -> list[Upload]:
    uploads = []
    for upload_id in ids:
        upload = db.get(Upload, upload_id)
        if upload is None or upload.source != "manual_tracker":
            raise HTTPException(status.HTTP_404_NOT_FOUND, f"No manual entry tracker upload with id {upload_id}")
        uploads.append(upload)
    if not uploads:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "Upload at least one manual entry tracker")
    if len({u.sha256 for u in uploads}) != len(uploads):
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "The same tracker file is uploaded twice")
    return uploads


def _decisions(db: Session, run_id: int) -> dict[str, bool]:
    return {p.proposal_id: p.decision == "Accepted"
            for p in db.scalars(select(Stage3Proposal).where(Stage3Proposal.run_id == run_id))
            if p.decision is not None}


def build(db: Session, stage2_run: Stage2Run, uploads: list[Upload], masters_set: RuleSet, start_serial: int,
          tolerance_paise: int, decisions: dict[str, bool] | None = None) -> Built:
    stage2 = stage2_svc.recompute(db, stage2_run)
    trackers = [load_tracker(checked_path(u)) for u in uploads]
    for tracker, upload in zip(trackers, uploads):  # the names the files were uploaded with
        stored = tracker.file_name
        tracker.file_name = upload.file_name
        tracker.problems = [replace(p, message=p.message.replace(stored, upload.file_name)) for p in tracker.problems]
    stage3 = reconcile_stage3(stage2, trackers, tolerance_paise)
    emsis_path = checked_path(db.get(Upload, db.get(Run, stage2_run.stage1_run_id).emsis_upload_id))
    final = build_final_revenue(stage3, emsis_path, stage2_svc.masters_of(masters_set), start_serial, decisions,
                                tolerance_paise)
    return Built(stage3, final, emsis_path)


def final_summary(final: FinalRevenue) -> dict:
    return {
        "blocks": final.blocks(),
        "total_paise": final.total_paise(),
        "start_serial": final.start_serial,
        "end_serial": final.start_serial + len(final.rows) - 1,
        "controls": [{"name": c.name, "expected": c.expected, "actual": c.actual, "ok": c.ok} for c in final.controls],
        "problems": problem_dicts(final.problems),
        "tieout": final.tieout.to_dicts(),
        "residuals": final.tieout.filter(final.tieout["status"] != "Ties").height,
    }


def build_summary(built: Built, uploads: list[Upload]) -> dict:
    s3 = built.stage3
    totals = s3.totals()
    for f, upload in zip(totals["files"], uploads):
        f["upload_id"] = upload.id
    return {
        "totals": totals,
        "statuses": s3.status_summary(),
        "controls": [{"name": c.name, "expected": c.expected, "actual": c.actual, "ok": c.ok} for c in s3.controls],
        "problems": problem_dicts(s3.problems),
        "sap_total_paise": int(s3.stage2.sap_lines["sap_paise"].sum()),  # SAP revenue of the period, all types
        "final": final_summary(built.final),
    }


def _store(db: Session, run: Stage3Run, built: Built) -> None:
    s3 = built.stage3
    items = []
    for r in s3.items.iter_rows(named=True):
        items.append({
            "run_id": run.id, "document_no": r["document_no"], "profit_center": r["profit_center"], "status": r["status"],
            "sap_lines": r["sap_lines"], "sap_paise": r["sap_paise"], "tracker_lines": r["tracker_lines"],
            "tracker_paise": r["tracker_paise"], "gap_paise": r["gap_paise"], "needs_decision": r["needs_decision"],
            "duplicate": r["duplicate"],
            "data": {"files": r["files"], "tracker_pcs": r["tracker_pcs"], "tracker_docs": r["tracker_docs"],
                     "doc_type": r["doc_type"], "header_text": r["header_text"], "text": r["text"],
                     "tracker_aligned_paise": r["tracker_aligned_paise"]},
        })
    db.execute(insert(Stage3Item), items)
    lines = []
    for r in s3.sap_lines.iter_rows(named=True):
        lines.append({"run_id": run.id, "line_id": r["line_id"], "side": "sap", "item_document_no": r["document_no"],
                      "item_profit_center": r["profit_center"], "paired_with": r["tracker_line"],
                      "amount_paise": r["amount_paise"], "data": {k: r.get(k) for k in SAP_LINE_DATA}})
    for r in s3.tracker_lines.filter(s3.tracker_lines["is_revenue"]).iter_rows(named=True):
        lines.append({"run_id": run.id, "line_id": r["line_id"], "side": "tracker",
                      "item_document_no": r.get("item_doc") or r["document_no"],
                      "item_profit_center": r.get("item_pc") or r["profit_center"], "paired_with": r.get("sap_line"),
                      "amount_paise": r["amount_paise"], "data": {k: r.get(k) for k in TRACKER_LINE_DATA}})
    db.execute(insert(Stage3Line), lines)
    _store_proposals(db, run, built.final)


def _store_proposals(db: Session, run: Stage3Run, final: FinalRevenue) -> None:
    rows = [{"run_id": run.id, "proposal_id": p.id, "kind": p.kind, "station": p.station, "order_key": p.order_key,
             "document_no": p.document_no, "profit_center": p.profit_center, "amount_paise": p.amount_paise,
             "reason": p.reason, "rows": list(p.rows), "comment": ""} for p in final.proposals]
    if rows:
        db.execute(insert(Stage3Proposal), rows)


def create_run(db: Session, user: User, stage2_run_id: int, tracker_upload_ids: list[int], start_serial: int,
               tolerance_paise: int, commit: bool = True) -> Stage3Run:
    stage2_run = db.get(Stage2Run, stage2_run_id)
    if stage2_run is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, f"No stage 2 run with id {stage2_run_id}")
    if start_serial < 1:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "The starting Sl.No. must be 1 or more")
    uploads = get_tracker_uploads(db, tracker_upload_ids)
    errors = [p for u in uploads for p in u.problems if p["level"] == "error"]
    if errors:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, {"message": "A tracker has errors", "problems": errors})
    masters_set = stage2_svc.active_masters(db)
    built = build(db, stage2_run, uploads, masters_set, start_serial, tolerance_paise)
    run = Stage3Run(month=stage2_run.month, period=stage2_run.period, stage2_run_id=stage2_run.id,
                    tracker_upload_ids=[u.id for u in uploads], start_serial=start_serial, masters_id=masters_set.id,
                    tolerance_paise=tolerance_paise, summary=build_summary(built, uploads),
                    controls_ok=built.stage3.controls_ok and built.final.controls_ok, state="draft", created_by=user.id)
    db.add(run)
    db.flush()
    _store(db, run, built)
    audit.record(db, user, "stage3_run_created", "stage3_run", run.id, month=run.month, stage2_run=stage2_run.id,
                 trackers=run.tracker_upload_ids, start_serial=start_serial, masters_version=masters_set.version,
                 tolerance_paise=tolerance_paise, controls_ok=run.controls_ok,
                 final_total_paise=built.final.total_paise())
    if commit:  # a revenue close commits once, after every stage it runs
        db.commit()
    return run


def recompute(db: Session, run: Stage3Run) -> Built:
    """Rebuild everything from the stored files, the stage 2 run, the masters version and the recorded decisions."""
    uploads = [db.get(Upload, i) for i in run.tracker_upload_ids]
    built = build(db, db.get(Stage2Run, run.stage2_run_id), uploads, db.get(RuleSet, run.masters_id),
                  run.start_serial, run.tolerance_paise, _decisions(db, run.id))
    if built.stage3.items.height != sum(s["items"] for s in run.summary["statuses"].values()):
        raise HTTPException(status.HTTP_409_CONFLICT, "Re-run does not match the stored stage 3 run")
    return built


def refresh_final(db: Session, run: Stage3Run) -> Built:
    """After a proposal decision: rebuild the final file's figures with the decisions so far."""
    built = recompute(db, run)
    summary = dict(run.summary)
    summary["final"] = final_summary(built.final)
    run.summary = summary
    run.controls_ok = built.stage3.controls_ok and built.final.controls_ok
    return built


def next_serial(db: Session, month: str) -> int | None:
    """The Sl.No. after the latest earlier month's final file (approved first, else the latest run)."""
    earlier = db.scalars(select(Stage3Run).where(Stage3Run.month < month)
                         .order_by(Stage3Run.month.desc(), (Stage3Run.state == "approved").desc(), Stage3Run.id.desc())
                         .limit(1)).first()
    if earlier is None:
        return None
    return int(earlier.summary["final"]["end_serial"]) + 1

