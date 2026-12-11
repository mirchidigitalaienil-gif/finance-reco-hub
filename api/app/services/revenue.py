"""Revenue reco stage 1 use cases: run the engine, persist and reload results."""

from fastapi import HTTPException, status
from sqlalchemy import insert, select
from sqlalchemy.orm import Session

from app import audit
from app.models import Run, RunKey, RunRow, RuleSet, Upload, User
from app.services.uploads import checked_path, problem_dicts
from recon_core.revenue.stage1 import SIDES, Logic, RunBlocked, Stage1Result, reconcile
from recon_core.rules import DEFAULT_REVENUE_RULES, Rule
from recon_core.sources.base import load_source
from recon_core.sources.revenue import SOURCES

MODULE = "revenue_stage1"
ROW_FIELDS = (
    "excel_row", "key", "ro", "agr", "net_paise", "duration_x100", "deal_group", "deal_type",
    "gl_account", "gl_desc", "channel_id", "channel_name", "agency", "advertiser", "currency",
    "invoice_type", "excluded_rule", "missing_id", "net_file_paise", "bp_filled", "duration_not_counted",
)
KEY_FIELDS = (
    "key", "ro", "agr", "obr_rows", "obr_paise", "obr_duration_x100", "emsis_rows", "emsis_paise",
    "emsis_duration_x100", "gap_paise", "gap_duration_x100", "status", "zero_value",
)


# ---------- rules ----------

def rules_to_json(rules) -> list[dict]:
    return [{"name": r.name, "field": r.field, "operator": r.operator, "values": list(r.values),
             "enabled": r.enabled} for r in rules]


def rules_from_json(items: list[dict]) -> tuple[Rule, ...]:
    return tuple(Rule(i["name"], i["field"], i["operator"], tuple(i["values"]), i.get("enabled", True))
                 for i in items)


def active_rule_set(db: Session) -> RuleSet:
    rule_set = db.scalars(
        select(RuleSet).where(RuleSet.module == MODULE).order_by(RuleSet.version.desc()).limit(1)
    ).first()
    if rule_set is None:
        rule_set = RuleSet(module=MODULE, version=1, rules=rules_to_json(DEFAULT_REVENUE_RULES),
                           note="Default rules matching Finance's June working file")
        db.add(rule_set)
        db.commit()
    return rule_set


# The defaults before Finance's June tabs were matched exactly (rule set version 1 on existing installs).
_FIRST_DEFAULTS = [
    {"name": "Gaana", "field": "deal_group", "operator": "equals", "values": ["Gaana"], "enabled": True},
    {"name": "Brand licensing", "field": "deal_group", "operator": "equals", "values": ["BRAND LICENSING"], "enabled": True},
    {"name": "Deferred revenue", "field": "gl_account", "operator": "equals", "values": ["24000601"], "enabled": True},
    {"name": "International stations", "field": "channel_id", "operator": "equals", "values": ["5087", "5088", "5090"],
     "enabled": True},
]


# The second defaults: Finance's tabs, with international stations still found by playing channel.
_SECOND_DEFAULTS = [
    _FIRST_DEFAULTS[0],
    {"name": "In-House", "field": "comm_type", "operator": "equals", "values": ["In-House"], "enabled": True},
    _FIRST_DEFAULTS[1], _FIRST_DEFAULTS[2],
    {"name": "Doha & Bahrain", "field": "channel_id", "operator": "equals", "values": ["5087", "5088"], "enabled": True},
    {"name": "New Jersey", "field": "channel_id", "operator": "equals", "values": ["5090"], "enabled": True},
]


def upgrade_default_rules(db: Session) -> RuleSet | None:
    """Installs still on an earlier default rule set get the current defaults as a new, audited version.
    A rule set an admin has edited is left alone."""
    current = active_rule_set(db)
    if current.rules == _FIRST_DEFAULTS:
        note = ("Match Finance's June tabs: In-House rows set aside; international stations (by sourcing station) "
                "split into Doha & Bahrain (BHD_QAR) and New Jersey (NJ)")
    elif current.rules == _SECOND_DEFAULTS:
        note = "International stations found by sourcing station name instead of playing channel"
    else:
        return None
    return save_rule_set(db, None, rules_to_json(DEFAULT_REVENUE_RULES), note)


def save_rule_set(db: Session, user: User | None, items: list[dict], note: str) -> RuleSet:
    rules = rules_from_json(items)  # validates operators and values
    current = active_rule_set(db)
    rule_set = RuleSet(module=MODULE, version=current.version + 1, rules=rules_to_json(rules),
                       note=note, created_by=user.id if user else None)
    db.add(rule_set)
    db.flush()
    audit.record(db, user, "rules_changed", "rule_set", rule_set.id, version=rule_set.version,
                 before=current.rules, after=rule_set.rules, note=note)
    db.commit()
    return rule_set


# ---------- runs ----------

def _load(upload: Upload):
    return load_source(checked_path(upload), SOURCES[upload.source])


def _get_upload(db: Session, upload_id: int, source: str) -> Upload:
    upload = db.get(Upload, upload_id)
    if upload is None or upload.source != source:
        raise HTTPException(status.HTTP_404_NOT_FOUND, f"No {source.upper()} upload with id {upload_id}")
    return upload


def build_summary(result: Stage1Result) -> dict:
    return {
        "sides": {side: result.side_totals(side) for side in SIDES},
        "statuses": result.status_summary(),
        "controls": [{"name": c.name, "expected": c.expected, "actual": c.actual, "ok": c.ok}
                     for c in result.controls],
        "problems": problem_dicts(result.problems),
        "files": {
            "obr": {"file_name": result.obr.file_name, "sha256": result.obr.sha256},
            "emsis": {"file_name": result.emsis.file_name, "sha256": result.emsis.sha256},
        },
        "rules": rules_to_json(result.rules),
        "logic": result.logic.to_json(),
    }


def create_run(db: Session, user: User, obr_upload_id: int, emsis_upload_id: int, tolerance_paise: int,
               commit: bool = True) -> Run:
    obr_upload = _get_upload(db, obr_upload_id, "obr")
    emsis_upload = _get_upload(db, emsis_upload_id, "emsis")
    rule_set = active_rule_set(db)
    try:
        result = reconcile(_load(obr_upload), _load(emsis_upload), rules_from_json(rule_set.rules), tolerance_paise,
                           Logic())
    except RunBlocked as exc:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT,
                            {"message": "The files have errors", "problems": problem_dicts(exc.problems)}) from exc

    run = Run(module=MODULE, month=result.month, obr_upload_id=obr_upload.id, emsis_upload_id=emsis_upload.id,
              rule_set_id=rule_set.id, tolerance_paise=tolerance_paise, summary=build_summary(result),
              controls_ok=result.controls_ok, state="draft", created_by=user.id)
    db.add(run)
    db.flush()

    db.execute(insert(RunKey), [{"run_id": run.id, **r} for r in result.keys.select(KEY_FIELDS).iter_rows(named=True)])
    for side in SIDES:
        rows = result.rows[side].select(ROW_FIELDS).iter_rows(named=True)
        db.execute(insert(RunRow), [{"run_id": run.id, "source": side, **r} for r in rows])

    audit.record(db, user, "run_created", "run", run.id, month=run.month, obr_upload=obr_upload.id,
                 emsis_upload=emsis_upload.id, rule_set_version=rule_set.version,
                 tolerance_paise=tolerance_paise, controls_ok=run.controls_ok)
    if commit:  # a revenue close commits once, after every stage it runs
        db.commit()
    return run


def recompute(db: Session, run: Run) -> Stage1Result:
    """Rebuild the full result from the stored files and the run's rule snapshot (deterministic).
    Runs made before Finance's value rules carry no "logic" and are rebuilt the way they were made."""
    result = reconcile(_load(db.get(Upload, run.obr_upload_id)), _load(db.get(Upload, run.emsis_upload_id)),
                       rules_from_json(run.summary["rules"]), run.tolerance_paise,
                       Logic.from_json(run.summary.get("logic")))
    if result.keys.height != sum(s["keys"] for s in run.summary["statuses"].values()):
        raise HTTPException(status.HTTP_409_CONFLICT, "Re-run does not match the stored run")
    return result
