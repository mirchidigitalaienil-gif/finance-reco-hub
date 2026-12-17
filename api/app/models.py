from datetime import datetime

from sqlalchemy import (
    JSON,
    BigInteger,
    Boolean,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
    false,
    func,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db import Base

JSONType = JSON().with_variant(JSONB(), "postgresql")

ROLES = ("maker", "checker", "admin", "superadmin")
FULL_ACCESS = ("admin", "superadmin")  # may do everything a maker and a checker may, plus settings
SUPERADMIN = "superadmin"  # an admin who also manages accounts (the Users page); nobody else does
RUN_STATES = ("draft", "submitted", "approved")
DECISIONS = ("Accepted", "Needs fix")


class User(Base):
    __tablename__ = "users"
    id: Mapped[int] = mapped_column(primary_key=True)
    username: Mapped[str] = mapped_column(String(64), unique=True)
    display_name: Mapped[str] = mapped_column(String(128))
    role: Mapped[str] = mapped_column(String(16))
    password_hash: Mapped[str] = mapped_column(String(256))
    active: Mapped[bool] = mapped_column(Boolean, default=True)
    # Set when an admin sets the password: the person picks their own at the next sign-in.
    must_change_password: Mapped[bool] = mapped_column(Boolean, default=False, server_default=false())


# One account per name whatever the capitals: "Adya" and "adya" are the same person.
Index("ix_users_username_lower", func.lower(User.username), unique=True)


class StatementLayout(Base):
    """A bank statement export format (which column holds what). Edits add a new version row; uploads
    and runs point at the exact version they were read with."""

    __tablename__ = "statement_layouts"
    id: Mapped[int] = mapped_column(primary_key=True)
    code: Mapped[str] = mapped_column(String(64), index=True)  # stable across versions, e.g. "hdfc"
    version: Mapped[int] = mapped_column(Integer)
    name: Mapped[str] = mapped_column(String(128))
    bank: Mapped[str] = mapped_column(String(64))
    layout: Mapped[dict] = mapped_column(JSONType)  # recon_core.bank.layouts.Layout.to_json()
    active: Mapped[bool] = mapped_column(Boolean, default=True)
    note: Mapped[str] = mapped_column(Text, default="")
    created_by: Mapped[int | None] = mapped_column(ForeignKey("users.id"))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class Upload(Base):
    __tablename__ = "uploads"
    id: Mapped[int] = mapped_column(primary_key=True)
    source: Mapped[str] = mapped_column(String(16))  # obr | emsis | sap_gl | bank_statement (| hdfc, legacy)
    file_name: Mapped[str] = mapped_column(String(255))
    sha256: Mapped[str] = mapped_column(String(64), index=True)
    stored_path: Mapped[str] = mapped_column(Text)
    size_bytes: Mapped[int] = mapped_column(BigInteger)
    rows: Mapped[int] = mapped_column(Integer)
    month: Mapped[str | None] = mapped_column(String(6))
    net_paise: Mapped[int] = mapped_column(BigInteger)
    duration_x100: Mapped[int] = mapped_column(BigInteger)
    problems: Mapped[list] = mapped_column(JSONType, default=list)
    layout_id: Mapped[int | None] = mapped_column(ForeignKey("statement_layouts.id"))  # bank statements
    layout: Mapped["StatementLayout | None"] = relationship()
    uploaded_by: Mapped[int] = mapped_column(ForeignKey("users.id"))
    uploaded_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class RuleSet(Base):
    __tablename__ = "rule_sets"
    id: Mapped[int] = mapped_column(primary_key=True)
    module: Mapped[str] = mapped_column(String(32), default="revenue_stage1")
    version: Mapped[int] = mapped_column(Integer)
    rules: Mapped[list] = mapped_column(JSONType)
    note: Mapped[str] = mapped_column(Text, default="")
    created_by: Mapped[int | None] = mapped_column(ForeignKey("users.id"))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class Run(Base):
    __tablename__ = "runs"
    id: Mapped[int] = mapped_column(primary_key=True)
    module: Mapped[str] = mapped_column(String(32), default="revenue_stage1")
    month: Mapped[str] = mapped_column(String(6), index=True)
    obr_upload_id: Mapped[int] = mapped_column(ForeignKey("uploads.id"))
    emsis_upload_id: Mapped[int] = mapped_column(ForeignKey("uploads.id"))
    rule_set_id: Mapped[int] = mapped_column(ForeignKey("rule_sets.id"))
    tolerance_paise: Mapped[int] = mapped_column(BigInteger)
    summary: Mapped[dict] = mapped_column(JSONType)
    controls_ok: Mapped[bool] = mapped_column(Boolean)
    state: Mapped[str] = mapped_column(String(16), default="draft")
    created_by: Mapped[int] = mapped_column(ForeignKey("users.id"))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    submitted_by: Mapped[int | None] = mapped_column(ForeignKey("users.id"))
    submitted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    approved_by: Mapped[int | None] = mapped_column(ForeignKey("users.id"))
    approved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class RunKey(Base):
    __tablename__ = "run_keys"
    run_id: Mapped[int] = mapped_column(ForeignKey("runs.id", ondelete="CASCADE"), primary_key=True)
    key: Mapped[str] = mapped_column(String(64), primary_key=True)
    ro: Mapped[int] = mapped_column(BigInteger)
    agr: Mapped[int] = mapped_column(BigInteger)
    obr_rows: Mapped[int | None] = mapped_column(Integer)
    obr_paise: Mapped[int | None] = mapped_column(BigInteger)
    obr_duration_x100: Mapped[int | None] = mapped_column(BigInteger)
    emsis_rows: Mapped[int | None] = mapped_column(Integer)
    emsis_paise: Mapped[int | None] = mapped_column(BigInteger)
    emsis_duration_x100: Mapped[int | None] = mapped_column(BigInteger)
    gap_paise: Mapped[int] = mapped_column(BigInteger)
    gap_duration_x100: Mapped[int] = mapped_column(BigInteger)
    status: Mapped[str] = mapped_column(String(32))
    zero_value: Mapped[bool] = mapped_column(Boolean)

    __table_args__ = (Index("ix_run_keys_status", "run_id", "status"),)


class RunRow(Base):
    __tablename__ = "run_rows"
    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    run_id: Mapped[int] = mapped_column(ForeignKey("runs.id", ondelete="CASCADE"))
    source: Mapped[str] = mapped_column(String(16))
    excel_row: Mapped[int] = mapped_column(Integer)
    key: Mapped[str] = mapped_column(String(64))
    ro: Mapped[int] = mapped_column(BigInteger)
    agr: Mapped[int] = mapped_column(BigInteger)
    net_paise: Mapped[int] = mapped_column(BigInteger)
    duration_x100: Mapped[int] = mapped_column(BigInteger)
    deal_group: Mapped[str] = mapped_column(Text)
    deal_type: Mapped[str] = mapped_column(Text)
    gl_account: Mapped[str] = mapped_column(String(32))
    gl_desc: Mapped[str] = mapped_column(Text)
    channel_id: Mapped[str] = mapped_column(String(32))
    channel_name: Mapped[str] = mapped_column(Text)
    agency: Mapped[str] = mapped_column(Text)
    advertiser: Mapped[str] = mapped_column(Text)
    currency: Mapped[str] = mapped_column(String(8))
    invoice_type: Mapped[str] = mapped_column(Text)
    excluded_rule: Mapped[str | None] = mapped_column(Text)
    missing_id: Mapped[bool] = mapped_column(Boolean)
    # Finance's value rules (null on runs made before them): amount as exported, and what changed.
    net_file_paise: Mapped[int | None] = mapped_column(BigInteger)
    bp_filled: Mapped[bool | None] = mapped_column(Boolean)
    duration_not_counted: Mapped[bool | None] = mapped_column(Boolean)

    __table_args__ = (
        Index("ix_run_rows_key", "run_id", "key"),
        Index("ix_run_rows_excluded", "run_id", "excluded_rule"),
    )


class KeyReview(Base):
    __tablename__ = "key_reviews"
    run_id: Mapped[int] = mapped_column(ForeignKey("runs.id", ondelete="CASCADE"), primary_key=True)
    key: Mapped[str] = mapped_column(String(64), primary_key=True)
    decision: Mapped[str | None] = mapped_column(String(32))
    comment: Mapped[str] = mapped_column(Text, default="")
    reviewed_by: Mapped[int] = mapped_column(ForeignKey("users.id"))
    reviewed_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class BankRun(Base):
    __tablename__ = "bank_runs"
    id: Mapped[int] = mapped_column(primary_key=True)
    account: Mapped[str] = mapped_column(String(64), index=True)  # e.g. "HDFC 2330"
    bank: Mapped[str] = mapped_column(String(64))  # e.g. "HDFC" (from the statement layout)
    month: Mapped[str] = mapped_column(String(7), index=True)  # YYYY-MM
    sap_upload_id: Mapped[int] = mapped_column(ForeignKey("uploads.id"))
    bank_upload_id: Mapped[int] = mapped_column(ForeignKey("uploads.id"))
    settings_id: Mapped[int] = mapped_column(ForeignKey("rule_sets.id"))
    prior_run_id: Mapped[int | None] = mapped_column(ForeignKey("bank_runs.id"))
    sap_opening_paise: Mapped[int | None] = mapped_column(BigInteger)
    bank_opening_paise: Mapped[int] = mapped_column(BigInteger)
    bank_closing_paise: Mapped[int] = mapped_column(BigInteger)
    gl_totals_row_paise: Mapped[int | None] = mapped_column(BigInteger)
    settings: Mapped[dict] = mapped_column(JSONType)  # snapshot used for this run
    layout_id: Mapped[int | None] = mapped_column(ForeignKey("statement_layouts.id"))
    layout: Mapped[dict | None] = mapped_column(JSONType)  # statement layout snapshot used for this run
    summary: Mapped[dict] = mapped_column(JSONType)
    problems: Mapped[list] = mapped_column(JSONType, default=list)
    controls_ok: Mapped[bool] = mapped_column(Boolean)
    state: Mapped[str] = mapped_column(String(16), default="draft")
    created_by: Mapped[int] = mapped_column(ForeignKey("users.id"))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    submitted_by: Mapped[int | None] = mapped_column(ForeignKey("users.id"))
    submitted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    approved_by: Mapped[int | None] = mapped_column(ForeignKey("users.id"))
    approved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class BankLine(Base):
    """One SAP or bank line of a run. `data` keeps the engine's full line; the columns are for filtering."""

    __tablename__ = "bank_lines"
    run_id: Mapped[int] = mapped_column(ForeignKey("bank_runs.id", ondelete="CASCADE"), primary_key=True)
    line_id: Mapped[str] = mapped_column(String(16), primary_key=True)  # G12, B5, P1 (earlier month)
    side: Mapped[str] = mapped_column(String(8))  # sap | bank
    date: Mapped[str] = mapped_column(String(10))
    amount: Mapped[int] = mapped_column(BigInteger)
    match_no: Mapped[int | None] = mapped_column(Integer)
    level: Mapped[str | None] = mapped_column(String(48))
    category: Mapped[str] = mapped_column(Text)
    search: Mapped[str] = mapped_column(Text)  # doc no, references and text, upper-case
    data: Mapped[dict] = mapped_column(JSONType)

    __table_args__ = (Index("ix_bank_lines_open", "run_id", "side", "match_no"),)


class BankMatch(Base):
    __tablename__ = "bank_matches"
    run_id: Mapped[int] = mapped_column(ForeignKey("bank_runs.id", ondelete="CASCADE"), primary_key=True)
    match_no: Mapped[int] = mapped_column(Integer, primary_key=True)
    level: Mapped[str] = mapped_column(String(48))
    reason: Mapped[str] = mapped_column(Text)
    flags: Mapped[list] = mapped_column(JSONType, default=list)
    gl_ids: Mapped[list] = mapped_column(JSONType)
    bank_ids: Mapped[list] = mapped_column(JSONType)
    gl_amount: Mapped[int] = mapped_column(BigInteger)
    bank_amount: Mapped[int] = mapped_column(BigInteger)
    diff: Mapped[int] = mapped_column(BigInteger)
    created_by: Mapped[int | None] = mapped_column(ForeignKey("users.id"))  # set for manual matches

    __table_args__ = (Index("ix_bank_matches_level", "run_id", "level"),)


class BankReview(Base):
    __tablename__ = "bank_reviews"
    run_id: Mapped[int] = mapped_column(ForeignKey("bank_runs.id", ondelete="CASCADE"), primary_key=True)
    target: Mapped[str] = mapped_column(String(32), primary_key=True)  # line:<id> | match:<no>
    decision: Mapped[str | None] = mapped_column(String(32))
    comment: Mapped[str] = mapped_column(Text, default="")
    reviewed_by: Mapped[int] = mapped_column(ForeignKey("users.id"))
    reviewed_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class BankOpenItem(Base):
    """The open items register: a SAP or bank line still open at the end of the month it came from.

    Each month's run shows only its own lines; earlier items live here, are brought forward into later
    months' BRS until they clear, and carry one decision for their whole life. An item is brought forward
    into month M when origin_month < M and (cleared_month is null or cleared_month > M)."""

    __tablename__ = "bank_open_items"
    id: Mapped[int] = mapped_column(primary_key=True)
    account: Mapped[str] = mapped_column(String(64), index=True)
    side: Mapped[str] = mapped_column(String(8))  # sap | bank
    fingerprint: Mapped[str] = mapped_column(String(64))  # side:<file sha256[:16]>:<excel row>, stable across re-runs
    origin_month: Mapped[str] = mapped_column(String(7))
    origin_run_id: Mapped[int] = mapped_column(ForeignKey("bank_runs.id"))
    line_id: Mapped[str] = mapped_column(String(16))  # the line's id in its origin run
    date: Mapped[str] = mapped_column(String(10))
    amount: Mapped[int] = mapped_column(BigInteger)
    category: Mapped[str] = mapped_column(Text)
    data: Mapped[dict] = mapped_column(JSONType)  # the engine's line, as in the origin run
    cleared_month: Mapped[str | None] = mapped_column(String(7))
    cleared_run_id: Mapped[int | None] = mapped_column(ForeignKey("bank_runs.id"))
    cleared_how: Mapped[dict | None] = mapped_column(JSONType)  # level and reason of the match that cleared it
    decision: Mapped[str | None] = mapped_column(String(32))
    comment: Mapped[str] = mapped_column(Text, default="")
    decided_by: Mapped[int | None] = mapped_column(ForeignKey("users.id"))
    decided_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))

    __table_args__ = (
        UniqueConstraint("account", "fingerprint", name="uq_bank_open_items_fingerprint"),
        Index("ix_bank_open_items_open", "account", "cleared_month", "origin_month"),
    )


class AuditLog(Base):
    __tablename__ = "audit_log"
    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    user_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"))
    action: Mapped[str] = mapped_column(String(64))
    entity: Mapped[str] = mapped_column(String(32))
    entity_id: Mapped[str] = mapped_column(String(64))
    details: Mapped[dict] = mapped_column(JSONType, default=dict)


# Audit rows can be added but never changed or removed.
AUDIT_GUARD_SQL = """
CREATE OR REPLACE FUNCTION audit_log_is_append_only() RETURNS trigger AS $$
BEGIN
  RAISE EXCEPTION 'audit_log is append-only';
END;
$$ LANGUAGE plpgsql;
DROP TRIGGER IF EXISTS audit_log_no_change ON audit_log;
CREATE TRIGGER audit_log_no_change BEFORE UPDATE OR DELETE ON audit_log
  FOR EACH ROW EXECUTE FUNCTION audit_log_is_append_only();
"""


# ---------- revenue reco stage 2 (Final EMSIS vs SAP) ----------

class Stage2Run(Base):
    """Revenue reco stage 2: one stage 1 run's counted EMSIS rows vs the SAP revenue dump for the same period."""

    __tablename__ = "stage2_runs"
    id: Mapped[int] = mapped_column(primary_key=True)
    month: Mapped[str] = mapped_column(String(6), index=True)  # YYYYMM, from the stage 1 run
    period: Mapped[str] = mapped_column(String(7))  # SAP fiscal period, e.g. "2026/04"
    stage1_run_id: Mapped[int] = mapped_column(ForeignKey("runs.id"))
    sap_upload_id: Mapped[int] = mapped_column(ForeignKey("uploads.id"))
    ptoc_upload_id: Mapped[int | None] = mapped_column(ForeignKey("uploads.id"))  # the month's PTOC (null: earlier runs)
    masters_id: Mapped[int] = mapped_column(ForeignKey("rule_sets.id"))  # versioned masters used (never edited)
    tolerance_paise: Mapped[int] = mapped_column(BigInteger)
    summary: Mapped[dict] = mapped_column(JSONType)
    controls_ok: Mapped[bool] = mapped_column(Boolean)
    state: Mapped[str] = mapped_column(String(16), default="draft")
    created_by: Mapped[int] = mapped_column(ForeignKey("users.id"))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    submitted_by: Mapped[int | None] = mapped_column(ForeignKey("users.id"))
    submitted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    approved_by: Mapped[int | None] = mapped_column(ForeignKey("users.id"))
    approved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class Stage2Item(Base):
    """One code of one parameter (frequency, vertical, io; location on earlier runs) or order key, compared both ways."""

    __tablename__ = "stage2_items"
    run_id: Mapped[int] = mapped_column(ForeignKey("stage2_runs.id", ondelete="CASCADE"), primary_key=True)
    param: Mapped[str] = mapped_column(String(16), primary_key=True)
    code: Mapped[str] = mapped_column(String(64), primary_key=True)  # "" = no / invalid profit centre
    name: Mapped[str] = mapped_column(Text, default="")
    emsis_rows: Mapped[int | None] = mapped_column(Integer)
    emsis_paise: Mapped[int | None] = mapped_column(BigInteger)
    sap_rows: Mapped[int | None] = mapped_column(Integer)
    sap_paise: Mapped[int | None] = mapped_column(BigInteger)  # SAP revenue, sign turned positive
    gap_paise: Mapped[int] = mapped_column(BigInteger)  # EMSIS - SAP
    status: Mapped[str] = mapped_column(String(32))
    unmapped: Mapped[bool] = mapped_column(Boolean)
    needs_decision: Mapped[bool] = mapped_column(Boolean)

    __table_args__ = (Index("ix_stage2_items_status", "run_id", "param", "status"),)


class Stage2Line(Base):
    """An EMSIS row or SAP line of a stage 2 run, tagged with its codes (for the item drill-down)."""

    __tablename__ = "stage2_lines"
    run_id: Mapped[int] = mapped_column(ForeignKey("stage2_runs.id", ondelete="CASCADE"), primary_key=True)
    line_id: Mapped[str] = mapped_column(String(16), primary_key=True)  # E<sheet row> | S<sheet row>
    side: Mapped[str] = mapped_column(String(8))  # emsis | sap
    manual: Mapped[bool] = mapped_column(Boolean, default=False)  # SAP Type SS: not in the four checks
    location: Mapped[str] = mapped_column(String(8))
    frequency: Mapped[str] = mapped_column(String(8))
    vertical: Mapped[str] = mapped_column(String(4))
    io: Mapped[str] = mapped_column(String(32))
    order_key: Mapped[str] = mapped_column(String(32))
    amount_paise: Mapped[int] = mapped_column(BigInteger)  # EMSIS Net Amount / SAP revenue (positive)
    data: Mapped[dict] = mapped_column(JSONType)

    __table_args__ = (
        Index("ix_stage2_lines_frequency", "run_id", "frequency"),
        Index("ix_stage2_lines_location", "run_id", "location"),
        Index("ix_stage2_lines_io", "run_id", "io"),
        Index("ix_stage2_lines_order", "run_id", "order_key"),
    )


class Stage2Review(Base):
    __tablename__ = "stage2_reviews"
    run_id: Mapped[int] = mapped_column(ForeignKey("stage2_runs.id", ondelete="CASCADE"), primary_key=True)
    target: Mapped[str] = mapped_column(String(96), primary_key=True)  # "<param>:<code>"
    decision: Mapped[str | None] = mapped_column(String(32))
    comment: Mapped[str] = mapped_column(Text, default="")
    reviewed_by: Mapped[int] = mapped_column(ForeignKey("users.id"))
    reviewed_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class Stage3Run(Base):
    """Revenue reco stage 3: the month's manual entry trackers vs SAP's manual entries (on a stage 2 run), and the
    final revenue file built from them."""

    __tablename__ = "stage3_runs"
    id: Mapped[int] = mapped_column(primary_key=True)
    month: Mapped[str] = mapped_column(String(6), index=True)  # YYYYMM, from the stage 2 run
    period: Mapped[str] = mapped_column(String(7))  # SAP fiscal period
    stage2_run_id: Mapped[int] = mapped_column(ForeignKey("stage2_runs.id"))
    tracker_upload_ids: Mapped[list] = mapped_column(JSONType)  # the trackers, in upload order
    start_serial: Mapped[int] = mapped_column(Integer)  # Sl.No. of the final file's first row (year to date)
    masters_id: Mapped[int] = mapped_column(ForeignKey("rule_sets.id"))
    tolerance_paise: Mapped[int] = mapped_column(BigInteger)
    summary: Mapped[dict] = mapped_column(JSONType)
    controls_ok: Mapped[bool] = mapped_column(Boolean)
    state: Mapped[str] = mapped_column(String(16), default="draft")
    created_by: Mapped[int] = mapped_column(ForeignKey("users.id"))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    submitted_by: Mapped[int | None] = mapped_column(ForeignKey("users.id"))
    submitted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    approved_by: Mapped[int | None] = mapped_column(ForeignKey("users.id"))
    approved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class Stage3Item(Base):
    """One document + profit centre of the manual entry reco."""

    __tablename__ = "stage3_items"
    run_id: Mapped[int] = mapped_column(ForeignKey("stage3_runs.id", ondelete="CASCADE"), primary_key=True)
    document_no: Mapped[str] = mapped_column(String(32), primary_key=True)  # "" = tracker lines without one
    profit_center: Mapped[str] = mapped_column(String(16), primary_key=True)
    status: Mapped[str] = mapped_column(String(32))
    sap_lines: Mapped[int | None] = mapped_column(Integer)
    sap_paise: Mapped[int | None] = mapped_column(BigInteger)  # SAP amount as posted (revenue negative)
    tracker_lines: Mapped[int | None] = mapped_column(Integer)
    tracker_paise: Mapped[int | None] = mapped_column(BigInteger)  # as typed in the trackers
    gap_paise: Mapped[int] = mapped_column(BigInteger)  # SAP - tracker (tracker aligned to SAP's sign)
    needs_decision: Mapped[bool] = mapped_column(Boolean)
    duplicate: Mapped[bool] = mapped_column(Boolean, default=False)
    data: Mapped[dict] = mapped_column(JSONType)  # files, tracker PCs / documents, SAP texts

    __table_args__ = (Index("ix_stage3_items_status", "run_id", "status"),)


class Stage3Line(Base):
    """A SAP manual line or a tracker line of a stage 3 run, with its pair (for the item drill-down)."""

    __tablename__ = "stage3_lines"
    run_id: Mapped[int] = mapped_column(ForeignKey("stage3_runs.id", ondelete="CASCADE"), primary_key=True)
    line_id: Mapped[str] = mapped_column(String(24), primary_key=True)  # S<sheet row> | T<file>:<sheet row>
    side: Mapped[str] = mapped_column(String(8))  # sap | tracker
    item_document_no: Mapped[str] = mapped_column(String(32))
    item_profit_center: Mapped[str] = mapped_column(String(16))
    paired_with: Mapped[str | None] = mapped_column(String(24))
    amount_paise: Mapped[int] = mapped_column(BigInteger)
    data: Mapped[dict] = mapped_column(JSONType)

    __table_args__ = (Index("ix_stage3_lines_item", "run_id", "item_document_no", "item_profit_center"),)


class Stage3Proposal(Base):
    """A proposed adjustment of the final revenue file (true-up or station reclass), with the maker's decision."""

    __tablename__ = "stage3_proposals"
    run_id: Mapped[int] = mapped_column(ForeignKey("stage3_runs.id", ondelete="CASCADE"), primary_key=True)
    proposal_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    kind: Mapped[str] = mapped_column(String(32))
    station: Mapped[str] = mapped_column(String(16))
    order_key: Mapped[str] = mapped_column(String(32))
    document_no: Mapped[str] = mapped_column(String(32))
    profit_center: Mapped[str] = mapped_column(String(16))
    amount_paise: Mapped[int] = mapped_column(BigInteger)  # effect on Revenue
    reason: Mapped[str] = mapped_column(Text)
    rows: Mapped[list] = mapped_column(JSONType)  # EMSIS export rows it changes or copies
    decision: Mapped[str | None] = mapped_column(String(16))  # Accepted | Rejected
    comment: Mapped[str] = mapped_column(Text, default="")
    decided_by: Mapped[int | None] = mapped_column(ForeignKey("users.id"))
    decided_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class Stage3Review(Base):
    __tablename__ = "stage3_reviews"
    run_id: Mapped[int] = mapped_column(ForeignKey("stage3_runs.id", ondelete="CASCADE"), primary_key=True)
    target: Mapped[str] = mapped_column(String(64), primary_key=True)  # "<document>|<profit centre>"
    decision: Mapped[str | None] = mapped_column(String(32))
    comment: Mapped[str] = mapped_column(Text, default="")
    reviewed_by: Mapped[int] = mapped_column(ForeignKey("users.id"))
    reviewed_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


# ---------- revenue close (stages 1-3 as one monthly flow) ----------

CLOSE_SLOTS = ("obr", "emsis", "sap", "ptoc")  # single-file slots; trackers are a list


class RevenueClose(Base):
    """One month's revenue reco: its files, the current run of each stage, and one maker/checker sign-off
    that covers all three runs."""

    __tablename__ = "revenue_closes"
    id: Mapped[int] = mapped_column(primary_key=True)
    month: Mapped[str] = mapped_column(String(6), unique=True)  # YYYYMM
    obr_upload_id: Mapped[int | None] = mapped_column(ForeignKey("uploads.id"))
    emsis_upload_id: Mapped[int | None] = mapped_column(ForeignKey("uploads.id"))
    sap_upload_id: Mapped[int | None] = mapped_column(ForeignKey("uploads.id"))
    ptoc_upload_id: Mapped[int | None] = mapped_column(ForeignKey("uploads.id"))
    tracker_upload_ids: Mapped[list] = mapped_column(JSONType, default=list)  # in upload order
    stage1_run_id: Mapped[int | None] = mapped_column(ForeignKey("runs.id"))
    stage2_run_id: Mapped[int | None] = mapped_column(ForeignKey("stage2_runs.id"))
    stage3_run_id: Mapped[int | None] = mapped_column(ForeignKey("stage3_runs.id"))
    tolerance_paise: Mapped[int] = mapped_column(BigInteger)
    start_serial: Mapped[int | None] = mapped_column(Integer)  # None: after the latest earlier month's final file
    last_error: Mapped[dict | None] = mapped_column(JSONType)  # the stage that could not run, and why
    state: Mapped[str] = mapped_column(String(16), default="draft")
    created_by: Mapped[int] = mapped_column(ForeignKey("users.id"))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    submitted_by: Mapped[int | None] = mapped_column(ForeignKey("users.id"))
    submitted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    approved_by: Mapped[int | None] = mapped_column(ForeignKey("users.id"))
    approved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


# ---------- Bank/SAP vs CMS reconciliation: saved runs ----------
class CmsRun(Base):
    """One saved CMS comparison. Metadata lives here; the input files, the full result and the Excel report are kept
    in DATA_DIR/<folder> (see services/cms_reco.py)."""

    __tablename__ = "cms_runs"
    id: Mapped[int] = mapped_column(primary_key=True)
    mode: Mapped[str] = mapped_column(String(8))  # "bank" (CMS vs bank statement) or "sap" (CMS vs SAP GL)
    folder: Mapped[str] = mapped_column(String(64))  # relative to DATA_DIR, e.g. "cms_runs/000012"
    date_from: Mapped[str | None] = mapped_column(String(10))  # first / last value date in the result (ISO)
    date_to: Mapped[str | None] = mapped_column(String(10))
    counts: Mapped[dict] = mapped_column(JSONType)  # rows, groups and the groups per status
    warnings: Mapped[list] = mapped_column(JSONType, default=list)
    config: Mapped[dict] = mapped_column(JSONType)  # the mapping rules the run used
    cms_files: Mapped[list] = mapped_column(JSONType)  # [{name, size, sha256}]
    other_files: Mapped[list] = mapped_column(JSONType)
    created_by: Mapped[int] = mapped_column(ForeignKey("users.id"))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), index=True)
