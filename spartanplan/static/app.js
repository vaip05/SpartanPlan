const AGENTS = [
  "CoordinatorAgent",
  "DocumentReaderAgent",
  "DegreeAuditAgent",
  "CatalogSearchAgent",
  "CurrentClassSearchAgent",
  "PrerequisiteCheckerAgent",
  "SchedulePlannerAgent",
  "ScheduleRankingAgent",
  "EnrollmentCartAgent",
  "MonitoringAgent",
];

const state = {
  sessionId: localStorage.getItem("spartanplan.session") || "",
  session: null,
  uploads: [],
  lastPhase: "",
  lastConfirm: "",
  chatSeen: null,
  pinChat: false,
};

let timelineMarkup = "";

const $ = (id) => document.getElementById(id);

function clock(value) {
  return String(value || "10:00").slice(0, 5);
}

function preferences() {
  return {
    term: `${$("season").value} ${$("year").value}`.trim(),
    units: Number($("units").value),
    earliest: clock($("earliest").value),
    latest: clock($("latest").value),
    preferred_days: [...document.querySelectorAll("input[name=day]:checked")].map((el) => el.value),
    friday_off: $("friday").checked,
    max_campus_days: $("cap").value === "" ? null : Number($("cap").value),
    instruction_mode: $("instruction").value,
    preferred_professors: $("professors").value,
    priority: $("priority").value,
  };
}

async function api(path, body) {
  const response = await fetch(path, {
    method: body ? "POST" : "GET",
    headers: body ? { "Content-Type": "application/json" } : undefined,
    body: body ? JSON.stringify(body) : undefined,
  });
  const payload = await response.json();
  if (!response.ok || payload.ok === false) {
    throw new Error(payload.error || "Request failed");
  }
  return payload;
}

function showError(message) {
  const node = $("form-error");
  node.hidden = !message;
  node.textContent = message || "";
}

function visibleMessages(session) {
  return (session?.timeline || []).filter((item) => item.status !== "working").length;
}

function setChatOpen(open) {
  const panel = $("chat-panel");
  const button = $("chat-toggle");
  panel.hidden = !open;
  button.setAttribute("aria-expanded", open ? "true" : "false");
  button.classList.toggle("is-on", open);
  if (!open) return;
  state.chatSeen = visibleMessages(state.session);
  $("chat-badge").hidden = true;
  requestAnimationFrame(() => {
    const node = $("timeline");
    node.scrollTop = node.scrollHeight;
    $("question").focus();
  });
}

function syncChatBadge(session) {
  const count = visibleMessages(session);
  if (state.chatSeen == null) state.chatSeen = count;
  const badge = $("chat-badge");
  if (!$("chat-panel").hidden) {
    state.chatSeen = count;
    badge.hidden = true;
    return;
  }
  const unread = count - state.chatSeen;
  badge.hidden = unread <= 0;
  badge.textContent = unread > 9 ? "9+" : String(unread);
}

function showTab(name) {
  document.querySelectorAll(".tab").forEach((button) => {
    const on = button.dataset.tab === name;
    button.classList.toggle("is-on", on);
    button.setAttribute("aria-selected", on ? "true" : "false");
  });
  document.querySelectorAll(".panel").forEach((panel) => {
    const on = panel.id === `panel-${name}`;
    panel.hidden = !on;
    panel.classList.toggle("is-on", on);
  });
}

function when(meeting) {
  const days = meeting.days || [];
  if (!days.length) return meeting.mode === "online" ? "Online · no set time" : "Time not set";
  const span = meeting.start ? ` ${meeting.start}–${meeting.end}` : "";
  return `${days.join(", ")}${span}`;
}

function escapeHtml(value) {
  return String(value ?? "")
    .replaceAll("&", "&amp;")
    .replaceAll("<", "&lt;")
    .replaceAll(">", "&gt;");
}

async function readAsBase64(file) {
  return new Promise((resolve, reject) => {
    const reader = new FileReader();
    reader.onload = () => resolve(String(reader.result).split(",")[1] || "");
    reader.onerror = () => reject(reader.error);
    reader.readAsDataURL(file);
  });
}

async function readFiles(fileList) {
  const documents = [];
  for (const file of fileList) {
    const mime = file.type || "";
    const isPdf = mime === "application/pdf" || file.name.toLowerCase().endsWith(".pdf");
    if (mime.startsWith("image/") || isPdf) {
      documents.push({
        name: file.name,
        mime: isPdf ? "application/pdf" : mime,
        b64: await readAsBase64(file),
      });
    } else {
      documents.push({ name: file.name, mime: mime || "text/plain", text: await file.text() });
    }
  }
  return documents;
}

function agentLabel(agent) {
  if (agent === "You") return "You";
  return String(agent || "").replace(/Agent$/, "");
}

function renderRoster(session) {
  const latest = {};
  for (const item of session?.timeline || []) latest[item.agent] = item.status;
  $("roster").innerHTML = AGENTS.map((agent) => {
    const status = latest[agent] || "";
    const label = agentLabel(agent);
    return `<li title="${escapeHtml(label)}"><i class="dot ${escapeHtml(status)}"></i></li>`;
  }).join("");
}

const rmpCache = new Map();
const rmpQueue = new Set();
const rmpInflight = new Set();
let rmpTimer = 0;

function rmpSearchUrl(instructor) {
  const name = String(instructor || "").trim();
  if (!name || /^(staff|tba|to be announced)$/i.test(name)) return "";
  const primary = name.split("/")[0].trim();
  const query = primary.includes(",") ? primary.split(",")[0].trim() : primary.split(/\s+/).filter(Boolean).at(-1) || "";
  if (!query) return "";
  return `https://www.ratemyprofessors.com/search/professors/881?q=${encodeURIComponent(query)}`;
}

function queueRmp(name) {
  if (rmpCache.has(name) || rmpInflight.has(name)) return;
  rmpQueue.add(name);
  clearTimeout(rmpTimer);
  rmpTimer = setTimeout(flushRmp, 40);
}

async function flushRmp() {
  const names = [...rmpQueue];
  rmpQueue.clear();
  if (!names.length) return;
  for (const name of names) rmpInflight.add(name);
  try {
    const payload = await api("/api/rmp", { names });
    for (const name of names) rmpCache.set(name, payload.ratings?.[name] || null);
  } catch {
    for (const name of names) rmpCache.set(name, null);
  } finally {
    for (const name of names) rmpInflight.delete(name);
  }
  if (state.session) render(state.session);
}

function rmpMarkup(instructor) {
  const name = String(instructor || "").trim();
  if (!name || /^(staff|tba|to be announced)$/i.test(name)) return "—";
  if (!rmpCache.has(name)) {
    queueRmp(name);
    return `<span class="rmp wait">…</span>`;
  }
  const row = rmpCache.get(name);
  if (!row || row.rating == null) {
    const href = rmpSearchUrl(name);
    return href ? `<a class="rmp" href="${escapeHtml(href)}" target="_blank" rel="noopener noreferrer">—</a>` : "—";
  }
  const score = Number(row.rating).toFixed(1);
  const band = row.rating >= 4 ? "high" : row.rating >= 3 ? "mid" : "low";
  const again = row.again == null ? "" : ` · ${row.again}% would take again`;
  const title = `${row.name} · ${row.count} ratings${row.department ? ` · ${row.department}` : ""}${again}`;
  return `<a class="rmp ${band}" href="${escapeHtml(row.url)}" target="_blank" rel="noopener noreferrer" title="${escapeHtml(title)}">${score}</a>`;
}

function rmpLinks(instructor) {
  const names = String(instructor || "")
    .split("/")
    .map((part) => part.trim())
    .filter(Boolean);
  const bits = names.map(rmpMarkup).filter((bit) => bit && bit !== "—");
  return bits.join("") || "—";
}

function renderInline(text) {
  return escapeHtml(text).replace(/\*\*(.+?)\*\*/g, "<strong>$1</strong>");
}

function markdownTable(lines) {
  const split = (line) =>
    line
      .trim()
      .replace(/^\|/, "")
      .replace(/\|$/, "")
      .split("|")
      .map((cell) => cell.trim());
  const rows = lines.map(split);
  const head = rows[0] || [];
  const typeIndex = head.findIndex((cell) => cell.toLowerCase() === "type");
  const body = rows.slice(1).filter((row) => !row.every((cell) => /^:?-+:?$/.test(cell)));
  const rmpIndex = head.findIndex((cell) => /^rmp$/i.test(cell) || /rate my professor/i.test(cell));
  const th = head.map((cell) => `<th>${escapeHtml(cell)}</th>`).join("");
  const tr = body
    .map((row) => {
      const online = /online/i.test(row.join(" "));
      return `<tr class="${online ? "is-online" : ""}">${row
        .map((cell, index) => {
          if (index === rmpIndex) {
            const query = /^https?:\/\//i.test(cell) ? decodeURIComponent((cell.match(/[?&]q=([^&]+)/) || [])[1] || "") : cell;
            return `<td>${rmpMarkup(query)}</td>`;
          }
          if (index === typeIndex && cell) {
            const kind = cell.toUpperCase();
            return `<td><span class="pill ${kind === "LAB" ? "lab" : ""}">${escapeHtml(cell)}</span></td>`;
          }
          return `<td>${escapeHtml(cell)}</td>`;
        })
        .join("")}</tr>`;
    })
    .join("");
  return `<div class="table-wrap"><table class="grid"><thead><tr>${th}</tr></thead><tbody>${tr}</tbody></table></div>`;
}

function displayText(agent, text) {
  let shown = String(text || "");
  const prefix = `${agent} `;
  if (agent && agent !== "You" && shown.startsWith(prefix) && /^[A-Za-z]/.test(shown.slice(prefix.length))) {
    shown = shown.slice(prefix.length);
    shown = shown[0].toUpperCase() + shown.slice(1);
  }
  return shown;
}

function renderMessage(text) {
  return String(text ?? "")
    .split(/\n{2,}/)
    .map((part) => {
      const lines = part.split("\n").filter((line) => line.trim());
      if (lines.length >= 2 && lines.every((line) => line.trim().startsWith("|"))) return markdownTable(lines);
      const rank = /^\*{0,2}Rank \d+:/.test(part.trim());
      return `<p class="${rank ? "rank-line" : ""}">${renderInline(part)}</p>`;
    })
    .join("");
}

function renderTimeline(session) {
  const items = session?.timeline || [];
  const working = [...items].reverse().find((item) => item.status === "working");
  const workingIndex = working ? items.lastIndexOf(working) : -1;
  const stillWorking = workingIndex >= 0 && !items.slice(workingIndex + 1).some((item) => item.status && item.status !== "working");
  $("chat-status").textContent = stillWorking ? working.text : "Ready";
  $("chat-toggle").classList.toggle("is-working", Boolean(stillWorking));
  const visible = items.filter((item) => item.status !== "working");
  const html = visible
    .map((item) => {
      const mine = item.agent === "You" || item.status === "user";
      return `<li class="bubble ${mine ? "mine" : ""} ${escapeHtml(item.status || "")}">
        <div class="who">${escapeHtml(agentLabel(item.agent))}</div>
        <div class="msg">${renderMessage(displayText(item.agent, item.text))}</div>
      </li>`;
    })
    .join("") || `<li class="empty">Ask what's left, why a course was dropped, or for a swap.</li>`;
  const node = $("timeline");
  if (html === timelineMarkup) {
    if (state.pinChat) node.scrollTop = node.scrollHeight;
    state.pinChat = false;
    return;
  }
  const nearBottom = node.scrollHeight - node.scrollTop - node.clientHeight < 48;
  const stick = state.pinChat || nearBottom;
  const savedTop = node.scrollTop;
  timelineMarkup = html;
  node.innerHTML = html;
  node.scrollTop = stick ? node.scrollHeight : savedTop;
  state.pinChat = false;
}

function renderRequirements(session) {
  const audit = session?.audit;
  const facts = session?.document_facts;
  if (!audit) {
    $("req-summary").textContent = "Audit shows up after the documents are read.";
    $("flags").innerHTML = "";
    $("remaining").innerHTML = "";
    $("satisfied").innerHTML = "";
    $("evidence").innerHTML = "";
    return;
  }
  $("req-summary").textContent = `${session.student_name || "Student"} · ${session.major || "major not stated"} · ${audit.satisfied?.length || 0} satisfied, ${audit.remaining?.length || 0} open.`;
  const flags = [];
  for (const item of audit.ambiguous || []) flags.push(`<div class="flag warn"><strong>Ambiguous.</strong> ${escapeHtml(item.detail)}</div>`);
  for (const item of audit.disagreements || []) flags.push(`<div class="flag warn">${escapeHtml(item.detail)}</div>`);
  for (const item of facts?.unclear || []) flags.push(`<div class="flag warn"><strong>Unclear.</strong> ${escapeHtml(item.detail)}</div>`);
  for (const item of facts?.unreadable || []) flags.push(`<div class="flag warn">${escapeHtml(item.name)}: ${escapeHtml(item.reason)}</div>`);
  if (audit.ge_remaining?.length) flags.push(`<div class="flag">GE still open: ${escapeHtml(audit.ge_remaining.join(", "))}</div>`);
  $("flags").innerHTML = flags.join("");
  $("remaining").innerHTML = (audit.remaining || [])
    .map((row) => `<li><strong>${escapeHtml(row.course_id)}</strong> ${escapeHtml(row.title)} · ${row.units} units</li>`)
    .join("") || `<li class="empty">Nothing left.</li>`;
  $("satisfied").innerHTML = (audit.satisfied || [])
    .map((row) => `<li><strong>${escapeHtml(row.course_id)}</strong> ${escapeHtml(row.grade || "")} · ${escapeHtml(row.evidence_source || "")}</li>`)
    .join("");
  const courses = session.catalog?.courses || [];
  // Polling re-renders this panel; keep any toggles the student already opened.
  const openCourses = new Set(
    [...$("evidence").querySelectorAll("details[open]")].map((node) => node.dataset.courseId).filter(Boolean),
  );
  $("evidence").innerHTML = courses
    .map((course) => {
      const courseId = escapeHtml(course.course_id);
      const opened = openCourses.has(course.course_id) || course.missing_from_catalog ? " open" : "";
      if (course.missing_from_catalog) {
        return `<details data-course-id="${courseId}"${opened}><summary>${courseId} · not in the catalog</summary><p>${escapeHtml(course.note || "")}</p></details>`;
      }
      return `<details data-course-id="${courseId}"${opened}>
        <summary>${courseId} · ${escapeHtml(course.title)} · ${course.units} units</summary>
        <p>${escapeHtml(course.description)}</p>
        <p><strong>Prereqs:</strong> ${escapeHtml(course.prerequisite_text)}</p>
        <p><strong>Coreqs:</strong> ${escapeHtml(course.corequisite_text)}</p>
        <p>${escapeHtml(course.level)} · ${escapeHtml(course.category)}${course.ge_category ? ` · ${escapeHtml(course.ge_category)}` : ""}</p>
        <p><strong>Offered:</strong> ${escapeHtml((course.typical_terms || []).join(", "))}</p>
        <p><strong>Limits:</strong> ${escapeHtml(course.restrictions)}</p>
        <p><strong>Also:</strong> ${escapeHtml((course.related_components || []).map((row) => `${row.component} ${row.section}`).join(", ") || "lecture only")}</p>
      </details>`;
    })
    .join("") || `<p class="empty">Catalog shows up after search.</p>`;
}

function renderSchedules(session) {
  const schedules = session?.schedules || [];
  $("schedules").innerHTML = schedules
    .map((schedule) => {
      const rows = (schedule.meetings || [])
        .map((meeting) => {
          const kind = String(meeting.component || "").toUpperCase();
          const online = meeting.mode === "online";
          const full = meeting.status === "closed" || Number(meeting.seats_open) === 0;
          return `<tr class="${full ? "is-full" : ""} ${online ? "is-online" : ""}">
            <td><strong>${escapeHtml(meeting.course_id)}</strong></td>
            <td><span class="pill ${kind === "LAB" ? "lab" : ""}">${escapeHtml(meeting.component)}</span></td>
            <td>${escapeHtml(meeting.section)}</td>
            <td class="num">${escapeHtml(meeting.class_number)}</td>
            <td>${escapeHtml(when(meeting))}</td>
            <td>${escapeHtml(meeting.instructor)}</td>
            <td class="rmp-cell">${rmpLinks(meeting.instructor)}</td>
            <td>${escapeHtml(meeting.location)}</td>
            <td>${online ? `<span class="pill online">online</span>` : escapeHtml(meeting.mode)}</td>
            <td class="num">${meeting.seats_open ?? "?"}</td>
          </tr>`;
        })
        .join("");
      const reasons = (schedule.reasons || []).map((reason) => `<li>${escapeHtml(reason)}</li>`).join("");
      const warnings = (schedule.warnings || []).map((warning) => `<li>${escapeHtml(warning)}</li>`).join("");
      return `<article class="card schedule-card">
        <header>
          <div>
            <div class="rank">Rank ${schedule.rank}</div>
            <h3>${escapeHtml(schedule.title)}</h3>
          </div>
          <div class="units">${schedule.units} units</div>
        </header>
        <p class="meta">${schedule.campus_day_count} campus days · earliest ${escapeHtml(schedule.earliest || "unscheduled")} · score ${schedule.score}</p>
        <div class="table-wrap">
          <table class="grid">
            <thead>
              <tr>
                <th>Course</th>
                <th>Type</th>
                <th>Section</th>
                <th>Class</th>
                <th>When</th>
                <th>Instructor</th>
                <th>Rate My Professor</th>
                <th>Location</th>
                <th>Mode</th>
                <th>Open</th>
              </tr>
            </thead>
            <tbody>${rows}</tbody>
          </table>
        </div>
        <ul class="reasons">${reasons}${warnings}</ul>
        <button type="button" data-select="${escapeHtml(schedule.id)}">Select</button>
      </article>`;
    })
    .join("") || `<p class="empty">Schedules show up after planning.</p>`;
  const rejected = session?.rejections || session?.eligibility?.rejected || [];
  $("rejections").innerHTML = rejected.length
    ? `<h3>Prereq warnings</h3>${rejected
        .map((row) => `<div class="flag warn">${escapeHtml(row.reason)}</div>`)
        .join("")}`
    : "";
}

function renderCart(session) {
  const cart = session?.cart;
  const monitor = session?.monitor;
  if (!cart) {
    $("cart").innerHTML = `<p class="empty">Cart is empty. Pick a schedule first.</p>`;
    return;
  }
  const rows = (cart.classes || [])
    .map(
      (meeting) => `<div class="meeting">
        <strong>${escapeHtml(meeting.course_id)} ${escapeHtml(meeting.section)} · ${escapeHtml(meeting.component)}</strong>
        <span>${escapeHtml(meeting.class_number)} · ${escapeHtml(when(meeting))} · ${escapeHtml(meeting.instructor)} ${rmpLinks(meeting.instructor)}</span>
      </div>`,
    )
    .join("");
  const changes = (monitor?.changes || [])
    .map((change) => `<div class="flag warn">${escapeHtml(change.detail)}</div>`)
    .join("");
  const summary = cart.summary || {};
  const brief = (reason) => {
    const text = String(reason || "");
    if (/no Next button/i.test(text)) return "No Next button";
    return text.length > 72 ? `${text.slice(0, 69)}…` : text;
  };
  const outcome = (items, label) =>
    (items || []).length
      ? `<ul class="outcomes ${label === "successful" ? "ok" : "warn"}">${(items || [])
          .map(
            (item) =>
              `<li><strong>${escapeHtml(item.course_id || item.class_number)}</strong>${item.reason ? ` · ${escapeHtml(brief(item.reason))}` : ""}</li>`,
          )
          .join("")}</ul>`
      : "";
  $("cart").innerHTML = `<div class="cart-block">
    <div class="cart-top">
      <div class="stamp">NOT ENROLLED</div>
      <div class="counts">
        <span class="count ok">${summary.successful_count ?? 0} added</span>
        <span class="count bad">${summary.failed_count ?? 0} failed</span>
        <span class="count">${summary.skipped_count ?? 0} skipped</span>
      </div>
    </div>
    <p class="meta">${escapeHtml(cart.semester || cart.term || "—")} · Finish Enrolling not clicked</p>
    ${outcome(cart.failed || summary.failed, "failed")}
    ${outcome(cart.skipped || summary.skipped, "skipped")}
    ${rows}
    <div class="actions">
      <button type="button" id="recheck">Recheck seats</button>
      <button type="button" id="restore">Restore seats</button>
    </div>
    ${changes || (monitor?.message ? `<p class="note">${escapeHtml(monitor.message)}</p>` : "")}
  </div>`;
}

function render(session) {
  state.session = session;
  if (!session) return;
  $("session-label").textContent = session.student_name ? `${session.student_name} · ${session.id.slice(0, 8)}` : `Session ${session.id.slice(0, 8)}`;
  $("phase-label").textContent = `${session.phase || "working"}${session.pending_task ? ` · ${session.pending_task}` : ""}`;
  renderRoster(session);
  renderTimeline(session);
  syncChatBadge(session);
  renderRequirements(session);
  renderSchedules(session);
  renderCart(session);
  if (session.phase && session.phase !== state.lastPhase) {
    const tab = {
      queued: "plan",
      intake: "plan",
      reading: "requirements",
      auditing: "requirements",
      catalog: "requirements",
      sections: "requirements",
      prerequisites: "requirements",
      planning: "schedules",
      ranking: "schedules",
      review: "schedules",
      confirm: "schedules",
      carting: "cart",
      monitoring: "cart",
      blocked: session.schedules?.length ? "schedules" : "requirements",
    }[session.phase];
    if (tab) showTab(tab);
    state.lastPhase = session.phase;
  }
  const key = (session.confirmation?.class_numbers || []).join(",");
  if (session.phase === "confirm" && key && key !== state.lastConfirm) {
    state.lastConfirm = key;
    openApproval(session);
  }
}

function openApproval(session) {
  const classes = session.confirmation?.classes || [];
  $("approve-list").innerHTML = classes
    .map(
      (row) => {
        const full = row.status === "closed" || Number(row.seats_open) === 0;
        return `<li class="${full ? "is-full" : ""}"><strong>${escapeHtml(row.course_id)}</strong> ${escapeHtml(row.section)} · ${escapeHtml(row.class_number)} · ${escapeHtml(when(row))} · ${escapeHtml(row.instructor)} ${rmpLinks(row.instructor)}${full ? " · full" : ""}</li>`;
      },
    )
    .join("");
  $("approve-check").checked = false;
  $("approve-go").disabled = true;
  const dialog = $("approve-dialog");
  if (!dialog.open) dialog.showModal();
}

function clearSession() {
  state.sessionId = "";
  state.session = null;
  state.uploads = [];
  state.lastPhase = "";
  state.lastConfirm = "";
  state.chatSeen = 0;
  state.pinChat = false;
  timelineMarkup = "";
  localStorage.removeItem("spartanplan.session");
  const files = $("files");
  if (files) files.value = "";
  $("file-note").textContent = "No files. Demo uses the sample exports.";
  $("session-label").textContent = "No session yet";
  $("phase-label").textContent = "Waiting for documents";
  $("roster").innerHTML = "";
  $("timeline").innerHTML = "";
  $("req-summary").textContent = "Audit shows up after the documents are read.";
  $("flags").innerHTML = "";
  $("remaining").innerHTML = "";
  $("satisfied").innerHTML = "";
  $("evidence").innerHTML = `<p class="empty">Catalog shows up after search.</p>`;
  $("schedules").innerHTML = `<p class="empty">Schedules show up after planning.</p>`;
  $("rejections").innerHTML = "";
  $("cart").innerHTML = `<p class="empty">Cart is empty. Pick a schedule first.</p>`;
  syncChatBadge(null);
  showError("");
  showTab("plan");
}

async function refresh() {
  if (!state.sessionId) return;
  try {
    const payload = await api(`/api/session?id=${encodeURIComponent(state.sessionId)}`);
    render(payload.session);
  } catch (error) {
    if (String(error.message).includes("Unknown session")) {
      clearSession();
    }
  }
}

async function post(path, body) {
  showError("");
  const payload = await api(path, { session_id: state.sessionId, ...body });
  if (payload.session) render(payload.session);
}

document.querySelectorAll(".tab").forEach((button) => {
  button.addEventListener("click", () => showTab(button.dataset.tab));
});

$("files").addEventListener("change", async (event) => {
  state.uploads = await readFiles(event.target.files);
  $("file-note").textContent = state.uploads.length
    ? state.uploads.map((file) => file.name).join(", ")
    : "No files. Demo uses the sample exports.";
});

$("run-demo").addEventListener("click", async () => {
  try {
    showError("");
    const payload = await api("/api/plan", { use_sample: true, preferences: preferences(), mode: $("run-mode").value });
    state.sessionId = payload.session.id;
    state.lastPhase = "";
    state.lastConfirm = "";
    localStorage.setItem("spartanplan.session", state.sessionId);
    render(payload.session);
  } catch (error) {
    showError(error.message);
  }
});

$("plan-upload").addEventListener("click", async () => {
  try {
    if (!state.uploads.length) {
      showError("Choose files, or run the demo.");
      return;
    }
    const payload = await api("/api/plan", { documents: state.uploads, preferences: preferences(), mode: $("run-mode").value });
    state.sessionId = payload.session.id;
    state.lastPhase = "";
    state.lastConfirm = "";
    localStorage.setItem("spartanplan.session", state.sessionId);
    render(payload.session);
  } catch (error) {
    showError(error.message);
  }
});

document.body.addEventListener("click", async (event) => {
  const select = event.target.closest("[data-select]");
  if (select) {
    state.lastConfirm = "";
    await post("/api/select", { schedule_id: select.dataset.select });
  } else if (event.target.id === "recheck") {
    await post("/api/monitor", {});
  } else if (event.target.id === "restore") {
    await post("/api/restore", {});
  }
});

$("approve-check").addEventListener("change", () => {
  $("approve-go").disabled = !$("approve-check").checked;
});

$("approve-stop").addEventListener("click", async () => {
  $("approve-dialog").close();
  if (state.sessionId) await post("/api/approve", { confirmed: false, class_numbers: [] });
});

$("approve-go").addEventListener("click", async () => {
  const numbers = state.session?.confirmation?.class_numbers || [];
  $("approve-dialog").close();
  await post("/api/approve", { confirmed: true, class_numbers: numbers, mode: $("run-mode").value });
  showTab("cart");
});

$("ask").addEventListener("submit", async (event) => {
  event.preventDefault();
  const text = $("question").value.trim();
  if (!text || !state.sessionId) return;
  $("question").value = "";
  state.pinChat = true;
  await post("/api/message", { text });
});

$("run-mode").addEventListener("change", () => {
  $("mode-note-text").textContent = $("run-mode").value === "browser"
    ? "After you approve, Chrome opens MySJSU. You log in. It opens the enrollment shopping cart and selects the semester you chose. Finish Enrolling is never clicked."
    : "Demo cart only. MySJSU is not contacted.";
});

$("new-session").addEventListener("click", () => {
  clearSession();
});

$("chat-toggle").addEventListener("click", () => {
  setChatOpen($("chat-panel").hidden);
});

$("chat-close").addEventListener("click", () => setChatOpen(false));

document.addEventListener("click", (event) => {
  if ($("chat-panel").hidden) return;
  if (event.target.closest(".chat-wrap")) return;
  setChatOpen(false);
});

document.addEventListener("keydown", (event) => {
  if (event.key === "Escape" && !$("chat-panel").hidden) setChatOpen(false);
});

setInterval(refresh, 800);
refresh();
