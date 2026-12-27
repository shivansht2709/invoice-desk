"""Made-up company data: "Halden Manufacturing", its vendors, POs and past invoices."""

VENDORS = [
    {"id": "V-01", "name": "Brightline Office Supply Inc", "tax_id": "36-4120987",
     "bank_last4": "4417", "status": "approved", "email": "billing@brightline.example"},
    {"id": "V-02", "name": "Cascade Facilities Services LLC", "tax_id": "91-2045518",
     "bank_last4": "8823", "status": "approved", "email": "accounts@cascadefacilities.example"},
    {"id": "V-03", "name": "Ironwood Logistics Corp", "tax_id": "75-3391046",
     "bank_last4": "1096", "status": "approved", "email": "ar@ironwoodlogistics.example"},
    {"id": "V-04", "name": "Harbor Print Co", "tax_id": "04-2876153",
     "bank_last4": "5530", "status": "approved", "email": "hello@harborprint.example"},
    {"id": "V-05", "name": "Meridian IT Services LLC", "tax_id": "20-5567841",
     "bank_last4": "7742", "status": "approved", "email": "billing@meridianit.example"},
    {"id": "V-06", "name": "Quill and Crate Trading LLC", "tax_id": "47-9013326",
     "bank_last4": "2280", "status": "blocked", "email": "sales@quillcrate.example"},
]


def _line(description: str, quantity: float, unit_price: float) -> dict:
    return {"description": description, "quantity": quantity, "unit_price": unit_price}


# Amounts are before sales tax.
PURCHASE_ORDERS = [
    {"number": "PO-4501", "vendor_id": "V-01", "amount": 4860.00, "issued": "2026-11-16", "status": "open",
     "buyer": "Dana Whitfield", "buyer_email": "dana.whitfield@halden.example",
     "lines": [_line("Ergonomic desk chair", 12, 285.00), _line("Adjustable monitor arm", 16, 90.00)]},
    {"number": "PO-4502", "vendor_id": "V-02", "amount": 30000.00, "issued": "2026-09-28", "status": "open",
     "buyer": "Marcus Bell", "buyer_email": "marcus.bell@halden.example",
     "lines": [_line("Floor resurfacing labor, per hour", 300, 70.00), _line("Epoxy coating, per gallon", 150, 60.00)]},
    {"number": "PO-4503", "vendor_id": "V-03", "amount": 22275.00, "issued": "2026-10-05", "status": "open",
     "buyer": "Priya Raman", "buyer_email": "priya.raman@halden.example",
     "lines": [_line("Regional freight, per pallet", 90, 247.50)]},
    {"number": "PO-4504", "vendor_id": "V-04", "amount": 2340.00, "issued": "2026-11-23", "status": "open",
     "buyer": "Dana Whitfield", "buyer_email": "dana.whitfield@halden.example",
     "lines": [_line("Product catalog, 48 pages", 600, 3.90)]},
    {"number": "PO-4505", "vendor_id": "V-04", "amount": 1160.00, "issued": "2026-11-30", "status": "open",
     "buyer": "Marcus Bell", "buyer_email": "marcus.bell@halden.example",
     "lines": [_line("Trade show banner", 8, 145.00)]},
    {"number": "PO-4506", "vendor_id": "V-05", "amount": 8400.00, "issued": "2026-11-09", "status": "open",
     "buyer": "Priya Raman", "buyer_email": "priya.raman@halden.example",
     "lines": [_line("Managed IT support, monthly", 1, 6000.00), _line("Firewall license, annual", 2, 1200.00)]},
]

# Invoices that were paid before this tool existed. They give the duplicate
# and PO balance rules something real to compare against.
PAST_INVOICES = [
    {"vendor_id": "V-02", "invoice_number": "CFS-0881", "invoice_date": "2026-10-30",
     "total": 12000.00, "net": 12000.00, "po_number": "PO-4502"},
    {"vendor_id": "V-03", "invoice_number": "IL-7731", "invoice_date": "2026-11-12",
     "total": 7425.00, "net": 7425.00, "po_number": "PO-4503"},
]

# The one-click demo invoices. The PDFs are made by scripts/make_samples.py.
SAMPLES = [
    {"id": "happy", "file": "1 - Will be approved/1-clean-invoice.pdf", "title": "Clean invoice",
     "story": "Everything matches the purchase order.", "expected": "approve"},
    {"id": "split-ok", "file": "1 - Will be approved/2-split-po-second-bill.pdf", "title": "Split PO, second bill",
     "story": "One PO is billed in parts. This part still fits.", "expected": "approve"},
    {"id": "split-over", "file": "3 - Purchase order issue/3-split-po-third-bill.pdf", "title": "Split PO, third bill",
     "story": "Looks normal alone, but goes over the PO. Run the second bill first.", "expected": "review"},
    {"id": "duplicate", "file": "4 - Duplicate or corrected/4-disguised-duplicate.pdf", "title": "Disguised duplicate",
     "story": "A paid invoice comes back with a new date and a slightly different number.", "expected": "reject"},
    {"id": "scan", "file": "3 - Purchase order issue/5-scan-without-po.pdf", "title": "Scan with no PO number",
     "story": "A crooked scan. The PO has to be worked out from the contents.", "expected": "review"},
    {"id": "bank", "file": "2 - Vendor or bank issue/6-changed-bank-account.pdf", "title": "Changed bank account",
     "story": "The PO matches perfectly, but the money would go somewhere new.", "expected": "review"},
]
