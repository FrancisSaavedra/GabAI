/* Staff Dashboard Controller */

(function () {
  let activeRefCode = null;

  function esc(str) {
    return String(str ?? "")
      .replace(/&/g, "&amp;")
      .replace(/</g, "&lt;")
      .replace(/>/g, "&gt;")
      .replace(/"/g, "&quot;");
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
        <td>${esc(a.actor_role)}</td>
        <td><strong>${esc(a.action)}</strong></td>
        <td>${esc(a.target_type)} ${esc(a.target_id || "")}</td>
        <td><code>${esc(JSON.stringify(a.details || {}))}</code></td>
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
    document.getElementById("modal-error").classList.add("hidden");
    document.getElementById("modal-ref-title").textContent = `Review Request: ${refCode}`;

    const detail = await GabAIApi.request(`/api/staff/requests/${encodeURIComponent(refCode)}`);
    document.getElementById("review-status-select").value = detail.review_status;
    document.getElementById("review-notes-input").value = detail.staff_notes || "";
    document.getElementById("review-rating-select").value = "";

    const pdfSection = detail.has_pdf
      ? `<p><a href="${esc(detail.pdf_url)}" target="_blank" rel="noopener" class="btn btn-secondary btn-sm">Open Generated PDF</a></p>`
      : `<div class="alert alert-warning">PDF not available (either not yet generated or purged per privacy policy).</div>`;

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
