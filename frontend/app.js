(() => {
  "use strict";

  const MAX_UPLOAD_BYTES = 60 * 1024 * 1024;

  const state = {
    presets: [],
    selectedPresetId: "ballad_acoustic",
    mode: "preset",
    sourceFile: null,
    refFile: null,
    currentJob: null,
    isProcessing: false,
    loudnessMatched: false,
    audioCtx: null,
    bufA: null,
    bufB: null,
    srcA: null,
    srcB: null,
    gainA: null,
    gainB: null,
    masterGain: null,
    activeChannel: "B",
    isPlaying: false,
    isLooping: false,
    playStartCtxTime: 0,
    pauseOffsetSec: 0,
    durationSec: 0,
    rafId: null,
  };

  const $ = (id) => document.getElementById(id);

  const els = {
    visitCountValue: $("visitCountValue"),
    trackCountValue: $("trackCountValue"),
    cloudPill: $("cloudPill"),
    healthPill: $("healthPill"),
    healthText: $("healthText"),
    healthWarning: $("healthWarning"),
    sourceDropzone: $("sourceDropzone"),
    sourceFileInput: $("sourceFileInput"),
    sourceEmpty: $("sourceEmpty"),
    sourceFilled: $("sourceFilled"),
    sourceFileName: $("sourceFileName"),
    sourceFileSize: $("sourceFileSize"),
    clearSourceBtn: $("clearSourceBtn"),
    tabPreset: $("tabPreset"),
    tabReference: $("tabReference"),
    presetModeBox: $("presetModeBox"),
    referenceModeBox: $("referenceModeBox"),
    autoOneTouchBtn: $("autoOneTouchBtn"),
    autoSpinner: $("autoSpinner"),
    autoBtnText: $("autoBtnText"),
    autoDetectBanner: $("autoDetectBanner"),
    presetGrid: $("presetGrid"),
    refDropzone: $("refDropzone"),
    refFileInput: $("refFileInput"),
    refEmpty: $("refEmpty"),
    refFilled: $("refFilled"),
    refFileName: $("refFileName"),
    refFileSize: $("refFileSize"),
    clearRefBtn: $("clearRefBtn"),
    overrideRefCheckbox: $("overrideRefCheckbox"),
    sliderWarmth: $("sliderWarmth"),
    sliderAir: $("sliderAir"),
    sliderWidth: $("sliderWidth"),
    sliderLufs: $("sliderLufs"),
    valWarmth: $("valWarmth"),
    valAir: $("valAir"),
    valWidth: $("valWidth"),
    valLufs: $("valLufs"),
    resetSlidersBtn: $("resetSlidersBtn"),
    processBtn: $("processBtn"),
    processSpinner: $("processSpinner"),
    processBtnText: $("processBtnText"),
    processError: $("processError"),
    emptyMonitor: $("emptyMonitor"),
    resultsWorkspace: $("resultsWorkspace"),
    btnChannelA: $("btnChannelA"),
    btnChannelB: $("btnChannelB"),
    loudnessMatchToggle: $("loudnessMatchToggle"),
    loudnessMatchInfo: $("loudnessMatchInfo"),
    waveformCanvas: $("waveformCanvas"),
    audioLoadingOverlay: $("audioLoadingOverlay"),
    playPauseBtn: $("playPauseBtn"),
    stopBtn: $("stopBtn"),
    loopBtn: $("loopBtn"),
    timeReadout: $("timeReadout"),
    volumeSlider: $("volumeSlider"),
    resultModeBadge: $("resultModeBadge"),
    mBeforeLufs: $("mBeforeLufs"),
    mAfterLufs: $("mAfterLufs"),
    mDeltaLufs: $("mDeltaLufs"),
    mBeforePeak: $("mBeforePeak"),
    mAfterPeak: $("mAfterPeak"),
    mDeltaPeak: $("mDeltaPeak"),
    mBeforeDr: $("mBeforeDr"),
    mAfterDr: $("mAfterDr"),
    mDeltaDr: $("mDeltaDr"),
    spectrumCanvas: $("spectrumCanvas"),
    spectrumTooltip: $("spectrumTooltip"),
    downloadWavBtn: $("downloadWavBtn"),
    downloadMp3Btn: $("downloadMp3Btn"),
    wavSizeBadge: $("wavSizeBadge"),
    mp3SizeBadge: $("mp3SizeBadge"),
  };

  function formatBytes(bytes) {
    if (!Number.isFinite(bytes)) return "—";
    if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(0)} KB`;
    return `${(bytes / (1024 * 1024)).toFixed(2)} MB`;
  }

  function formatTime(sec) {
    if (!Number.isFinite(sec) || sec < 0) sec = 0;
    const m = Math.floor(sec / 60);
    const s = Math.floor(sec % 60);
    return `${String(m).padStart(2, "0")}:${String(s).padStart(2, "0")}`;
  }

  const VISIT_SESSION_KEY = "tinjay_cloud_visited_v1";

  function renderStats(stats) {
    if (!stats || stats.ok !== true) return;
    if (els.visitCountValue && Number.isFinite(stats.visits)) {
      els.visitCountValue.textContent = Number(stats.visits).toLocaleString("vi-VN");
    }
    if (els.trackCountValue && Number.isFinite(stats.tracks)) {
      els.trackCountValue.textContent = Number(stats.tracks).toLocaleString("vi-VN");
    }
  }

  async function initSocialProofStats() {
    let alreadyVisited = false;
    try {
      alreadyVisited = sessionStorage.getItem(VISIT_SESSION_KEY) === "1";
    } catch (_) {
      alreadyVisited = false;
    }

    try {
      const res = await fetch(alreadyVisited ? "/api/stats" : "/api/stats/visit", {
        method: alreadyVisited ? "GET" : "POST",
        cache: "no-store",
      });
      if (!res.ok) return;
      const data = await res.json();
      if (data && data.ok === true) {
        renderStats(data);
        if (!alreadyVisited) {
          try {
            sessionStorage.setItem(VISIT_SESSION_KEY, "1");
          } catch (_) {}
        }
      }
    } catch (_) {
      // Fail-safe: keep "—" when offline or stats provider unavailable
    }
  }

  function updateProcessButtonState() {
    const hasSource = Boolean(state.sourceFile);
    const refOk = state.mode === "preset" || Boolean(state.refFile);
    els.processBtn.disabled = state.isProcessing || !hasSource || !refOk;
    if (els.autoOneTouchBtn) {
      els.autoOneTouchBtn.disabled = state.isProcessing || !hasSource;
    }
  }

  function showError(msg) {
    if (!msg) {
      els.processError.classList.add("hidden");
      els.processError.textContent = "";
      return;
    }
    els.processError.textContent = msg;
    els.processError.classList.remove("hidden");
  }

  async function loadHealth() {
    try {
      const res = await fetch("/api/health");
      const data = await res.json();
      if (data.max_upload_mb && data.ttl_minutes) {
        els.cloudPill.textContent = `☁️ Tối đa ${data.max_upload_mb}MB/file • Tự dọn sau ${data.ttl_minutes} phút`;
      }
      if (data.ok) {
        els.healthPill.classList.add("ok");
        els.healthPill.classList.remove("err");
        els.healthText.textContent = "Hệ thống sẵn sàng (FFmpeg + DSP)";
        els.healthWarning.classList.add("hidden");
      } else {
        els.healthPill.classList.add("err");
        els.healthPill.classList.remove("ok");
        els.healthText.textContent = "Thiếu thành phần hệ thống";
        els.healthWarning.textContent = `⚠️ Cảnh báo hệ thống: ${data.message_vi}`;
        els.healthWarning.classList.remove("hidden");
      }
    } catch (_) {
      els.healthPill.classList.add("err");
      els.healthText.textContent = "Mất kết nối backend";
      els.healthWarning.textContent = "Không thể kết nối tới máy chủ Cloud.";
      els.healthWarning.classList.remove("hidden");
    }
  }

  async function loadPresets() {
    const res = await fetch("/api/presets");
    const data = await res.json();
    state.presets = data.presets || [];
    renderPresets();
    applyPresetToSliders(state.selectedPresetId);
  }

  function renderPresets() {
    els.presetGrid.innerHTML = "";
    state.presets.forEach((p) => {
      const card = document.createElement("button");
      card.type = "button";
      card.className = `preset-card ${p.id === state.selectedPresetId ? "active" : ""}`;
      card.innerHTML = `
        <div class="preset-name">${p.name_vi}</div>
        <div class="preset-badge">${p.badge_vi}</div>
        <div class="preset-desc">${p.description_vi}</div>
      `;
      card.addEventListener("click", () => {
        state.selectedPresetId = p.id;
        renderPresets();
        applyPresetToSliders(p.id);
      });
      els.presetGrid.appendChild(card);
    });
  }

  function applyPresetToSliders(presetId) {
    const preset = state.presets.find((p) => p.id === presetId);
    if (!preset) return;
    els.sliderWarmth.value = preset.default_warmth_db;
    els.sliderAir.value = preset.default_air_db;
    els.sliderWidth.value = preset.default_width;
    els.sliderLufs.value = preset.target_lufs;
    syncSliderBadges();
  }

  function syncSliderBadges() {
    const w = parseFloat(els.sliderWarmth.value);
    const a = parseFloat(els.sliderAir.value);
    const width = parseFloat(els.sliderWidth.value);
    const lufs = parseFloat(els.sliderLufs.value);
    els.valWarmth.textContent = `${w > 0 ? "+" : ""}${w.toFixed(1)} dB`;
    els.valAir.textContent = `${a > 0 ? "+" : ""}${a.toFixed(1)} dB`;
    els.valWidth.textContent = `${width.toFixed(0)} %`;
    els.valLufs.textContent = `${lufs.toFixed(1)} LUFS`;
  }

  function setupDropzone(zoneEl, inputEl, onFile) {
    zoneEl.addEventListener("click", (e) => {
      if (e.target.closest(".btn-icon")) return;
      inputEl.click();
    });
    zoneEl.addEventListener("keydown", (e) => {
      if (e.key === "Enter" || e.key === " ") {
        e.preventDefault();
        inputEl.click();
      }
    });
    inputEl.addEventListener("change", () => {
      if (inputEl.files && inputEl.files[0]) {
        onFile(inputEl.files[0]);
      }
    });
    ["dragenter", "dragover"].forEach((evt) => {
      zoneEl.addEventListener(evt, (e) => {
        e.preventDefault();
        e.stopPropagation();
        zoneEl.classList.add("drag-over");
      });
    });
    ["dragleave", "drop"].forEach((evt) => {
      zoneEl.addEventListener(evt, (e) => {
        e.preventDefault();
        e.stopPropagation();
        zoneEl.classList.remove("drag-over");
      });
    });
    zoneEl.addEventListener("drop", (e) => {
      const files = e.dataTransfer && e.dataTransfer.files;
      if (files && files[0]) {
        onFile(files[0]);
      }
    });
  }

  function setSourceFile(file) {
    if (file && file.size > MAX_UPLOAD_BYTES) {
      showError(`File nhạc gốc (${formatBytes(file.size)}) vượt quá giới hạn Cloud 60MB.`);
      return;
    }
    state.sourceFile = file;
    if (file) {
      els.sourceFileName.textContent = file.name;
      els.sourceFileSize.textContent = formatBytes(file.size);
      els.sourceEmpty.classList.add("hidden");
      els.sourceFilled.classList.remove("hidden");
    } else {
      els.sourceFileInput.value = "";
      els.sourceEmpty.classList.remove("hidden");
      els.sourceFilled.classList.add("hidden");
    }
    showError("");
    updateProcessButtonState();
  }

  function setRefFile(file) {
    if (file && file.size > MAX_UPLOAD_BYTES) {
      showError(`File nhạc mẫu (${formatBytes(file.size)}) vượt quá giới hạn Cloud 60MB.`);
      return;
    }
    state.refFile = file;
    if (file) {
      els.refFileName.textContent = file.name;
      els.refFileSize.textContent = formatBytes(file.size);
      els.refEmpty.classList.add("hidden");
      els.refFilled.classList.remove("hidden");
    } else {
      els.refFileInput.value = "";
      els.refEmpty.classList.remove("hidden");
      els.refFilled.classList.add("hidden");
    }
    showError("");
    updateProcessButtonState();
  }

  function setMode(mode) {
    state.mode = mode;
    if (mode === "preset") {
      els.tabPreset.classList.add("active");
      els.tabReference.classList.remove("active");
      els.presetModeBox.classList.remove("hidden");
      els.referenceModeBox.classList.add("hidden");
    } else {
      els.tabReference.classList.add("active");
      els.tabPreset.classList.remove("active");
      els.referenceModeBox.classList.remove("hidden");
      els.presetModeBox.classList.add("hidden");
    }
    updateProcessButtonState();
  }

  async function runRemaster(requestedMode = null) {
    if (!state.sourceFile || state.isProcessing) return;
    showError("");
    stopAudio();

    const effectiveMode = requestedMode || state.mode;
    const isAutoRun = effectiveMode === "auto";

    state.isProcessing = true;
    updateProcessButtonState();
    if (isAutoRun) {
      els.autoSpinner.classList.remove("hidden");
      els.autoBtnText.textContent = "Đang phân tích BPM, Bass & độ động...";
    } else {
      els.processSpinner.classList.remove("hidden");
      els.processBtnText.textContent =
        effectiveMode === "reference"
          ? "Đang phân tích & Match Reference..."
          : "Đang xử lý làm sạch & Remaster...";
    }

    const formData = new FormData();
    formData.append("file", state.sourceFile);
    formData.append("mode", effectiveMode);
    formData.append("preset_id", state.selectedPresetId);
    formData.append("warmth_db", els.sliderWarmth.value);
    formData.append("air_db", els.sliderAir.value);
    formData.append("stereo_width", els.sliderWidth.value);
    formData.append("target_lufs", els.sliderLufs.value);
    formData.append("override_reference_tweaks", els.overrideRefCheckbox.checked ? "true" : "false");

    if (effectiveMode === "reference" && state.refFile) {
      formData.append("reference_file", state.refFile);
    }

    try {
      const res = await fetch("/api/remaster", {
        method: "POST",
        body: formData,
      });
      const payload = await res.json();
      if (!res.ok) {
        throw new Error(payload.detail || "Không thể remaster file âm thanh.");
      }

      if (payload.auto_detected) {
        state.selectedPresetId = payload.preset_id;
        renderPresets();
        applyPresetToSliders(payload.preset_id);
        const f = payload.auto_detected.features || {};
        els.autoDetectBanner.innerHTML = `
          <strong>✅ Đã tự chọn: ${payload.auto_detected.preset_name_vi}</strong><br/>
          <span>${payload.auto_detected.reason_vi} (BPM ~${f.bpm ?? "—"} • Bass ${f.bass_ratio_pct ?? "—"}% • DR ${f.dynamic_range_db ?? "—"} dB)</span>
        `;
        els.autoDetectBanner.classList.remove("hidden");
      } else if (!isAutoRun) {
        els.autoDetectBanner.classList.add("hidden");
      }

      state.currentJob = payload;
      if (payload.stats) {
        renderStats(payload.stats);
      }
      await presentResults(payload);
    } catch (err) {
      showError(err.message || "Lỗi không xác định khi remaster.");
    } finally {
      state.isProcessing = false;
      els.processSpinner.classList.add("hidden");
      els.processBtnText.textContent = "✨ BẮT ĐẦU REMASTER NGAY";
      els.autoSpinner.classList.add("hidden");
      els.autoBtnText.textContent = "⚡ AUTO 1-CHẠM THÔNG MINH — Tự phân tích & chọn Preset";
      updateProcessButtonState();
    }
  }

  async function presentResults(job) {
    els.emptyMonitor.classList.add("hidden");
    els.resultsWorkspace.classList.remove("hidden");

    if (job.mode === "reference") {
      els.resultModeBadge.textContent = "Chế độ: Match Reference";
    } else if (job.mode === "auto") {
      const p = state.presets.find((x) => x.id === job.preset_id);
      els.resultModeBadge.textContent = `Auto 1-Chạm: ${p ? p.name_vi : job.preset_id}`;
    } else {
      const p = state.presets.find((x) => x.id === job.preset_id);
      els.resultModeBadge.textContent = `Preset: ${p ? p.name_vi : job.preset_id}`;
    }

    const b = job.metrics.before;
    const a = job.metrics.after;

    els.mBeforeLufs.textContent = `${b.lufs.toFixed(1)} LUFS`;
    els.mAfterLufs.textContent = `${a.lufs.toFixed(1)} LUFS`;
    const dLufs = a.lufs - b.lufs;
    els.mDeltaLufs.textContent = `Thay đổi: ${dLufs >= 0 ? "+" : ""}${dLufs.toFixed(1)} LU`;

    els.mBeforePeak.textContent = `${b.true_peak_dbtp.toFixed(2)} dBTP`;
    els.mAfterPeak.textContent = `${a.true_peak_dbtp.toFixed(2)} dBTP`;
    els.mDeltaPeak.textContent = a.true_peak_dbtp <= -0.5 ? "An toàn (Không bị vỡ tiếng)" : "Cận ngưỡng đỉnh 0 dBTP";

    els.mBeforeDr.textContent = `${b.dynamic_range_db.toFixed(1)} dB`;
    els.mAfterDr.textContent = `${a.dynamic_range_db.toFixed(1)} dB`;
    const dDr = a.dynamic_range_db - b.dynamic_range_db;
    els.mDeltaDr.textContent = `Biên độ: ${dDr >= 0 ? "+" : ""}${dDr.toFixed(1)} dB`;

    els.downloadWavBtn.href = `/api/jobs/${job.job_id}/download/wav`;
    els.downloadWavBtn.download = job.files.wav_filename;
    els.wavSizeBadge.textContent = formatBytes(job.files.wav_size_bytes);

    els.downloadMp3Btn.href = `/api/jobs/${job.job_id}/download/mp3`;
    els.downloadMp3Btn.download = job.files.mp3_filename;
    els.mp3SizeBadge.textContent = formatBytes(job.files.mp3_size_bytes);

    drawSpectrum(job.spectrum);
    drawWaveform(0);

    await loadAudioBuffers(job.job_id);
  }

  function ensureAudioContext() {
    if (!state.audioCtx) {
      const Ctx = window.AudioContext || window.webkitAudioContext;
      state.audioCtx = new Ctx();
      state.masterGain = state.audioCtx.createGain();
      state.masterGain.gain.value = parseFloat(els.volumeSlider.value);
      state.masterGain.connect(state.audioCtx.destination);

      state.gainA = state.audioCtx.createGain();
      state.gainB = state.audioCtx.createGain();
      state.gainA.connect(state.masterGain);
      state.gainB.connect(state.masterGain);
    }
    if (state.audioCtx.state === "suspended") {
      state.audioCtx.resume();
    }
  }

  async function loadAudioBuffers(jobId) {
    els.audioLoadingOverlay.classList.remove("hidden");
    try {
      ensureAudioContext();
      const [respA, respB] = await Promise.all([
        fetch(`/api/jobs/${jobId}/audio/original`),
        fetch(`/api/jobs/${jobId}/audio/remastered`),
      ]);
      const [arrA, arrB] = await Promise.all([respA.arrayBuffer(), respB.arrayBuffer()]);
      const [bufA, bufB] = await Promise.all([
        state.audioCtx.decodeAudioData(arrA),
        state.audioCtx.decodeAudioData(arrB),
      ]);
      state.bufA = bufA;
      state.bufB = bufB;
      state.durationSec = Math.min(bufA.duration, bufB.duration);
      state.pauseOffsetSec = 0;
      setChannel("B");
      updateTimeReadout(0);
      drawWaveform(0);
    } finally {
      els.audioLoadingOverlay.classList.add("hidden");
    }
  }

  function computeChannelGains() {
    let gainA = 1.0;
    let gainB = 1.0;
    let infoText = "Đang phát mức âm lượng thật";

    if (state.loudnessMatched && state.currentJob && state.currentJob.metrics) {
      const bLufs = state.currentJob.metrics.before.lufs;
      const aLufs = state.currentJob.metrics.after.lufs;
      if (Number.isFinite(bLufs) && Number.isFinite(aLufs)) {
        const diff = aLufs - bLufs;
        if (Math.abs(diff) < 0.1) {
          infoText = "Hai kênh đã bằng độ lớn (~0.0 dB)";
        } else if (diff > 0) {
          gainB = Math.max(0.063, Math.min(1.0, Math.pow(10, -diff / 20)));
          infoText = `Đã hạ kênh B -${diff.toFixed(1)} dB để khớp độ lớn kênh A`;
        } else {
          gainA = Math.max(0.063, Math.min(1.0, Math.pow(10, diff / 20)));
          infoText = `Đã hạ kênh A ${diff.toFixed(1)} dB để khớp độ lớn kênh B`;
        }
      }
    }

    if (els.loudnessMatchInfo) {
      els.loudnessMatchInfo.textContent = infoText;
    }
    return {
      targetA: state.activeChannel === "A" ? gainA : 0.0,
      targetB: state.activeChannel === "B" ? gainB : 0.0,
    };
  }

  function applyLiveChannelGains(instant = false) {
    const { targetA, targetB } = computeChannelGains();
    if (state.audioCtx && state.gainA && state.gainB) {
      const now = state.audioCtx.currentTime;
      state.gainA.gain.cancelScheduledValues(now);
      state.gainB.gain.cancelScheduledValues(now);
      if (instant) {
        state.gainA.gain.setValueAtTime(targetA, now);
        state.gainB.gain.setValueAtTime(targetB, now);
      } else {
        state.gainA.gain.setTargetAtTime(targetA, now, 0.008);
        state.gainB.gain.setTargetAtTime(targetB, now, 0.008);
      }
    }
  }

  function setChannel(channel) {
    state.activeChannel = channel;
    if (channel === "A") {
      els.btnChannelA.classList.add("active-a");
      els.btnChannelB.classList.remove("active-b");
    } else {
      els.btnChannelB.classList.add("active-b");
      els.btnChannelA.classList.remove("active-a");
    }

    applyLiveChannelGains(false);
    drawWaveform(getCurrentPlayheadSec());
  }

  function stopSourcesOnly() {
    [state.srcA, state.srcB].forEach((src) => {
      if (src) {
        try {
          src.onended = null;
          src.stop();
          src.disconnect();
        } catch (_) {}
      }
    });
    state.srcA = null;
    state.srcB = null;
  }

  function getCurrentPlayheadSec() {
    if (!state.isPlaying || !state.audioCtx) {
      return state.pauseOffsetSec;
    }
    const elapsed = state.audioCtx.currentTime - state.playStartCtxTime;
    if (state.durationSec > 0 && state.isLooping) {
      return elapsed % state.durationSec;
    }
    return Math.min(state.durationSec, Math.max(0, elapsed));
  }

  function startAudioAt(offsetSec) {
    if (!state.bufA || !state.bufB) return;
    ensureAudioContext();
    stopSourcesOnly();

    const clamped = Math.max(0, Math.min(offsetSec, Math.max(0, state.durationSec - 0.01)));
    const srcA = state.audioCtx.createBufferSource();
    const srcB = state.audioCtx.createBufferSource();
    srcA.buffer = state.bufA;
    srcB.buffer = state.bufB;
    srcA.loop = state.isLooping;
    srcB.loop = state.isLooping;

    srcA.connect(state.gainA);
    srcB.connect(state.gainB);

    const now = state.audioCtx.currentTime;
    const { targetA, targetB } = computeChannelGains();
    state.gainA.gain.setValueAtTime(targetA, now);
    state.gainB.gain.setValueAtTime(targetB, now);

    srcA.onended = () => {
      if (state.isPlaying && !state.isLooping) {
        pauseAudio(true);
      }
    };

    const startAt = now + 0.02;
    srcA.start(startAt, clamped);
    srcB.start(startAt, clamped);

    state.srcA = srcA;
    state.srcB = srcB;
    state.playStartCtxTime = startAt - clamped;
    state.pauseOffsetSec = clamped;
    state.isPlaying = true;
    els.playPauseBtn.textContent = "⏸ Tạm dừng";
    startRenderLoop();
  }

  function pauseAudio(resetToZero = false) {
    if (state.isPlaying) {
      state.pauseOffsetSec = resetToZero ? 0 : getCurrentPlayheadSec();
    } else if (resetToZero) {
      state.pauseOffsetSec = 0;
    }
    stopSourcesOnly();
    state.isPlaying = false;
    els.playPauseBtn.textContent = "▶ Phát";
    if (state.rafId) {
      cancelAnimationFrame(state.rafId);
      state.rafId = null;
    }
    updateTimeReadout(state.pauseOffsetSec);
    drawWaveform(state.pauseOffsetSec);
  }

  function stopAudio() {
    pauseAudio(true);
  }

  function togglePlayPause() {
    if (!state.bufA || !state.bufB) return;
    if (state.isPlaying) {
      pauseAudio(false);
    } else {
      startAudioAt(state.pauseOffsetSec >= state.durationSec - 0.05 ? 0 : state.pauseOffsetSec);
    }
  }

  function updateTimeReadout(sec) {
    els.timeReadout.textContent = `${formatTime(sec)} / ${formatTime(state.durationSec)}`;
  }

  function startRenderLoop() {
    if (state.rafId) cancelAnimationFrame(state.rafId);
    const tick = () => {
      if (!state.isPlaying) return;
      const pos = getCurrentPlayheadSec();
      updateTimeReadout(pos);
      drawWaveform(pos);
      state.rafId = requestAnimationFrame(tick);
    };
    state.rafId = requestAnimationFrame(tick);
  }

  function drawWaveform(playheadSec) {
    const canvas = els.waveformCanvas;
    const ctx = canvas.getContext("2d");
    const w = canvas.width;
    const h = canvas.height;
    ctx.clearRect(0, 0, w, h);

    ctx.fillStyle = "#0a0e16";
    ctx.fillRect(0, 0, w, h);
    ctx.strokeStyle = "#1c2536";
    ctx.beginPath();
    ctx.moveTo(0, h / 2);
    ctx.lineTo(w, h / 2);
    ctx.stroke();

    if (!state.currentJob || !state.currentJob.waveform) return;
    const peaks =
      state.activeChannel === "A"
        ? state.currentJob.waveform.before
        : state.currentJob.waveform.after;

    const progress = state.durationSec > 0 ? playheadSec / state.durationSec : 0;
    const count = peaks.length;
    const step = w / count;
    const barW = Math.max(2, step * 0.68);
    const activeColor = state.activeChannel === "A" ? "#f59e0b" : "#22d3ee";
    const dimColor = state.activeChannel === "A" ? "rgba(245, 158, 11, 0.28)" : "rgba(34, 211, 238, 0.28)";

    for (let i = 0; i < count; i++) {
      const amp = Math.max(0.03, peaks[i]);
      const barH = amp * (h * 0.84);
      const x = i * step;
      const y = (h - barH) / 2;
      ctx.fillStyle = i / count <= progress ? activeColor : dimColor;
      ctx.fillRect(x, y, barW, barH);
    }

    const px = Math.max(0, Math.min(w, progress * w));
    ctx.strokeStyle = "#ffffff";
    ctx.lineWidth = 2;
    ctx.beginPath();
    ctx.moveTo(px, 0);
    ctx.lineTo(px, h);
    ctx.stroke();
    ctx.lineWidth = 1;
  }

  function drawSpectrum(spectrum) {
    if (!spectrum) return;
    const canvas = els.spectrumCanvas;
    const ctx = canvas.getContext("2d");
    const w = canvas.width;
    const h = canvas.height;
    const pad = { top: 18, right: 18, bottom: 28, left: 42 };
    const plotW = w - pad.left - pad.right;
    const plotH = h - pad.top - pad.bottom;

    ctx.clearRect(0, 0, w, h);
    ctx.fillStyle = "#0a0e16";
    ctx.fillRect(0, 0, w, h);

    const freqs = spectrum.freqs;
    const before = spectrum.before_db;
    const after = spectrum.after_db;
    const minFreq = 25;
    const maxFreq = 19000;

    const allVals = [...before, ...after].filter(Number.isFinite);
    const maxDb = Math.ceil(Math.max(...allVals, -15) / 5) * 5 + 3;
    const minDb = Math.max(-95, Math.floor(Math.min(...allVals, -70) / 5) * 5 - 3);

    const xForFreq = (f) => {
      const ratio = (Math.log10(f) - Math.log10(minFreq)) / (Math.log10(maxFreq) - Math.log10(minFreq));
      return pad.left + ratio * plotW;
    };
    const yForDb = (db) => {
      const ratio = (db - minDb) / Math.max(1, maxDb - minDb);
      return pad.top + (1 - Math.max(0, Math.min(1, ratio))) * plotH;
    };

    const drawZone = (f1, f2, label, color) => {
      const x1 = xForFreq(f1);
      const x2 = xForFreq(f2);
      ctx.fillStyle = color;
      ctx.fillRect(x1, pad.top, x2 - x1, plotH);
      ctx.fillStyle = "rgba(147, 161, 184, 0.72)";
      ctx.font = "11px Segoe UI, sans-serif";
      ctx.fillText(label, x1 + 4, pad.top + 13);
    };
    drawZone(200, 350, "200-350Hz Đục", "rgba(245, 158, 11, 0.06)");
    drawZone(4000, 6000, "4-6kHz Chói", "rgba(239, 68, 68, 0.06)");

    ctx.strokeStyle = "#1a2333";
    ctx.fillStyle = "#7c8ba3";
    ctx.font = "11px Segoe UI, sans-serif";

    [30, 60, 100, 200, 500, 1000, 2000, 5000, 10000, 16000].forEach((f) => {
      const x = xForFreq(f);
      ctx.beginPath();
      ctx.moveTo(x, pad.top);
      ctx.lineTo(x, pad.top + plotH);
      ctx.stroke();
      const label = f >= 1000 ? `${f / 1000}k` : `${f}`;
      ctx.fillText(label, x - 9, h - 8);
    });

    for (let db = Math.ceil(minDb / 10) * 10; db <= maxDb; db += 10) {
      const y = yForDb(db);
      ctx.beginPath();
      ctx.moveTo(pad.left, y);
      ctx.lineTo(pad.left + plotW, y);
      ctx.stroke();
      ctx.fillText(`${db}`, 6, y + 4);
    }

    const drawCurve = (vals, color, dashed, fillArea) => {
      ctx.save();
      ctx.beginPath();
      vals.forEach((db, idx) => {
        const x = xForFreq(freqs[idx]);
        const y = yForDb(db);
        if (idx === 0) ctx.moveTo(x, y);
        else ctx.lineTo(x, y);
      });
      if (dashed) ctx.setLineDash([5, 4]);
      ctx.strokeStyle = color;
      ctx.lineWidth = dashed ? 1.8 : 2.5;
      ctx.stroke();

      if (fillArea) {
        ctx.lineTo(xForFreq(freqs[freqs.length - 1]), pad.top + plotH);
        ctx.lineTo(xForFreq(freqs[0]), pad.top + plotH);
        ctx.closePath();
        const grad = ctx.createLinearGradient(0, pad.top, 0, pad.top + plotH);
        grad.addColorStop(0, "rgba(34, 211, 238, 0.22)");
        grad.addColorStop(1, "rgba(34, 211, 238, 0.0)");
        ctx.fillStyle = grad;
        ctx.fill();
      }
      ctx.restore();
    };

    drawCurve(before, "#f59e0b", true, false);
    drawCurve(after, "#22d3ee", false, true);

    canvas._specGeo = { pad, plotW, plotH, minFreq, maxFreq, freqs, before, after };
  }

  setupDropzone(els.sourceDropzone, els.sourceFileInput, setSourceFile);
  setupDropzone(els.refDropzone, els.refFileInput, setRefFile);

  els.clearSourceBtn.addEventListener("click", (e) => {
    e.stopPropagation();
    setSourceFile(null);
  });
  els.clearRefBtn.addEventListener("click", (e) => {
    e.stopPropagation();
    setRefFile(null);
  });

  els.tabPreset.addEventListener("click", () => setMode("preset"));
  els.tabReference.addEventListener("click", () => setMode("reference"));

  [els.sliderWarmth, els.sliderAir, els.sliderWidth, els.sliderLufs].forEach((s) => {
    s.addEventListener("input", syncSliderBadges);
  });

  els.resetSlidersBtn.addEventListener("click", () => applyPresetToSliders(state.selectedPresetId));
  els.processBtn.addEventListener("click", () => runRemaster(null));
  els.autoOneTouchBtn.addEventListener("click", () => runRemaster("auto"));
  els.loudnessMatchToggle.addEventListener("change", () => {
    state.loudnessMatched = Boolean(els.loudnessMatchToggle.checked);
    applyLiveChannelGains(false);
  });

  els.btnChannelA.addEventListener("click", () => setChannel("A"));
  els.btnChannelB.addEventListener("click", () => setChannel("B"));
  els.playPauseBtn.addEventListener("click", togglePlayPause);
  els.stopBtn.addEventListener("click", stopAudio);
  els.loopBtn.addEventListener("click", () => {
    state.isLooping = !state.isLooping;
    els.loopBtn.classList.toggle("active", state.isLooping);
    if (state.srcA && state.srcB) {
      state.srcA.loop = state.isLooping;
      state.srcB.loop = state.isLooping;
    }
  });

  els.volumeSlider.addEventListener("input", () => {
    if (state.masterGain && state.audioCtx) {
      state.masterGain.gain.setTargetAtTime(parseFloat(els.volumeSlider.value), state.audioCtx.currentTime, 0.01);
    }
  });

  els.waveformCanvas.addEventListener("click", (e) => {
    if (!state.durationSec) return;
    const rect = els.waveformCanvas.getBoundingClientRect();
    const ratio = Math.max(0, Math.min(1, (e.clientX - rect.left) / rect.width));
    const targetSec = ratio * state.durationSec;
    if (state.isPlaying) {
      startAudioAt(targetSec);
    } else {
      state.pauseOffsetSec = targetSec;
      updateTimeReadout(targetSec);
      drawWaveform(targetSec);
    }
  });

  els.spectrumCanvas.addEventListener("mousemove", (e) => {
    const geo = els.spectrumCanvas._specGeo;
    if (!geo) return;
    const rect = els.spectrumCanvas.getBoundingClientRect();
    const scaleX = els.spectrumCanvas.width / rect.width;
    const x = (e.clientX - rect.left) * scaleX;
    if (x < geo.pad.left || x > geo.pad.left + geo.plotW) {
      els.spectrumTooltip.classList.add("hidden");
      return;
    }
    const ratio = (x - geo.pad.left) / geo.plotW;
    const freq = Math.pow(
      10,
      Math.log10(geo.minFreq) + ratio * (Math.log10(geo.maxFreq) - Math.log10(geo.minFreq))
    );
    let bestIdx = 0;
    let bestDiff = Infinity;
    geo.freqs.forEach((f, idx) => {
      const d = Math.abs(f - freq);
      if (d < bestDiff) {
        bestDiff = d;
        bestIdx = idx;
      }
    });
    const fHz = geo.freqs[bestIdx];
    const bDb = geo.before[bestIdx];
    const aDb = geo.after[bestIdx];
    const diff = aDb - bDb;
    const fLabel = fHz >= 1000 ? `${(fHz / 1000).toFixed(2)} kHz` : `${Math.round(fHz)} Hz`;

    els.spectrumTooltip.innerHTML = `
      <strong>${fLabel}</strong><br/>
      Gốc: ${bDb.toFixed(1)} dB | Remaster: ${aDb.toFixed(1)} dB<br/>
      Chênh lệch: ${diff >= 0 ? "+" : ""}${diff.toFixed(1)} dB
    `;
    els.spectrumTooltip.style.left = `${Math.min(rect.width - 190, Math.max(8, e.clientX - rect.left + 12))}px`;
    els.spectrumTooltip.style.top = `${Math.max(8, e.clientY - rect.top - 52)}px`;
    els.spectrumTooltip.classList.remove("hidden");
  });

  els.spectrumCanvas.addEventListener("mouseleave", () => {
    els.spectrumTooltip.classList.add("hidden");
  });

  window.addEventListener("keydown", (e) => {
    if (!state.currentJob) return;
    if (["INPUT", "TEXTAREA", "SELECT"].includes(document.activeElement?.tagName)) return;
    if (e.code === "Space") {
      e.preventDefault();
      togglePlayPause();
    } else if (e.key === "a" || e.key === "A") {
      setChannel("A");
    } else if (e.key === "b" || e.key === "B") {
      setChannel("B");
    } else if (e.code === "Tab") {
      e.preventDefault();
      setChannel(state.activeChannel === "A" ? "B" : "A");
    }
  });

  loadHealth();
  loadPresets();
  initSocialProofStats();
})();
