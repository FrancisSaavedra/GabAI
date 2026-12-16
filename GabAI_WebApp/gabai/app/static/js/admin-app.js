
(function () {
  let activeTemplateId = null;
  let cachedFields = [];
  let cachedReqs = [];
  let cachedDocTypes = [];
  let currentAdminId = null;
  let fieldKeyEdited = false;
  let reqTypeFilter = "all";
  let cachedLabels = [];
  let labelFilter = "";
  let auditPage = 1;
  let auditTotalPages = 1;

  const LONG_LABEL_PREFIXES = ["pdf_reminder", "pdf_success", "review_instruction", "voice_", "welcome_"];

  function esc(str) {
    return String(str ?? "")
      .replace(/&/g, "&amp;")
      .replace(/</g, "&lt;")
      .replace(/>/g, "&gt;")
      .replace(/"/g, "&quot;");
  }

  const AUDIT_ACTION_LABELS = {
    LOGIN_SUCCESS: "Signed In",
    LOGOUT: "Signed Out",
    LOGIN_FAILED: "Sign-In Failed",
    STAFF_PDF_VIEWED: "Viewed Request PDF",
    STAFF_REVIEW_UPDATED: "Updated Request Review",
    SESSION_PII_PURGED: "Purged Expired Session Data",
    ADMIN_CREATED_USER: "Created Staff Account",
    ADMIN_UPDATED_USER: "Updated Staff Account",
    ADMIN_CREATED_REQUIREMENT: "Created Document Requirement",
    ADMIN_UPDATED_REQUIREMENT: "Updated Document Requirement",
    ADMIN_DELETED_REQUIREMENT: "Deleted Document Requirement",
    ADMIN_CREATED_TEMPLATE: "Created Form Template",
    ADMIN_UPDATED_TEMPLATE: "Updated Form Template",
    ADMIN_UPLOADED_OFFICIAL_PDF: "Uploaded Official PDF",
    ADMIN_CREATED_FIELD: "Created Form Field",
    ADMIN_UPDATED_FIELD: "Updated Form Field",
    ADMIN_DELETED_FIELD: "Deleted Form Field",
    ADMIN_UPDATED_LABEL: "Updated System Label",
    ADMIN_TRIGGERED_CLEANUP: "Ran Privacy Cleanup",
    RESIDENT_SESSION_STARTED: "Started Resident Request",
    REQUEST_PDF_GENERATED: "Generated Request PDF",
    RESIDENT_FEEDBACK_SUBMITTED: "Submitted Resident Feedback",
    RESIDENT_KIOSK_COMPLETED: "Completed Kiosk Session",
    ADMIN_DB_CREATED_ROLE: "Created Database Role",
    ADMIN_DB_GRANTED: "Granted Database Privileges",
    ADMIN_DB_REVOKED: "Revoked Database Privileges",
  };

  const AUDIT_REASON_LABELS = {
    expired_retention_window: "after the retention window elapsed",
    retention_cleanup: "on demand",
  };

  function humanizeToken(value) {
    const s = String(value ?? "").replace(/[_-]+/g, " ").replace(/\s+/g, " ").trim();
    return s ? s.replace(/\b\w/g, (c) => c.toUpperCase()) : "";
  }

  function auditRole(role) {
    const r = String(role ?? "").toLowerCase();
    if (r === "admin") return "Administrator";
    if (r === "staff") return "Staff";
    if (r === "resident") return "Resident";
    if (r === "system") return "System";
    if (r === "anonymous") return "Anonymous";
    return r ? humanizeToken(r) : "User";
  }

  function auditAction(action) {
    return AUDIT_ACTION_LABELS[action] || humanizeToken(action) || "Unknown Action";
  }

  function auditTarget(type, id, actorRole) {
    const t = String(type ?? "");
    const i = id ? String(id) : "";
    if (t === "staff_account" || t === "staff_user") {
      return `${String(actorRole).toLowerCase() === "admin" ? "Administrator" : "Staff"} Account`;
    }
    if (t === "request_session") return i ? `Request ${i}` : "Request Session";
    if (t === "document_requirement") return i ? `Document Requirement #${i}` : "Document Requirement";
    if (t === "form_template") return i ? `Form Template #${i}` : "Form Template";
    if (t === "form_field") return i ? `Form Field #${i}` : "Form Field";
    if (t === "system_label") return i ? `System Label "${i}"` : "System Label";
    if (t === "db_role") return i ? `Database Role "${i}"` : "Database Role";
    if (t === "system") return "System";
    if (!t && !i) return "—";
    return i ? `${humanizeToken(t)} ${i}` : humanizeToken(t);
  }

  function auditValue(value) {
    if (value === null || value === undefined) return "—";
    if (typeof value === "boolean") return value ? "Yes" : "No";
    if (typeof value === "object") return JSON.stringify(value);
    const s = String(value).replace(/[_-]+/g, " ").trim();
    return s ? s.charAt(0).toUpperCase() + s.slice(1) : s;
  }

  function auditDetails(action, details, targetId, actorRole) {
    const d = details && typeof details === "object" && !Array.isArray(details) ? details : {};
    const role = auditRole(d.role ?? actorRole);
    if (action === "LOGIN_SUCCESS") return `Signed in as ${role} via web portal`;
    if (action === "LOGOUT") return "Signed out of web portal";
    if (action === "LOGIN_FAILED") return "Failed sign-in attempt (invalid credentials)";
    if (action === "STAFF_PDF_VIEWED") {
      const extras = [];
      if (d.input_mode) extras.push(`${humanizeToken(d.input_mode)} input`);
      if (d.language) extras.push(`language: ${auditValue(d.language)}`);
      const tail = extras.length ? ` (${extras.join(", ")})` : "";
      return `Opened PDF preview for request ${targetId || "—"}${tail}`;
    }
    if (action === "SESSION_PII_PURGED") {
      const reason = AUDIT_REASON_LABELS[d.reason] || "after the retention window";
      const where = targetId ? ` for request ${targetId}` : "";
      return `Removed expired resident data${where} ${reason}`;
    }
    const keys = Object.keys(d);
    if (!keys.length) return "Standard portal event";
    if (keys.every((k) => k === "role" || k === "channel")) {
      return `Standard portal activity as ${auditRole(d.role ?? actorRole)}`;
    }
    return keys.map((k) => `${humanizeToken(k)}: ${auditValue(d[k])}`).join(", ");
  }

  function showNotice(msg) {
    const b = document.getElementById("admin-banner");
    document.getElementById("admin-error").classList.add("hidden");
    b.textContent = msg;
    b.classList.remove("hidden");
  }

  function showError(msg) {
    const b = document.getElementById("admin-error");
    document.getElementById("admin-banner").classList.add("hidden");
    b.textContent = msg;
    b.classList.remove("hidden");
  }

  function showUserAlert(msg, type) {
    const el = document.getElementById("user-form-alert");
    el.textContent = msg;
    el.className = `alert ${type === "error" ? "alert-error" : "alert-success"}`;
    el.classList.remove("hidden");
  }

  async function ensureAdmin() {
    try {
      const me = await GabAIApi.request("/api/auth/me");
      GabAIApi.setCsrfToken(me.csrf_token);
      if (me.user.role !== "admin") {
        window.location.href = "/staff";
        return null;
      }
      currentAdminId = me.user.id;
      document.getElementById("admin-user-info").textContent = `${me.user.full_name} (ADMIN)`;
      return me.user;
    } catch (_) {
      window.location.href = "/login";
      return null;
    }
  }

  const DOC_TYPE_LABELS = {
    FORM_1A: "Form 1A (Birth)",
    FORM_2A: "Form 2A (Death)",
    FORM_3A: "Form 3A (Marriage)",
  };
  const INPUT_MODE_LABELS = { text: "Text Input", voice: "Voice Input" };
  const LANGUAGE_LABELS = { fil: "Filipino (fil)", en: "English (en)" };
  const REVIEW_STATUS_LABELS = {
    pending_review: "Pending Review",
    reviewed: "Reviewed",
    needs_correction: "Needs Correction",
  };
  const REVIEW_STATUS_BADGES = {
    pending_review: "badge-warning",
    reviewed: "badge-success",
    needs_correction: "badge-error",
  };

  function renderBreakdownRows(obj, labelMap, badgeMap) {
    const entries = Object.entries(obj || {}).sort((a, b) => b[1] - a[1]);
    const total = entries.reduce((sum, [, v]) => sum + v, 0);
    if (!entries.length) {
      return `<p class="breakdown-empty">No data recorded yet.</p>`;
    }
    return entries
      .map(([key, count]) => {
        const pct = total ? Math.round((count / total) * 100) : 0;
        const label = (labelMap && labelMap[key]) || key;
        const labelHtml =
          badgeMap && badgeMap[key]
            ? `<span class="badge ${badgeMap[key]}">${esc(label)}</span>`
            : `<span class="breakdown-row-label">${esc(label)}</span>`;
        return `
        <div class="breakdown-row">
          <div class="breakdown-row-head">
            ${labelHtml}
            <span class="breakdown-row-count">${count}<span class="breakdown-row-pct"> (${pct}%)</span></span>
          </div>
          <div class="breakdown-bar"><span class="breakdown-bar-fill" style="width: ${pct}%;"></span></div>
        </div>`;
      })
      .join("");
  }

  function renderBreakdownCard(title, innerHtml, wide) {
    return `
      <div class="breakdown-card${wide ? " breakdown-card-wide" : ""}">
        <div class="breakdown-card-title">${esc(title)}</div>
        ${innerHtml}
      </div>`;
  }

  async function loadReports() {
    const r = await GabAIApi.request("/api/admin/reports");
    document.getElementById("rep-total").textContent = r.total_sessions;
    document.getElementById("rep-purged").textContent = r.purged_sessions;
    document.getElementById("rep-flags").textContent = r.total_validation_flags;
    document.getElementById("rep-rating").textContent = r.avg_resident_rating ?? "—";

    const box = document.getElementById("reports-breakdown");
    const aiInfo = r.ai_integration || {};
    const aiStatus = aiInfo.configured
      ? `<span class="badge badge-success" title="AI normalization is active and processing resident answers.">
           Connected &middot; ${esc((aiInfo.provider || "").toUpperCase())} (${esc(aiInfo.model)})
         </span>`
      : `<span class="badge badge-neutral" title="No live AI engine active. GabAI is using its built-in deterministic normalization rules.">
           Static Deterministic Fallback
         </span>`;
    const aiNote = aiInfo.configured
      ? "Gemini AI is connected and normalizing resident answers."
      : "No live AI engine active; answers are normalized by GabAI's built-in deterministic rules.";

    box.innerHTML = [
      renderBreakdownCard(
        "AI Normalization Engine",
        `<div class="breakdown-ai">${aiStatus}</div><p class="breakdown-note">${esc(aiNote)}</p>`,
        true
      ),
      renderBreakdownCard("By Document Type", renderBreakdownRows(r.by_document_type, DOC_TYPE_LABELS)),
      renderBreakdownCard("By Input Mode", renderBreakdownRows(r.by_input_mode, INPUT_MODE_LABELS)),
      renderBreakdownCard("By Language", renderBreakdownRows(r.by_language, LANGUAGE_LABELS)),
      renderBreakdownCard(
        "By Review Status",
        renderBreakdownRows(r.by_review_status, REVIEW_STATUS_LABELS, REVIEW_STATUS_BADGES)
      ),
    ].join("");
  }

  async function loadUsers() {
    const res = await GabAIApi.request("/api/admin/users");
    const tbody = document.getElementById("users-tbody");
    tbody.innerHTML = res.items
      .map((u) => {
        const isSelf = u.id === currentAdminId;
        const actionBtn = u.is_active
          ? `<button type="button" class="btn btn-outline btn-sm toggle-user-btn"
               data-id="${u.id}" data-active="true" data-username="${esc(u.username)}"
               ${isSelf ? 'disabled title="Cannot deactivate your own active account"' : ""}>
               Deactivate
             </button>`
          : `<button type="button" class="btn btn-outline btn-sm toggle-user-btn"
               data-id="${u.id}" data-active="false" data-username="${esc(u.username)}">
               Activate
             </button>`;
        return `
      <tr>
        <td><strong>${esc(u.username)}</strong>${isSelf ? ' <span class="badge badge-neutral">You</span>' : ""}</td>
        <td>${esc(u.full_name)}</td>
        <td><span class="badge badge-neutral">${esc(u.role.toUpperCase())}</span></td>
        <td>${u.is_active ? `<span class="badge badge-success">Active</span>` : `<span class="badge badge-error">Inactive</span>`}</td>
        <td>${u.last_login_at ? esc(new Date(u.last_login_at).toLocaleString()) : '<span class="table-muted">Never</span>'}</td>
        <td>${actionBtn}</td>
      </tr>`;
      })
      .join("");

    tbody.querySelectorAll(".toggle-user-btn").forEach((btn) => {
      btn.addEventListener("click", async () => {
        if (btn.disabled) return;
        const nextActive = btn.dataset.active !== "true";
        const name = btn.dataset.username || "this account";
        const prompt = nextActive
          ? `Activate account "${name}"? They will be able to sign in again.`
          : `Deactivate account "${name}"? They will no longer be able to sign in.`;
        if (!confirm(prompt)) return;
        btn.disabled = true;
        try {
          await GabAIApi.request(`/api/admin/users/${btn.dataset.id}`, {
            method: "PATCH",
            body: JSON.stringify({ is_active: nextActive }),
          });
          showNotice(`Account "${name}" ${nextActive ? "activated" : "deactivated"}.`);
          await loadUsers();
        } catch (err) {
          showError(err.message);
          btn.disabled = false;
        }
      });
    });
  }

  async function loadTemplates() {
    const res = await GabAIApi.request("/api/admin/templates");
    const tbody = document.getElementById("templates-tbody");
    tbody.innerHTML = res.items
      .map(
        (t) => `
      <tr>
        <td><strong>${esc(t.document_code)}</strong></td>
        <td>${esc(t.name)}</td>
        <td>${esc(t.version)}</td>
        <td>${esc(t.paper_size)}</td>
        <td>${t.is_sample_template ? `<span class="badge badge-warning">Sample</span>` : `<span class="badge badge-success">Official</span>`}</td>
        <td>${t.field_count}</td>
        <td>
          <button type="button" class="btn btn-secondary btn-sm edit-fields-btn" data-id="${t.id}" data-name="${esc(t.name)}">
            Edit Fields
          </button>
        </td>
      </tr>`
      )
      .join("");

    tbody.querySelectorAll(".edit-fields-btn").forEach((btn) => {
      btn.addEventListener("click", () => openFieldsEditor(Number(btn.dataset.id), btn.dataset.name));
    });
  }

  const RULE_KEYS = new Set([
    "choices",
    "min_length",
    "max_length",
    "min_value",
    "max_value",
    "min_year",
    "name_format",
    "phone_ph",
    "no_future_date",
    "require_full_address",
    "require_city_province",
  ]);

  function summarizeRules(rules) {
    if (!rules || !Object.keys(rules).length) {
      return `<span class="table-muted">None</span>`;
    }
    const chips = [];
    if (Array.isArray(rules.choices) && rules.choices.length) chips.push(`${rules.choices.length} choices`);
    if (rules.min_length != null || rules.max_length != null) {
      chips.push(`length ${rules.min_length ?? "—"}–${rules.max_length ?? "—"}`);
    }
    if (rules.min_value != null || rules.max_value != null) {
      chips.push(`value ${rules.min_value ?? "—"}–${rules.max_value ?? "—"}`);
    }
    if (rules.min_year != null) chips.push(`min year ${rules.min_year}`);
    if (rules.name_format) chips.push("name format");
    if (rules.phone_ph) chips.push("PH phone");
    if (rules.no_future_date) chips.push("no future date");
    if (rules.require_full_address) chips.push("full address");
    if (rules.require_city_province) chips.push("city / province");
    const extra = Object.keys(rules).filter((k) => !RULE_KEYS.has(k)).length;
    if (extra) chips.push(`${extra} more`);
    return chips.map((c) => `<span class="json-chip">${esc(c)}</span>`).join(" ");
  }

  const KNOWN_RULE_KEYS = new Set([
    "min_length",
    "max_length",
    "min_value",
    "max_value",
    "min_year",
    "no_future_date",
    "phone_ph",
    "require_city_province",
    "require_full_address",
    "name_format",
    "choices",
  ]);

  function slugifyKey(str) {
    return String(str || "")
      .toLowerCase()
      .replace(/[^a-z0-9]+/g, "_")
      .replace(/^_+|_+$/g, "")
      .replace(/_{2,}/g, "_");
  }

  function applyAutoKey() {
    if (fieldKeyEdited) return;
    const en = document.getElementById("fld-label-en").value.trim();
    const fil = document.getElementById("fld-label-fil").value.trim();
    const src = en || fil;
    if (!src) return;
    document.getElementById("fld-key").value = slugifyKey(src);
  }

  function clearJsonError(target) {
    const err = document.getElementById(`${target}-error`);
    if (err) {
      err.textContent = "";
      err.classList.add("hidden");
    }
  }

  function validateJsonLive(target) {
    const el = document.getElementById(target);
    const err = document.getElementById(`${target}-error`);
    const raw = el.value.trim();
    if (!raw) {
      clearJsonError(target);
      return true;
    }
    try {
      const obj = JSON.parse(raw);
      if (!obj || typeof obj !== "object" || Array.isArray(obj)) {
        throw new Error("must be a JSON object, e.g. {}");
      }
      clearJsonError(target);
      return true;
    } catch (e) {
      err.textContent = `Invalid JSON: ${e.message}`;
      err.classList.remove("hidden");
      return false;
    }
  }

  function setNumField(id, value) {
    document.getElementById(id).value = value === undefined || value === null ? "" : String(value);
  }

  function numField(id) {
    const raw = document.getElementById(id).value.trim();
    if (raw === "") return null;
    const n = Number(raw);
    return Number.isFinite(n) ? n : null;
  }

  function populateRulesControls(rules) {
    rules = rules || {};
    setNumField("rule-min-length", rules.min_length);
    setNumField("rule-max-length", rules.max_length);
    setNumField("rule-min-value", rules.min_value);
    setNumField("rule-max-value", rules.max_value);
    setNumField("rule-min-year", rules.min_year);
    document.getElementById("rule-no-future-date").checked = !!rules.no_future_date;
    document.getElementById("rule-phone-ph").checked = !!rules.phone_ph;
    document.getElementById("rule-require-city").checked = !!rules.require_city_province;
    document.getElementById("rule-require-address").checked = !!rules.require_full_address;
    document.getElementById("rule-name-format").checked = !!rules.name_format;
    renderChoices(rules.choices || []);
  }

  function knownRules() {
    const r = {};
    const numerics = {
      min_length: "rule-min-length",
      max_length: "rule-max-length",
      min_value: "rule-min-value",
      max_value: "rule-max-value",
      min_year: "rule-min-year",
    };
    for (const [key, id] of Object.entries(numerics)) {
      const v = numField(id);
      if (v !== null) r[key] = v;
    }
    const bools = {
      no_future_date: "rule-no-future-date",
      phone_ph: "rule-phone-ph",
      require_city_province: "rule-require-city",
      require_full_address: "rule-require-address",
      name_format: "rule-name-format",
    };
    for (const [key, id] of Object.entries(bools)) {
      if (document.getElementById(id).checked) r[key] = true;
    }
    if (document.getElementById("fld-type").value === "select") {
      const choices = collectChoices();
      if (choices.length) r.choices = choices;
    }
    return r;
  }

  function mergeJsonWithControls(target, known, knownKeys) {
    let base = {};
    const raw = document.getElementById(target).value.trim();
    if (raw) {
      base = JSON.parse(raw);
      if (!base || typeof base !== "object" || Array.isArray(base)) base = {};
    }
    for (const key of Object.keys(base)) {
      if (knownKeys.has(key)) delete base[key];
    }
    return Object.assign(base, known);
  }

  function syncRulesJson() {
    const el = document.getElementById("fld-rules");
    let base = {};
    try {
      const cur = JSON.parse(el.value.trim() || "{}");
      if (cur && typeof cur === "object" && !Array.isArray(cur)) base = cur;
    } catch (_) {
      base = {};
    }
    for (const key of Object.keys(base)) {
      if (KNOWN_RULE_KEYS.has(key)) delete base[key];
    }
    el.value = JSON.stringify(Object.assign(base, knownRules()), null, 2);
    clearJsonError("fld-rules");
  }

  function addChoiceRow(choice) {
    const list = document.getElementById("choices-list");
    const row = document.createElement("div");
    row.className = "choice-row";

    const makeInput = (cls, placeholder) => {
      const inp = document.createElement("input");
      inp.type = "text";
      inp.className = `input-md ${cls}`;
      inp.placeholder = placeholder;
      return inp;
    };
    const valueInp = makeInput("choice-value", "Auto from English label");
    const filInp = makeInput("choice-label-fil", "Filipino text");
    const enInp = makeInput("choice-label-en", "English text");
    valueInp.value = choice?.value ?? "";
    filInp.value = choice?.label_fil ?? "";
    enInp.value = choice?.label_en ?? "";

    let valueEdited = Boolean(valueInp.value.trim() && valueInp.value !== enInp.value);
    valueInp.addEventListener("input", () => {
      valueEdited = valueInp.value.trim() !== "";
    });
    enInp.addEventListener("input", () => {
      if (!valueEdited) valueInp.value = enInp.value;
    });

    const removeBtn = document.createElement("button");
    removeBtn.type = "button";
    removeBtn.className = "btn btn-danger btn-sm choice-remove-btn";
    removeBtn.title = "Remove choice";
    removeBtn.textContent = "\u00d7";
    removeBtn.addEventListener("click", () => {
      row.remove();
      syncRulesJson();
    });

    row.append(valueInp, filInp, enInp, removeBtn);
    list.appendChild(row);
  }

  function renderChoices(choices) {
    const list = document.getElementById("choices-list");
    list.innerHTML = "";
    (choices || []).forEach(addChoiceRow);
    if (!choices || !choices.length) addChoiceRow(null);
  }

  function collectChoices() {
    const rows = document.querySelectorAll("#choices-list .choice-row");
    const out = [];
    rows.forEach((row) => {
      const value = row.querySelector(".choice-value").value.trim();
      const labelFil = row.querySelector(".choice-label-fil").value.trim();
      const labelEn = row.querySelector(".choice-label-en").value.trim();
      if (!value && !labelFil && !labelEn) return;
      const v = value || labelEn || labelFil;
      out.push({ value: v, label_fil: labelFil || v, label_en: labelEn || v });
    });
    return out;
  }

  function updateChoicesVisibility() {
    const isSelect = document.getElementById("fld-type").value === "select";
    document.getElementById("choices-editor").classList.toggle("hidden", !isSelect);
    if (isSelect && !document.querySelector("#choices-list .choice-row")) {
      addChoiceRow(null);
    }
  }

  async function openFieldsEditor(templateId, templateName) {
    activeTemplateId = templateId;
    document.getElementById("fields-editor-card").classList.remove("hidden");
    document.getElementById("fields-editor-title").textContent = `Fields: ${templateName}`;
    const res = await GabAIApi.request(`/api/admin/templates/${templateId}/fields`);
    cachedFields = res.items;

    const tbody = document.getElementById("fields-tbody");
    tbody.innerHTML = cachedFields
      .map(
        (f) => `
      <tr data-field-row="${f.id}">
        <td>${f.sort_order}</td>
        <td class="key-cell" title="${esc(f.field_key)}"><code>${esc(f.field_key)}</code></td>
        <td>${esc(f.field_type)}</td>
        <td class="question-cell" title="FIL: ${esc(f.question_fil)}&#10;EN: ${esc(f.question_en || "Missing EN")}"><div class="question-text">${esc(f.question_fil)}</div>${
          (f.question_en || "").trim()
            ? `<div class="question-text-en"><span class="q-lang">EN:</span>${esc(f.question_en)}</div>`
            : `<div class="question-text-en is-missing">Missing EN</div>`
        }</td>
        <td class="rules-cell">${summarizeRules(f.validation_rules)}</td>
        <td class="actions-cell">
          <button type="button" class="btn btn-secondary btn-sm edit-fld-btn" data-id="${f.id}">Edit</button>
          <button type="button" class="btn btn-danger btn-sm del-fld-btn" data-id="${f.id}">Delete</button>
        </td>
      </tr>`
      )
      .join("");

    tbody.querySelectorAll(".edit-fld-btn").forEach((b) => {
      b.addEventListener("click", () => {
        const f = cachedFields.find((x) => x.id === Number(b.dataset.id));
        if (!f) return;
        document.getElementById("edit-field-id").value = f.id;
        document.getElementById("fld-key").value = f.field_key;
        document.getElementById("fld-type").value = f.field_type;
        document.getElementById("fld-order").value = f.sort_order;
        document.getElementById("fld-label-fil").value = f.label_fil;
        document.getElementById("fld-label-en").value = f.label_en;
        document.getElementById("fld-required").checked = f.is_required;
        document.getElementById("fld-confirm").checked = f.requires_confirmation;
        document.getElementById("fld-q-fil").value = f.question_fil;
        document.getElementById("fld-q-en").value = f.question_en;
        updateChoicesVisibility();
        populateRulesControls(f.validation_rules || {});
        document.getElementById("fld-rules").value = JSON.stringify(f.validation_rules || {}, null, 2);
        fieldKeyEdited = true;
        clearFieldJsonErrors();
        highlightEditingRow(f.id);
        document.getElementById("field-form").scrollIntoView({ behavior: "smooth", block: "start" });
      });
    });

    tbody.querySelectorAll(".del-fld-btn").forEach((b) => {
      b.addEventListener("click", async () => {
        const f = cachedFields.find((x) => x.id === Number(b.dataset.id));
        const label = f ? f.field_key : "this field";
        if (!confirm(`Delete the field "${label}"? This cannot be undone.`)) return;
        try {
          await GabAIApi.request(`/api/admin/fields/${b.dataset.id}`, { method: "DELETE" });
          showNotice("Deleted form field.");
          await openFieldsEditor(activeTemplateId, templateName);
        } catch (err) {
          showError(err.message);
        }
      });
    });

    const editingId = document.getElementById("edit-field-id").value;
    if (editingId) highlightEditingRow(editingId);
  }

  function highlightEditingRow(fieldId) {
    const tbody = document.getElementById("fields-tbody");
    if (!tbody) return;
    tbody.querySelectorAll("tr").forEach((tr) => {
      tr.classList.toggle("editing-row", tr.dataset.fieldRow === String(fieldId));
    });
  }

  function clearFieldJsonErrors() {
    ["fld-rules-error"].forEach((id) => {
      const el = document.getElementById(id);
      if (el) {
        el.textContent = "";
        el.classList.add("hidden");
      }
    });
  }

  async function loadRequirements() {
    const res = await GabAIApi.request("/api/admin/requirements");
    cachedDocTypes = res.document_types;
    cachedReqs = res.items;

    const sel = document.getElementById("req-doc-type");
    sel.innerHTML = cachedDocTypes
      .map((dt) => `<option value="${dt.id}">${esc(dt.code)} — ${esc(dt.name_en)}</option>`)
      .join("");

    const filter = document.getElementById("req-filter-type");
    filter.innerHTML =
      `<option value="all">All</option>` +
      cachedDocTypes
        .map((dt) => `<option value="${esc(dt.code)}">${esc(dt.code)} — ${esc(dt.name_en)}</option>`)
        .join("");
    filter.value = reqTypeFilter;

    renderReqRows();
  }

  function renderReqRows() {
    const dtMap = Object.fromEntries(cachedDocTypes.map((d) => [d.id, d.code]));
    const tbody = document.getElementById("reqs-tbody");
    const rows = cachedReqs.filter(
      (r) => reqTypeFilter === "all" || dtMap[r.document_type_id] === reqTypeFilter
    );

    if (!rows.length) {
      tbody.innerHTML = `<tr><td colspan="5" class="table-muted" style="text-align:center; padding:18px 0;">No requirements to show for this filter.</td></tr>`;
      return;
    }

    tbody.innerHTML = rows
      .map(
        (r) => `
      <tr>
        <td><strong>${esc(dtMap[r.document_type_id] || "")}</strong></td>
        <td>${r.sort_order}</td>
        <td class="req-title-cell" title="FIL: ${esc(r.title_fil)}&#10;EN: ${esc(r.title_en || "—")}">
          <div class="req-title-fil">${esc(r.title_fil)}</div>
          <div class="req-title-en">${esc(r.title_en || "—")}</div>
        </td>
        <td>${r.is_placeholder ? `<span class="badge badge-warning">Placeholder</span>` : `<span class="badge badge-success">Verified</span>`}</td>
        <td style="white-space: nowrap;">
          <button type="button" class="btn btn-secondary btn-sm edit-req-btn" data-id="${r.id}">Edit</button>
          <button type="button" class="btn btn-danger btn-sm del-req-btn" data-id="${r.id}">Delete</button>
        </td>
      </tr>`
      )
      .join("");

    tbody.querySelectorAll(".edit-req-btn").forEach((b) => {
      b.addEventListener("click", () => {
        const r = cachedReqs.find((x) => x.id === Number(b.dataset.id));
        if (!r) return;
        document.getElementById("edit-req-id").value = r.id;
        document.getElementById("req-doc-type").value = r.document_type_id;
        document.getElementById("req-order").value = r.sort_order;
        document.getElementById("req-title-fil").value = r.title_fil;
        document.getElementById("req-title-en").value = r.title_en;
        document.getElementById("req-det-fil").value = r.details_fil;
        document.getElementById("req-det-en").value = r.details_en;
        document.getElementById("req-placeholder").checked = r.is_placeholder;
      });
    });

    tbody.querySelectorAll(".del-req-btn").forEach((b) => {
      b.addEventListener("click", async () => {
        if (!confirm("Delete this requirement?")) return;
        await GabAIApi.request(`/api/admin/requirements/${b.dataset.id}`, { method: "DELETE" });
        showNotice("Deleted requirement.");
        await loadRequirements();
      });
    });
  }

  function isLongLabel(key) {
    return LONG_LABEL_PREFIXES.some((p) => key === p || key.startsWith(p));
  }

  function autoGrowTextarea(ta) {
    ta.style.height = "auto";
    ta.style.height = `${ta.scrollHeight}px`;
  }

  function setLabelFeedback(id, text, tone, title) {
    const fb = document.querySelector(`.lbl-feedback[data-id="${id}"]`);
    if (!fb) return;
    fb.textContent = text;
    fb.title = title || "";
    fb.className = "lbl-feedback" + (tone ? ` is-${tone}` : "");
  }

  async function loadLabels() {
    const res = await GabAIApi.request("/api/admin/labels");
    cachedLabels = res.items || [];
    renderLabels();
  }

  function renderLabels() {
    const tbody = document.getElementById("labels-tbody");
    const q = labelFilter.trim().toLowerCase();
    const items = cachedLabels.filter(
      (l) =>
        !q ||
        l.label_key.toLowerCase().includes(q) ||
        (l.text_fil || "").toLowerCase().includes(q) ||
        (l.text_en || "").toLowerCase().includes(q)
    );

    if (!items.length) {
      tbody.innerHTML = `<tr><td colspan="4" class="table-muted">No labels match your search.</td></tr>`;
      return;
    }

    tbody.innerHTML = items
      .map((l) => {
        const long = isLongLabel(l.label_key);
        const filField = long
          ? `<textarea class="textarea-md lbl-fil-inp lbl-auto" data-id="${l.id}" rows="2">${esc(l.text_fil)}</textarea>`
          : `<input type="text" class="input-md lbl-fil-inp" data-id="${l.id}" value="${esc(l.text_fil)}" />`;
        const enField = long
          ? `<textarea class="textarea-md lbl-en-inp lbl-auto" data-id="${l.id}" rows="2">${esc(l.text_en)}</textarea>`
          : `<input type="text" class="input-md lbl-en-inp" data-id="${l.id}" value="${esc(l.text_en)}" />`;
        return `
      <tr>
        <td class="lbl-key-cell"><code>${esc(l.label_key)}</code></td>
        <td>${filField}</td>
        <td>${enField}</td>
        <td class="lbl-actions-cell">
          <button type="button" class="btn btn-primary btn-sm save-lbl-btn" data-id="${l.id}">Save</button>
          <span class="lbl-feedback" data-id="${l.id}" aria-live="polite"></span>
        </td>
      </tr>`;
      })
      .join("");

    tbody.querySelectorAll(".lbl-auto").forEach(autoGrowTextarea);

    tbody.querySelectorAll(".lbl-fil-inp, .lbl-en-inp").forEach((inp) => {
      inp.addEventListener("input", () => {
        if (inp.classList.contains("lbl-auto")) autoGrowTextarea(inp);
        const rec = cachedLabels.find((x) => String(x.id) === inp.dataset.id);
        if (rec) rec[inp.classList.contains("lbl-fil-inp") ? "text_fil" : "text_en"] = inp.value;
        setLabelFeedback(inp.dataset.id, "", "");
      });
    });

    tbody.querySelectorAll(".save-lbl-btn").forEach((b) => {
      b.addEventListener("click", async () => {
        const id = b.dataset.id;
        const text_fil = tbody.querySelector(`.lbl-fil-inp[data-id="${id}"]`).value;
        const text_en = tbody.querySelector(`.lbl-en-inp[data-id="${id}"]`).value;
        b.disabled = true;
        setLabelFeedback(id, "Saving…", "muted");
        try {
          await GabAIApi.request(`/api/admin/labels/${id}`, {
            method: "PUT",
            body: JSON.stringify({ text_fil, text_en }),
          });
          setLabelFeedback(id, "Saved", "ok");
        } catch (err) {
          setLabelFeedback(id, "Error", "err", err.message);
          showError(err.message);
        } finally {
          b.disabled = false;
        }
      });
    });
  }

  async function loadAuditActions() {
    const sel = document.getElementById("admin-audit-filter");
    if (!sel) return;
    try {
      const res = await GabAIApi.request("/api/admin/audit-log-actions");
      const current = sel.value;
      sel.innerHTML =
        `<option value="">All actions</option>` +
        res.items
          .map(
            (a) =>
              `<option value="${esc(a.action)}">${esc(auditAction(a.action))} (${Number(a.count).toLocaleString()})</option>`
          )
          .join("");
      sel.value = current;
    } catch (_) {
    }
  }

  async function loadAuditLogs() {
    const filterEl = document.getElementById("admin-audit-filter");
    const params = new URLSearchParams({ page: String(auditPage), page_size: "50" });
    if (filterEl && filterEl.value) params.set("action", filterEl.value);
    const res = await GabAIApi.request(`/api/admin/audit-logs?${params.toString()}`);

    const tbody = document.getElementById("admin-audit-tbody");
    tbody.innerHTML = res.items.length
      ? res.items
          .map(
            (a) => `
      <tr>
        <td>${esc(new Date(a.created_at).toLocaleString())}</td>
        <td>${esc(auditRole(a.actor_role))}</td>
        <td><strong>${esc(auditAction(a.action))}</strong></td>
        <td>${esc(auditTarget(a.target_type, a.target_id, a.actor_role))}</td>
        <td>${esc(auditDetails(a.action, a.details, a.target_id, a.actor_role))}</td>
      </tr>`
          )
          .join("")
      : `<tr><td colspan="5" class="table-muted">No audit events found.</td></tr>`;

    auditTotalPages = res.pages || 1;
    const start = res.total ? (res.page - 1) * res.page_size + 1 : 0;
    const end = Math.min(res.total, res.page * res.page_size);
    const statusEl = document.getElementById("admin-audit-status");
    if (statusEl) {
      statusEl.textContent = `${start.toLocaleString()}–${end.toLocaleString()} of ${res.total.toLocaleString()} events · Page ${res.page} of ${res.pages}`;
    }
    const prev = document.getElementById("admin-audit-prev");
    const next = document.getElementById("admin-audit-next");
    if (prev) prev.disabled = res.page <= 1;
    if (next) next.disabled = res.page >= res.pages;
  }

  const DB_PRIV_KINDS = {
    SCHEMA: ["USAGE", "CREATE"],
    ALL_TABLES: ["SELECT", "INSERT", "UPDATE", "DELETE"],
    TABLE: ["SELECT", "INSERT", "UPDATE", "DELETE"],
    ALL_SEQUENCES: ["USAGE", "SELECT", "UPDATE"],
    SEQUENCE: ["USAGE", "SELECT", "UPDATE"],
  };

  function dbKindNeedsObject(kind) {
    return kind === "TABLE" || kind === "SEQUENCE";
  }

  function setDbSql(sql, note) {
    document.getElementById("db-sql-alert").classList.add("hidden");
    document.getElementById("db-sql-output").textContent = note ? `-- ${note}\n${sql}` : sql;
  }

  function showDbSqlError(msg) {
    const alert = document.getElementById("db-sql-alert");
    alert.textContent = msg;
    alert.classList.remove("hidden");
  }

  function privBadges(privs) {
    if (!privs || !privs.length) return `<span class="table-muted">—</span>`;
    return privs.map((p) => `<span class="badge badge-success">${esc(p)}</span>`).join(" ");
  }

  function renderDbPrivSummary(data) {
    const section = (title, rows, label) =>
      `<div style="margin-bottom: 14px;">
        <h4 class="panel-subtitle" style="margin: 0 0 6px;">${esc(title)}</h4>
        ${
          rows.length
            ? `<div class="table-wrap"><table class="data-table">
                 <thead><tr><th>${esc(label)}</th><th>Privileges</th></tr></thead>
                 <tbody>${rows.join("")}</tbody></table></div>`
            : `<p class="table-muted">None.</p>`
        }
      </div>`;

    return (
      section(
        "Schema privileges",
        (data.schemas || []).map(
          (s) => `<tr><td><strong>${esc(s.schema)}</strong></td><td>${privBadges(s.privileges)}</td></tr>`
        ),
        "Schema"
      ) +
      section(
        "Table privileges",
        (data.tables || []).map(
          (t) =>
            `<tr><td>${esc(t.schema)}.<strong>${esc(t.name)}</strong></td><td>${privBadges(t.privileges)}</td></tr>`
        ),
        "Table"
      ) +
      section(
        "Sequence privileges",
        (data.sequences || []).map(
          (s) =>
            `<tr><td>${esc(s.schema)}.<strong>${esc(s.name)}</strong></td><td>${privBadges(s.privileges)}</td></tr>`
        ),
        "Sequence"
      )
    );
  }

  async function loadDbRoles() {
    const res = await GabAIApi.request("/api/admin/db/roles");
    const roles = res.items.filter((r) => r.name !== "gabai_app");
    const tbody = document.getElementById("db-roles-tbody");
    tbody.innerHTML = roles.length
      ? roles
          .map(
            (r) => `
      <tr>
        <td><strong>${esc(r.name)}</strong></td>
        <td>${r.can_login ? "Yes" : "No"}</td>
        <td>${r.is_super ? "Yes" : "No"}</td>
        <td>${r.can_create_db ? "Yes" : "No"}</td>
        <td>${r.can_create_role ? "Yes" : "No"}</td>
      </tr>`
          )
          .join("")
      : `<tr><td colspan="5" class="table-muted">No roles found.</td></tr>`;

    const sel = document.getElementById("db-priv-role");
    const current = sel.value;
    sel.innerHTML =
      `<option value="">— select a role —</option>` +
      roles.map((r) => `<option value="${esc(r.name)}">${esc(r.name)}</option>`).join("");
    sel.value = roles.some((r) => r.name === current) ? current : "";
    return roles;
  }

  async function loadDbObjects() {
    const kind = document.getElementById("db-priv-kind").value;
    const schema = document.getElementById("db-priv-schema").value;
    const wrap = document.getElementById("db-priv-object-wrap");
    const sel = document.getElementById("db-priv-object");
    const needs = dbKindNeedsObject(kind);
    wrap.classList.toggle("hidden", !needs);
    if (!needs) {
      sel.innerHTML = "";
      return;
    }
    const wantSeq = kind === "SEQUENCE";
    try {
      const res = await GabAIApi.request(`/api/admin/db/objects?schema_name=${encodeURIComponent(schema)}`);
      const list = wantSeq ? res.sequences : res.tables;
      sel.innerHTML = list.length
        ? list.map((n) => `<option value="${esc(n)}">${esc(n)}</option>`).join("")
        : `<option value="">(no ${wantSeq ? "sequences" : "tables"})</option>`;
    } catch (err) {
      sel.innerHTML = `<option value="">(failed to load)</option>`;
      showDbSqlError(err.message);
    }
  }

  function renderDbPrivOptions(kind) {
    const privs = DB_PRIV_KINDS[kind] || [];
    document.getElementById("db-priv-options").innerHTML = privs
      .map((p) => `<label><input type="checkbox" value="${esc(p)}" checked /> ${esc(p)}</label>`)
      .join("");
  }

  async function loadDbPrivileges(role) {
    const currentEl = document.getElementById("db-priv-current");
    const box = document.getElementById("db-priv-summary");
    if (!role) {
      currentEl.textContent = "(select a role)";
      box.innerHTML = `<p class="table-muted">Choose a role above to view its schema, table, and sequence privileges.</p>`;
      return;
    }
    currentEl.textContent = role;
    try {
      const res = await GabAIApi.request(`/api/admin/db/privileges?role=${encodeURIComponent(role)}`);
      box.innerHTML = renderDbPrivSummary(res);
    } catch (err) {
      box.innerHTML = `<p class="table-muted">${esc(err.message)}</p>`;
    }
  }

  function collectDbPrivBody() {
    const kind = document.getElementById("db-priv-kind").value;
    return {
      role: document.getElementById("db-priv-role").value,
      kind,
      schema_name: document.getElementById("db-priv-schema").value,
      object_name: dbKindNeedsObject(kind) ? document.getElementById("db-priv-object").value : null,
      privileges: Array.from(document.querySelectorAll("#db-priv-options input:checked")).map((c) => c.value),
    };
  }

  async function submitDbPrivChange(action, dryRun) {
    const body = collectDbPrivBody();
    if (!body.role) return showDbSqlError("Select a role first.");
    if (!body.privileges.length) return showDbSqlError("Select at least one privilege.");
    if (dbKindNeedsObject(body.kind) && !body.object_name) return showDbSqlError("Select an object first.");

    const path = action === "GRANT" ? "/grant" : "/revoke";
    try {
      const res = await GabAIApi.request(`/api/admin/db${path}${dryRun ? "?dry_run=true" : ""}`, {
        method: "POST",
        body: JSON.stringify(body),
      });
      setDbSql(res.sql, dryRun ? `Preview only — not executed` : `Executed ${action}`);
      if (!dryRun) {
        showNotice(`${action} applied to role "${body.role}".`);
        await loadDbPrivileges(body.role);
      }
    } catch (err) {
      showDbSqlError(err.message);
    }
  }

  async function submitDbRole(dryRun) {
    const name = document.getElementById("db-role-name").value.trim();
    if (!name) return showDbSqlError("Enter a role name.");
    const body = {
      name,
      can_login: document.getElementById("db-role-login").checked,
      password: document.getElementById("db-role-password").value || null,
      can_create_db: document.getElementById("db-role-createdb").checked,
      can_create_role: document.getElementById("db-role-createrole").checked,
    };
    try {
      const res = await GabAIApi.request(`/api/admin/db/roles${dryRun ? "?dry_run=true" : ""}`, {
        method: "POST",
        body: JSON.stringify(body),
      });
      setDbSql(res.sql, dryRun ? "Preview only — not executed" : "Executed CREATE ROLE");
      if (!dryRun) {
        showNotice(`Role "${name}" created.`);
        document.getElementById("db-role-form").reset();
        await loadDbRoles();
      }
    } catch (err) {
      showDbSqlError(err.message);
    }
  }

  function bindDbRolesEvents() {
    const kindSel = document.getElementById("db-priv-kind");
    const schemaSel = document.getElementById("db-priv-schema");
    const roleSel = document.getElementById("db-priv-role");
    if (!kindSel) return;

    kindSel.addEventListener("change", () => {
      renderDbPrivOptions(kindSel.value);
      loadDbObjects();
    });
    schemaSel.addEventListener("change", loadDbObjects);
    roleSel.addEventListener("change", () => loadDbPrivileges(roleSel.value));

    document.getElementById("btn-db-role-preview").addEventListener("click", () => submitDbRole(true));
    document.getElementById("db-role-form").addEventListener("submit", (e) => {
      e.preventDefault();
      submitDbRole(false);
    });
    document.getElementById("btn-db-priv-preview").addEventListener("click", () => submitDbPrivChange("GRANT", true));
    document.getElementById("btn-db-grant").addEventListener("click", () => submitDbPrivChange("GRANT", false));
    document.getElementById("btn-db-revoke").addEventListener("click", () => submitDbPrivChange("REVOKE", false));
    document.getElementById("btn-refresh-dbroles").addEventListener("click", async () => {
      await loadDbRoles();
      await loadDbPrivileges(roleSel.value);
    });

    renderDbPrivOptions(kindSel.value);
    loadDbObjects();
  }

  const HA_STATUS_META = {
    healthy: { label: "HEALTHY", cls: "badge-success" },
    degraded: { label: "DEGRADED", cls: "badge-warning" },
    failover: { label: "PRIMARY DOWN / FAILOVER", cls: "badge-error" },
  };

  function fmtBytes(n) {
    if (n === null || n === undefined) return "—";
    if (n < 1024) return `${n} B`;
    const units = ["KB", "MB", "GB", "TB"];
    let v = n / 1024;
    let i = 0;
    while (v >= 1024 && i < units.length - 1) {
      v /= 1024;
      i += 1;
    }
    return `${v.toFixed(2)} ${units[i]}`;
  }

  function haMetaRows(rows) {
    return rows
      .map(([k, v]) => {
        const val = v === null || v === undefined || v === "" ? "—" : esc(String(v));
        return `<div class="ha-meta-row"><dt class="ha-meta-key">${esc(k)}</dt><dd class="ha-meta-val" style="margin: 0;">${val}</dd></div>`;
      })
      .join("");
  }

  function setHaBadge(el, key, text) {
    const meta = HA_STATUS_META[key] || { label: (key || "—").toUpperCase(), cls: "badge-neutral" };
    el.className = `badge ${meta.cls}`;
    el.textContent = text || meta.label;
  }

  async function loadDbHealth() {
    const statusEl = document.getElementById("dbhealth-status");
    if (!statusEl) return;
    const alertEl = document.getElementById("dbhealth-alert");
    alertEl.classList.add("hidden");
    try {
      const res = await GabAIApi.request("/api/admin/db/health");
      const p = res.primary || {};
      const s = res.standby || {};
      const replicas = p.replicas || [];

      setHaBadge(statusEl, res.status);
      document.getElementById("dbhealth-checked").textContent = res.checked_at
        ? `Checked ${new Date(res.checked_at).toLocaleString()}`
        : "";

      const pRoleEl = document.getElementById("dbhealth-primary-role");
      setHaBadge(pRoleEl, p.in_recovery ? "failover" : "healthy", (p.role || "—").toUpperCase());
      document.getElementById("dbhealth-primary-meta").innerHTML = haMetaRows([
        ["Host", p.server_addr],
        ["Port", p.server_port],
        ["Version", p.version],
        ["Database", p.database],
        ["Current WAL LSN", p.current_lsn],
        ["Replicas connected", replicas.length],
      ]);

      const sRoleEl = document.getElementById("dbhealth-standby-role");
      const sMetaEl = document.getElementById("dbhealth-standby-meta");
      if (!s.configured) {
        sRoleEl.className = "badge badge-neutral";
        sRoleEl.textContent = "NOT CONFIGURED";
        sMetaEl.innerHTML = `<p class="table-muted" style="margin: 0;">Set <code>DB_STANDBY_URL</code> to monitor the standby node.</p>`;
      } else if (!s.reachable) {
        sRoleEl.className = "badge badge-error";
        sRoleEl.textContent = "UNREACHABLE";
        sMetaEl.innerHTML = haMetaRows([
          ["In recovery", "—"],
          ["Replay LSN", "—"],
          ["Error", s.error || "standby not reachable"],
        ]);
      } else {
        setHaBadge(sRoleEl, s.in_recovery ? "healthy" : "degraded", s.in_recovery ? "STANDBY (read-only)" : "NOT IN RECOVERY");
        const recv = s.wal_receiver || {};
        sMetaEl.innerHTML = haMetaRows([
          ["Host", s.server_addr],
          ["Port", s.server_port],
          ["Version", s.version],
          ["Replay LSN", s.replay_lsn],
          ["Last replay", s.replay_ts ? new Date(s.replay_ts).toLocaleString() : null],
          ["WAL receiver", recv.status],
          ["Upstream", recv.sender_host ? `${recv.sender_host}:${recv.sender_port}` : null],
        ]);
      }

      const streaming = replicas.some((r) => r.state === "streaming");
      const streamingEl = document.getElementById("dbhealth-streaming");
      streamingEl.textContent = streaming ? "Streaming" : "Not streaming";
      streamingEl.style.color = streaming ? "var(--color-success)" : "var(--color-error)";
      document.getElementById("dbhealth-lag").textContent = fmtBytes(res.lag_bytes);
      document.getElementById("dbhealth-replicas-count").textContent = String(replicas.length);

      const tbody = document.getElementById("dbhealth-replicas-tbody");
      tbody.innerHTML = replicas.length
        ? replicas
            .map(
              (r) => `<tr>
        <td><strong>${esc(r.application_name || "—")}</strong></td>
        <td>${esc(r.client_addr || "—")}</td>
        <td>${
          r.state === "streaming"
            ? `<span class="badge badge-success">streaming</span>`
            : `<span class="badge badge-warning">${esc(r.state || "—")}</span>`
        }</td>
        <td>${esc(r.sync_state || "—")}</td>
        <td>${esc(r.sent_lsn || "—")}</td>
        <td>${esc(r.replay_lsn || "—")}</td>
        <td>${fmtBytes(r.replay_lag_bytes)}</td>
      </tr>`
            )
            .join("")
        : `<tr><td colspan="7" class="table-muted">No replication connections found.</td></tr>`;

      const fo = res.failover || {};
      const foBadge = document.getElementById("dbhealth-failover-badge");
      const foNote = document.getElementById("dbhealth-failover-note");
      const foList = document.getElementById("dbhealth-failover-checks");
      if (fo.ready) {
        foBadge.className = "badge badge-success";
        foBadge.textContent = "READY TO PROMOTE";
        foNote.textContent = "The standby can take over right now with zero data loss.";
      } else {
        foBadge.className = "badge badge-warning";
        foBadge.textContent = "NOT READY";
        foNote.textContent = "The standby is not yet a clean, zero-loss takeover candidate.";
      }
      foList.innerHTML = (fo.checks || [])
        .map(
          (c) =>
            `<li class="${c.ok ? "ha-check-ok" : "ha-check-bad"}">` +
            `<span class="ha-check-icon">${c.ok ? "✔" : "✘"}</span>${esc(c.label)}</li>`
        )
        .join("");
    } catch (err) {
      statusEl.className = "badge badge-error";
      statusEl.textContent = "ERROR";
      alertEl.textContent = err.message;
      alertEl.classList.remove("hidden");
    }
  }

  function bindEvents() {
    document.querySelectorAll(".tab-btn").forEach((btn) => {
      btn.addEventListener("click", () => {
        document.querySelectorAll(".tab-btn").forEach((b) => b.classList.remove("active"));
        btn.classList.add("active");
        const tab = btn.dataset.tab;
        ["overview", "users", "templates", "requirements", "labels", "audit", "dbroles", "dbhealth"].forEach((t) => {
          document.getElementById(`tab-${t}`).classList.toggle("hidden", t !== tab);
        });
      });
    });

    const cleanupModal = document.getElementById("cleanup-modal");
    const cleanupError = document.getElementById("cleanup-modal-error");
    const closeCleanupModal = () => cleanupModal.classList.add("hidden");

    document.getElementById("btn-run-cleanup").addEventListener("click", () => {
      cleanupError.classList.add("hidden");
      cleanupModal.classList.remove("hidden");
    });
    document.getElementById("cleanup-modal-close").addEventListener("click", closeCleanupModal);
    document.getElementById("cleanup-modal-cancel").addEventListener("click", closeCleanupModal);
    cleanupModal.addEventListener("click", (e) => {
      if (e.target === cleanupModal) closeCleanupModal();
    });

    document.getElementById("cleanup-modal-confirm").addEventListener("click", async () => {
      const confirmBtn = document.getElementById("cleanup-modal-confirm");
      confirmBtn.disabled = true;
      try {
        const res = await GabAIApi.request("/api/admin/cleanup", { method: "POST" });
        closeCleanupModal();
        showNotice(`Privacy cleanup complete. Purged expired sessions: ${res.purged_count}`);
        await Promise.all([loadReports(), loadAuditLogs()]);
      } catch (err) {
        cleanupError.textContent = err.message;
        cleanupError.classList.remove("hidden");
      } finally {
        confirmBtn.disabled = false;
      }
    });

    document.getElementById("create-user-form").addEventListener("submit", async (e) => {
      e.preventDefault();
      const username = document.getElementById("new-username").value.trim();
      try {
        await GabAIApi.request("/api/admin/users", {
          method: "POST",
          body: JSON.stringify({
            username,
            full_name: document.getElementById("new-fullname").value.trim(),
            email: document.getElementById("new-email").value.trim() || null,
            password: document.getElementById("new-password").value,
            role_name: document.getElementById("new-role").value,
          }),
        });
        e.target.reset();
        showUserAlert(`Account "${username}" was created successfully.`, "success");
        await loadUsers();
      } catch (err) {
        showUserAlert(err.message, "error");
      }
    });

    populateRulesControls({});
    document.getElementById("fld-rules").value = "{}";
    updateChoicesVisibility();

    document.getElementById("btn-reset-field-form").addEventListener("click", () => {
      document.getElementById("field-form").reset();
      document.getElementById("edit-field-id").value = "";
      fieldKeyEdited = false;
      populateRulesControls({});
      document.getElementById("fld-rules").value = "{}";
      updateChoicesVisibility();
      clearFieldJsonErrors();
      highlightEditingRow("");
    });

    document.getElementById("fld-type").addEventListener("change", () => {
      updateChoicesVisibility();
      syncRulesJson();
    });

    document.getElementById("rules-section").addEventListener("input", syncRulesJson);
    document.getElementById("rules-section").addEventListener("change", syncRulesJson);

    document.getElementById("btn-add-choice").addEventListener("click", () => {
      addChoiceRow(null);
      syncRulesJson();
    });

    document.getElementById("fld-label-en").addEventListener("input", applyAutoKey);
    document.getElementById("fld-label-fil").addEventListener("input", applyAutoKey);
    document.getElementById("fld-key").addEventListener("input", () => {
      fieldKeyEdited = true;
    });

    document.getElementById("fld-rules").addEventListener("input", () => validateJsonLive("fld-rules"));

    document.querySelectorAll(".format-json-btn").forEach((btn) => {
      btn.addEventListener("click", () => {
        const ta = document.getElementById(btn.dataset.target);
        const errEl = document.getElementById(`${btn.dataset.target}-error`);
        const raw = ta.value.trim();
        try {
          const parsed = raw ? JSON.parse(raw) : {};
          ta.value = JSON.stringify(parsed, null, 2);
          errEl.textContent = "";
          errEl.classList.add("hidden");
        } catch (err) {
          errEl.textContent = `Invalid JSON: ${err.message}`;
          errEl.classList.remove("hidden");
        }
      });
    });

    document.getElementById("field-form").addEventListener("submit", async (e) => {
      e.preventDefault();
      if (!activeTemplateId) return;
      clearFieldJsonErrors();

      if (!validateJsonLive("fld-rules")) {
        document.getElementById("fld-rules").focus();
        return;
      }

      const validation_rules = mergeJsonWithControls("fld-rules", knownRules(), KNOWN_RULE_KEYS);

      try {
        const payload = {
          field_key: document.getElementById("fld-key").value.trim().toLowerCase(),
          field_type: document.getElementById("fld-type").value,
          sort_order: Number(document.getElementById("fld-order").value),
          label_fil: document.getElementById("fld-label-fil").value.trim(),
          label_en: document.getElementById("fld-label-en").value.trim(),
          is_required: document.getElementById("fld-required").checked,
          requires_confirmation: document.getElementById("fld-confirm").checked,
          question_fil: document.getElementById("fld-q-fil").value.trim(),
          question_en: document.getElementById("fld-q-en").value.trim(),
          hint_fil: "",
          hint_en: "",
          validation_rules,
          is_active: true,
        };
        const editId = document.getElementById("edit-field-id").value;
        if (editId) {
          await GabAIApi.request(`/api/admin/fields/${editId}`, { method: "PUT", body: JSON.stringify(payload) });
          showNotice("Updated form field.");
        } else {
          await GabAIApi.request(`/api/admin/templates/${activeTemplateId}/fields`, {
            method: "POST",
            body: JSON.stringify(payload),
          });
          showNotice("Added new form field.");
        }
        const templateName = document.getElementById("fields-editor-title").textContent.replace(/^Fields:\s*/, "");
        if (!editId) document.getElementById("edit-field-id").value = "";
        await openFieldsEditor(activeTemplateId, templateName);
      } catch (err) {
        showError(err.message);
      }
    });

    document.getElementById("btn-reset-req-form").addEventListener("click", () => {
      document.getElementById("req-form").reset();
      document.getElementById("edit-req-id").value = "";
    });

    document.getElementById("req-filter-type").addEventListener("change", (e) => {
      reqTypeFilter = e.target.value;
      renderReqRows();
    });

    document.getElementById("label-search").addEventListener("input", (e) => {
      labelFilter = e.target.value;
      renderLabels();
    });

    document.getElementById("req-form").addEventListener("submit", async (e) => {
      e.preventDefault();
      try {
        const payload = {
          document_type_id: Number(document.getElementById("req-doc-type").value),
          sort_order: Number(document.getElementById("req-order").value),
          title_fil: document.getElementById("req-title-fil").value.trim(),
          title_en: document.getElementById("req-title-en").value.trim(),
          details_fil: document.getElementById("req-det-fil").value.trim(),
          details_en: document.getElementById("req-det-en").value.trim(),
          is_placeholder: document.getElementById("req-placeholder").checked,
          is_active: true,
        };
        const editId = document.getElementById("edit-req-id").value;
        if (editId) {
          await GabAIApi.request(`/api/admin/requirements/${editId}`, { method: "PUT", body: JSON.stringify(payload) });
          showNotice("Updated requirement.");
        } else {
          await GabAIApi.request("/api/admin/requirements", { method: "POST", body: JSON.stringify(payload) });
          showNotice("Added requirement.");
        }
        document.getElementById("req-form").reset();
        document.getElementById("edit-req-id").value = "";
        await loadRequirements();
      } catch (err) {
        showError(err.message);
      }
    });

    document.getElementById("btn-refresh-audit").addEventListener("click", () => {
      auditPage = 1;
      loadAuditLogs();
    });

    const auditFilter = document.getElementById("admin-audit-filter");
    if (auditFilter) {
      auditFilter.addEventListener("change", () => {
        auditPage = 1;
        loadAuditLogs();
      });
    }
    const auditPrev = document.getElementById("admin-audit-prev");
    if (auditPrev) {
      auditPrev.addEventListener("click", () => {
        if (auditPage > 1) {
          auditPage -= 1;
          loadAuditLogs();
        }
      });
    }
    const auditNext = document.getElementById("admin-audit-next");
    if (auditNext) {
      auditNext.addEventListener("click", () => {
        if (auditPage < auditTotalPages) {
          auditPage += 1;
          loadAuditLogs();
        }
      });
    }

    bindDbRolesEvents();

    const haRefreshBtn = document.getElementById("btn-refresh-dbhealth");
    if (haRefreshBtn) haRefreshBtn.addEventListener("click", loadDbHealth);

    document.getElementById("admin-logout-btn").addEventListener("click", async () => {
      try {
        await GabAIApi.request("/api/auth/logout", { method: "POST" });
      } catch (_) {}
      window.location.href = "/login";
    });
  }

  document.addEventListener("DOMContentLoaded", async () => {
    const admin = await ensureAdmin();
    if (!admin) return;
    bindEvents();
    await Promise.all([loadReports(), loadUsers(), loadTemplates(), loadRequirements(), loadLabels(), loadAuditActions(), loadAuditLogs(), loadDbRoles(), loadDbHealth()]);
  });
})();
