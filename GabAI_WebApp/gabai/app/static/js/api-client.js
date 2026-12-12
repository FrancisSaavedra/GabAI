/* Shared Fetch API client with CSRF token handling */

const GabAIApi = {
  csrfToken: "",

  setCsrfToken(token) {
    this.csrfToken = token || "";
  },

  async request(url, options = {}) {
    const headers = new Headers(options.headers || {});
    const method = (options.method || "GET").toUpperCase();

    if (!(options.body instanceof FormData) && !headers.has("Content-Type") && method !== "GET") {
      headers.set("Content-Type", "application/json");
    }
    if (["POST", "PUT", "PATCH", "DELETE"].includes(method) && this.csrfToken) {
      headers.set("X-CSRF-Token", this.csrfToken);
    }

    let resp;
    try {
      resp = await fetch(url, {
        ...options,
        method,
        headers,
        credentials: "same-origin",
      });
    } catch (_) {
      const lang = document.documentElement.getAttribute("lang") || "fil";
      const netErr = new Error(
        lang === "en"
          ? "Unable to connect to the GabAI server. Please make sure the server is running and try again."
          : "Hindi makakonekta sa GabAI server. Pakisigurong bukas ang server at subukan muli."
      );
      netErr.status = 0;
      throw netErr;
    }

    const contentType = resp.headers.get("content-type") || "";
    const payload = contentType.includes("application/json") ? await resp.json() : await resp.text();

    if (!resp.ok) {
      const msg =
        (payload && typeof payload === "object" && (payload.detail || payload.message)) ||
        `HTTP Error ${resp.status}`;
      const err = new Error(msg);
      err.status = resp.status;
      err.payload = payload;
      throw err;
    }

    return payload;
  },
};
