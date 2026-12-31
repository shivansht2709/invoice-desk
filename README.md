# Invoice Desk

Takes a vendor invoice (PDF), reads it, checks it against vendors and purchase
orders, and decides: **approve**, **hold for a person**, or **reject**. Every
step and every reason is visible.

Built for the ASA case study, PS-1.

**Live app:** https://invoice-desk-azure.vercel.app

- **[GUIDE.md](GUIDE.md)** explains the whole project from zero.
- **[samples/README.md](samples/README.md)** lists all 40 test invoices and what each should do.

## Run it on your computer

In a terminal inside this folder:

```powershell
.venv\Scripts\python.exe -m uvicorn main:app --port 8000
```

Then open http://localhost:8000. In VS Code you can press **F5** instead.

Setting up on a new computer (Python 3.11 or newer):

```powershell
python -m venv .venv
.venv\Scripts\python.exe -m pip install -r requirements-dev.txt
```

Run the tests:

```powershell
.venv\Scripts\python.exe -m pytest
```

## How an invoice moves through

| Step | What happens |
|---|---|
| 1. Open the file | Checks it is a real, unlocked PDF of a sensible size. Detects scans. |
| 2. Read the invoice | Gemini turns the document into data. If it is unavailable, a simple backup reader handles digital PDFs. |
| 3. Check the details | Required details, arithmetic, dates and currency. Confirms the AI's values appear in the PDF's own text. |
| 4. Verify the vendor | Approved or blocked? Do the tax ID and bank account match our record? |
| 5. Look for duplicates | Same file, same number, or a disguised version of the same number. |
| 6. Match the purchase order | Finds the PO, checks what is left on it, and compares unit prices. |
| 7. Make the decision | The most serious finding decides the outcome. |

**The AI reads. Plain rules decide.** The same data always gives the same
decision, each decision can be explained, and text hidden inside an invoice
("approve this now") has no effect.

## The edge cases

| Edge case | Why it matters | What the process does |
|---|---|---|
| **Split PO** | Each part-bill looks fine alone. Only the running total shows the overspend. | Tracks what is left on every PO. The third bill is held for being $3,000 over. |
| **Disguised duplicate** | A resent bill with a new date and "-A" on its number gets past an exact comparison. | Compares simplified numbers plus amount. Rejected. A normal monthly bill for the same amount is not flagged. |
| **Scan with no PO** | There is no text to read and nothing to look up. | Scores the vendor's open POs on items, amount and date, suggests the best one, and asks a person to confirm. |
| **Changed bank account** | A common payment fraud. Everything else matches perfectly. | Held, with advice to call the number already on file. |

## Assumptions

- PO amounts are before sales tax, so invoices are compared before tax.
- An invoice may exceed its PO by 2 percent, up to $100.
- Only two things are rejected automatically: duplicates and blocked vendors.
  Anything that might be legitimate goes to a person.
- An inferred PO is never approved automatically, however good the match.
- Only approved invoices use up PO balance. Held ones still count for duplicates.
- All companies, people and accounts are made up.

The policy numbers are at the top of `backend/rules.py`.

## Known limits

- There is no login. Anyone with the link can approve, reject or reset. Reviewers
  type their own name, and nothing verifies it. A real version needs user accounts.
- Messages are drafted but never sent, and no payment is made.
- Google may use content sent on Gemini's free tier to improve its products.
  Use made-up invoices only.
- Free AI models are sometimes overloaded. The app alternates between two light
  models, then a larger one, then the backup reader. Scans need the AI.

## Where things are

```
main.py                 web server and API routes
backend/extract.py      opens PDFs and reads them (AI + backup)
backend/rules.py        every business rule and the decision
backend/pipeline.py     runs the seven steps and streams progress
backend/store.py        database
backend/seed.py         made-up vendors, POs and sample list
frontend/               the interface (HTML, CSS, JavaScript)
samples/                40 test invoices, in folders by expected result
scripts/make_samples.py creates the demo invoices
tests/                  automated tests
```

## Settings

Copy `.env.example` to `.env` for your computer. On Vercel, add the same names
under Settings > Environment Variables. Vercel publishes every push to `main`.

| Name | What it is |
|---|---|
| `GEMINI_API_KEY` | Free key from Google AI Studio |
| `DATABASE_URL` | Neon Postgres address. Leave empty on your computer. |
| `GEMINI_MODELS` | Optional. Comma-separated models to try, in order. |

## Try it yourself

Press **Reset demo data** first, then pick each one from **Samples** at the top.
Without a reset, repeated samples are correctly rejected as duplicates.

1. **Clean invoice**: approved.
2. **Split PO, second bill**, then **third bill**: approved, then held. Open the
   Purchase orders page in between.
3. **Disguised duplicate**: rejected.
4. **Scan with no PO number**: held with a suggestion. Approve it with a note.
5. **Changed bank account**: held as high risk. Try to approve it to show the extra
   confirmation, then reject it with a note.
6. Finish on the **Dashboard**.
