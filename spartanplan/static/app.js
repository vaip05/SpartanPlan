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
};

const $ = (id) => document.getElementById(id);

function clock(value) {
  return String(value || "10:00").slice(0, 5);
}

function preferences() {
  return {
    term: $("term").value.trim(),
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

async function readFiles(fileList) {
  const documents = [];
  for (const file of fileList) {
    if ((file.type || "").startsWith("image/")) {
      const b64 = await new Promise((resolve, reject) => {
        const reader = new FileReader();
        reader.onload = () => resolve(String(reader.result).split(",")[1] || "");
        reader.onerror = () => reject(reader.error);
        reader.readAsDataURL(file);
      });
      documents.push({ name: file.name, mime: file.type, b64 });
    } else {
      documents.push({ name: file.name, mime: file.type || "text/plain", text: await file.text() });
    }
  }
  return documents;
}

function renderRoster(session) {
  const latest = {};
  for (const item of session?.timeline || []) latest[item.agent] = item.status;
  $("roster").innerHTML = AGENTS.map((agent) => {
    const status = latest[agent] || "";
    return `<li><i class="dot ${escapeHtml(status)}"></i><span>${agent.replace("Agent", "")}</span></li>`;
  }).join("");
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
  const th = head.map((cell) => `<th>${escapeHtml(cell)}</th>`).join("");
  const tr = body
    .map((row) => {
      const online = /online/i.test(row.join(" "));
      return `<tr class="${online ? "is-online" : ""}">${row
        .map((cell, index) => {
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
  $("timeline").innerHTML = items
    .map(
      (item) => `<li class="${escapeHtml(item.status || "")}">
        <div class="who">${escapeHtml(item.agent)}${item.confidence != null ? ` · ${Math.round(item.confidence * 100)}%` : ""}</div>
        <div class="msg">${renderMessage(item.text)}</div>
      </li>`,
    )
    .join("") || `<li class="empty">The coordinator will log each specialist here.</li>`;
  const node = $("timeline");
  node.scrollTop = node.scrollHeight;
}

function renderRequirements(session) {
  const audit = session?.audit;
  const facts = session?.document_facts;
  if (!audit) {
    $("req-summary").textContent = "The degree audit appears here after the documents are read.";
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
  for (const item of facts?.unclear || []) flags.push(`<div class="flag warn"><strong>Unclear, not applied.</strong> ${escapeHtml(item.detail)}</div>`);
  for (const item of facts?.unreadable || []) flags.push(`<div class="flag warn">${escapeHtml(item.name)}: ${escapeHtml(item.reason)}</div>`);
  if (audit.ge_remaining?.length) flags.push(`<div class="flag">GE still open: ${escapeHtml(audit.ge_remaining.join(", "))}</div>`);
  $("flags").innerHTML = flags.join("");
  $("remaining").innerHTML = (audit.remaining || [])
    .map((row) => `<li><strong>${escapeHtml(row.course_id)}</strong> ${escapeHtml(row.title)} · ${row.units} units</li>`)
    .join("") || `<li class="empty">Nothing concrete is left.</li>`;
  $("satisfied").innerHTML = (audit.satisfied || [])
    .map((row) => `<li><strong>${escapeHtml(row.course_id)}</strong> ${escapeHtml(row.grade || "")} · ${escapeHtml(row.evidence_source || "")}</li>`)
    .join("");
  const courses = session.catalog?.courses || [];
  $("evidence").innerHTML = courses
    .map((course) => {
      if (course.missing_from_catalog) {
        return `<details open><summary>${escapeHtml(course.course_id)} · not in the catalog</summary><p>${escapeHtml(course.note || "")}</p></details>`;
      }
      return `<details>
        <summary>${escapeHtml(course.course_id)} · ${escapeHtml(course.title)} · ${course.units} units</summary>
        <p>${escapeHtml(course.description)}</p>
        <p><strong>Prerequisites:</strong> ${escapeHtml(course.prerequisite_text)}</p>
        <p><strong>Corequisites:</strong> ${escapeHtml(course.corequisite_text)}</p>
        <p><strong>Level:</strong> ${escapeHtml(course.level)} · <strong>Category:</strong> ${escapeHtml(course.category)}${course.ge_category ? ` · ${escapeHtml(course.ge_category)}` : ""}</p>
        <p><strong>Usually offered:</strong> ${escapeHtml((course.typical_terms || []).join(", "))}</p>
        <p><strong>Restrictions:</strong> ${escapeHtml(course.restrictions)}</p>
        <p><strong>Related components:</strong> ${escapeHtml((course.related_components || []).map((row) => `${row.component} ${row.section}`).join(", ") || "lecture only")}</p>
        <p class="note">${escapeHtml(course.source)} · confidence ${Math.round((course.confidence || 0) * 100)}%</p>
      </details>`;
    })
    .join("") || `<p class="empty">Catalog evidence shows up after CatalogSearchAgent runs.</p>`;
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
                <th>Location</th>
                <th>Mode</th>
                <th>Open</th>
              </tr>
            </thead>
            <tbody>${rows}</tbody>
          </table>
        </div>
        <ul class="reasons">${reasons}${warnings}</ul>
        <button type="button" data-select="${escapeHtml(schedule.id)}">Select this schedule</button>
      </article>`;
    })
    .join("") || `<p class="empty">Schedules appear after the planner and ranker finish.</p>`;
  const rejected = session?.rejections || session?.eligibility?.rejected || [];
  $("rejections").innerHTML = rejected.length
    ? `<h3>Prerequisite warnings</h3>${rejected
        .map((row) => `<div class="flag warn">${escapeHtml(row.reason)}</div>`)
        .join("")}`
    : "";
}

function renderCart(session) {
  const cart = session?.cart;
  const monitor = session?.monitor;
  if (!cart) {
    $("cart").innerHTML = `<p class="empty">Nothing is in a cart. Selecting a schedule only opens a confirmation.</p>`;
    return;
  }
  const rows = (cart.classes || [])
    .map(
      (meeting) => `<div class="meeting">
        <strong>${escapeHtml(meeting.course_id)} section ${escapeHtml(meeting.section)} (${escapeHtml(meeting.component)})</strong>
        Class ${escapeHtml(meeting.class_number)} · ${escapeHtml(when(meeting))} · ${escapeHtml(meeting.instructor)}
        <div><button type="button" data-close="${escapeHtml(meeting.class_number)}">Simulate this section filling up</button></div>
      </div>`,
    )
    .join("");
  const changes = (monitor?.changes || [])
    .map((change) => `<div class="flag warn">${escapeHtml(change.detail)}</div>`)
    .join("");
  const summary = cart.summary || {};
  const outcome = (items, label) =>
    (items || []).length
      ? `<div class="flag ${label === "successful" ? "ok" : "warn"}"><strong>${escapeHtml(label)}</strong>: ${(items || [])
          .map((item) => `${escapeHtml(item.class_number)}${item.reason ? ` (${escapeHtml(item.reason)})` : ""}`)
          .join("; ")}</div>`
      : "";
  $("cart").innerHTML = `<div class="cart-block">
    <div class="stamp">NOT ENROLLED</div>
    <p><strong>${escapeHtml(cart.system)}</strong></p>
    <p>${escapeHtml(cart.message || "")}</p>
    <p>Status: ${escapeHtml(cart.status)}. Semester: ${escapeHtml(cart.semester || cart.term || "—")}. Finish Enrolling clicked: ${cart.finish_enrolling_clicked ? "yes" : "no"}. Live automation: ${cart.live_automation ? "on" : "off"}.</p>
    <p>Summary — successful: ${summary.successful_count ?? 0}, failed: ${summary.failed_count ?? 0}, skipped: ${summary.skipped_count ?? 0}.</p>
    ${outcome(cart.successful || summary.successful, "successful")}
    ${outcome(cart.failed || summary.failed, "failed")}
    ${outcome(cart.skipped || summary.skipped, "skipped")}
    ${rows}
    <div class="actions">
      <button type="button" id="recheck">Ask if anything filled up</button>
      <button type="button" id="restore">Restore demo seats</button>
    </div>
    ${changes || (monitor ? `<p class="note">${escapeHtml(monitor.message || "")}</p>` : "")}
  </div>`;
}

function render(session) {
  state.session = session;
  if (!session) return;
  $("session-label").textContent = session.student_name ? `${session.student_name} · ${session.id.slice(0, 8)}` : `Session ${session.id.slice(0, 8)}`;
  $("phase-label").textContent = `${session.phase || "working"}${session.pending_task ? ` · ${session.pending_task}` : ""}`;
  renderRoster(session);
  renderTimeline(session);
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
        return `<li class="${full ? "is-full" : ""}"><strong>${escapeHtml(row.course_id)}</strong> section ${escapeHtml(row.section)} (${escapeHtml(row.component)}) · class ${escapeHtml(row.class_number)} · ${escapeHtml(when(row))} · ${escapeHtml(row.instructor)}${full ? " · 0 open seats" : ""}</li>`;
      },
    )
    .join("");
  $("approve-check").checked = false;
  $("approve-go").disabled = true;
  const dialog = $("approve-dialog");
  if (!dialog.open) dialog.showModal();
}

async function refresh() {
  if (!state.sessionId) return;
  try {
    const payload = await api(`/api/session?id=${encodeURIComponent(state.sessionId)}`);
    render(payload.session);
  } catch (error) {
    if (String(error.message).includes("Unknown session")) {
      state.sessionId = "";
      localStorage.removeItem("spartanplan.session");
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
    : "No files selected. The demo uses the four sample exports.";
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
      showError("Choose files first, or run the Maya Chen demo.");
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
  const close = event.target.closest("[data-close]");
  if (select) {
    state.lastConfirm = "";
    await post("/api/select", { schedule_id: select.dataset.select });
  } else if (close) {
    await post("/api/simulate", { class_number: close.dataset.close });
    showTab("cart");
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
  await post("/api/message", { text });
});

$("run-mode").addEventListener("change", () => {
  $("mode-note").textContent = $("run-mode").value === "browser"
    ? "After you approve, headed Google Chrome opens MySJSU. Log in and complete Duo yourself. SpartanPlan then enters the approved class numbers into the shopping cart. Passwords and cookies are never stored. Finish Enrolling is never clicked."
    : "Mock mode never contacts MySJSU. The cart you see is simulated, and final enrollment is not submitted.";
});

setInterval(refresh, 800);
refresh();
