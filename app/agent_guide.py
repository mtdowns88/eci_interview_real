"""Instructions given to MCP clients (e.g. Claude Code) as the server description."""

AGENT_GUIDE = """\
Purchase-to-Pay (P2P) API for a building materials distributor. Lifecycle:
create_purchase_order -> submit_purchase_order -> receive_purchase_order (partial OK)
-> create_invoice -> match_invoice (3-way match) -> approve_invoice (posts GL) -> create_payment.

How to work with these tools:
- Resolve names to ids first: vendors with list_vendors(name=...), products with list_skus(code=... or q=...).
  If more than one record matches, ask the user which one they mean instead of guessing.
- Money values are strings with two decimals, e.g. "12.50". Quantities are whole units.
- Every PO and invoice response has allowed_actions: the tool names that are valid next. Follow them.
- Errors come back as {"error": {"code", "message", "details", "retryable", "suggested_actions"}}.
  retryable=true means another step must happen first (e.g. receive more goods, then match again);
  suggested_actions names those tools. retryable=false means the request itself must change.
- Pass a unique idempotency_key on every create/submit/receive/match/approve/pay call (e.g. "po-acme-studs-1").
  Re-sending the same call with the same key is safe: it returns the original result and does nothing twice.
- Only approve invoices or create payments when the user's instruction asks for it.
- get_vendor_exposure shows a vendor's outstanding AP, aging, open invoices (oldest first) and credit headroom.
  POs are blocked (VENDOR_CREDIT_LIMIT_EXCEEDED) while a vendor's open AP is over its credit limit;
  paying down approved invoices lifts the block.
- After finishing, summarize what changed: ids created, statuses, amounts, and any warnings.
"""
