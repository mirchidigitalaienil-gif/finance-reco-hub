"""Revenue reco stage 2 use cases: Final EMSIS (a stage 1 run) vs the SAP revenue dump."""

from fastapi import HTTPException, status
from sqlalchemy import insert, select
from sqlalchemy.orm import Session

from app import audit
from app.models import RuleSet, Run, Stage2Item, Stage2Line, Stage2Run, Upload, User
from app.services import revenue
from app.services.uploads import checked_path, problem_dicts
from recon_core.revenue.ptoc import Ptoc, load_ptoc
from recon_core.revenue.stage2 import (
    IoMap,
    Masters,
    Stage2Logic,
    Stage2Result,
    masters_from_working_file,
    reconcile_stage2,
)
from recon_core.revenue.mis import mis_masters_from_final_file
from recon_core.sources.base import Problem, load_source
from recon_core.sources.revenue import SAP_REV

MASTERS_MODULE = "revenue_stage2_masters"
ITEM_FIELDS = ("param", "code", "name", "emsis_rows", "emsis_paise", "sap_rows", "sap_paise", "gap_paise", "status",
               "unmapped", "needs_decision")
EMSIS_DATA = ("excel_row", "key", "ro", "agr", "net_paise", "profit_center", "internal_order", "io_flag", "deal_group",
              "deal_type", "gl_account", "channel_name", "agency", "advertiser", "bill_no", "order_key")
SAP_DATA = ("excel_row", "period", "doc_type", "document_no", "header_text", "text", "order", "aa", "io",
            "io_not_in_master", "io_flag", "profit_center", "account", "description", "user_name", "posting_date", "amount_paise",
            "sap_paise", "order_key", "order_key_from")


# ---------- masters ----------

def active_masters(db: Session) -> RuleSet:
    current = db.scalars(select(RuleSet).where(RuleSet.module == MASTERS_MODULE)
                         .order_by(RuleSet.version.desc()).limit(1)).first()
    if current is None:
        current = RuleSet(module=MASTERS_MODULE, version=1, rules=[Masters().to_json()],
                          note="Defaults: Finance's verticals and child IO types. Import stations from the working file.")
        db.add(current)
        db.commit()
    return current


def masters_of(rule_set: RuleSet) -> Masters:
    return Masters.from_json(rule_set.rules[0])


def counts(data: dict) -> dict:
    return {k: len(v) for k, v in data.items() if isinstance(v, dict)}


def save_masters(db: Session, user: User | None, data: dict, note: str, action: str = "stage2_masters_changed",
                 **details) -> RuleSet:
    try:
        masters = Masters.from_json(data)
    except (ValueError, AttributeError, TypeError) as exc:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, f"Invalid masters: {exc}") from exc
    current = active_masters(db)
    new = RuleSet(module=MASTERS_MODULE, version=current.version + 1, rules=[masters.to_json()], note=note,
                  created_by=user.id if user else None)
    db.add(new)
    db.flush()
    audit.record(db, user, action, "rule_set", new.id, version=new.version, note=note,
                 before_counts=counts(current.rules[0]), after_counts=counts(new.rules[0]),
                 before=current.rules[0], after=new.rules[0], **details)
    db.commit()
    return new


def import_masters(db: Session, user: User, upload_id: int, note: str) -> tuple[RuleSet, dict]:
    """Refresh stations and verticals from Finance's working file (its Rev Dump_Final sheet). Parent IOs come from
    the PTOC report uploaded with each run."""
    upload = db.get(Upload, upload_id)
    if upload is None or upload.source != "stage2_working":
        raise HTTPException(status.HTTP_404_NOT_FOUND, f"No working-file upload with id {upload_id}")
    masters, report = masters_from_working_file(checked_path(upload), base=masters_of(active_masters(db)))
    if not report["frequencies"]:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "No stations found in the file's Rev Dump_Final sheet")
    rule_set = save_masters(db, user, masters.to_json(), note or f"Imported from {upload.file_name}",
                            action="stage2_masters_imported", upload=upload.id, file_name=upload.file_name,
                            sha256=upload.sha256, report=report)
    return rule_set, report


def import_final_file(db: Session, user: User, upload_id: int, note: str) -> tuple[RuleSet, dict]:
    """Refresh the final file's MIS lookups (station attributes, Sales Team -> B-Basis, Final Category) from a
    previous final revenue file (Finance's Book7)."""
    upload = db.get(Upload, upload_id)
    if upload is None or upload.source != "final_revenue":
        raise HTTPException(status.HTTP_404_NOT_FOUND, f"No final revenue file upload with id {upload_id}")
    masters, report = mis_masters_from_final_file(checked_path(upload), base=masters_of(active_masters(db)))
    if not report["stations"]:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "No stations found in the final file")
    rule_set = save_masters(db, user, masters.to_json(), note or f"MIS lookups from {upload.file_name}",
                            action="stage2_masters_imported", upload=upload.id, file_name=upload.file_name,
                            sha256=upload.sha256, report=report)
    return rule_set, report


# ---------- runs ----------

def build_summary(result: Stage2Result, stage1_run: Run, masters_set: RuleSet, problems: list[Problem],
                  emsis_upload: Upload, sap_upload: Upload, ptoc_upload: Upload | None, ptoc: Ptoc | None) -> dict:
    manual = result.manual.drop("excel_rows").to_dicts() if result.manual.height else []
    return {
        "totals": result.totals(),
        "statuses": result.status_summary(),
        "controls": [{"name": c.name, "expected": c.expected, "actual": c.actual, "ok": c.ok} for c in result.controls],
        "problems": problem_dicts(problems),
        "other_periods": result.other_periods,
        "manual_entries": manual,
        "files": {  # the names the files were uploaded with (the store adds a hash prefix)
            "emsis": {"file_name": emsis_upload.file_name, "sha256": result.stage1.emsis.sha256},
            "sap": {"file_name": sap_upload.file_name, "sha256": result.sap.sha256},
            **({"ptoc": {"file_name": ptoc_upload.file_name, "sha256": ptoc.sha256, **ptoc.summary()}}
               if ptoc_upload and ptoc else {}),
        },
        "logic": result.logic.to_json(),
        "stage1": {"run_id": stage1_run.id, "state": stage1_run.state},
        "masters": {"id": masters_set.id, "version": masters_set.version, "counts": counts(masters_set.rules[0]),
                    "manual_types": list(result.masters.manual_types),
                    "manual_rule_text": result.logic.manual_text(result.masters),
                    "child_io_suffixes": list(result.masters.child_io_suffixes),
                    "child_io_types": list(result.masters.child_io_types)},
        "item_counts": {p: f.height for p, f in result.items.items()},
    }


def _lines(run_id: int, result: Stage2Result) -> list[dict]:
    out = []
    for r in result.emsis_rows.select([c for c in EMSIS_DATA if c in result.emsis_rows.columns] +
                                      ["location", "frequency", "vertical", "io"]).iter_rows(named=True):
        out.append({"run_id": run_id, "line_id": f"E{r['excel_row']}", "side": "emsis", "manual": False,
                    "location": r["location"], "frequency": r["frequency"], "vertical": r["vertical"],
                    "io": r["io"], "order_key": r["order_key"], "amount_paise": r["net_paise"],
                    "data": {k: r.get(k) for k in EMSIS_DATA}})
    for r in result.sap_lines.select(list(SAP_DATA) + ["manual", "location", "frequency", "vertical"]).iter_rows(named=True):
        out.append({"run_id": run_id, "line_id": f"S{r['excel_row']}", "side": "sap", "manual": r["manual"],
                    "location": r["location"], "frequency": r["frequency"], "vertical": r["vertical"],
                    "io": r["io"], "order_key": r["order_key"], "amount_paise": r["sap_paise"],
                    "data": {k: r.get(k) for k in SAP_DATA}})
    return out


def get_sap_upload(db: Session, upload_id: int) -> Upload:
    upload = db.get(Upload, upload_id)
    if upload is None or upload.source != "sap_revenue":
        raise HTTPException(status.HTTP_404_NOT_FOUND, f"No SAP revenue dump upload with id {upload_id}")
    return upload


def get_ptoc_upload(db: Session, upload_id: int) -> Upload:
    upload = db.get(Upload, upload_id)
    if upload is None or upload.source != "ptoc":
        raise HTTPException(status.HTTP_404_NOT_FOUND, f"No PTOC upload with id {upload_id}")
    return upload


def run_logic(run: Stage2Run) -> Stage2Logic:
    return Stage2Logic.from_json(run.summary.get("logic"))


def run_ptoc(db: Session, run: Stage2Run) -> Ptoc | None:
    return load_ptoc(checked_path(db.get(Upload, run.ptoc_upload_id))) if run.ptoc_upload_id else None


def run_io_map(db: Session, run: Stage2Run) -> IoMap:
    """How this run turns orders into Parent IOs (for downloads that need no full recompute)."""
    return IoMap.for_run(masters_of(db.get(RuleSet, run.masters_id)), run_logic(run), run_ptoc(db, run))


def create_run(db: Session, user: User, stage1_run_id: int, sap_upload_id: int, ptoc_upload_id: int | None,
               tolerance_paise: int, commit: bool = True) -> Stage2Run:
    stage1_run = db.get(Run, stage1_run_id)
    if stage1_run is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, f"No stage 1 run with id {stage1_run_id}")
    sap_upload = get_sap_upload(db, sap_upload_id)
    if ptoc_upload_id is None:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT,
                            "Upload this month's PTOC report: it gives the Parent IO of each child IO")
    ptoc_upload = get_ptoc_upload(db, ptoc_upload_id)
    ptoc = load_ptoc(checked_path(ptoc_upload))
    masters_set = active_masters(db)
    stage1 = revenue.recompute(db, stage1_run)
    result = reconcile_stage2(stage1, load_source(checked_path(sap_upload), SAP_REV), masters_of(masters_set),
                              tolerance_paise, ptoc=ptoc, logic=Stage2Logic())
    problems = list(result.problems)
    if any(p.level == "error" for p in problems):
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT,
                            {"message": "Stage 2 cannot run on these files", "problems": problem_dicts(problems)})

    run = Stage2Run(month=result.month, period=result.period, stage1_run_id=stage1_run.id, sap_upload_id=sap_upload.id,
                    ptoc_upload_id=ptoc_upload.id, masters_id=masters_set.id, tolerance_paise=tolerance_paise,
                    summary=build_summary(result, stage1_run, masters_set, problems,
                                          db.get(Upload, stage1_run.emsis_upload_id), sap_upload, ptoc_upload, ptoc),
                    controls_ok=result.controls_ok, state="draft", created_by=user.id)
    db.add(run)
    db.flush()
    items = [{"run_id": run.id, **r} for frame in result.items.values() for r in frame.select(ITEM_FIELDS).iter_rows(named=True)]
    db.execute(insert(Stage2Item), items)
    db.execute(insert(Stage2Line), _lines(run.id, result))
    audit.record(db, user, "stage2_run_created", "stage2_run", run.id, month=run.month, period=run.period,
                 stage1_run=stage1_run.id, sap_upload=sap_upload.id, ptoc_upload=ptoc_upload.id,
                 masters_version=masters_set.version,
                 tolerance_paise=tolerance_paise, controls_ok=run.controls_ok)
    if commit:  # a revenue close commits once, after every stage it runs
        db.commit()
    return run


def recompute(db: Session, run: Stage2Run) -> Stage2Result:
    """Rebuild the full result from the stored files, the stage 1 run, the masters version and the logic used
    (runs made before PTOC rebuild with Location and the masters' Parent IO list)."""
    stage1 = revenue.recompute(db, db.get(Run, run.stage1_run_id))
    masters_set = db.get(RuleSet, run.masters_id)
    result = reconcile_stage2(stage1, load_source(checked_path(db.get(Upload, run.sap_upload_id)), SAP_REV),
                              masters_of(masters_set), run.tolerance_paise, ptoc=run_ptoc(db, run),
                              logic=run_logic(run))
    if {p: f.height for p, f in result.items.items()} != run.summary["item_counts"]:
        raise HTTPException(status.HTTP_409_CONFLICT, "Re-run does not match the stored stage 2 run")
    return result

