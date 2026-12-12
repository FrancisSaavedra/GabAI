/* Administrator Console Controller */

(function () {
  let activeTemplateId = null;
  let cachedFields = [];
  let cachedReqs = [];
  let cachedDocTypes = [];

  function esc(str) {
    return String(str ?? "")
      .replace(/&/g, "&amp;")
      .replace(/</g, "&lt;")
      .replace(/>/g, "&gt;")
      .replace(/"/g, "&quot;");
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

  async function ensureAdmin() {
    try {
      const me = await GabAIApi.request("/api/auth/me");
      GabAIApi.setCsrfToken(me.csrf_token);
      if (me.user.role !== "admin") {
        window.location.href = "/staff";
        return null;
      }
      document.getElementById("admin-user-info").textContent = `${me.user.full_name} (ADMIN)`;
      return me.user;
    } catch (_) {
      window.location.href = "/login";
      return null;
    }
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
      ? `<span class="badge badge-success">Connected (${esc(aiInfo.provider)} &middot; ${esc(aiInfo.model)})</span>`
      : `<span class="badge badge-warning">Fallback Only (Set GEMINI_API_KEY in .env)</span>`;
    box.innerHTML = `
      <div class="req-item"><strong>AI Normalization Engine:</strong><br/>${aiStatus}</div>
      <div class="req-item"><strong>By Document Type:</strong><br/><code>${esc(JSON.stringify(r.by_document_type))}</code></div>
      <div class="req-item"><strong>By Input Mode:</strong><br/><code>${esc(JSON.stringify(r.by_input_mode))}</code></div>
      <div class="req-item"><strong>By Language:</strong><br/><code>${esc(JSON.stringify(r.by_language))}</code></div>
      <div class="req-item"><strong>By Review Status:</strong><br/><code>${esc(JSON.stringify(r.by_review_status))}</code></div>
    `;
  }

  async function loadUsers() {
    const res = await GabAIApi.request("/api/admin/users");
    const tbody = document.getElementById("users-tbody");
    tbody.innerHTML = res.items
      .map(
        (u) => `
      <tr>
        <td><strong>${esc(u.username)}</strong></td>
        <td>${esc(u.full_name)}</td>
        <td><span class="badge badge-neutral">${esc(u.role.toUpperCase())}</span></td>
        <td>${u.is_active ? `<span class="badge badge-success">Active</span>` : `<span class="badge badge-error">Inactive</span>`}</td>
        <td>${u.last_login_at ? esc(new Date(u.last_login_at).toLocaleString()) : "Never"}</td>
        <td>
          <button type="button" class="btn btn-outline btn-sm toggle-user-btn" data-id="${u.id}" data-active="${u.is_active}">
            ${u.is_active ? "Deactivate" : "Activate"}
          </button>
        </td>
      </tr>`
      )
      .join("");

    tbody.querySelectorAll(".toggle-user-btn").forEach((btn) => {
      btn.addEventListener("click", async () => {
        const nextActive = btn.dataset.active !== "true";
        try {
          await GabAIApi.request(`/api/admin/users/${btn.dataset.id}`, {
            method: "PATCH",
            body: JSON.stringify({ is_active: nextActive }),
          });
          showNotice("Updated staff account status.");
          await loadUsers();
        } catch (err) {
          showError(err.message);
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
          <input type="file" accept="application/pdf" class="upload-pdf-input" data-id="${t.id}" style="max-width: 200px;" />
        </td>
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

    tbody.querySelectorAll(".upload-pdf-input").forEach((inp) => {
      inp.addEventListener("change", async () => {
        if (!inp.files?.length) return;
        const fd = new FormData();
        fd.append("file", inp.files[0]);
        try {
          await GabAIApi.request(`/api/admin/templates/${inp.dataset.id}/upload-pdf`, {
            method: "POST",
            body: fd,
          });
          showNotice("Uploaded official PDF template successfully.");
          await loadTemplates();
        } catch (err) {
          showError(err.message);
        }
      });
    });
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
      <tr>
        <td>${f.sort_order}</td>
        <td><code>${esc(f.field_key)}</code></td>
        <td>${esc(f.field_type)}</td>
        <td>${esc(f.question_fil)}</td>
        <td><code>${esc(JSON.stringify(f.validation_rules))}</code></td>
        <td><code>${esc(JSON.stringify(f.pdf_layout))}</code></td>
        <td style="white-space: nowrap;">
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
        document.getElementById("fld-rules").value = JSON.stringify(f.validation_rules || {});
        document.getElementById("fld-pdf").value = JSON.stringify(f.pdf_layout || {});
      });
    });

    tbody.querySelectorAll(".del-fld-btn").forEach((b) => {
      b.addEventListener("click", async () => {
        if (!confirm("Delete this field?")) return;
        try {
          await GabAIApi.request(`/api/admin/fields/${b.dataset.id}`, { method: "DELETE" });
          showNotice("Deleted form field.");
          await openFieldsEditor(activeTemplateId, templateName);
        } catch (err) {
          showError(err.message);
        }
      });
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

    const dtMap = Object.fromEntries(cachedDocTypes.map((d) => [d.id, d.code]));
    const tbody = document.getElementById("reqs-tbody");
    tbody.innerHTML = cachedReqs
      .map(
        (r) => `
      <tr>
        <td><strong>${esc(dtMap[r.document_type_id] || "")}</strong></td>
        <td>${r.sort_order}</td>
        <td>${esc(r.title_fil)}</td>
        <td>${r.is_placeholder ? `<span class="badge badge-warning">Placeholder</span>` : `<span class="badge badge-success">Official</span>`}</td>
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

  async function loadLabels() {
    const res = await GabAIApi.request("/api/admin/labels");
    const tbody = document.getElementById("labels-tbody");
    tbody.innerHTML = res.items
      .map(
        (l) => `
      <tr>
        <td><code>${esc(l.label_key)}</code></td>
        <td><input type="text" class="input-md lbl-fil-inp" data-id="${l.id}" value="${esc(l.text_fil)}" /></td>
        <td><input type="text" class="input-md lbl-en-inp" data-id="${l.id}" value="${esc(l.text_en)}" /></td>
        <td><button type="button" class="btn btn-primary btn-sm save-lbl-btn" data-id="${l.id}">Save</button></td>
      </tr>`
      )
      .join("");

    tbody.querySelectorAll(".save-lbl-btn").forEach((b) => {
      b.addEventListener("click", async () => {
        const id = b.dataset.id;
        const text_fil = tbody.querySelector(`.lbl-fil-inp[data-id="${id}"]`).value;
        const text_en = tbody.querySelector(`.lbl-en-inp[data-id="${id}"]`).value;
        try {
          await GabAIApi.request(`/api/admin/labels/${id}`, {
            method: "PUT",
            body: JSON.stringify({ text_fil, text_en }),
          });
          showNotice("Updated language label.");
        } catch (err) {
          showError(err.message);
        }
      });
    });
  }

  async function loadAuditLogs() {
    const res = await GabAIApi.request("/api/admin/audit-logs");
    document.getElementById("admin-audit-tbody").innerHTML = res.items
      .map(
        (a) => `
      <tr>
        <td>${esc(new Date(a.created_at).toLocaleString())}</td>
        <td>${esc(a.actor_role)}</td>
        <td><strong>${esc(a.action)}</strong></td>
        <td>${esc(a.target_type)} ${esc(a.target_id || "")}</td>
        <td><code>${esc(JSON.stringify(a.details || {}))}</code></td>
      </tr>`
      )
      .join("");
  }

  function bindEvents() {
    document.querySelectorAll(".tab-btn").forEach((btn) => {
      btn.addEventListener("click", () => {
        document.querySelectorAll(".tab-btn").forEach((b) => b.classList.remove("active"));
        btn.classList.add("active");
        const tab = btn.dataset.tab;
        ["overview", "users", "templates", "requirements", "labels", "audit"].forEach((t) => {
          document.getElementById(`tab-${t}`).classList.toggle("hidden", t !== tab);
        });
      });
    });

    document.getElementById("btn-run-cleanup").addEventListener("click", async () => {
      try {
        const res = await GabAIApi.request("/api/admin/cleanup", { method: "POST" });
        showNotice(`Privacy cleanup complete. Purged expired sessions: ${res.purged_count}`);
        await Promise.all([loadReports(), loadAuditLogs()]);
      } catch (err) {
        showError(err.message);
      }
    });

    document.getElementById("create-user-form").addEventListener("submit", async (e) => {
      e.preventDefault();
      try {
        await GabAIApi.request("/api/admin/users", {
          method: "POST",
          body: JSON.stringify({
            username: document.getElementById("new-username").value.trim(),
            full_name: document.getElementById("new-fullname").value.trim(),
            email: document.getElementById("new-email").value.trim() || null,
            password: document.getElementById("new-password").value,
            role_name: document.getElementById("new-role").value,
          }),
        });
        e.target.reset();
        showNotice("Created user account.");
        await loadUsers();
      } catch (err) {
        showError(err.message);
      }
    });

    document.getElementById("btn-reset-field-form").addEventListener("click", () => {
      document.getElementById("field-form").reset();
      document.getElementById("edit-field-id").value = "";
    });

    document.getElementById("field-form").addEventListener("submit", async (e) => {
      e.preventDefault();
      if (!activeTemplateId) return;
      try {
        const payload = {
          field_key: document.getElementById("fld-key").value.trim(),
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
          validation_rules: JSON.parse(document.getElementById("fld-rules").value || "{}"),
          pdf_layout: JSON.parse(document.getElementById("fld-pdf").value || "{}"),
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
        document.getElementById("field-form").reset();
        document.getElementById("edit-field-id").value = "";
        await openFieldsEditor(activeTemplateId, document.getElementById("fields-editor-title").textContent.replace(/^Fields:\s*/, ""));
      } catch (err) {
        showError(err.message);
      }
    });

    document.getElementById("btn-reset-req-form").addEventListener("click", () => {
      document.getElementById("req-form").reset();
      document.getElementById("edit-req-id").value = "";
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

    document.getElementById("btn-refresh-audit").addEventListener("click", loadAuditLogs);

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
    await Promise.all([loadReports(), loadUsers(), loadTemplates(), loadRequirements(), loadLabels(), loadAuditLogs()]);
  });
})();
