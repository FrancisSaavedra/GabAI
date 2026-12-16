
(function () {
  async function checkExistingSession() {
    try {
      const res = await GabAIApi.request("/api/auth/me");
      if (res?.user?.role === "admin") {
        window.location.href = "/admin";
      } else if (res?.user?.role === "staff") {
        window.location.href = "/staff";
      }
    } catch (_) {
    }
  }

  document.addEventListener("DOMContentLoaded", () => {
    checkExistingSession();

    const form = document.getElementById("login-form");
    const errBox = document.getElementById("login-error");
    const submitBtn = document.getElementById("login-submit-btn");
    let submitting = false;

    form.addEventListener("submit", async (e) => {
      e.preventDefault();
      if (submitting) return;
      errBox.classList.add("hidden");
      submitting = true;
      submitBtn.disabled = true;

      try {
        const username = document.getElementById("username").value.trim();
        const password = document.getElementById("password").value;
        const res = await GabAIApi.request("/api/auth/login", {
          method: "POST",
          body: JSON.stringify({ username, password }),
        });
        GabAIApi.setCsrfToken(res.csrf_token);
        if (res.user.role === "admin") {
          window.location.href = "/admin";
        } else {
          window.location.href = "/staff";
        }
      } catch (err) {
        errBox.textContent = err.message || "Sign in failed.";
        errBox.classList.remove("hidden");
      } finally {
        submitting = false;
        submitBtn.disabled = false;
      }
    });
  });
})();
