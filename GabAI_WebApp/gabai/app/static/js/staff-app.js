
(function () {
  let activeRefCode = null;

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

  function statusBadge(st) {
    if (st === "reviewed") return `<span class="badge badge-success">Reviewed</span>`;
    if (st === "needs_correction") return `<span class="badge badge-error">Needs Correction</span>`;
    return `<span class="badge badge-warning">Pending Review</span>`;
  }

  async function ensureAuth() {
    try {
      const me = await GabAIApi.request("/api/auth/me");
      GabAIApi.setCsrfToken(me.csrf_token);
      document.getElementById("staff-user-info").textContent =
        `${me.user.full_name} (${me.user.role.toUpperCase()})`;
      if (me.user.role === "admin") {
        document.getElementById("nav-admin-link").classList.remove("hidden");
      }
      return me.user;
    } catch (_) {
      window.location.href = "/login";
      return null;
    }
  }

  async function loadDashboard() {
    const data = await GabAIApi.request("/api/staff/dashboard");
    document.getElementById("kpi-total").textContent = data.metrics.total_generated;
    document.getElementById("kpi-pending").textContent = data.metrics.awaiting_review;
    document.getElementById("kpi-reviewed").textContent = data.metrics.reviewed_requests;
    document.getElementById("kpi-correction").textContent = data.metrics.needs_correction;

    const tbody = document.getElementById("staff-audit-tbody");
    tbody.innerHTML = data.recent_activities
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
      .join("");
  }

  async function loadRequests() {
    const q = document.getElementById("filter-ref").value.trim();
    const st = document.getElementById("filter-status").value;
    const params = new URLSearchParams();
    if (q) params.set("q", q);
    if (st) params.set("review_status", st);

    const res = await GabAIApi.request(`/api/staff/requests?${params.toString()}`);
    const tbody = document.getElementById("requests-tbody");
    if (!res.items.length) {
      tbody.innerHTML = `<tr><td colspan="7">No request sessions found.</td></tr>`;
      return;
    }
    tbody.innerHTML = res.items
      .map(
        (r) => `
      <tr>
        <td><strong>${esc(r.reference_code)}</strong></td>
        <td>${esc(r.form_name)}</td>
        <td>${esc(r.input_mode)} / ${esc(r.language)}</td>
        <td>${r.generated_at ? esc(new Date(r.generated_at).toLocaleString()) : "In Progress"}</td>
        <td>${statusBadge(r.review_status)}</td>
        <td>${r.unresolved_flags > 0 ? `<span class="badge badge-warning">${r.unresolved_flags}</span>` : "0"}</td>
        <td>
          <button type="button" class="btn btn-secondary btn-sm review-open-btn" data-ref="${esc(r.reference_code)}">
            Review
          </button>
        </td>
      </tr>`
      )
      .join("");

    tbody.querySelectorAll(".review-open-btn").forEach((btn) => {
      btn.addEventListener("click", () => openReviewModal(btn.dataset.ref));
    });
  }

  async function openReviewModal(refCode) {
    activeRefCode = refCode;
    const modal = document.getElementById("review-modal");
    const body = document.getElementById("modal-body");
    const reviewForm = document.getElementById("staff-review-form");
    document.getElementById("modal-error").classList.add("hidden");
    document.getElementById("modal-ref-title").textContent = `Review Request: ${refCode}`;

    const detail = await GabAIApi.request(`/api/staff/requests/${encodeURIComponent(refCode)}`);

    const isPurged =
      detail.is_purged === true || detail.status === "purged" || Boolean(detail.purged_at);

    if (!detail.has_pdf) {
      if (isPurged) {
        const purgedOn = detail.purged_at
          ? ` on ${esc(new Date(detail.purged_at).toLocaleString())}`
          : "";
        body.innerHTML = `
          <div class="alert alert-warning">
            This request's PDF and resident data have been purged per the privacy retention policy${purgedOn}.
            The generated document and personal information are no longer available.
          </div>`;
      } else {
        body.innerHTML = `
          <div class="alert alert-warning">
            PDF not available (either not yet generated or purged per privacy policy).
          </div>`;
      }
      reviewForm.classList.add("hidden");
      modal.classList.remove("hidden");
      return;
    }

    reviewForm.classList.remove("hidden");
    document.getElementById("review-status-select").value = detail.review_status;
    document.getElementById("review-notes-input").value = detail.staff_notes || "";
    document.getElementById("review-rating-select").value = "";

    const pdfSection = `<p><a href="${esc(detail.pdf_url)}" target="_blank" rel="noopener" class="btn btn-secondary btn-sm">Open Generated PDF</a></p>`;

    const flagsHtml = detail.validation_flags.length
      ? `<ul>${detail.validation_flags
          .map((f) => `<li><strong>${esc(f.rule_code)}</strong> (${esc(f.severity)}): ${esc(f.message_en)}</li>`)
          .join("")}</ul>`
      : `<p>No validation flags recorded.</p>`;

    body.innerHTML = `
      <p><strong>Form:</strong> ${esc(detail.form_name)} | <strong>Session Status:</strong> ${esc(detail.status)}</p>
      ${pdfSection}
      <div><strong>Validation Flags:</strong>${flagsHtml}</div>
    `;

    modal.classList.remove("hidden");
  }

  function bindEvents() {
    document.querySelectorAll(".tab-btn").forEach((btn) => {
      btn.addEventListener("click", () => {
        document.querySelectorAll(".tab-btn").forEach((b) => b.classList.remove("active"));
        btn.classList.add("active");
        const target = btn.dataset.tab;
        document.getElementById("tab-requests").classList.toggle("hidden", target !== "requests");
        document.getElementById("tab-activity").classList.toggle("hidden", target !== "activity");
      });
    });

    document.getElementById("btn-refresh-requests").addEventListener("click", async () => {
      await Promise.all([loadDashboard(), loadRequests()]);
    });
    document.getElementById("filter-status").addEventListener("change", loadRequests);

    document.getElementById("modal-close-btn").addEventListener("click", () => {
      document.getElementById("review-modal").classList.add("hidden");
    });

    document.getElementById("staff-review-form").addEventListener("submit", async (e) => {
      e.preventDefault();
      if (!activeRefCode) return;
      const errBox = document.getElementById("modal-error");
      errBox.classList.add("hidden");
      const ratingVal = document.getElementById("review-rating-select").value;
      try {
        await GabAIApi.request(`/api/staff/requests/${encodeURIComponent(activeRefCode)}/review`, {
          method: "PATCH",
          body: JSON.stringify({
            review_status: document.getElementById("review-status-select").value,
            staff_notes: document.getElementById("review-notes-input").value,
            rating: ratingVal ? Number(ratingVal) : null,
          }),
        });
        document.getElementById("review-modal").classList.add("hidden");
        await Promise.all([loadDashboard(), loadRequests()]);
      } catch (err) {
        errBox.textContent = err.message;
        errBox.classList.remove("hidden");
      }
    });

    document.getElementById("logout-btn").addEventListener("click", async () => {
      try {
        await GabAIApi.request("/api/auth/logout", { method: "POST" });
      } catch (_) {}
      window.location.href = "/login";
    });
  }

  document.addEventListener("DOMContentLoaded", async () => {
    const user = await ensureAuth();
    if (!user) return;
    bindEvents();
    await Promise.all([loadDashboard(), loadRequests()]);
  });
})();
