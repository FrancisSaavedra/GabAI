
(function () {
  const state = {
    bootstrap: null,
    selectedDocCode: null,
    selectedInputMode: "voice",
    session: null,
    currentIndex: 0,
    editingFromReview: false,
    lastTranscript: null,
    selectedRating: null,
    selectedEaseLabel: null,
  };

  const SCREEN_IDS = [
    "screen-welcome",
    "screen-doc-type",
    "screen-input-method",
    "screen-requirements",
    "screen-form",
    "screen-review",
    "screen-pdf",
  ];

  const ICON_DOC = `<svg width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M14 2H6a2 2 0 0 0-2 2v16a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V8z"/><polyline points="14 2 14 8 20 8"/><line x1="8" y1="13" x2="16" y2="13"/><line x1="8" y1="17" x2="13" y2="17"/></svg>`;
  const ICON_CHECK = `<svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round"><polyline points="20 6 9 17 4 12"/></svg>`;
  const ICON_EDIT = `<svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M11 4H4a2 2 0 0 0-2 2v14a2 2 0 0 0 2 2h14a2 2 0 0 0 2-2v-7"/><path d="M18.5 2.5a2.121 2.121 0 0 1 3 3L12 15l-4 1 1-4 9.5-9.5z"/></svg>`;

  function lang() {
    return GabAIA11y.state.language || "fil";
  }

  function lbl(key, fallbackFil, fallbackEn) {
    const map = state.bootstrap?.labels || {};
    const entry = map[key];
    if (entry) {
      return lang() === "en" ? entry.en : entry.fil;
    }
    return lang() === "en" ? fallbackEn : fallbackFil;
  }

  function isSkippableField(field) {
    return (
      Boolean(field) &&
      field.field_key === "contact_number" &&
      field.field_type === "phone" &&
      !field.is_required
    );
  }

  function isInlineChoiceField(field) {
    return (
      Boolean(field) &&
      (field.field_key === "relationship_to_owner" || field.field_key === "purpose")
    );
  }

  const RELATIONSHIP_OPTIONS_FIL = "Sarili, asawa, anak, magulang, o awtorisadong kinatawan";
  const RELATIONSHIP_OPTIONS_EN = "Self, spouse, child, parent, or authorized representative";

  function displayQuestionText(field, isEn) {
    const base = (isEn ? field.question_en : field.question_fil) || "";
    if (field.field_key === "relationship_to_owner") {
      const opts = isEn ? RELATIONSHIP_OPTIONS_EN : RELATIONSHIP_OPTIONS_FIL;
      return `${base} ${opts}.`.trim();
    }
    return base;
  }

  function buildQuestionSpeech(field, questionText) {
    let text = questionText || "";
    if (field && field.field_key === "purpose") {
      const hint = lang() === "en" ? field.hint_en : field.hint_fil;
      if (hint && !text.includes(hint)) {
        text = `${text} ${hint}`.trim();
      }
    }
    if (isSkippableField(field) && !/(laktawan|skip)/i.test(text)) {
      return text + (lang() === "en" ? " You may skip this if none." : " Maaari po itong laktawan kung wala.");
    }
    return text;
  }

  const PHONE_IN_MESSAGE = /(\+?\d[\d\s-]{7,}\d)/;
  function buildPhoneErrorSpeech(issue) {
    const isEn = lang() === "en";
    const base = (isEn ? issue.message_en : issue.message_fil) || issue.message_fil || "";
    const match = base.match(PHONE_IN_MESSAGE);
    if (!match) return [{ text: base, language: isEn ? "en" : "fil" }];
    const segments = [];
    const sentence = base.slice(0, base.indexOf(match[1])).trim();
    if (sentence) segments.push({ text: sentence, language: isEn ? "en" : "fil" });
    segments.push({ text: match[1].trim(), language: "en" });
    return segments;
  }

  const SKIP_PHRASES = new Set([
    "skip",
    "skip this",
    "skip po",
    "laktawan",
    "laktaw",
    "laktawan po",
    "none",
    "none po",
    "wala",
    "wala po",
    "wala pong",
    "walang",
    "walang telepono",
    "walang telephone",
    "walang numero",
    "wala akong telepono",
    "wala akong numero",
    "n/a",
  ]);

  function isSkipIntent(text) {
    const cleaned = String(text || "")
      .toLowerCase()
      .replace(/[^\w\s/]+/g, " ")
      .replace(/\s+/g, " ")
      .trim();
    if (!cleaned) return false;
    if (SKIP_PHRASES.has(cleaned)) return true;
    return /^(skip|laktawan|laktaw|none|wala|walang)\b/.test(cleaned);
  }

  function showScreen(targetId) {
    GabAIVoice.stopListening();
    GabAIVoice.stopSpeaking();
    SCREEN_IDS.forEach((id) => {
      const el = document.getElementById(id);
      if (el) el.classList.toggle("hidden", id !== targetId);
    });
    window.scrollTo({ top: 0, behavior: "smooth" });
  }

  function escapeHtml(str) {
    return String(str || "")
      .replace(/&/g, "&amp;")
      .replace(/</g, "&lt;")
      .replace(/>/g, "&gt;")
      .replace(/"/g, "&quot;");
  }

  function applyStaticTranslations() {
    const isEn = lang() === "en";

    document.getElementById("welcome-eyebrow").textContent = "CITY CIVIL REGISTRAR'S OFFICE";
    document.getElementById("welcome-heading").textContent = isEn ? "Good day!" : "Magandang araw po!";
    document.getElementById("welcome-subhead").textContent = isEn
      ? "Welcome to GabAI."
      : "Maligayang pagdating sa GabAI.";
    document.getElementById("welcome-body").textContent = isEn
      ? "GabAI helps you complete your civil registry request form. We will guide you one step at a time."
      : "Makakatulong ang GabAI sa pagsagot ng inyong civil registry request form. Gagabayan po kayo sa bawat hakbang.";
    document.getElementById("welcome-pt-1").textContent = isEn
      ? "Only one question at a time."
      : "Isang tanong lamang sa bawat hakbang.";
    document.getElementById("welcome-pt-2").textContent = isEn
      ? "Answer using voice or text input."
      : "Maaaring gumamit ng boses o mag-type ng sagot.";
    document.getElementById("welcome-pt-3").textContent = isEn
      ? "Review and edit your answers before generating the form."
      : "Masusuri at maitatama ang mga sagot bago gawin ang form.";
    document.getElementById("btn-start-label").textContent = isEn ? "Start Request" : "Simulan ang Request";
    document.getElementById("welcome-extra-info").textContent = isEn
      ? "You may speak or type your answers."
      : "Maaaring magsalita o mag-type ng inyong mga sagot.";

    document.getElementById("doc-type-heading").textContent = isEn
      ? "Which document would you like to request?"
      : "Anong dokumento po ang inyong hihilingin?";
    document.getElementById("doc-type-desc").textContent = isEn
      ? "Select the certificate type you need from the City Civil Registrar's Office."
      : "Piliin ang uri ng sertipiko na nais ninyong kunin sa City Civil Registrar's Office.";

    document.getElementById("input-method-heading").textContent = isEn
      ? "How would you like to answer?"
      : "Paano po ninyo nais sumagot?";
    document.getElementById("input-method-desc").textContent = isEn
      ? "Choose whichever is easier for you. You can switch anytime."
      : "Piliin ang mas komportable para sa inyo. Maaari po ninyo itong palitan anumang oras.";
    document.getElementById("voice-card-title").textContent = isEn ? "Speak (Voice)" : "Magsalita";
    document.getElementById("voice-card-desc").textContent = isEn
      ? "Answer the questions using your voice."
      : "Sagutin ang mga tanong gamit ang inyong boses.";
    document.getElementById("text-card-title").textContent = isEn ? "Type (Text)" : "Mag-type";
    document.getElementById("text-card-desc").textContent = isEn
      ? "Type your answers using the keyboard."
      : "I-type ang inyong mga sagot.";

    document.getElementById("req-heading").textContent = isEn
      ? "Requirements Before Starting"
      : "Mga Kailangan Bago Magsimula";
    document.getElementById("btn-req-continue-label").textContent = isEn ? "Continue" : "Magpatuloy";

    document.querySelectorAll("[data-i18n='btn_back']").forEach((el) => {
      el.textContent = isEn ? "Go Back" : "Bumalik";
    });

    document.getElementById("btn-repeat-label").textContent = isEn ? "Repeat Question" : "Ulitin ang Tanong";
    document.getElementById("btn-prev-label").textContent = isEn ? "Go Back" : "Bumalik";
    document.getElementById("btn-confirm-label").textContent = isEn
      ? "Confirm and Continue"
      : "Kumpirmahin at Magpatuloy";
    document.getElementById("btn-skip-label").textContent = isEn ? "Skip (Laktawan)" : "Laktawan (Skip)";

    document.getElementById("mode-current-label").textContent = isEn ? "Method:" : "Paraan:";
    document.getElementById("switch-voice-btn").textContent = isEn ? "Speak" : "Magsalita";
    document.getElementById("switch-text-btn").textContent = isEn ? "Type" : "Mag-type";
    document.getElementById("answer-input-label").textContent = isEn
      ? "Your answer (you may edit):"
      : "Ang inyong sagot (maaaring i-edit):";
    document.getElementById("date-picker-label").textContent = isEn
      ? "Or select a date from the calendar:"
      : "O pumili ng petsa sa kalendaryo:";

    document.getElementById("review-heading").textContent = isEn
      ? "Review Your Answers"
      : "Suriin ang Inyong mga Sagot";
    document.getElementById("review-instruction").textContent = lbl(
      "review_instruction",
      "Pakisuri po ang inyong mga sagot bago gumawa ng request form.",
      "Please review your answers before generating your request form."
    );
    document.getElementById("btn-review-back-label").textContent = isEn
      ? "Go Back and Edit"
      : "Bumalik at Mag-edit";
    document.getElementById("btn-generate-label").textContent = isEn
      ? "Generate Request Form"
      : "Gawin ang Request Form";

    document.getElementById("pdf-loading-text").textContent = isEn
      ? "Generating your request form. Please wait..."
      : "Ginagawa na po ang inyong request form. Sandali lamang po...";
    document.getElementById("pdf-heading").textContent = lbl(
      "pdf_success",
      "Matagumpay na nagawa ang inyong request form!",
      "Your request form has been generated successfully!"
    );
    document.getElementById("pdf-reminder-text").textContent = lbl(
      "pdf_reminder",
      "Dalhin po ang inyong printed form sa City Civil Registrar's Office para sa pagsusuri at beripikasyon ng staff.",
      "Please bring your printed form to the City Civil Registrar's Office for staff review and verification."
    );
    document.getElementById("btn-view-pdf-label").textContent = isEn ? "View PDF" : "Tingnan ang PDF";
    document.getElementById("btn-print-pdf-label").textContent = isEn ? "Print Form" : "I-print ang Form";
    document.getElementById("btn-finish-label").textContent = isEn
      ? "Finish and Return to Start"
      : "Tapusin at Bumalik sa Simula";
    document.getElementById("feedback-heading").textContent = isEn
      ? "How was your experience using GabAI? (Optional)"
      : "Kumusta po ang paggamit ng GabAI? (Opsyonal)";

    renderDocTypes();
    if (state.session) {
      if (!document.getElementById("screen-form").classList.contains("hidden")) {
        renderCurrentQuestion(false);
      } else if (!document.getElementById("screen-review").classList.contains("hidden")) {
        renderReviewScreen();
      }
    }
  }

  function renderDocTypes() {
    const container = document.getElementById("doc-type-list");
    if (!container || !state.bootstrap) return;
    const isEn = lang() === "en";
    container.innerHTML = "";
    state.bootstrap.document_types.forEach((dt) => {
      const btn = document.createElement("button");
      btn.type = "button";
      btn.className = "option-card" + (state.selectedDocCode === dt.code ? " selected" : "");
      const title = isEn ? dt.name_en : dt.name_fil;
      const desc = isEn ? dt.description_en : dt.description_fil;
      const sampleBadge = dt.is_sample_template
        ? `<span class="badge badge-warning">Sample Template</span>`
        : "";
      btn.innerHTML = `
        <div class="option-card-head">
          <div class="option-card-icon" aria-hidden="true">${ICON_DOC}</div>
          <div class="option-card-title">${escapeHtml(title)}</div>
        </div>
        <div class="option-card-desc">${escapeHtml(desc)}</div>
        ${sampleBadge}
      `;
      btn.addEventListener("click", () => {
        state.selectedDocCode = dt.code;
        renderDocTypes();
        showScreen("screen-input-method");
      });
      container.appendChild(btn);
    });
  }

  async function loadRequirementsAndShow() {
    const isEn = lang() === "en";
    const errBox = document.getElementById("req-error");
    const continueBtn = document.getElementById("btn-req-continue");
    const list = document.getElementById("req-list");
    errBox.classList.add("hidden");
    continueBtn.disabled = false;
    try {
      const data = await GabAIApi.request(`/api/resident/requirements/${encodeURIComponent(state.selectedDocCode)}`);
      const docTitle = isEn ? data.document_type.name_en : data.document_type.name_fil;
      document.getElementById("req-subtitle").textContent = docTitle;

      const placeholderNotice = document.getElementById("req-placeholder-notice");
      placeholderNotice.classList.toggle("hidden", !data.contains_placeholders);
      document.getElementById("req-placeholder-text").textContent = isEn
        ? "Note: These are sample placeholder requirements until the official City Civil Registrar's Office checklist is updated."
        : "Paalala: Ito ay pansamantalang sample requirements lamang habang ina-update ang opisyal na listahan ng City Civil Registrar's Office.";

      list.innerHTML = "";
      data.requirements.forEach((req, idx) => {
        const div = document.createElement("div");
        div.className = "req-item";
        const title = isEn ? req.title_en : req.title_fil;
        const details = isEn ? req.details_en : req.details_fil;
        div.innerHTML = `
          <div class="req-item-title">${idx + 1}. ${escapeHtml(title)}</div>
          <div class="req-item-details">${escapeHtml(details)}</div>
        `;
        list.appendChild(div);
      });
      showScreen("screen-requirements");
    } catch (err) {
      list.innerHTML = "";
      document.getElementById("req-placeholder-notice").classList.add("hidden");
      continueBtn.disabled = true;
      errBox.textContent = err.message;
      errBox.classList.remove("hidden");
      showScreen("screen-requirements");
    }
  }

  async function startRequestSession() {
    const errBox = document.getElementById("req-error");
    errBox.classList.add("hidden");
    const btn = document.getElementById("btn-req-continue");
    btn.disabled = true;
    try {
      state.session = await GabAIApi.request("/api/resident/sessions", {
        method: "POST",
        body: JSON.stringify({
          document_type_code: state.selectedDocCode,
          language: lang(),
          input_mode: state.selectedInputMode,
        }),
      });
      state.currentIndex = 0;
      state.editingFromReview = false;
      showScreen("screen-form");
      renderCurrentQuestion(true);
    } catch (err) {
      errBox.textContent = err.message;
      errBox.classList.remove("hidden");
    } finally {
      btn.disabled = false;
    }
  }

  function setVoiceState(vState, customMessage) {
    const panel = document.getElementById("voice-panel");
    const textEl = document.getElementById("voice-state-text");
    const micLabel = document.getElementById("btn-mic-label");
    const isEn = lang() === "en";

    panel.setAttribute("data-voice-state", vState);

    const defaults = {
      ready: lbl("voice_ready", "Handa na po akong makinig.", "I am ready to listen."),
      listening: lbl(
        "voice_listening",
        "Nakikinig po ako. Maaari na kayong magsalita.",
        "I am listening. You may speak now."
      ),
      processing: lbl(
        "voice_processing",
        "Sandali lamang po. Pinoproseso ang inyong sagot.",
        "Just a moment. Processing your answer."
      ),
      success: lbl(
        "voice_success",
        "Ito po ang aking narinig. Tama po ba?",
        "Here is what I heard. Is this correct?"
      ),
      error: lbl(
        "voice_error",
        "Pasensya na po, hindi ko naintindihan. Maaari po ba ninyong ulitin?",
        "Sorry, I did not understand. Could you please repeat?"
      ),
    };

    textEl.textContent = customMessage || defaults[vState] || defaults.ready;

    if (vState === "listening") {
      micLabel.textContent = isEn ? "Stop listening" : "Ihinto ang pakikinig";
    } else if (vState === "error") {
      micLabel.textContent = isEn ? "Try speaking again" : "Subukan muli";
    } else {
      micLabel.textContent = isEn ? "Press to speak" : "Pindutin upang magsalita";
    }
  }

  function showFormBanner(kind, message) {
    const banner = document.getElementById("form-feedback-banner");
    banner.className = `alert alert-${kind}`;
    banner.textContent = message;
    banner.classList.remove("hidden");
  }

  function clearFormBanner() {
    const banner = document.getElementById("form-feedback-banner");
    banner.classList.add("hidden");
    banner.textContent = "";
  }

  function syncModeSwitchUI() {
    const mode = state.selectedInputMode;
    document.getElementById("switch-voice-btn").setAttribute("aria-pressed", String(mode === "voice"));
    document.getElementById("switch-text-btn").setAttribute("aria-pressed", String(mode === "text"));
    document.getElementById("voice-panel").classList.toggle("hidden", mode !== "voice");
  }

  function renderCurrentQuestion(shouldSpeak = true) {
    if (!state.session || !state.session.fields.length) return;
    const fields = state.session.fields;
    const field = fields[state.currentIndex];
    const isEn = lang() === "en";

    const total = fields.length;
    const step = state.currentIndex + 1;
    const pct = Math.round((step / total) * 100);

    document.getElementById("progress-step-label").textContent = isEn
      ? `Step ${step} of ${total}`
      : `Hakbang ${step} ng ${total}`;
    document.getElementById("progress-percent-label").textContent = `${pct}%`;
    document.getElementById("progress-fill").style.width = `${pct}%`;
    document.getElementById("progress-bar-role").setAttribute("aria-valuenow", String(pct));

    const tpl = state.session.template || {};
    document.getElementById("form-name-label").textContent = isEn
      ? "Form being answered:"
      : "Sinasagutang Form:";
    document.getElementById("form-name-value").textContent =
      (isEn ? tpl.document_name_en : tpl.document_name_fil) || "";

    const questionText = displayQuestionText(field, isEn);
    const hintText =
      field.field_key === "relationship_to_owner" ? "" : isEn ? field.hint_en : field.hint_fil;
    document.getElementById("question-heading").textContent = questionText;
    document.getElementById("question-hint").textContent = hintText || "";

    clearFormBanner();
    state.lastTranscript = null;
    syncModeSwitchUI();
    setVoiceState("ready");

    const answerInput = document.getElementById("answer-input");
    const datePickerWrap = document.getElementById("date-picker-wrap");
    const datePicker = document.getElementById("answer-date-picker");
    const choicesWrap = document.getElementById("select-choices-wrap");

    const existingValue = field.normalized_value || field.answer_value || "";
    answerInput.value = existingValue;
    if (field.field_type === "number") {
      answerInput.type = "number";
      const minVal = field.validation_rules?.min_value ?? 1;
      const maxVal = field.validation_rules?.max_value ?? 10;
      answerInput.min = String(minVal);
      answerInput.max = String(maxVal);
      answerInput.step = "1";
    } else {
      answerInput.type = field.field_type === "phone" ? "tel" : "text";
      answerInput.removeAttribute("min");
      answerInput.removeAttribute("max");
      answerInput.removeAttribute("step");
    }
    answerInput.placeholder = isEn ? "Type or verify your answer..." : "I-type o suriin ang sagot...";

    if (field.field_type === "date") {
      datePickerWrap.classList.remove("hidden");
      datePicker.value = /^\d{4}-\d{2}-\d{2}$/.test(existingValue) ? existingValue : "";
    } else {
      datePickerWrap.classList.add("hidden");
      datePicker.value = "";
    }

    choicesWrap.innerHTML = "";
    const choices = field.validation_rules?.choices || [];
    if (field.field_type === "select" && choices.length && !isInlineChoiceField(field)) {
      choicesWrap.classList.remove("hidden");
      choices.forEach((ch) => {
        const b = document.createElement("button");
        b.type = "button";
        const isSel = existingValue === ch.value;
        b.className = "select-option-btn" + (isSel ? " selected" : "");
        const label = isEn ? ch.label_en : ch.label_fil;
        b.innerHTML = `<span>${escapeHtml(label)}</span><span aria-hidden="true">${isSel ? ICON_CHECK : ""}</span>`;
        b.addEventListener("click", () => {
          answerInput.value = ch.value;
          choicesWrap.querySelectorAll(".select-option-btn").forEach((el) => {
            el.classList.remove("selected");
            el.lastElementChild.innerHTML = "";
          });
          b.classList.add("selected");
          b.lastElementChild.innerHTML = ICON_CHECK;
        });
        choicesWrap.appendChild(b);
      });
    } else {
      choicesWrap.classList.add("hidden");
    }

    document.getElementById("btn-confirm-label").textContent = state.editingFromReview
      ? isEn
        ? "Save and Return to Summary"
        : "I-save at Bumalik sa Buod"
      : isEn
        ? "Confirm and Continue"
        : "Kumpirmahin at Magpatuloy";

    document.getElementById("btn-skip-question").classList.toggle("hidden", !isSkippableField(field));

    if (shouldSpeak) {
      GabAIVoice.speak(buildQuestionSpeech(field, questionText), lang(), GabAIA11y.state.speechRate);
    }
  }

  async function handleVoiceTranscript(transcript) {
    const field = state.session.fields[state.currentIndex];
    if (isSkippableField(field) && isSkipIntent(transcript)) {
      await skipCurrentQuestion();
      return;
    }
    state.lastTranscript = transcript;
    try {
      const res = await GabAIApi.request(`/api/resident/sessions/${state.session.reference_code}/normalize`, {
        method: "POST",
        body: JSON.stringify({ field_id: field.id, raw_text: transcript }),
      });
      const input = document.getElementById("answer-input");
      input.value = res.normalized_text || transcript;

      if (field.field_type === "date" && /^\d{4}-\d{2}-\d{2}$/.test(input.value)) {
        document.getElementById("answer-date-picker").value = input.value;
      }

      if (field.field_type === "select") {
        document.querySelectorAll(".select-option-btn").forEach((b) => {
          const matches = b.textContent.toLowerCase().includes(input.value.toLowerCase().split(" ")[0]);
          b.classList.toggle("selected", matches);
        });
      }

      const note = lang() === "en" ? res.note_en : res.note_fil;
      const needsClar = Boolean(res.needs_clarification) || res.confidence === "low";
      setVoiceState("success", note);
      showFormBanner(
        needsClar ? "warning" : "success",
        needsClar
          ? note
          : lang() === "en"
            ? "Please review the text box below and press Confirm when ready."
            : "Pakisuri po ang nakasulat sa kahon sa ibaba bago pindutin ang Kumpirmahin."
      );
      if (needsClar && note) {
        GabAIVoice.speak(note, lang(), GabAIA11y.state.speechRate);
      }
    } catch (_) {
      document.getElementById("answer-input").value = transcript;
      setVoiceState("success");
    }
  }

  async function skipCurrentQuestion() {
    if (!state.session) return;
    const field = state.session.fields[state.currentIndex];
    if (!isSkippableField(field)) return;
    document.getElementById("answer-input").value = "";
    state.lastTranscript = null;
    await submitCurrentAnswer();
  }

  async function submitCurrentAnswer() {
    const field = state.session.fields[state.currentIndex];
    const answerVal = document.getElementById("answer-input").value;
    const btn = document.getElementById("btn-confirm-continue");
    const isEn = lang() === "en";
    clearFormBanner();
    btn.disabled = true;

    try {
      const res = await GabAIApi.request(`/api/resident/sessions/${state.session.reference_code}/answer`, {
        method: "POST",
        body: JSON.stringify({
          field_id: field.id,
          answer_value: answerVal,
          raw_transcript: state.lastTranscript,
          input_mode: state.selectedInputMode,
          is_confirmed: true,
        }),
      });

      if (!res.accepted) {
        const msg = res.issues
          .map((i) => (isEn ? i.message_en : i.message_fil))
          .join(" ");
        showFormBanner("error", msg);

        const phoneIssue = res.issues.find((i) => i.rule_code === "INVALID_PHONE");
        if (phoneIssue) {
          GabAIVoice.speakParts(buildPhoneErrorSpeech(phoneIssue), GabAIA11y.state.speechRate);
        } else {
          GabAIVoice.speak(msg, lang(), GabAIA11y.state.speechRate);
        }
        return;
      }

      state.session = res.session;
      if (state.editingFromReview) {
        state.editingFromReview = false;
        showScreen("screen-review");
        renderReviewScreen();
        return;
      }

      if (state.currentIndex + 1 < state.session.fields.length) {
        state.currentIndex += 1;
        renderCurrentQuestion(true);
      } else {
        showScreen("screen-review");
        renderReviewScreen();
      }
    } catch (err) {
      showFormBanner("error", err.message);
    } finally {
      btn.disabled = false;
    }
  }

  function renderReviewScreen() {
    const isEn = lang() === "en";
    const list = document.getElementById("review-list");
    const warnBox = document.getElementById("review-cross-warnings");
    document.getElementById("review-error").classList.add("hidden");
    list.innerHTML = "";
    warnBox.innerHTML = "";
    warnBox.classList.add("hidden");

    const crossIssues = state.session.cross_field_issues || [];
    if (crossIssues.length) {
      warnBox.classList.remove("hidden");
      crossIssues.forEach((ci) => {
        const div = document.createElement("div");
        div.className = `alert alert-${ci.severity === "error" ? "error" : "warning"}`;
        div.textContent = isEn ? ci.message_en : ci.message_fil;
        warnBox.appendChild(div);
      });
    }

    state.session.fields.forEach((f, idx) => {
      const card = document.createElement("div");
      card.className = "summary-card";
      const label = isEn ? f.label_en : f.label_fil;
      const val = (f.normalized_value || f.answer_value || "").trim();
      const displayVal = val || (isEn ? "— Not answered —" : "— Walang sagot —");
      card.innerHTML = `
        <div class="summary-card-content">
          <div class="summary-field-label">${idx + 1}. ${escapeHtml(label)}</div>
          <div class="summary-field-value">${escapeHtml(displayVal)}</div>
        </div>
        <button type="button" class="btn btn-outline btn-sm">
          <span aria-hidden="true">${ICON_EDIT}</span>
          <span>${isEn ? "Edit" : "I-edit"}</span>
        </button>
      `;
      card.querySelector("button").addEventListener("click", () => {
        state.currentIndex = idx;
        state.editingFromReview = true;
        showScreen("screen-form");
        renderCurrentQuestion(true);
      });
      list.appendChild(card);
    });
  }

  async function generatePdfDocument() {
    const errBox = document.getElementById("review-error");
    errBox.classList.add("hidden");
    const btn = document.getElementById("btn-generate-pdf");
    btn.disabled = true;

    showScreen("screen-pdf");
    document.getElementById("pdf-loading").classList.remove("hidden");
    document.getElementById("pdf-ready-view").classList.add("hidden");

    try {
      const res = await GabAIApi.request(
        `/api/resident/sessions/${state.session.reference_code}/generate-pdf`,
        {
          method: "POST",
          body: JSON.stringify({ confirmed_by_resident: true }),
        }
      );

      document.getElementById("pdf-loading").classList.add("hidden");
      document.getElementById("pdf-ready-view").classList.remove("hidden");
      document.getElementById("pdf-ref-display").textContent =
        "Reference Number: " + res.reference_code;

      const viewLink = document.getElementById("btn-view-pdf");
      viewLink.href = res.pdf_url;

      const frame = document.getElementById("pdf-preview-frame");
      frame.src = res.pdf_url;

      GabAIVoice.speak(
        lbl(
          "pdf_success",
          "Matagumpay na nagawa ang inyong request form!",
          "Your request form has been generated successfully!"
        ),
        lang(),
        GabAIA11y.state.speechRate
      );
    } catch (err) {
      showScreen("screen-review");
      errBox.textContent = err.message;
      errBox.classList.remove("hidden");
    } finally {
      btn.disabled = false;
    }
  }

  async function finishAndReset() {
    if (state.session?.reference_code) {
      try {
        await GabAIApi.request(`/api/resident/sessions/${state.session.reference_code}/finish`, {
          method: "POST",
        });
      } catch (_) {}
    }
    state.session = null;
    state.selectedDocCode = null;
    state.currentIndex = 0;
    state.editingFromReview = false;
    state.selectedRating = null;
    state.selectedEaseLabel = null;
    document.getElementById("resident-feedback-comment").value = "";
    document.getElementById("feedback-sent-msg").classList.add("hidden");
    document.querySelectorAll(".feedback-rate-btn").forEach((b) => {
      b.classList.remove("btn-primary");
      b.classList.add("btn-outline");
    });
    document.getElementById("pdf-preview-frame").src = "about:blank";
    renderDocTypes();
    showScreen("screen-welcome");
  }

  function bindEvents() {
    document.getElementById("btn-start").addEventListener("click", () => {
      showScreen("screen-doc-type");
    });

    document.getElementById("btn-doc-back").addEventListener("click", () => {
      showScreen("screen-welcome");
    });

    document.getElementById("choose-voice-btn").addEventListener("click", () => {
      state.selectedInputMode = "voice";
      loadRequirementsAndShow();
    });

    document.getElementById("choose-text-btn").addEventListener("click", () => {
      state.selectedInputMode = "text";
      loadRequirementsAndShow();
    });

    document.getElementById("btn-method-back").addEventListener("click", () => {
      showScreen("screen-doc-type");
    });

    document.getElementById("btn-req-back").addEventListener("click", () => {
      showScreen("screen-input-method");
    });

    document.getElementById("btn-req-continue").addEventListener("click", startRequestSession);

    document.getElementById("switch-voice-btn").addEventListener("click", async () => {
      state.selectedInputMode = "voice";
      syncModeSwitchUI();
      if (state.session) {
        try {
          await GabAIApi.request(`/api/resident/sessions/${state.session.reference_code}/mode`, {
            method: "PATCH",
            body: JSON.stringify({ input_mode: "voice" }),
          });
        } catch (_) {}
      }
    });

    document.getElementById("switch-text-btn").addEventListener("click", async () => {
      GabAIVoice.stopListening();
      state.selectedInputMode = "text";
      syncModeSwitchUI();
      if (state.session) {
        try {
          await GabAIApi.request(`/api/resident/sessions/${state.session.reference_code}/mode`, {
            method: "PATCH",
            body: JSON.stringify({ input_mode: "text" }),
          });
        } catch (_) {}
      }
    });

    document.getElementById("btn-mic-toggle").addEventListener("click", () => {
      clearFormBanner();
      GabAIVoice.startListening({
        language: lang(),
        context: (state.session?.fields?.[state.currentIndex]?.field_type === "address") ? "address" : "",
        onStateChange: (vState) => setVoiceState(vState),
        onTranscript: (text) => handleVoiceTranscript(text),
        onError: (errCode) => {
          const isEn = lang() === "en";
          if (errCode === "not-allowed") {
            setVoiceState(
              "error",
              isEn
                ? "Microphone access was blocked. Please allow the microphone or type your answer below."
                : "Walang pahintulot sa mikropono. Maaari pong i-type na lamang ang sagot sa kahon sa ibaba."
            );
          } else if (errCode === "unsupported") {
            setVoiceState(
              "error",
              isEn
                ? "Voice input is not supported on this browser. Please type your answer below."
                : "Hindi suportado ang voice input sa browser na ito. Pakitype na lamang ang inyong sagot sa ibaba."
            );
          } else {
            setVoiceState("error");
          }
        },
      });
    });

    document.getElementById("answer-date-picker").addEventListener("change", (e) => {
      document.getElementById("answer-input").value = e.target.value;
    });

    document.getElementById("answer-input").addEventListener("input", (e) => {
      const inp = e.target;
      if (inp.type === "number" && inp.min !== "" && Number(inp.min) >= 0) {
        if (inp.value.startsWith("-") || (inp.value !== "" && Number(inp.value) < Number(inp.min))) {
          inp.value = inp.min;
        }
      }
    });

    document.getElementById("btn-repeat-question").addEventListener("click", () => {
      if (!state.session) return;
      const field = state.session.fields[state.currentIndex];
      const qText = displayQuestionText(field, lang() === "en");
      GabAIVoice.speak(buildQuestionSpeech(field, qText), lang(), GabAIA11y.state.speechRate);
    });

    document.getElementById("btn-prev-question").addEventListener("click", () => {
      if (state.editingFromReview) {
        state.editingFromReview = false;
        showScreen("screen-review");
        renderReviewScreen();
        return;
      }
      if (state.currentIndex > 0) {
        state.currentIndex -= 1;
        renderCurrentQuestion(true);
      } else {
        showScreen("screen-requirements");
      }
    });

    document.getElementById("btn-confirm-continue").addEventListener("click", submitCurrentAnswer);

    document.getElementById("btn-skip-question").addEventListener("click", skipCurrentQuestion);

    document.getElementById("btn-review-back").addEventListener("click", () => {
      if (state.session?.fields?.length) {
        state.currentIndex = state.session.fields.length - 1;
        state.editingFromReview = false;
        showScreen("screen-form");
        renderCurrentQuestion(true);
      }
    });

    document.getElementById("btn-generate-pdf").addEventListener("click", generatePdfDocument);

    document.getElementById("btn-print-pdf").addEventListener("click", () => {
      const frame = document.getElementById("pdf-preview-frame");
      try {
        frame.contentWindow.focus();
        frame.contentWindow.print();
      } catch (_) {
        window.open(document.getElementById("btn-view-pdf").href, "_blank");
      }
    });

    document.querySelectorAll(".feedback-rate-btn").forEach((btn) => {
      btn.addEventListener("click", () => {
        state.selectedRating = Number(btn.dataset.rating);
        state.selectedEaseLabel = btn.dataset.ease;
        document.querySelectorAll(".feedback-rate-btn").forEach((b) => {
          b.classList.toggle("btn-primary", b === btn);
          b.classList.toggle("btn-outline", b !== btn);
        });
      });
    });

    document.getElementById("btn-submit-feedback").addEventListener("click", async () => {
      if (!state.session) return;
      const comment = document.getElementById("resident-feedback-comment").value.trim();
      const rating = state.selectedRating || 5;
      try {
        await GabAIApi.request(`/api/resident/sessions/${state.session.reference_code}/feedback`, {
          method: "POST",
          body: JSON.stringify({
            rating,
            ease_label: state.selectedEaseLabel || "Madali",
            comment,
          }),
        });
        document.getElementById("feedback-sent-msg").classList.remove("hidden");
      } catch (_) {}
    });

    document.getElementById("btn-finish").addEventListener("click", finishAndReset);
  }

  async function init() {
    GabAIA11y.init(async (newLang) => {
      applyStaticTranslations();
      if (state.session) {
        try {
          await GabAIApi.request(`/api/resident/sessions/${state.session.reference_code}/mode`, {
            method: "PATCH",
            body: JSON.stringify({ language: newLang }),
          });
        } catch (_) {}
      }
    });

    await GabAIVoice.init();
    bindEvents();

    try {
      state.bootstrap = await GabAIApi.request("/api/resident/bootstrap");
      applyStaticTranslations();
    } catch (err) {
      console.error("Failed to load bootstrap:", err);
    }
  }

  document.addEventListener("DOMContentLoaded", init);
})();
