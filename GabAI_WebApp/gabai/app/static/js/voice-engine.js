

const TAGALOG_MARKERS = new Set([
  "ang", "ng", "mga", "sa", "na", "at", "ay", "po", "opo", "ako", "akin", "aking",
  "ko", "kong", "iyo", "iyong", "ikaw", "ka", "siya", "niya", "ninyo", "inyo",
  "inyong", "namin", "natin", "nila", "kami", "tayo", "si", "ni", "kay", "para",
  "kung", "kapag", "dahil", "ngunit", "pero", "hindi", "wala", "meron", "mayroon",
  "may", "oo", "ito", "iyan", "iyon", "dito", "diyan", "doon", "ano", "sino",
  "saan", "kailan", "paano", "bakit", "ilan", "magkano", "alin", "gusto", "ayaw",
  "kailangan", "maaari", "puwede", "paki", "pakiusap", "salamat", "pasensya",
  "magandang", "umaga", "hapon", "gabi", "araw", "bukas", "kahapon", "ngayon",
  "pangalan", "tirahan", "petsa", "numero", "telepono", "kopya", "kopya",
  "layunin", "dahilan", "dokumento", "humihiling", "hinihiling", "buong",
  "kasalukuyang", "sarili", "asawa", "anak", "magulang", "kinatawan", "relasyon",
  "may-ari", "lugar", "kapanganakan", "paaralan", "bayan", "lungsod", "probinsya",
  "barangay", "kalye", "bilang", "mahal", "tama", "mali", "ulitin", "suriin",
]);

const ENGLISH_MARKERS = new Set([
  "the", "is", "are", "was", "what", "your", "you", "my", "name", "full", "please",
  "enter", "number", "how", "many", "when", "where", "why", "who", "which", "a",
  "an", "of", "to", "for", "and", "or", "do", "does", "have", "has", "date",
  "birth", "address", "relationship", "purpose", "contact", "phone", "copies",
  "copy", "self", "spouse", "child", "parent", "representative", "senior",
  "citizen", "benefits", "passport", "travel", "legal", "personal", "record",
  "current", "complete", "given", "middle", "last", "first", "month", "day",
  "year", "you're", "i'm",
]);

const KEEP_ACRONYMS = new Set([
  "PUP", "CCRO", "SSS", "GSIS", "PSA", "NSO", "LCR", "ID", "OR", "CRN", "PDF",
  "QR", "SMS", "API", "URL", "ICT", "LGU",
]);

function detectLanguage(text) {
  if (!text) return null;
  const words = String(text).toLowerCase().match(/[a-zñ]+/g) || [];
  let fil = 0;
  let en = 0;
  for (const w of words) {
    if (TAGALOG_MARKERS.has(w)) fil += 1;
    else if (ENGLISH_MARKERS.has(w)) en += 1;
  }
  if (fil === 0 && en === 0) return null;
  if (fil >= 1 && fil >= en) return "fil";
  return "en";
}

const SPELL_OUT_ACRONYMS = new Set(["ID", "SSS", "GSIS"]);

function spellLetters(word) {
  return word
    .split("")
    .map((ch) => ch.toUpperCase() + ".")
    .join(" ");
}

function spellOutAcronymToken(token, separator) {
  const m = token.match(/^([^A-Za-z]*)([A-Za-z/]+)([^A-Za-z]*)$/);
  if (!m) return token;
  const lead = m[1];
  const core = m[2];
  const trail = m[3];
  let spelled = false;
  const parts = core.split("/").map((part) => {
    if (SPELL_OUT_ACRONYMS.has(part.toUpperCase()) && /[A-Z]/.test(part)) {
      spelled = true;
      return spellLetters(part);
    }
    return part;
  });
  if (!spelled) return token;
  return lead + parts.join(separator) + trail;
}

function prepareTextForSpeech(text, lang) {
  if (!text) return "";
  let s = String(text).replace(/\s+/g, " ").trim();
  s = s.replace(/\s+([,.;:!?])/g, "$1");
  s = s
    .split(" ")
    .map((tok) => {
      const bare = tok.replace(/[^A-Za-z]/g, "");
      if (bare.length >= 2 && bare === bare.toUpperCase() && !KEEP_ACRONYMS.has(bare)) {
        return tok.replace(bare, bare.charAt(0) + bare.slice(1).toLowerCase());
      }
      return tok;
    })
    .join(" ");
  const effectiveLang = lang === "en" || lang === "fil" ? lang : detectLanguage(s) || "fil";
  const separator = effectiveLang === "en" ? " or " : " o ";
  s = s
    .split(" ")
    .map((tok) => spellOutAcronymToken(tok, separator))
    .join(" ");
  return s;
}

const GabAIVoice = {
  recognition: null,
  isListening: false,
  mediaRecorder: null,
  mediaStream: null,
  serverSttConfigured: false,
  _voices: [],
  _voicesReady: false,
  _audio: null,
  _audioUrl: null,
  _speakToken: 0,

  async init() {
    try {
      const status = await GabAIApi.request("/api/voice/status");
      this.serverSttConfigured = Boolean(status.server_stt_configured);
    } catch (_) {
      this.serverSttConfigured = false;
    }
    this.loadVoices();
  },

  loadVoices() {
    if (!window.speechSynthesis) return;
    const load = () => {
      const v = window.speechSynthesis.getVoices() || [];
      if (v.length) {
        this._voices = v;
        this._voicesReady = true;
      }
    };
    load();
    if (typeof window.speechSynthesis.onvoiceschanged !== "undefined") {
      window.speechSynthesis.onvoiceschanged = load;
    }
  },

  _normLang(voice) {
    return String(voice.lang || "").toLowerCase().replace("_", "-");
  },

  _pickVoice(target) {
    const voices =
      this._voices.length && this._voicesReady
        ? this._voices
        : window.speechSynthesis.getVoices() || [];
    const lang = (v) => this._normLang(v);
    const name = (v) => String(v.name || "").toLowerCase();

    if (target === "fil") {
      return (
        voices.find((v) => lang(v).startsWith("fil")) ||
        voices.find((v) => lang(v).startsWith("tl")) ||
        voices.find((v) => name(v).includes("tagalog") || name(v).includes("filipino")) ||
        null
      );
    }
    return (
      voices.find((v) => lang(v).startsWith("en-ph")) ||
      voices.find((v) => lang(v).startsWith("en-us")) ||
      voices.find((v) => lang(v).startsWith("en-gb")) ||
      voices.find((v) => lang(v).startsWith("en")) ||
      null
    );
  },

  supportsBrowserSTT() {
    return Boolean(window.SpeechRecognition || window.webkitSpeechRecognition);
  },

  speak(text, language = "fil", rate = 0.88) {
    this.speakParts([{ text, language }], rate);
  },

  speakParts(parts, rate = 0.88) {
    if (!GabAIA11y.state.ttsEnabled) return;
    const segments = (Array.isArray(parts) ? parts : [parts])
      .map((p) => (typeof p === "string" ? { text: p } : p || {}))
      .filter((p) => p.text && String(p.text).trim());
    if (!segments.length) return;

    this.stopSpeaking();
    const token = this._speakToken;

    (async () => {
      for (const seg of segments) {
        if (token !== this._speakToken) return;
        const spokenText = prepareTextForSpeech(seg.text, seg.language);
        if (!spokenText) continue;
        const target =
          seg.language === "en" || seg.language === "fil"
            ? seg.language
            : detectLanguage(spokenText) || "fil";
        try {
          await this._speakServer(spokenText, target, rate, token);
        } catch (_) {
          if (token !== this._speakToken) return;
          await this._speakBrowser(spokenText, target, rate);
        }
      }
    })();
  },

  _speakServer(text, target, rate, token = null) {
    return new Promise((resolve, reject) => {
      fetch(`${GabAIApi.apiBase()}/api/tts`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        credentials: "include",
        body: JSON.stringify({ text, lang: target, rate }),
      })
        .then((resp) => {
          if (!resp.ok) throw new Error(`tts_http_${resp.status}`);
          return resp.blob();
        })
        .then((blob) => {
          if (!blob || blob.size === 0) throw new Error("tts_empty");
          if (token !== null && token !== this._speakToken) {
            resolve();
            return;
          }
          const url = URL.createObjectURL(blob);
          const audio = new Audio(url);
          this._audio = audio;
          this._audioUrl = url;
          const cleanup = () => {
            if (this._audio === audio) this._audio = null;
            if (this._audioUrl === url) {
              URL.revokeObjectURL(url);
              this._audioUrl = null;
            }
          };
          audio.addEventListener("ended", () => {
            cleanup();
            resolve();
          });
          audio.addEventListener("error", () => {
            cleanup();
            reject(new Error("audio_error"));
          });
          audio.play().catch((err) => {
            cleanup();
            reject(err);
          });
        })
        .catch(reject);
    });
  },

  _speakBrowser(text, target, rate) {
    return new Promise((resolve) => {
      if (!window.speechSynthesis) {
        resolve();
        return;
      }
      window.speechSynthesis.cancel();

      const locale = target === "en" ? "en-PH" : "fil-PH";
      const utterance = new SpeechSynthesisUtterance(text);
      utterance.lang = locale;
      utterance.rate = rate;
      utterance.pitch = 1.0;

      const voice = this._pickVoice(target);
      if (voice) {
        const vn = this._normLang(voice);
        const matches = target === "en" ? vn.startsWith("en") : vn.startsWith("fil") || vn.startsWith("tl");
        utterance.voice = voice;
        if (matches) utterance.lang = voice.lang;
      }

      let done = false;
      const finish = () => {
        if (done) return;
        done = true;
        resolve();
      };
      utterance.onend = finish;
      utterance.onerror = finish;
      setTimeout(finish, Math.max(1500, text.length * 110));
      window.speechSynthesis.speak(utterance);
    });
  },

  stopSpeaking() {
    this._speakToken += 1;
    if (this._audio) {
      try {
        this._audio.pause();
      } catch (_) {}
      this._audio = null;
    }
    if (this._audioUrl) {
      URL.revokeObjectURL(this._audioUrl);
      this._audioUrl = null;
    }
    if (window.speechSynthesis) {
      window.speechSynthesis.cancel();
    }
  },

  stopListening() {
    this.isListening = false;
    if (this.recognition) {
      try {
        this.recognition.stop();
      } catch (_) {}
    }
    if (this.mediaRecorder && this.mediaRecorder.state !== "inactive") {
      try {
        this.mediaRecorder.stop();
      } catch (_) {}
    }
    if (this.mediaStream) {
      this.mediaStream.getTracks().forEach((t) => t.stop());
      this.mediaStream = null;
    }
  },

  startListening({ language = "fil", context = "", onStateChange, onTranscript, onError }) {
    if (this.isListening) {
      this.stopListening();
      return;
    }

    this.stopSpeaking();

    if (this.supportsBrowserSTT()) {
      const SpeechRec = window.SpeechRecognition || window.webkitSpeechRecognition;
      const rec = new SpeechRec();
      this.recognition = rec;
      rec.lang = language === "en" ? "en-PH" : "fil-PH";
      rec.interimResults = false;
      rec.maxAlternatives = 1;
      rec.continuous = false;

      let gotResult = false;
      this.isListening = true;
      onStateChange("listening");

      rec.onresult = (event) => {
        gotResult = true;
        this.isListening = false;
        const transcript = event.results?.[0]?.[0]?.transcript || "";
        onStateChange("processing");
        if (transcript.trim()) {
          onTranscript(transcript.trim());
        } else {
          onStateChange("error");
          onError("empty");
        }
      };

      rec.onerror = (event) => {
        this.isListening = false;
        onStateChange("error");
        onError(event.error || "speech_error");
      };

      rec.onend = () => {
        this.isListening = false;
        if (!gotResult) {
          onStateChange("error");
          onError("no_speech");
        }
      };

      try {
        rec.start();
      } catch (err) {
        this.isListening = false;
        onStateChange("error");
        onError("start_failed");
      }
      return;
    }

    if (this.serverSttConfigured && navigator.mediaDevices && navigator.mediaDevices.getUserMedia) {
      navigator.mediaDevices
        .getUserMedia({ audio: true })
        .then((stream) => {
          this.mediaStream = stream;
          const chunks = [];
          const recorder = new MediaRecorder(stream);
          this.mediaRecorder = recorder;
          this.isListening = true;
          onStateChange("listening");

          recorder.ondataavailable = (e) => {
            if (e.data && e.data.size > 0) chunks.push(e.data);
          };

          recorder.onstop = async () => {
            this.isListening = false;
            stream.getTracks().forEach((t) => t.stop());
            onStateChange("processing");
            try {
              const blob = new Blob(chunks, { type: "audio/webm" });
              const fd = new FormData();
              fd.append("audio", blob, "speech.webm");
              fd.append("language", language);
              if (context) fd.append("context", context);
              const res = await GabAIApi.request("/api/voice/transcribe", {
                method: "POST",
                body: fd,
              });
              if (res.transcript) {
                onTranscript(res.transcript);
              } else {
                onStateChange("error");
                onError("no_speech");
              }
            } catch (_) {
              onStateChange("error");
              onError("server_error");
            }
          };

          recorder.start();
        })
        .catch(() => {
          this.isListening = false;
          onStateChange("error");
          onError("not-allowed");
        });
      return;
    }

    onStateChange("error");
    onError("unsupported");
  },
};
