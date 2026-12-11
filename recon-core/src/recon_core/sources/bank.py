"""Column map for bank reconciliation: the SAP bank GL line-item dump."""

from recon_core.sources.base import FieldSpec, SourceSpec

SAP_GL = SourceSpec(
    code="sap_gl",
    label="SAP bank GL line items",
    fields={
        "doc_no": FieldSpec("Document Number", "id_text"),
        "gl_account": FieldSpec("G/L Account", "id_text"),
        # The matching date is SAP's Entry Date (the day the entry was keyed in); Posting Date is kept to show.
        "posting_date": FieldSpec("Posting Date", "date"),
        "entry_date": FieldSpec("Entry Date", "date", required=False),
        "amount": FieldSpec("Amount in Local Currency", "hundredths"),
        "assignment": FieldSpec("Assignment", "text"),
        "reference": FieldSpec("Reference", "text", required=False),
        "check_no": FieldSpec("Check Number From", "text", required=False),
        "header_text": FieldSpec("Document Header Text", "text", required=False),
        "text": FieldSpec("Text", "text", required=False),
        "doc_type": FieldSpec("Document Type", "text", required=False),
        "posting_key": FieldSpec("Posting Key", "id_text", required=False),
        "party": FieldSpec("G/L Acct Long Text", "text", required=False),
        "offset_account": FieldSpec("Offsetting Account", "id_text", required=False),
        "clearing_doc": FieldSpec("Clearing Document", "id_text", required=False),
        "business_area": FieldSpec("Business Area", "text", required=False),
        "user": FieldSpec("User Name", "text", required=False),
    },
)

# Bank statements are read through layouts (recon_core.bank.layouts), one per bank export format.
