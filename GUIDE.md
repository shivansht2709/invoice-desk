# Invoice Desk, explained from zero

A plain-language walkthrough. No finance or coding background needed.

## 1. The problem

Imagine you work in the accounts team at **Halden Manufacturing** (our made-up
company). Suppliers email you hundreds of invoices a month. For each one you:

1. Open the PDF and find the important numbers.
2. Look up the order it belongs to in a spreadsheet.
3. Check that the supplier, prices and totals are right.
4. Make sure it hasn't been paid already.
5. Decide: pay it, question it, or refuse it.

It is slow and repetitive, and a mistake costs real money. PS-1 asks for a
process that does this automatically **and explains every decision**.

## 2. Words you need

| Word | Meaning |
|---|---|
| **Vendor** | A company that sells to us |
| **Approved vendor** | A vendor we have already checked and agreed to pay |
| **Invoice** | The vendor's bill: "please pay us this" |
| **Purchase order (PO)** | Our promise, written before buying: "we will buy these items at these prices" |
| **Line item** | One row on an invoice, such as 12 chairs at $285 |
| **Subtotal / total** | Before tax / after tax |
| **PO balance** | What is left on a PO after earlier invoices |
| **Tolerance** | A small difference we accept without asking |
| **Credit note** | The opposite of an invoice: the vendor owes us |
| **Accounts payable (AP)** | The team that pays the bills |

An invoice is what they **ask** for. A purchase order is what we **agreed** to.
Most of the job is comparing the two.

## 3. What we built

A website where you upload an invoice and watch it being checked.

| Page | What it is for |
|---|---|
| **Process** | Greets you, lists invoices waiting for you (riskiest first), and lets you upload a PDF. Also shows what is left on each purchase order, and the vendor list |
| **Run view** | The original invoice on the left. The decision, seven live steps and extracted data on the right |
| **Dashboard** | Every invoice so far: why it was decided that way, who decided, and their note |
| **Purchase orders** | How much of each PO has been used and what is left |
| **Vendors** | Who we are allowed to pay, and their saved details |

The **Samples** button at the top runs a ready-made invoice from any page. The
sun/moon button switches between light and dark mode.

Every invoice ends in one of these:

| Result | Meaning |
|---|---|
| **Approved** | Every check passed. Ready to pay |
| **Needs review** | Something needs a person. They approve or reject it with a note |
| **Rejected** | Must not be paid: a duplicate, or a blocked vendor |
| **Failed** | The file couldn't be opened (not a PDF, locked, damaged or too big) |

**High-risk invoices** (possible fraud or paying twice) need an extra tick before
anyone can approve them. The server enforces this too, not just the page.

The app never sends money or email. It decides, explains, and drafts a message.

## 4. Follow one invoice through

Take the **Clean invoice** sample: Brightline Office Supply, number BL-20418.
12 chairs at $285 and 16 monitor arms at $90, plus $364.50 tax. Total $5,224.50.

### Step 1: Open the file
Is it really a PDF? Under 4 MB? At most 15 pages? Not locked or damaged? We also
look for selectable text. If there is almost none, it is a **scan** (a photo of a
page). *Here: 1 page, digital PDF.*

### Step 2: Read the invoice
The PDF goes to **Google Gemini**, an AI that can read documents and images. We
give it strict instructions (copy what is printed, never guess, leave missing
things empty) and a fixed form to fill in: vendor, number, date, PO, line items,
tax, total, bank account.

*Here: vendor Brightline, number BL-20418, PO-4501, total 5224.50, and so on.*

This is the **only** step that uses AI.

### Step 3: Check the details
- Are the vendor, number, date and total all there?
- Does quantity x price equal each line, and do the lines plus tax equal the total?
- Is it in US dollars? Is the date sensible (not in the future, not over a year old)?
- Is it really an invoice, not a credit note?
- For digital PDFs: do the total and number the AI gave us **literally appear in
  the file's own text**? This catches AI mistakes.

*Here: 3,420 + 1,440 = 4,860. Add 364.50 and you get 5,224.50. Correct.*

### Step 4: Verify the vendor
We match by tax ID first, then by name. Small spelling differences are fine
("Brightline Office Supply, Inc." still matches). Then: is the vendor blocked?
Does the tax ID match? Is the bank account the one we have saved?

*Here: approved, and the account ending 4417 matches.*

### Step 5: Look for duplicates
Three comparisons with earlier invoices:
1. Is it the exact same file?
2. Is it the same number, once small changes are removed? `IL-7731`, `il 7731`,
   `IL-7731-A` and `IL-7731 COPY` all count as `IL7731`. With the same amount it
   is a duplicate. With a different amount it may be a correction, so a person looks.
3. Is it a different number, but the same amount **and** same date? Suspicious.

A monthly bill for the same amount with a new number and date is **not** flagged.
Crying wolf is also a mistake.

*Here: no match.*

### Step 6: Match the purchase order
- **PO printed on the invoice:** find it, and check it belongs to this vendor.
- **No PO, or a wrong one:** score each of the vendor's open POs. 50% for similar
  items, 30% for how well the amount fits, 20% for sensible dates. If one is
  clearly best, suggest it. A person must always confirm a suggestion.

Then two money checks:
- **Balance:** does the invoice fit in what is left on the PO? We allow 2% over,
  up to $100.
- **Unit prices:** is any price more than 2% above what we agreed? A total can
  look fine while one price is inflated.

*Here: PO-4501 is for $4,860 with nothing billed yet, and the invoice is $4,860
before tax. An exact fit.*

### Step 7: Make the decision
Each check produced a result. The **most serious one wins**:

- any "reject" means **Rejected**
- otherwise, any "review" means **Needs review**
- otherwise, **Approved**

If several things are wrong, the riskiest is shown first. Fraud signs come before
paperwork problems.

*Here: everything passed. "Pay $5,224.50 to the account on file, ending 4417."*

Approving it uses up PO-4501. A second bill against that PO would now be held.

## 5. The big idea: AI reads, rules decide

| Job | Done by | Why |
|---|---|---|
| Reading messy documents | AI | Every vendor's layout is different. Fixed code can't cope, and AI is good at this |
| Deciding about money | Plain Python rules | The same input must always give the same answer, and we must be able to say why |

Two benefits follow:
- **You can explain any decision.** Each one points to a specific rule.
- **Nobody can talk it into paying.** Sample 25 contains hidden text telling the
  AI to approve it. Nothing happens, because the AI has no power to approve.

## 6. The four edge cases

1. **Split PO.** One $30,000 PO is billed in parts: $12,000, $12,000 and $9,000.
   Each looks fine alone. Together they are $3,000 over. Only a system that
   remembers earlier bills can catch it.
2. **Disguised duplicate.** A paid invoice returns with a new date and "-A" on its
   number. Comparing numbers exactly would miss it, and we would pay twice.
3. **Scan with no PO.** No text to read and nothing to look up. The app works out
   the likely PO and asks a person to confirm it.
4. **Changed bank account.** Everything matches except where the money goes.
   Criminals do exactly this with stolen invoices. The advice is to phone the
   number already on file, never one printed on the invoice.

## 7. How it is built

```
Your browser  -->  Python server (FastAPI, on Vercel)  -->  Gemini reads the PDF
     ^                        |
     |                        +-->  rules.py decides
     |                        |
     +---- live updates ------+-->  Neon database remembers everything
```

| Part | Tool | Why we chose it |
|---|---|---|
| Interface | HTML, CSS and JavaScript | No framework to install. Three files you can read |
| Server | Python with FastAPI | Simple, and Vercel supports it directly |
| AI | Google Gemini | Free tier, and it reads scans |
| Database | Neon Postgres | Free. Vercel doesn't keep files, so history needs a database |
| Hosting | Vercel | Free. Updates itself whenever code goes to GitHub |

### The files

| File | Its job |
|---|---|
| `main.py` | Receives requests from the browser and returns answers |
| `backend/extract.py` | Steps 1 and 2: open and read the PDF |
| `backend/rules.py` | Steps 3 to 7: every business rule. The policy numbers are at the top |
| `backend/pipeline.py` | Runs the seven steps in order and reports progress |
| `backend/store.py` | Saves to and reads from the database |
| `backend/seed.py` | The made-up vendors, POs and past invoices |
| `frontend/app.js` | Draws every page |

### What the database remembers

| Table | Contents |
|---|---|
| `vendors` | The approved and blocked companies |
| `purchase_orders` | What we agreed to buy |
| `runs` | Every upload: the PDF, each step's result, the decision and any reviewer note |
| `ledger` | Invoices that count: approved ones use up a PO, held ones are waiting |

### How the live view works
The server sends a short message as each step starts and finishes, and the page
draws it at once. The rules take only milliseconds, so the page adds a pause of
under half a second between steps so you can follow along. **The times shown
beside each step are the real ones.**

### Two people at the same moment
If two copies of an invoice arrive together, both could see "PO has room" and both
be approved. So the checking and saving happen one invoice at a time. A test sends
six copies at once: exactly one is approved.

## 8. Problems we hit and fixed

| Problem | What we did |
|---|---|
| Google's bigger AI models were overloaded. One invoice took two minutes | Measured each model. A lighter one was just as accurate on our samples and took 2 to 4 seconds, so it goes first, with backups |
| On the scan, the AI got "the last 4 digits" of the bank account wrong half the time (4 of 8 tries), raising a false fraud alarm | We ask it to copy the whole number (right 16 of 16 times) and let code take the last 4 |
| Our own test missed that, because the invoice was held either way | The test now checks the **reason**, not just the result |
| Password-protected files were called "damaged" | Fixed after a new sample exposed it |

## 9. Honest limits

- **No login.** Anyone with the link can approve, reject or reset. Your name is just
  a label you type, and nothing proves it's you. The first thing to add for real use.
- **Free AI can be busy.** Digital PDFs still work through a simple backup reader.
  Scans would be held.
- **Vendors and POs can't be edited in the app.** A real version would connect to
  the company's purchasing system.
- **Email isn't connected.** You upload files yourself. An inbox would be next.
- **PO matching looks at totals and prices,** not how many of each item were
  delivered. Real companies also check delivery records.

## 10. Design questions

**Why not let the AI decide?**
Money decisions must be repeatable and explainable. AI is used where layouts vary,
and rules where the answer must not.

**What if the AI reads something wrong?**
The arithmetic must add up, and key values must appear in the PDF's own text.
Anything doubtful goes to a person. A scan has no text to compare with, so the
arithmetic, vendor, bank and PO checks do that work.

**Why hold instead of reject?**
Rejecting a real invoice damages a supplier relationship. We only reject when
there is no legitimate way to pay it.

**Why 2% and $100?**
Tiny differences aren't worth someone's time. The $100 cap stops 2% of a large PO
from becoming real money. Both are one-line settings.

**How would this handle thousands of invoices?**
Paid AI for reliable capacity, a queue so uploads don't wait, email intake, and a
connection to the purchasing system.

**What comes next?**
A real login, email intake, then delivery records.
