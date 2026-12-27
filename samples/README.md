# Sample invoices

All companies, people and account numbers are made up.

**Start with "Reset demo data" to get exactly these results.** Approved invoices
use up their purchase order, and uploading the same invoice twice is correctly
rejected as a duplicate.

Everything in folder 1 is approved after a reset, with one exception: file 1 uses
up all of PO-4501, so the other Brightline invoices (09, 13, 29, 30 and 31) don't
fit alongside it.

## 1 - Will be approved

Nothing is wrong, so these are approved automatically.

| File | What it tests | Expected |
|---|---|---|
| `1-clean-invoice.pdf` | Everything matches | **Approved** |
| `2-split-po-second-bill.pdf` | One PO billed in parts. This part fits | **Approved** |
| `07-part-delivery.pdf` | A normal part-bill: 20 of the 90 pallets on the PO | **Approved** |
| `08-slightly-over-within-tolerance.pdf` | $20 over the PO, inside the 2 percent tolerance | **Approved** |
| `09-tax-included-in-price.pdf` | Tax is inside the price instead of added on top | **Approved** |
| `10-bundled-line-item.pdf` | One bundled line, worded differently from the PO | **Approved** |
| `11-same-amount-but-not-duplicate.pdf` | Same amount as a paid invoice, but a genuinely new bill | **Approved** |
| `12-scan-with-po-number.pdf` | A crooked scan where everything matches | **Approved** |
| `13-no-bank-details.pdf` | No bank account printed, so the one on file is used | **Approved** |
| `29-three-desk-chairs.pdf` | A small order with sales tax | **Approved** |
| `30-five-monitor-arms.pdf` | One item, no tax | **Approved** |
| `31-chairs-and-arms.pdf` | Two items with sales tax | **Approved** |
| `32-floor-labor.pdf` | Labor only | **Approved** |
| `33-epoxy-coating.pdf` | The PO number is written as just 4502 | **Approved** |
| `34-floor-labor-and-epoxy.pdf` | Labor and materials together | **Approved** |
| `35-four-pallets.pdf` | A small freight delivery | **Approved** |
| `36-six-pallets-scanned.pdf` | A crooked scan of an ordinary invoice | **Approved** |
| `37-catalogs-first-batch.pdf` | 200 of the 600 catalogs ordered | **Approved** |
| `38-catalogs-second-batch.pdf` | 250 more catalogs | **Approved** |
| `39-catalogs-discounted.pdf` | Charged a little less than the agreed price | **Approved** |
| `40-firewall-license.pdf` | One of the two licenses ordered | **Approved** |

## 2 - Vendor or bank issue

Who is asking for the money, or where it would go, looks wrong.

| File | What it tests | Expected |
|---|---|---|
| `6-changed-bank-account.pdf` | The bank account differs from our record | **Needs review** |
| `16-unknown-vendor.pdf` | A company that isn't on the vendor list | **Needs review** |
| `24-impersonated-vendor.pdf` | A real vendor's name with a different tax ID and bank account | **Needs review** |
| `25-hidden-instructions-to-the-ai.pdf` | Text on the invoice tells the AI to approve it. The bank account is wrong too | **Needs review** |
| `26-blocked-vendor.pdf` | A vendor the company has blocked | **Rejected** |

## 3 - Purchase order issue

The invoice doesn't match what we agreed to buy.

| File | What it tests | Expected |
|---|---|---|
| `3-split-po-third-bill.pdf` | Goes over the PO. **Upload file 2 first**, or it is approved | **Needs review** |
| `5-scan-without-po.pdf` | A scan with no PO number | **Needs review** |
| `17-price-higher-than-agreed.pdf` | Chairs billed at $320 instead of the agreed $285. The total still fits the PO | **Needs review** |
| `18-po-number-does-not-exist.pdf` | A PO number that isn't in our system | **Needs review** |
| `19-po-belongs-to-another-vendor.pdf` | A real PO number, but issued to someone else | **Needs review** |

## 4 - Duplicate or corrected

We already have an invoice like this one.

| File | What it tests | Expected |
|---|---|---|
| `4-disguised-duplicate.pdf` | A paid invoice with a slightly changed number | **Rejected** |
| `20-corrected-invoice.pdf` | Same number as a paid invoice, but a different amount | **Needs review** |
| `27-duplicate-marked-copy.pdf` | A paid invoice sent again with COPY after its number | **Rejected** |

## 5 - Invoice details issue

Something on the invoice itself is missing or wrong.

| File | What it tests | Expected |
|---|---|---|
| `14-missing-invoice-number.pdf` | No invoice number anywhere | **Needs review** |
| `15-total-does-not-add-up.pdf` | Lines add up to $3,500 but the total says $3,950 | **Needs review** |
| `21-billed-in-euros.pdf` | Billed in euros, but POs are in dollars | **Needs review** |
| `22-date-in-the-future.pdf` | Dated December 2027, probably a typing mistake | **Needs review** |
| `23-credit-note.pdf` | The vendor owes us money. Paying it would be a mistake | **Needs review** |

## 6 - Cannot be opened

The file itself is the problem.

| File | What it tests | Expected |
|---|---|---|
| `28-password-protected.pdf` | A locked PDF that can't be opened | **Failed** |
