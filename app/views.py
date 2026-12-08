"""Map ORM objects to response schemas (derived fields live here)."""

from typing import Optional

from app import schemas as s
from app.models import SKU, GLEntry, Invoice, InvoiceFlag, Payment, PurchaseOrder, Vendor
from app.services import invoices as inv_svc
from app.services import purchase_orders as po_svc
from app.services.exposure import Exposure


def vendor_out(v: Vendor) -> s.VendorOut:
    return s.VendorOut(
        id=v.id,
        name=v.name,
        payment_terms=v.payment_terms,
        is_active=v.is_active,
        category=s.CategoryOut(
            code=v.category.code, name=v.category.name, expense_account_code=v.category.expense_account_code
        ),
        credit_limit=v.credit_limit,
        created_at=v.created_at,
    )


def sku_out(k: SKU) -> s.SkuOut:
    return s.SkuOut(
        id=k.id,
        code=k.code,
        description=k.description,
        unit_of_measure=k.unit_of_measure,
        default_unit_cost=k.default_unit_cost,
        is_active=k.is_active,
    )


def _po_common(po: PurchaseOrder) -> dict:
    t = po_svc.totals(po)
    return dict(
        id=po.id,
        vendor_id=po.vendor_id,
        vendor_name=po.vendor.name,
        status=po.status,
        created_at=po.created_at,
        submitted_at=po.submitted_at,
        closed_at=po.closed_at,
        totals=s.POTotals(**t.__dict__),
        allowed_actions=po_svc.allowed_actions(po),
    )


def po_summary_out(po: PurchaseOrder) -> s.POSummaryOut:
    return s.POSummaryOut(**_po_common(po))


def po_out(po: PurchaseOrder) -> s.POOut:
    return s.POOut(
        **_po_common(po),
        line_items=[
            s.POLineOut(
                id=l.id,
                line_number=l.line_number,
                sku_id=l.sku_id,
                sku=l.sku_code,
                description=l.description,
                qty_ordered=l.qty_ordered,
                qty_received=l.qty_received,
                qty_outstanding=l.qty_outstanding,
                unit_cost=l.unit_cost,
                line_total=l.line_total,
                received_value=l.received_value,
                receipt_status=po_svc.line_receipt_status(l),
            )
            for l in po.lines
        ],
        receipts=[
            s.ReceiptOut(
                id=r.id,
                received_by=r.received_by,
                received_at=r.received_at,
                notes=r.notes,
                line_items=[s.ReceiptLineOut(po_line_id=rl.po_line_id, qty_received=rl.qty_received) for rl in r.lines],
            )
            for r in po.receipts
        ],
        invoice_ids=[i.id for i in po.invoices],
    )


def gl_entry_out(e: GLEntry) -> s.GLEntryOut:
    return s.GLEntryOut(
        id=e.id,
        journal_id=e.journal_id,
        invoice_id=e.invoice_id,
        payment_id=e.payment_id,
        account_code=e.account_code,
        account_name=e.account.name,
        account_type=e.account.type,
        debit=e.debit,
        credit=e.credit,
        memo=e.memo,
        posted_at=e.posted_at,
    )


def invoice_out(
    inv: Invoice,
    match: Optional[inv_svc.MatchOutcome] = None,
    warnings: Optional[list[dict]] = None,
) -> s.InvoiceOut:
    return s.InvoiceOut(
        id=inv.id,
        vendor_id=inv.vendor_id,
        po_id=inv.po_id,
        invoice_number=inv.invoice_number,
        invoice_date=inv.invoice_date,
        due_date=inv.due_date,
        amount=inv.amount,
        amount_paid=inv.amount_paid,
        balance_due=inv.balance_due,
        status=inv.status,
        match_flags=[s.Warning(**f) for f in inv.match_flags] if inv.match_flags else None,
        matched_at=inv.matched_at,
        approved_at=inv.approved_at,
        paid_at=inv.paid_at,
        created_at=inv.created_at,
        allowed_actions=inv_svc.allowed_actions(inv),
        flags=[s.FlagOut(code=f.code, details=f.details, created_at=f.created_at) for f in inv.active_flags],
        allocations=[
            s.InvoiceAllocationOut(payment_id=a.payment_id, amount=a.amount, payment_date=a.payment.payment_date)
            for a in inv.allocations
        ],
        gl_entries=[gl_entry_out(e) for e in inv.gl_entries],
        match=s.MatchResult(**match.__dict__) if match else None,
        warnings=[s.Warning(**w) for w in (warnings or [])],
    )


def payment_out(p: Payment) -> s.PaymentOut:
    return s.PaymentOut(
        id=p.id,
        vendor_id=p.vendor_id,
        amount=p.amount,
        payment_date=p.payment_date,
        method=p.method,
        reference=p.reference,
        created_at=p.created_at,
        allocations=[
            s.PaymentAllocationOut(
                invoice_id=a.invoice_id,
                amount=a.amount,
                invoice_status=a.invoice.status,
                invoice_balance_due=a.invoice.balance_due,
            )
            for a in p.allocations
        ],
        gl_entries=[gl_entry_out(e) for e in p.gl_entries],
    )


def invoice_flag_out(f: InvoiceFlag) -> s.InvoiceFlagOut:
    return s.InvoiceFlagOut(
        id=f.id,
        invoice_id=f.invoice_id,
        vendor_id=f.vendor_id,
        code=f.code,
        details=f.details,
        created_at=f.created_at,
        resolved_at=f.resolved_at,
        active=f.resolved_at is None,
    )


def exposure_out(e: Exposure) -> s.ExposureOut:
    pos = e.position
    return s.ExposureOut(
        vendor_id=e.vendor.id,
        vendor_name=e.vendor.name,
        as_of=e.as_of,
        open_ap=pos.open_ap,
        open_invoice_count=len(e.invoices),
        ap_control_balance=e.ap_control_balance,
        credit=s.CreditOut(
            credit_limit=pos.credit_limit,
            available_credit=pos.available_credit,
            over_limit=pos.over_limit,
            over_by=pos.over_by,
            utilization_pct=pos.utilization_pct,
        )
        if pos.has_limit
        else None,
        aging=e.aging,
        by_po=[
            s.ExposurePOOut(po_id=p.po_id, po_status=p.po_status, open_ap=p.open_ap, open_invoice_count=p.open_invoice_count)
            for p in e.by_po
        ],
        invoices=[
            s.ExposureInvoiceOut(
                invoice_id=r.invoice.id,
                invoice_number=r.invoice.invoice_number,
                po_id=r.invoice.po_id,
                status=r.invoice.status,
                amount=r.invoice.amount,
                amount_paid=r.invoice.amount_paid,
                balance_due=r.invoice.balance_due,
                invoice_date=r.invoice.invoice_date,
                due_date=r.invoice.due_date,
                days_past_due=r.days_past_due,
                aging_bucket=r.aging_bucket,
                active_flags=[f.code for f in r.invoice.active_flags],
            )
            for r in e.invoices
        ],
        active_flag_count=e.active_flag_count,
    )
