(() => {
  "use strict";

  const $ = (sel, root = document) => root.querySelector(sel);
  const SETTINGS_KEY = "whisper.settings.v2";
  const THEME_KEY = "whisper.theme";

  const LANGUAGE_LABELS = {
    auto: "Detectar automaticamente",
    pt: "Português",
    en: "Inglês",
    es: "Espanhol",
    fr: "Francês",
    de: "Alemão",
    it: "Italiano",
    gl: "Galego",
    ca: "Catalão",
  };

  const MODEL_LABELS = {
    tiny: "tiny — mais rápido",
    base: "base",
    small: "small",
    medium: "medium",
    "large-v2": "large-v2",
    "large-v3": "large-v3 — recomendado",
    turbo: "turbo — rápido",
    "distil-large-v3": "distil-large-v3",
  };

  const STATUS_LABELS = {
    queued: "Em fila",
    processing: "A transcrever",
    done: "Concluído",
    error: "Erro",
    cancelled: "Cancelado",
  };

  const ALLOWED_EXT = new Set([
    "wav", "mp3", "m4a", "flac", "ogg", "aac", "wma", "opus",
    "mp4", "avi", "mov", "mkv", "webm", "flv", "wmv", "mpeg", "mpg", "m4v",
  ]);

  const DEFAULT_SETTINGS = {
    model: null,
    language: "pt",
    prompt: "",
    hotwords: "",
    vad: true,
    timestamps: true,
  };

  const state = {
    health: null,
    media: [],
    pending: [],
    uploading: false,
    settings: { ...DEFAULT_SETTINGS },
    lastKey: "",
  };

  let pollTimer = null;
  let toastTimer = null;
  let refreshing = false;
  let previewSegments = [];

  function el(tag, attrs = {}, children = []) {
    const node = document.createElement(tag);
    for (const [key, value] of Object.entries(attrs)) {
      if (value === null || value === undefined || value === false) continue;
      if (key === "class") node.className = value;
      else if (key === "text") node.textContent = value;
      else if (key === "style") node.setAttribute("style", value);
      else if (key.startsWith("on") && typeof value === "function") {
        node.addEventListener(key.slice(2), value);
      } else if (value === true) node.setAttribute(key, "");
      else node.setAttribute(key, String(value));
    }
    for (const child of [].concat(children)) {
      if (child === null || child === undefined || child === false) continue;
      node.append(child instanceof Node ? child : document.createTextNode(String(child)));
    }
    return node;
  }

  function toast(message) {
    const node = $("#toast");
    node.textContent = message;
    node.hidden = false;
    clearTimeout(toastTimer);
    toastTimer = setTimeout(() => { node.hidden = true; }, 3500);
  }

  function extOf(name) {
    const idx = name.lastIndexOf(".");
    return idx === -1 ? "" : name.slice(idx + 1).toLowerCase();
  }

  function fmtBytes(bytes) {
    if (bytes === null || bytes === undefined) return "";
    if (bytes < 1024) return `${bytes} B`;
    const kb = bytes / 1024;
    if (kb < 1024) return `${kb.toFixed(kb < 10 ? 1 : 0)} KB`;
    const mb = kb / 1024;
    if (mb < 1024) return `${mb.toFixed(mb < 10 ? 1 : 0)} MB`;
    return `${(mb / 1024).toFixed(2)} GB`;
  }

  function fmtClock(seconds) {
    const total = Math.max(0, Math.round(Number(seconds) || 0));
    const h = Math.floor(total / 3600);
    const m = Math.floor((total % 3600) / 60);
    const s = total % 60;
    const pad = (n) => String(n).padStart(2, "0");
    return `${pad(h)}:${pad(m)}:${pad(s)}`;
  }

  function fmtDate(iso) {
    if (!iso) return "";
    const date = new Date(iso);
    if (Number.isNaN(date.getTime())) return String(iso);
    return date.toLocaleString("pt-PT", {
      day: "2-digit", month: "2-digit", hour: "2-digit", minute: "2-digit",
    });
  }

  // -- tema ------------------------------------------------------------

  function applyTheme(theme) {
    document.documentElement.dataset.theme = theme;
    localStorage.setItem(THEME_KEY, theme);
  }

  function toggleTheme() {
    const current = document.documentElement.dataset.theme === "dark" ? "light" : "dark";
    applyTheme(current);
  }

  // -- definições ------------------------------------------------------

  function loadStoredSettings() {
    try {
      const raw = localStorage.getItem(SETTINGS_KEY);
      return raw ? { ...DEFAULT_SETTINGS, ...JSON.parse(raw) } : { ...DEFAULT_SETTINGS };
    } catch {
      return { ...DEFAULT_SETTINGS };
    }
  }

  function fillSelect(select, values, labels, selected) {
    select.replaceChildren();
    for (const value of values) {
      const option = el("option", { value, text: labels[value] || value });
      if (value === selected) option.selected = true;
      select.append(option);
    }
  }

  function applySettingsToForm() {
    const cfg = state.settings;
    const health = state.health || {};
    const savedModel = cfg.model && health.models && health.models.includes(cfg.model)
      ? cfg.model
      : health.default_model;
    fillSelect($("#model"), health.models || [savedModel], MODEL_LABELS, savedModel);
    fillSelect($("#language"), health.languages || ["auto", "pt"], LANGUAGE_LABELS, cfg.language || "pt");
    $("#prompt").value = cfg.prompt || "";
    $("#hotwords").value = cfg.hotwords || "";
    $("#vad").checked = cfg.vad !== false;
    $("#timestamps").checked = cfg.timestamps !== false;
    state.settings = readForm();
  }

  function readForm() {
    return {
      model: $("#model").value || null,
      language: $("#language").value || "auto",
      prompt: $("#prompt").value.trim(),
      hotwords: $("#hotwords").value.trim(),
      vad: $("#vad").checked,
      timestamps: $("#timestamps").checked,
    };
  }

  function onSettingsChanged() {
    state.settings = readForm();
    localStorage.setItem(SETTINGS_KEY, JSON.stringify(state.settings));
  }

  // -- seleção e envio -------------------------------------------------

  function addFiles(fileList) {
    let ignored = 0;
    let added = 0;
    for (const file of Array.from(fileList)) {
      if (!ALLOWED_EXT.has(extOf(file.name))) { ignored += 1; continue; }
      const duplicate = state.pending.some(
        (p) => p.file.name === file.name && p.file.size === file.size && p.file.lastModified === file.lastModified
      );
      if (duplicate) continue;
      state.pending.push({ file, progress: null, error: null });
      added += 1;
    }
    renderPending();
    if (ignored > 0) toast(`${ignored} ficheiro(s) ignorado(s): formato não suportado`);
    else if (added > 0 && !state.uploading) $("#uploadHint").textContent = `${state.pending.length} ficheiro(s) prontos a enviar`;
  }

  function renderPending() {
    const list = $("#pendingList");
    list.replaceChildren();
    list.hidden = state.pending.length === 0;
    for (const item of state.pending) {
      const row = el("li", { class: "pending-item" }, [
        el("span", { class: "pending-name", text: item.file.name }),
        item.error ? el("span", { class: "error-text", text: item.error }) : null,
        item.progress !== null && state.uploading
          ? el("span", { class: "pending-progress" }, [el("span", { style: `width:${Math.round(item.progress * 100)}%` })])
          : null,
        el("span", { class: "pending-size", text: fmtBytes(item.file.size) }),
        state.uploading ? null : el("button", {
          class: "btn ghost tiny", type: "button", "aria-label": `Remover ${item.file.name}`,
          onclick: () => { state.pending = state.pending.filter((p) => p !== item); renderPending(); },
        }, "✕"),
      ]);
      list.append(row);
    }
    $("#uploadBtn").disabled = state.uploading || state.pending.length === 0;
    $("#clearBtn").hidden = state.uploading || state.pending.length === 0;
    if (state.pending.length === 0) $("#uploadHint").textContent = "";
    else if (!state.uploading) $("#uploadHint").textContent = `${state.pending.length} ficheiro(s) prontos a enviar`;
  }

  function uploadOne(item) {
    return new Promise((resolve, reject) => {
      const xhr = new XMLHttpRequest();
      xhr.open("POST", "/api/media");
      xhr.upload.onprogress = (event) => {
        if (event.lengthComputable) {
          item.progress = event.loaded / event.total;
          renderPending();
        }
      };
      xhr.onload = () => {
        let data = {};
        try { data = JSON.parse(xhr.responseText); } catch { /* resposta vazia */ }
        if (xhr.status >= 200 && xhr.status < 300) resolve(data);
        else reject(new Error(data.detail || `Erro HTTP ${xhr.status}`));
      };
      xhr.onerror = () => reject(new Error("Falha de rede"));
      const form = new FormData();
      form.append("file", item.file);
      xhr.send(form);
    });
  }

  async function uploadAll() {
    if (state.uploading || state.pending.length === 0) return;
    state.uploading = true;
    $("#uploadHint").textContent = "A enviar…";
    renderPending();

    const sent = state.pending.slice();
    let ok = 0;
    let duplicates = 0;
    const failed = [];
    for (const item of sent) {
      item.progress = 0;
      item.error = null;
      renderPending();
      try {
        const result = await uploadOne(item);
        if (result.duplicate) duplicates += 1;
        ok += 1;
      } catch (error) {
        item.error = error.message;
        failed.push(item);
      }
    }
    state.pending = failed;
    state.uploading = false;
    renderPending();
    if (ok > 0) {
      const parts = [`${ok} ficheiro(s) enviado(s)`];
      if (duplicates > 0) parts.push(`${duplicates} já existia(m)`);
      if (failed.length > 0) parts.push(`${failed.length} falhou(aram)`);
      toast(parts.join(" · "));
      await refresh(true);
      renderPending();
    }
    if (failed.length === 0) {
      state.pending = [];
      renderPending();
    }
  }

  // -- lista de ficheiros ----------------------------------------------

  function statusBadge(item) {
    const job = item.active_job || item.jobs[0];
    if (!job) return el("span", { class: "badge", text: "Sem transcrição" });
    return el("span", { class: `badge ${job.status}`, text: STATUS_LABELS[job.status] || job.status });
  }

  function exportUrl(jobId, fmt) {
    const timestamps = state.settings.timestamps === false ? "0" : "1";
    return `/api/jobs/${jobId}/export/${fmt}?timestamps=${timestamps}`;
  }

  function renderTranscriptRow(job) {
    const language = job.detected_language || job.language || "—";
    const probability = job.language_probability != null
      ? ` (${Math.round(job.language_probability * 100)}%)` : "";
    const words = job.word_count != null ? ` · ${job.word_count} palavras` : "";
    const info = el("div", { class: "transcript-info" }, [
      el("strong", { text: job.model }),
      ` · ${language}${probability} · ${fmtDate(job.finished_at || job.created_at)}${words}`,
    ]);
    const buttons = el("div", { class: "transcript-buttons" }, [
      el("button", {
        class: "btn ghost tiny", type: "button",
        onclick: () => openPreview(job),
      }, "Ver"),
    ]);
    for (const fmt of job.formats || []) {
      buttons.append(el("a", {
        class: "btn ghost tiny", href: exportUrl(job.id, fmt), download: "",
        title: `Descarregar ${fmt.toUpperCase()}`,
      }, fmt.toUpperCase()));
    }
    return el("div", { class: "transcript-row" }, [info, buttons]);
  }

  function renderCard(item) {
    const ext = extOf(item.original_name) || "?";
    const meta = [
      fmtBytes(item.size),
      item.duration ? fmtClock(item.duration) : null,
      `enviado ${fmtDate(item.created_at)}`,
    ].filter(Boolean).join(" · ");

    const children = [
      el("div", { class: "media-head" }, [
        el("span", { class: "file-icon", text: ext.slice(0, 4) }),
        el("div", { class: "media-title" }, [
          el("div", { class: "media-name", text: item.original_name }),
          el("div", { class: "media-meta", text: meta }),
        ]),
        statusBadge(item),
      ]),
    ];

    const activeJob = item.active_job;
    if (activeJob) {
      const pct = Math.round((activeJob.progress || 0) * 100);
      children.push(
        el("div", { class: "progress-wrap" }, [
          el("div", { class: "progress" }, [el("span", { style: `width:${pct}%` })]),
          el("span", { class: "progress-label", text: `${pct}%` }),
        ])
      );
    }

    const latest = item.jobs[0];
    if (latest && latest.status === "error" && latest.error) {
      children.push(el("p", { class: "error-text", text: `Erro: ${latest.error}` }));
    }

    const actions = el("div", { class: "media-actions" });
    if (activeJob) {
      actions.append(el("button", {
        class: "btn ghost small", type: "button",
        onclick: () => cancelJob(activeJob.id),
      }, "Cancelar"));
    } else {
      actions.append(el("button", {
        class: "btn primary small", type: "button",
        onclick: () => transcribe(item.id),
      }, "Transcrever"));
    }
    actions.append(el("button", {
      class: "btn danger small", type: "button",
      onclick: () => deleteMedia(item),
    }, "Eliminar"));
    children.push(actions);

    const doneJobs = (item.jobs || []).filter((j) => j.status === "done" && j.has_transcript);
    if (doneJobs.length > 0) {
      const rows = el("div", { class: "transcripts" });
      for (const job of doneJobs) rows.append(renderTranscriptRow(job));
      children.push(rows);
    }

    return el("article", { class: "media-card" }, children);
  }

  function renderMedia() {
    const container = $("#mediaList");
    container.replaceChildren();
    const media = state.media;
    $("#emptyState").hidden = media.length > 0;
    const active = media.filter((m) => m.active_job).length;
    const done = media.reduce((n, m) => n + (m.jobs || []).filter((j) => j.status === "done").length, 0);
    $("#summary").textContent = media.length
      ? `${media.length} ficheiro(s) · ${done} transcrição(ões)${active ? ` · ${active} em curso` : ""}`
      : "";
    for (const item of media) container.append(renderCard(item));
  }

  async function refresh(force = false) {
    if (refreshing) return;
    refreshing = true;
    try {
      const res = await fetch("/api/media", { cache: "no-store" });
      if (!res.ok) throw new Error(`HTTP ${res.status}`);
      const data = await res.json();
      state.media = data.media || [];
      const key = JSON.stringify(state.media);
      if (force || key !== state.lastKey) {
        state.lastKey = key;
        renderMedia();
      }
    } catch {
      $("#subtitle").textContent = "Servidor inacessível — a tentar novamente…";
    } finally {
      refreshing = false;
      clearTimeout(pollTimer);
      const hasActive = state.media.some((m) => m.active_job);
      pollTimer = setTimeout(() => refresh(), hasActive ? 1500 : 15000);
    }
  }

  // -- ações -----------------------------------------------------------

  async function transcribe(mediaId) {
    onSettingsChanged();
    const cfg = state.settings;
    try {
      const res = await fetch(`/api/media/${mediaId}/transcribe`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          model: cfg.model,
          language: cfg.language,
          prompt: cfg.prompt,
          hotwords: cfg.hotwords,
          vad: cfg.vad,
          timestamps: cfg.timestamps,
        }),
      });
      const data = await res.json().catch(() => ({}));
      if (!res.ok) {
        toast(data.detail || `Erro HTTP ${res.status}`);
        return;
      }
      toast("Transcrição adicionada à fila");
      await refresh(true);
    } catch {
      toast("Falha de rede ao iniciar a transcrição");
    }
  }

  async function cancelJob(jobId) {
    try {
      const res = await fetch(`/api/jobs/${jobId}/cancel`, { method: "POST" });
      if (!res.ok) toast("Não foi possível cancelar");
      await refresh(true);
    } catch {
      toast("Falha de rede ao cancelar");
    }
  }

  async function deleteMedia(item) {
    const ok = window.confirm(`Eliminar «${item.original_name}» e todas as suas transcrições?`);
    if (!ok) return;
    try {
      const res = await fetch(`/api/media/${item.id}`, { method: "DELETE" });
      if (!res.ok) {
        const data = await res.json().catch(() => ({}));
        toast(data.detail || "Não foi possível eliminar");
        return;
      }
      toast("Ficheiro eliminado");
      await refresh(true);
    } catch {
      toast("Falha de rede ao eliminar");
    }
  }

  // -- pré-visualização ------------------------------------------------

  async function openPreview(job) {
    const dialog = $("#previewDialog");
    $("#previewTitle").textContent = `Transcrição — ${job.model}`;
    $("#previewMeta").textContent = "";
    $("#previewSearch").value = "";
    $("#previewBody").replaceChildren(el("p", { class: "empty", text: "A carregar…" }));
    if (!dialog.open) dialog.showModal();
    try {
      const res = await fetch(`/api/jobs/${job.id}/transcript`);
      if (!res.ok) throw new Error(`HTTP ${res.status}`);
      const transcript = await res.json();
      previewSegments = transcript.segments || [];
      const words = previewSegments.reduce(
        (n, s) => n + s.text.split(/\s+/).filter(Boolean).length, 0
      );
      const language = transcript.language || "—";
      const probability = transcript.language_probability != null
        ? ` (${Math.round(transcript.language_probability * 100)}%)` : "";
      $("#previewTitle").textContent = transcript.title || "Transcrição";
      $("#previewMeta").textContent = [
        transcript.model,
        `${language}${probability}`,
        `${previewSegments.length} segmentos`,
        transcript.duration ? fmtClock(transcript.duration) : null,
        `${words} palavras`,
      ].filter(Boolean).join(" · ");
      renderPreview();
      $("#previewSearch").focus();
    } catch (error) {
      $("#previewBody").replaceChildren(
        el("p", { class: "empty", text: `Não foi possível carregar a transcrição: ${error.message}` })
      );
    }
  }

  function appendHighlighted(container, text, query) {
    const lower = text.toLowerCase();
    let pos = 0;
    while (pos < text.length) {
      const idx = lower.indexOf(query, pos);
      if (idx === -1) break;
      if (idx > pos) container.append(text.slice(pos, idx));
      container.append(el("mark", { text: text.slice(idx, idx + query.length) }));
      pos = idx + query.length;
    }
    if (pos < text.length) container.append(text.slice(pos));
  }

  function renderPreview() {
    const query = $("#previewSearch").value.trim().toLowerCase();
    const body = $("#previewBody");
    body.replaceChildren();
    const rows = previewSegments.filter(
      (seg) => !query || seg.text.toLowerCase().includes(query)
    );
    if (rows.length === 0) {
      body.append(el("p", { class: "empty", text: "Sem resultados." }));
      return;
    }
    for (const seg of rows) {
      const textEl = el("div", { class: "segment-text" });
      if (query) appendHighlighted(textEl, seg.text, query);
      else textEl.textContent = seg.text;
      body.append(
        el("div", { class: "segment" }, [
          el("span", { class: "segment-time", text: fmtClock(seg.start) }),
          textEl,
        ])
      );
    }
  }

  // -- arranque --------------------------------------------------------

  async function loadHealth() {
    try {
      const res = await fetch("/api/health", { cache: "no-store" });
      if (!res.ok) throw new Error(`HTTP ${res.status}`);
      state.health = await res.json();
      const h = state.health;
      $("#subtitle").textContent = `dispositivo: ${h.device} (${h.compute_type}) · modelo por omissão: ${h.default_model} · limite de envio: ${h.max_upload_mb} MB`;
    } catch {
      $("#subtitle").textContent = "Servidor inacessível";
    }
  }

  function bindEvents() {
    $("#themeToggle").addEventListener("click", toggleTheme);

    const dropZone = $("#dropZone");
    const fileInput = $("#fileInput");
    dropZone.addEventListener("click", () => fileInput.click());
    dropZone.addEventListener("keydown", (event) => {
      if (event.key === "Enter" || event.key === " ") {
        event.preventDefault();
        fileInput.click();
      }
    });
    dropZone.addEventListener("dragover", (event) => {
      event.preventDefault();
      dropZone.classList.add("dragover");
    });
    dropZone.addEventListener("dragleave", () => dropZone.classList.remove("dragover"));
    dropZone.addEventListener("drop", (event) => {
      event.preventDefault();
      dropZone.classList.remove("dragover");
      if (event.dataTransfer && event.dataTransfer.files.length > 0) {
        addFiles(event.dataTransfer.files);
      }
    });
    fileInput.addEventListener("change", (event) => {
      if (event.target.files.length > 0) addFiles(event.target.files);
      fileInput.value = "";
    });

    $("#uploadBtn").addEventListener("click", uploadAll);
    $("#clearBtn").addEventListener("click", () => {
      state.pending = [];
      renderPending();
    });
    $("#refreshBtn").addEventListener("click", () => refresh(true));

    for (const id of ["model", "language", "prompt", "hotwords", "vad", "timestamps"]) {
      const node = document.getElementById(id);
      node.addEventListener("change", onSettingsChanged);
    }

    const dialog = $("#previewDialog");
    $("#previewClose").addEventListener("click", () => dialog.close());
    dialog.addEventListener("click", (event) => {
      if (event.target === dialog) dialog.close();
    });
    $("#previewSearch").addEventListener("input", renderPreview);
  }

  async function init() {
    const storedTheme = localStorage.getItem(THEME_KEY);
    const prefersDark = window.matchMedia("(prefers-color-scheme: dark)").matches;
    applyTheme(storedTheme || (prefersDark ? "dark" : "light"));
    bindEvents();
    state.settings = loadStoredSettings();
    await loadHealth();
    applySettingsToForm();
    renderPending();
    await refresh(true);
  }

  document.addEventListener("DOMContentLoaded", init);
})();
