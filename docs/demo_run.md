# P2P API demo run

Server: `http://localhost:8001` · run id `144923`

## 1. List active vendors ✅

**Request** `GET /vendors?is_active=true`

**Response** `200`

```json
{
  "items": [
    {
      "id": 1,
      "name": "ACME Building Supply",
      "payment_terms": "NET30",
      "is_active": true,
      "category": {
        "code": "LUMBER",
        "name": "Lumber & Sheet Goods",
        "expense_account_code": "5100"
      },
      "credit_limit": "5000.00",
      "created_at": "2026-12-07T19:49:14.303594Z"
    },
    {
      "id": 2,
      "name": "Granite Ridge Concrete",
      "payment_terms": "NET60",
      "is_active": true,
      "category": {
        "code": "CONCRETE",
        "name": "Concrete & Masonry",
        "expense_account_code": "5200"
      },
      "credit_limit": "2000.00",
      "created_at": "2026-12-07T19:49:14.303599Z"
    }
  ],
  "total": 2,
  "limit": 50,
  "offset": 0
}
```

## 2. Search SKUs for 'stud' ✅

**Request** `GET /skus?q=stud`

**Response** `200`

```json
{
  "items": [
    {
      "id": 1,
      "code": "SKU-9234",
      "description": "2x4x8 SPF stud",
      "unit_of_measure": "EA",
      "default_unit_cost": "12.50",
      "is_active": true
    }
  ],
  "total": 1,
  "limit": 50,
  "offset": 0
}
```

## 3. Reject PO for inactive vendor ✅

**Request** `POST /purchase-orders`

```json
{
  "vendor_id": 3,
  "line_items": [
    {
      "sku": "SKU-3002",
      "qty_ordered": 10
    }
  ]
}
```

**Response** `422`

```json
{
  "error": {
    "code": "VENDOR_INACTIVE",
    "message": "Vendor 3 (Old Mill Hardware) is inactive and cannot have new purchase orders.",
    "details": {
      "vendor_id": 3
    },
    "retryable": false,
    "suggested_actions": []
  }
}
```

## 4. Create draft PO (50 studs @12.50 + 10 plywood @default) ✅

**Request** `POST /purchase-orders`

```json
{
  "vendor_id": 1,
  "line_items": [
    {
      "sku": "SKU-9234",
      "qty_ordered": 50,
      "unit_cost": "12.50"
    },
    {
      "sku": "SKU-1001",
      "qty_ordered": 10
    }
  ]
}
```

**Response** `201`

```json
{
  "id": 1,
  "vendor_id": 1,
  "vendor_name": "ACME Building Supply",
  "status": "DRAFT",
  "created_at": "2026-12-07T19:49:24.016710Z",
  "submitted_at": null,
  "closed_at": null,
  "totals": {
    "ordered_value": "1105.00",
    "received_value": "0.00",
    "invoiced_value": "0.00",
    "matched_value": "0.00",
    "paid_value": "0.00"
  },
  "allowed_actions": [
    "submit_purchase_order"
  ],
  "line_items": [
    {
      "id": 1,
      "line_number": 1,
      "sku_id": 1,
      "sku": "SKU-9234",
      "description": "2x4x8 SPF stud",
      "qty_ordered": 50,
      "qty_received": 0,
      "qty_outstanding": 50,
      "unit_cost": "12.50",
      "line_total": "625.00",
      "received_value": "0.00",
      "receipt_status": "NONE"
    },
    {
      "id": 2,
      "line_number": 2,
      "sku_id": 2,
      "sku": "SKU-1001",
      "description": "3/4\" CDX plywood 4x8",
      "qty_ordered": 10,
      "qty_received": 0,
      "qty_outstanding": 10,
      "unit_cost": "48.00",
      "line_total": "480.00",
      "received_value": "0.00",
      "receipt_status": "NONE"
    }
  ],
  "receipts": [],
  "invoice_ids": [],
  "warnings": []
}
```

## 5. Reject receipt on a DRAFT PO ✅

**Request** `POST /purchase-orders/1/receive`

```json
{
  "received_by": "jdoe",
  "line_items": [
    {
      "po_line_id": 1,
      "qty_received": 5
    }
  ]
}
```

**Response** `409`

```json
{
  "error": {
    "code": "INVALID_STATE",
    "message": "Cannot receive purchase_order 1 in status DRAFT.",
    "details": {
      "resource": "purchase_order",
      "id": 1,
      "current_status": "DRAFT",
      "allowed_actions": [
        "submit_purchase_order"
      ]
    },
    "retryable": false,
    "suggested_actions": [
      "submit_purchase_order"
    ]
  }
}
```

## 6. Submit PO ✅

**Request** `POST /purchase-orders/1/submit`

**Response** `200`

```json
{
  "id": 1,
  "vendor_id": 1,
  "vendor_name": "ACME Building Supply",
  "status": "SUBMITTED",
  "created_at": "2026-12-07T19:49:24.016710Z",
  "submitted_at": "2026-12-07T19:49:24.026861Z",
  "closed_at": null,
  "totals": {
    "ordered_value": "1105.00",
    "received_value": "0.00",
    "invoiced_value": "0.00",
    "matched_value": "0.00",
    "paid_value": "0.00"
  },
  "allowed_actions": [
    "receive_purchase_order",
    "create_invoice"
  ],
  "line_items": [
    {
      "id": 1,
      "line_number": 1,
      "sku_id": 1,
      "sku": "SKU-9234",
      "description": "2x4x8 SPF stud",
      "qty_ordered": 50,
      "qty_received": 0,
      "qty_outstanding": 50,
      "unit_cost": "12.50",
      "line_total": "625.00",
      "received_value": "0.00",
      "receipt_status": "NONE"
    },
    {
      "id": 2,
      "line_number": 2,
      "sku_id": 2,
      "sku": "SKU-1001",
      "description": "3/4\" CDX plywood 4x8",
      "qty_ordered": 10,
      "qty_received": 0,
      "qty_outstanding": 10,
      "unit_cost": "48.00",
      "line_total": "480.00",
      "received_value": "0.00",
      "receipt_status": "NONE"
    }
  ],
  "receipts": [],
  "invoice_ids": [],
  "warnings": []
}
```

## 7. Reject over-receipt (60 of 50 studs) ✅

**Request** `POST /purchase-orders/1/receive`

```json
{
  "received_by": "jdoe",
  "line_items": [
    {
      "po_line_id": 1,
      "qty_received": 60
    }
  ]
}
```

**Response** `422`

```json
{
  "error": {
    "code": "OVER_RECEIPT",
    "message": "Receipt would exceed ordered quantity; nothing was received.",
    "details": {
      "lines": [
        {
          "po_line_id": 1,
          "sku": "SKU-9234",
          "qty_ordered": 50,
          "qty_already_received": 0,
          "qty_attempted": 60,
          "qty_outstanding": 50
        }
      ]
    },
    "retryable": false,
    "suggested_actions": []
  }
}
```

## 8. Partial receipt: 20 studs ✅

**Request** `POST /purchase-orders/1/receive`

```json
{
  "received_by": "jdoe",
  "line_items": [
    {
      "po_line_id": 1,
      "qty_received": 20
    }
  ]
}
```

**Response** `200`

```json
{
  "id": 1,
  "vendor_id": 1,
  "vendor_name": "ACME Building Supply",
  "status": "PARTIALLY_RECEIVED",
  "created_at": "2026-12-07T19:49:24.016710Z",
  "submitted_at": "2026-12-07T19:49:24.026861Z",
  "closed_at": null,
  "totals": {
    "ordered_value": "1105.00",
    "received_value": "250.00",
    "invoiced_value": "0.00",
    "matched_value": "0.00",
    "paid_value": "0.00"
  },
  "allowed_actions": [
    "receive_purchase_order",
    "create_invoice"
  ],
  "line_items": [
    {
      "id": 1,
      "line_number": 1,
      "sku_id": 1,
      "sku": "SKU-9234",
      "description": "2x4x8 SPF stud",
      "qty_ordered": 50,
      "qty_received": 20,
      "qty_outstanding": 30,
      "unit_cost": "12.50",
      "line_total": "625.00",
      "received_value": "250.00",
      "receipt_status": "PARTIAL"
    },
    {
      "id": 2,
      "line_number": 2,
      "sku_id": 2,
      "sku": "SKU-1001",
      "description": "3/4\" CDX plywood 4x8",
      "qty_ordered": 10,
      "qty_received": 0,
      "qty_outstanding": 10,
      "unit_cost": "48.00",
      "line_total": "480.00",
      "received_value": "0.00",
      "receipt_status": "NONE"
    }
  ],
  "receipts": [
    {
      "id": 1,
      "received_by": "jdoe",
      "received_at": "2026-12-07T19:49:24.031913Z",
      "notes": null,
      "line_items": [
        {
          "po_line_id": 1,
          "qty_received": 20
        }
      ]
    }
  ],
  "invoice_ids": [],
  "warnings": []
}
```

## 9. Create invoice 1 for 300.00 ✅

**Request** `POST /invoices`

```json
{
  "vendor_id": 1,
  "po_id": 1,
  "invoice_number": "INV-144923-1",
  "amount": "300.00"
}
```

**Response** `201`

```json
{
  "id": 1,
  "vendor_id": 1,
  "po_id": 1,
  "invoice_number": "INV-144923-1",
  "invoice_date": "2026-12-07",
  "due_date": "2027-01-06",
  "amount": "300.00",
  "amount_paid": "0.00",
  "balance_due": "300.00",
  "status": "PENDING",
  "match_flags": null,
  "matched_at": null,
  "approved_at": null,
  "paid_at": null,
  "created_at": "2026-12-07T19:49:24.036900Z",
  "allowed_actions": [
    "match_invoice"
  ],
  "flags": [],
  "allocations": [],
  "gl_entries": [],
  "match": null,
  "warnings": []
}
```

## 10. Match fails: 300.00 > 250.00 received (stays PENDING) ✅

**Request** `POST /invoices/1/match`

**Response** `422`

```json
{
  "error": {
    "code": "MATCH_EXCEEDS_RECEIVED_VALUE",
    "message": "Invoice amount 300.00 exceeds available received value 250.00 on purchase order 1. Invoice remains PENDING. Receive more goods, then match again.",
    "details": {
      "invoice_id": 1,
      "po_id": 1,
      "invoice_amount": "300.00",
      "received_value": "250.00",
      "already_matched": "0.00",
      "available_to_match": "250.00",
      "shortfall": "50.00",
      "unreceived_value": "855.00"
    },
    "retryable": true,
    "suggested_actions": [
      "receive_purchase_order",
      "match_invoice"
    ]
  }
}
```

## 11. Reject approval of unmatched invoice ✅

**Request** `POST /invoices/1/approve`

**Response** `422`

```json
{
  "error": {
    "code": "INVOICE_NOT_MATCHED",
    "message": "Invoice 1 is PENDING; only MATCHED invoices can be approved.",
    "details": {
      "invoice_id": 1,
      "current_status": "PENDING",
      "allowed_actions": [
        "match_invoice"
      ]
    },
    "retryable": false,
    "suggested_actions": [
      "match_invoice"
    ]
  }
}
```

## 12. Receive 4 more studs (300.00 received) ✅

**Request** `POST /purchase-orders/1/receive`

```json
{
  "received_by": "jdoe",
  "line_items": [
    {
      "po_line_id": 1,
      "qty_received": 4
    }
  ]
}
```

**Response** `200`

```json
{
  "id": 1,
  "vendor_id": 1,
  "vendor_name": "ACME Building Supply",
  "status": "PARTIALLY_RECEIVED",
  "created_at": "2026-12-07T19:49:24.016710Z",
  "submitted_at": "2026-12-07T19:49:24.026861Z",
  "closed_at": null,
  "totals": {
    "ordered_value": "1105.00",
    "received_value": "300.00",
    "invoiced_value": "300.00",
    "matched_value": "0.00",
    "paid_value": "0.00"
  },
  "allowed_actions": [
    "receive_purchase_order",
    "create_invoice"
  ],
  "line_items": [
    {
      "id": 1,
      "line_number": 1,
      "sku_id": 1,
      "sku": "SKU-9234",
      "description": "2x4x8 SPF stud",
      "qty_ordered": 50,
      "qty_received": 24,
      "qty_outstanding": 26,
      "unit_cost": "12.50",
      "line_total": "625.00",
      "received_value": "300.00",
      "receipt_status": "PARTIAL"
    },
    {
      "id": 2,
      "line_number": 2,
      "sku_id": 2,
      "sku": "SKU-1001",
      "description": "3/4\" CDX plywood 4x8",
      "qty_ordered": 10,
      "qty_received": 0,
      "qty_outstanding": 10,
      "unit_cost": "48.00",
      "line_total": "480.00",
      "received_value": "0.00",
      "receipt_status": "NONE"
    }
  ],
  "receipts": [
    {
      "id": 1,
      "received_by": "jdoe",
      "received_at": "2026-12-07T19:49:24.031913Z",
      "notes": null,
      "line_items": [
        {
          "po_line_id": 1,
          "qty_received": 20
        }
      ]
    },
    {
      "id": 2,
      "received_by": "jdoe",
      "received_at": "2026-12-07T19:49:24.049710Z",
      "notes": null,
      "line_items": [
        {
          "po_line_id": 1,
          "qty_received": 4
        }
      ]
    }
  ],
  "invoice_ids": [
    1
  ],
  "warnings": []
}
```

## 13. Match succeeds, warns PARTIAL_RECEIPT_PENDING ✅

**Request** `POST /invoices/1/match`

**Response** `200`

```json
{
  "id": 1,
  "vendor_id": 1,
  "po_id": 1,
  "invoice_number": "INV-144923-1",
  "invoice_date": "2026-12-07",
  "due_date": "2027-01-06",
  "amount": "300.00",
  "amount_paid": "0.00",
  "balance_due": "300.00",
  "status": "MATCHED",
  "match_flags": [
    {
      "code": "PARTIAL_RECEIPT_PENDING",
      "message": "Purchase order 1 still has unreceived goods worth 805.00.",
      "details": {
        "unreceived_value": "805.00",
        "lines": [
          {
            "po_line_id": 1,
            "sku": "SKU-9234",
            "qty_outstanding": 26
          },
          {
            "po_line_id": 2,
            "sku": "SKU-1001",
            "qty_outstanding": 10
          }
        ]
      }
    }
  ],
  "matched_at": "2026-12-07T19:49:24.053635Z",
  "approved_at": null,
  "paid_at": null,
  "created_at": "2026-12-07T19:49:24.036900Z",
  "allowed_actions": [
    "approve_invoice"
  ],
  "flags": [],
  "allocations": [],
  "gl_entries": [],
  "match": {
    "invoice_amount": "300.00",
    "received_value": "300.00",
    "already_matched": "0.00",
    "available_to_match": "300.00",
    "remaining_after_match": "0.00"
  },
  "warnings": [
    {
      "code": "PARTIAL_RECEIPT_PENDING",
      "message": "Purchase order 1 still has unreceived goods worth 805.00.",
      "details": {
        "unreceived_value": "805.00",
        "lines": [
          {
            "po_line_id": 1,
            "sku": "SKU-9234",
            "qty_outstanding": 26
          },
          {
            "po_line_id": 2,
            "sku": "SKU-1001",
            "qty_outstanding": 10
          }
        ]
      }
    }
  ]
}
```

## 14. Approve invoice 1 -> Dr 5100 Expense / Cr 2000 AP ✅

**Request** `POST /invoices/1/approve`

**Response** `200`

```json
{
  "id": 1,
  "vendor_id": 1,
  "po_id": 1,
  "invoice_number": "INV-144923-1",
  "invoice_date": "2026-12-07",
  "due_date": "2027-01-06",
  "amount": "300.00",
  "amount_paid": "0.00",
  "balance_due": "300.00",
  "status": "APPROVED",
  "match_flags": [
    {
      "code": "PARTIAL_RECEIPT_PENDING",
      "message": "Purchase order 1 still has unreceived goods worth 805.00.",
      "details": {
        "unreceived_value": "805.00",
        "lines": [
          {
            "po_line_id": 1,
            "sku": "SKU-9234",
            "qty_outstanding": 26
          },
          {
            "po_line_id": 2,
            "sku": "SKU-1001",
            "qty_outstanding": 10
          }
        ]
      }
    }
  ],
  "matched_at": "2026-12-07T19:49:24.053635Z",
  "approved_at": "2026-12-07T19:49:24.057557Z",
  "paid_at": null,
  "created_at": "2026-12-07T19:49:24.036900Z",
  "allowed_actions": [
    "create_payment"
  ],
  "flags": [],
  "allocations": [],
  "gl_entries": [
    {
      "id": 1,
      "journal_id": "85f79cb4-3fcc-4129-a3b8-2c5070987fc5",
      "invoice_id": 1,
      "payment_id": null,
      "account_code": "5100",
      "account_name": "Expense - Lumber",
      "account_type": "EXPENSE",
      "debit": "300.00",
      "credit": "0.00",
      "memo": "Invoice INV-144923-1 (PO 1) approved",
      "posted_at": "2026-12-07T19:49:24.056701Z"
    },
    {
      "id": 2,
      "journal_id": "85f79cb4-3fcc-4129-a3b8-2c5070987fc5",
      "invoice_id": 1,
      "payment_id": null,
      "account_code": "2000",
      "account_name": "AP Control",
      "account_type": "LIABILITY",
      "debit": "0.00",
      "credit": "300.00",
      "memo": "Invoice INV-144923-1 (PO 1) approved",
      "posted_at": "2026-12-07T19:49:24.056701Z"
    }
  ],
  "match": null,
  "warnings": []
}
```

## 15. Receive the rest (26 studs, 10 plywood) ✅

**Request** `POST /purchase-orders/1/receive`

```json
{
  "received_by": "jdoe",
  "line_items": [
    {
      "po_line_id": 1,
      "qty_received": 26
    },
    {
      "po_line_id": 2,
      "qty_received": 10
    }
  ]
}
```

**Response** `200`

```json
{
  "id": 1,
  "vendor_id": 1,
  "vendor_name": "ACME Building Supply",
  "status": "RECEIVED",
  "created_at": "2026-12-07T19:49:24.016710Z",
  "submitted_at": "2026-12-07T19:49:24.026861Z",
  "closed_at": null,
  "totals": {
    "ordered_value": "1105.00",
    "received_value": "1105.00",
    "invoiced_value": "300.00",
    "matched_value": "300.00",
    "paid_value": "0.00"
  },
  "allowed_actions": [
    "create_invoice"
  ],
  "line_items": [
    {
      "id": 1,
      "line_number": 1,
      "sku_id": 1,
      "sku": "SKU-9234",
      "description": "2x4x8 SPF stud",
      "qty_ordered": 50,
      "qty_received": 50,
      "qty_outstanding": 0,
      "unit_cost": "12.50",
      "line_total": "625.00",
      "received_value": "625.00",
      "receipt_status": "FULL"
    },
    {
      "id": 2,
      "line_number": 2,
      "sku_id": 2,
      "sku": "SKU-1001",
      "description": "3/4\" CDX plywood 4x8",
      "qty_ordered": 10,
      "qty_received": 10,
      "qty_outstanding": 0,
      "unit_cost": "48.00",
      "line_total": "480.00",
      "received_value": "480.00",
      "receipt_status": "FULL"
    }
  ],
  "receipts": [
    {
      "id": 1,
      "received_by": "jdoe",
      "received_at": "2026-12-07T19:49:24.031913Z",
      "notes": null,
      "line_items": [
        {
          "po_line_id": 1,
          "qty_received": 20
        }
      ]
    },
    {
      "id": 2,
      "received_by": "jdoe",
      "received_at": "2026-12-07T19:49:24.049710Z",
      "notes": null,
      "line_items": [
        {
          "po_line_id": 1,
          "qty_received": 4
        }
      ]
    },
    {
      "id": 3,
      "received_by": "jdoe",
      "received_at": "2026-12-07T19:49:24.061206Z",
      "notes": null,
      "line_items": [
        {
          "po_line_id": 1,
          "qty_received": 26
        },
        {
          "po_line_id": 2,
          "qty_received": 10
        }
      ]
    }
  ],
  "invoice_ids": [
    1
  ],
  "warnings": []
}
```

## 16. Create invoice 2 for remaining 805.00 ✅

**Request** `POST /invoices`

```json
{
  "vendor_id": 1,
  "po_id": 1,
  "invoice_number": "INV-144923-2",
  "amount": "805.00"
}
```

**Response** `201`

```json
{
  "id": 2,
  "vendor_id": 1,
  "po_id": 1,
  "invoice_number": "INV-144923-2",
  "invoice_date": "2026-12-07",
  "due_date": "2027-01-06",
  "amount": "805.00",
  "amount_paid": "0.00",
  "balance_due": "805.00",
  "status": "PENDING",
  "match_flags": null,
  "matched_at": null,
  "approved_at": null,
  "paid_at": null,
  "created_at": "2026-12-07T19:49:24.065340Z",
  "allowed_actions": [
    "match_invoice"
  ],
  "flags": [],
  "allocations": [],
  "gl_entries": [],
  "match": null,
  "warnings": []
}
```

## 17. Match invoice 2 (no warnings) ✅

**Request** `POST /invoices/2/match`

**Response** `200`

```json
{
  "id": 2,
  "vendor_id": 1,
  "po_id": 1,
  "invoice_number": "INV-144923-2",
  "invoice_date": "2026-12-07",
  "due_date": "2027-01-06",
  "amount": "805.00",
  "amount_paid": "0.00",
  "balance_due": "805.00",
  "status": "MATCHED",
  "match_flags": null,
  "matched_at": "2026-12-07T19:49:24.071697Z",
  "approved_at": null,
  "paid_at": null,
  "created_at": "2026-12-07T19:49:24.065340Z",
  "allowed_actions": [
    "approve_invoice"
  ],
  "flags": [],
  "allocations": [],
  "gl_entries": [],
  "match": {
    "invoice_amount": "805.00",
    "received_value": "1105.00",
    "already_matched": "300.00",
    "available_to_match": "805.00",
    "remaining_after_match": "0.00"
  },
  "warnings": []
}
```

## 18. Approve invoice 2 ✅

**Request** `POST /invoices/2/approve`

**Response** `200`

```json
{
  "id": 2,
  "vendor_id": 1,
  "po_id": 1,
  "invoice_number": "INV-144923-2",
  "invoice_date": "2026-12-07",
  "due_date": "2027-01-06",
  "amount": "805.00",
  "amount_paid": "0.00",
  "balance_due": "805.00",
  "status": "APPROVED",
  "match_flags": null,
  "matched_at": "2026-12-07T19:49:24.071697Z",
  "approved_at": "2026-12-07T19:49:24.074746Z",
  "paid_at": null,
  "created_at": "2026-12-07T19:49:24.065340Z",
  "allowed_actions": [
    "create_payment"
  ],
  "flags": [],
  "allocations": [],
  "gl_entries": [
    {
      "id": 3,
      "journal_id": "14c31202-0235-4a94-b104-886900e284f6",
      "invoice_id": 2,
      "payment_id": null,
      "account_code": "5100",
      "account_name": "Expense - Lumber",
      "account_type": "EXPENSE",
      "debit": "805.00",
      "credit": "0.00",
      "memo": "Invoice INV-144923-2 (PO 1) approved",
      "posted_at": "2026-12-07T19:49:24.074238Z"
    },
    {
      "id": 4,
      "journal_id": "14c31202-0235-4a94-b104-886900e284f6",
      "invoice_id": 2,
      "payment_id": null,
      "account_code": "2000",
      "account_name": "AP Control",
      "account_type": "LIABILITY",
      "debit": "0.00",
      "credit": "805.00",
      "memo": "Invoice INV-144923-2 (PO 1) approved",
      "posted_at": "2026-12-07T19:49:24.074238Z"
    }
  ],
  "match": null,
  "warnings": []
}
```

## 19. One payment: inv1 in full, inv2 partial (idempotent) ✅

**Request** `POST /payments` · headers `{'Idempotency-Key': 'pay-144923'}`

```json
{
  "vendor_id": 1,
  "method": "ACH",
  "reference": "ACH-144923",
  "allocations": [
    {
      "invoice_id": 1,
      "amount": "300.00"
    },
    {
      "invoice_id": 2,
      "amount": "400.00"
    }
  ]
}
```

**Response** `201`

```json
{
  "id": 1,
  "vendor_id": 1,
  "amount": "700.00",
  "payment_date": "2026-12-07",
  "method": "ACH",
  "reference": "ACH-144923",
  "created_at": "2026-12-07T19:49:24.079090Z",
  "allocations": [
    {
      "invoice_id": 1,
      "amount": "300.00",
      "invoice_status": "PAID",
      "invoice_balance_due": "0.00"
    },
    {
      "invoice_id": 2,
      "amount": "400.00",
      "invoice_status": "PARTIALLY_PAID",
      "invoice_balance_due": "405.00"
    }
  ],
  "gl_entries": [
    {
      "id": 5,
      "journal_id": "e7963881-f3bb-4cec-af46-120105a12ad3",
      "invoice_id": 1,
      "payment_id": 1,
      "account_code": "2000",
      "account_name": "AP Control",
      "account_type": "LIABILITY",
      "debit": "300.00",
      "credit": "0.00",
      "memo": "Payment 1 applied to invoice INV-144923-1",
      "posted_at": "2026-12-07T19:49:24.081638Z"
    },
    {
      "id": 6,
      "journal_id": "e7963881-f3bb-4cec-af46-120105a12ad3",
      "invoice_id": 1,
      "payment_id": 1,
      "account_code": "1000",
      "account_name": "Cash",
      "account_type": "ASSET",
      "debit": "0.00",
      "credit": "300.00",
      "memo": "Payment 1 applied to invoice INV-144923-1",
      "posted_at": "2026-12-07T19:49:24.081638Z"
    },
    {
      "id": 7,
      "journal_id": "e7963881-f3bb-4cec-af46-120105a12ad3",
      "invoice_id": 2,
      "payment_id": 1,
      "account_code": "2000",
      "account_name": "AP Control",
      "account_type": "LIABILITY",
      "debit": "400.00",
      "credit": "0.00",
      "memo": "Payment 1 applied to invoice INV-144923-2",
      "posted_at": "2026-12-07T19:49:24.081638Z"
    },
    {
      "id": 8,
      "journal_id": "e7963881-f3bb-4cec-af46-120105a12ad3",
      "invoice_id": 2,
      "payment_id": 1,
      "account_code": "1000",
      "account_name": "Cash",
      "account_type": "ASSET",
      "debit": "0.00",
      "credit": "400.00",
      "memo": "Payment 1 applied to invoice INV-144923-2",
      "posted_at": "2026-12-07T19:49:24.081638Z"
    }
  ]
}
```

## 20. Replay same Idempotency-Key -> same response, no new payment ✅

**Request** `POST /payments` · headers `{'Idempotency-Key': 'pay-144923'}`

```json
{
  "vendor_id": 1,
  "method": "ACH",
  "reference": "ACH-144923",
  "allocations": [
    {
      "invoice_id": 1,
      "amount": "300.00"
    },
    {
      "invoice_id": 2,
      "amount": "400.00"
    }
  ]
}
```

**Response** `201` · `Idempotent-Replayed: true`

```json
{
  "id": 1,
  "vendor_id": 1,
  "amount": "700.00",
  "payment_date": "2026-12-07",
  "method": "ACH",
  "reference": "ACH-144923",
  "created_at": "2026-12-07T19:49:24.079090Z",
  "allocations": [
    {
      "invoice_id": 1,
      "amount": "300.00",
      "invoice_status": "PAID",
      "invoice_balance_due": "0.00"
    },
    {
      "invoice_id": 2,
      "amount": "400.00",
      "invoice_status": "PARTIALLY_PAID",
      "invoice_balance_due": "405.00"
    }
  ],
  "gl_entries": [
    {
      "id": 5,
      "journal_id": "e7963881-f3bb-4cec-af46-120105a12ad3",
      "invoice_id": 1,
      "payment_id": 1,
      "account_code": "2000",
      "account_name": "AP Control",
      "account_type": "LIABILITY",
      "debit": "300.00",
      "credit": "0.00",
      "memo": "Payment 1 applied to invoice INV-144923-1",
      "posted_at": "2026-12-07T19:49:24.081638Z"
    },
    {
      "id": 6,
      "journal_id": "e7963881-f3bb-4cec-af46-120105a12ad3",
      "invoice_id": 1,
      "payment_id": 1,
      "account_code": "1000",
      "account_name": "Cash",
      "account_type": "ASSET",
      "debit": "0.00",
      "credit": "300.00",
      "memo": "Payment 1 applied to invoice INV-144923-1",
      "posted_at": "2026-12-07T19:49:24.081638Z"
    },
    {
      "id": 7,
      "journal_id": "e7963881-f3bb-4cec-af46-120105a12ad3",
      "invoice_id": 2,
      "payment_id": 1,
      "account_code": "2000",
      "account_name": "AP Control",
      "account_type": "LIABILITY",
      "debit": "400.00",
      "credit": "0.00",
      "memo": "Payment 1 applied to invoice INV-144923-2",
      "posted_at": "2026-12-07T19:49:24.081638Z"
    },
    {
      "id": 8,
      "journal_id": "e7963881-f3bb-4cec-af46-120105a12ad3",
      "invoice_id": 2,
      "payment_id": 1,
      "account_code": "1000",
      "account_name": "Cash",
      "account_type": "ASSET",
      "debit": "0.00",
      "credit": "400.00",
      "memo": "Payment 1 applied to invoice INV-144923-2",
      "posted_at": "2026-12-07T19:49:24.081638Z"
    }
  ]
}
```

## 21. Reject overpayment (500.00 > 405.00 due) ✅

**Request** `POST /payments`

```json
{
  "vendor_id": 1,
  "allocations": [
    {
      "invoice_id": 2,
      "amount": "500.00"
    }
  ]
}
```

**Response** `422`

```json
{
  "error": {
    "code": "OVERPAYMENT",
    "message": "Allocation exceeds the invoice balance due.",
    "details": {
      "invoices": [
        {
          "invoice_id": 2,
          "amount": "500.00",
          "balance_due": "405.00"
        }
      ]
    },
    "retryable": false,
    "suggested_actions": []
  }
}
```

## 22. Pay remaining 405.00 on invoice 2 ✅

**Request** `POST /payments`

```json
{
  "vendor_id": 1,
  "allocations": [
    {
      "invoice_id": 2,
      "amount": "405.00"
    }
  ]
}
```

**Response** `201`

```json
{
  "id": 2,
  "vendor_id": 1,
  "amount": "405.00",
  "payment_date": "2026-12-07",
  "method": "ACH",
  "reference": null,
  "created_at": "2026-12-07T19:49:24.090327Z",
  "allocations": [
    {
      "invoice_id": 2,
      "amount": "405.00",
      "invoice_status": "PAID",
      "invoice_balance_due": "0.00"
    }
  ],
  "gl_entries": [
    {
      "id": 9,
      "journal_id": "45dd938f-c2e5-463b-8fbf-7416c0762f58",
      "invoice_id": 2,
      "payment_id": 2,
      "account_code": "2000",
      "account_name": "AP Control",
      "account_type": "LIABILITY",
      "debit": "405.00",
      "credit": "0.00",
      "memo": "Payment 2 applied to invoice INV-144923-2",
      "posted_at": "2026-12-07T19:49:24.091713Z"
    },
    {
      "id": 10,
      "journal_id": "45dd938f-c2e5-463b-8fbf-7416c0762f58",
      "invoice_id": 2,
      "payment_id": 2,
      "account_code": "1000",
      "account_name": "Cash",
      "account_type": "ASSET",
      "debit": "0.00",
      "credit": "405.00",
      "memo": "Payment 2 applied to invoice INV-144923-2",
      "posted_at": "2026-12-07T19:49:24.091713Z"
    }
  ]
}
```

## 23. PO detail: auto-CLOSED, totals per line ✅

**Request** `GET /purchase-orders/1`

**Response** `200`

```json
{
  "id": 1,
  "vendor_id": 1,
  "vendor_name": "ACME Building Supply",
  "status": "CLOSED",
  "created_at": "2026-12-07T19:49:24.016710Z",
  "submitted_at": "2026-12-07T19:49:24.026861Z",
  "closed_at": "2026-12-07T19:49:24.092687Z",
  "totals": {
    "ordered_value": "1105.00",
    "received_value": "1105.00",
    "invoiced_value": "1105.00",
    "matched_value": "1105.00",
    "paid_value": "1105.00"
  },
  "allowed_actions": [],
  "line_items": [
    {
      "id": 1,
      "line_number": 1,
      "sku_id": 1,
      "sku": "SKU-9234",
      "description": "2x4x8 SPF stud",
      "qty_ordered": 50,
      "qty_received": 50,
      "qty_outstanding": 0,
      "unit_cost": "12.50",
      "line_total": "625.00",
      "received_value": "625.00",
      "receipt_status": "FULL"
    },
    {
      "id": 2,
      "line_number": 2,
      "sku_id": 2,
      "sku": "SKU-1001",
      "description": "3/4\" CDX plywood 4x8",
      "qty_ordered": 10,
      "qty_received": 10,
      "qty_outstanding": 0,
      "unit_cost": "48.00",
      "line_total": "480.00",
      "received_value": "480.00",
      "receipt_status": "FULL"
    }
  ],
  "receipts": [
    {
      "id": 1,
      "received_by": "jdoe",
      "received_at": "2026-12-07T19:49:24.031913Z",
      "notes": null,
      "line_items": [
        {
          "po_line_id": 1,
          "qty_received": 20
        }
      ]
    },
    {
      "id": 2,
      "received_by": "jdoe",
      "received_at": "2026-12-07T19:49:24.049710Z",
      "notes": null,
      "line_items": [
        {
          "po_line_id": 1,
          "qty_received": 4
        }
      ]
    },
    {
      "id": 3,
      "received_by": "jdoe",
      "received_at": "2026-12-07T19:49:24.061206Z",
      "notes": null,
      "line_items": [
        {
          "po_line_id": 1,
          "qty_received": 26
        },
        {
          "po_line_id": 2,
          "qty_received": 10
        }
      ]
    }
  ],
  "invoice_ids": [
    1,
    2
  ],
  "warnings": []
}
```

## 24. Payments for invoice 2 ✅

**Request** `GET /payments?invoice_id=2`

**Response** `200`

```json
{
  "items": [
    {
      "id": 1,
      "vendor_id": 1,
      "amount": "700.00",
      "payment_date": "2026-12-07",
      "method": "ACH",
      "reference": "ACH-144923",
      "created_at": "2026-12-07T19:49:24.079090Z",
      "allocations": [
        {
          "invoice_id": 1,
          "amount": "300.00",
          "invoice_status": "PAID",
          "invoice_balance_due": "0.00"
        },
        {
          "invoice_id": 2,
          "amount": "400.00",
          "invoice_status": "PAID",
          "invoice_balance_due": "0.00"
        }
      ],
      "gl_entries": [
        {
          "id": 5,
          "journal_id": "e7963881-f3bb-4cec-af46-120105a12ad3",
          "invoice_id": 1,
          "payment_id": 1,
          "account_code": "2000",
          "account_name": "AP Control",
          "account_type": "LIABILITY",
          "debit": "300.00",
          "credit": "0.00",
          "memo": "Payment 1 applied to invoice INV-144923-1",
          "posted_at": "2026-12-07T19:49:24.081638Z"
        },
        {
          "id": 6,
          "journal_id": "e7963881-f3bb-4cec-af46-120105a12ad3",
          "invoice_id": 1,
          "payment_id": 1,
          "account_code": "1000",
          "account_name": "Cash",
          "account_type": "ASSET",
          "debit": "0.00",
          "credit": "300.00",
          "memo": "Payment 1 applied to invoice INV-144923-1",
          "posted_at": "2026-12-07T19:49:24.081638Z"
        },
        {
          "id": 7,
          "journal_id": "e7963881-f3bb-4cec-af46-120105a12ad3",
          "invoice_id": 2,
          "payment_id": 1,
          "account_code": "2000",
          "account_name": "AP Control",
          "account_type": "LIABILITY",
          "debit": "400.00",
          "credit": "0.00",
          "memo": "Payment 1 applied to invoice INV-144923-2",
          "posted_at": "2026-12-07T19:49:24.081638Z"
        },
        {
          "id": 8,
          "journal_id": "e7963881-f3bb-4cec-af46-120105a12ad3",
          "invoice_id": 2,
          "payment_id": 1,
          "account_code": "1000",
          "account_name": "Cash",
          "account_type": "ASSET",
          "debit": "0.00",
          "credit": "400.00",
          "memo": "Payment 1 applied to invoice INV-144923-2",
          "posted_at": "2026-12-07T19:49:24.081638Z"
        }
      ]
    },
    {
      "id": 2,
      "vendor_id": 1,
      "amount": "405.00",
      "payment_date": "2026-12-07",
      "method": "ACH",
      "reference": null,
      "created_at": "2026-12-07T19:49:24.090327Z",
      "allocations": [
        {
          "invoice_id": 2,
          "amount": "405.00",
          "invoice_status": "PAID",
          "invoice_balance_due": "0.00"
        }
      ],
      "gl_entries": [
        {
          "id": 9,
          "journal_id": "45dd938f-c2e5-463b-8fbf-7416c0762f58",
          "invoice_id": 2,
          "payment_id": 2,
          "account_code": "2000",
          "account_name": "AP Control",
          "account_type": "LIABILITY",
          "debit": "405.00",
          "credit": "0.00",
          "memo": "Payment 2 applied to invoice INV-144923-2",
          "posted_at": "2026-12-07T19:49:24.091713Z"
        },
        {
          "id": 10,
          "journal_id": "45dd938f-c2e5-463b-8fbf-7416c0762f58",
          "invoice_id": 2,
          "payment_id": 2,
          "account_code": "1000",
          "account_name": "Cash",
          "account_type": "ASSET",
          "debit": "0.00",
          "credit": "405.00",
          "memo": "Payment 2 applied to invoice INV-144923-2",
          "posted_at": "2026-12-07T19:49:24.091713Z"
        }
      ]
    }
  ],
  "total": 2,
  "limit": 50,
  "offset": 0
}
```

## 25. AP Control GL entries for this run's invoices ✅

**Request** `GET /gl-entries?account_code=2000&invoice_id=2`

**Response** `200`

```json
{
  "items": [
    {
      "id": 4,
      "journal_id": "14c31202-0235-4a94-b104-886900e284f6",
      "invoice_id": 2,
      "payment_id": null,
      "account_code": "2000",
      "account_name": "AP Control",
      "account_type": "LIABILITY",
      "debit": "0.00",
      "credit": "805.00",
      "memo": "Invoice INV-144923-2 (PO 1) approved",
      "posted_at": "2026-12-07T19:49:24.074238Z"
    },
    {
      "id": 7,
      "journal_id": "e7963881-f3bb-4cec-af46-120105a12ad3",
      "invoice_id": 2,
      "payment_id": 1,
      "account_code": "2000",
      "account_name": "AP Control",
      "account_type": "LIABILITY",
      "debit": "400.00",
      "credit": "0.00",
      "memo": "Payment 1 applied to invoice INV-144923-2",
      "posted_at": "2026-12-07T19:49:24.081638Z"
    },
    {
      "id": 9,
      "journal_id": "45dd938f-c2e5-463b-8fbf-7416c0762f58",
      "invoice_id": 2,
      "payment_id": 2,
      "account_code": "2000",
      "account_name": "AP Control",
      "account_type": "LIABILITY",
      "debit": "405.00",
      "credit": "0.00",
      "memo": "Payment 2 applied to invoice INV-144923-2",
      "posted_at": "2026-12-07T19:49:24.091713Z"
    }
  ],
  "total": 3,
  "limit": 50,
  "offset": 0
}
```
