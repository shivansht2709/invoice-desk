// Invoice Desk frontend. No framework and no build step.
//
// Pages:  #/            what is waiting, upload an invoice, what is left on each PO
//         #/run/<id>    one invoice, live or from history
//         #/dashboard   every run
//         #/orders      purchase orders and what is left on them
//         #/vendors     who the company is allowed to pay

const view = document.querySelector("#view");
let currentPage = 0; // goes up on every navigation, so old requests can't draw over a new page

// ------------------------------------------------------------ helpers

// Invoice contents come from strangers. Escape everything before it becomes HTML.
const h = (value) =>
  String(value ?? "").replace(/[&<>"']/g, (c) => `&#${c.charCodeAt(0)};`);

const money = (value) =>
  value == null ? "Unknown" : Number(value).toLocaleString("en-US", { style: "currency", currency: "USD" });

const when = (iso) =>
  new Date(iso).toLocaleString("en-US", { month: "short", day: "numeric", hour: "numeric", minute: "2-digit" });

const day = (iso) =>
  iso ? new Date(`${iso}T12:00:00`).toLocaleDateString("en-US", { month: "short", day: "numeric", year: "numeric" }) : null;

const duration = (ms) => (ms < 1 ? "<1 ms" : ms < 1000 ? `${ms} ms` : `${(ms / 1000).toFixed(1)} s`);

const wait = (ms) => new Promise((done) => setTimeout(done, ms));

const svg = (path) =>
  `<svg viewBox="0 0 16 16" width="14" height="14" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">${path}</svg>`;
const ICON = {
  pass: svg('<path d="M3 8.5l3.2 3.2L13 4.8"/>'),
  review: svg('<path d="M8 3v6M8 12.6v.1"/>'),
  reject: svg('<path d="M4 4l8 8M12 4l-8 8"/>'),
  info: svg('<path d="M8 7.5V13M8 3.4v.1"/>'),
  wait: svg('<path d="M3 8h.1M8 8h.1M13 8h.1"/>'),
};

const STATUS = {
  approved: ["pass", "Approved"],
  held: ["review", "Needs review"],
  rejected: ["reject", "Rejected"],
  failed: ["", "Failed"],
  processing: ["", "Processing"],
};
const tag = (status) => {
  const [tone, label] = STATUS[status] ?? ["", status];
  return `<span class="tag ${tone}">${ICON[tone] ?? ICON.wait}${h(label)}</span>`;
};

function toast(message) {
  const box = document.querySelector("#toast");
  box.textContent = message;
  box.classList.add("show");
  clearTimeout(toast.timer);
  toast.timer = setTimeout(() => box.classList.remove("show"), 4000);
}

async function readError(response) {
  try {
    const { detail } = await response.json();
    if (typeof detail === "string") return detail;
    if (Array.isArray(detail)) return detail[0].msg.replace(/^Value error, /, "");
  } catch {}
  return response.status === 413
    ? "The file is larger than 4 MB. Please upload a smaller PDF."
    : `The server had a problem (${response.status}). Please try again.`;
}

async function request(path, options) {
  let response;
  try {
    response = await fetch(path, options);
  } catch {
    throw new Error("Can't reach the server. Check your connection and try again.");
  }
  if (!response.ok) throw new Error(await readError(response));
  return response;
}
const api = async (path, options) => (await request(path, options)).json();
const postJson = (path, body) =>
  api(path, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) });

// ------------------------------------------------------------ who is using the app

// The name lives in this browser only. It labels decisions. It is not a login.
const person = {
  get: () => { try { return localStorage.getItem("name") || ""; } catch { return ""; } },
  set: (name) => { try { localStorage.setItem("name", name); } catch {} showPerson(); },
  asked: () => { try { return localStorage.getItem("name") !== null; } catch { return true; } },
};
const firstName = () => person.get().split(/\s+/)[0];

function showPerson() {
  const name = person.get();
  const button = document.querySelector("#person");
  button.innerHTML = name ? `<span class="initial" aria-hidden="true">${h([...name][0].toUpperCase())}</span><span class="wide">${h(firstName())}</span>`
    : '<span class="initial" aria-hidden="true">+</span><span class="wide">Add your name</span>';
  button.setAttribute("aria-label", name ? `${name}. Change your name` : "Add your name");
}

const nameDialog = document.querySelector("#name-dialog");
function askName() {
  nameDialog.querySelector("input").value = person.get();
  nameDialog.returnValue = "";
  nameDialog.showModal();
}
document.querySelector("#person").addEventListener("click", askName);
nameDialog.addEventListener("close", () => {
  const typed = nameDialog.querySelector("input").value.trim();
  if (nameDialog.returnValue === "save" && typed) person.set(typed);
  else if (!person.asked()) person.set(""); // asked once, so don't ask again
  const field = document.querySelector("#reviewer");
  if (field) field.value = person.get();
  const title = document.querySelector("#greeting");
  if (title) title.textContent = greeting();
});

function greeting() {
  const hour = new Date().getHours();
  const time = hour < 12 ? "Good morning" : hour < 18 ? "Good afternoon" : "Good evening";
  return firstName() ? `${time}, ${firstName()}` : time;
}

// Riskiest first, then the largest amount.
const waitingFirst = (runs) => runs.filter((r) => r.status === "held")
  .sort((a, b) => (b.high_risk ?? 0) - (a.high_risk ?? 0) || (b.total ?? 0) - (a.total ?? 0));

const highRisk = `<span class="tag reject">${ICON.review}High risk</span>`;

function waitingList(waiting) {
  if (!waiting.length) return "";
  const shown = waiting.slice(0, 3);
  return `<section class="card waiting"><div class="between"><h2>Waiting for you</h2>
      ${waiting.length > shown.length ? `<a href="#/dashboard/held">See all ${waiting.length}</a>` : ""}</div>
    ${shown.map((r) => `<a class="waiting-row" href="#/run/${h(r.id)}">
      <span><b>${h(r.headline)}</b><br><span class="soft">${h(r.vendor ?? "Unknown vendor")}, ${h(r.invoice_number ?? r.filename)}</span></span>
      ${r.high_risk ? highRisk : ""}<b class="num">${r.total == null ? "" : money(r.total)}</b></a>`).join("")}
  </section>`;
}

// ------------------------------------------------------------ light and dark

const themeButton = document.querySelector("#theme");
function showTheme() {
  const dark = document.documentElement.dataset.theme === "dark";
  themeButton.setAttribute("aria-label", dark ? "Switch to light mode" : "Switch to dark mode");
  themeButton.title = themeButton.getAttribute("aria-label");
}
themeButton.addEventListener("click", () => {
  const next = document.documentElement.dataset.theme === "dark" ? "light" : "dark";
  document.documentElement.dataset.theme = next;
  try { localStorage.setItem("theme", next); } catch {}
  showTheme();
});

// ------------------------------------------------------------ sample invoices

const samplesDialog = document.querySelector("#samples-dialog");
async function openSamples() {
  samplesDialog.showModal();
  const box = samplesDialog.querySelector("#samples");
  if (box.querySelector(".sample")) return; // already loaded
  try {
    const samples = await api("/api/samples");
    box.innerHTML = samples.map((s) => `
      <button class="sample" type="button" data-id="${h(s.id)}" data-file="${h(s.file.split("/").pop())}">
        <b>${h(s.title)}</b><span class="soft">${h(s.story)}</span></button>`).join("");
  } catch (error) {
    box.innerHTML = `<p class="empty">${h(error.message)}</p>`;
  }
}
samplesDialog.addEventListener("click", (event) => {
  if (event.target === samplesDialog) return samplesDialog.close(); // clicked outside the box
  const button = event.target.closest(".sample");
  if (!button) return;
  samplesDialog.close();
  runLive(`/api/runs/sample/${button.dataset.id}`, { method: "POST" }, button.dataset.file);
});
document.querySelector("#open-samples").addEventListener("click", openSamples);

// ------------------------------------------------------------ process page

const vendorTag = (vendor) => vendor.status === "blocked"
  ? `<span class="tag reject">${ICON.reject}Blocked</span>`
  : `<span class="tag pass">${ICON.pass}Approved</span>`;

function meter(po) {
  return `<div class="meter ${po.remaining < 0 ? "over" : ""}" role="img" aria-label="${money(po.billed)} of ${money(po.amount)} billed"><i style="width:${Math.min(100, (po.billed / po.amount) * 100)}%"></i></div>`;
}
const amountLeft = (po) => (po.remaining < 0 ? `${money(-po.remaining)} over` : `${money(po.remaining)} left`);

function orderList({ purchase_orders: orders, vendors }) {
  const vendorName = Object.fromEntries(vendors.map((v) => [v.id, v.name]));
  return `<div class="panel-head"><h2>Purchase orders</h2><a href="#/orders">See details</a></div>
    ${orders.map((po) => `<a class="order-row" href="#/orders">
      <span><b>${h(po.number)}</b><br><span class="soft small">${h(vendorName[po.vendor_id])}</span></span>
      <span><b class="num">${amountLeft(po)}</b>${meter(po)}</span></a>`).join("")}`;
}

function vendorList({ vendors }) {
  return `<div class="panel-head"><h2>Vendors</h2><a href="#/vendors">See details</a></div>
    <div class="vendor-grid">${vendors.map((v) =>
      `<a href="#/vendors"><b>${h(v.name)}</b>${vendorTag(v)}</a>`).join("")}</div>`;
}

async function homePage(page) {
  view.innerHTML = `
    <h1 id="greeting">${h(greeting())}</h1>
    <p class="lede" id="summary">Upload an invoice to check it against your vendors and purchase orders.</p>
    <div id="waiting"></div>
    <div class="start">
      <div class="upload"><label class="drop" id="drop">
        <input type="file" accept="application/pdf,.pdf" id="file">
        <svg viewBox="0 0 48 48" width="48" height="48" fill="none" stroke="currentColor" stroke-width="2.5" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M27 5H13a4 4 0 0 0-4 4v30a4 4 0 0 0 4 4h22a4 4 0 0 0 4-4V17z"/><path d="M27 5v12h12M24 35V24M19 28.5l5-5 5 5"/></svg>
        <strong>Drop an invoice here, or click to choose</strong>
        <span class="soft">PDF, digital or scanned, up to 4 MB</span>
      </label>
      <p class="soft">No invoice to hand? <button class="link-button" type="button" id="try-sample">Try a sample</button></p></div>
      <section class="card panel" id="home-orders"><p class="empty">Loading purchase orders…</p></section>
    </div>
    <section class="card panel" id="home-vendors" hidden></section>`;
  view.querySelector("#try-sample").addEventListener("click", openSamples);

  const drop = view.querySelector("#drop");
  const input = view.querySelector("#file");
  const send = (file) => {
    if (!file) return;
    if (!/\.pdf$/i.test(file.name) && file.type !== "application/pdf") return toast("Please choose a PDF file.");
    if (file.size > 4 * 1024 * 1024) return toast("That file is larger than 4 MB. Please choose a smaller PDF.");
    const form = new FormData();
    form.append("file", file);
    runLive("/api/runs", { method: "POST", body: form }, file.name);
  };
  input.addEventListener("change", () => send(input.files[0]));
  drop.addEventListener("dragover", (e) => { e.preventDefault(); drop.classList.add("over"); });
  drop.addEventListener("dragleave", () => drop.classList.remove("over"));
  drop.addEventListener("drop", (e) => { e.preventDefault(); drop.classList.remove("over"); send(e.dataTransfer.files[0]); });

  if (!person.asked() && !nameDialog.open) askName();

  // If either of these can't load, uploading must still work.
  const [runs, reference] = await Promise.all(["/api/runs", "/api/reference"].map((path) => api(path).catch(() => null)));
  if (page !== currentPage) return;
  const orders = view.querySelector("#home-orders");
  if (reference) {
    orders.innerHTML = orderList(reference);
    const vendors = view.querySelector("#home-vendors");
    vendors.innerHTML = vendorList(reference);
    vendors.hidden = false;
  } else orders.innerHTML = '<p class="empty">Purchase orders couldn\'t be loaded. You can still upload an invoice.</p>';
  if (runs) {
    const waiting = waitingFirst(runs);
    const risky = waiting.filter((r) => r.high_risk).length;
    view.querySelector("#waiting").innerHTML = waitingList(waiting);
    view.querySelector("#summary").textContent = waiting.length
      ? `${waiting.length} ${waiting.length === 1 ? "invoice needs" : "invoices need"} your decision${risky ? `, ${risky} with high risk` : ""}.`
      : "Nothing is waiting for you. Upload an invoice to check it against your vendors and purchase orders.";
  }
}

// ------------------------------------------------------------ live run

// The server sends one line of JSON per event. Yield each one as it arrives.
async function* readEvents(response) {
  const reader = response.body.pipeThrough(new TextDecoderStream()).getReader();
  let buffer = "";
  while (true) {
    const { value, done } = await reader.read();
    if (done) break;
    buffer += value;
    const lines = buffer.split("\n");
    buffer = lines.pop();
    for (const line of lines) if (line.trim()) yield JSON.parse(line);
  }
}

async function runLive(path, options, filename) {
  const page = ++currentPage;
  setNav("home");
  // Samples can start from any page. Leave that page's address, so its menu link and Back still work.
  if (location.hash.length > 2) history.pushState(null, "", "#/");
  const run = { id: null, filename, status: "processing", data: { stages: [] } };
  let plan = [];
  let running = null;
  let finished = false;
  // The rules take a few milliseconds. Pause briefly between them so each step
  // can be followed by eye. The times shown are the real ones.
  const pace = matchMedia("(prefers-reduced-motion: reduce)").matches ? 0 : 420;
  const draw = () => page === currentPage && drawRun(run, { plan, running, live: true });
  draw();
  scrollTo(0, 0);

  try {
    const response = await request(path, options);
    for await (const event of readEvents(response)) {
      if (event.type === "run") { run.id = event.id; plan = event.stages; }
      if (event.type === "stage_start") { running = event.id; draw(); await wait(pace); }
      if (event.type === "stage_done") { run.data.stages.push(event.stage); running = null; }
      if (event.type === "invoice") run.data.invoice = event.invoice;
      if (event.type === "result") { Object.assign(run, event.run); finished = true; }
      if (event.type === "error") {
        Object.assign(run, { status: "failed", headline: event.message });
        running = null; finished = true;
      }
      draw();
    }
    if (!finished) throw new Error("The connection dropped before the run finished.");
  } catch (error) {
    if (finished) return;
    Object.assign(run, { status: "failed", headline: `${error.message} Check the dashboard, because the run may still have completed.` });
    running = null;
    draw();
  }
  // Give the finished run its own address, so refresh and sharing work.
  if (page === currentPage && run.id) history.replaceState(null, "", `#/run/${run.id}`);
}

// ------------------------------------------------------------ run page

async function runPage(page, id) {
  view.innerHTML = `<p class="soft">Loading…</p>`;
  const run = await api(`/api/runs/${encodeURIComponent(id)}`);
  if (page === currentPage) drawRun(run);
}

function drawRun(run, { plan = [], running = null, live = false } = {}) {
  // Build the frame once, then only refresh the right side. Otherwise the PDF would flicker.
  if (view.dataset.run !== `${currentPage}`) {
    view.dataset.run = currentPage;
    view.innerHTML = `
      <div class="run-head"><div><p class="soft small" id="run-when"></p><h1>${h(run.filename)}</h1></div>
        <a class="button plain" href="#/">Process another</a></div>
      <div class="run"><div class="card paper" id="paper"></div><div class="stack" id="details"></div></div>`;
  }
  const paper = view.querySelector("#paper");
  if (run.id && !paper.firstChild) {
    paper.innerHTML = `<iframe title="Original invoice" src="/api/runs/${h(run.id)}/pdf#toolbar=0&navpanes=0&view=FitH"></iframe>`;
  }
  view.querySelector("#run-when").textContent = run.created_at ? `Processed ${when(run.created_at)}` : "Processing now";

  const { stages = [], invoice, result, review } = run.data;
  const open = new Set([...view.querySelectorAll("details[open]")].map((d) => d.dataset.stage));
  view.querySelector("#details").innerHTML =
    verdict(run, live) +
    (run.status === "held" && result ? reviewForm(run) : "") +
    `<section class="card"><ol class="stages">${stageList(plan, stages, running, open)}</ol></section>` +
    (invoice ? invoiceCard(invoice, run.data) : "") +
    (result?.email && !review ? emailCard(result.email) : "");
  connectForms(run);
}

function verdict(run, live) {
  const { result, review } = run.data;
  if (run.status === "processing") {
    return `<section class="verdict">${tag("processing")}<h2>Working through the checks</h2><p>Each step appears below as it runs.</p></section>`;
  }
  const tone = STATUS[run.status]?.[0] ?? "";
  if (run.status === "failed") {
    return `<section class="verdict">${tag("failed")}<h2>This invoice wasn't processed</h2><p>${h(run.headline)}</p></section>`;
  }
  const others = result.issues.slice(1);
  return `<section class="verdict ${tone} ${live ? "arrive" : ""}" aria-live="polite">
    ${tag(run.status)}
    <h2>${review ? `${review.action === "approve" ? "Approved" : "Rejected"} by ${h(review.by ?? "a reviewer")}` : h(result.headline)}</h2>
    ${review
      ? `<p>“${h(review.note)}”</p><p class="next">${h(review.effect)}</p>
         <p class="held-for"><b>Why it was held: ${h(result.headline)}.</b> ${h(result.reason)}</p>`
      : `<p>${h(result.reason)}</p>
         ${others.length ? `<p style="margin-top:8px">Also flagged: ${others.map((i) => h(i.title.toLowerCase())).join(", ")}.</p>` : ""}
         <p class="next">${h(result.next_step)}</p>`}
  </section>`;
}

function stageList(plan, stages, running, open) {
  const done = new Map(stages.map((s) => [s.id, s]));
  const all = plan.length ? plan : stages;
  return all.map(({ id, title }) => {
    const stage = done.get(id);
    if (!stage) {
      const state = running === id ? "running" : "waiting";
      return `<li class="stage ${state}"><span class="dot"></span><div class="row"><b>${h(title)}</b><span class="sum">${state === "running" ? "Working…" : ""}</span></div></li>`;
    }
    const head = `<b>${h(title)}</b><span class="sum">${h(stage.summary)}</span><span class="ms">${duration(stage.ms)}</span>`;
    const flagged = stage.status !== "pass";
    const body = stage.checks.length
      ? `<details data-stage="${h(id)}" ${flagged || open.has(id) ? "open" : ""}><summary>${head}</summary><ul class="checks">${stage.checks.map((c) =>
          `<li class="${h(c.status)}">${ICON[c.status]}<span><b>${h(c.title)}.</b> ${h(c.detail)}</span></li>`).join("")}</ul></details>`
      : `<div class="row">${head}</div>`;
    return `<li class="stage ${h(stage.status)}"><span class="dot">${ICON[stage.status]}</span>${body}</li>`;
  }).join("");
}

function invoiceCard(invoice, data) {
  const fact = (label, value) =>
    `<div><dt>${label}</dt><dd>${value ? h(value) : '<span class="none">Not found</span>'}</dd></div>`;
  const amount = (value) => (value == null ? null : money(value));
  const lines = invoice.line_items;
  return `<section class="card pad"><h2>What was read</h2>
    <dl class="facts">
      ${fact("Vendor", invoice.vendor_name)}${fact("Invoice number", invoice.invoice_number)}${fact("Invoice date", day(invoice.invoice_date))}
      ${fact("PO on invoice", invoice.po_number)}${fact("Tax", amount(invoice.tax))}${fact("Total", amount(invoice.total))}
      ${fact("Pay to account ending", invoice.bank_account_last4)}${data.po_number ? fact(data.po_inferred ? "Suggested PO" : "Matched PO", data.po_number) : ""}
    </dl>
    ${lines.length ? `<div class="scroll"><table class="lines"><thead><tr><th>Item</th><th class="num">Qty</th><th class="num">Unit price</th><th class="num">Amount</th></tr></thead>
      <tbody>${lines.map((l) => `<tr><td>${h(l.description)}</td><td class="num">${h(l.quantity ?? "")}</td><td class="num">${l.unit_price == null ? "" : money(l.unit_price)}</td><td class="num">${l.amount == null ? "" : money(l.amount)}</td></tr>`).join("")}</tbody></table></div>` : ""}
  </section>`;
}

function reviewForm(run) {
  const { invoice, po_number, po_inferred } = run.data;
  const payable = invoice?.total > 0;
  const risky = payable && run.risks?.length > 0;
  const approve = risky ? "Approve despite the risk" : po_inferred ? `Approve against ${h(po_number)}` : "Approve anyway";
  return `<form class="card pad review" id="review" novalidate>
    <h2>Your decision</h2>
    ${risky ? `<div class="risk"><p><b>${ICON.review}High risk</b></p><ul>${run.risks.map((r) => `<li>${h(r)}</li>`).join("")}</ul>
      <label><input type="checkbox" id="confirm-risk"> I have checked this and it is safe to pay</label></div>` : ""}
    <label for="reviewer">Your name</label>
    <input type="text" id="reviewer" maxlength="60" autocomplete="name" value="${h(person.get())}">
    <label for="note">Why are you approving or rejecting it?</label>
    <textarea id="note" rows="2" maxlength="500" placeholder="Write what you checked and why you made this decision"></textarea>
    <div class="actions">
      ${payable ? `<button class="button ${risky ? "danger" : po_inferred ? "" : "plain"}" type="submit" value="approve">${approve}</button>` : ""}
      <button class="button danger" type="submit" value="reject">Reject invoice</button>
    </div>
    ${payable ? "" : '<p class="small soft" style="margin-top:10px">This can\'t be approved, because no total could be read.</p>'}
    <p class="form-error" role="alert" hidden></p>
  </form>`;
}

function emailCard(email) {
  return `<details class="card pad email" data-stage="email"><summary>Draft message: ${h(email.subject)}</summary>
    <p class="small soft" style="margin-top:10px">To: ${h(email.to || "No address on file")}. Nothing is sent automatically.</p>
    <textarea rows="11" aria-label="Draft message">${h(email.body)}</textarea>
    <button class="button plain" type="button" id="copy">Copy message</button></details>`;
}

function connectForms(run) {
  view.querySelector("#copy")?.addEventListener("click", async () => {
    try {
      await navigator.clipboard.writeText(view.querySelector(".email textarea").value);
      toast("Message copied");
    } catch {
      toast("Couldn't copy. Select the text and copy it yourself.");
    }
  });

  const form = view.querySelector("#review");
  form?.addEventListener("submit", async (event) => {
    event.preventDefault();
    const error = form.querySelector(".form-error");
    const note = form.querySelector("#note").value.trim();
    const reviewer = form.querySelector("#reviewer").value.trim();
    const confirm = form.querySelector("#confirm-risk");
    const action = event.submitter?.value ?? "reject";
    error.hidden = true;
    const stop = (message, field) => {
      error.textContent = message;
      error.hidden = false;
      form.querySelector(field).focus();
    };
    if (!reviewer) return stop("Please add your name, so the record shows who decided.", "#reviewer");
    if (note.length < 3) return stop("Please add a short note first. It becomes part of the record.", "#note");
    if (action === "approve" && confirm && !confirm.checked) {
      return stop("Please tick the box to confirm you have checked the risk.", "#confirm-risk");
    }
    if (reviewer !== person.get()) person.set(reviewer);
    const page = currentPage;
    form.querySelectorAll("button").forEach((b) => (b.disabled = true));
    try {
      const updated = await postJson(`/api/runs/${run.id}/review`, { action, note, reviewer, confirm_risk: Boolean(confirm?.checked) });
      if (page !== currentPage) return;
      drawRun(updated);
      toast(updated.status === "approved" ? "Invoice approved" : "Invoice rejected");
    } catch (problem) {
      error.textContent = problem.message;
      error.hidden = false;
      form.querySelectorAll("button").forEach((b) => (b.disabled = false));
    }
  });
}

// ------------------------------------------------------------ dashboard

function decidedBy(run) {
  if (run.reviewer) return `<b>${h(run.reviewer)}</b><br><span class="soft small">“${h(run.note)}”</span>`;
  if (run.status === "held") return '<span class="soft">Waiting</span>';
  return ["approved", "rejected"].includes(run.status) ? '<span class="soft">Automatic</span>' : "";
}

async function dashboardPage(page, startWith = "") {
  view.innerHTML = `<h1>Dashboard</h1><p class="lede">Loading…</p>`;
  const runs = await api("/api/runs");
  if (page !== currentPage) return;

  const having = (status) => runs.filter((r) => r.status === status);
  const sum = (list) => list.reduce((total, r) => total + (r.total ?? 0), 0);
  const decided = runs.filter((r) => ["approved", "held", "rejected"].includes(r.status));
  const automatic = having("approved").filter((r) => !r.reviewer);
  const share = decided.length ? `${Math.round((automatic.length / decided.length) * 100)}%` : "–";
  const tile = (label, value, note) =>
    `<div class="tile"><div class="soft">${label}</div><div class="value">${value}</div><div class="soft small">${note}</div></div>`;

  view.innerHTML = `
    <h1>Dashboard</h1>
    <div class="card tiles">
      ${tile("Invoices processed", decided.length, `${having("failed").length} failed to open or run`)}
      ${tile("Approved with no human help", share, `${automatic.length} of ${decided.length} invoices`)}
      ${tile("Waiting for a person", having("held").length, `${money(sum(having("held")))} on hold`)}
      ${tile("Rejected", money(sum(having("rejected"))), `${having("rejected").length} not paid`)}
    </div>
    <section class="card">
      <div class="filters">
        ${[["", "All"], ["held", "Needs review"], ["approved", "Approved"], ["rejected", "Rejected"], ["failed", "Failed"]].map(([value, label]) =>
          `<button class="chip" type="button" data-status="${value}" aria-pressed="${value === startWith}">${label}</button>`).join("")}
        <input type="search" id="search" placeholder="Search vendor or number" aria-label="Search vendor, invoice number or file name">
      </div>
      <div class="scroll" id="rows"></div>
    </section>`;

  let status = startWith;
  const search = view.querySelector("#search");
  const draw = () => {
    const words = search.value.trim().toLowerCase();
    const shown = runs.filter((r) =>
      (!status || r.status === status) &&
      `${r.vendor ?? ""} ${r.invoice_number ?? ""} ${r.filename}`.toLowerCase().includes(words));
    const box = view.querySelector("#rows");
    if (!shown.length) {
      box.innerHTML = runs.length
        ? `<p class="empty">No invoices match this filter.</p>`
        : `<div class="empty"><p>No invoices yet.</p><p style="margin-top:14px"><a class="button" href="#/">Process an invoice</a></p></div>`;
      return;
    }
    box.innerHTML = `<table><thead><tr><th>Invoice</th><th>Vendor</th><th class="num">Total</th><th>Status</th><th>Reason</th><th>Decided by</th><th>Processed</th></tr></thead><tbody>${shown.map((r) => `
      <tr class="link" data-id="${h(r.id)}"><td><a href="#/run/${h(r.id)}">${h(r.invoice_number ?? r.filename)}</a></td>
      <td>${h(r.vendor ?? "Unknown")}</td><td class="num">${r.total == null ? "" : money(r.total)}</td>
      <td>${tag(r.status)}</td><td>${h(r.headline)}${r.status === "held" && r.high_risk ? `<br>${highRisk}` : ""}</td><td>${decidedBy(r)}</td><td class="nowrap">${h(when(r.created_at))}</td></tr>`).join("")}</tbody></table>`;
    box.querySelectorAll("tr.link").forEach((row) =>
      row.addEventListener("click", () => (location.hash = `#/run/${row.dataset.id}`)));
  };
  view.querySelectorAll(".chip").forEach((chip) =>
    chip.addEventListener("click", () => {
      status = chip.dataset.status;
      view.querySelectorAll(".chip").forEach((c) => c.setAttribute("aria-pressed", c === chip));
      draw();
    }));
  search.addEventListener("input", draw);
  draw();
}

// ------------------------------------------------------------ purchase orders

async function ordersPage(page) {
  view.innerHTML = `<h1>Purchase orders</h1><p class="lede">Loading…</p>`;
  const { purchase_orders: orders, vendors, ledger } = await api("/api/reference");
  if (page !== currentPage) return;
  const vendorName = Object.fromEntries(vendors.map((v) => [v.id, v.name]));

  view.innerHTML = `<h1>Purchase orders</h1>
    <p class="lede">Each approved invoice uses up part of its purchase order. New invoices are checked against what is left.</p>
    <div class="orders">${orders.map((po) => {
      const billed = ledger.filter((l) => l.po_number === po.number);
      return `<article class="card pad">
        <div class="order-top"><h2>${h(po.number)}</h2><span class="soft small">Issued ${h(day(po.issued))}</span></div>
        <p>${h(vendorName[po.vendor_id])}</p>
        ${meter(po)}
        <div class="between small"><span>${money(po.billed)} billed</span><b>${amountLeft(po)}</b></div>
        <ul class="billed">${billed.length
          ? billed.map((l) => `<li class="between"><span>${h(l.invoice_number ?? "No number")}${l.state === "held" ? ' <span class="soft">(waiting for review)</span>' : ""}</span><span>${money(l.net)}</span></li>`).join("")
          : '<li class="soft">Nothing billed yet</li>'}</ul>
      </article>`;
    }).join("")}</div>`;
}

// ------------------------------------------------------------ vendors

async function vendorsPage(page) {
  view.innerHTML = `<h1>Vendors</h1><p class="lede">Loading…</p>`;
  const { vendors, purchase_orders: orders, ledger } = await api("/api/reference");
  if (page !== currentPage) return;

  const row = (vendor) => {
    const theirOrders = orders.filter((po) => po.vendor_id === vendor.id).map((po) => po.number);
    const approved = ledger.filter((l) => l.vendor_id === vendor.id && l.state === "approved");
    const total = approved.reduce((sum, l) => sum + l.total, 0);
    return `<tr>
      <td><b>${h(vendor.name)}</b><br><span class="soft small">${h(vendor.email)}</span></td>
      <td>${vendorTag(vendor)}</td>
      <td class="nowrap">${h(vendor.tax_id)}</td>
      <td class="nowrap">Ending ${h(vendor.bank_last4)}</td>
      <td>${theirOrders.length ? h(theirOrders.join(", ")) : '<span class="soft">None</span>'}</td>
      <td class="num">${approved.length ? money(total) : '<span class="soft">None</span>'}</td></tr>`;
  };

  view.innerHTML = `<h1>Vendors</h1>
    <p class="lede">The companies already checked by procurement. Every invoice is compared with this list before it can be paid.</p>
    <section class="card scroll" style="margin-top:26px"><table>
      <thead><tr><th>Vendor</th><th>Status</th><th>Tax ID</th><th>Bank account</th><th>Purchase orders</th><th class="num">Approved invoices</th></tr></thead>
      <tbody>${vendors.map(row).join("")}</tbody></table></section>
    <section class="card pad" style="margin-top:20px"><h2>What happens when an invoice doesn't match</h2>
      <ul class="outcomes">
        <li>${tag("held")}<span>The vendor isn't on this list, or its name and tax ID don't belong together.</span></li>
        <li>${tag("held")}<span>The invoice asks for payment to a different bank account. This is a common sign of fraud.</span></li>
        <li>${tag("rejected")}<span>The vendor is blocked. No payments are allowed.</span></li>
      </ul></section>`;
}

// ------------------------------------------------------------ navigation

function setNav(name) {
  document.querySelectorAll("[data-nav]").forEach((link) =>
    link.dataset.nav === name ? link.setAttribute("aria-current", "page") : link.removeAttribute("aria-current"));
}

async function route() {
  const page = ++currentPage;
  const [, name = "", id] = location.hash.split("/");
  setNav({ "": "home", run: "dashboard" }[name] ?? name);
  scrollTo(0, 0);
  try {
    if (name === "dashboard") await dashboardPage(page, ["held", "approved", "rejected", "failed"].includes(id) ? id : "");
    else if (name === "orders") await ordersPage(page);
    else if (name === "vendors") await vendorsPage(page);
    else if (name === "run" && id) await runPage(page, id);
    else await homePage(page);
  } catch (error) {
    if (page === currentPage) {
      view.innerHTML = `<div class="card empty"><p>${h(error.message)}</p><p style="margin-top:14px"><a class="button" href="#/">Go to Process</a></p></div>`;
    }
  }
}

document.querySelector("#reset").addEventListener("click", async () => {
  if (!confirm("Reset the demo? This deletes every run and restores the starting purchase orders.")) return;
  try {
    await postJson("/api/reset", {});
    toast("Demo data reset");
    if (location.hash === "#/" || !location.hash) route();
    else location.hash = "#/";
  } catch (error) {
    toast(error.message);
  }
});

// Clicking "Process" while already on that address must still leave a live run.
document.querySelectorAll('a[href="#/"]').forEach((link) =>
  link.addEventListener("click", () => { if (location.hash === "#/") route(); }));

addEventListener("hashchange", route);
showPerson();
showTheme();
route();

api("/api/health").then((health) => {
  const notices = [];
  if (!health.ai_ready) notices.push("No AI key is set. Digital PDFs use a simple backup reader, and scans can't be read.");
  if (!health.history_saved) notices.push("No database is connected, so history will be lost when the server restarts.");
  document.querySelector("#notices").innerHTML = notices.map((n) => `<p class="notice">${h(n)}</p>`).join("");
}).catch(() => {});
