"""Bank reconciliation use cases: run the engine, persist lines and matches, the open items register,
manual changes, decisions, deleting and re-running months.

Each month's run keeps its own SAP and bank lines. Lines still open at the month's end go into the
register (`BankOpenItem`); the next month's run tries to match them, and the ones it clears are stored
with that run's matches. An earlier item is part of month M's BRS ("brought forward") while
origin_month < M and it is not cleared by M, so approved months never change.
"""

from datetime import datetime, timezone

from fastapi import HTTPException, status
from sqlalchemy import delete, func, insert, or_, select, update
from sqlalchemy.orm import Session

from app import audit
from app.models import (DECISIONS, AuditLog, BankLine, BankMatch, BankOpenItem, BankReview, BankRun, RuleSet,
                        StatementLayout, Upload, User)
from app.services import layouts
from app.services.uploads import STATEMENT_SOURCES, checked_path, problem_dicts
from recon_core.bank.brs import age_bucket, month_end, summarize
from recon_core.bank.engine import MANUAL, SET_ASIDE, apply_matches, classify_bank, classify_gl, reconcile_bank
from recon_core.bank.loaders import load_gl, load_statement
from recon_core.bank.settings import BankSettings
from recon_core.normalize import rupees
from recon_core.sources.base import Problem

MODULE = "bank"
MATCH_FIELDS = ("match_id", "level", "category", "proposed_entry")


# ---------- settings (versioned like the revenue rules) ----------

def active_settings(db: Session) -> RuleSet:
    current = db.scalars(select(RuleSet).where(RuleSet.module == MODULE).order_by(RuleSet.version.desc()).limit(1)).first()
    if current is None:
        current = RuleSet(module=MODULE, version=1, rules=[BankSettings().to_json()],
                          note="Defaults tuned on the HDFC 2340 (payment account) files")
        db.add(current)
        db.commit()
    return current


def save_settings(db: Session, user: User, data: dict, note: str) -> RuleSet:
    settings = BankSettings.from_json(data)  # validates shape
    current = active_settings(db)
    new = RuleSet(module=MODULE, version=current.version + 1, rules=[settings.to_json()], note=note, created_by=user.id)
    db.add(new)
    db.flush()
    audit.record(db, user, "bank_settings_changed", "rule_set", new.id, version=new.version,
                 before=current.rules[0], after=new.rules[0], note=note)
    db.commit()
    return new


# ---------- runs ----------

def _upload(db: Session, upload_id: int, sources: tuple[str, ...]) -> Upload:
    upload = db.get(Upload, upload_id)
    if upload is None or upload.source not in sources:
        raise HTTPException(status.HTTP_404_NOT_FOUND, f"No {'/'.join(sources)} upload with id {upload_id}")
    return upload


def _search_text(line: dict) -> str:
    parts = [line.get("doc_no"), *(line.get("refs") or []), line.get("reference"), line.get("description"),
             line.get("text"), line.get("party"), line.get("assignment"), line.get("check_no")]
    return " ".join(str(p) for p in parts if p).upper()


def _line_row(run_id: int, line: dict) -> dict:
    return {"run_id": run_id, "line_id": line["id"], "side": line["side"], "date": line["date"],
            "amount": line["amount"], "match_no": line.get("match_id"), "level": line.get("level"),
            "category": line.get("category", ""), "search": _search_text(line), "data": line}


def _match_row(run_id: int, m: dict, user_id: int | None = None) -> dict:
    return {"run_id": run_id, "match_no": m["id"], "level": m["level"], "reason": m["reason"], "flags": m["flags"],
            "gl_ids": m["gl"], "bank_ids": m["bank"], "gl_amount": m["gl_amount"], "bank_amount": m["bank_amount"],
            "diff": m["diff"], "created_by": user_id}


def _previous_month(month: str) -> str:
    year, mon = int(month[:4]), int(month[5:7])
    return f"{year - 1}-12" if mon == 1 else f"{year}-{mon - 1:02d}"


def account_runs(db: Session, account: str) -> list[BankRun]:
    """The account's runs in month order (the order the register is built in)."""
    return list(db.scalars(select(BankRun).where(BankRun.account == account).order_by(BankRun.month, BankRun.id)))


def _carry_warnings(previous: BankRun | None, month: str, carried: int) -> list[Problem]:
    if previous is None:
        return [Problem("warning", "No earlier run for this account: nothing was brought forward. Cheques issued "
                                   "before this month and presented now show as not in SAP")]
    if previous.month != _previous_month(month):
        return [Problem("warning", f"No run for {_previous_month(month)}: {carried} open items were brought forward "
                                   f"from the register (last run {previous.month}, run #{previous.id}). Run the "
                                   "missing month for a full chain")]
    return []


# ---------- the open items register ----------

def fingerprint(side: str, file_sha256: str, excel_row) -> str:
    """Identifies a line across re-runs of the same file, so its decision survives."""
    return f"{side}:{file_sha256[:16]}:{excel_row}"


def _open_now(db: Session, account: str, month: str) -> list[BankOpenItem]:
    """Items from months before `month` that no run has cleared: the ones a new run tries to match."""
    return list(db.scalars(select(BankOpenItem).where(
        BankOpenItem.account == account, BankOpenItem.origin_month < month, BankOpenItem.cleared_month.is_(None))
        .order_by(BankOpenItem.origin_month, BankOpenItem.id)))


def brought_forward_items(db: Session, run: BankRun) -> list[BankOpenItem]:
    """Earlier months' items still open at the end of the run's month (part of its BRS)."""
    return list(db.scalars(select(BankOpenItem).where(
        BankOpenItem.account == run.account, BankOpenItem.origin_month < run.month,
        or_(BankOpenItem.cleared_month.is_(None), BankOpenItem.cleared_month > run.month))
        .order_by(BankOpenItem.side, BankOpenItem.date, BankOpenItem.id)))


def item_category(item: BankOpenItem, settings: BankSettings, as_of: str) -> str:
    """Why the item is open, as at `as_of` (a cheque turns stale after its validity)."""
    line = dict(item.data, prior=True)
    return (classify_gl(line, settings, as_of) if item.side == "sap" else classify_bank(line, settings))[0]


def _carried(item: BankOpenItem) -> dict:
    data = {k: v for k, v in item.data.items() if k not in MATCH_FIELDS + ("id", "prior")}
    return data | {"register_id": item.id,
                   "carried_from": data.get("carried_from") or f"{item.origin_month} run {item.origin_run_id}"}


def _sync_register(db: Session, run: BankRun) -> None:
    """Bring the register in line with the run: own open lines are (re)opened items, own lines matched
    clear their item, carried lines matched clear theirs, carried lines no longer in a match leave the
    run and reopen."""
    matches = list(db.scalars(select(BankMatch).where(BankMatch.run_id == run.id)))
    matched = {lid: m for m in matches for lid in m.gl_ids + m.bank_ids}
    items = {i.fingerprint: i for i in db.scalars(select(BankOpenItem).where(BankOpenItem.account == run.account))}
    for row in db.scalars(select(BankLine).where(BankLine.run_id == run.id)).all():
        line, m = row.data, matched.get(row.line_id)
        how = {"level": m.level, "reason": m.reason, "match_no": m.match_no} if m else None
        if line.get("register_id"):
            item = db.get(BankOpenItem, line["register_id"])
            if m:
                item.cleared_month, item.cleared_run_id, item.cleared_how = run.month, run.id, how
            else:
                item.cleared_month = item.cleared_run_id = item.cleared_how = None
                db.delete(row)
            continue
        if not line.get("fp"):  # a run made before the register: nothing to keep in line
            continue
        item = items.get(line["fp"])
        if m is None:
            if item is None:
                item = BankOpenItem(account=run.account, side=row.side, fingerprint=line["fp"], comment="")
                db.add(item)
                items[line["fp"]] = item
            item.origin_month, item.origin_run_id, item.line_id = run.month, run.id, row.line_id
            item.date, item.amount, item.category = row.date, row.amount, row.category
            item.data = {k: v for k, v in line.items() if k not in MATCH_FIELDS}
            if line.get("set_aside"):  # out of the reco from its own month on
                item.cleared_month, item.cleared_run_id = run.month, run.id
                item.cleared_how = {"level": SET_ASIDE, **line["set_aside"]}
            elif item.cleared_run_id in (None, run.id):  # cleared by a later month: that run decides
                item.cleared_month = item.cleared_run_id = item.cleared_how = None
        elif item is not None and item.origin_run_id == run.id:
            item.cleared_month, item.cleared_run_id, item.cleared_how = run.month, run.id, how
    db.flush()


def _require_draft(run: BankRun) -> None:
    if run.state != "draft":
        raise HTTPException(status.HTTP_409_CONFLICT, f"Run is {run.state}; only a draft can be changed")


def _require_later_drafts(db: Session, run: BankRun) -> None:
    locked = [r for r in account_runs(db, run.account) if r.month > run.month and r.state != "draft"]
    if locked:
        raise HTTPException(status.HTTP_409_CONFLICT, f"{locked[0].month} (run #{locked[0].id}) is {locked[0].state}; "
                                                      "an earlier month can no longer change")


def refresh_later(db: Session, run: BankRun) -> None:
    """Later draft months bring forward a different set of items after a change here: rebuild their BRS."""
    for later in account_runs(db, run.account):
        if later.month > run.month and later.state == "draft":
            recompute(db, later)


def create_run(db: Session, user: User, sap_upload_id: int, bank_upload_id: int, account: str,
               sap_opening_paise: int | None, commit: bool = True) -> BankRun:
    sap_upload = _upload(db, sap_upload_id, ("sap_gl",))
    bank_upload = _upload(db, bank_upload_id, STATEMENT_SOURCES)
    if bank_upload.layout_id is None and bank_upload.source == "hdfc":  # uploaded before layouts existed
        bank_upload.layout_id = layouts.builtin_row(db, "hdfc").id
    if bank_upload.layout_id is None:
        raise HTTPException(status.HTTP_409_CONFLICT, "Map the bank statement's columns first (new statement layout)")
    gl = load_gl(checked_path(sap_upload))
    statement = load_statement(checked_path(bank_upload), layouts.layout_of(db.get(StatementLayout, bank_upload.layout_id)))
    month = gl.month or statement.month
    runs = account_runs(db, account)
    clash = [r for r in runs if r.month >= month]
    if clash:
        same = clash[0].month == month
        raise HTTPException(status.HTTP_409_CONFLICT,
                            f"{account} already has a run for {clash[0].month} (run #{clash[0].id}). Months are built in "
                            "order: " + ("delete that draft first, or re-run it" if same else
                                         "use Re-run from this month on the earliest month you want to change"))
    previous = runs[-1] if runs else None
    settings_set = active_settings(db)
    settings = BankSettings.from_json(settings_set.rules[0])
    carried = _open_now(db, account, month)
    result = reconcile_bank(gl, statement, settings, [_carried(i) for i in carried if i.side == "sap"],
                            sap_opening_paise, [_carried(i) for i in carried if i.side == "bank"])
    result.problems += _carry_warnings(previous, result.month or month, len(carried))
    errors = [p for p in result.problems if p.level == "error"]
    if errors:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT,
                            {"message": "The files have errors", "problems": problem_dicts(result.problems)})

    shas = {"sap": gl.sha256, "bank": statement.sha256}
    keep = []
    for line in result.lines:
        if not line.get("prior"):
            line["fp"] = fingerprint(line["side"], shas[line["side"]], line.get("excel_row"))
            keep.append(line)
        elif line.get("match_id"):  # earlier items cleared this month stay with their match
            keep.append(line)
    run = BankRun(
        account=account, bank=statement.bank, month=result.month, sap_upload_id=sap_upload.id,
        bank_upload_id=bank_upload.id, settings_id=settings_set.id, prior_run_id=previous.id if previous else None,
        layout_id=bank_upload.layout_id, layout=statement.layout.to_json(),
        sap_opening_paise=sap_opening_paise, bank_opening_paise=statement.opening_paise,
        bank_closing_paise=statement.closing_paise, gl_totals_row_paise=gl.totals_row_paise,
        settings=settings.to_json(), summary=result.summary, problems=problem_dicts(result.problems),
        controls_ok=result.controls_ok, state="draft", created_by=user.id,
    )
    db.add(run)
    db.flush()
    db.execute(insert(BankLine), [_line_row(run.id, l) for l in keep])
    if result.matches:
        db.execute(insert(BankMatch), [_match_row(run.id, m) for m in result.matches])
    db.flush()
    _sync_register(db, run)
    recompute(db, run)
    audit.record(db, user, "bank_run_created", "bank_run", run.id, account=account, month=run.month,
                 sap_upload=sap_upload.id, bank_upload=bank_upload.id, settings_version=settings_set.version,
                 layout_id=run.layout_id, earlier_items_tried=len(carried),
                 earlier_items_cleared=sum(1 for l in keep if l.get("prior")), controls_ok=run.controls_ok)
    if commit:
        db.commit()
    return run


def load_run_state(db: Session, run: BankRun) -> tuple[list[dict], list[dict]]:
    """Engine-shaped lines and matches as stored now (after any manual changes)."""
    lines = [dict(r.data) for r in db.scalars(select(BankLine).where(BankLine.run_id == run.id))]
    matches = [{"id": m.match_no, "level": m.level, "reason": m.reason, "flags": m.flags, "gl": m.gl_ids,
                "bank": m.bank_ids, "gl_amount": m.gl_amount, "bank_amount": m.bank_amount, "diff": m.diff}
               for m in db.scalars(select(BankMatch).where(BankMatch.run_id == run.id).order_by(BankMatch.match_no))]
    return lines, matches


def brought_forward_view(db: Session, run: BankRun) -> list[dict]:
    """The run's brought-forward items as BRS lines: classified and aged as at the month's end."""
    settings, as_of = BankSettings.from_json(run.settings), month_end(run.month)
    return [{"register_id": i.id, "side": i.side, "date": i.date, "amount": i.amount, "origin_month": i.origin_month,
             "category": item_category(i, settings, as_of), "age": age_bucket(i.date, as_of), "data": i.data,
             "decision": i.decision, "comment": i.comment} for i in brought_forward_items(db, run)]


def recompute(db: Session, run: BankRun) -> None:
    """Re-apply matches to lines, re-classify open lines and rebuild the BRS (after manual changes)."""
    lines, matches = load_run_state(db, run)
    for line in lines:
        for k in MATCH_FIELDS:
            line.pop(k, None)
    apply_matches(lines, matches, BankSettings.from_json(run.settings))
    earlier = sum(r.summary["brs"].get("match_differences", 0) for r in account_runs(db, run.account)
                  if r.month < run.month)
    run.summary = summarize(lines, matches, bank_opening=run.bank_opening_paise, bank_closing=run.bank_closing_paise,
                            sap_opening=run.sap_opening_paise, gl_totals_row=run.gl_totals_row_paise,
                            brought_forward=brought_forward_view(db, run), as_of=month_end(run.month),
                            earlier_match_differences=earlier)
    run.controls_ok = all(c["ok"] for c in run.summary["controls"])
    rows = {r.line_id: r for r in db.scalars(select(BankLine).where(BankLine.run_id == run.id))}
    for line in lines:
        row = rows[line["id"]]
        row.match_no, row.level, row.category, row.data = line["match_id"], line["level"], line["category"], line


# ---------- manual changes ----------

def manual_match(db: Session, run: BankRun, user: User, gl_ids: list[str], bank_ids: list[str], reason: str) -> dict:
    _require_draft(run)
    _require_later_drafts(db, run)
    ids = list(dict.fromkeys(gl_ids + bank_ids))
    if not ids:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Select at least one line")
    if len(reason.strip()) < 5:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Give a reason for the manual match")
    rows = {r.line_id: r for r in db.scalars(select(BankLine).where(BankLine.run_id == run.id, BankLine.line_id.in_(ids)))}
    missing = [i for i in ids if i not in rows]
    if missing:
        raise HTTPException(status.HTTP_404_NOT_FOUND, f"Unknown lines: {', '.join(missing)}")
    cleared_later = db.scalars(select(BankOpenItem).where(
        BankOpenItem.origin_run_id == run.id, BankOpenItem.line_id.in_(ids), BankOpenItem.cleared_run_id.is_not(None),
        BankOpenItem.cleared_run_id != run.id)).all()
    if cleared_later:
        i = cleared_later[0]
        raise HTTPException(status.HTTP_409_CONFLICT, f"Line {i.line_id} was cleared in {i.cleared_month} "
                                                      f"(run #{i.cleared_run_id}); unmatch it there first")

    taken = [i for i in ids if rows[i].match_no is not None]
    if taken:
        raise HTTPException(status.HTTP_409_CONFLICT, f"Already matched: {', '.join(taken)}")
    wrong_side = [i for i in gl_ids if rows[i].side != "sap"] + [i for i in bank_ids if rows[i].side != "bank"]
    if wrong_side:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, f"Lines on the wrong side: {', '.join(wrong_side)}")
    gl_sum = sum(rows[i].amount for i in gl_ids)
    bank_sum = sum(rows[i].amount for i in bank_ids)
    tolerance = BankSettings.from_json(run.settings).tolerance_paise
    if gl_ids and bank_ids:
        if abs(gl_sum - bank_sum) > tolerance:
            raise HTTPException(status.HTTP_400_BAD_REQUEST,
                                f"SAP total Rs {rupees(gl_sum)} and bank total Rs {rupees(bank_sum)} differ by "
                                f"Rs {rupees(gl_sum - bank_sum)}, more than the Rs {rupees(tolerance)} tolerance")
    elif (gl_sum if gl_ids else bank_sum) != 0:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Lines from one side only must add up to zero (a reversal)")

    number = (db.scalar(select(func.max(BankMatch.match_no)).where(BankMatch.run_id == run.id)) or 0) + 1
    flags = ["manual"] + ([f"rounding Rs {rupees(gl_sum - bank_sum)}"] if gl_ids and bank_ids and gl_sum != bank_sum else [])
    match = {"id": number, "level": MANUAL, "reason": reason.strip(), "flags": flags, "gl": gl_ids, "bank": bank_ids,
             "gl_amount": gl_sum, "bank_amount": bank_sum, "diff": gl_sum - bank_sum if gl_ids and bank_ids else 0}
    db.execute(insert(BankMatch), [_match_row(run.id, match, user.id)])
    db.flush()
    _sync_register(db, run)
    recompute(db, run)
    refresh_later(db, run)
    audit.record(db, user, "bank_manual_match", "bank_run", run.id, match_no=number, gl=gl_ids, bank=bank_ids,
                 gl_amount=gl_sum, bank_amount=bank_sum, reason=reason.strip())
    db.commit()
    return match


def unmatch(db: Session, run: BankRun, user: User, match_no: int, reason: str) -> None:
    _require_draft(run)
    _require_later_drafts(db, run)
    if len(reason.strip()) < 5:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Give a reason for breaking the match")
    match = db.get(BankMatch, (run.id, match_no))
    if match is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Match not found")
    before = {"level": match.level, "reason": match.reason, "gl": match.gl_ids, "bank": match.bank_ids}
    db.execute(delete(BankMatch).where(BankMatch.run_id == run.id, BankMatch.match_no == match_no))
    db.execute(delete(BankReview).where(BankReview.run_id == run.id, BankReview.target == f"match:{match_no}"))
    db.flush()
    _sync_register(db, run)  # earlier items in the match go back to the register
    recompute(db, run)
    refresh_later(db, run)
    audit.record(db, user, "bank_unmatch", "bank_run", run.id, match_no=match_no, before=before, reason=reason.strip())
    db.commit()


def set_opening(db: Session, run: BankRun, user: User, paise: int | None) -> None:
    _require_draft(run)
    before = run.sap_opening_paise
    run.sap_opening_paise = paise
    recompute(db, run)
    audit.record(db, user, "bank_opening_set", "bank_run", run.id, before=before, after=paise)
    db.commit()


def register_match(db: Session, user: User, account: str, item_ids: list[int], reason: str) -> tuple[BankRun, dict]:
    """Match register items (any months) by hand. Old items are cleared in the current month's BRS, so the
    match is made in the account's latest run, which must still be a draft."""
    runs = account_runs(db, account)
    if not runs:
        raise HTTPException(status.HTTP_404_NOT_FOUND, f"No bank runs for {account}")
    latest = runs[-1]
    if latest.state != "draft":
        raise HTTPException(status.HTTP_409_CONFLICT, f"The latest month ({latest.month}, run #{latest.id}) is "
                                                      f"{latest.state}; start next month's run first")
    items = db.scalars(select(BankOpenItem).where(BankOpenItem.id.in_(item_ids), BankOpenItem.account == account)).all()
    if len(items) != len(set(item_ids)):
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Unknown register items")
    closed = [i for i in items if i.cleared_month is not None]
    if closed:
        raise HTTPException(status.HTTP_409_CONFLICT, f"Already cleared in {closed[0].cleared_month}")
    gl_ids, bank_ids = [], []
    for item in items:
        if item.origin_run_id == latest.id:
            line_id = item.line_id
        else:  # bring the earlier item into the latest run, as the engine does with carried lines
            line_id = f"R{item.id}"
            line = _carried(item) | {"id": line_id, "prior": True, "side": item.side, "category": item.category}
            db.execute(insert(BankLine), [_line_row(latest.id, line)])
        (gl_ids if item.side == "sap" else bank_ids).append(line_id)
    db.flush()
    return latest, manual_match(db, latest, user, gl_ids, bank_ids, reason)


def delete_run(db: Session, run: BankRun, user: User, reason: str, commit: bool = True) -> None:
    """Delete a draft month: the latest one of its account only, so the register stays in month order."""
    _require_draft(run)
    later = [r for r in account_runs(db, run.account) if (r.month, r.id) > (run.month, run.id)]
    if later:
        raise HTTPException(status.HTTP_409_CONFLICT, f"{later[-1].month} (run #{later[-1].id}) comes after this "
                                                      "month: delete the later months first, or re-run from here")
    reopened = db.execute(update(BankOpenItem).where(BankOpenItem.cleared_run_id == run.id)
                          .values(cleared_month=None, cleared_run_id=None, cleared_how=None)).rowcount
    removed = db.execute(delete(BankOpenItem).where(BankOpenItem.origin_run_id == run.id)).rowcount
    for model in (BankReview, BankMatch, BankLine):
        db.execute(delete(model).where(model.run_id == run.id))
    db.execute(update(BankRun).where(BankRun.prior_run_id == run.id).values(prior_run_id=None))
    audit.record(db, user, "bank_run_deleted", "bank_run", run.id, account=run.account, month=run.month,
                 reason=reason.strip(), register_items_removed=removed, register_items_reopened=reopened)
    db.delete(run)
    db.flush()
    if commit:
        db.commit()


def _match_fingerprints(db: Session, run: BankRun) -> dict[frozenset, int]:
    """Each match as the set of its lines' fingerprints (runs made before the register get theirs from the
    stored files' hashes and row numbers)."""
    shas = {"sap": db.get(Upload, run.sap_upload_id).sha256, "bank": db.get(Upload, run.bank_upload_id).sha256}

    def fp(line: dict) -> str:
        if line.get("fp"):
            return line["fp"]
        return line["id"] if line.get("prior") else fingerprint(line["side"], shas[line["side"]], line.get("excel_row"))

    lines = {r.line_id: r.data for r in db.scalars(select(BankLine).where(BankLine.run_id == run.id))}
    out = {}
    for m in db.scalars(select(BankMatch).where(BankMatch.run_id == run.id)):
        out[frozenset(fp(lines[i]) for i in m.gl_ids + m.bank_ids if i in lines)] = m.match_no
    return out


def replaced_by(db: Session, run_id: int) -> BankRun | None:
    """The run that now stands for a run deleted by "Re-run from this month", following later re-runs too,
    so a link someone kept (or a page left open) still reaches the same account and month."""
    successor: dict[int, int] = {}
    for details in db.scalars(select(AuditLog.details).where(AuditLog.action == "bank_runs_rebuilt")):
        successor |= dict(zip(details.get("old_runs") or [], details.get("new_runs") or []))
    seen = {run_id}
    while run_id in successor and successor[run_id] not in seen:
        run_id = successor[run_id]
        seen.add(run_id)
        if (run := db.get(BankRun, run_id)) is not None:
            return run
    return None


def rebuild_from(db: Session, run: BankRun, user: User) -> list[BankRun]:
    """Re-run this month and every later month of the account in order, with the same files, opening
    balances and makers; decisions and match reviews are kept (found again by the lines' fingerprints)."""
    runs = [r for r in account_runs(db, run.account) if (r.month, r.id) >= (run.month, run.id)]
    not_draft = [r for r in runs if r.state != "draft"]
    if not_draft:
        raise HTTPException(status.HTTP_409_CONFLICT, f"{not_draft[0].month} (run #{not_draft[0].id}) is "
                                                      f"{not_draft[0].state}; only draft months can be re-run")
    decisions = {i.fingerprint: (i.decision, i.comment, i.decided_by, i.decided_at) for i in db.scalars(
        select(BankOpenItem).where(BankOpenItem.account == run.account, BankOpenItem.decision.is_not(None)))}
    reviews = []
    for r in runs:
        by_no = {no: fps for fps, no in _match_fingerprints(db, r).items()}
        for rv in db.scalars(select(BankReview).where(BankReview.run_id == r.id, BankReview.target.like("match:%"))):
            fps = by_no.get(int(rv.target.split(":")[1]))
            if fps:
                reviews.append((r.month, fps, rv.decision, rv.comment, rv.reviewed_by, rv.reviewed_at))
    specs = [(r.month, r.sap_upload_id, r.bank_upload_id, r.sap_opening_paise, r.created_by) for r in runs]
    old_ids = [r.id for r in runs]
    for r in reversed(runs):
        delete_run(db, r, user, f"Re-run from {run.month}", commit=False)

    new_runs = [create_run(db, db.get(User, created_by), sap_id, bank_id, run.account, opening, commit=False)
                for _, sap_id, bank_id, opening, created_by in specs]
    restored = 0
    for item in db.scalars(select(BankOpenItem).where(BankOpenItem.account == run.account,
                                                      BankOpenItem.fingerprint.in_(decisions))):
        item.decision, item.comment, item.decided_by, item.decided_at = decisions[item.fingerprint]
        restored += 1
    by_month = {r.month: _match_fingerprints(db, r) for r in new_runs}
    run_of = {r.month: r for r in new_runs}
    moved = 0
    for month, fps, decision, comment, by, at in reviews:
        no = by_month.get(month, {}).get(fps)
        if no is not None:
            db.add(BankReview(run_id=run_of[month].id, target=f"match:{no}", decision=decision, comment=comment,
                              reviewed_by=by, reviewed_at=at))
            moved += 1
    audit.record(db, user, "bank_runs_rebuilt", "bank_run", new_runs[0].id, account=run.account, from_month=run.month,
                 old_runs=old_ids, new_runs=[r.id for r in new_runs], decisions_kept=restored,
                 match_reviews_kept=moved, match_reviews_lost=len(reviews) - moved)
    db.commit()
    return new_runs


# ---------- decisions ----------

def review_targets(db: Session, run: BankRun) -> list[str]:
    """Items that need a decision before submit: the month's open lines, its flagged matches and the
    items brought forward from earlier months (decided once, in any month). Set-aside lines need none."""
    open_lines = db.scalars(select(BankLine.line_id).where(BankLine.run_id == run.id, BankLine.match_no.is_(None),
                                                           ~BankLine.category.like(f"{SET_ASIDE}:%")))
    flagged = db.scalars(select(BankMatch).where(BankMatch.run_id == run.id))
    return ([f"line:{i}" for i in open_lines] + [f"match:{m.match_no}" for m in flagged if m.flags]
            + [f"item:{i.id}" for i in brought_forward_items(db, run)])


def _line_items(db: Session, run: BankRun, line_ids: list[str]) -> dict[str, BankOpenItem]:
    if not line_ids:
        return {}
    return {i.line_id: i for i in db.scalars(select(BankOpenItem).where(
        BankOpenItem.origin_run_id == run.id, BankOpenItem.line_id.in_(line_ids)))}


def decisions(db: Session, run: BankRun, targets: list[str]) -> dict[str, dict]:
    """Decision records for targets: lines and earlier items keep theirs on the register item, matches
    in BankReview."""
    out: dict[str, dict] = {}
    lines = [t.split(":", 1)[1] for t in targets if t.startswith("line:")]
    items = {i.id: i for i in db.scalars(select(BankOpenItem).where(BankOpenItem.id.in_(
        [int(t.split(":", 1)[1]) for t in targets if t.startswith("item:")])))}
    by_line = _line_items(db, run, lines)
    rows = db.scalars(select(BankReview).where(BankReview.run_id == run.id, BankReview.target.in_(targets))).all()
    users = {u.id: u.display_name for u in db.scalars(select(User))}

    def item_view(i: BankOpenItem) -> dict | None:
        if i.decision is None and not i.comment:
            return None
        return {"decision": i.decision, "comment": i.comment, "by": users.get(i.decided_by),
                "at": i.decided_at.isoformat() if i.decided_at else None}

    for r in rows:  # match reviews (and line reviews made before the register)
        out[r.target] = {"decision": r.decision, "comment": r.comment, "by": users.get(r.reviewed_by),
                         "at": r.reviewed_at.isoformat()}
    for line_id, item in by_line.items():
        view = item_view(item)
        if view:
            out[f"line:{line_id}"] = view
    for item_id, item in items.items():
        view = item_view(item)
        if view:
            out[f"item:{item_id}"] = view
    return out


def review_progress(db: Session, run: BankRun) -> dict:
    targets = review_targets(db, run)
    decided = {t for t, d in decisions(db, run, targets).items() if d.get("decision")}
    return {"needed": len(targets), "done": sum(1 for t in targets if t in decided),
            "missing": [t for t in targets if t not in decided]}


def decide_item(db: Session, user: User, item: BankOpenItem, decision: str | None, comment: str,
                run_id: int | None = None, log: bool = True) -> None:
    if decision is not None and decision not in DECISIONS:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, f"Decision must be one of: {', '.join(DECISIONS)}")
    before = {"decision": item.decision, "comment": item.comment}
    item.decision, item.comment = decision, comment.strip()
    item.decided_by, item.decided_at = user.id, datetime.now(timezone.utc)
    if log:
        audit.record(db, user, "bank_reviewed", "bank_open_item", item.id, run_id=run_id, before=before,
                     after={"decision": item.decision, "comment": item.comment})


def decide_items(db: Session, user: User, account: str, item_ids: list[int], decision: str | None, comment: str) -> int:
    """One decision for many register items (e.g. every salary line of a month), audited once."""
    items = db.scalars(select(BankOpenItem).where(BankOpenItem.id.in_(item_ids), BankOpenItem.account == account)).all()
    if len(items) != len(set(item_ids)):
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Unknown register items")
    cleared = [i for i in items if i.cleared_month]
    if cleared:
        raise HTTPException(status.HTTP_409_CONFLICT, f"Item {cleared[0].id} was cleared in {cleared[0].cleared_month}")
    for item in items:
        decide_item(db, user, item, decision, comment, log=False)
    audit.record(db, user, "bank_reviewed_bulk", "bank_register", account, items=sorted(i.id for i in items),
                 decision=decision, comment=comment.strip())
    db.commit()
    return len(items)


def _apply_decision(db: Session, run: BankRun, user: User, target: str, decision: str | None, comment: str,
                    items: dict[str, BankOpenItem], log: bool) -> None:
    item = items.get(target)
    if item is not None:
        decide_item(db, user, item, decision, comment, run.id, log)
        return
    row = db.get(BankReview, (run.id, target))
    before = None if row is None else {"decision": row.decision, "comment": row.comment}
    if row is None:
        row = BankReview(run_id=run.id, target=target, reviewed_by=user.id)
        db.add(row)
    row.decision, row.comment = decision, comment.strip()
    row.reviewed_by, row.reviewed_at = user.id, datetime.now(timezone.utc)
    if log:
        audit.record(db, user, "bank_reviewed", "bank_run", run.id, target=target, before=before,
                     after={"decision": row.decision, "comment": row.comment})


def _target_items(db: Session, run: BankRun, targets: list[str]) -> dict[str, BankOpenItem]:
    """Register items behind line and earlier-item targets (decisions live on the item)."""
    lines = [t.split(":", 1)[1] for t in targets if t.startswith("line:")]
    out = {f"line:{k}": v for k, v in _line_items(db, run, lines).items()}
    ids = [int(t.split(":", 1)[1]) for t in targets if t.startswith("item:")]
    if ids:
        out |= {f"item:{i.id}": i for i in db.scalars(select(BankOpenItem).where(BankOpenItem.id.in_(ids)))}
    return out


def record_decisions(db: Session, run: BankRun, user: User, targets: list[str], decision: str | None,
                     comment: str) -> dict:
    """Decisions from a run page, one target or many at once: lines and earlier items keep theirs on the
    register item, matches on the run. Many at once are audited as one entry listing the targets."""
    if run.state == "approved":
        raise HTTPException(status.HTTP_409_CONFLICT, "This run is approved and locked")
    if not targets:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Choose at least one item")
    valid = set(review_targets(db, run))
    unknown = [t for t in targets if t not in valid]
    if unknown:
        raise HTTPException(status.HTTP_404_NOT_FOUND,
                            f"Only open lines, flagged matches and earlier items are reviewed (not {unknown[0]})")
    if decision is not None and decision not in DECISIONS:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, f"Decision must be one of: {', '.join(DECISIONS)}")
    targets = list(dict.fromkeys(targets))
    items = _target_items(db, run, targets)
    single = len(targets) == 1
    for target in targets:
        _apply_decision(db, run, user, target, decision, comment, items, log=single)
    if not single:
        audit.record(db, user, "bank_reviewed_bulk", "bank_run", run.id, targets=targets, decision=decision,
                     comment=comment.strip())
    db.commit()
    return {"targets": targets, "decision": decision, "comment": comment.strip(), "by": user.display_name,
            "at": datetime.now(timezone.utc).isoformat(), "progress": review_progress(db, run)}


def record_decision(db: Session, run: BankRun, user: User, target: str, decision: str | None, comment: str) -> dict:
    result = record_decisions(db, run, user, [target], decision, comment)
    return result | {"target": target}


def cleared_later(db: Session, run_ids: list[int]) -> dict[int, dict]:
    """Per run: its own open lines that a later month has cleared since (lines and amount)."""
    if not run_ids:
        return {}
    rows = db.execute(select(BankOpenItem.origin_run_id, func.count(), func.coalesce(func.sum(BankOpenItem.amount), 0))
                      .where(BankOpenItem.origin_run_id.in_(run_ids), BankOpenItem.cleared_run_id.is_not(None),
                             BankOpenItem.cleared_run_id != BankOpenItem.origin_run_id,
                             BankOpenItem.cleared_how["level"].as_string() != SET_ASIDE)
                      .group_by(BankOpenItem.origin_run_id)).all()
    return {run_id: {"lines": n, "amount": int(amount)} for run_id, n, amount in rows}


def needs_look(db: Session, run_ids: list[int]) -> dict[int, int]:
    """Per run: its own open lines still needing attention, i.e. not cleared by a later month and with no
    decision yet (lines that were open at the month's end but are settled or explained do not count)."""
    if not run_ids:
        return {}
    rows = db.execute(select(BankOpenItem.origin_run_id, func.count())
                      .where(BankOpenItem.origin_run_id.in_(run_ids), BankOpenItem.cleared_run_id.is_(None),
                             BankOpenItem.decision.is_(None))
                      .group_by(BankOpenItem.origin_run_id)).all()
    return {run_id: n for run_id, n in rows}


def lines_cleared_in(db: Session, run: BankRun, line_ids: list[str]) -> dict[str, dict]:
    """For the run's own open lines: the later month (and run, and how) that cleared each one."""
    return {line_id: {"month": i.cleared_month, "run_id": i.cleared_run_id, "level": (i.cleared_how or {}).get("level")}
            for line_id, i in _line_items(db, run, line_ids).items()
            if i.cleared_run_id is not None and i.cleared_run_id != run.id}


# ---------- setting lines aside ----------

def _own_open_rows(db: Session, run: BankRun, line_ids: list[str]) -> list[BankLine]:
    rows = db.scalars(select(BankLine).where(BankLine.run_id == run.id, BankLine.line_id.in_(line_ids))).all()
    if len(rows) != len(set(line_ids)):
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Unknown lines")
    wrong = [r.line_id for r in rows if r.match_no is not None or r.data.get("prior")]
    if wrong:
        raise HTTPException(status.HTTP_409_CONFLICT, f"Only this month's open lines can be set aside or brought back ({wrong[0]})")
    return rows


def set_aside(db: Session, run: BankRun, user: User, line_ids: list[str], reason: str, back: bool = False) -> int:
    """Take this month's open lines out of the reconciliation and its BRS (or bring them back). By hand,
    with a reason; a line brought back is kept even if a set-aside rule would take it."""
    _require_draft(run)
    _require_later_drafts(db, run)
    if len(reason.strip()) < 5:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Give a reason (at least 5 characters)")
    rows = _own_open_rows(db, run, line_ids)
    cleared_later = db.scalars(select(BankOpenItem).where(
        BankOpenItem.origin_run_id == run.id, BankOpenItem.line_id.in_(line_ids), BankOpenItem.cleared_run_id.is_not(None),
        BankOpenItem.cleared_run_id != run.id)).first()
    if cleared_later:
        raise HTTPException(status.HTTP_409_CONFLICT, f"Line {cleared_later.line_id} was cleared in {cleared_later.cleared_month}")
    for row in rows:
        data = dict(row.data)
        if back:
            data.pop("set_aside", None)
            data["keep"] = True
        else:
            data.pop("keep", None)
            data["set_aside"] = {"reason": reason.strip(), "by": user.display_name,
                                 "at": datetime.now(timezone.utc).isoformat(timespec="seconds")}
        row.data = data
    db.flush()
    recompute(db, run)
    _sync_register(db, run)
    recompute(db, run)
    refresh_later(db, run)
    audit.record(db, user, "bank_brought_back" if back else "bank_set_aside", "bank_run", run.id,
                 lines=sorted(line_ids), reason=reason.strip())
    db.commit()
    return len(rows)


def register_set_aside(db: Session, user: User, account: str, item_ids: list[int], reason: str,
                       back: bool = False) -> tuple[BankRun, int]:
    """Set aside register items (or bring them back) from the latest month on: earlier items leave the
    latest draft month's BRS; this month's own lines go through `set_aside`."""
    runs = account_runs(db, account)
    if not runs:
        raise HTTPException(status.HTTP_404_NOT_FOUND, f"No bank runs for {account}")
    latest = runs[-1]
    _require_draft(latest)
    if len(reason.strip()) < 5:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Give a reason (at least 5 characters)")
    items = db.scalars(select(BankOpenItem).where(BankOpenItem.id.in_(item_ids), BankOpenItem.account == account)).all()
    if len(items) != len(set(item_ids)):
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Unknown register items")
    own = [i.line_id for i in items if i.origin_run_id == latest.id]
    older = [i for i in items if i.origin_run_id != latest.id]
    for item in older:
        if back:
            if not (item.cleared_how or {}).get("level") == SET_ASIDE or item.cleared_run_id != latest.id:
                raise HTTPException(status.HTTP_409_CONFLICT, f"Item {item.id} was not set aside in {latest.month}")
            item.cleared_month = item.cleared_run_id = item.cleared_how = None
        else:
            if item.cleared_month:
                raise HTTPException(status.HTTP_409_CONFLICT, f"Item {item.id} was already cleared in {item.cleared_month}")
            item.cleared_month, item.cleared_run_id = latest.month, latest.id
            item.cleared_how = {"level": SET_ASIDE, "reason": reason.strip(), "by": user.display_name,
                                "at": datetime.now(timezone.utc).isoformat(timespec="seconds")}
    if older:
        db.flush()
        recompute(db, latest)
        audit.record(db, user, "bank_brought_back" if back else "bank_set_aside", "bank_register", account,
                     items=sorted(i.id for i in older), month=latest.month, reason=reason.strip())
        db.commit()
    if own:
        set_aside(db, latest, user, own, reason, back)
    return latest, len(items)
