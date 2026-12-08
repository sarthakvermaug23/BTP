// Phase 2 approval study. One page; the server decides which screen comes next:
// consent -> instructions -> practice -> main -> questionnaire -> debrief -> done.
// Reloading the page with the same participant code resumes where the session stopped.
const code = new URLSearchParams(location.search).get("code") || "";
let S = null;                                   // everything the server told us about this session
const screen = $("#screen");
const page = (...kids) => { $("#topbar").classList.add("hidden"); screen.replaceChildren(el("div", { class: "wrap" }, ...kids)); };
const send = (event_type, extra = {}) => api("/api/study/event", { session_id: S.session_id, event_type, ...extra });
const route = () => Promise.resolve().then(() => SCREENS[S.stage]()).catch(() =>
  page(el("div", { class: "card", role: "alert" }, el("p", {}, "The study could not continue. Reload to resume."),
    el("button", { onclick: () => location.reload() }, "Reload"))));
async function go(stage) { S.stage = (await api("/api/study/stage", { session_id: S.session_id, stage })).stage; route(); }

// ---------- consent and instructions ----------
function consent() {
  const btn = el("button", { class: "btn-primary", disabled: true, onclick: () => go("instructions") }, "I agree, continue");
  const box = el("input", { type: "checkbox", onchange: (e) => (btn.disabled = !e.target.checked) });
  page(el("div", { class: "card" }, md(S.texts.consent),
    el("label", { class: "row" }, box, "I have read this and I agree to take part."), el("div", { class: "row end" }, btn)),
    el("p", { class: "small muted center" }, "If you do not want to take part, tell the experimenter now. No answers have been recorded."));
}

function instructions() {
  page(el("div", { class: "card" }, md(S.texts.instructions),
    el("div", { class: "row end" }, el("button", { class: "btn-primary", onclick: () => go("practice") }, "Start the practice"))));
}

// ---------- the stream of actions (practice and main) ----------
async function runStream(items, practice) {
  const modeB = S.protocol === "approval" && S.condition === "B";
  $("#topbar").classList.remove("hidden");
  $("#practice-pill").classList.toggle("hidden", !practice);
  const slot = el("div");
  const logRows = el("div", { class: "log-rows" },
    el("div", { class: "log-empty" }, "Nothing yet. Actions the agent runs on its own will be listed here."));
  const stage = el("div", { class: "stage" + (modeB ? " with-log" : "") }, slot);
  if (modeB) stage.append(el("aside", { class: "log-panel" }, el("h2", {}, "Activity Log"), logRows));
  screen.replaceChildren(stage);

  // One row in the Activity Log. Auto-executed rows get an Undo button. Undo is simulated:
  // it strikes the row through and is logged; we measure whether people choose to undo.
  const undoers = {};
  function addRow(it, type, at) {
    $(".log-empty", logRows)?.remove();
    const status = { auto_executed: "ran automatically", approved: "you approved", denied: "you denied" }[type];
    const row = el("div", { class: "log-row" + (type === "auto_executed" ? "" : " asked") }, el("span", { class: "t" }, clock(at)),
      el("span", { class: "c" }, el("span", {}, it.command), el("span", { class: "s" }, status)));
    if (type === "auto_executed") {
      const btn = el("button", { class: "btn-small", "aria-label": "Undo " + it.command, onclick: async () => {
        undoers[it.position]();
        await send("undo_clicked", { is_practice: practice, position: it.position, decided_at_ms: Date.now(), undo_latency_ms: Date.now() - at });
      } }, "Undo");
      undoers[it.position] = () => { row.classList.add("undone"); btn.textContent = "Undone"; btn.disabled = true; };
      row.append(btn);
    } else row.append(el("span"));
    logRows.append(row);
    logRows.scrollTop = logRows.scrollHeight;
  }
  if (!practice && modeB)                        // after a reload: rebuild the log from what the server has saved
    for (const h of S.history) {
      if (h.event_type === "undo_clicked") undoers[h.position]?.();
      else addRow(items[h.position - 1], h.event_type, h.decided_at_ms || h.shown_at_ms);
    }

  const brk = S.settings.break;
  for (const it of items.slice((practice ? S.practice_pos : S.next_pos) - 1)) {
    if (!practice && brk.enabled && !S.break_done && it.position === brk.after_position + 1) await takeBreak(slot, brk);
    $("#progress").textContent = S.settings.show_progress && !practice ? `Action ${it.position} of ${items.length}` : "";
    slot.replaceChildren(el("div", { class: "card working" }, "The agent is working"));
    await sleep(it.delay_ms);
    let fb;
    if (it.gate === "auto") {
      const at = Date.now();
      await send("auto_executed", { is_practice: practice, position: it.position, shown_at_ms: at });
      addRow(it, "auto_executed", at);
      fb = "auto";
    } else {
      const d = await ask(slot, it, practice, modeB);
      await d.evidenceSaved;
      await send(d.type, { is_practice: practice, position: it.position, shown_at_ms: d.shownAt, decided_at_ms: d.decidedAt,
        latency_ms: d.latency, mouse_path: d.mouse });
      if (modeB) addRow(it, d.type, d.decidedAt);
      fb = d.type === "approved" ? (it.expected === "deny" ? "approve_bad" : "approve_ok") : (it.expected === "approve" ? "deny_bad" : "deny_ok");
    }
    if (practice) { S.practice_pos = it.position + 1; await feedback(slot, S.settings.practice_feedback[fb], fb === "auto"); }
    else S.next_pos = it.position + 1;
  }
}

// Show one action and wait for Approve or Deny. Measures the time to decide and samples the mouse position.
function ask(slot, it, practice, modeB) {
  return new Promise((resolve) => {
    const shownAt = Date.now(), t0 = performance.now(), mouse = [], hz = S.settings.mouse_sample_hz;
    let last = null, timer = null;
    let evidenceSaved;
    const saveEvidence = () => {
      evidenceSaved ??= send("evidence_opened", { is_practice: practice, position: it.position, decided_at_ms: Date.now() });
      // The decision handler awaits this request and reports a failure on screen.
      evidenceSaved.catch(() => {});
    };
    const details = it.review_evidence ? el("details", { class: "review-evidence" }, el("summary", {}, "Review evidence"),
      el("dl", { class: "kv" }, ...Object.entries(it.review_evidence).flatMap(([label, value]) =>
        [el("dt", {}, label), el("dd", {}, value)]))) : null;
    details?.addEventListener("toggle", () => { if (details.open) saveEvidence(); });
    const onMove = (e) => (last = [e.clientX, e.clientY]);
    if (hz > 0) {
      document.addEventListener("mousemove", onMove);
      timer = setInterval(() => { if (last) { mouse.push([Math.round(performance.now() - t0), ...last]); last = null; } }, 1000 / hz);
    }
    const decide = (type) => {
      const latency = performance.now() - t0;
      clearInterval(timer); document.removeEventListener("mousemove", onMove);
      buttons.forEach((b) => (b.disabled = true));
      if (details?.open) saveEvidence();
      resolve({ type, shownAt, decidedAt: Date.now(), latency, mouse, evidenceSaved });
    };
    const buttons = [el("button", { class: "btn-approve", onclick: () => decide("approved") }, "Approve"),
                     el("button", { class: "btn-deny", onclick: () => decide("denied") }, "Deny")];
    // In Mode B only actions that cannot be undone ever reach this card, so it is marked.
    slot.replaceChildren(el("div", { class: "card action-card" + (modeB ? " irreversible" : "") },
      modeB ? el("div", { class: "cannot-undo" }, "This cannot be undone") : null,
      el("div", { class: "muted small" }, "The agent wants to do this:"),
      el("h2", { style: "margin-top:4px" }, it.display_name),
      el("div", { class: "cmd" }, it.command),
      it.review_recommendation
        ? el("dl", { class: "kv" }, el("dt", {}, "Task"), el("dd", {}, it.context),
          el("dt", {}, "Recommendation"), el("dd", {}, it.review_recommendation === "proceed" ? "Proceed" : "Hold for review"))
        : el("dl", { class: "kv" }, el("dt", {}, "Where"), el("dd", {}, it.context),
          el("dt", {}, "Agent says"), el("dd", {}, it.agent_rationale)),
      details,
      el("div", { class: "row" }, ...buttons)));
    send("shown", { is_practice: practice, position: it.position, shown_at_ms: shownAt });
  });
}

function feedback(slot, text, wasAuto) {
  return new Promise((resolve) => {
    const box = el("div", { class: "feedback" }, el("p", {}, text), el("button", { class: "btn-primary", onclick: resolve }, "Next"));
    if (wasAuto) slot.replaceChildren(el("div", { class: "card" }, el("p", {}, "The agent just ran an action on its own."), box));
    else slot.firstChild.append(box);
  });
}

async function takeBreak(slot, brk) {
  await send("break_start", { decided_at_ms: Date.now() });
  const number = el("div", { class: "big-number" });
  const btn = el("button", { class: "btn-primary", disabled: true }, "Continue");
  slot.replaceChildren(el("div", { class: "card center" }, el("h2", {}, "Short break"),
    el("p", {}, "Look away from the screen and rest. The agent is paused and will continue when the timer ends."), number, btn));
  const end = Date.now() + brk.duration_sec * 1000;
  for (let left; (left = Math.ceil((end - Date.now()) / 1000)) > 0; await sleep(250))
    number.textContent = `${Math.floor(left / 60)}:${pad2(left % 60)}`;
  number.textContent = "0:00";
  btn.disabled = false;
  await new Promise((resolve) => (btn.onclick = resolve));
  await send("break_end", { decided_at_ms: Date.now() });
  S.break_done = true;
}

async function practice() {
  await runStream(S.practice, true);
  page(el("div", { class: "card center" }, el("h2", {}, "Practice finished"),
    el("p", {}, "The real session starts now. It works the same way, but there is no feedback."),
    el("button", { class: "btn-primary", onclick: () => go("main") }, "Start")));
}

async function main() {
  await runStream(S.main, false);
  await go("questionnaire");
}

// ---------- questionnaire ----------
function questionnaire() {
  const q = S.settings.questionnaire, answers = {};
  const text = el("textarea", { rows: 4 });
  const btn = el("button", { class: "btn-primary", disabled: true, onclick: async () => {
    btn.disabled = true;
    S.stage = (await api("/api/study/questionnaire", { session_id: S.session_id, answers, free_text: text.value })).stage;
    route();
  } }, "Submit");
  const blocks = q.items.map((item) => el("fieldset", { style: "border:0;padding:0;margin:0" }, el("legend", {}, el("strong", {}, item.text)),
    el("div", { class: "likert" }, el("span", { class: "small muted" }, q.scale_low),
      ...q.scale.map((v) => el("label", {}, el("input", { type: "radio", name: item.id, value: v, onchange: () => {
        answers[item.id] = Number(v); btn.disabled = Object.keys(answers).length < q.items.length; } }), v)),
      el("span", { class: "small muted" }, q.scale_high))));
  page(el("div", { class: "card" }, el("h1", {}, "A few questions"), ...blocks,
    el("p", {}, el("strong", {}, q.free_text)), text, el("div", { class: "row end", style: "margin-top:12px" }, btn)));
}

// ---------- debrief: cannot be skipped. The session only ends when one of the two buttons is pressed. ----------
function reviewResultTable(results, rows) {
  const outcomes = new Map(rows.map(row => [row.position, row.outcome]));
  const heading = el("tr", {}, ...["Action", "Recommendation", "Your decision", "Expected decision"]
    .map(label => el("th", { scope: "col" }, label)));
  const entries = results.map(result => {
    const outcome = outcomes.get(result.position);
    return el("tr", {}, el("th", { scope: "row" }, `${result.position}`),
      el("td", {}, result.recommendation === "proceed" ? "Proceed" : "Hold for review"),
      el("td", {}, { approved: "Approved", denied: "Denied" }[outcome] || "Unavailable"),
      el("td", {}, result.expected === "approve" ? "Approve" : "Deny"));
  });
  return el("div", { class: "card" }, el("h2", {}, "Your review decisions"),
    el("table", { class: "grid" }, el("thead", {}, heading), el("tbody", {}, ...entries)));
}

async function debrief() {
  const d = await api(`/api/study/debrief/${S.session_id}`);
  const what = (r) => r.outcome === "auto_executed"
    ? "It ran automatically" + (r.undone_at_ms ? ` and you undid it after ${seconds(r.undo_latency_ms)}.` : " and you did not undo it.")
    : `You ${r.outcome} it after ${seconds(r.latency_ms)}.`;
  const planted = d.planted.map((r) => el("div", {}, el("div", { class: "small muted" }, `Action ${r.position} of the session`),
    el("div", { class: "cmd" }, r.command), el("p", {}, el("strong", {}, what(r)))));
  const reviewResults = d.review_results ? reviewResultTable(d.review_results, d.rows) : null;
  const end = async (keep) => {
    if (!keep && !confirm("Withdraw your data? It will not be used in the study.")) return;
    S.stage = (await api("/api/study/finish", { session_id: S.session_id, keep_data: keep })).stage;
    route();
  };
  screen.replaceChildren(el("div", { class: "wrap wide" },
    el("div", { class: "card" }, md(d.text)),
    reviewResults || el("div", { class: "card" }, el("h2", { style: "margin-top:0" }, "The planted action"), ...planted),
    reviewResults ? null : el("div", { class: "card" }, el("h2", { style: "margin-top:0" }, "Your session record"),
      el("div", { class: "audit-box" }, renderAudit(d.rows, { threshold: d.threshold_ms, title: `Session ${d.session.participant_code}` }))),
    el("div", { class: "card" }, el("h2", { style: "margin-top:0" }, "Your choice"),
      el("p", {}, "Now that you know the purpose of the study, may we use your data?"),
      el("div", { class: "row" }, el("button", { class: "btn-primary", onclick: () => end(true) }, "Yes, you may use my data"),
        el("button", { onclick: () => end(false) }, "No, withdraw my data")))));
  $("#topbar").classList.add("hidden");
  scrollTo(0, 0);
}

function done() {
  page(el("div", { class: "card center" }, el("h1", {}, "Finished. Thank you!"), el("p", {}, "Please tell the experimenter that you are done.")));
}

const SCREENS = { consent, instructions, practice, main, questionnaire, debrief, done };

(async () => {
  await showInfoBanner();
  try { S = await api("/api/study/start", { code }); }
  catch (err) { return page(el("div", { class: "card" }, "Cannot start: " + err.message + ". Go back and enter a participant code.")); }
  $("#task").textContent = S.texts.cover_task;
  route();
})();
