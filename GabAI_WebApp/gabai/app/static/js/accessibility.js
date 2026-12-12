/* Accessibility & Language Preferences Manager */

const GabAIA11y = {
  state: {
    textSize: "normal",
    contrast: "standard",
    language: "fil",
    ttsEnabled: true,
    speechRate: 0.88,
  },

  onLanguageChange: null,

  init(onLanguageChange) {
    this.onLanguageChange = onLanguageChange;
    try {
      const saved = JSON.parse(localStorage.getItem("gabai_a11y") || "{}");
      Object.assign(this.state, saved);
    } catch (_) {}
    this.apply();
    this.bindControls();
  },

  save() {
    try {
      localStorage.setItem("gabai_a11y", JSON.stringify(this.state));
    } catch (_) {}
  },

  apply() {
    const root = document.documentElement;
    root.setAttribute("data-text-size", this.state.textSize);
    root.setAttribute("data-contrast", this.state.contrast);
    root.setAttribute("lang", this.state.language);

    const isEn = this.state.language === "en";

    document.querySelectorAll("[data-size]").forEach((btn) => {
      btn.setAttribute("aria-pressed", String(btn.dataset.size === this.state.textSize));
      if (btn.dataset.size === "normal") btn.textContent = isEn ? "Standard" : "Normal";
      if (btn.dataset.size === "large") btn.textContent = isEn ? "Large" : "Malaki";
      if (btn.dataset.size === "xlarge") btn.textContent = isEn ? "Extra Large" : "Pinakamalaki";
    });

    const contrastBtn = document.getElementById("contrast-toggle-btn");
    const contrastLabel = document.getElementById("contrast-toggle-label");
    if (contrastBtn) {
      contrastBtn.setAttribute("aria-pressed", String(this.state.contrast === "high"));
      const txt = isEn
        ? `High Contrast: ${this.state.contrast === "high" ? "On" : "Off"}`
        : `High Contrast: ${this.state.contrast === "high" ? "Bukas" : "Sarado"}`;
      if (contrastLabel) contrastLabel.textContent = txt;
      else contrastBtn.textContent = txt;
    }

    const ttsBtn = document.getElementById("tts-toggle-btn");
    const ttsLabel = document.getElementById("tts-toggle-label");
    if (ttsBtn) {
      ttsBtn.setAttribute("aria-pressed", String(this.state.ttsEnabled));
      const txt = isEn
        ? `Voice: ${this.state.ttsEnabled ? "On" : "Off"}`
        : `Boses: ${this.state.ttsEnabled ? "Bukas" : "Sarado"}`;
      if (ttsLabel) ttsLabel.textContent = txt;
      else ttsBtn.textContent = txt;
    }

    document.querySelectorAll("[data-lang]").forEach((btn) => {
      btn.setAttribute("aria-pressed", String(btn.dataset.lang === this.state.language));
    });

    const lblSize = document.getElementById("lbl-text-size");
    if (lblSize) {
      lblSize.textContent = isEn ? "Text Size:" : "Laki ng Teksto:";
    }
  },

  bindControls() {
    document.querySelectorAll("[data-size]").forEach((btn) => {
      btn.addEventListener("click", () => {
        this.state.textSize = btn.dataset.size;
        this.save();
        this.apply();
      });
    });

    const contrastBtn = document.getElementById("contrast-toggle-btn");
    if (contrastBtn) {
      contrastBtn.addEventListener("click", () => {
        this.state.contrast = this.state.contrast === "high" ? "standard" : "high";
        this.save();
        this.apply();
      });
    }

    const ttsBtn = document.getElementById("tts-toggle-btn");
    if (ttsBtn) {
      ttsBtn.addEventListener("click", () => {
        this.state.ttsEnabled = !this.state.ttsEnabled;
        if (!this.state.ttsEnabled && window.speechSynthesis) {
          window.speechSynthesis.cancel();
        }
        this.save();
        this.apply();
      });
    }

    document.querySelectorAll("[data-lang]").forEach((btn) => {
      btn.addEventListener("click", () => {
        this.state.language = btn.dataset.lang;
        this.save();
        this.apply();
        if (typeof this.onLanguageChange === "function") {
          this.onLanguageChange(this.state.language);
        }
      });
    });
  },
};
