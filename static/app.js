(() => {
  const state = {
    videos: [], // [{ name, path, size_mb }]
    audios: [], // [{ name, path, size_mb }]
    voiceover: null, // { name, path, size_mb } | null
    extraTexts: [], // [{ id, text, start_sec, end_sec, y_pct, font_size, letter_spacing }]
    previewVideoIndex: 0,
    activeJobId: null,
    pollTimer: null,
    previewTimer: null,
    previewObjectUrl: null,
    fxTimers: [],
    fxRafId: null,
  };

  const $ = (id) => document.getElementById(id);

  let toastTimer = null;
  function showToast(msg, duration = 3000) {
    const el = $("toast");
    el.textContent = msg.toUpperCase();
    el.classList.remove("hidden");
    clearTimeout(toastTimer);
    toastTimer = setTimeout(() => el.classList.add("hidden"), duration);
  }

  function setOled(title, sub, mode = "idle") {
    const t = $("oledTitle");
    t.textContent = title.toUpperCase();
    t.classList.remove("active", "error");
    if (mode === "active") t.classList.add("active");
    if (mode === "error") t.classList.add("error");
    if (sub !== undefined) $("oledSub").textContent = sub.toUpperCase();
  }

  async function initDefaults() {
    try {
      const res = await fetch("/api/defaults");
      const data = await res.json();
      $("outputDirInput").value = data.output_dir;
    } catch {
      $("outputDirInput").value = "./output_reels";
    }
    requestPreview();
  }

  function getOverlayPayload() {
    return {
      top_text: $("topText").value,
      top_font_size: parseInt($("topFontSize").value, 10),
      top_letter_spacing: parseInt($("topSpacing").value, 10),
      top_margin_pct: parseFloat($("topMargin").value),
      bottom_text: $("bottomText").value,
      bottom_font_size: parseInt($("bottomFontSize").value, 10),
      bottom_letter_spacing: parseInt($("bottomSpacing").value, 10),
      bottom_margin_pct: parseFloat($("bottomMargin").value),
      append_session_title: $("appendSessionTitle").checked,
      session_title_font_size: Math.max(18, Math.round(parseInt($("bottomFontSize").value, 10) * 0.75)),
      vignette_strength: parseInt($("vignetteStrength").value, 10) / 100.0,
      uppercase: $("uppercaseText").checked,
    };
  }

  function schedulePreview(delay = 220) {
    clearTimeout(state.previewTimer);
    state.previewTimer = setTimeout(requestPreview, delay);
  }

  function getTextTiming() {
    const num = (id) => Math.max(0, parseFloat($(id).value) || 0);
    return {
      top_start: num("topTextStartSec"),
      top_end: num("topTextEndSec"),
      bot_start: num("bottomTextStartSec"),
      bot_end: num("bottomTextEndSec"),
    };
  }

  function getExtraTextsPayload() {
    return state.extraTexts.map((item) => ({
      text: item.text || "",
      start_sec: Math.max(0, Number(item.start_sec) || 0),
      end_sec: Math.max(0, Number(item.end_sec) || 0),
      y_pct: Math.max(8, Math.min(90, Number(item.y_pct) || 50)),
      font_size: Math.max(16, Math.min(96, parseInt(item.font_size, 10) || 40)),
      letter_spacing: Math.max(0, Math.min(32, parseInt(item.letter_spacing, 10) || 8)),
    }));
  }

  function renderExtraTextsUI() {
    const wrap = $("extraTextsWrap");
    const list = $("extraTextsList");
    if (!state.extraTexts.length) {
      wrap.classList.add("hidden");
      list.innerHTML = "";
      return;
    }
    wrap.classList.remove("hidden");
    list.innerHTML = "";

    state.extraTexts.forEach((item, idx) => {
      const row = document.createElement("div");
      row.className = "extra-text-row";
      row.innerHTML = `
        <div class="extra-text-top">
          <input class="extra-text-input" type="text" placeholder="Extra text #${idx + 1} (e.g. OUT NOW ON YOUTUBE)" value="${(item.text || "").replace(/"/g, "&quot;")}" />
          <button class="chip-remove" title="Remove text">&times;</button>
        </div>
        <div class="extra-text-meta">
          <label class="vtrim-grp ${item.start_sec > 0 ? "lit" : ""}" title="Appear at second (0 = start)">
            <span class="vtrim-lbl">IN</span>
            <input class="vtrim-in" data-field="start_sec" type="number" min="0" max="30" step="0.5" value="${item.start_sec}" />
            <span class="vtrim-unit">s</span>
          </label>
          <label class="vtrim-grp ${item.end_sec > 0 ? "lit" : ""}" title="Hide at second (0 = end of clip)">
            <span class="vtrim-lbl">OUT</span>
            <input class="vtrim-in" data-field="end_sec" type="number" min="0" max="30" step="0.5" value="${item.end_sec}" />
            <span class="vtrim-unit">s</span>
          </label>
          <label class="vtrim-grp" title="Vertical position from top (10% = top, 50% = center, 80% = low)">
            <span class="vtrim-lbl">POS</span>
            <input class="vtrim-in" data-field="y_pct" type="number" min="10" max="88" step="2" value="${item.y_pct}" />
            <span class="vtrim-unit">%</span>
          </label>
          <label class="vtrim-grp" title="Font size in pixels">
            <span class="vtrim-lbl">SZ</span>
            <input class="vtrim-in" data-field="font_size" type="number" min="18" max="84" step="2" value="${item.font_size}" />
            <span class="vtrim-unit">px</span>
          </label>
        </div>
      `;

      const txtInp = row.querySelector(".extra-text-input");
      txtInp.addEventListener("input", () => {
        item.text = txtInp.value;
        schedulePreview(260);
      });

      row.querySelectorAll(".vtrim-in").forEach((inp) => {
        const field = inp.dataset.field;
        const syncField = () => {
          const val = Math.max(0, parseFloat(inp.value) || 0);
          item[field] = val;
          if (field === "start_sec" || field === "end_sec") {
            inp.closest(".vtrim-grp").classList.toggle("lit", val > 0);
          } else {
            schedulePreview(240);
          }
        };
        inp.addEventListener("input", syncField);
        inp.addEventListener("change", () => {
          syncField();
          inp.value = item[field];
        });
      });

      row.querySelector(".chip-remove").addEventListener("click", () => {
        state.extraTexts.splice(idx, 1);
        renderExtraTextsUI();
        schedulePreview(60);
      });

      list.appendChild(row);
    });
  }

  function addExtraTextCue() {
    const idx = state.extraTexts.length;
    const defaultStart = idx === 0 ? 3 : Math.min(25, 3 + idx * 4);
    const defaultEnd = Math.min(30, defaultStart + 4);
    const defaultY = [50, 36, 64, 44, 58][idx % 5];
    state.extraTexts.push({
      id: Date.now() + Math.random(),
      text: "",
      start_sec: defaultStart,
      end_sec: defaultEnd,
      y_pct: defaultY,
      font_size: 40,
      letter_spacing: 8,
    });
    renderExtraTextsUI();
    const inputs = $("extraTextsList").querySelectorAll(".extra-text-input");
    if (inputs.length) inputs[inputs.length - 1].focus();
  }

  function clearFxPreviewLayers() {
    state.fxTimers.forEach((t) => clearTimeout(t));
    state.fxTimers = [];
    if (state.fxRafId) {
      cancelAnimationFrame(state.fxRafId);
      state.fxRafId = null;
    }
    const topEl = $("previewTopLayer");
    const botEl = $("previewBotLayer");
    const extraWrap = $("previewExtraLayers");
    const tcEl = $("previewTimecode");
    topEl.className = "preview-layer hidden";
    botEl.className = "preview-layer hidden";
    topEl.style.opacity = "";
    botEl.style.opacity = "";
    topEl.removeAttribute("src");
    botEl.removeAttribute("src");
    if (extraWrap) extraWrap.innerHTML = "";
    if (tcEl) tcEl.classList.add("hidden");
  }

  async function requestPreview() {
    const loader = $("previewLoader");
    loader.classList.remove("hidden");
    clearFxPreviewLayers();
    const sampleVideo = state.videos.length
      ? state.videos[state.previewVideoIndex % state.videos.length]
      : null;
    const sampleAudio = state.audios.length ? state.audios[0].name : "Sunset_Afro_House_Session_01.mp3";

    try {
      const res = await fetch("/api/preview", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          overlay: getOverlayPayload(),
          video_path: sampleVideo ? sampleVideo.path : null,
          session_title: sampleAudio,
          show_safe_zones: $("showSafeZones").checked,
          extra_texts: getExtraTextsPayload(),
        }),
      });
      if (!res.ok) throw new Error("Preview failed");
      const blob = await res.blob();
      if (state.previewObjectUrl) URL.revokeObjectURL(state.previewObjectUrl);
      state.previewObjectUrl = URL.createObjectURL(blob);
      $("previewImage").src = state.previewObjectUrl;
      $("previewCaption").textContent = sampleVideo
        ? `MONITOR: ${sampleVideo.name.toUpperCase()}`
        : "STUDIO STANDBY · LOAD VIDEO CLIPS";
    } catch (err) {
      console.error(err);
    } finally {
      loader.classList.add("hidden");
    }
  }

  async function playTextFxPreview() {
    const anim = $("textAnimation").value;
    const timing = getTextTiming();
    const activeExtras = getExtraTextsPayload().filter((e) => (e.text || "").trim());
    const hasTiming =
      activeExtras.length > 0 ||
      timing.top_start > 0 ||
      timing.top_end > 0 ||
      timing.bot_start > 0 ||
      timing.bot_end > 0;

    if (anim === "none" && !hasTiming) {
      await requestPreview();
      showToast("Static text mode (set FX, IN/OUT seconds, or add extra texts).");
      return;
    }

    clearFxPreviewLayers();
    const loader = $("previewLoader");
    loader.classList.remove("hidden");
    const sampleVideo = state.videos.length
      ? state.videos[state.previewVideoIndex % state.videos.length]
      : null;
    const sampleAudio = state.audios.length ? state.audios[0].name : "Sunset_Afro_House_Session_01.mp3";

    try {
      const res = await fetch("/api/preview-layers", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          overlay: getOverlayPayload(),
          video_path: sampleVideo ? sampleVideo.path : null,
          session_title: sampleAudio,
          show_safe_zones: $("showSafeZones").checked,
          extra_texts: activeExtras,
        }),
      });
      if (!res.ok) throw new Error("Animation preview failed");
      const layers = await res.json();

      const bgEl = $("previewImage");
      const topEl = $("previewTopLayer");
      const botEl = $("previewBotLayer");
      const extraWrap = $("previewExtraLayers");
      const tcEl = $("previewTimecode");
      const clipDur = parseFloat($("clipDuration").value) || 20.0;

      bgEl.src = layers.bg;
      topEl.src = layers.top;
      botEl.src = layers.bot;
      topEl.className = "preview-layer";
      botEl.className = "preview-layer";
      topEl.style.opacity = "0";
      botEl.style.opacity = "0";
      if (extraWrap) extraWrap.innerHTML = "";

      const animClassFor = (isTop) => {
        if (anim === "none") return "anim-quick-in";
        if (anim === "fade") return "anim-fade";
        if (anim === "fade_up") return "anim-fade-up";
        if (anim === "slide_split") return isTop ? "anim-slide-top" : "anim-slide-bot";
        if (anim === "drop_pop") return "anim-drop-pop";
        return "anim-float";
      };

      const scheduleLayer = (el, isTop, startSec, endSec) => {
        const effStart = startSec > 0 ? startSec : anim === "slide_split" && !isTop ? 0.14 : 0.0;
        const effEnd = endSec > 0 ? Math.min(clipDur, Math.max(effStart + 0.5, endSec)) : 0;

        const showFn = () => {
          el.style.opacity = "";
          el.className = "preview-layer";
          void el.offsetWidth;
          el.classList.add(animClassFor(isTop));
        };

        if (effStart <= 0.01) {
          showFn();
        } else {
          state.fxTimers.push(setTimeout(showFn, effStart * 1000));
        }

        if (effEnd > 0) {
          const hideAt = Math.max(effStart + 0.35, effEnd - 0.35);
          state.fxTimers.push(
            setTimeout(() => {
              el.className = "preview-layer anim-fade-out";
            }, hideAt * 1000)
          );
        }
      };

      scheduleLayer(topEl, true, timing.top_start, timing.top_end);
      scheduleLayer(botEl, false, timing.bot_start, timing.bot_end);

      const allTimes = [timing.top_start, timing.top_end, timing.bot_start, timing.bot_end];
      (layers.extras || []).forEach((ex) => {
        const imgEl = document.createElement("img");
        imgEl.className = "preview-layer";
        imgEl.style.opacity = "0";
        imgEl.src = ex.img;
        imgEl.alt = "";
        extraWrap.appendChild(imgEl);
        scheduleLayer(imgEl, false, ex.start_sec, ex.end_sec);
        allTimes.push(ex.start_sec, ex.end_sec);
      });

      // Show live timecode counter when custom time moments or extra texts are used
      if (hasTiming && tcEl) {
        const maxWatch = Math.min(clipDur, Math.max(...allTimes, 2.0) + 2.0);
        const startedAt = performance.now();
        tcEl.classList.remove("hidden");
        const tick = (now) => {
          const elapsed = (now - startedAt) / 1000.0;
          tcEl.textContent = `${Math.min(elapsed, clipDur).toFixed(1)}s / ${clipDur.toFixed(0)}s`;
          if (elapsed < maxWatch) {
            state.fxRafId = requestAnimationFrame(tick);
          } else {
            state.fxRafId = null;
          }
        };
        state.fxRafId = requestAnimationFrame(tick);
      }
    } catch (err) {
      console.error(err);
      showToast("Could not play text FX preview.");
    } finally {
      loader.classList.add("hidden");
    }
  }

  function updateVoiceoverUI() {
    const nameEl = $("voFileName");
    const badgeEl = $("voStatusBadge");
    const clearBtn = $("btnClearVo");
    const ctrls = $("voControlsRow");
    if (state.voiceover) {
      nameEl.textContent = `${state.voiceover.name} (${state.voiceover.size_mb} MB)`;
      nameEl.title = state.voiceover.path;
      nameEl.classList.remove("empty");
      badgeEl.textContent = "ACTIVE";
      clearBtn.classList.remove("hidden");
      ctrls.classList.remove("disabled");
    } else {
      nameEl.textContent = "NO VOICE-OVER · DROP WAV OR BROWSE";
      nameEl.title = "";
      nameEl.classList.add("empty");
      badgeEl.textContent = "OFF";
      clearBtn.classList.add("hidden");
      ctrls.classList.add("disabled");
    }
  }

  async function browseVoiceoverFile() {
    try {
      const res = await fetch("/api/browse-file", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          title: "Select Voice-Over WAV / Audio",
          initial_dir: state.voiceover ? state.voiceover.path : null,
        }),
      });
      const data = await res.json();
      if (!data.supported) {
        $("voFilePicker").click();
        return;
      }
      if (data.file) {
        state.voiceover = data.file;
        updateVoiceoverUI();
        showToast(`Voice-over loaded: ${data.file.name}`);
      }
    } catch {
      $("voFilePicker").click();
    }
  }

  async function uploadVoiceoverFile(fileList) {
    if (!fileList || !fileList.length) return;
    const formData = new FormData();
    formData.append("files", fileList[0]);
    showToast(`Loading voice-over ${fileList[0].name}...`, 1800);
    try {
      const res = await fetch("/api/upload/voiceover", {
        method: "POST",
        body: formData,
      });
      const data = await res.json();
      if (!res.ok) throw new Error(data.detail || "Voice-over upload failed");
      if (!data.saved || !data.saved.length) {
        throw new Error("Unsupported file format. Use WAV, MP3, M4A, FLAC, or AIFF.");
      }
      state.voiceover = data.saved[0];
      updateVoiceoverUI();
      showToast(`Voice-over loaded: ${state.voiceover.name}`);
    } catch (err) {
      showToast(err.message);
    }
  }

  function updateMediaUI() {
    const vCount = state.videos.length;
    const aCount = state.audios.length;
    const clipsPer = Math.max(1, parseInt($("clipsPerAudio").value, 10) || 3);
    const dur = parseInt($("clipDuration").value, 10) || 20;
    const totalReels = aCount * clipsPer;

    $("videoCountBadge").textContent = `${vCount} CLIP${vCount === 1 ? "" : "S"}`;
    $("audioCountBadge").textContent = `${aCount} TRACK${aCount === 1 ? "" : "S"}`;
    $("oledVidCount").textContent = `${vCount} CLIP${vCount === 1 ? "" : "S"}`;
    $("oledAudCount").textContent = `${aCount} TRACK${aCount === 1 ? "" : "S"}`;
    $("oledOutCount").textContent = `${totalReels} REEL${totalReels === 1 ? "" : "S"}`;

    // Video LCD list
    const vList = $("videoFileList");
    if (!vCount) {
      vList.innerHTML = `<div class="lcd-empty">DROP VIDEO CLIPS HERE OR CLICK BROWSE / + FILES</div>`;
    } else {
      vList.innerHTML = "";
      state.videos.forEach((v, idx) => {
        if (typeof v.trim_start !== "number") v.trim_start = 0;
        if (typeof v.trim_end !== "number") v.trim_end = 0;
        const row = document.createElement("div");
        row.className = "file-row";
        row.innerHTML = `
          ${idx > 0 ? `<button class="chip-action" data-move="up" title="Move clip earlier in merge order">&uarr;</button>` : ""}
          <span class="chip-name" title="${v.path}">${v.name}</span>
          <label class="vtrim-grp ${v.trim_start > 0 ? "lit" : ""}" title="Trim start (seconds)">
            <span class="vtrim-lbl">IN</span>
            <input class="vtrim-in" data-field="trim_start" type="number" min="0" step="0.5" value="${v.trim_start}" />
            <span class="vtrim-unit">s</span>
          </label>
          <label class="vtrim-grp ${v.trim_end > 0 ? "lit" : ""}" title="Trim end (seconds)">
            <span class="vtrim-lbl">OUT</span>
            <input class="vtrim-in" data-field="trim_end" type="number" min="0" step="0.5" value="${v.trim_end}" />
            <span class="vtrim-unit">s</span>
          </label>
          <button class="chip-remove" title="Remove">&times;</button>
        `;
        const upBtn = row.querySelector('[data-move="up"]');
        if (upBtn) {
          upBtn.addEventListener("click", () => {
            const tmp = state.videos[idx - 1];
            state.videos[idx - 1] = state.videos[idx];
            state.videos[idx] = tmp;
            updateMediaUI();
            schedulePreview(50);
          });
        }
        row.querySelectorAll(".vtrim-in").forEach((inp) => {
          inp.addEventListener("change", () => {
            const val = Math.max(0, parseFloat(inp.value) || 0);
            v[inp.dataset.field] = val;
            inp.value = val;
            inp.closest(".vtrim-grp").classList.toggle("lit", val > 0);
          });
        });
        row.querySelector(".chip-remove").addEventListener("click", () => {
          state.videos.splice(idx, 1);
          updateMediaUI();
          schedulePreview(50);
        });
        vList.appendChild(row);
      });
    }

    // Audio LCD list
    const aList = $("audioFileList");
    if (!aCount) {
      aList.innerHTML = `<div class="lcd-empty">DROP AUDIO MIXES HERE · CLICK [DROPS] TO INSPECT ENERGY</div>`;
    } else {
      aList.innerHTML = "";
      state.audios.forEach((a, idx) => {
        const row = document.createElement("div");
        row.className = "file-row";
        row.innerHTML = `
          <span class="chip-name" title="${a.path}">${a.name}</span>
          <button class="chip-action" title="Inspect detected beat drops">DROPS</button>
          <button class="chip-remove" title="Remove">&times;</button>
        `;
        row.querySelector(".chip-action").addEventListener("click", () => inspectAudioDrops(a));
        row.querySelector(".chip-remove").addEventListener("click", () => {
          state.audios.splice(idx, 1);
          updateMediaUI();
          schedulePreview(50);
        });
        aList.appendChild(row);
      });
    }

    const ready = vCount > 0 && aCount > 0 && !state.activeJobId;
    $("btnStartRender").disabled = !ready;

    const isMerge = $("mergeVideos").checked && vCount >= 2;
    if (!state.activeJobId) {
      if (vCount === 0 || aCount === 0) {
        $("batchSummaryShort").textContent = "WAITING FOR MEDIA";
        setOled("READY // 9:16 VERTICAL REELS ENGINE", "LOAD BACKGROUND CLIPS & AUDIO MIXES TO BEGIN BATCH GENERATION");
      } else if (isMerge) {
        $("batchSummaryShort").textContent = `${totalReels} REELS · MERGE ${vCount} CLIPS (${dur}–30S)`;
        setOled(
          `ARMED // ${totalReels} MERGED REELS (${vCount} CLIPS STITCHED)`,
          `${aCount} AUDIO × ${clipsPer} DROPS · AUTO ${dur}S–30S · H.264 CRF18 + AAC 320K`
        );
      } else {
        $("batchSummaryShort").textContent = `${totalReels} REELS · ${dur}S EACH`;
        setOled(
          `ARMED // ${totalReels} VERTICAL REELS QUEUED`,
          `${aCount} AUDIO × ${clipsPer} DROPS (${dur}S) · ${vCount} VIDEO CLIPS · H.264 CRF18 + AAC 320K`
        );
      }
    }
  }

  async function browseFolder(title, targetInputId, scanKind = null) {
    try {
      const res = await fetch("/api/browse-folder", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          title,
          initial_dir: $(targetInputId).value || null,
        }),
      });
      const data = await res.json();
      if (!data.supported) {
        showToast("Paste folder path or drop files onto the LCD.");
        return;
      }
      if (data.path) {
        $(targetInputId).value = data.path;
        if (scanKind) await scanFolder(data.path, scanKind);
      }
    } catch {
      showToast("Could not open folder picker.");
    }
  }

  async function scanFolder(folderPath, kind) {
    if (!folderPath || !folderPath.trim()) {
      showToast("Enter or browse a folder path first.");
      return;
    }
    try {
      const res = await fetch("/api/scan-folder", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ folder_path: folderPath.trim(), kind }),
      });
      const data = await res.json();
      if (!res.ok) throw new Error(data.detail || "Failed to scan folder");
      if (kind === "video") {
        state.videos = data.files;
        state.previewVideoIndex = 0;
      } else {
        state.audios = data.files;
      }
      updateMediaUI();
      schedulePreview(50);
      showToast(`Loaded ${data.files.length} ${kind} file(s).`);
    } catch (err) {
      showToast(err.message);
    }
  }

  async function uploadFiles(fileList, kind) {
    if (!fileList || !fileList.length) return;
    const formData = new FormData();
    for (const file of fileList) {
      formData.append("files", file);
    }
    showToast(`Uploading ${fileList.length} ${kind} file(s)...`, 1800);
    try {
      const res = await fetch(`/api/upload/${kind}`, {
        method: "POST",
        body: formData,
      });
      const data = await res.json();
      if (!res.ok) throw new Error(data.detail || "Upload failed");
      const list = kind === "video" ? state.videos : state.audios;
      const existing = new Set(list.map((f) => f.path));
      for (const f of data.saved) {
        if (!existing.has(f.path)) list.push(f);
      }
      updateMediaUI();
      schedulePreview(50);
      showToast(`Added ${data.saved.length} ${kind} file(s).`);
    } catch (err) {
      showToast(err.message);
    }
  }

  function setupDropzone(dropzoneId, pickerId, uploadBtnId, kind) {
    const dz = $(dropzoneId);
    const picker = $(pickerId);

    $(uploadBtnId).addEventListener("click", () => picker.click());
    picker.addEventListener("change", () => {
      uploadFiles(picker.files, kind);
      picker.value = "";
    });

    ["dragenter", "dragover"].forEach((ev) => {
      dz.addEventListener(ev, (e) => {
        e.preventDefault();
        dz.classList.add("drag-over");
      });
    });

    ["dragleave", "drop"].forEach((ev) => {
      dz.addEventListener(ev, (e) => {
        e.preventDefault();
        dz.classList.remove("drag-over");
      });
    });

    dz.addEventListener("drop", (e) => {
      const files = e.dataTransfer?.files;
      if (files && files.length) uploadFiles(files, kind);
    });
  }

  async function inspectAudioDrops(audioFile) {
    $("analyzedTrackName").textContent = `ANALYZING ${audioFile.name.toUpperCase()}...`;
    $("waveformContainer").innerHTML = `<div class="scope-idle">DECODING PCM &amp; COMPUTING RMS ENERGY...</div>`;
    $("detectedSlicesList").innerHTML = "";

    try {
      const res = await fetch("/api/analyze-audio", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          audio_path: audioFile.path,
          clips_per_audio: parseInt($("clipsPerAudio").value, 10) || 3,
          clip_duration: parseFloat($("clipDuration").value) || 20.0,
        }),
      });
      const data = await res.json();
      if (!res.ok) throw new Error(data.detail || "Analysis failed");

      $("analyzedTrackName").textContent = `${data.file_name.toUpperCase()} (${data.duration_label})`;
      renderWaveformSVG(data.envelope, data.slices, data.duration_sec);

      $("detectedSlicesList").innerHTML = data.slices
        .map(
          (s) =>
            `<span class="slice-pill">R${String(s.index).padStart(2, "0")}: ${s.start_label}&ndash;${s.end_label} (DROP ${s.drop_label})</span>`
        )
        .join("");
    } catch (err) {
      $("analyzedTrackName").textContent = `ERROR: ${err.message}`;
    }
  }

  function renderWaveformSVG(envelope, slices, durationSec) {
    const w = 600;
    const h = 54;
    const barW = w / Math.max(1, envelope.length);
    const dur = Math.max(1, durationSec);

    const highlights = slices
      .map((s) => {
        const x = (s.start_sec / dur) * w;
        const sw = Math.max(4, ((s.end_sec - s.start_sec) / dur) * w);
        return `<rect x="${x.toFixed(1)}" y="0" width="${sw.toFixed(1)}" height="${h}" fill="rgba(77, 255, 110, 0.20)" stroke="#4dff6e" stroke-width="1" />`;
      })
      .join("");

    const bars = envelope
      .map((v, i) => {
        const bh = Math.max(2, v * (h - 4));
        const x = i * barW;
        const y = h - bh;
        return `<rect x="${x.toFixed(1)}" y="${y.toFixed(1)}" width="${Math.max(1.5, barW - 1.2).toFixed(1)}" height="${bh.toFixed(1)}" rx="1" fill="#4fd4ff" opacity="0.9" />`;
      })
      .join("");

    $("waveformContainer").innerHTML = `<svg viewBox="0 0 ${w} ${h}" width="100%" height="100%" preserveAspectRatio="none">${highlights}${bars}</svg>`;
  }

  async function startBatchRender() {
    if (!state.videos.length || !state.audios.length) return;

    const videoTrims = {};
    state.videos.forEach((v) => {
      const s = Number(v.trim_start || 0);
      const e = Number(v.trim_end || 0);
      if (s > 0 || e > 0) {
        videoTrims[v.path] = { start: s, end: e };
      }
    });

    const textTiming = getTextTiming();
    const payload = {
      audio_paths: state.audios.map((a) => a.path),
      video_paths: state.videos.map((v) => v.path),
      video_trims: videoTrims,
      merge_videos: $("mergeVideos").checked,
      clips_per_audio: parseInt($("clipsPerAudio").value, 10) || 3,
      clip_duration: parseFloat($("clipDuration").value) || 20.0,
      loop_mode: $("loopMode").value,
      enable_zoom: $("enableZoom").checked,
      fade_in_sec: parseFloat($("fadeInSec").value),
      fade_out_sec: parseFloat($("fadeOutSec").value),
      parallel_workers: parseInt($("parallelWorkers").value, 10) || 2,
      output_dir: $("outputDirInput").value.trim() || null,
      overlay: getOverlayPayload(),
      text_animation: $("textAnimation").value,
      top_text_start_sec: textTiming.top_start,
      top_text_end_sec: textTiming.top_end,
      bottom_text_start_sec: textTiming.bot_start,
      bottom_text_end_sec: textTiming.bot_end,
      extra_texts: getExtraTextsPayload().filter((e) => (e.text || "").trim()),
      voiceover_path: state.voiceover ? state.voiceover.path : null,
      vo_delay_sec: parseFloat($("voDelaySec").value) || 0.0,
      vo_volume_db: parseFloat($("voVolumeDb").value) || 0.0,
      vo_duck_db: parseFloat($("voDuckDb").value) || 0.0,
    };

    try {
      $("btnStartRender").disabled = true;
      $("btnCancelRender").classList.remove("hidden");
      $("jobProgressBar").style.width = "0%";
      $("jobPercent").textContent = "0%";
      $("jobPercent").classList.add("lit");
      setOled("RENDERING // INITIALIZING BATCH...", "ANALYZING RMS BEAT DROPS & PREPARING FFMPEG PIPELINE", "active");

      const res = await fetch("/api/render", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(payload),
      });
      const data = await res.json();
      if (!res.ok) throw new Error(data.detail || "Failed to start render");

      state.activeJobId = data.job_id;
      pollJobStatus();
    } catch (err) {
      showToast(err.message);
      setOled("ERROR // RENDER FAILED", err.message, "error");
      resetRenderButtons();
    }
  }

  function resetRenderButtons() {
    state.activeJobId = null;
    clearTimeout(state.pollTimer);
    $("btnCancelRender").classList.add("hidden");
    updateMediaUI();
  }

  async function pollJobStatus() {
    if (!state.activeJobId) return;
    try {
      const res = await fetch(`/api/jobs/${state.activeJobId}`);
      const job = await res.json();

      $("jobPercent").textContent = `${job.overall_progress}%`;
      $("jobProgressBar").style.width = `${job.overall_progress}%`;
      $("batchSummaryShort").textContent = `${job.completed_clips}/${job.total_clips} DONE`;

      const mode = job.status === "error" ? "error" : job.status === "rendering" || job.status === "done" ? "active" : "idle";
      setOled(
        `${job.status.toUpperCase()} // ${job.completed_clips}/${job.total_clips} REELS (${job.elapsed_sec}S)`,
        job.message,
        mode
      );

      if (job.tasks.length) {
        $("taskList").innerHTML = job.tasks
          .map(
            (t) => `
            <div class="task-item">
              <div class="task-top">
                <span class="task-name" title="${t.output_path}">${t.output_name}</span>
                <span class="status-dot status-${t.status}">${
                  t.status === "rendering" ? `${t.progress}%` : t.status
                }</span>
              </div>
              <div class="task-meta">
                ${t.start_label}&ndash;${t.end_label} &middot; VID: ${t.video_name}${
                  t.error ? ` &middot; <span style="color:#ff6b6b">${t.error}</span>` : ""
                }
              </div>
            </div>`
          )
          .join("");
      }

      if (["done", "error", "cancelled"].includes(job.status)) {
        showToast(job.message, 4500);
        state.activeJobId = null;
        clearTimeout(state.pollTimer);
        $("btnCancelRender").classList.add("hidden");
        $("btnStartRender").disabled = !(state.videos.length && state.audios.length);
        return;
      }

      state.pollTimer = setTimeout(pollJobStatus, 600);
    } catch {
      state.pollTimer = setTimeout(pollJobStatus, 1200);
    }
  }

  async function cancelBatchRender() {
    if (!state.activeJobId) return;
    try {
      await fetch(`/api/jobs/${state.activeJobId}/cancel`, { method: "POST" });
      showToast("Cancelling render...");
    } catch {
      /* ignore */
    }
  }

  function bindRange(inputId, labelId, suffix, triggersPreview = false) {
    const el = $(inputId);
    const lbl = $(labelId);
    const sync = () => {
      lbl.textContent = `${el.value}${suffix}`;
      if (triggersPreview) schedulePreview();
      else updateMediaUI();
    };
    el.addEventListener("input", sync);
    sync();
  }

  // Backlit hardware toggle button helper
  function bindHwToggle(btnId, checkboxId, activeClass, triggersPreview = false) {
    const btn = $(btnId);
    const cb = $(checkboxId);
    btn.addEventListener("click", () => {
      cb.checked = !cb.checked;
      btn.classList.toggle(activeClass, cb.checked);
      if (triggersPreview) schedulePreview(60);
    });
  }

  // Wire buttons
  $("btnBrowseVideo").addEventListener("click", () =>
    browseFolder("Select Background Videos Folder", "videoFolderInput", "video")
  );
  $("btnLoadVideo").addEventListener("click", () =>
    scanFolder($("videoFolderInput").value, "video")
  );
  $("btnBrowseAudio").addEventListener("click", () =>
    browseFolder("Select Audio Mixes Folder", "audioFolderInput", "audio")
  );
  $("btnLoadAudio").addEventListener("click", () =>
    scanFolder($("audioFolderInput").value, "audio")
  );
  $("btnBrowseOutput").addEventListener("click", () =>
    browseFolder("Select Output Folder", "outputDirInput")
  );
  $("btnOpenOutput").addEventListener("click", async () => {
    const res = await fetch("/api/open-output", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ folder_path: $("outputDirInput").value.trim() || null }),
    });
    const data = await res.json();
    if (!data.opened) showToast(`Output folder: ${data.path}`);
  });

  $("btnCycleVideo").addEventListener("click", () => {
    if (!state.videos.length) {
      showToast("Load background video clips first.");
      return;
    }
    state.previewVideoIndex = (state.previewVideoIndex + 1) % state.videos.length;
    requestPreview();
  });

  $("btnStartRender").addEventListener("click", startBatchRender);
  $("btnCancelRender").addEventListener("click", cancelBatchRender);

  $("clipsPerAudio").addEventListener("input", updateMediaUI);
  bindRange("clipDuration", "clipDurationVal", "s", false);
  bindRange("fadeInSec", "fadeInVal", "s", false);
  bindRange("fadeOutSec", "fadeOutVal", "s", false);

  bindRange("topFontSize", "topFontSizeVal", "px", true);
  bindRange("topSpacing", "topSpacingVal", "px", true);
  bindRange("topMargin", "topMarginVal", "%", true);
  bindRange("bottomFontSize", "bottomFontSizeVal", "px", true);
  bindRange("bottomSpacing", "bottomSpacingVal", "px", true);
  bindRange("bottomMargin", "bottomMarginVal", "%", true);
  bindRange("vignetteStrength", "vignetteVal", "%", true);
  bindRange("voDelaySec", "voDelayVal", "s", false);
  bindRange("voVolumeDb", "voVolVal", "dB", false);
  bindRange("voDuckDb", "voDuckVal", "dB", false);

  $("btnAddExtraText").addEventListener("click", addExtraTextCue);
  $("btnPlayFx").addEventListener("click", playTextFxPreview);
  $("textAnimation").addEventListener("change", () => {
    if ($("textAnimation").value === "none") requestPreview();
    else playTextFxPreview();
  });

  $("btnBrowseVo").addEventListener("click", browseVoiceoverFile);
  $("btnUploadVo").addEventListener("click", () => $("voFilePicker").click());
  $("voFilePicker").addEventListener("change", () => {
    uploadVoiceoverFile($("voFilePicker").files);
    $("voFilePicker").value = "";
  });
  $("btnClearVo").addEventListener("click", () => {
    state.voiceover = null;
    updateVoiceoverUI();
    showToast("Voice-over removed.");
  });

  const voDz = $("voDropzone");
  ["dragenter", "dragover"].forEach((ev) => {
    voDz.addEventListener(ev, (e) => {
      e.preventDefault();
      voDz.classList.add("drag-over");
    });
  });
  ["dragleave", "drop"].forEach((ev) => {
    voDz.addEventListener(ev, (e) => {
      e.preventDefault();
      voDz.classList.remove("drag-over");
    });
  });
  voDz.addEventListener("drop", (e) => {
    const files = e.dataTransfer?.files;
    if (files && files.length) uploadVoiceoverFile(files);
  });

  bindHwToggle("btnZoomToggle", "enableZoom", "on-blue", false);
  bindHwToggle("btnMergeToggle", "mergeVideos", "on-amber", false);
  $("btnMergeToggle").addEventListener("click", () => updateMediaUI());
  bindHwToggle("btnSessionToggle", "appendSessionTitle", "on-amber", true);
  bindHwToggle("btnUpperToggle", "uppercaseText", "on-blue", true);
  bindHwToggle("btnSafeZonesToggle", "showSafeZones", "on-amber", true);

  ["topText", "bottomText"].forEach((id) =>
    $(id).addEventListener("input", () => schedulePreview(260))
  );

  [
    ["topTextStartSec", "topStartGrp"],
    ["topTextEndSec", "topEndGrp"],
    ["bottomTextStartSec", "botStartGrp"],
    ["bottomTextEndSec", "botEndGrp"],
  ].forEach(([inputId, grpId]) => {
    const inp = $(inputId);
    const grp = $(grpId);
    const syncLit = () => {
      const val = Math.max(0, parseFloat(inp.value) || 0);
      grp.classList.toggle("lit", val > 0);
    };
    inp.addEventListener("input", syncLit);
    inp.addEventListener("change", () => {
      const val = Math.max(0, Math.min(30, parseFloat(inp.value) || 0));
      inp.value = val;
      syncLit();
    });
    syncLit();
  });

  setupDropzone("videoDropzone", "videoFilePicker", "btnUploadVideo", "video");
  setupDropzone("audioDropzone", "audioFilePicker", "btnUploadAudio", "audio");

  updateVoiceoverUI();
  updateMediaUI();
  initDefaults();
})();
