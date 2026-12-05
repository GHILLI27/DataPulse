import { createClient } from "https://esm.sh/genlayer-js@2.2.0";
import { studionet } from "https://esm.sh/genlayer-js@2.2.0/chains";
import { CONFIG, REPO_URL } from "./config.js";

const $ = (id) => document.getElementById(id);
const esc = (s) => String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
const short = (a) => (a ? a.slice(0, 6) + "…" + a.slice(-4) : "");
const nowSec = () => Math.floor(Date.now() / 1000);
const gen = (wei) => { try { const n = Number(BigInt(wei || "0")) / 1e18; return (Math.round(n * 1000) / 1000).toString(); } catch { return "0"; } };
const dur = (s) => {
  s = Math.max(0, Math.floor(Number(s) || 0));
  if (s < 90) return s + " s";
  if (s < 5400) return Math.round(s / 60) + " min";
  if (s < 129600) return Math.round(s / 3600) + " h";
  if (s < 63072000) return Math.round(s / 86400) + " d";
  return (s / 31536000).toFixed(1) + " years";
};
const ago = (t) => (!Number(t) ? "never" : (nowSec() - Number(t) < 60 ? "just now" : dur(nowSec() - Number(t)) + " ago"));
const host = (u) => { try { return new URL(u).host; } catch { return u; } };
function store(k, v) { try { if (v === undefined) return localStorage.getItem(k); localStorage.setItem(k, v); } catch { return null; } }

const state = {
  net: store("dp_net") === "live" ? "live" : "test",
  account: null, provider: null, client: null,
  readClient: createClient({ chain: studionet }),
  cfg: null, feeds: [], audits: [], credit: "0", busy: false,
};
const addr = () => CONFIG[state.net].address;

// ------------------------------------------------------------------ toasts
function toast(msg, kind = "", ms = 5000) {
  const t = document.createElement("div");
  t.className = "toast " + kind;
  t.innerHTML = msg;
  $("toasts").appendChild(t);
  if (ms) setTimeout(() => t.remove(), ms);
  return t;
}

// ------------------------------------------------------------------ tabs
function showTab(name) {
  document.querySelectorAll(".tab-page").forEach((p) => p.classList.toggle("on", p.id === "tab-" + name));
  document.querySelectorAll("#tabs button").forEach((b) => b.classList.toggle("on", b.dataset.tab === name));
  history.replaceState(null, "", "#" + name);
  window.scrollTo({ top: 0 });
}
document.querySelectorAll("[data-tab]").forEach((b) => b.addEventListener("click", (e) => { e.preventDefault(); showTab(b.dataset.tab); }));
const startTab = location.hash.replace("#", "");
if (startTab && $("tab-" + startTab)) showTab(startTab);
$("repoLink").href = REPO_URL;

// ------------------------------------------------------------------ network switch
function paintNet() { document.querySelectorAll("#netswitch button").forEach((b) => b.classList.toggle("on", b.dataset.net === state.net)); }
document.querySelectorAll("#netswitch button").forEach((b) => b.addEventListener("click", () => {
  state.net = b.dataset.net; store("dp_net", state.net); paintNet(); refresh();
}));
paintNet();

// ------------------------------------------------------------------ wallet (EIP-6963)
const found = new Map();
window.addEventListener("eip6963:announceProvider", (e) => { const d = e.detail; if (d?.info?.uuid) found.set(d.info.uuid, d); });
window.dispatchEvent(new Event("eip6963:requestProvider"));

function openWalletModal() {
  window.dispatchEvent(new Event("eip6963:requestProvider"));
  const box = $("walletChoices");
  box.innerHTML = "";
  const list = [...found.values()];
  if (!list.length && window.ethereum) list.push({ info: { name: "Browser wallet", icon: "" }, provider: window.ethereum });
  if (!list.length) box.innerHTML = '<p class="meta">No wallet found. Install Rabby or MetaMask, then reload.</p>';
  list.forEach((w) => {
    const b = document.createElement("button");
    b.className = "btn wchoice";
    b.innerHTML = (w.info.icon ? `<img src="${esc(w.info.icon)}" alt="">` : "") + esc(w.info.name);
    b.onclick = () => { $("walletModal").hidden = true; connect(w.provider); };
    box.appendChild(b);
  });
  $("walletModal").hidden = false;
}
$("closeModal").onclick = () => ($("walletModal").hidden = true);
$("connectBtn").onclick = () => (state.account ? null : openWalletModal());

async function ensureChain(p) {
  const hex = "0x" + studionet.id.toString(16);
  try {
    await p.request({ method: "wallet_switchEthereumChain", params: [{ chainId: hex }] });
  } catch (e) {
    if (e?.code === 4902 || /unrecognized|not added|unknown chain/i.test(e?.message || "")) {
      await p.request({
        method: "wallet_addEthereumChain",
        params: [{ chainId: hex, chainName: studionet.name || "GenLayer Studio", rpcUrls: studionet.rpcUrls.default.http, nativeCurrency: studionet.nativeCurrency }],
      });
    } else throw e;
  }
}
async function connect(p) {
  try {
    const accs = await p.request({ method: "eth_requestAccounts" });
    await ensureChain(p);
    setAccount(p, accs[0]);
    p.on?.("accountsChanged", (a) => setAccount(p, a[0] || null));
    toast("Wallet connected", "ok");
  } catch (e) { toast("Wallet error: " + esc(e?.message || e), "err"); }
}
function setAccount(p, a) {
  state.provider = p;
  state.account = a ? a.toLowerCase() : null;
  state.client = a ? createClient({ chain: studionet, account: a, provider: p }) : null;
  $("connectBtn").textContent = state.account ? short(state.account) : "Connect wallet";
  loadCredit().then(paintAll);
}

// ------------------------------------------------------------------ contract calls
function ready() {
  if (!addr()) { toast("The " + CONFIG[state.net].label + " contract is not deployed yet.", "err"); return false; }
  return true;
}
async function read(fn, args = []) {
  const r = await state.readClient.readContract({ address: addr(), functionName: fn, args });
  return typeof r === "string" ? r : String(r ?? "");
}
async function readJSON(fn, args = [], fallback = []) {
  try { const s = await read(fn, args); return s ? JSON.parse(s) : fallback; } catch (e) { console.warn(fn, e); return fallback; }
}
async function quoteFees(call) {
  let q;
  try { q = await state.client.estimateTransactionFeesForWrite(call); }
  catch (e) { console.warn("fee simulation failed, using the default preset", e); q = await state.client.estimateTransactionFees(); }
  return { distribution: q.distribution, messageAllocations: q.messageAllocations, feeValue: q.feeValue };
}

// Circular timer shown while a transaction runs. It counts up 0:01, 0:02, ... once the
// validators start working (they usually need 1 to 3 minutes).
const Prog = (() => {
  const EXPECTED = 180, C = 2 * Math.PI * 54;
  let timer = null, t0 = 0;
  const ORDER = ["fee", "wallet", "validators", "done"];
  const fmt = (s) => Math.floor(s / 60) + ":" + String(s % 60).padStart(2, "0");
  const ring = () => $("ringWrap");
  const bar = () => $("ringBar");
  function steps(cur) {
    document.querySelectorAll("#txSteps li").forEach((li) => {
      const i = ORDER.indexOf(li.dataset.s);
      li.classList.toggle("done", i < cur);
      li.classList.toggle("on", i === cur);
    });
  }
  function stop() { if (timer) clearInterval(timer); timer = null; }
  function tick() {
    const s = Math.floor((Date.now() - t0) / 1000);
    $("ringTime").textContent = fmt(s);
    bar().style.strokeDashoffset = String(C * (1 - Math.min(1, s / EXPECTED)));
    const over = s > EXPECTED;
    $("ringSub").textContent = over ? "taking longer than usual" : "of about 3:00";
    ring().classList.toggle("over", over);
  }
  return {
    open(title) {
      stop();
      bar().style.strokeDasharray = String(C);
      bar().style.strokeDashoffset = String(C);
      ring().className = "ringwrap wait";
      $("ringTime").textContent = "…"; $("ringSub").textContent = "getting ready";
      $("txTitle").textContent = title; $("txMsg").textContent = ""; $("txClose").hidden = true;
      steps(0); $("txOverlay").hidden = false;
    },
    stage(name) {
      steps(ORDER.indexOf(name));
      if (name === "validators") {
        ring().className = "ringwrap";
        t0 = Date.now(); tick(); stop(); timer = setInterval(tick, 1000);
      }
    },
    done(msg) {
      stop(); steps(4); ring().className = "ringwrap ok";
      bar().style.strokeDashoffset = "0";
      $("ringTime").textContent = "✓"; $("ringSub").textContent = "done"; $("txMsg").textContent = msg || "";
      return new Promise((r) => setTimeout(() => { $("txOverlay").hidden = true; r(); }, 1500));
    },
    fail(msg) {
      stop(); ring().className = "ringwrap bad";
      bar().style.strokeDashoffset = "0";
      $("ringTime").textContent = "✕"; $("ringSub").textContent = "failed"; $("txMsg").textContent = msg;
      $("txClose").hidden = false;
    },
  };
})();
$("txClose").onclick = () => ($("txOverlay").hidden = true);

// One place for every write: shows each stage of the transaction lifecycle.
async function write(fn, args, valueWei, label, btn) {
  if (!ready()) return false;
  if (!state.client) { openWalletModal(); return false; }
  if (state.busy) { toast("Another transaction is in progress.", "err"); return false; }
  state.busy = true;
  if (btn) btn.disabled = true;
  Prog.open(label);
  try {
    await ensureChain(state.provider);
    const call = { address: addr(), functionName: fn, args, value: valueWei || 0n };
    Prog.stage("fee");
    const fees = await quoteFees(call);
    Prog.stage("wallet");
    const hash = await state.client.writeContract({ ...call, fees });
    Prog.stage("validators");
    $("txMsg").innerHTML = `Transaction <span class="mono">${esc(short(String(hash)))}</span>`;
    const receipt = await state.readClient.waitForTransactionReceipt({ hash, status: "ACCEPTED", interval: 4000, retries: 120 });
    const final = String(receipt?.statusName || receipt?.status_name || "").toUpperCase();
    if (final && final !== "ACCEPTED" && final !== "FINALIZED") throw new Error("Validators did not agree (" + final + "). Nothing changed, please try again.");
    const lr = receipt?.consensus_data?.leader_receipt;
    const r0 = Array.isArray(lr) ? lr[0] : lr;
    if (r0 && String(r0.execution_result || "").toUpperCase() === "ERROR") {
      const why = r0?.result?.payload?.readable || r0?.genvm_result?.stderr || "The contract rejected this action.";
      throw new Error(String(why).split("\n").filter(Boolean).slice(-1)[0].slice(0, 220));
    }
    await Prog.done("Recorded on-chain");
    toast(esc(label) + ": done ✓", "ok");
    await refresh();
    return true;
  } catch (e) {
    Prog.fail(String(e?.shortMessage || e?.message || e).slice(0, 260));
    return false;
  } finally {
    state.busy = false;
    if (btn) btn.disabled = false;
  }
}

// ------------------------------------------------------------------ data
async function loadCredit() {
  state.credit = "0";
  if (state.account && addr()) { try { state.credit = (await read("get_credit", [state.account])) || "0"; } catch { /* keep 0 */ } }
}
async function refresh() {
  if (!addr()) { state.cfg = null; state.feeds = []; state.audits = []; paintAll(); return; }
  const [cfg, feeds, audits] = await Promise.all([readJSON("get_config", [], null), readJSON("list_feeds", [100]), readJSON("list_audits", [100])]);
  state.cfg = cfg; state.feeds = feeds; state.audits = audits;
  await loadCredit();
  paintAll();
}

// ------------------------------------------------------------------ rendering
const STATUS_CLASS = { ACTIVE: "b-green", PENDING: "b-amber", EXITING: "b-amber", CLOSED: "b-gray", DEPLETED: "b-red" };
const RESULT_CLASS = { FRESH: "b-green", STALE: "b-red", UNREADABLE: "b-gray", INVALID_FUTURE: "b-gray" };
const badge = (text, cls) => `<span class="badge ${cls || "b-gray"}">${esc(String(text).replace(/_/g, " "))}</span>`;
const isMine = (f) => state.account && f.owner === state.account;

function paintStats() {
  const c = state.cfg;
  $("st-active").textContent = state.feeds.filter((f) => f.status === "ACTIVE").length || (c ? 0 : "–");
  $("st-audits").textContent = c ? c.audits : "–";
  $("st-breaches").textContent = c ? c.breaches : "–";
  $("st-verified").textContent = state.feeds.filter((f) => f.owner_verified && (f.status === "ACTIVE" || f.status === "EXITING")).length || (c ? 0 : "–");
  const cfgLine = c ? ` · exit window ${dur(c.window)} · slash unit ${c.slash_pct}% · grace ${dur(c.grace)}` : "";
  $("contractInfo").innerHTML = addr()
    ? `Network: <b>${esc(CONFIG[state.net].label)}</b> · contract <code>${esc(addr())}</code>${esc(cfgLine)}<br>${esc(CONFIG[state.net].note)}`
    : `<b>${esc(CONFIG[state.net].label)}</b> contract is not deployed yet. ${esc(CONFIG[state.net].note)}.`;
  if (c) $("rg-stake").textContent = `Stake: ${gen(c.min_stake)} GEN is locked when you register. Minimum cadence: ${dur(c.min_cadence)}. Penalty: ${c.slash_pct}% of the stake per missed cadence.`;
  else $("rg-stake").textContent = "";
}

function feedCard(f, mine) {
  const rel = f.audits_scored > 0 ? Math.round(f.reliability_bps / 100) + "%" : "–";
  const flags = [badge(f.status, STATUS_CLASS[f.status])];
  if (f.owner_verified) flags.push(badge("Owner verified", "b-blue"));
  if (f.ranked) flags.push(badge("Ranked", "b-green"));
  if (f.last_result) flags.push(badge(f.last_result, RESULT_CLASS[f.last_result]));
  let acts = `<button class="btn sm" data-detail="${esc(f.id)}">Details</button>`;
  if (!mine && (f.status === "ACTIVE" || f.status === "EXITING")) {
    acts += isMine(f)
      ? `<button class="btn sm" disabled title="Owners cannot audit their own feed">Audit</button>`
      : `<button class="btn sm primary" data-audit="${esc(f.id)}">Audit now</button>`;
  }
  const flow = mine ? `<div class="flow"><span class="done">Registered</span><span class="${f.activated_at > 0 ? "done" : ""}">Activated</span><span class="${f.owner_verified ? "done" : ""}">Owner verified</span></div>` : "";
  const readAt = Number(f.last_audit_at) || Number(f.activated_at) || 0;
  const ageAtRead = f.last_updated && readAt ? Math.max(0, readAt - Number(f.last_updated)) : null;
  const ratio = ageAtRead === null ? 0 : ageAtRead / Math.max(1, Number(f.cadence));
  const meter = ageAtRead === null ? "" : `<div class="meter ${ratio > 1 ? "bad" : ratio > .75 ? "warn" : ""}" title="Age of the data when it was last read"><i style="width:${Math.min(100, Math.round(ratio * 100))}%"></i></div>
    <div class="mcap"><span>Data was ${esc(dur(ageAtRead))} old when last read</span><span>promise ${esc(dur(f.cadence))}</span></div>`;
  const accent = f.last_result === "FRESH" ? "s-fresh" : f.last_result === "STALE" ? "s-stale" : f.status === "PENDING" ? "s-pending" : "";
  return `<article class="card feed ${accent}">
    <h3>${esc(f.name)}</h3>
    <p class="src">${esc(f.id)} · ${esc(host(f.source_url))} · field <code>${esc(f.field)}</code></p>
    <div class="badges">${flags.join("")}</div>${flow}${meter}
    <div class="kv">
      <div><span>Promise</span>every ${esc(dur(f.cadence))}</div>
      <div><span>Stake left</span>${esc(gen(f.stake))} of ${esc(gen(f.stake0))} GEN</div>
      <div><span>Data updated</span>${f.last_updated ? esc(ago(f.last_updated)) : "not read yet"}</div>
      <div><span>Last audit</span>${esc(ago(f.last_audit_at))}</div>
      <div><span>Fresh / breaches</span>${esc(f.fresh)} / ${esc(f.breaches)}</div>
      <div><span>Reliability</span>${esc(rel)}</div>
    </div>
    ${mine ? mineActions(f) : ""}
    <div class="acts">${acts}</div>
  </article>`;
}
function mineActions(f) {
  const a = [];
  if (f.status === "PENDING") a.push(`<button class="btn sm primary" data-act="activate_feed" data-id="${esc(f.id)}">Activate</button>`);
  if (!f.owner_verified && (f.status === "PENDING" || f.status === "ACTIVE")) a.push(`<button class="btn sm" data-act="verify_owner" data-id="${esc(f.id)}">Verify owner</button>`);
  if (f.status === "PENDING") a.push(`<button class="btn sm danger" data-act="request_exit" data-id="${esc(f.id)}">Cancel and refund</button>`);
  if (f.status === "ACTIVE" || f.status === "DEPLETED") a.push(`<button class="btn sm danger" data-act="request_exit" data-id="${esc(f.id)}">Exit</button>`);
  if (f.status === "EXITING") {
    const left = Number(f.exit_at) - nowSec();
    a.push(left > 0 ? `<button class="btn sm" disabled>Exit possible in ${esc(dur(left))}</button>` : `<button class="btn sm primary" data-act="finalize_exit" data-id="${esc(f.id)}">Finish exit</button>`);
  }
  const note = f.note ? `<p class="meta">${esc(f.note)}</p>` : "";
  const proof = !f.owner_verified && (f.status === "PENDING" || f.status === "ACTIVE") ? `<p class="meta">To verify ownership, put this text inside your source (for example in a description field), then press Verify owner:<br><code>${esc(f.proof)}</code></p>` : "";
  return `${note}${proof}<div class="acts" style="margin-bottom:8px">${a.join("")}</div>`;
}

function paintFeeds() {
  const q = $("q").value.trim().toLowerCase();
  const flt = $("filter").value;
  let rows = state.feeds.filter((f) => f.status !== "CLOSED");
  if (flt === "active") rows = rows.filter((f) => f.status === "ACTIVE");
  if (flt === "verified") rows = rows.filter((f) => f.owner_verified);
  if (q) rows = rows.filter((f) => (f.name + " " + f.source_url).toLowerCase().includes(q));
  rows.sort((a, b) => (Number(b.ranked) - Number(a.ranked)) || (b.reliability_bps - a.reliability_bps) || (b.activated_at - a.activated_at));
  $("feedList").innerHTML = rows.length ? rows.map((f) => feedCard(f, false)).join("")
    : `<p class="empty">${addr() ? "No feeds match yet. Be the first to register one." : "Nothing to show until this network's contract is deployed."}</p>`;
}
function paintMine() {
  $("mineGate").hidden = !!state.account;
  const credit = BigInt(state.credit || "0");
  $("creditBox").hidden = !state.account || credit === 0n;
  $("creditAmt").textContent = gen(state.credit);
  if (!state.account) { $("mineList").innerHTML = ""; return; }
  const rows = state.feeds.filter(isMine).sort((a, b) => Number(b.created_at) - Number(a.created_at));
  $("mineList").innerHTML = rows.length ? rows.map((f) => feedCard(f, true)).join("") : `<p class="empty">You have not registered a feed on this network yet.</p>`;
}
function paintAudits() {
  const names = Object.fromEntries(state.feeds.map((f) => [f.id, f.name]));
  $("auditList").innerHTML = state.audits.length ? state.audits.map((a) => `<div class="li">
    ${badge(a.result, RESULT_CLASS[a.result])}
    <div><b>${esc(names[a.feed_id] || a.feed_id)}</b> <span class="meta">${esc(a.id)} · by ${esc(short(a.auditor))} · ${esc(ago(a.at))}</span>
    <p class="meta">${a.result === "UNREADABLE" || a.result === "INVALID_FUTURE" ? "No verdict was possible." : "Source was " + esc(dur(a.age)) + " old, promise " + esc(dur(a.cadence)) + "."} Penalty: ${esc(gen(a.penalty))} GEN</p></div>
  </div>`).join("") : `<p class="empty">No audits yet.</p>`;
}
function paintAll() { paintStats(); paintFeeds(); paintMine(); paintAudits(); }

// ------------------------------------------------------------------ actions
document.addEventListener("click", async (e) => {
  const t = e.target.closest("button");
  if (!t) return;
  if (t.dataset.audit) { await write("audit", [t.dataset.audit], 0n, "Audit " + t.dataset.audit, t); }
  else if (t.dataset.act) {
    const labels = { activate_feed: "Activate feed", verify_owner: "Verify owner", request_exit: "Exit", finalize_exit: "Finish exit" };
    await write(t.dataset.act, [t.dataset.id], 0n, labels[t.dataset.act] + " " + t.dataset.id, t);
  } else if (t.dataset.detail) showDetail(t.dataset.detail);
});
$("withdrawBtn").onclick = (e) => write("withdraw", [], 0n, "Withdraw", e.currentTarget);
$("reload").onclick = () => refresh();
$("q").addEventListener("input", paintFeeds);
$("filter").addEventListener("change", paintFeeds);
$("closeDetail").onclick = () => ($("detailModal").hidden = true);

function showDetail(id) {
  const f = state.feeds.find((x) => x.id === id);
  if (!f) return;
  const hist = state.audits.filter((a) => a.feed_id === id).slice(0, 8);
  $("detailBody").innerHTML = `<h3>${esc(f.name)} <span class="meta">${esc(f.id)}</span></h3>
    <div class="badges">${badge(f.status, STATUS_CLASS[f.status])}${f.owner_verified ? badge("Owner verified", "b-blue") : ""}</div>
    <p class="meta">Source</p><p class="mono">${esc(f.source_url)}</p>
    <div class="kv">
      <div><span>Timestamp field</span><code>${esc(f.field)}</code></div>
      <div><span>Provider</span><span class="mono" style="text-transform:none">${esc(f.owner)}</span></div>
      <div><span>Slashed so far</span>${esc(gen(f.slashed_total))} GEN</div>
      <div><span>Unreadable audits</span>${esc(f.unreadable)}</div>
      <div><span>Fresh streak</span>${esc(f.streak)}</div>
      <div><span>Activated</span>${f.activated_at ? esc(ago(f.activated_at)) : "not yet"}</div>
    </div>
    ${f.note ? `<p class="meta">${esc(f.note)}</p>` : ""}
    <h3>Recent audits</h3>
    ${hist.length ? hist.map((a) => `<div class="li">${badge(a.result, RESULT_CLASS[a.result])}<p class="meta">${esc(a.id)} · ${esc(ago(a.at))} · penalty ${esc(gen(a.penalty))} GEN</p></div>`).join("") : `<p class="meta">No audits yet.</p>`}`;
  $("detailModal").hidden = false;
}

// ------------------------------------------------------------------ register form
$("f-example").onclick = () => {
  $("f-name").value = "CPython repository activity";
  $("f-url").value = "https://api.github.com/repos/python/cpython";
  $("f-field").value = "pushed_at";
  $("f-cad").value = "7"; $("f-unit").value = "86400";
};
$("f-submit").onclick = async (e) => {
  const err = (m) => { $("f-err").textContent = m; $("f-err").hidden = !m; return !m; };
  err("");
  const name = $("f-name").value.trim(), url = $("f-url").value.trim(), field = $("f-field").value.trim();
  const cad = Math.floor(Number($("f-cad").value) * Number($("f-unit").value));
  if (name.length < 2) return err("Give the feed a name.") || false;
  if (!/^https:\/\/[^\s"'<>]{4,}$/.test(url) || url.length > 300) return err("The source must be a plain https:// address.") || false;
  if (!/^[A-Za-z0-9_]{1,64}$/.test(field)) return err("The field may only use letters, digits and underscore.") || false;
  const min = state.cfg ? Number(state.cfg.min_cadence) : 60;
  if (!(cad >= min) || cad > 365 * 86400) return err("The promise must be between " + dur(min) + " and 365 days.") || false;
  if (!state.cfg) return err("Contract details are not loaded yet. Check the network and press Refresh.") || false;
  const ok = await write("register_feed", [name, url, field, cad], BigInt(state.cfg.min_stake), "Register feed", e.currentTarget);
  if (ok) { showTab("mine"); toast("Registered. Press Activate on your feed so validators can read the source.", "ok", 9000); }
};

refresh();
setInterval(() => { if (!state.busy && !document.hidden) refresh(); }, 60000);
