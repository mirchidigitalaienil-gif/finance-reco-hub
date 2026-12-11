"""Column maps for the revenue reconciliation reports (OBR and EMSIS ZEMSIS119)."""

from recon_core.sources.base import FieldSpec, SourceSpec

# Logical fields shared by both reports. Optional fields are only used for display.
OBR = SourceSpec(
    code="obr",
    label="OBR",
    fields={
        "ro": FieldSpec("Release Order", "int_id"),
        "agr": FieldSpec("Agr ID", "int_id"),
        "net_paise": FieldSpec("Net Amount", "hundredths"),
        "duration_x100": FieldSpec("Total Duration", "hundredths"),
        "year_month": FieldSpec("Year Month", "id_text"),
        "deal_group": FieldSpec("Deal type Group", "text"),
        "gl_account": FieldSpec("GL Account", "id_text"),
        "channel_id": FieldSpec("Channel ID", "id_text"),
        "channel_name": FieldSpec("Channel Name", "text", required=False),
        "deal_type": FieldSpec("Deal type Name", "text", required=False),
        "gl_desc": FieldSpec("GL Account Desc", "text", required=False),
        "agency": FieldSpec("Agency Name", "text", required=False),
        "advertiser": FieldSpec("Adv Name", "text", required=False),
        "currency": FieldSpec("Currency", "text", required=False),
        "invoice_type": FieldSpec("Invoice type Desc", "text", required=False),
        "bill_no": FieldSpec("Bill No", "id_text", required=False),
        # Used by the Brand Placement and duration rules (stage1.Logic).
        "comm_type": FieldSpec("Commercial type Name", "text", required=False),
        "source_channel": FieldSpec("Sourcing Channel Name", "text", required=False),
        "rate_type": FieldSpec("UOM DES", "text", required=False),
        "er_net_paise": FieldSpec("ER Net Amount", "hundredths", required=False),
    },
)

EMSIS = SourceSpec(
    code="emsis",
    label="EMSIS (ZEMSIS119)",
    fields={
        "ro": FieldSpec("Release order", "int_id"),
        "agr": FieldSpec("Agr Id", "int_id"),
        "net_paise": FieldSpec("Net Amount", "hundredths"),
        "duration_x100": FieldSpec("Duration", "hundredths"),
        "year_month": FieldSpec("Year Month", "id_text"),
        "deal_group": FieldSpec("Deal type Group", "text"),
        "gl_account": FieldSpec("GL Account", "id_text"),
        "channel_id": FieldSpec("Playing Channel ID", "id_text"),
        "channel_name": FieldSpec("Playing Channel", "text", required=False),
        "deal_type": FieldSpec("Deal type Name", "text", required=False),
        "gl_desc": FieldSpec("GL Description", "text", required=False),
        "agency": FieldSpec("Agency Name", "text", required=False),
        "advertiser": FieldSpec("Adv Name", "text", required=False),
        "currency": FieldSpec("Currency", "text", required=False),
        "invoice_type": FieldSpec("Invoice Type", "text", required=False),
        "bill_no": FieldSpec("Bill no", "id_text", required=False),
        "comm_type": FieldSpec("Comm Type Name", "text", required=False),
        "source_channel": FieldSpec("Source Channel", "text", required=False),
        "rate_type": FieldSpec("Rate/UOM ID", "text", required=False),
        "er_net_paise": FieldSpec("ER Net Amount", "hundredths", required=False),
        # Stage 2 (EMSIS vs SAP) only; display-only for stage 1, so its results do not change.
        "profit_center": FieldSpec("Profit Center", "text", required=False),
        "internal_order": FieldSpec("Internal Order", "id_text", required=False),
        "io_desc": FieldSpec("Internal order Desc", "text", required=False),
    },
)

# SAP revenue line items ("Rev Dump"), the stage 2 counterpart of the Final EMSIS. Revenue is negative
# (credit). The dump can hold several fiscal periods (e.g. 2026/01 to 2026/04 = Apr to Jul).
SAP_REV = SourceSpec(
    code="sap_revenue",
    label="SAP revenue dump",
    fields={
        "period": FieldSpec("Year/Month", "text"),
        "amount_paise": FieldSpec("Local Crcy Amt", "hundredths", aliases=("Amt in loc.cur.", "Amount in LC")),
        "profit_center": FieldSpec("Profit Ctr", "text"),
        "doc_type": FieldSpec("Type", "text"),
        "header_text": FieldSpec("Document Header Text", "text"),
        "document_no": FieldSpec("DocumentNo", "id_text"),
        "order": FieldSpec("Order", "id_text"),
        "account": FieldSpec("Account", "id_text", required=False),
        "description": FieldSpec("Description", "text", required=False),
        "gl_text": FieldSpec("G/L Acct Long Text", "text", required=False),
        "business_area": FieldSpec("BusA", "text", required=False),
        "text": FieldSpec("Text", "text", required=False),
        "cost_center": FieldSpec("Cost Ctr", "text", required=False),
        "posting_date": FieldSpec("Pstng Date", "date", required=False),
        "user_name": FieldSpec("User Name", "text", required=False),
    },
)

SOURCES = {OBR.code: OBR, EMSIS.code: EMSIS}

# Fields the rules screen may filter on, with friendly names.
RULE_FIELDS = {
    "deal_group": "Deal type Group",
    "gl_account": "GL Account",
    "channel_id": "Channel ID (playing)",
    "source_channel": "Sourcing station (Source Channel)",
    "channel_name": "Channel name",
    "deal_type": "Deal type Name",
    "comm_type": "Comm / Commercial type Name",
    "currency": "Currency",
    "agency": "Agency name",
}
