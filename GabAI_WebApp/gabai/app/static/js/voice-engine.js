/* Voice Engine: Text-to-Speech (SpeechSynthesis) & Speech-to-Text (Web Speech API + optional server STT) */

const GabAIVoice = {
  recognition: null,
  isListening: false,
  mediaRecorder: null,
  mediaStream: null,
  serverSttConfigured: false,

  async init() {
    try {
      const status = await GabAIApi.request("/api/voice/status");
      this.serverSttConfigured = Boolean(status.server_stt_configured);
    } catch (_) {
      this.serverSttConfigured = false;
    }
  },

  supportsBrowserSTT() {
    return Boolean(window.SpeechRecognition || window.webkitSpeechRecognition);
  },

  speak(text, language = "fil", rate = 0.88) {
    if (!text || !window.speechSynthesis || !GabAIA11y.state.ttsEnabled) return;
    window.speechSynthesis.cancel();

    const utterance = new SpeechSynthesisUtterance(text);
    const voices = window.speechSynthesis.getVoices() || [];
    const targetLang = language === "en" ? "en-PH" : "fil-PH";
    utterance.lang = targetLang;
    utterance.rate = rate;
    utterance.pitch = 1.0;

    // Pick best matching Filipino/Tagalog or English voice available on the device
    const preferred =
      voices.find((v) => v.lang.toLowerCase().startsWith(language === "en" ? "en-ph" : "fil")) ||
      voices.find((v) => v.lang.toLowerCase().startsWith(language === "en" ? "en" : "tl")) ||
      voices.find((v) => v.lang.toLowerCase().startsWith("en"));

    if (preferred) {
      utterance.voice = preferred;
      utterance.lang = preferred.lang;
    }

    window.speechSynthesis.speak(utterance);
  },

  stopSpeaking() {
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

  startListening({ language = "fil", onStateChange, onTranscript, onError }) {
    if (this.isListening) {
      this.stopListening();
      return;
    }

    this.stopSpeaking();

    // Primary: Browser Web Speech API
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

    // Fallback: Ephemeral MediaRecorder -> /api/voice/transcribe (only if server STT configured)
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

    // No speech recognition supported in this browser
    onStateChange("error");
    onError("unsupported");
  },
};
