const API = "http://127.0.0.1:8765";
const TZ = Intl.DateTimeFormat().resolvedOptions().timeZone;
const todayISO = () => {
  const d = new Date();
  return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-${String(d.getDate()).padStart(2, "0")}`;
};

const $ = (id) => document.getElementById(id);
let found = [];

// ---------- helpers ----------

async function api(path, options = {}) {
  const res = await fetch(API + path, {
    headers: { "Content-Type": "application/json" },
    ...options,
  });
  if (!res.ok) throw new Error(`${res.status} ${await res.text()}`);
  return res;
}

function el(tag, attrs = {}, ...children) {
  const node = document.createElement(tag);
  for (const [k, v] of Object.entries(attrs)) {
    if (k === "class") node.className = v;
    else if (k.startsWith("on")) node.addEventListener(k.slice(2), v);
    else node.setAttribute(k, v);
  }
  for (const c of children) if (c != null) node.append(c);
  return node;
}

function prettyDate(iso, time) {
  const [y, m, d] = iso.split("-").map(Number);
  const date = new Date(y, m - 1, d);
  let s = date.toLocaleDateString(undefined, { weekday: "short", month: "short", day: "numeric" });
  if (time) {
    const [h, min] = time.split(":").map(Number);
    s += " · " + new Date(y, m - 1, d, h, min).toLocaleTimeString(undefined, { hour: "numeric", minute: "2-digit" });
  }
  const days = Math.round((date - new Date(new Date().toDateString())) / 86400000);
  const rel = days === 0 ? "today" : days === 1 ? "tomorrow" : days > 1 ? `in ${days} days` : `${-days} days ago`;
  return `${s} (${rel})`;
}

function googleCalendarLink(item) {
  const ymd = (iso) => iso.replaceAll("-", "");
  let dates;
  if (item.due_time) {
    const start = `${ymd(item.due_date)}T${item.due_time.slice(0, 5).replace(":", "")}00`;
    const endTime = item.end_time || addMinutes(item.due_time, 30);
    dates = `${start}/${ymd(item.due_date)}T${endTime.slice(0, 5).replace(":", "")}00`;
  } else {
    const [y, m, d] = item.due_date.split("-").map(Number);
    const next = new Date(y, m - 1, d + 1);
    const nextIso = `${next.getFullYear()}${String(next.getMonth() + 1).padStart(2, "0")}${String(next.getDate()).padStart(2, "0")}`;
    dates = `${ymd(item.due_date)}/${nextIso}`;
  }
  const details = [
    item.amount != null ? `Amount: ${item.currency || ""} ${item.amount}` : null,
    item.notes,
    item.evidence ? `From the page: "${item.evidence}"` : null,
    item.source_url ? `Source: ${item.source_url}` : null,
  ].filter(Boolean).join("\n");
  const params = new URLSearchParams({ action: "TEMPLATE", text: item.title, dates, details, ctz: TZ });
  if (item.location) params.set("location", item.location);
  return `https://calendar.google.com/calendar/render?${params}`;
}

function addMinutes(hhmm, mins) {
  const [h, m] = hhmm.split(":").map(Number);
  const t = Math.min(h * 60 + m + mins, 23 * 60 + 59);
  return `${String(Math.floor(t / 60)).padStart(2, "0")}:${String(t % 60).padStart(2, "0")}`;
}

function money(item) {
  if (item.amount == null) return null;
  try {
    return new Intl.NumberFormat(undefined, { style: "currency", currency: item.currency || "USD" }).format(item.amount);
  } catch {
    return `${item.amount}`;
  }
}

function renderItem(item, { selectable = false, index = 0, onDone = null } = {}) {
  const meta = [prettyDate(item.due_date, item.due_time), money(item), item.location].filter(Boolean).join(" · ");
  const body = el("div", {},
    el("div", {}, el("span", { class: `kind ${item.kind}` }, item.kind), el("span", { class: "title" }, item.title)),
    el("div", { class: "meta" }, meta),
    item.remind_on && item.remind_on !== item.due_date
      ? el("div", { class: "meta" }, `Reminder: ${prettyDate(item.remind_on)}`) : null,
    ...(item.conflicts || []).map((c) => el("div", { class: "warn" }, "⚠ " + c)),
    item.evidence ? el("div", { class: "evidence" }, `"${item.evidence}"`) : null,
    el("div", { class: "row-actions" },
      el("a", { href: googleCalendarLink(item), target: "_blank", rel: "noopener" }, "Add to Google Calendar"),
      onDone ? el("button", { onclick: onDone }, "Mark done") : null,
    ),
  );
  const box = selectable
    ? el("input", { type: "checkbox", "data-index": String(index), "aria-label": `Select ${item.title}` })
    : el("span");
  if (selectable && item.confidence >= 0.5) box.checked = true;
  return el("li", { class: "item" }, box, body);
}

function selectedItems() {
  return [...document.querySelectorAll("#found input[type=checkbox]:checked")].map((b) => found[Number(b.dataset.index)]);
}

// ---------- page capture ----------

async function grabPage() {
  const pending = (await chrome.storage.session.get("pending")).pending;
  if (pending) {
    await chrome.storage.session.remove("pending");
    chrome.action.setBadgeText({ text: "" });
    return pending;
  }
  const [tab] = await chrome.tabs.query({ active: true, currentWindow: true });
  try {
    const [{ result }] = await chrome.scripting.executeScript({
      target: { tabId: tab.id },
      func: () => {
        const sel = String(window.getSelection() || "").trim();
        return sel.length > 20 ? sel : document.body.innerText;
      },
    });
    return { text: result, url: tab.url, title: tab.title };
  } catch {
    // chrome:// pages, the Web Store and the built-in PDF viewer can't be scripted.
    return { text: "", url: tab.url, title: tab.title, blocked: true };
  }
}

// ---------- tabs ----------

async function showCatch() {
  const status = $("status");
  const page = await grabPage();
  if (page.blocked || !page.text.trim()) {
    status.textContent = "Can't read this page. Select some text and right-click → \"Catch dates in selection\", or copy it into a normal tab.";
    return;
  }
  status.textContent = "Looking for dates…";
  try {
    const res = await api("/extract", {
      method: "POST",
      body: JSON.stringify({ text: page.text, source_url: page.url, page_title: page.title, today: todayISO(), timezone: TZ }),
    });
    const data = await res.json();
    found = data.items;
    $("engine").textContent = data.engine === "claude" ? "AI" : "offline rules";
    const list = $("found");
    list.replaceChildren(...found.map((item, i) => renderItem(item, { selectable: true, index: i })));
    status.textContent = found.length
      ? `Found ${found.length} thing${found.length > 1 ? "s" : ""} to act on.`
      : "Nothing with a date to act on here.";
    $("actions").hidden = found.length === 0;
  } catch (err) {
    status.textContent = "";
    $("offline").hidden = false;
  }
}

async function showUpcoming() {
  const list = $("upcoming-list");
  try {
    const [up, overdue] = await Promise.all([
      api(`/items/upcoming?days=14&today=${todayISO()}`).then((r) => r.json()),
      api(`/items/overdue?today=${todayISO()}`).then((r) => r.json()),
    ]);
    const all = [...overdue, ...up];
    if (!all.length) {
      list.replaceChildren(el("li", { class: "muted" }, "Nothing saved for the next two weeks."));
      return;
    }
    list.replaceChildren(...all.map((item) => renderItem(item, {
      onDone: async () => { await api(`/items/${item.id}/done`, { method: "POST" }); showUpcoming(); },
    })));
  } catch {
    $("offline").hidden = false;
  }
}

async function showSubs() {
  try {
    const data = await api("/subscriptions").then((r) => r.json());
    $("subs-total").textContent = data.items.length
      ? `${data.items.length} trial${data.items.length > 1 ? "s" : ""} and renewals tracked · ${money({ amount: data.total_at_stake })} about to be charged`
      : "No trials or renewals saved yet. Catch one from a signup or receipt email.";
    $("subs-list").replaceChildren(...data.items.map((item) => renderItem(item, {
      onDone: async () => { await api(`/items/${item.id}/done`, { method: "POST" }); showSubs(); },
    })));
  } catch {
    $("offline").hidden = false;
  }
}

const TABS = { catch: null, upcoming: showUpcoming, subs: showSubs };
for (const btn of document.querySelectorAll("nav button")) {
  btn.addEventListener("click", () => {
    for (const b of document.querySelectorAll("nav button")) b.setAttribute("aria-selected", String(b === btn));
    for (const name of Object.keys(TABS)) $(`tab-${name}`).hidden = name !== btn.dataset.tab;
    TABS[btn.dataset.tab]?.();
  });
}

// ---------- actions ----------

$("save").addEventListener("click", async () => {
  const items = selectedItems();
  if (!items.length) return;
  await api("/items", { method: "POST", body: JSON.stringify({ items }) });
  $("status").textContent = `Saved ${items.length}. They're under "Coming up".`;
});

$("ics").addEventListener("click", async () => {
  const items = selectedItems();
  if (!items.length) return;
  const res = await api("/ics", { method: "POST", body: JSON.stringify({ items, timezone: TZ }) });
  const url = URL.createObjectURL(await res.blob());
  const a = el("a", { href: url, download: "life-admin.ics" });
  document.body.append(a);
  a.click();
  a.remove();
  setTimeout(() => URL.revokeObjectURL(url), 5000);
});

showCatch();
