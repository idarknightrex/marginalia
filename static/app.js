// ── Marginalia — app.js ───────────────────────────────────────────────────
// All frontend logic. Loaded by templates/index.html via <script src>.
// Organized sections: State · Navigation · Model chips · Prompt · References
//                     Import · Projects · Writing · Intelligence · Session
// ─────────────────────────────────────────────────────────────────────────

// ── State ─────────────────────────────────────────────────────────────────
// Cloud models start inactive — checkKeyStatus() activates only those with
// valid keys. Local models (Ollama) start active — no key required.
let allRefs = [], activeFilter = 'all', sessionMinutes = 0;
let activeModels = new Set(['deepseek']);  // HTML default; checkKeyStatus adds cloud chips with valid keys
let doiPreviewData = null;
let pasteFormat = 'bibtex';

const STATUS_COLORS = { verified: '#3d8b37', located: '#c9a832', surfaced: '#6e56cf', imported: '#4285f4', rejected: '#c94242' };
const MODEL_COLORS  = { gemini: '#4285f4', anthropic: '#c96442', openai: '#10a37f', llama: '#9c6ade', deepseek: '#52c41a', gemma: '#ffab00', qwen: '#0891b2', mistral: '#ff7000', cohere: '#0d9488' };
// v1.8.39: dates as the makers give them (looked up Dec 27 2026); the ones that
// give none say so. They all used to say "early 2025".
const MODEL_META = {
  gemini:    { type: 'cloud',  web: true,  label: 'cloud · Google (US) · live web access' },
  anthropic: { type: 'cloud',  web: false, label: 'cloud · Anthropic (US) · knowledge to Feb 2025' },
  openai:    { type: 'cloud',  web: false, label: 'cloud · OpenAI (US) · knowledge to Oct 2023' },
  deepseek:  { type: 'local',  web: false, label: 'local · DeepSeek (China) · knowledge date not published' },
  qwen:      { type: 'local',  web: false, label: 'local · Alibaba (China) · knowledge date not published' },
  mistral:   { type: 'local',  web: false, label: 'local · Mistral AI (France) · knowledge date not published' },
  gemma:     { type: 'local',  web: false, label: 'local · Google DeepMind (US) · knowledge to Jan 2025' },
  llama:     { type: 'local',  web: false, label: 'local · Meta (US) · knowledge to Dec 2023' },
  cohere:    { type: 'local',  web: false, label: 'local · Cohere (Canada) · knowledge to mid 2024' },
};
function getModelMeta(model) {
  if (MODEL_META[model]) return MODEL_META[model];
  return { type: 'local', web: false, label: 'local · Ollama · knowledge date not checked' };
}


// ── Navigation ────────────────────────────────────────────────────────────
function showView(name, btn) {
  if (name === 'projects')     loadProjects();
  if (name === 'references')   loadProjects();
  populateProjectSlugs();
  initFontSize();
  if (name === 'writing')      loadWriting();
  if (name === 'notes')        loadNotes();
  if (name === 'intelligence') { loadIntelligenceProjects(); populateIntelWritingFilter(); loadPhduffinUses(); }
  if (name === 'ingest')       { loadResearcherContext(); loadProjects(); }
  if (name === 'prompt')       loadResearcherContext();
  document.querySelectorAll('.view').forEach(v => v.classList.remove('active'));
  document.querySelectorAll('.nav-btn').forEach(b => b.classList.remove('active'));
  document.getElementById('view-' + name).classList.add('active');
  if (btn) btn.classList.add('active');
  if (name === 'references') { loadReferences(); checkAcademicHealth(); }
}


// ── Model chips ───────────────────────────────────────────────────────────
function countActiveLocals() {
  let n = 0;
  document.querySelectorAll('.model-chip[data-local="true"]').forEach(c => {
    if (activeModels.has(c.dataset.model)) n++;
  });
  return n;
}
function updateLocalWarning() {
  document.getElementById('local-warning').classList.toggle('visible', countActiveLocals() > 1);
}
function toggleModel(chip) {
  const model = chip.dataset.model;
  if (activeModels.has(model)) {
    activeModels.delete(model); chip.classList.remove('active'); chip.classList.add('inactive');
  } else {
    activeModels.add(model); chip.classList.add('active'); chip.classList.remove('inactive');
  }
  updateLocalWarning();
}
function toggleHideInactive(btn) {
  const chips = document.getElementById('model-chips');
  const active = btn.classList.toggle('active');
  chips.classList.toggle('hide-inactive', active);
  btn.textContent = active ? 'Show all' : 'Hide inactive';
}


// ── Chip tooltip positioning ──────────────────────────────────────────────
document.addEventListener('DOMContentLoaded', () => {
  document.querySelectorAll('.chip-wrapper').forEach(wrapper => {
    const tooltip = wrapper.querySelector('.chip-tooltip');
    if (!tooltip) return;
    wrapper.addEventListener('mouseenter', () => {
      const rect = wrapper.getBoundingClientRect();
      tooltip.style.display = 'block';
      tooltip.style.left = (rect.left + rect.width / 2 - tooltip.offsetWidth / 2) + 'px';
      tooltip.style.top  = (rect.top - tooltip.offsetHeight - 8) + 'px';
      const tRect = tooltip.getBoundingClientRect();
      if (tRect.left < 8) tooltip.style.left = '8px';
      if (tRect.right > window.innerWidth - 8)
        tooltip.style.left = (window.innerWidth - tRect.width - 8) + 'px';
    });
    wrapper.addEventListener('mouseleave', () => { tooltip.style.display = 'none'; });
  });
});


// ── Key status ────────────────────────────────────────────────────────────
async function checkKeyStatus() {
  try {
    const res  = await fetch('/api/key-status');
    const keys = await res.json();
    document.querySelectorAll('.model-chip').forEach(chip => {
      const model = chip.dataset.model;
      const isCloud = ['gemini','anthropic','openai'].includes(model);
      if (keys[model] === false) {
        // No key — mark disabled, ensure inactive
        chip.classList.add('no-key');
        chip.classList.remove('active');
        chip.classList.add('inactive');
        activeModels.delete(model);
        if (!chip.querySelector('.no-key-badge')) {
          const badge = document.createElement('span');
          badge.className = 'no-key-badge';
          badge.textContent = 'no key';
          chip.appendChild(badge);
        }
        chip.onclick = () => {
          alert(model + ' requires an API key. Add it to setup.env and restart Marginalia.');
        };
      } else if (isCloud && keys[model] === true) {
        // Key present — activate this cloud chip
        chip.classList.remove('no-key', 'inactive');
        chip.classList.add('active');
        activeModels.add(model);
        const badge = chip.querySelector('.no-key-badge');
        if (badge) badge.remove();
      }
    });
  } catch(e) {}
}


// ── Local model auto-detection ────────────────────────────────────────────
async function checkLocalModels() {
  try {
    const res  = await fetch('/api/local-models');
    const data = await res.json();
    Object.entries(data).forEach(([model, info]) => {
      const chip = document.querySelector(`.model-chip[data-model="${model}"]`);
      if (!chip) return;
      if (info.installed === false) {
        const wrapper = chip.closest('.chip-wrapper');
        if (wrapper) wrapper.style.display = 'none';
        activeModels.delete(model);
      } else if (info.installed === true) {
        chip.classList.remove('no-key', 'inactive');
        chip.classList.add('active');
        activeModels.add(model);
        const badge = chip.querySelector('.no-key-badge');
        if (badge) badge.remove();
        const wrapper = chip.closest('.chip-wrapper');
        if (wrapper) wrapper.style.display = '';
        const tooltip = chip.closest('.chip-wrapper')?.querySelector('.chip-tooltip');
        if (tooltip && info.size_gb) {
          tooltip.innerHTML = tooltip.innerHTML
            .replace(/~[\d.]+GB[^<]*/g, `${info.size_gb}GB on Vault`)
            .replace(/✓ [^<]+<br>✓ /g, '✓ ');
          if (!tooltip.innerHTML.includes('on Vault'))
            tooltip.innerHTML += `<br>✓ ${info.model_str} · ${info.size_gb}GB on Vault`;
        }
      } else if (info.installed === null) {
        const tooltip = chip.closest('.chip-wrapper')?.querySelector('.chip-tooltip');
        if (tooltip && !tooltip.innerHTML.includes('Ollama'))
          tooltip.innerHTML += '<br>⚠ Ollama not detected — is it running?';
      }
    });
    // Dynamic chips for any unknown Ollama models
    const chipsContainer = document.getElementById('model-chips');
    Object.entries(data).forEach(([key, info]) => {
      if (!info.dynamic) return;
      if (document.querySelector(`.model-chip[data-model="${key}"]`)) return;
      const palette = ['#7c3aed','#0891b2','#be185d','#15803d','#b45309','#1d4ed8','#9f1239'];
      let hash = 0; for (const c of key) hash = (hash * 31 + c.charCodeAt(0)) & 0xffff;
      const col = palette[hash % palette.length];
      const label = info.model_str.replace(/:latest$/, '');
      const wrapper = document.createElement('div');
      wrapper.className = 'chip-wrapper';
      wrapper.innerHTML = `
        <div class="model-chip inactive" data-model="${key}" data-local="true"
             style="background:${col}18;border-color:${col}44" onclick="toggleModel(this)">
          <div class="chip-dot" style="background:${col}"></div>
          <span style="color:${col}">${label}</span>
        </div>
        <span class="chip-tooltip">🔒 Local · ${info.model_str}<br>Runs on your machine · Private · No internet<br>Knowledge date not checked<br>${info.size_gb}GB on Vault</span>`;
      chipsContainer.appendChild(wrapper);
    });
  } catch(e) {}
}


function setLocalOnly() {
  // Deactivate all cloud chips, activate all installed local chips
  const CLOUD = new Set(['gemini','anthropic','openai']);
  document.querySelectorAll('.model-chip[data-model]').forEach(chip => {
    const model = chip.dataset.model;
    if (CLOUD.has(model)) {
      chip.classList.remove('active');
      chip.classList.add('inactive');
      activeModels.delete(model);
    } else if (!chip.classList.contains('no-key') && chip.closest('.chip-wrapper')?.style.display !== 'none') {
      chip.classList.add('active');
      chip.classList.remove('inactive');
      activeModels.add(model);
    }
  });
  updateLocalWarning();
}
document.addEventListener('DOMContentLoaded', function() {
  const promptInput = document.getElementById('prompt-input');
  if (promptInput) {
    promptInput.addEventListener('input', function() {
      const text   = this.value;
      const layers = text.split('+++');
      const counts = layers.map(l => Math.round(l.trim().split(/\s+/).filter(Boolean).length * 1.3));
      const total  = counts.reduce((a, b) => a + b, 0);
      const estEl  = document.getElementById('token-estimate');

      if (layers.length > 1) {
        // Show per-layer breakdown
        const parts   = counts.map((c, i) => (i === layers.length - 1 ? `<strong>${c}</strong>` : c));
        const finalPct = total > 0 ? counts[counts.length - 1] / total : 1;
        const firstPct = total > 0 ? counts[0] / total : 1;
        let label = `~${total} tokens (${parts.join(' + ')})`;
        // Warn if final block is light (bottom-up stacker) OR first block is light (top-down stacker)
        const stackImbalanced = (finalPct < 0.2 || firstPct < 0.2) && total > 50;
        if (stackImbalanced) {
          label += ' <span style="color:#c9a832" title="Stack imbalance detected — one block may be getting lost. Use Focus final or Prime Focus to declare your question explicitly">⚠ stack light</span>';
        }
        // Always show focus button when stacking — researcher decides when they need it
        let focusBtn = document.getElementById('focus-prompt-btn');
        if (!focusBtn) {
          focusBtn = document.createElement('button');
          focusBtn.id = 'focus-prompt-btn';
          focusBtn.className = 'hide-inactive-btn';
          focusBtn.textContent = '⊙ Focus final';
          focusBtn.dataset.tooltip = 'Inject a focus instruction before the final prompt block so models weight it appropriately';
          focusBtn.onclick = injectFocusInstruction;
          estEl.parentNode.insertBefore(focusBtn, estEl.nextSibling);
        }
        estEl.innerHTML = label;
      } else {
        document.getElementById('focus-prompt-btn')?.remove();
        estEl.textContent = '~' + Math.round(text.trim().split(/\s+/).filter(Boolean).length * 1.3) + ' tokens';
      }
    });
  }
  // Apply saved font size on load
  initFontSize();
  // Apply persisted settings (default project, RAG toggle, SLM model)
  applySettingsDefaults();
});

// ── Focus instruction injection ───────────────────────────────────────────────
// When the final prompt block is short relative to the context stack, models
// may weight the context more than the actual question. This injects a focus
// instruction before the final block to signal what the model should prioritise.
// Invisible in the model's output — a server-side concern made visible to the
// researcher as an optional one-click fix.
function injectFocusInstruction() {
  const input  = document.getElementById('prompt-input');
  if (!input) return;
  const FOCUS  = '[FOCUS: The following short prompt is the primary question. Use the context above as background only. Answer what is asked specifically, not what the context suggests.]';
  const layers = input.value.split('+++');
  if (layers.length < 2) return;
  // Insert focus instruction before the final block
  layers[layers.length - 1] = '\n' + FOCUS + '\n\n' + layers[layers.length - 1].trim();
  input.value = layers.join('+++');
  input.dispatchEvent(new Event('input'));
  document.getElementById('focus-prompt-btn')?.remove();
}

// ── Countdown bar durations ───────────────────────────────────────────────────
// Local models get 300s (5 min) because they cold-load from disk on every
// call (keep_alive=0). Cloud models get 60s — network timeouts are handled
// server-side. Dynamic ollama: models fall back to 300s.
// If a model consistently times out, check Ollama is running and the model
// is pulled: ollama list
const MODEL_TIMEOUT = {
  gemini: 200000, anthropic: 60000, openai: 60000,   // v1.8.30: Gemini retries server-side for up to ~170 s
  deepseek: 300000, gemma: 300000, llama: 300000, qwen: 300000, mistral: 300000, cohere: 300000
};
let activeReader = null;
let _promptRun = 0;   // v1.8.30: late events from an older run never touch a newer grid

function makeCard(model) {
  const card = document.createElement('div');
  card.className = 'response-card loading';
  card.id = 'card-' + model;
  const chipEl = document.querySelector(`.model-chip[data-model="${model}"]`);
  const dotEl = chipEl ? chipEl.querySelector('.chip-dot') : null;
  const chipColor = dotEl ? dotEl.style.background : null;
  card.style.borderLeftColor = MODEL_COLORS[model] || chipColor || '#888';
  const meta = getModelMeta(model);
  const badge = meta.web
    ? '<span style="font-size:9px;font-family:monospace;background:#4285f422;color:#4285f4;border:1px solid #4285f444;border-radius:3px;padding:1px 5px;margin-left:5px">&#127760; web</span>'
    : meta.type === 'local'
      ? '<span style="font-size:9px;font-family:monospace;background:#52c41a22;color:#52c41a;border:1px solid #52c41a44;border-radius:3px;padding:1px 5px;margin-left:5px">&#128274; local</span>'
      : '<span style="font-size:9px;font-family:monospace;background:#8a7a6a22;color:#c9a832;border:1px solid #c9a83244;border-radius:3px;padding:1px 5px;margin-left:5px">&#9729; cloud</span>';
  const cutoff = meta.type === 'local' && meta.label
    ? '<span style="font-size:9px;font-family:monospace;color:var(--muted);margin-left:4px">' + meta.label + '</span>'
    : '';
  const cdClass = meta.type === 'local' ? 'local' : '';
  // Paper-in-context badge — added after card is in DOM if dataset flag is set
  const picBadge = '<span id="pic-' + model + '" style="display:none;font-size:9px;font-family:monospace;background:#4285f411;color:#4285f4;border:1px solid #4285f433;border-radius:3px;padding:1px 6px;margin-left:6px" title="Prompt included a paper reference via SOURCE: block">&#128196; paper in context</span>';
  card.innerHTML =
    '<div class="timeout-countdown ' + cdClass + '" id="cd-' + model + '">Waiting… <span class="countdown-bar"><span class="countdown-fill" id="cdfill-' + model + '" style="width:100%"></span></span> <span id="cdsec-' + model + '"></span></div>' +
    '<div class="model-label" style="color:' + (MODEL_COLORS[model] || chipColor || '#888') + ';display:flex;align-items:center">' +
      (model.startsWith('ollama:') ? model.replace(/^ollama:/, '').replace(/:latest$/, '') : model) + badge + cutoff + picBadge +
    '</div>' +
    '<div class="response-text"></div>' +
    '<div class="response-timing" id="timing-' + model + '" style="display:none"></div>';
  return card;
}

const cardStartTimes = {};
const cardTimerIntervals = {};

function startLiveTimer(model) {
  const timingEl = document.getElementById('timing-' + model);
  if (!timingEl) return;
  timingEl.style.display = 'block';
  timingEl.textContent = '\u23f1 0.0s';
  cardTimerIntervals[model] = setInterval(() => {
    if (!cardStartTimes[model]) return;
    const elapsed = ((Date.now() - cardStartTimes[model]) / 1000).toFixed(1);
    timingEl.textContent = '\u23f1 ' + elapsed + 's';
  }, 100);
}
function stopLiveTimer(model) {
  if (cardTimerIntervals[model]) { clearInterval(cardTimerIntervals[model]); delete cardTimerIntervals[model]; }
}

const countdownTimers = {};
function startCardCountdown(model) { startTimeoutBar(model); }
function startTimeoutBar(model) {
  const total  = (MODEL_TIMEOUT[model] || (model.startsWith('ollama:') ? 300000 : 30000)) / 1000;
  const cdEl   = document.getElementById('cd-' + model);
  const fillEl = document.getElementById('cdfill-' + model);
  const secEl  = document.getElementById('cdsec-' + model);
  if (!cdEl) return;
  let remaining = total;
  function tick() {
    if (!document.getElementById('cd-' + model)) return;
    remaining = Math.max(0, remaining - 1);
    const pct = (remaining / total) * 100;
    if (fillEl) fillEl.style.width = pct + '%';
    if (secEl)  secEl.textContent  = remaining + 's';
    if (cdEl) {
      cdEl.classList.toggle('warning',  pct < 40 && pct >= 15);
      cdEl.classList.toggle('critical', pct < 15);
    }
    if (remaining > 0) {
      countdownTimers[model] = setTimeout(tick, 1000);
    } else {
      const card = document.getElementById('card-' + model);
      if (card && card.classList.contains('loading')) {
        card.classList.remove('loading');
        const rt = card.querySelector('.response-text');
        if (rt) { rt.textContent = '\u23f1 Timed out — model took too long.'; rt.style.color = '#c94242'; }
        if (cdEl) cdEl.style.display = 'none';
      }
    }
  }
  if (secEl) secEl.textContent = total + 's';
  // After 10s on a local model, hint that first-load from disk is expected
  const isLocal = !['gemini','anthropic','openai'].includes(model);
  if (isLocal) {
    setTimeout(() => {
      const card = document.getElementById('card-' + model);
      if (card && card.classList.contains('loading')) {
        const rt = card.querySelector('.response-text');
        if (rt && !rt.textContent) {
          rt.textContent = 'Loading model from disk\u2026 first run takes ~20s on cold start.';
          rt.style.fontStyle = 'italic';
          rt.style.color = 'var(--muted)';
        }
      }
    }, 10000);
  }
  countdownTimers[model] = setTimeout(tick, 1000);
}
function stopTimeoutBar(model) {
  clearTimeout(countdownTimers[model]);
  delete countdownTimers[model];
  const cdEl = document.getElementById('cd-' + model);
  if (cdEl) cdEl.style.display = 'none';
}

function cancelPrompt() {
  if (activeReader) { activeReader.cancel(); activeReader = null; }
  document.querySelectorAll('.response-card.loading').forEach(card => {
    card.classList.remove('loading');
    const rt = card.querySelector('.response-text');
    rt.textContent = 'Cancelled';
    rt.style.color = 'var(--muted)';
    rt.style.fontStyle = 'italic';
    const model = card.id.replace('card-', '');
    stopTimeoutBar(model);
  });
  document.getElementById('cancel-btn').classList.remove('visible');
  document.getElementById('send-btn').disabled = false;
}

// ── Prompt state cleanup ──────────────────────────────────────────────────────
// Clears all animation, loading, and timer state from the previous prompt run.
// Called at the start of every sendPrompt to ensure a clean slate.
function cleanupPromptState() {
  // Stop all countdown timers
  Object.keys(countdownTimers).forEach(model => {
    clearTimeout(countdownTimers[model]);
    delete countdownTimers[model];
  });
  // Stop all card timer intervals
  Object.keys(cardTimerIntervals).forEach(model => {
    clearInterval(cardTimerIntervals[model]);
    delete cardTimerIntervals[model];
  });
  // Remove loading class from any lingering cards
  document.querySelectorAll('.response-card.loading').forEach(card => {
    card.classList.remove('loading');
  });
  // Remove pulsing from synthesis panel
  const panel = document.getElementById('synthesis-panel');
  if (panel) panel.classList.remove('pulsing');
  // Clear cancel button
  document.getElementById('cancel-btn')?.classList.remove('visible');
  // Reset send button
  document.getElementById('send-btn').disabled = false;
  // Cancel active reader if somehow still alive
  if (activeReader) { try { activeReader.cancel(); } catch(e) {} activeReader = null; }
  // Clear no-project nudge from previous session
  document.getElementById('no-project-nudge')?.remove();
  // Clear pre-flight panel if it exists
  document.getElementById('preflight-panel')?.remove();
}

async function sendPrompt() {
  const prompt = document.getElementById('prompt-input').value.trim();
  if (!prompt) return;
  const sounding = _isSounding(), line = sounding ? null : _readLine();
  if (!sounding && !line.ok) { _lineMissing(line.need); return; }   // v1.8.39
  _lineSentFor = prompt;
  cleanupPromptState();
  const grid = document.getElementById('response-grid');
  grid.innerHTML = '';
  document.getElementById('synthesis-panel').style.display = 'none';
  const CLOUD_CHIP_KEYS = new Set(['gemini', 'anthropic', 'openai']);
  const allChips   = [...document.querySelectorAll('.model-chip[data-model]')];
  const chipOrder  = allChips.map(c => c.dataset.model);
  const cloudFirst = chipOrder.filter(m => CLOUD_CHIP_KEYS.has(m) && activeModels.has(m));
  const localRest  = chipOrder.filter(m => !CLOUD_CHIP_KEYS.has(m) && activeModels.has(m));
  const models     = [...cloudFirst, ...localRest];
  if (!models.length) {
    grid.innerHTML = '<div style="color:#c9a832;font-family:monospace;font-size:12px;padding:12px">No active models — select at least one chip above before sending.</div>';
    return;
  }
  // Detect paper-in-context: prompt contains SOURCE: block from launchPromptFromRef
  const hasPaperInContext = /\bSOURCE:\s/.test(prompt);
  models.forEach(model => {
    const card = makeCard(model);
    // Attach paper-in-context indicator to each response card
    if (hasPaperInContext) {
      card.dataset.paperInContext = 'true';
    }
    grid.appendChild(card);
  });
  document.getElementById('cancel-btn').classList.add('visible');
  document.getElementById('send-btn').disabled = true;
  const runId = ++_promptRun;
  document.getElementById('attribution-check')?.remove();
  try {
    // RAG: fire intent-classified retrieval before sending to models
    const ragData = await _fireRAG(prompt);

    const res = await fetch('/api/prompt', {
      method: 'POST',
      headers: {'Content-Type': 'application/json'},
      body: JSON.stringify({
        prompt:           prompt,
        full_prompt:      prompt,
        models,
        synthesis_model:  document.getElementById('synthesis-model-select')?.value || 'deepseek',
        num_predict:      parseInt(document.getElementById('output-length-select')?.value || '-1'),
        disposition:      DISPOSITION_LABELS[parseInt(document.getElementById('disposition-slider')?.value || '1')] || 'balance',
        project:          document.getElementById('session-project-select')?.value || '',
        writing:          document.getElementById('session-writing-select')?.value || '',
        synthesis_context: getSynthesisContext(),
        parent_session:   pendingParentSession,
        sounding,
        line:             line ? line.data : null,
        ...(await _libraryPayload(prompt)),
        ...ragData,
      })
    });
    pendingParentSession = '';
    renderAttributionCheck([]); renderLinkCheck([]); renderOutsideLight([]);   // v1.8.38: not the last run's
    renderSynthesisCheck([]);
    const reader  = res.body.getReader();
    activeReader  = reader;
    const decoder = new TextDecoder();
    let   buffer  = '';
    while (true) {
      const { done, value } = await reader.read();
      if (done) break;
      buffer += decoder.decode(value, { stream: true });
      const lines = buffer.split('\n');
      buffer = lines.pop();
      for (const line of lines) {
        if (!line.trim()) continue;
        let evt;
        try { evt = JSON.parse(line); } catch(e) { continue; }
        if (evt.event === 'heartbeat') continue;
        if (runId !== _promptRun) continue;   // a newer prompt owns the grid now
        if (evt.event === 'background') {
          const card = document.getElementById('card-' + evt.model);
          if (card) {
            stopTimeoutBar(evt.model);
            card.classList.remove('loading');
            card.dataset.state = 'background';
            const rt = card.querySelector('.response-text');
            rt.textContent = '\u23f3 ' + (evt.message || 'Still trying in the background.');
            rt.style.color = 'var(--muted)'; rt.style.fontStyle = 'italic';
          }
          continue;
        }
        if (evt.event === 'late_result') {
          const card = document.getElementById('card-' + evt.model);
          if (card) {
            stopLiveTimer(evt.model);
            card.dataset.state = 'ok';
            const rt = card.querySelector('.response-text');
            rt.textContent = evt.text; rt.style.color = ''; rt.style.fontStyle = '';
            const elapsed = cardStartTimes[evt.model] ? ((Date.now() - cardStartTimes[evt.model]) / 1000).toFixed(1) : null;
            const timingEl = document.getElementById('timing-' + evt.model);
            if (timingEl) { timingEl.style.display = 'block'; timingEl.textContent = '\u23f1 ' + (elapsed ? elapsed + 's · ' : '') + 'arrived after synthesis (saved to the session, marked late)'; }
            const btn = document.getElementById('resynth-btn');
            if (btn) { btn.style.outline = '2px solid #c9a832'; btn.title = evt.model + ' answered after the synthesis. Re-synthesise to fold it in.'; }
          }
          continue;
        }
        if (evt.event === 'late_error') {
          const card = document.getElementById('card-' + evt.model);
          if (card) {
            stopLiveTimer(evt.model);
            card.dataset.state = 'failed';
            const rt = card.querySelector('.response-text');
            rt.textContent = (evt.soft ? '' : '\u26a0 ') + (evt.error || 'No answer.') + (evt.soft ? ' Nothing is missing from the synthesis because of it.' : '');
            rt.style.color = evt.soft ? 'var(--muted)' : '#c94242'; rt.style.fontStyle = evt.soft ? 'italic' : '';
          }
          continue;
        }
        if (evt.event === 'closed') continue;
        if (evt.event === 'attribution_check') { renderAttributionCheck(evt.flags || []); continue; }
        if (evt.event === 'link_check') { renderLinkCheck(evt.flags || []); continue; }
        if (evt.event === 'outside_light') { renderOutsideLight(evt.items || []); continue; }
        if (evt.event === 'start') {
          const card = document.getElementById('card-' + evt.model);
          if (card) card.classList.add('loading');
          cardStartTimes[evt.model] = Date.now();
          startCardCountdown(evt.model);
          startLiveTimer(evt.model);
        } else if (evt.event === 'result') {
          const card = document.getElementById('card-' + evt.model);
          if (card) {
            card.classList.remove('loading');
            stopTimeoutBar(evt.model);
            stopLiveTimer(evt.model);
            card.querySelector('.response-text').textContent = evt.text;
            card.dataset.state = 'ok';
            const elapsed = cardStartTimes[evt.model] ? ((Date.now() - cardStartTimes[evt.model]) / 1000).toFixed(1) : null;
            const timingEl = document.getElementById('timing-' + evt.model);
            if (timingEl && elapsed) { timingEl.style.display = 'block'; timingEl.textContent = '\u23f1 ' + elapsed + 's'; }
            // Show paper-in-context badge if this card was flagged
            if (card.dataset.paperInContext === 'true') {
              const picEl = document.getElementById('pic-' + evt.model);
              if (picEl) picEl.style.display = 'inline';
            }
          }
        } else if (evt.event === 'error') {
          const card = document.getElementById('card-' + evt.model);
          if (card) {
            card.classList.remove('loading');
            stopTimeoutBar(evt.model);
            stopLiveTimer(evt.model);
            const rt = card.querySelector('.response-text');
            card.dataset.state = 'failed';
            const isTimeout = evt.error && evt.error.toLowerCase().includes('timed out');
            if (evt.soft) {
              // v1.8.30: Google busy / free-tier limit — not a fault of yours or the app's
              rt.textContent = evt.error;
              rt.style.color = 'var(--muted)'; rt.style.fontStyle = 'italic';
            } else {
              rt.textContent = isTimeout ? '\u23f1 Timed out — model took too long' : '\u26a0 ' + evt.error;
              rt.style.color = '#c94242';
            }
            const elapsedErr = cardStartTimes[evt.model] ? ((Date.now() - cardStartTimes[evt.model]) / 1000).toFixed(1) : null;
            const timingErrEl = document.getElementById('timing-' + evt.model);
            if (timingErrEl && elapsedErr) { timingErrEl.style.display = 'block'; timingErrEl.textContent = '\u23f1 ' + elapsedErr + 's'; }
          }
        } else if (evt.event === 'synthesis_start') {
          const panel = document.getElementById('synthesis-panel');
          const text  = document.getElementById('synthesis-text');
          panel.style.display = 'block';
          panel.classList.add('pulsing');
          text.style.color = 'var(--muted)';
          text.style.fontStyle = 'italic';
          const splineMessages = [
            'Reticulating splines\u2026',
            'Triangulating research vectors\u2026',
            'Mapping consensus nodes\u2026',
            'Calibrating divergence fields\u2026',
            'Weaving argument threads\u2026',
            'Identifying epistemic gaps\u2026',
            'Conbobulating obfusticators\u2026',
            'Surfacing what the council missed\u2026',
            'Finding where the outliers sit\u2026',
            'Reading the shape of disagreement\u2026',
          ];
          let msgIdx = Math.floor(Math.random() * splineMessages.length);
          text.textContent = splineMessages[msgIdx];
          const msgInterval = setInterval(() => {
            if (!panel.classList.contains('pulsing')) { clearInterval(msgInterval); return; }
            msgIdx = (msgIdx + 1) % splineMessages.length;
            text.textContent = splineMessages[msgIdx];
          }, 4000);
        } else if (evt.event === 'synthesis') {
          const panel = document.getElementById('synthesis-panel');
          const text  = document.getElementById('synthesis-text');
          panel.classList.remove('pulsing');
          text.style.color     = 'var(--text)';
          text.style.fontStyle = 'normal';
          _lastSynthesis = evt.text;
          renderSynthesisSections(evt.text, text);
          // Collect all model response text for refs chunk
          const allResponseText = [...document.querySelectorAll('.response-text')]
            .map(el => el.textContent).join(' ');
          renderSynthesisRefsChunk(
            document.getElementById('prompt-input')?.value || '',
            allResponseText,
            evt.text
          );
          showRelatedSessions();
          // Show cycling nudge banner
          const nudge = document.getElementById('synth-cycle-nudge');
          if (nudge) nudge.style.display = 'block';
          // Show inject checkbox with bias warning
          const synthModel = document.getElementById('synthesis-model-select')?.value || 'deepseek';
          showSynthesisInjectRow(synthModel, document.getElementById('synthesis-mode-select')?.value || 'survey');
        } else if (evt.event === 'synthesis_check') {
          renderSynthesisCheck(evt.flags || []);
        } else if (evt.event === 'done') {
        setTimeout(highlightAuthorsInResponses, 200);
          document.getElementById('cancel-btn').classList.remove('visible');
          document.getElementById('send-btn').disabled = false;
          activeReader = null;
          // Track the saved session filename for retroactive project write-back
          if (evt.session_filename) window._lastSessionFilename = evt.session_filename;
          if (evt.session_saved) { _draft.sent = prompt; draftNote(); }   // v1.8.43: in a session now, no longer unsent
          if (evt.anthropic_cost_usd !== undefined) {
            const el = document.getElementById('cost-display');
            el.textContent = 'Claude: $' + evt.anthropic_cost_usd.toFixed(4);
            el.classList.toggle('nonzero', evt.anthropic_cost_usd > 0);
          }
          if (evt.session_saved && models.length === 1) {
            const panel = document.getElementById('synthesis-panel');
            const text  = document.getElementById('synthesis-text');
            panel.style.display = 'block';
            text.style.color = 'var(--muted)';
            text.style.fontStyle = 'italic';
            text.textContent = 'Single model \u2014 no synthesis. Session saved.';
          } else if (evt.session_saved && evt.sounding) {
            const panel = document.getElementById('synthesis-panel'), text = document.getElementById('synthesis-text');
            panel.style.display = 'block';
            text.style.color = 'var(--muted)'; text.style.fontStyle = 'italic';
            text.textContent = 'Sounding: no synthesis. Session saved. Re-synthesise if you want one.';
            _lastSynthesis = '';
            const nudge = document.getElementById('synth-cycle-nudge'); if (nudge) nudge.style.display = 'none';
          }
          // Gentle nudge if no project was selected when session was saved
          const activeProject = document.getElementById('session-project-select')?.value?.trim();
          if (evt.session_saved && !activeProject) {
            const synthPanel = document.getElementById('synthesis-panel');
            if (synthPanel) {
              let nudgeEl = document.getElementById('no-project-nudge');
              if (!nudgeEl) {
                nudgeEl = document.createElement('div');
                nudgeEl.id = 'no-project-nudge';
                nudgeEl.style.cssText = 'font-family:monospace;font-size:10px;color:var(--muted);margin-top:8px;padding:6px 8px;border:1px solid var(--border);border-radius:3px;background:var(--surface)';
                synthPanel.appendChild(nudgeEl);
              }
              nudgeEl.innerHTML = '\u25a1 Session saved without a project. Use the <em>Save to project</em> dropdown below to tag it retroactively.';
            }
          }
        }
      }
    }
  } catch(e) {
    if (e.name !== 'AbortError') {
      let msg = e.message;
      if (e.message === 'Load failed' || e.message === 'Failed to fetch') {
        msg = 'Connection lost — Marginalia may have stopped. Check the server.';
      } else if (e.message?.includes('timeout') || e.message?.includes('TimeoutError')) {
        msg = 'A model timed out — other responses may still be available above.';
      } else if (e.message?.includes('NetworkError') || e.message?.includes('network')) {
        msg = 'Network error — check your connection to the server.';
      }
      // Only show error if no responses have already rendered
      const hasResponses = document.querySelectorAll('.response-card:not(.loading)').length > 0;
      if (!hasResponses) {
        grid.innerHTML = '<div style="color:#c94242;font-family:monospace;font-size:12px">Error: ' + msg + '</div>';
      } else {
        // Append a small note rather than wiping existing responses
        const errNote = document.createElement('div');
        errNote.style.cssText = 'color:#c9a832;font-family:monospace;font-size:11px;margin-top:8px;padding:6px;background:var(--surface);border-radius:3px';
        errNote.textContent = 'Note: ' + msg;
        grid.appendChild(errNote);
      }
    }
    document.getElementById('cancel-btn').classList.remove('visible');
    document.getElementById('send-btn').disabled = false;
    activeReader = null;
  }
}


// ── References ────────────────────────────────────────────────────────────
// v1.8.33: edits made from inside the edit panel (Find ISBN, Use this DOI,
// Use this record, Enrich from DOI) mark the list stale; it reloads when the
// panel closes, so "recently edited" and filters see the change.
let _refsDirty = false;
function _utcStamp() { return new Date().toISOString().slice(0, 16).replace('T', ' ') + ' UTC'; }
const loadRefs = () => loadReferences();
async function loadReferences() {
  const res = await fetch('/api/references');
  allRefs = await res.json();
  document.getElementById('ref-count').textContent = allRefs.length + ' sources';
  renderRefs();
  if (!_doiNew.timer) { _doiNew.timer = setTimeout(checkNewDois, 1500); } checkHoldings();
  if (_auditShown) runLibraryAudit(true);   // v1.8.48: what you fixed leaves the audit list
  // Backfill audit flags on any refs written before v1.8.13 — fire-and-forget, reload when done
  if (allRefs.some(r => !r.audit_worst)) {
    fetch('/api/references/audit/backfill', { method: 'POST' })
      .then(r => r.json())
      .then(d => { if (d.updated > 0) loadReferences(); })
      .catch(() => {});
  }
}
// ── Source weight + activity (v1.8.30) ──────────────────────────────────────
// Weight = how much a source carries for a project (anchor / support /
// context), set only by you with the chip; with no project picked the chip
// sets your default for all projects. Activity = how often the library check
// sent it to the council (supplied) and whether your Writing cites it now.
// Use is a trace of attention, not a measure of importance.
let _activity = { scope: null, days: null, refs: {}, loading: false };
function _weightScope() {
  const s = (document.getElementById('ref-project-filter')?.value || '').trim();
  return (s && s !== '__none__') ? s : '';
}
function _activityDays() { return parseInt(document.getElementById('ref-activity-window')?.value || '0', 10); }   // default: all time
async function loadActivity() {
  const scope = _weightScope(), days = _activityDays();
  try {
    const d = await (await fetch('/api/activity?scope=' + encodeURIComponent(scope) + '&days=' + days)).json();
    _activity = { scope, days, refs: d.refs || {}, loading: false };
  } catch (e) { _activity = { scope, days, refs: {}, loading: false }; }
}
function _actCount(file) {
  const a = (_activity.refs || {})[file];
  return a ? (a.supplied || 0) + (a.cited || 0) : 0;
}
function _parseWeights(raw) {
  const out = {};
  String(raw || '').split(/[,;]/).forEach(p => {
    const i = p.indexOf('='); if (i < 0) return;
    const k = p.slice(0, i).trim(), v = p.slice(i + 1).trim().toLowerCase();
    if (k && ['anchor', 'support', 'context'].includes(v)) out[k] = v;
  });
  return out;
}
function _refWeight(ref, scope) { const d = _parseWeights(ref.weights); return d[scope || '*'] || d['*'] || ''; }
const _W_ORDER = ['', 'anchor', 'support', 'context'];
const _W_SAYS = '\n\nAnchor: the argument rests on it. Comes up first in prompts, and the models are told.'
  + '\nSupport: backs up a point you make. Comes up a little sooner, and the models are told.'
  + '\nContext: background. You could drop it and the argument would stand. Only a label: prompts treat it as if no weight were set.';
const _W_COLOR = { anchor: '#3d8b37', support: '#4285f4', context: '#888' };
function _weightChip(ref) {
  const el = document.createElement('span');
  const paint = () => {
    const scope = _weightScope();
    const d = _parseWeights(ref.weights);
    const own = d[scope || '*'] || '';
    const w = own || d['*'] || '';
    const fromDefault = !!scope && !own && !!w;
    el.textContent = w ? (w[0].toUpperCase() + ' ' + w + (fromDefault ? ' (default)' : '')) : '+ weight';
    el.style.cssText = 'font-family:monospace;font-size:9px;cursor:pointer;color:' + (w ? _W_COLOR[w] : 'var(--muted)');
    el.title = 'Source weight for ' + (scope ? 'project "' + scope + '"' : 'all projects (your default)') + ': ' + (w || 'not set')
      + '.' + _W_SAYS + '\n\nClick to cycle: anchor → support → context → none. Pick a project in the filter above to set a weight for that project only.'
      + '\nYour judgment only (no fixer or model sets it); separate from whether the source agrees or disagrees.';
  };
  paint();
  el.onclick = async (e) => {
    e.stopPropagation();
    const scope = _weightScope();
    const cur = _parseWeights(ref.weights)[scope || '*'] || '';
    const next = _W_ORDER[(_W_ORDER.indexOf(cur) + 1) % _W_ORDER.length];
    el.textContent = '…';
    try {
      const d = await (await fetch('/api/references/' + encodeURIComponent(ref._filename) + '/weight', {
        method: 'POST', headers: {'Content-Type': 'application/json'}, body: JSON.stringify({ scope, weight: next }) })).json();
      if (d.ok) { ref.weights = d.weights || ''; ref.last_edit = '[' + _utcStamp() + '] edited: weights'; }   // v1.8.33: sorts as just edited
    } catch (err) {}
    paint();
  };
  return el;
}
function _activityChip(ref) {
  const a = (_activity.refs || {})[ref._filename];
  if (!a || !(a.supplied || a.cited || a.matched)) return null;
  const el = document.createElement('span');
  el.style.cssText = 'font-family:monospace;font-size:9px;color:var(--muted)';
  const parts = [];
  if (a.supplied) parts.push(a.supplied + ' supplied');
  if (a.cited) parts.push('cited in ' + a.cited + ' writing' + (a.cited > 1 ? 's' : ''));
  if (!parts.length) parts.push('matched ' + a.matched + '\u00d7');
  el.textContent = '\u2191 ' + parts.join(' \u00b7 ');
  const days = _activity.days ? 'last ' + _activity.days + ' days' : 'all time';
  el.title = 'Activity ' + (_activity.scope ? 'in "' + _activity.scope + '"' : 'across all projects') + ', ' + days
    + ':\nsupplied = ticked and sent to the council by the library check (' + (a.supplied || 0) + ')'
    + '\nmatched = shown by the library check, not sent (' + (a.matched || 0) + ')'
    + '\ncited = your Writing files cite its key now (' + (a.cited || 0) + (a.cited_in ? ': ' + a.cited_in.join(', ') : '') + ')'
    + '\nUse is a trace of attention, not a measure of importance.';
  return el;
}

// ── Filter history ────────────────────────────────────────────────────────────
// Stores the last 3 unique filter combinations (search query + project +
// source type + reading status + sort) as reapply chips below the filter bar.
// recordFilterHistory() snapshots the current state (debounced 800ms);
// renderFilterHistory() draws the chip row; applyFilterHistory() restores one.
// Chips are session-only -- cleared on page reload.
let _filterHistory = [];
let _filterHistDebounceTimer = null;
function recordFilterHistoryDebounced() {
  clearTimeout(_filterHistDebounceTimer);
  _filterHistDebounceTimer = setTimeout(recordFilterHistory, 800);
}
function recordFilterHistory() {
  const q    = document.getElementById('ref-search')?.value?.trim() || '';
  const proj = document.getElementById('ref-project-filter')?.value || '';
  const state = { status: activeFilter, reading: activeReadingFilter, project: proj, search: q };
  // Don't record if it's just "all" with no search
  if (state.status === 'all' && state.reading === 'all' && !state.project && !state.search) return;
  // Don't duplicate last entry
  const last = _filterHistory[0];
  if (last && last.status === state.status && last.reading === state.reading &&
      last.project === state.project && last.search === state.search) return;
  // v1.8.58: "cul", "cult", "cultural": one search, not three
  if (last && state.search && last.search && last.status === state.status && last.reading === state.reading && last.project === state.project && (state.search.startsWith(last.search) || last.search.startsWith(state.search))) {
    if (state.search.length > last.search.length) { _filterHistory[0] = state; renderFilterHistory(); }
    return;
  }
  _filterHistory.unshift(state);
  if (_filterHistory.length > 3) _filterHistory.pop();
  renderFilterHistory();
}
function renderFilterHistory() {
  let el = document.getElementById('filter-history');
  if (!el) {
    el = document.createElement('div');
    el.id = 'filter-history';
    el.style.cssText = 'display:flex;gap:6px;flex-wrap:wrap;margin-bottom:6px';
    const filterPanel = document.querySelector('.filter-row[style*="margin:0"]');
    if (filterPanel) filterPanel.parentNode.insertBefore(el, filterPanel);
  }
  el.innerHTML = '';
  if (!_filterHistory.length) { el.style.display = 'none'; return; }
  el.style.display = 'flex';
  const label = document.createElement('span');
  label.style.cssText = 'font-family:monospace;font-size:9px;color:var(--muted);align-self:center;text-transform:uppercase;letter-spacing:.06em';
  label.textContent = 'Recent:';
  el.appendChild(label);
  _filterHistory.forEach(h => {
    const parts = [];
    if (h.status !== 'all') parts.push(h.status);
    if (h.reading !== 'all') parts.push(h.reading.replace('-', ' '));
    if (h.project) parts.push(h.project);
    if (h.search) parts.push(`"${h.search}"`);
    const chip = document.createElement('button');
    chip.className = 'filter-btn';
    chip.style.cssText = 'font-size:9px;padding:2px 7px;border-style:dashed';
    chip.textContent = parts.join(' · ') || 'all';
    chip.onclick = () => applyFilterHistory(h);
    el.appendChild(chip);
  });
}
function applyFilterHistory(h) {
  activeFilter = h.status;
  activeReadingFilter = h.reading;
  document.querySelectorAll('.filter-btn[data-filter]').forEach(b => b.classList.remove('active'));
  document.querySelectorAll('.filter-btn[data-reading]').forEach(b => b.classList.remove('active'));
  const sf = document.querySelector(`.filter-btn[data-filter="${h.status}"]`);
  if (sf) sf.classList.add('active');
  const rf = document.querySelector(`.filter-btn[data-reading="${h.reading}"]`);
  if (rf) rf.classList.add('active');
  const proj = document.getElementById('ref-project-filter');
  if (proj) proj.value = h.project;
  const search = document.getElementById('ref-search');
  if (search) search.value = h.search;
  renderRefs();
}

function filterRefs() { renderRefs(); }
let activeReadingFilter = 'all';
let activeAuditFilter  = 'all';
// v1.8.21: set by clicking the export banner; limits the library to the refs
// the pre-export check flagged. null = no export filter.
let exportFlagFilter = null;
function setFilter(btn) {
  document.querySelectorAll('.filter-btn[data-filter]').forEach(b => b.classList.remove('active'));
  btn.classList.add('active');
  activeFilter = btn.dataset.filter;
  renderRefs();
  recordFilterHistory();
}
function setReadingFilter(btn) {
  document.querySelectorAll('.filter-btn[data-reading]').forEach(b => b.classList.remove('active'));
  btn.classList.add('active');
  activeReadingFilter = btn.dataset.reading;
  renderRefs();
  recordFilterHistory();
}
// v1.8.56: one answer to "is anything wrong here?" for the audit buttons, the
// cards and Fix. "missing": real data the reference prints without (publisher,
// pages, editors). Keywords and a book's ISBN don't print, so they don't count.
function _auditLevel(r) {
  const rank = { critical: 3, warning: 2, noise: 1 }, a = String(r.audit_worst || '').trim(), p = String(r.apa_worst || '').replace(/^(info|missing)$/, ''), q = (r.dup_of || []).length ? 'warning' : '', w = [a, p, q].reduce((x, y) => (rank[y] || 0) > (rank[x] || 0) ? y : x);   // the APA check and duplicates count too
  return !a ? 'unscored' : w !== 'clean' ? w : r.apa_worst === 'missing' ? 'missing' : 'clean';
}
function _drawAuditCounts(c) {
  ['all', 'clean', 'missing', 'noise', 'warning', 'critical', 'unscored'].forEach(k => {
    const b = document.getElementById('audit-filter-' + k); if (!b) return;
    b.textContent = k + ' (' + c[k] + ')'; if (k === 'unscored' || k === 'noise') b.style.display = c[k] || activeAuditFilter === k ? '' : 'none';
  });
}
// DOIs not looked up before are checked against their titles once, in the background.
let _doiNew = { asked: false, timer: 0 };
async function checkNewDois() {
  const note = document.getElementById('audit-doi-note'); if (!note) return;
  const get = async () => (await fetch('/api/doi-check')).json();
  try {
    let d = await get();
    if (d.unseen && !d.running && !_doiNew.asked) { _doiNew.asked = true; d = await (await fetch('/api/doi-check', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ new_only: true }) })).json(); }
    clearTimeout(_doiNew.timer);
    if (d.running) { note.textContent = 'checking DOIs against titles: ' + d.done + ' of ' + d.total; _doiNew.was = true; _doiNew.timer = setTimeout(checkNewDois, 3000); return; }
    note.textContent = d.failed ? d.failed + (d.failed === 1 ? ' DOI' : ' DOIs') + ' not checked: no answer. Audit tools, Check my DOIs tries again' : '';
    if (_doiNew.was) { _doiNew.was = false; await loadReferences(); }
  } catch (e) {}
}
function setAuditFilter(btn) {
  document.querySelectorAll('.filter-btn[data-audit]').forEach(b => b.classList.remove('active'));
  btn.classList.add('active');
  activeAuditFilter = btn.dataset.audit;
  renderRefs();
  recordFilterHistory();
}
// v1.8.33: say when anything narrows the list.
function _renderFiltersOn(shown, f) {
  const list = document.getElementById('ref-list');
  if (!list) return;
  let bar = document.getElementById('ref-filters-on');
  if (!bar) {
    bar = document.createElement('div'); bar.id = 'ref-filters-on';
    bar.style.cssText = 'font-family:monospace;font-size:10px;color:#c9a832;margin:0 0 6px';
    list.parentNode.insertBefore(bar, list);
  }
  const label = (sel) => { const b = document.querySelector(sel); return b ? b.textContent.trim() : ''; };
  const on = [];
  if (activeFilter !== 'all') on.push('status: ' + (label('.filter-btn[data-filter="' + activeFilter + '"]') || activeFilter));
  if (activeReadingFilter !== 'all') on.push(label('.filter-btn[data-reading="' + activeReadingFilter + '"]') || activeReadingFilter);
  if (activeAuditFilter !== 'all') on.push('audit: ' + (label('.filter-btn[data-audit="' + activeAuditFilter + '"]') || activeAuditFilter));
  if (f.q) on.push('search "' + f.q + '"');
  if (f.slug) on.push('project: ' + (f.slug === '__none__' ? 'none' : f.slug));
  if (f.addedFrom || f.addedTo) on.push('added ' + (f.addedFrom || '…') + ' to ' + (f.addedTo || '…'));
  if (exportFlagFilter) on.push('export flags');
  const wf = document.getElementById('ref-weight-filter')?.value || '';
  if (wf) on.push('weight: ' + wf);
  bar.innerHTML = '';
  if (!on.length) { bar.style.display = 'none'; return; }
  bar.style.display = '';
  bar.appendChild(document.createTextNode('Showing ' + shown + ' of ' + allRefs.length + ' · filters on: ' + on.join(', ') + ' · '));
  const a = document.createElement('a'); a.href = '#'; a.textContent = 'clear all';
  a.onclick = (e) => { e.preventDefault(); resetAllRefFilters(); };
  bar.appendChild(a);
}
function resetAllRefFilters() {
  // Hard reset all filter state — recovers from any stuck/corrupt filter combination
  activeFilter = 'all';
  activeReadingFilter = 'all';
  activeAuditFilter = 'all';
  exportFlagFilter = null;
  document.getElementById('export-flag-chip')?.remove();
  const _wf = document.getElementById('ref-weight-filter'); if (_wf) _wf.value = '';
  document.querySelectorAll('.filter-btn[data-filter]').forEach(b => b.classList.remove('active'));
  document.querySelectorAll('.filter-btn[data-reading]').forEach(b => b.classList.remove('active'));
  document.querySelectorAll('.filter-btn[data-audit]').forEach(b => b.classList.remove('active'));
  const allBtn = document.getElementById('filter-all');
  const readingAllBtn = document.getElementById('reading-all');
  const auditAllBtn = document.getElementById('audit-filter-all');
  if (allBtn) allBtn.classList.add('active');
  if (readingAllBtn) readingAllBtn.classList.add('active');
  if (auditAllBtn) auditAllBtn.classList.add('active');
  document.getElementById('ref-search').value = '';
  const projFilter = document.getElementById('ref-project-filter');
  if (projFilter) projFilter.value = '';
  const addedFrom = document.getElementById('ref-added-from');
  if (addedFrom) addedFrom.value = '';
  const addedTo = document.getElementById('ref-added-to');
  if (addedTo) addedTo.value = '';
  renderRefs();
}
function setReadingStatus(btn) {
  document.querySelectorAll('.reading-status-btn').forEach(b => {
    b.classList.remove('active');
    b.style.background = 'var(--bg)';
    b.style.color      = 'var(--text)';
  });
  btn.classList.add('active');
  btn.style.background = 'var(--accent)';
  btn.style.color      = '#fff';
}

// ── v1.8.45: archived projects and writing ───────────────────────────────────
// A picker (where something new will go) lists live ones, plus whatever is
// already picked. A filter (what to look at) lists archived ones too, last.
// seeds: archive
const _slugOf = x => x.slug || x.name || (x._filename || '').replace('.md', '');
const _known = { project: new Map(), writing: new Map() };   // slug -> {label, archived}
function _remember(kind, items) { _known[kind] = new Map((items || []).map(x => [_slugOf(x), { label: x.label || x.title || _slugOf(x), archived: !!x.archived }])); }
const _archivedLabel = (kind, slug) => { const k = _known[kind].get(slug); return k && k.archived ? k.label + ' (archived)' : ''; };
function _opt(v, t) { const o = document.createElement('option'); o.value = v; o.textContent = t; return o; }
function _fillPicker(sel, items, first, keep, text) {
  sel.innerHTML = ''; sel.appendChild(_opt('', first)); text = text || (x => x.label || x.title || _slugOf(x));
  items.forEach(x => { const slug = _slugOf(x); if (!x.archived) sel.appendChild(_opt(slug, text(x))); else if (keep && slug === keep) sel.appendChild(_opt(slug, text(x) + ' (archived)')); });
  sel.value = keep || ''; if (sel.selectedIndex < 0) sel.value = '';
}
function _fillFilter(sel, items, first, text) {
  const current = sel.value; sel.innerHTML = ''; first.forEach(f => sel.appendChild(_opt(f[0], f[1]))); text = text || (x => x.label || x.title || _slugOf(x));
  items.filter(x => !x.archived).forEach(x => sel.appendChild(_opt(_slugOf(x), text(x))));
  const old = items.filter(x => x.archived);
  if (old.length) { const g = document.createElement('optgroup'); g.label = 'Archived'; old.forEach(x => g.appendChild(_opt(_slugOf(x), text(x)))); sel.appendChild(g); }
  sel.value = current; if (sel.selectedIndex < 0) sel.value = '';
}

function populateRefProjectFilter(projects) {
  const sel = document.getElementById('ref-project-filter');
  if (sel) _fillFilter(sel, projects, [['', 'All projects'], ['__none__', 'No project assigned']], p => (p.label || _slugOf(p)) + ' — ' + _slugOf(p));
}

function populateIngestProjectSelect(projects) {
  const sel = document.getElementById('ingest-project-select');
  if (sel) _fillPicker(sel, projects, 'No project', sel.value);
}

// ── updateFilterLabels ────────────────────────────────────────────────────────
// Recount refs by verification status and reading status, then update the
// filter chip text (e.g. "verified (42)") and the reading-filter row counts.
function updateFilterLabels() {
  const counts = { all: allRefs.length, verified: 0, located: 0, surfaced: 0, imported: 0 };
  const readingCounts = { unread: 0, skimmed: 0, read: 0, 'deeply-read': 0, 'needs-review': 0, 'has-link': 0, 'secondary': 0, 'no-keywords': 0 };
  allRefs.forEach(r => {
    const s = r.verification_status || 'surfaced';
    if (counts[s] !== undefined) counts[s]++;
    const rs = r.reading_status || 'unread';
    if (readingCounts[rs] !== undefined) readingCounts[rs]++;
    if (r.needs_review === 'true' || r.needs_review === true) readingCounts['needs-review']++;
    if (r.url_doi && r.url_doi.trim() && r.url_doi.trim().toLowerCase() !== 'none') readingCounts['has-link']++;
    if (String(r.secondary_citation || '').toLowerCase() === 'true') readingCounts['secondary']++;
    if (!(r.keywords || '').trim() || r.keywords_junk) readingCounts['no-keywords']++;
  });
  const btn_all = document.getElementById('filter-all');
  if (btn_all) btn_all.textContent = 'all (' + counts.all + ')';
  ['verified','located','surfaced','imported'].forEach(s => {
    const btn = document.getElementById('filter-' + s);
    if (!btn) return;
    btn.textContent = s + (counts[s] ? ' (' + counts[s] + ')' : '');
  });
  // Reading filter counts
  const readingMap = { 'unread': 'reading-unread', 'skimmed': 'reading-skimmed', 'read': 'reading-read', 'deeply-read': 'reading-deeply', 'needs-review': 'reading-needs-review', 'has-link': 'reading-has-link', 'secondary': 'reading-secondary', 'no-keywords': 'reading-no-keywords' };
  Object.entries(readingMap).forEach(([key, id]) => {
    const btn = document.getElementById(id);
    if (!btn) return;
    const label = key === 'needs-review' ? '⚠ needs review' : key === 'deeply-read' ? 'deeply read' : key === 'has-link' ? '🔗 has link' : key === 'secondary' ? '↪ secondary' : key === 'no-keywords' ? '∅ no keywords' : key;
    btn.textContent = label + (readingCounts[key] ? ' (' + readingCounts[key] + ')' : '');
  });
}

// ── renderRefs ────────────────────────────────────────────────────────────────
// Renders the filtered, sorted reference list into #ref-list.
// Each ref card is a <div class="ref-card"> with:
//   - header row: title (linked), year, audit severity badge
//   - authors line
//   - enriched bib fields (journal, volume, pages, publisher) when present
//   - DOI/URL button when url_doi is populated and not "None"
//   - action buttons: Edit, Annotate, DOI link
//   - footer: reading status chip + verification badge
// Applies active filters (search, project, source type, reading status,
// audit flag) and sort order, then updates filter chip counts and the
// filter-history row.
// Called by: loadReferences(), setFilter(), resetAllRefFilters(), search input.
function renderRefs() {
  const q       = document.getElementById('ref-search').value.toLowerCase();
  const slug    = (document.getElementById('ref-project-filter')?.value || '').trim();
  const addedFrom = (document.getElementById('ref-added-from')?.value || '').trim();
  const addedTo   = (document.getElementById('ref-added-to')?.value   || '').trim();
  const list    = document.getElementById('ref-list');
  list.innerHTML = '';

  const auditCounts = { all: 0, clean: 0, missing: 0, noise: 0, warning: 0, critical: 0, unscored: 0 };
  const filtered = allRefs.filter(r => {
    const matchFilter  = activeFilter === 'all' || r.verification_status === activeFilter;
    const searchFields = [r.url_doi, r.isbn, r.oclc, r.eric_id, (r.core_id || {}).value, r.export_key, r.cite_key_aliases, r.title, r.authors, r.keywords, r.annotation, r.user_notes,
      (r.keywords_list || []).join(' ')];
    const num = /\d/.test(q) && /^[\dx\s-]{6,}$/i.test(q) ? q.replace(/[\s-]/g, '') : '';   // v1.8.58: a number, however it is spaced
    const matchSearch  = !q || searchFields.some(f => f && String(f).toLowerCase().includes(q)) || (num && [r.isbn, r.oclc].some(f => f && String(f).toLowerCase().replace(/-/g, '').includes(num)));
    const matchProject = !slug ? true
      : slug === '__none__' ? !(r.conn_list || []).some(line => line.trim().length > 0)
      : (r.conn_list || []).some(line => line.split('|')[0].trim() === slug);
    // Import date range filter — created_at is ISO8601; date-only prefix comparison works lexicographically
    const refAdded  = (r.created_at || '').slice(0, 10); // 'YYYY-MM-DD'
    const matchAdded = (!addedFrom || refAdded >= addedFrom) && (!addedTo || refAdded <= addedTo);
    // Reading filter: 'needs-review' matches needs_review=true OR (unread AND imported)
    let matchReading = true;
    if (activeReadingFilter !== 'all') {
      if (activeReadingFilter === 'needs-review') {
        matchReading = r.needs_review === 'true' || r.needs_review === true ||
          ((r.reading_status === 'unread' || !r.reading_status) && r.verification_status === 'imported');
      } else if (activeReadingFilter === 'has-link') {
        matchReading = !!(r.url_doi && r.url_doi.trim() && r.url_doi.trim().toLowerCase() !== 'none');
      } else if (activeReadingFilter === 'no-keywords') {
        matchReading = !(r.keywords || '').trim() || !!r.keywords_junk;
      } else if (activeReadingFilter === 'secondary') {
        matchReading = String(r.secondary_citation || '').toLowerCase() === 'true';
      } else {
        matchReading = (r.reading_status || 'unread') === activeReadingFilter;
      }
    }
    // Audit filter — uses audit_worst field written at save time
    let matchAudit = true;
    if (activeAuditFilter !== 'all') {
      matchAudit = _auditLevel(r) === activeAuditFilter;
    }
    const matchExport = !exportFlagFilter || exportFlagFilter.has(r._filename);
    // v1.8.30: source weight and activity (scope = the project picked above)
    let matchWeight = true;
    const wf = document.getElementById('ref-weight-filter')?.value || '';
    if (wf) {
      const w = _refWeight(r, _weightScope());
      const act = _actCount(r._filename);
      matchWeight = wf === 'none' ? !w
        : wf === 'anchor-quiet' ? (w === 'anchor' && act === 0)
        : wf === 'context-busy' ? (w === 'context' && act >= 3)
        : w === wf;
    }
    const rest = matchFilter && matchSearch && matchProject && matchAdded && matchReading && matchExport && matchWeight;
    if (rest) { auditCounts.all++; auditCounts[_auditLevel(r)]++; }   // what each audit button would show
    return rest && matchAudit;
  });
  if (_activity.scope !== _weightScope() || _activity.days !== _activityDays()) {
    if (!_activity.loading) { _activity.loading = true; loadActivity().then(() => renderRefs()); }
  }

  // Sort
  const sortMode = document.getElementById('ref-sort')?.value || 'alpha';
  if (sortMode === 'alpha') {
    filtered.sort((a, b) => (a.title || '').localeCompare(b.title || ''));
  } else if (sortMode === 'recent') {
    filtered.sort((a, b) => (b.last_edit || '').localeCompare(a.last_edit || ''));
  } else if (sortMode === 'year-desc') {
    filtered.sort((a, b) => (parseInt(b.year) || 0) - (parseInt(a.year) || 0));
  } else if (sortMode === 'year-asc') {
    filtered.sort((a, b) => (parseInt(a.year) || 0) - (parseInt(b.year) || 0));
  } else if (sortMode === 'added') {
    filtered.sort((a, b) => (b.created_at || '').localeCompare(a.created_at || ''));
  } else if (sortMode === 'action') {
    filtered.sort((a, b) => _actCount(b._filename) - _actCount(a._filename) || (a.title || '').localeCompare(b.title || ''));
  }

  document.getElementById('ref-count').textContent = filtered.length + ' of ' + allRefs.length + ' sources';
  _renderFiltersOn(filtered.length, { q, slug, addedFrom, addedTo });
  _drawAuditCounts(auditCounts); window._shownRefs = filtered; updateFixShownBtn();
  if (!filtered.length) {
    list.innerHTML = '<div style="text-align:center;padding:40px;color:var(--muted);font-family:monospace;font-size:12px">No references match</div>';
    return;
  }
  filtered.forEach(ref => {
    const status = ref.verification_status || 'surfaced';
    const color  = STATUS_COLORS[status] || '#888';
    const card   = document.createElement('div');
    card.className = 'ref-card';
    card.dataset.filename = ref._filename || '';
    card.style.borderLeftColor = color;

    // Identity row
    const topRow = document.createElement('div');
    topRow.style.cssText = 'display:flex;justify-content:space-between;align-items:flex-start;gap:12px';
    const left = document.createElement('div');
    left.style.cssText = 'flex:1;min-width:0';
    const authorEl = document.createElement('div');
    authorEl.className = 'ref-author';
    const _who = { ...ref, ...(ref.tidied || {}) }, _eds = String(_who.authors_are_editors || '') === 'true' ? (/;/.test(_who.authors || '') ? ' (Eds.)' : ' (Ed.)') : '';
    authorEl.textContent = (_who.authors || '') + _eds + ' (' + (ref.year || '') + ')';
    const titleEl = document.createElement('div');
    titleEl.className = 'ref-title';
    titleEl.textContent = (ref.title || '').replace(/<[^>]+>/g, '');
    left.appendChild(authorEl);
    left.appendChild(titleEl);
    // v1.8.22: the cite key exactly as the exports write it; click to copy.
    if (ref.export_key) {
      const keyEl = document.createElement('div');
      keyEl.className = 'ref-cite-key';
      keyEl.style.cssText = 'font-family:monospace;font-size:10px;color:var(--muted);margin-top:3px;cursor:copy;user-select:all';
      let label = '@' + ref.export_key;
      let tip = 'Cite key as exported to Zettlr/Pandoc — click to copy';
      if (ref.export_key_source === 'filename') {
        // Normal case for most of the library: no stored key, the file name is the key.
        tip += '. Taken from the file name (no stored key); stable, since files are never renamed.';
      } else if (ref.export_key_differs) {
        tip += '. Stored as ' + (ref.cite_key || '') + '; folded to ASCII on export.';
      }
      // v1.8.23: a secondary ref is not exported; copy the APA "as cited in" form instead
      let copyText = ref.export_key;
      if (String(ref.secondary_citation || '').toLowerCase() === 'true') {
        const apa = apaAsCitedIn(ref);
        if (apa) { copyText = apa; label = apa; tip = 'Secondary citation — not in the export. Click to copy the APA "as cited in" form for Zettlr.'; }
        else { label = '@' + ref.export_key + '  (secondary — set cited via to copy the APA form)'; }
      }
      keyEl.textContent = label;
      keyEl.title = tip;
      keyEl.onclick = (e) => { e.stopPropagation(); copyCiteKey(copyText, keyEl); };
      left.appendChild(keyEl);
      // v1.8.27: copy the APA reference (preview; Zettlr's citeproc is the authority)
      const apaBtn = document.createElement('span');
      apaBtn.textContent = ' · copy APA';
      apaBtn.style.cssText = 'font-family:monospace;font-size:9px;color:var(--muted);cursor:pointer;margin-left:4px';
      apaBtn.title = 'Copy this reference in APA 7 (preview; Zettlr formats the final reference list)';
      apaBtn.onclick = (e) => { e.stopPropagation(); _copyRich(_citeAPA(ref), apaBtn); };
      keyEl.insertAdjacentElement('afterend', apaBtn);
      // v1.8.26: keys of refs merged into this one still export (aliases)
      if (String(ref.cite_key_aliases || '').trim()) {
        const al = document.createElement('div');
        al.style.cssText = 'font-family:monospace;font-size:9px;color:var(--muted)';
        al.textContent = 'also exports as: ' + String(ref.cite_key_aliases).split(/[,\s]+/).filter(Boolean).map(k => '@' + k).join(', ');
        al.title = 'Keys of references merged into this one. Documents that cite them still resolve.';
        left.appendChild(al);
      }
    }
    const badgeGroup = document.createElement('div');
    badgeGroup.style.cssText = 'display:flex;flex-direction:column;align-items:flex-end;gap:3px;flex-shrink:0';
    const statusBadge = document.createElement('span');
    statusBadge.className = 'ref-status-badge status-' + status;
    statusBadge.textContent = status;
    statusBadge.title = 'Click to change verification status';
    statusBadge.style.cssText = 'cursor:pointer';
    statusBadge.onclick = () => cycleRefStatus(ref._filename || '', statusBadge);
    badgeGroup.appendChild(statusBadge);
    // Reading status indicator
    const rs = ref.reading_status || 'unread';
    const RS_COLORS = { 'unread': 'var(--muted)', 'skimmed': '#c9a832', 'read': '#4285f4', 'deeply-read': '#3d8b37' };
    const rsEl = document.createElement('span');
    rsEl.style.cssText = `font-family:monospace;font-size:9px;color:${RS_COLORS[rs] || 'var(--muted)'};text-transform:uppercase;letter-spacing:.05em`;
    rsEl.textContent = rs === 'deeply-read' ? 'deeply read' : rs;
    badgeGroup.appendChild(rsEl);
    // Needs review warning
    if (ref.needs_review === 'true' || ref.needs_review === true) {
      const nrEl = document.createElement('span');
      nrEl.style.cssText = 'font-family:monospace;font-size:9px;color:#c9a832';
      nrEl.textContent = '⚠ review';
      nrEl.title = 'This reference needs review — check annotation and reading status';
      badgeGroup.appendChild(nrEl);
    }
    // v1.8.21: secondary citation badge
    if (String(ref.secondary_citation || '').toLowerCase() === 'true') {
      const secEl = document.createElement('span');
      secEl.style.cssText = 'font-family:monospace;font-size:9px;color:#8e6bb8';
      secEl.textContent = '↪ secondary';
      secEl.title = 'Not read directly' + (ref.cited_via ? ' — cited via ' + ref.cited_via : ' — no cited_via set');
      badgeGroup.appendChild(secEl);
    }
    // v1.8.30: source weight chip (yours only) and activity chip
    badgeGroup.appendChild(_weightChip(ref));
    const actEl = _activityChip(ref);
    if (actEl) badgeGroup.appendChild(actEl);
    // Audit badge
    let cardAuditReasons = null;
    const aw = ['clean', 'missing', 'unscored'].includes(_auditLevel(ref)) ? '' : _auditLevel(ref);
    if (aw) {
      const AUDIT_COLORS = { critical: '#c0392b', warning: '#c9a832', noise: '#888' };
      const awEl = document.createElement('span');
      awEl.style.cssText = `font-family:monospace;font-size:9px;color:${AUDIT_COLORS[aw] || '#888'};cursor:pointer`;
      awEl.textContent = aw === 'critical' ? '✖ ' + aw : '◆ ' + aw;
      // Build tooltip from audit_issues if present
      let awIssues = [];
      try { awIssues = JSON.parse(ref.audit_issues || '[]'); } catch(e) {}
      awIssues = awIssues.concat((ref.dup_of || []).map(x => ({ field: 'library', severity: 'warning', reason: x })));
      awEl.title = awIssues.length
        ? awIssues.map(i => i.field + ': ' + i.reason).join('\n')
        : 'Audit: ' + aw;
      awEl.onclick = (e) => { e.stopPropagation(); setAuditFilter(document.getElementById('audit-filter-' + aw)); };
      badgeGroup.appendChild(awEl);
      // v1.8.22 patch: reasons shown on the card, not only in a hover tooltip
      // (no hover on a tablet). Critical and warning only; info stays quiet.
      const shown = awIssues.filter(i => i.severity === 'critical' || i.severity === 'warning');
      if (shown.length) {
        cardAuditReasons = document.createElement('div');
        cardAuditReasons.style.cssText = 'font-family:monospace;font-size:9px;color:' + (AUDIT_COLORS[aw] || '#888') + ';margin-top:4px;line-height:1.5';
        const short = r => r.replace(/^review: /, '').split(' — ')[0];
        cardAuditReasons.textContent = '◆ ' + shown.slice(0, 3).map(i => short(i.reason)).join(' · ') + (shown.length > 3 ? ' · +' + (shown.length - 3) + ' more (hover the badge)' : '');
        if (shown.some(i => /^no identifier/.test(i.reason))) {   // v1.8.52: was only on the audit list
          const nb = _el('button', 'font-size:9px;padding:0 5px;margin-left:6px', 'None exists'); nb.className = 'ref-action'; nb.title = 'Records that this work has no DOI, ISBN or other number. The warning stops'; nb.onclick = e => { e.stopPropagation(); markNoId(ref._filename, nb); }; cardAuditReasons.appendChild(nb);
        }
      }
    }
    // v1.8.31: APA 7 chip. Quiet (grey) until a Writing file cites the ref,
    // then amber (missing or capitalization) or red (prints wrong).
    let cardApaReasons = null;
    const apa = Array.isArray(ref.apa) ? ref.apa : [];
    if (apa.length) {
      const APA_COLORS = { critical: '#c0392b', warning: '#c9a832', info: '#888' };
      const lvl = ref.apa_worst || 'info';
      const apEl = document.createElement('span');
      apEl.style.cssText = `font-family:monospace;font-size:9px;color:${APA_COLORS[lvl] || '#888'};cursor:help`;
      const cited = (ref.cited_in || []).length;
      apEl.textContent = 'APA ' + apa.length + (cited ? ' · cited' : '');
      apEl.title = (cited ? 'Cited in: ' + ref.cited_in.join(', ') + '\n' : 'Not cited in any Writing file yet — these become warnings once it is.\n')
                 + apa.map(i => '• ' + i.reason).join('\n');
      badgeGroup.appendChild(apEl);
      if (cited && (lvl === 'warning' || lvl === 'critical')) {
        cardApaReasons = document.createElement('div');
        cardApaReasons.style.cssText = 'font-family:monospace;font-size:9px;color:' + (APA_COLORS[lvl] || '#888') + ';margin-top:4px;line-height:1.5';
        const short = r => r.split(' — ')[0].replace(/^prints in sentence case: /, 'prints as: ');
        cardApaReasons.textContent = 'APA · ' + apa.slice(0, 2).map(i => short(i.reason)).join(' · ') + (apa.length > 2 ? ' · +' + (apa.length - 2) + ' more' : '');
      }
    }
    const gone = apa.filter(i => i.cls === 'missing');   // v1.8.59: the card says what is missing
    if (gone.length && !cardApaReasons) {
      cardApaReasons = _el('div', 'font-family:monospace;font-size:10px;color:#4285f4;margin-top:4px;line-height:1.7', '\u25cb Missing: ');
      gone.forEach((i, n) => {
        cardApaReasons.appendChild(document.createTextNode((n ? ' \u00b7 ' : '') + i.reason.replace(/^(book|journal article|chapter|conference item|presentation|report) (with no|missing) /, '').replace(/^no /, '') + ' '));
        const b = _el('button', 'font-size:9px;padding:0 5px', 'There is none'); b.className = 'ref-action'; b.title = 'This work doesn\u2019t have it. Not counted again'; b.onclick = e => { e.stopPropagation(); apaNone(ref._filename, i.field, b); }; cardApaReasons.appendChild(b);
      });
    }
    topRow.appendChild(left);
    if (cardAuditReasons) left.appendChild(cardAuditReasons);
    if (cardApaReasons) left.appendChild(cardApaReasons);
    topRow.appendChild(badgeGroup);
    card.appendChild(topRow);

    // Tags + connections
    const tagsList = (ref.keywords || '').split(',').map(t => t.trim()).filter(Boolean);
    const connList = ref.conn_list || [];
    if (tagsList.length || connList.length) {
      const tagRow = document.createElement('div');
      tagRow.className = 'ref-tags';
      tagsList.forEach(t => {
        const chip = document.createElement('span');
        chip.className = 'tag';
        chip.style.cssText = 'background:var(--accent)22;color:var(--accent);border:1px solid var(--accent)44';
        chip.textContent = t;
        tagRow.appendChild(chip);
      });
      connList.forEach(c => {
        const name = c.split('|')[0].trim();
        const chip = document.createElement('span');
        chip.className = 'tag';
        chip.title = c;
        chip.style.cssText = 'background:#4285f411;color:#4285f4;border:1px solid #4285f433;font-size:10px';
        chip.textContent = '⬡ ' + name;
        tagRow.appendChild(chip);
      });
      card.appendChild(tagRow);
    }

    // Actions
    const actions = document.createElement('div');
    actions.className = 'ref-actions';
    const launchBtn = document.createElement('button');
    launchBtn.className = 'ref-action';
    launchBtn.innerHTML = 'Launch Prompt &#8594;';
    launchBtn.onclick = () => launchPromptFromRef(ref._filename || '');
    const viewBtn = document.createElement('button');
    viewBtn.className = 'ref-action';
    viewBtn.textContent = 'View';
    viewBtn.onclick = () => openRefView(ref);
    const annotateBtn = document.createElement('button');
    annotateBtn.className = 'ref-action';
    annotateBtn.innerHTML = '&#9670; Annotate';
    annotateBtn.onclick = function() { openEditModal(ref, true); };
    const editBtn = document.createElement('button');
    editBtn.className = 'ref-action';
    editBtn.textContent = 'Edit';
    editBtn.onclick = () => openEditModal(ref);
    const deleteBtn = document.createElement('button');
    deleteBtn.className = 'ref-action ref-action-danger';
    deleteBtn.textContent = '\u2715 Delete';
    deleteBtn.onclick = () => deleteRef(ref._filename || '', deleteBtn);
    actions.appendChild(launchBtn);
    actions.appendChild(viewBtn);
    actions.appendChild(annotateBtn);
    // v1.8.27: the attached PDF
    if (ref.pdf_file) {
      const pdfA = document.createElement('a');
      pdfA.className = 'ref-action'; pdfA.textContent = '📄 PDF';
      pdfA.href = '/api/attachments/' + encodeURIComponent(ref.pdf_file); pdfA.target = '_blank'; pdfA.rel = 'noopener';
      actions.appendChild(pdfA);
    }
    // v1.8.24: Fix proposes changes for this ref's audit issues; saves nothing by itself
    if (_refNeedsFix(ref)) {
      const fixBtn = document.createElement('button');
      fixBtn.className = 'ref-action';
      fixBtn.textContent = '🔧 Fix';
      fixBtn.title = 'Propose fixes for this reference (sources and cleanups). Nothing is saved until you apply.';
      fixBtn.onclick = () => openFix(ref._filename || '');
      actions.appendChild(fixBtn);
    }
    // DOI/URL button — only shown when url_doi is populated and not literal "None"
    if (ref.url_doi && ref.url_doi.trim() && ref.url_doi.trim().toLowerCase() !== 'none') {
      const doi = ref.url_doi.trim();
      const isDoi = doi.startsWith('10.') || doi.includes('doi.org');
      const linkBtn = document.createElement('a');
      linkBtn.className = 'ref-action';
      linkBtn.textContent = isDoi ? 'DOI' : (/hdl\.handle\.net\//i.test(doi) ? 'HDL' : /\/(?:files\.)?eric\.ed\.gov\//i.test(doi) ? 'ERIC' : /^(arXiv|PubMed|PubMed Central|JSTOR)$/.test((ref.core_id || {}).kind) ? ref.core_id.kind : 'URL');
      linkBtn.href = isDoi && !doi.startsWith('http') ? 'https://doi.org/' + doi : doi;
      linkBtn.target = '_blank';
      linkBtn.rel = 'noopener noreferrer';
      linkBtn.style.cssText = 'text-decoration:none;color:var(--accent)';
      actions.appendChild(linkBtn);
    } else if ((ref.core_id || {}).url) {   // v1.8.49: known by its ISBN or ERIC number
      const a = _el('a', 'text-decoration:none;color:var(--accent)', ref.core_id.kind); a.className = 'ref-action'; a.href = ref.core_id.url; a.target = '_blank'; a.rel = 'noopener noreferrer'; a.title = ref.core_id.value; actions.appendChild(a);
    }
    actions.appendChild(editBtn);
    actions.appendChild(deleteBtn);
    card.appendChild(actions);

    // Details
    const hasDetails = (ref.keywords_list && ref.keywords_list.length) ||
                       ref.annotation || ref.user_notes || ref.argument_connection || ref.imported_notes ||
                       (ref.source_passages || []).length;
    if (hasDetails) {
      const sep = document.createElement('hr');
      sep.style.cssText = 'border:none;border-top:1px solid var(--border);margin:10px 0 8px';
      card.appendChild(sep);
    }
    if (ref.keywords_list && ref.keywords_list.length) {
      const label = document.createElement('div');
      label.style.cssText = 'font-size:10px;font-family:monospace;text-transform:uppercase;letter-spacing:.08em;color:var(--muted);margin-bottom:4px';
      label.textContent = 'Keywords';
      const el = document.createElement('div');
      el.style.cssText = 'font-size:12px;color:var(--muted);line-height:1.6;margin-bottom:6px';
      const visible = ref.keywords_list.slice(0, 2);
      const rest    = ref.keywords_list.slice(2);
      el.textContent = visible.join(' · ') + (rest.length ? ' +' + rest.length + ' more' : '');
      el.title = ref.keywords_list.join('\n');
      card.appendChild(label); card.appendChild(el);
    }
    if (ref.annotation) {
      const label = document.createElement('div');
      label.style.cssText = 'font-size:10px;font-family:monospace;text-transform:uppercase;letter-spacing:.08em;color:var(--muted);margin-bottom:4px';
      label.textContent = 'AI Annotation';
      const el = document.createElement('div');
      el.className = 'ref-annotation-preview';
      el.textContent = ref.annotation.length > 300 ? ref.annotation.slice(0, 300) + '\u2026' : ref.annotation;
      card.appendChild(label); card.appendChild(el);
    }
    if (ref.user_notes) {
      const label = document.createElement('div');
      label.style.cssText = 'font-size:10px;font-family:monospace;text-transform:uppercase;letter-spacing:.08em;color:var(--muted);margin:8px 0 4px';
      label.textContent = 'Your Annotation';
      const el = document.createElement('div');
      el.className = 'ref-annotation-preview';
      el.textContent = ref.user_notes.length > 300 ? ref.user_notes.slice(0, 300) + '\u2026' : ref.user_notes;
      card.appendChild(label); card.appendChild(el);
    }
    if (ref.argument_connection) {
      const label = document.createElement('div');
      label.style.cssText = 'font-size:10px;font-family:monospace;text-transform:uppercase;letter-spacing:.08em;color:var(--muted);margin:8px 0 4px';
      label.textContent = 'Argument Connection (older field \u2014 \uD83D\uDD27 Fix moves it)';
      const el = document.createElement('div');
      el.className = 'ref-argument-preview';
      el.textContent = ref.argument_connection.length > 200 ? ref.argument_connection.slice(0, 200) + '\u2026' : ref.argument_connection;
      card.appendChild(label); card.appendChild(el);
    }
    if (ref.imported_notes) {   // v1.8.36: came in with an import, not your words
      const label = document.createElement('div');
      label.style.cssText = 'font-size:10px;font-family:monospace;text-transform:uppercase;letter-spacing:.08em;color:var(--muted);margin:8px 0 4px';
      label.textContent = 'Imported notes (not your words)';
      const el = document.createElement('div');
      el.className = 'ref-annotation-preview';
      el.style.color = 'var(--muted)';
      el.textContent = ref.imported_notes.length > 200 ? ref.imported_notes.slice(0, 200) + '\u2026' : ref.imported_notes;
      card.appendChild(label); card.appendChild(el);
    }
    _renderCopiedPassages(ref, card, 200);
    _renderRefConnections(ref, card);

    // Enriched bibliographic fields (journal, volume, issue, pages, publisher)
    const bibParts = [];
    if (ref.journal) bibParts.push(ref.journal);
    if (ref.volume)  bibParts.push('vol. ' + ref.volume);
    if (ref.issue)   bibParts.push((ref.source_type === 'report' ? 'report no. ' : 'no. ') + ref.issue);
    if (ref.genre)   bibParts.push(ref.genre);
    if (ref.pages)   bibParts.push('pp. ' + ref.pages);
    if (bibParts.length) {
      const bibEl = document.createElement('div');
      bibEl.style.cssText = 'font-size:11px;font-family:monospace;color:var(--muted);margin-top:5px;line-height:1.5';
      bibEl.textContent = bibParts.join(' · ');
      if (ref.publisher) bibEl.textContent += ' — ' + ref.publisher;
      card.appendChild(bibEl);
    }

    // v1.8.21: cited via → link to the ref that was actually read
    if (ref.cited_via) {
      const viaEl = document.createElement('div');
      viaEl.style.cssText = 'font-size:11px;font-family:monospace;color:var(--muted);margin-top:5px';
      viaEl.textContent = 'cited via ';
      const viaLink = document.createElement('a');
      viaLink.href = '#';
      viaLink.textContent = ref.cited_via;
      viaLink.style.color = '#8e6bb8';
      viaLink.onclick = (e) => { e.preventDefault(); e.stopPropagation(); jumpToCiteKey(ref.cited_via); };
      viaEl.appendChild(viaLink);
      card.appendChild(viaEl);
    }

    // Holding location
    if (ref.holding_location || (ref.physical_holding && ref.physical_holding !== 'none')) {
      const holdEl = document.createElement('div');
      holdEl.style.cssText = 'font-size:11px;font-family:monospace;color:var(--muted);margin-top:6px';
      holdEl.textContent = [_holdName[ref.physical_holding] || ref.physical_holding, ref.holding_location].filter(x => x && x !== 'None' && x !== 'none').join(' \u00b7 ');
      card.appendChild(holdEl);
    }

    // Footer
    const footerEl = document.createElement('div');
    footerEl.style.cssText = 'font-size:10px;font-family:monospace;color:var(--muted);margin-top:10px;padding-top:6px;border-top:1px solid var(--border);line-height:1.8';
    const created = (ref.created_at || '').slice(0,16).replace('T',' ');
    let footerLines = [];
    if (created) footerLines.push('Added ' + created + ' UTC');
    if (ref.last_status_change) footerLines.push('Status: ' + ref.last_status_change);
    // Edit lines now carry old → new values; keep the footer short.
    if (ref.last_edit) footerLines.push('Edited: ' + (ref.last_edit.length > 120 ? ref.last_edit.slice(0, 120) + '…' : ref.last_edit));
    footerEl.textContent = footerLines.join(' · ');
    if (footerLines.length) card.appendChild(footerEl);

    list.appendChild(card);
  });
  updateFilterLabels();
}


// ── DOI lookup ────────────────────────────────────────────────────────────
async function lookupDOI() {
  const doi = document.getElementById('doi-input').value.trim();
  if (!doi) return;
  const btn = document.querySelector('.doi-row .btn-secondary');
  btn.textContent = 'Looking up...'; btn.disabled = true;
  try {
    const res  = await fetch('/api/doi-lookup', { method: 'POST', headers: {'Content-Type':'application/json'}, body: JSON.stringify({ doi }) });
    const data = await res.json();
    if (data._error) { alert('Not found: ' + data._error); }
    else {
      doiPreviewData = data;
      document.getElementById('doi-preview-title').textContent = data.title || '(no title)';
      document.getElementById('doi-preview-meta').textContent =
        (data.authors || '') + (data.year ? ' · ' + data.year : '') + (data.source_type ? ' · ' + data.source_type : '');
      document.getElementById('doi-preview').style.display = 'block';
    }
  } catch(e) { alert('Lookup failed: ' + e.message); }
  btn.textContent = 'Look up'; btn.disabled = false;
}
async function importDOIPreview() {
  if (!doiPreviewData) return;
  await fetch('/api/references', { method: 'POST', headers: {'Content-Type':'application/json'}, body: JSON.stringify(doiPreviewData) });
  closeDOIPreview();
  loadReferences();
}
function closeDOIPreview() {
  document.getElementById('doi-preview').style.display = 'none';
  doiPreviewData = null;
  document.getElementById('doi-input').value = '';
}


// ── File import ───────────────────────────────────────────────────────────
function handleDragOver(e)  { e.preventDefault(); document.getElementById('drop-zone').classList.add('drag-over'); }
function handleDragLeave()  { document.getElementById('drop-zone').classList.remove('drag-over'); }
function handleDrop(e)      { e.preventDefault(); document.getElementById('drop-zone').classList.remove('drag-over'); const file = e.dataTransfer.files[0]; if (file) uploadFile(file); }
function handleFileSelect(e){ const file = e.target.files[0]; if (file) uploadFile(file); }

// ── uploadFile ────────────────────────────────────────────────────────────────
// Handles drag-and-drop or file-picker import of .csv, .bib, .ris files.
// Posts the file to /api/references/import via FormData, then triggers the
// confirmation modal with the parsed preview.
async function uploadFile(file) {
  const resultEl  = document.getElementById('file-import-result');
  const dropZone  = document.getElementById('drop-zone');
  resultEl.style.display = 'none';
  dropZone.querySelector('.import-drop-label').textContent = 'Importing ' + file.name + '...';
  const formData = new FormData();
  formData.append('file', file);
  const proj = (document.getElementById('ingest-project-select')?.value || '').trim();
  if (proj) formData.append('project', proj);
  try {
    const res  = await fetch('/api/import', { method: 'POST', body: formData });
    const data = await res.json();
    showImportResult(resultEl, data);
    dropZone.querySelector('.import-drop-label').textContent = 'Click to choose a file or drag and drop';
    loadReferences();
  } catch(e) {
    resultEl.className = 'import-result error'; resultEl.style.display = 'block';
    resultEl.textContent = 'Upload failed: ' + e.message;
    dropZone.querySelector('.import-drop-label').textContent = 'Click to choose a file or drag and drop';
  }
}


// ── Paste import ──────────────────────────────────────────────────────────
function selectFormat(btn) {
  btn.closest('.import-format-row')?.querySelectorAll('.format-btn').forEach(b => b.classList.remove('active'));
  btn.classList.add('active');
  pasteFormat = btn.dataset.fmt;
  const placeholders = {
    bibtex:    '@article{key,\n  title={...},\n  author={...},\n  year={2024}\n}',
    ris:       'TY  - JOUR\nTI  - Title\nAU  - Author, Name\nPY  - 2024\nER  -',
    csv:       'title,authors,year,source_type\nMy Paper,Smith J,2024,journal',
    doi:       '10.1234/example\n10.5678/another\nhttps://doi.org/10.9999/third',
    plaintext: 'Smith, J. (2024). The title of the paper. Journal Name, 12(3), 45-67.\nJones, A. & Brown, B. (2023). Another paper. Book Publisher.'
  };
  document.getElementById('paste-input').placeholder = placeholders[pasteFormat] || '';
}

let _pendingImportPayload = null;

// ── runPasteImport ────────────────────────────────────────────────────────────
// Triggered by the "Import" button on the paste/plaintext ingest panel.
// Detects format (BibTeX, RIS, DOI list, or plaintext), posts to
// /api/references/import, then opens the confirmation modal so the user
// can review parsed records before they hit the canonical library.
async function runPasteImport() {
  const text = document.getElementById('paste-input').value.trim();
  if (!text) return;
  const resultEl = document.getElementById('paste-import-result');
  resultEl.style.display = 'none';
  const btn = document.getElementById('paste-import-btn');
  btn.textContent = 'Checking...'; btn.disabled = true;
  const proj = (document.getElementById('ingest-project-select')?.value || '').trim();
  try {
    const previewBody = { format: pasteFormat, text };
    if (proj) previewBody.project = proj;
    const previewRes  = await fetch('/api/import/preview', { method: 'POST', headers: {'Content-Type':'application/json'}, body: JSON.stringify(previewBody) });
    const previewData = await previewRes.json();
    if (previewData.error) throw new Error(previewData.error);
    _pendingImportPayload = previewBody;
    const modal = document.getElementById('ingest-confirm-modal');
    const msg   = document.getElementById('ingest-confirm-body');
    const n     = previewData.count || 0;
    const projLabel = proj ? (' to <strong>' + escHtml(proj) + '</strong>') : '';
    msg.innerHTML = 'You are about to add <strong>' + n + ' reference' + (n !== 1 ? 's' : '') + '</strong>' + projLabel + '. Continue?';
    modal.style.display = 'flex';
  } catch(e) {
    resultEl.className = 'import-result error'; resultEl.style.display = 'block';
    resultEl.textContent = 'Import failed: ' + e.message;
  }
  if (btn) { btn.textContent = 'Import \u2192'; btn.disabled = false; }
}

function cancelIngestConfirm() {
  document.getElementById('ingest-confirm-modal').style.display = 'none';
  _pendingImportPayload = null;
}

// ── confirmAndImport ──────────────────────────────────────────────────────────
// The write path for reference import -- fires after the user reviews parsed
// records in the confirmation modal and clicks "Confirm".  Sends the staged
// payload to /api/references/import via SSE, updates the progress bar, and
// reloads the reference list when the stream completes.
async function confirmAndImport() {
  if (!_pendingImportPayload) return;
  document.getElementById('ingest-confirm-modal').style.display = 'none';
  const resultEl = document.getElementById('paste-import-result');
  resultEl.style.display = 'none';
  const btn = document.getElementById('paste-import-btn');
  btn.textContent = 'Importing...'; btn.disabled = true;
  const body = _pendingImportPayload;
  _pendingImportPayload = null;
  try {
    const res  = await fetch('/api/import', { method: 'POST', headers: {'Content-Type':'application/json'}, body: JSON.stringify(body) });
    const data = await res.json();
    showImportResult(resultEl, data);
    if (data.imported > 0) { document.getElementById('paste-input').value = ''; loadReferences(); }
  } catch(e) {
    resultEl.className = 'import-result error'; resultEl.style.display = 'block';
    resultEl.textContent = 'Import failed: ' + e.message;
  }
  if (btn) { btn.textContent = 'Import \u2192'; btn.disabled = false; }
}

async function checkDuplicates() {
  const text = document.getElementById('paste-input').value.trim();
  if (!text) return;
  const resultEl = document.getElementById('paste-import-result');
  const btn = document.getElementById('check-dupes-btn');
  resultEl.style.display = 'none';
  if (btn) { btn.textContent = 'Checking...'; btn.disabled = true; }
  try {
    const res  = await fetch('/api/import/check-duplicates', {
      method: 'POST',
      headers: {'Content-Type':'application/json'},
      body: JSON.stringify({ format: pasteFormat, text })
    });
    const data = await res.json();
    if (data.error) {
      const isPlaintextWarning = data.error.includes('Plaintext format');
      resultEl.className = 'import-result ' + (isPlaintextWarning ? 'warning' : 'error');
      resultEl.style.display = 'block';
      resultEl.textContent = isPlaintextWarning
        ? 'Plain text import uses AI parsing — duplicate check runs after import. Use Audit tools in References to review.'
        : 'Error: ' + data.error;
    } else if (!data.duplicates || data.duplicates.length === 0) {
      resultEl.className = 'import-result success'; resultEl.style.display = 'block';
      resultEl.textContent = 'No duplicates found in ' + data.checked + ' record' + (data.checked !== 1 ? 's' : '') + '.';
    } else {
      resultEl.className = 'import-result error'; resultEl.style.display = 'block';
      let html = '<strong>' + data.duplicates.length + ' suspected duplicate' + (data.duplicates.length !== 1 ? 's' : '') + '</strong> (of ' + data.checked + ' checked):<br><br>';
      data.duplicates.forEach(d => {
        html += '\u26a0\ufe0f <em>' + escHtml(d.incoming_title) + '</em> ('  + escHtml(d.incoming_year) + ')<br>';
        html += '&nbsp;&nbsp;&nbsp;\u2192 matches <code>' + escHtml(d.existing_file) + '</code> \u2014 ' + escHtml(d.match_reason) + '<br><br>';
      });
      resultEl.innerHTML = html;
    }
  } catch(e) {
    resultEl.className = 'import-result error'; resultEl.style.display = 'block';
    resultEl.textContent = 'Check failed: ' + e.message;
  }
  if (btn) { btn.textContent = 'Check dupes'; btn.disabled = false; }
}

// v1.8.32: the local CSL JSON file is rewritten on the server when the
// library changes; this button writes it now and shows where it went.
async function syncCslJson() {
  const btn = document.querySelector('[onclick="syncCslJson()"]');
  const statusEl = document.getElementById('csl-sync-status');
  if (btn) { btn.textContent = 'Writing...'; btn.disabled = true; }
  if (statusEl) statusEl.textContent = 'Writing...';
  try {
    const res  = await fetch('/api/export/csl-json/sync', { method: 'POST' });
    const data = await res.json();
    if (data.ok) await refreshCslSyncStatus();
    else if (statusEl) statusEl.textContent = data.error || 'Write failed';
  } catch(e) {
    if (statusEl) statusEl.textContent = 'Write error: ' + e.message;
  }
  if (btn) { btn.textContent = 'Write now'; btn.disabled = false; }
}

async function refreshCslSyncStatus() {
  const statusEl = document.getElementById('csl-sync-status');
  if (!statusEl) return;
  try {
    const d = await (await fetch('/api/export/csl-json/sync-status')).json();
    statusEl.style.color = '';
    if (!d.path) { statusEl.textContent = 'No file set yet'; return; }
    if (d.error) { statusEl.style.color = '#c94242'; statusEl.textContent = d.error; return; }
    statusEl.textContent = d.path + (d.synced_at ? ' \u00b7 written ' + new Date(d.synced_at).toLocaleString() + ' \u00b7 ' + d.items + ' items' : ' \u00b7 waiting for the first write (within a minute)');
  } catch (e) { statusEl.textContent = '—'; }
}

function escHtml(s) {
  return String(s).replace(/&/g,'&amp;').replace(/</g,'&lt;').replace(/>/g,'&gt;').replace(/"/g,'&quot;');
}


// ── Library audit ─────────────────────────────────────────────────────────────
let _auditData = [];
let _auditSev = '';   // the first list with something in it

function toggleAuditTools() {
  const p = document.getElementById('audit-panel'), open = p.style.display === 'none';
  p.style.display = open ? '' : 'none';
  if (open && !_auditShown) runLibraryAudit();
}

// v1.8.56: the old Holding and Location values, moved to the shorter list. Yes or Cancel.
const _holdName = { none: 'None', physical: 'Physical', 'library-access': 'Library access', 'open-access': 'Open access', audiobook: 'Audiobook' };
function checkHoldings() {
  const b = document.getElementById('holdings-btn'); if (!b) return;
  const n = (allRefs || []).filter(r => String(r.holding_location || '').trim() || !(String(r.physical_holding || 'none') in _holdName)).length;
  b.style.display = n ? '' : 'none'; b.textContent = 'Simplify holdings (' + n + ')';
}
async function openHoldings() {
  const box = _overlay('holdings-box', 'Simplify holdings'), d = await (await fetch('/api/holdings')).json(), pick = {};
  const head = _el('div', 'font-size:13px;line-height:1.7'), draw = () => {
    head.innerHTML = ''; const c = {}; d.items.forEach(i => { c[pick[i.file]] = (c[pick[i.file]] || 0) + 1; });
    head.appendChild(_el('div', 'margin-bottom:6px', d.items.length + ' references use the old Holding list or a Location. They become:'));
    d.choices.forEach(k => { if (c[k]) head.appendChild(_el('div', 'margin-left:10px', _holdName[k] + ': ' + c[k])); });
    const u = d.items.filter(i => i.unsure && pick[i.file] === 'none').length; if (u) head.appendChild(_el('div', 'color:#c9a832;margin-top:6px', u + ' of the None ones have a Location I couldn\u2019t place. They are first in the list below.'));
  };
  d.items.forEach(i => { pick[i.file] = i.new; }); d.items.sort((x, y) => (y.unsure - x.unsure) || x.new.localeCompare(y.new) || x.label.localeCompare(y.label)); draw(); box.appendChild(head);
  box.appendChild(_el('div', 'font-size:11px;color:var(--muted);margin-top:8px', 'Location goes away. Its old words stay in each reference\u2019s edit history.'));
  const foot = _el('div', 'display:flex;gap:8px;margin:12px 0;align-items:center'), msg = _el('span', 'font-size:11px;color:#c9a832'), yes = _el('button', 'font-size:11px', 'Yes'), no = _el('button', 'font-size:11px', 'Cancel');
  yes.className = 'btn-primary'; no.className = 'btn-secondary'; no.onclick = () => document.getElementById('holdings-box')?.remove();
  yes.onclick = async () => { yes.disabled = no.disabled = true; msg.textContent = 'Saving\u2026'; try { const r = await fetch('/api/holdings', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ items: pick }) }), j = await r.json(); if (!r.ok) throw new Error(j.error || 'not saved'); await loadReferences(); if (j.failed.length) { msg.textContent = j.saved + ' saved, ' + j.failed.length + ' not: ' + j.failed.join(', '); no.disabled = false; no.textContent = 'Close'; } else no.onclick(); } catch (e) { msg.textContent = e.message; yes.disabled = no.disabled = false; } };
  [yes, no, msg].forEach(x => foot.appendChild(x)); box.appendChild(foot);
  const list = _el('div', 'max-height:340px;overflow:auto;border-top:1px solid var(--border);font-size:11px');
  d.items.forEach(i => { const r = _el('div', 'display:grid;grid-template-columns:1fr 190px 130px;gap:8px;padding:4px 0;border-bottom:1px solid var(--border);align-items:center'), sel = document.createElement('select'); sel.style.cssText = 'font-size:11px;padding:2px';
    d.choices.forEach(k => { const o = document.createElement('option'); o.value = k; o.textContent = _holdName[k]; sel.appendChild(o); }); sel.value = i.new; sel.onchange = () => { pick[i.file] = sel.value; draw(); };
    r.appendChild(_el('div', i.unsure ? 'color:#c9a832' : '', i.label)); r.appendChild(_el('div', 'color:var(--muted);word-break:break-word', [i.was === 'none' ? '' : i.was, i.location].filter(Boolean).join(' \u00b7 ') + (i.link ? ' (kept as the link)' : ''))); r.appendChild(sel); list.appendChild(r); });
  box.appendChild(list);
}
// v1.8.59: "missing data" that doesn't exist. One click, and it isn't counted again.
async function apaNone(f, field, b) {
  b.disabled = true;
  const ref = (allRefs || []).find(x => x._filename === f) || {};
  try { const r = await fetch('/api/references/' + encodeURIComponent(f), { method: 'PUT', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ apa_none: (String(ref.apa_none || '') + ' ' + field).trim(), _source: 'researcher' }) }); if (!r.ok) throw new Error((await r.json()).error || 'not saved'); await loadReferences(); return true; }
  catch (e) { b.disabled = false; alert('Not saved: ' + e.message); return false; }
}
async function markNoId(f, b) {
  b.disabled = true;
  try { const r = await fetch('/api/references/' + encodeURIComponent(f), { method: 'PUT', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ doi_none: 'true', _source: 'researcher' }) }); if (!r.ok) throw new Error((await r.json()).error || 'not saved'); await loadReferences(); }
  catch (e) { b.disabled = false; alert('Not saved: ' + e.message); }
}

function setAuditSev(btn) {
  btn.closest('div').querySelectorAll('.format-btn').forEach(b => b.classList.remove('active'));
  btn.classList.add('active');
  _auditSev = btn.dataset.sev;
  renderAuditTable();
}

async function syncBibtex(btn) {
  const orig = btn.textContent;
  btn.textContent = '...';
  btn.disabled = true;
  try {
    const r = await fetch('/api/export/bibtex/sync', { method: 'POST' });
    const d = await r.json();
    btn.textContent = d.ok ? '✓ Synced' : '✗ Error';
    setTimeout(() => { btn.textContent = orig; btn.disabled = false; }, 2000);
  } catch(e) {
    btn.textContent = '✗ Error';
    setTimeout(() => { btn.textContent = orig; btn.disabled = false; }, 2000);
  }
}

// quiet: after a fix, the list is brought up to date where it stands (v1.8.48)
let _auditShown = false;
async function runLibraryAudit(quiet) {
  const btn     = document.getElementById('run-audit-btn');
  const summary = document.getElementById('audit-summary');
  const result  = document.getElementById('audit-result');
  if (!quiet) { btn.textContent = 'Scanning...'; btn.disabled = true; result.innerHTML = ''; summary.textContent = ''; }
  const top = window.scrollY;
  try {
    const res  = await fetch('/api/references/audit?limit=500');
    const data = await res.json();
    // Auto-expand the bar to show results
    if (data.error) {
      if (quiet) return;
      result.innerHTML = '<div style="color:#c84b4b;font-family:monospace;font-size:11px">Error: ' + escHtml(data.error) + '</div>';
    } else {
      _auditData = data.refs || [];
      summary.textContent = '';
      renderAuditTable(); _auditShown = true;
      if (quiet && window.scrollY !== top) window.scrollTo(0, top);
    }
  } catch(e) {
    if (quiet) return;
    result.innerHTML = '<div style="color:#c84b4b;font-family:monospace;font-size:11px">Scan failed: ' + escHtml(e.message) + '</div>';
  }
  if (!quiet) { btn.textContent = 'Refresh'; btn.disabled = false; }
}

// v1.8.36: keywords too broad to tell sources apart
async function loadTooBroad() {
  try {
    const d = await (await fetch('/api/keywords/too-broad')).json();
    document.getElementById('too-broad-words').value = (d.words || []).join('\n');
    const c = document.getElementById('too-broad-common');
    if (c) c.textContent = (d.starter ? 'Starter list; edit and save to make it yours. ' : '')
      + ((d.common || []).length ? 'Also unticked automatically, on over a third of the ' + d.refs_with_keywords + ' references with keywords: '
         + d.common.map(x => x.keyword + ' (' + x.count + ')').join(', ') : 'No keyword is on more than a third of your references yet.');
  } catch (e) {}
}
async function saveTooBroad(btn) {
  const st = document.getElementById('too-broad-status');
  btn.disabled = true;
  try {
    const d = await (await fetch('/api/keywords/too-broad', { method: 'POST', headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ words: document.getElementById('too-broad-words').value }) })).json();
    document.getElementById('too-broad-words').value = (d.words || []).join('\n');
    if (st) { st.textContent = '\u2713 saved (' + (d.words || []).length + ')'; st.style.color = 'var(--accent)'; }
    loadTooBroad();
  } catch (e) { if (st) { st.textContent = 'save failed'; st.style.color = '#c84b4b'; } }
  btn.disabled = false;
}

// v1.8.31: the researcher's list of names APA output keeps capitalized
async function loadApaKeepWords() {
  try {
    const d = await (await fetch('/api/apa/keep-words')).json();
    document.getElementById('apa-keep-words').value = (d.words || []).join('\n');
    const l = document.getElementById('apa-keep-learned');
    if (l) l.textContent = 'Already kept, learned from your sentence-case titles: ' + ((d.learned || []).join(', ') || 'none yet') +
      (d.word_list ? '' : ' · (this machine has no word list, so unknown names are not guessed)');
  } catch (e) {}
}
async function saveApaKeepWords(btn) {
  const st = document.getElementById('apa-keep-status');
  btn.disabled = true;
  try {
    const r = await fetch('/api/apa/keep-words', { method: 'POST', headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ words: document.getElementById('apa-keep-words').value }) });
    const d = await r.json();
    document.getElementById('apa-keep-words').value = (d.words || []).join('\n');
    if (st) { st.textContent = '✓ saved (' + (d.words || []).length + ') — applies to the next export'; st.style.color = 'var(--accent)'; }
  } catch (e) { if (st) { st.textContent = 'save failed'; st.style.color = '#c84b4b'; } }
  btn.disabled = false;
}

// ── renderAuditTable ──────────────────────────────────────────────────────────
// Builds the Library Health audit table: one row per ref with issues,
// filterable by severity (critical / warning / noise).  Each row shows
// the ref title, issue list, and a link to open the ref card.
function renderAuditTable() {
  const result = document.getElementById('audit-result');
  // v1.8.57: only what the audit buttons above the list can't show (Raj: one row)
  const keep = f => _auditData.map(r => Object.assign({}, r, { issues: r.issues.filter(f) })).filter(r => r.issues.length);
  const lists = { doi: keep(i => i.doi_why || (i.field === 'url_doi' && /not registered/.test(i.reason))), dup: keep(i => i.dup), names: keep(i => i.names) };
  const words = { doi: 'Wrong DOIs', dup: 'Duplicates', names: 'Names?' };
  if (!lists[_auditSev]) _auditSev = Object.keys(lists).find(k => lists[k].length) || 'doi';
  document.querySelectorAll('#audit-panel [data-sev]').forEach(b => { b.textContent = words[b.dataset.sev] + ' (' + lists[b.dataset.sev].length + ')'; b.classList.toggle('active', b.dataset.sev === _auditSev); });
  const rows = lists[_auditSev];

  if (!rows.length) {
    result.style.display = 'block';
    result.innerHTML = '<div style="font-family:monospace;font-size:11px;color:var(--muted);padding:10px 0">Nothing here.</div>';
    return;
  }

  const sevColor = { critical: '#c84b4b', warning: '#c9a832', missing: '#4285f4', noise: 'var(--muted)', info: 'var(--muted)' };
  const sevIcon  = { critical: '✖', warning: '⚠', missing: '○', noise: '•', info: 'ℹ' };

  let html = '<div style="overflow-x:auto"><table style="width:100%;border-collapse:collapse;font-family:monospace;font-size:11px">';
  html += '<thead><tr style="border-bottom:1px solid var(--border);color:var(--muted);text-transform:uppercase;font-size:9px;letter-spacing:.06em">';
  html += '<th style="text-align:left;padding:4px 6px;width:24px"></th>';
  html += '<th style="text-align:left;padding:4px 6px">Title</th>';
  html += '<th style="text-align:left;padding:4px 6px;width:140px">Author / Year</th>';
  html += '<th style="text-align:left;padding:4px 6px">Issues</th>';
  html += '</tr></thead><tbody>';

  rows.forEach(r => {
    const color   = sevColor[r.worst] || 'var(--muted)';
    const icon    = sevIcon[r.worst]  || '•';
    const issueList = r.issues.map(i =>
      '<div style="color:' + (sevColor[i.severity] || 'var(--muted)') + ';margin-bottom:2px">' +
      '<span style="opacity:.6">' + escHtml(i.field) + ':</span> ' + escHtml(i.reason) +
      (i.dup ? ' <button class="btn-secondary" style="font-size:10px;padding:0 6px" data-merge="' + escHtml(r.filename) + '" data-with="' + escHtml(i.dup) + '">Compare and merge</button>' : '') +
      (/^no identifier/.test(i.reason) ? ' <button class="btn-secondary" style="font-size:10px;padding:0 6px" data-noid title="Records that this work has no DOI, ISBN or other number. The warning stops">None exists</button>' : '') +
      (i.names || []).map(w => ' <span style="white-space:nowrap;margin-left:6px">' + escHtml(w) + ': <button class="btn-secondary" style="font-size:10px;padding:0 6px" data-name="' + escHtml(w) + '" data-is="1">Name</button> <button class="btn-secondary" style="font-size:10px;padding:0 6px" data-name="' + escHtml(w) + '">Not a name</button></span>').join('') +
      (i.doi_why ? ' <button class="btn-secondary" style="font-size:10px;padding:0 6px" data-doi="' + escHtml(r.filename) + '">Look at both</button>' : '') + '</div>'
    ).join('');
    const titleDisp = r.title ? escHtml(r.title) : '<em style="color:var(--muted)">(no title)</em>';
    // v1.8.48: the arrow's click was written with quotes that cut it short, so it never worked
    html += '<tr data-ref="' + escHtml(r.filename) + '" title="Open in Edit" style="border-bottom:1px solid var(--border);cursor:pointer">';
    html += '<td style="padding:6px 4px;vertical-align:top;white-space:nowrap">'
          + '<span style="color:' + color + ';font-size:13px;margin-right:6px">' + icon + '</span>'
          + '<button class="btn-secondary" style="font-size:10px;padding:1px 6px" data-edit>Edit</button> '
          + '<button class="btn-secondary" style="font-size:10px;padding:1px 6px" data-fix title="See what can be fixed. Nothing is saved until you apply">&#128295; Fix</button>'
          + '</td>';
    html += '<td style="padding:6px 6px;max-width:260px;overflow:hidden;text-overflow:ellipsis;white-space:nowrap;vertical-align:top">' + titleDisp + '</td>';
    html += '<td style="padding:6px 6px;color:var(--muted);white-space:nowrap;vertical-align:top">' + escHtml((r.authors || '').split(';')[0].split(',')[0]) + ' ' + escHtml(r.year || '') + '</td>';
    html += '<td style="padding:6px 6px">' + issueList + '</td>';
    html += '</tr>';
  });
  html += '</tbody></table></div>';
  result.style.display = 'block';
  result.innerHTML = html;
  result.querySelectorAll('tr[data-ref]').forEach(tr => {
    const f = tr.dataset.ref, edit = () => { const ref = (allRefs || []).find(x => x._filename === f); if (ref) openEditModal(ref); else auditOpenRef(f, ''); };
    tr.onclick = e => { if (!e.target.closest('button,a') && !String(window.getSelection())) edit(); };
    tr.querySelector('[data-edit]').onclick = edit; tr.querySelector('[data-fix]').onclick = () => openFix(f);
    tr.querySelectorAll('[data-name]').forEach(b => { b.onclick = async () => { tr.querySelectorAll('[data-name]').forEach(x => { x.disabled = true; }); const r = await fetch('/api/apa/name', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ word: b.dataset.name, name: !!b.dataset.is }) }); if (r.ok) await loadReferences(); else alert('Not saved'); }; });
    tr.querySelectorAll('[data-noid]').forEach(b => { b.onclick = () => markNoId(f, b); });
  });
  result.querySelectorAll('[data-merge]').forEach(b => { b.onclick = () => openMerge(b.dataset.merge, b.dataset.with); });
  result.querySelectorAll('[data-doi]').forEach(b => { b.onclick = () => openDoiCheck(b.dataset.doi); });
}

async function auditOpenRef(filename, title) {
  if (!filename) return;
  // Manually switch to References view (avoid WKWebView .click() quirks)
  document.querySelectorAll('.view').forEach(v => v.classList.remove('active'));
  document.querySelectorAll('.nav-btn').forEach(b => {
    b.classList.remove('active');
    if (b.textContent.includes('References')) b.classList.add('active');
  });
  const refsView = document.getElementById('view-references');
  if (refsView) refsView.classList.add('active');
  // Load refs fresh, then filter
  await loadReferences();
  checkAcademicHealth();
  const searchTerm = (title || filename.replace(/\.md$/, '')).replace(/<[^>]*>/g, '');
  document.getElementById('ref-search').value = searchTerm;
  filterRefs();
}


function showImportResult(el, data) {
  if (data.error) { el.className = 'import-result error'; el.style.display = 'block'; el.textContent = 'Error: ' + data.error; return; }
  const hasErrors = data.errors && data.errors.length;
  const hasRejects = data.rejection_reasons && data.rejection_reasons.length;
  el.className = 'import-result ' + (hasErrors ? 'warning' : (hasRejects && data.imported === 0 ? 'warning' : 'success'));
  el.style.display = 'block';
  let msg = data.imported + ' reference' + (data.imported !== 1 ? 's' : '') + ' imported';
  if (data.project) msg += ' → ' + data.project;
  if (data.skipped > 0) msg += ', ' + data.skipped + ' skipped';
  if (hasRejects) {
    msg += '\n\nNot imported:\n';
    msg += data.rejection_reasons.map(r => '• ' + r).join('\n');
  }
  if (data.warnings && data.warnings.length) {
    msg += '\n\nImported, with a change:\n';
    msg += data.warnings.map(r => '• ' + r).join('\n');
  }
  if (hasErrors) {
    msg += '\n\n' + data.errors.length + ' error(s):\n';
    msg += data.errors.map(e => '• ' + (typeof e === 'string' ? e : (e.message || e.error || JSON.stringify(e)))).join('\n');
  }
  el.style.whiteSpace = 'pre-wrap';
  el.textContent = msg;
  // v1.8.52: one you already have can still take what it lacks
  const N = { journal: 'book title / journal', chapter_number: 'chapter number', publisher_place: 'place of publication', url_doi: 'link', article_number: 'article number', original_year: 'original year', event_title: 'conference', event_place: 'conference place', event_date: 'conference dates', imported_notes: 'imported note', isbn: 'ISBN', oclc: 'OCLC number' };
  (data.have || []).forEach(x => {
    const row = _el('div', 'white-space:normal;margin-top:10px;border-top:1px solid var(--border);padding-top:8px'), keys = Object.keys(x.fields);
    row.appendChild(_el('div', 'font-weight:bold', 'You already have \u201c' + x.title + '\u201d. It is missing:'));
    keys.forEach(k => row.appendChild(_el('div', 'padding-left:10px', (N[k] || k) + ': ' + String(x.fields[k]).slice(0, 160))));
    const b = _el('button', 'font-size:11px;margin-top:6px', keys.length > 1 ? 'Fill these in' : 'Fill it in'); b.className = 'btn-secondary';
    b.onclick = async () => {
      b.disabled = true;
      try { const r = await fetch('/api/references/' + encodeURIComponent(x.file), { method: 'PUT', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ ...x.fields, ...(x.fields.keywords ? { _keywords_source: 'file' } : {}), _source: x.source }) }); if (!r.ok) throw new Error((await r.json()).error || 'not saved'); b.textContent = '\u2713 Filled in'; loadReferences(); }
      catch (e) { b.disabled = false; alert('Not saved: ' + e.message); }
    };
    row.appendChild(b); el.appendChild(row);
  });
}


// ── Add Reference Panel ───────────────────────────────────────────────────
function openAddPanel()  { _formAll.ref = false; document.getElementById('add-ref-panel').classList.add('open'); updateTypeFields('ref'); fillCiteKeySuggestions(); attachRefPicker('ref-cited-via'); }
function closeAddPanel() { document.getElementById('add-ref-panel').classList.remove('open'); }
function updateStatus() {
  document.getElementById('ref-status').value =
    ['physical','library-access','open-access','audiobook'].includes(document.getElementById('ref-holding').value)
      ? 'located' : 'surfaced';
}
const _ADD_FIELDS = [['ref-journal', 'journal'], ['ref-volume', 'volume'], ['ref-issue', 'issue'], ['ref-pages', 'pages'], ['ref-publisher', 'publisher'], ['ref-publisher-place', 'publisher_place'],
  ['ref-editors', 'editors'], ['ref-edition', 'edition'], ['ref-chapter-number', 'chapter_number'], ['ref-event-title', 'event_title'], ['ref-event-place', 'event_place'], ['ref-event-date', 'event_date'], ['ref-translator', 'translator'], ['ref-original-year', 'original_year']];
async function saveReference() {
  let data = {
    title: document.getElementById('ref-title').value,
    authors: document.getElementById('ref-authors').value,
    year: document.getElementById('ref-year').value,
    source_type: document.getElementById('ref-type').value,
    url_doi: document.getElementById('ref-doi').value,
    physical_holding: document.getElementById('ref-holding').value,
    verification_status: document.getElementById('ref-status').value,
    themes: document.getElementById('ref-themes').value,
    annotation: document.getElementById('ref-annotation').value,
    user_notes: document.getElementById('ref-argument').value,   // v1.8.36: was Argument Connection
    // v1.8.21
    genre: document.getElementById('ref-genre')?.value.trim() || '',
    accessed: document.getElementById('ref-accessed')?.value || '',
    secondary_citation: document.getElementById('ref-secondary')?.checked ? 'true' : '',
    cited_via: document.getElementById('ref-cited-via')?.value.trim() || '',
    isbn: document.getElementById('ref-isbn')?.value.trim() || '',
  };
  // v1.8.52: only what is on the form for this type is saved
  _ADD_FIELDS.forEach(([id, k]) => { const el = document.getElementById(id); if (el && el.offsetParent !== null) data[k] = el.value.trim(); });
  // Typed by the researcher: human tier (provenance tiers, Dec 2)
  if ((data.themes || '').trim()) data.keywords_source = 'human';
  data = _asStored(data);
  if (!data.title || !data.authors || !data.year) { alert('Title, Authors, and Year are required.'); return; }
  await fetch('/api/references', { method: 'POST', headers: {'Content-Type':'application/json'}, body: JSON.stringify(data) });
  closeAddPanel();
  _ADD_FIELDS.forEach(([id]) => { const el = document.getElementById(id); if (el) el.value = ''; });
  loadReferences();
}


// ── Reference status cycle ────────────────────────────────────────────────
const STATUS_CYCLE = ['surfaced', 'imported', 'located', 'verified'];
async function cycleRefStatus(filename, badge) {
  if (!filename) return;
  const current = badge.textContent.trim();
  const next = STATUS_CYCLE[(STATUS_CYCLE.indexOf(current) + 1) % STATUS_CYCLE.length];
  try {
    const res = await fetch('/api/references/' + encodeURIComponent(filename) + '/status', {
      method: 'PATCH', headers: {'Content-Type':'application/json'},
      body: JSON.stringify({ status: next })
    });
    const data = await res.json();
    if (data.verification_status) {
      const newStatus = data.verification_status;
      badge.textContent = newStatus;
      badge.className = 'ref-status-badge status-' + newStatus;
      const card = badge.closest('.ref-card');
      if (card) card.style.borderLeftColor = STATUS_COLORS[newStatus] || '#888';
      const ref = allRefs.find(r => r._filename === filename);
      if (ref) { ref.verification_status = newStatus; ref.updated_at = new Date().toISOString(); }
      updateFilterLabels();
    }
  } catch(e) { console.error('Status update failed:', e); }
}


// ── Delete reference ──────────────────────────────────────────────────────
async function deleteRef(filename, btn) {
  if (!filename) return;
  if (!confirm('Move this reference to the trash? You can restore it from 🗑 Trash.')) return;
  btn.textContent = 'Deleting…'; btn.disabled = true;
  try {
    const res  = await fetch('/api/references/' + encodeURIComponent(filename), { method: 'DELETE' });
    const data = await res.json();
    if (data.status === 'deleted') { await loadRefs(); }
    else { btn.textContent = '✕ Delete'; btn.disabled = false; alert(data.error || 'Delete failed'); }
  } catch(e) { btn.textContent = '✕ Delete'; btn.disabled = false; }
}


// ── Edit modal ────────────────────────────────────────────────────────────
let editingFilename = null;
let editingAccessed = '';   // v1.8.22: original accessed value, kept when it is a partial date the date input cannot show

// v1.8.21: set a <select> without ever losing a stored value. If the value
// is not among the options it is added as one, so saving sends it back
// unchanged instead of an empty string (the Dec 3 type-wipe bug).
function setSelectSafe(id, value, fallback) {
  const el = document.getElementById(id);
  if (!el) return;
  const v = (value || '').trim();
  if (!v) { el.value = fallback; return; }
  if (![...el.options].some(o => o.value === v)) {
    const opt = document.createElement('option');
    opt.value = v; opt.textContent = v + ' (unlisted)';
    el.appendChild(opt);
  }
  el.value = v;
}

// v1.8.21.1: institutional authors. Wraps the selected text (or the whole
// field when it holds one author) in { } so exports treat it as one name:
// {University of Somewhere} renders as "University of Somewhere",
// not "Somewhere, U. of." Existing braces are not doubled.
function wrapAuthorInstitution(inputId) {
  const el = document.getElementById(inputId);
  if (!el) return;
  const v = el.value;
  let start = el.selectionStart, end = el.selectionEnd;
  if (start === end) {
    if (v.includes(';')) {
      alert('Several authors are listed. Select the institution name first, then click { } again.');
      return;
    }
    start = 0; end = v.length;
  }
  let sel = v.slice(start, end).trim().replace(/^\{+|\}+$/g, '').trim();
  if (!sel) return;
  // keep the surrounding text, trim spaces next to the selection
  const before = v.slice(0, start).replace(/\s+$/, '');
  const after  = v.slice(end).replace(/^\s+/, '');
  const sepB = before && !before.endsWith(';') ? ' ' : (before ? ' ' : '');
  const sepA = after && !after.startsWith(';') ? ' ' : '';
  el.value = before + sepB + '{' + sel + '}' + sepA + after;
  el.value = el.value.replace(/^\s+/, '');
  el.focus();
}

// v1.8.52: the form shows what the type needs (Raj). `use` always shows, `rare`
// shows when it holds something, anything else that is filled is named in one
// line with a way to see it. Hiding never clears a value. seeds: type-form
const _FORM_FIELDS = { journal: ['journal', 'container'], volume: ['volume', 'volume'], issue: ['issue', 'issue'], pages: ['pages', 'pages'], publisher: ['publisher', 'publisher'],
  place: ['publisher-place', 'place of publication'], edition: ['edition', 'edition'], chapter: ['chapter-number', 'chapter number'], editors: ['editors', 'editors', 'editors-row'],
  isbn: ['isbn', 'ISBN', 'isbn-row'], genre: ['genre', 'genre', 'genre-row'], accessed: ['accessed', 'accessed', 'accessed-row'], artno: ['article-number', 'article number', 'artno-row'],
  orig: ['original-year', 'original year', 'orig-row'], translator: ['translator', 'translators', 'translator-row'], oclc: ['oclc', 'OCLC number', 'oclc-row'], event: ['event-title', 'conference', 'event-row'], aae: ['authors-are-editors', 'edited book', 'aae-row'], eric: ['eric', 'ERIC number', 'eric-row'] };
const _FORM = {
  journal: { as: 'a journal article', use: 'journal volume issue pages artno eric', rare: 'translator oclc orig accessed', journal: 'Journal' },
  book: { as: 'a book', use: 'editors publisher edition isbn oclc orig', rare: 'translator volume place accessed eric genre' },
  chapter: { as: 'a chapter', use: 'journal editors pages chapter edition publisher isbn', rare: 'translator oclc volume place orig accessed eric', journal: 'Book title' },
  'conference paper': { as: 'a conference paper', use: 'journal editors pages publisher event', rare: 'volume issue artno isbn place eric accessed', journal: 'Proceedings title' },
  'conference presentation': { as: 'a presentation', use: 'event', rare: 'genre eric accessed publisher' },
  thesis: { as: 'a thesis', use: 'genre publisher isbn oclc', rare: 'issue translator eric accessed place', publisher: 'University' },
  report: { as: 'a report', use: 'genre publisher issue eric isbn oclc', rare: 'translator pages editors edition place accessed volume', publisher: 'Issuing organization', issue: 'Report no.' },
  web: { as: 'a web page', use: 'journal accessed', rare: 'translator oclc publisher genre', journal: 'Website name' },
  dataset: { as: 'a dataset', use: 'publisher', rare: 'edition genre accessed', publisher: 'Repository' },
  preprint: { as: 'a preprint', use: 'journal', rare: 'volume issue pages publisher accessed', journal: 'Archive (arXiv, PsyArXiv)' },
  essay: { as: 'an essay', use: 'journal volume issue pages publisher orig', rare: 'translator oclc editors edition isbn place accessed eric chapter', journal: 'Magazine, journal or collection' },
};
_FORM['journal article'] = _FORM.journal; _FORM.conference = _FORM['conference paper']; _FORM.keynote = _FORM.talk = _FORM.poster = _FORM['conference presentation'];
const _formAll = { edit: false, ref: false };
function updateTypeFields(prefix) {
  const $ = id => document.getElementById(prefix + '-' + id), f = _FORM[$('type')?.value || ''], all = _formAll[prefix] || !f;
  const use = f ? f.use.split(' ') : [], rare = f ? f.rare.split(' ') : [], left = [], rows = new Set();
  Object.entries(_FORM_FIELDS).forEach(([k, [id, label, row]]) => {
    const el = $(id); if (!el) return;
    const box = row ? $(row) : el.parentElement; if (!box) return;
    const full = k === 'event' ? ['event-title', 'event-place', 'event-date'].some(x => ($(x)?.value || '').trim()) : el.type === 'checkbox' ? el.checked : !!el.value.trim();
    // a translator is asked for as soon as there is an original year
    const on = all || use.includes(k) || (rare.includes(k) && full) || (k === 'translator' && !!($('original-year')?.value || '').trim());
    box.style.display = on ? (k === 'eric' ? 'flex' : k === 'aae' ? 'block' : '') : 'none';
    if (!on && full) left.push(k === 'journal' ? 'journal / venue' : label);
    if (!row || k === 'artno' || k === 'orig') rows.add(box.parentElement);
  });
  rows.forEach(r => { r.style.display = [...r.children].some(c => c.style.display !== 'none') ? (r.classList.contains('field-row') ? '' : 'flex') : 'none'; });
  const name = (id, t) => { const l = $(id + '-label'); if (l) l.textContent = t; };
  name('journal', (f && f.journal) || 'Journal / Venue'); name('publisher', (f && f.publisher) || 'Publisher'); name('issue', (f && f.issue) || 'Issue');
  const note = $('type-note'); if (!note) return;
  note.textContent = ''; if (!f) return;
  const say = all ? 'Showing every field. ' : 'Showing what ' + f.as + ' needs. ' + (left.length ? 'Also stored, not used for ' + f.as + ': ' + left.join(', ') + '. ' : '');
  note.appendChild(document.createTextNode(say));
  const b = _el('a', 'color:var(--accent);cursor:pointer', all ? 'Only what ' + f.as + ' needs' : 'Show every field'); b.onclick = () => { _formAll[prefix] = !_formAll[prefix]; updateTypeFields(prefix); }; note.appendChild(b);
}

function fillCiteKeySuggestions() {
  const dl = document.getElementById('cite-key-suggestions');
  if (!dl) return;
  dl.innerHTML = '';
  (allRefs || []).forEach(r => {
    const k = r.export_key || r.cite_key;
    if (!k) return;
    const o = document.createElement('option');
    o.value = k;
    o.label = ((r.authors || '').slice(0, 30) + ' (' + (r.year || '') + ')');
    dl.appendChild(o);
  });
}
function openEditModal(ref, runAnnotate) {
  editingFilename = ref._filename || null; _formAll.edit = false;
  document.getElementById('edit-title').value              = ref.title || '';
  document.getElementById('edit-authors').value            = ref.authors || '';
  document.getElementById('edit-year').value               = ref.year || '';
  // v1.8.21: setSelectSafe never blanks a stored value missing from the list
  setSelectSafe('edit-type', ref.source_type, 'journal');
  document.getElementById('edit-doi').value                = ref.url_doi || '';
  document.getElementById('edit-eric').value = ref.eric_id || ''; document.getElementById('edit-eric-only').checked = String(ref.eric_only || '') === 'true'; ericTyped();   // v1.8.47
  ['edit-eric-status', 'edit-isbn-status', 'edit-oclc-status'].forEach(i => { document.getElementById(i).textContent = ''; }); document.getElementById('edit-eric-results').style.display = 'none';
  document.getElementById('edit-cite-key').value           = ref.cite_key || ''; keyLine(ref);
  document.getElementById('edit-journal').value            = ref.journal || '';
  document.getElementById('edit-volume').value             = ref.volume || '';
  document.getElementById('edit-issue').value              = ref.issue || '';
  document.getElementById('edit-pages').value              = ref.pages || '';
  document.getElementById('edit-publisher').value          = ref.publisher || '';
  document.getElementById('edit-keywords').value           = ref.keywords || '';
  const _isbnEl = document.getElementById('edit-isbn'); if (_isbnEl) _isbnEl.value = ref.isbn || '';
  const _isbnBox = document.getElementById('edit-isbn-results'); if (_isbnBox) { _isbnBox.innerHTML = ''; _isbnBox.style.display = 'none'; }
  setKeywordsHint(ref.source_type);
  const _rfs = document.getElementById('edit-doi-refetch-status');
  if (_rfs) { _rfs.style.color = 'var(--muted)'; _rfs.textContent = 'updates the type; fills blanks: journal, volume, issue, pages, publisher, ISBN (CrossRef) · keywords (OpenAlex) · abstract (CrossRef, OpenAlex, Semantic Scholar)'; }
  const _dfit = document.getElementById('edit-doi-fit'); if (_dfit) _dfit.textContent = '';
  const _mw = document.getElementById('edit-merge-with'); if (_mw) { _mw.value = ''; document.getElementById('edit-merge-box').open = false; }
  setSelectSafe('edit-status',  ref.verification_status, 'surfaced');
  setSelectSafe('edit-holding', ref.physical_holding,    'none');
  document.getElementById('edit-genre').value              = ref.genre || '';
  // v1.8.31: APA 7 elements
  [['edit-editors', 'editors'], ['edit-event-title', 'event_title'], ['edit-event-place', 'event_place'],
   ['edit-event-date', 'event_date'], ['edit-article-number', 'article_number'], ['edit-original-year', 'original_year'],
   ['edit-edition', 'edition'], ['edit-chapter-number', 'chapter_number'], ['edit-publisher-place', 'publisher_place'], ['edit-translator', 'translator'], ['edit-oclc', 'oclc']]   // v1.8.52
    .forEach(([id, k]) => { const el = document.getElementById(id); if (el) el.value = ref[k] || ''; });
  const _aae = document.getElementById('edit-authors-are-editors');
  if (_aae) _aae.checked = String(ref.authors_are_editors || '').toLowerCase() === 'true';
  // <input type=date> only accepts YYYY-MM-DD; a partial date stays visible in the tooltip
  const _acc = (ref.accessed || '').trim();
  editingAccessed = _acc;
  document.getElementById('edit-accessed').value           = /^\d{4}-\d{2}-\d{2}$/.test(_acc) ? _acc : '';
  document.getElementById('edit-accessed').title           = _acc ? 'Stored: ' + _acc : '';
  document.getElementById('edit-secondary').checked        = String(ref.secondary_citation || '').toLowerCase() === 'true';
  document.getElementById('edit-doi-none').checked         = String(ref.doi_none || '').toLowerCase() === 'true';
  document.getElementById('edit-find-doi-results').style.display = 'none';
  document.getElementById('edit-find-doi-status').textContent = '';
  document.getElementById('edit-cited-via').value          = ref.cited_via || '';
  _showEditors(ref); updateTypeFields('edit');
  fillCiteKeySuggestions();
  attachRefPicker('edit-cited-via');

  const connVal = ref.connections || '';
  document.getElementById('edit-connections').value = connVal.startsWith('<!--') ? '' : connVal;
  document.getElementById('edit-abstract').value            = ref.abstract || '';
  document.getElementById('edit-annotation').value         = ref.annotation || '';
  document.getElementById('edit-user-notes').value         = ref.user_notes || '';
  document.getElementById('edit-argument').value           = ref.argument_connection || '';
  // v1.8.36: Argument Connection is retired; the box shows only while it holds text
  const _af = document.getElementById('edit-argument-field');
  if (_af) _af.style.display = (ref.argument_connection || '').trim() ? '' : 'none';
  const _imf = document.getElementById('edit-imported-field');
  const _imt = document.getElementById('edit-imported-notes');
  if (_imt) _imt.value = ref.imported_notes || '';
  if (_imf) _imf.style.display = (ref.imported_notes || '').trim() ? '' : 'none';
  loadPassageEditor(ref.source_passages || []);   // v1.8.38
  const _kp = document.getElementById('edit-user-notes-keypick');
  if (_kp) { _kp.style.display = 'none'; _kp.innerHTML = ''; }
  // Set reading status segmented selector
  const readingStatus = ref.reading_status || 'unread';
  document.querySelectorAll('.reading-status-btn').forEach(btn => {
    const isActive = btn.dataset.value === readingStatus;
    btn.classList.toggle('active', isActive);
    btn.style.background = isActive ? 'var(--accent)' : 'var(--bg)';
    btn.style.color      = isActive ? '#fff' : 'var(--text)';
  });
  // Clear stale enrich search state from any previous reference
  enrichCandidatesCache = [];
  const enrichPanel = document.getElementById('edit-enrich-candidates');
  if (enrichPanel) enrichPanel.innerHTML = '';
  const enrichQuery = document.getElementById('edit-enrich-query');
  if (enrichQuery) enrichQuery.value = '';
  document.getElementById('edit-modal').style.display      = 'flex';
  _editSnap = _editState();   // v1.8.46
  if (runAnnotate) setTimeout(() => annotateInModal(ref._filename), 300);
}
function closeEditModal() {
  document.getElementById('edit-modal').style.display = 'none';
  editingFilename = null;
  if (_refsDirty) { _refsDirty = false; loadReferences(); }
}
// v1.8.55: the key this reference has, the older ones that still work, and what a save would change.
let _keyTimer = 0, _keySeq = 0;
function keyLine(ref) {
  clearTimeout(_keyTimer); _keySeq++;
  const k = ref.export_key || ref.cite_key || '', old = String(ref.cite_key_aliases || '').split(/[,;\s]+/).filter(x => x && x !== k);
  _keyDraw({ now: k, new: k, also: old, source: ref.export_key_source, cited: (ref.cited_in || []).length });
  if (ref.cite_key && String(ref.year || '').trim()) keyTyped(300);
}
function keyTyped(wait) { clearTimeout(_keyTimer); _keyTimer = setTimeout(keyCheck, wait || 400); }
async function keyCheck() {
  const f = editingFilename, n = ++_keySeq, v = id => document.getElementById('edit-' + id).value; if (!f) return;
  try {
    const r = await fetch('/api/references/' + encodeURIComponent(f) + '/cite-key', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ cite_key: v('cite-key'), authors: v('authors') || (_bookish(v('type')) ? v('editors') : ''), year: v('year'), title: v('title') }) }), d = await r.json();
    if (r.ok && n === _keySeq && f === editingFilename) _keyDraw({ ...d, cited: (((allRefs || []).find(x => x._filename === f) || {}).cited_in || []).length });
  } catch (e) {}
}
function _keyDraw(d) {
  const box = document.getElementById('edit-key-line'); if (!box) return; box.innerHTML = '';
  const row = (t, c) => box.appendChild(_el('div', c ? 'color:' + c : '', t)), at = k => '@' + k;
  if (!d.now) return;
  const cited = d.cited ? ', cited in ' + d.cited + (d.cited === 1 ? ' piece of writing' : ' pieces of writing') : '';
  if (d.new === d.now) row('Key now: ' + at(d.now) + (d.source === 'filename' ? ' (from the file name)' : '') + cited);
  else {
    row('Key now: ' + at(d.now) + cited); row('On save it becomes: ' + at(d.new), 'var(--accent)');
    row(d.keeps ? at(d.now) + ' keeps working in Zettlr.' : '\u26a0 ' + at(d.now) + ' can\u2019t be kept, so documents that cite it need the new one.', d.keeps ? '' : '#c9a832');
  }
  if (d.taken) row('\u26a0 That key already belongs to ' + d.taken, '#c9a832');
  if ((d.also || []).length) row('Older keys that still work: ' + d.also.map(at).join(', '));
  if (d.suggest) { const r = row('The key no longer fits the year or author. ', '#c9a832'), b = _el('a', 'color:var(--accent);cursor:pointer;text-decoration:underline', 'Change it to ' + at(d.suggest)); b.onclick = () => { document.getElementById('edit-cite-key').value = d.suggest; keyCheck(); }; r.appendChild(b); }
}
['cite-key', 'year', 'authors', 'title'].forEach(i => document.getElementById('edit-' + i)?.addEventListener('input', () => keyTyped()));

// v1.8.56: an edited book is stored with its editors as the names it is cited by
// (authors + authors_are_editors). The form shows them where they belong.
const _bookish = t => /^((edited )?book|report)$/i.test(String(t || ''));
function _asStored(p) {
  if (_bookish(p.source_type) && !p.authors && p.editors) return { ...p, authors: p.editors, editors: '', authors_are_editors: 'true' };
  return _bookish(p.source_type) ? { ...p, authors_are_editors: '' } : p;
}
function _showEditors(ref) {
  if (!_bookish(ref.source_type) || String(ref.authors_are_editors || '').toLowerCase() !== 'true' || (String(ref.editors || '').trim() && ref.editors !== ref.authors)) return;
  document.getElementById('edit-editors').value = ref.authors || ''; document.getElementById('edit-authors').value = ''; document.getElementById('edit-authors-are-editors').checked = false;
}
async function saveEdit() {
  if (!editingFilename) return;
  const btn = document.getElementById('edit-save-btn');
  btn.textContent = 'Saving…'; btn.disabled = true;
  let payload = {
    title:               document.getElementById('edit-title').value.trim(),
    authors:             document.getElementById('edit-authors').value.trim(),
    year:                document.getElementById('edit-year').value.trim(),
    source_type:         document.getElementById('edit-type').value,
    url_doi:             document.getElementById('edit-doi').value.trim(),
    keywords:            document.getElementById('edit-keywords').value.trim(),
    verification_status: document.getElementById('edit-status').value,
    reading_status:      document.querySelector('.reading-status-btn.active')?.dataset.value || 'unread',
    needs_review:        false,  // clearing needs_review on save is intentional — researcher has reviewed
    physical_holding:    document.getElementById('edit-holding').value,
    connections:         document.getElementById('edit-connections').value.trim(),
    abstract:            document.getElementById('edit-abstract').value.trim(),
    annotation:          document.getElementById('edit-annotation').value.trim(),
    user_notes:          document.getElementById('edit-user-notes').value.trim(),
    argument_connection: document.getElementById('edit-argument').value.trim(),
    imported_notes:      (document.getElementById('edit-imported-notes')?.value || '').trim(),
    source_passages:     readPassageEditor(),   // v1.8.38
    cite_key:           document.getElementById('edit-cite-key').value.trim(), _keep_old_key: true,   // v1.8.55: the old key goes on working
    journal:            document.getElementById('edit-journal').value.trim(),
    volume:             document.getElementById('edit-volume').value.trim(),
    issue:              document.getElementById('edit-issue').value.trim(),
    pages:              document.getElementById('edit-pages').value.trim(),
    publisher:          document.getElementById('edit-publisher').value.trim(),
    genre:              document.getElementById('edit-genre').value.trim(),
    accessed:           document.getElementById('edit-accessed').value.trim() || (/^\d{4}-\d{2}-\d{2}$/.test(editingAccessed) ? '' : editingAccessed),
    secondary_citation: document.getElementById('edit-secondary').checked ? 'true' : '',
    doi_none:           document.getElementById('edit-doi-none').checked ? 'true' : '',
    cited_via:          document.getElementById('edit-cited-via').value.trim(),
    isbn:               (document.getElementById('edit-isbn')?.value || '').trim(),
    eric_id:            document.getElementById('edit-eric').value.trim(), eric_only: document.getElementById('edit-eric-only').checked ? 'true' : '',
    // v1.8.31: APA 7 elements
    editors:            (document.getElementById('edit-editors')?.value || '').trim(),
    event_title:        (document.getElementById('edit-event-title')?.value || '').trim(),
    event_place:        (document.getElementById('edit-event-place')?.value || '').trim(),
    event_date:         (document.getElementById('edit-event-date')?.value || '').trim(),
    article_number:     (document.getElementById('edit-article-number')?.value || '').trim(),
    original_year:      (document.getElementById('edit-original-year')?.value || '').trim(),
    authors_are_editors: document.getElementById('edit-authors-are-editors')?.checked ? 'true' : '',
    edition: document.getElementById('edit-edition').value.trim(), chapter_number: document.getElementById('edit-chapter-number').value.trim(), publisher_place: document.getElementById('edit-publisher-place').value.trim(),
    translator: document.getElementById('edit-translator').value.trim(), oclc: document.getElementById('edit-oclc').value.trim(),
  };
  payload = _asStored(payload);
  // Belt and braces for the type-wipe bug: never send an empty type.
  if (!payload.source_type) delete payload.source_type;
  try {
    const res  = await fetch('/api/references/' + encodeURIComponent(editingFilename), {
      method: 'PUT', headers: {'Content-Type':'application/json'}, body: JSON.stringify(payload)
    });
    const data = await res.json();
    if (data.status === 'updated') {
      closeEditModal(); await loadRefs();
      // v1.8.40: opened from the prompt: the row there was left as it was before the edit
      if (_libState.prompt && document.getElementById('view-prompt')?.classList.contains('active')) await runLibraryCheck(_libState.prompt);
    }
    else { alert(data.error || 'Save failed'); }
  } catch(e) { alert('Save failed: ' + e.message); }
  btn.textContent = 'Save'; btn.disabled = false;
}


// ── Annotation ────────────────────────────────────────────────────────────
async function annotateInModal(filename) {
  if (!filename) return;
  // Gate: refuse to annotate references still at 'surfaced' status.
  // A model reasoning about a bare title the researcher hasn't even
  // confirmed is real is the highest-confabulation-risk case there is.
  // Verification is the human saying "I've looked at this, it's real" --
  // that should come before any model is allowed to start interpreting it.
  // See seeds.md, "A concrete confabulation, caught."
  const statusEl = document.getElementById('edit-status');
  if (statusEl && statusEl.value === 'surfaced') {
    alert('This reference is still marked "Surfaced" -- not yet verified.\n\nMark it Located or Verified first, so a model isn\'t reasoning about something nobody has confirmed is real. If the academic index has an abstract, try "Enrich from Index" first too -- it gives the model something real to ground on instead of just a title.');
    return;
  }
  const btn         = document.getElementById('edit-annotate-btn');
  const annotField  = document.getElementById('edit-annotation');
  const prevAnnot   = annotField ? annotField.value : '';
  if (btn) { btn.textContent = '\u29d7 Annotating\u2026'; btn.disabled = true; }
  // Show working state in the annotation field itself
  if (annotField) {
    annotField.value = 'Generating annotated bibliography entry\u2026';
    annotField.style.color = 'var(--muted)';
    annotField.disabled = true;
  }
  const localModels = [...activeModels].filter(m => ['deepseek','qwen','mistral','cohere','gemma','llama'].includes(m));
  const allActive   = [...activeModels];
  const models      = localModels.length > 0 ? localModels.slice(0,2) : allActive.length > 0 ? allActive.slice(0,1) : ['deepseek'];
  try {
    const res  = await fetch('/api/references/' + encodeURIComponent(filename) + '/annotate', {
      method: 'POST', headers: {'Content-Type':'application/json'}, body: JSON.stringify({ models })
    });
    const data = await res.json();
    if (annotField) { annotField.style.color = 'var(--text)'; annotField.disabled = false; }
    if (data.status === 'annotated') {
      if (annotField) annotField.value = data.synthesis || '';
      if (btn) { btn.textContent = '\u2713 Done'; setTimeout(() => { btn.textContent = '\u25c6 Generate'; btn.disabled = false; }, 2000); }
    } else {
      if (annotField) annotField.value = prevAnnot;  // restore on error
      if (btn) { btn.textContent = '\u26a0 ' + (data.error || 'Failed'); btn.disabled = false; }
    }
  } catch(e) {
    if (annotField) { annotField.value = prevAnnot; annotField.style.color = 'var(--text)'; annotField.disabled = false; }
    if (btn) { btn.textContent = '\u26a0 Error'; btn.disabled = false; }
  }
}

// ── Enrich from Index — search, then human picks the candidate ────────────────
// Two-step flow: search returns candidates, nothing is written until the
// researcher explicitly selects one. Replaces the old single-shot version
// that auto-picked the top hit -- confirmed in the wild (Ken Bain reference,
// June 30 2026) that a top hit can be a real abstract for the WRONG paper
// (a Portuguese-language review, not the book itself), written silently.
// See seeds.md, "Enrich's false-success bug, and what it revealed."

let enrichCandidatesCache = [];   // holds last search results for selection

async function searchEnrichCandidates(filename) {
  if (!filename) return;
  const btn        = document.getElementById('edit-enrich-btn');
  const panel       = document.getElementById('edit-enrich-candidates');
  const queryInput  = document.getElementById('edit-enrich-query');
  const customQuery = queryInput ? queryInput.value.trim() : '';

  if (btn) { btn.textContent = 'Searching\u2026'; btn.disabled = true; }
  if (panel) { panel.style.display = 'block'; panel.innerHTML = '<div style="font-size:10px;color:var(--muted);font-family:monospace">Searching Semantic Scholar and OpenAlex\u2026</div>'; }

  try {
    const res  = await fetch('/api/references/' + encodeURIComponent(filename) + '/enrich/search', {
      method: 'POST', headers: {'Content-Type':'application/json'},
      body: JSON.stringify({ query: customQuery })
    });
    const data = await res.json();
    enrichCandidatesCache = data.candidates || [];

    if (btn) { btn.textContent = '\ud83d\udd0d Search Index'; btn.disabled = false; }
    renderEnrichCandidates(enrichCandidatesCache, data.query_used, filename);
  } catch(e) {
    if (btn) { btn.textContent = '\ud83d\udd0d Search Index'; btn.disabled = false; }
    if (panel) panel.innerHTML = '<div style="font-size:10px;color:#c94242">Search failed: ' + e.message + '</div>';
  }
}

function renderEnrichCandidates(candidates, queryUsed, filename) {
  const panel = document.getElementById('edit-enrich-candidates');
  if (!panel) return;

  if (!candidates.length) {
    panel.innerHTML = `
      <div style="font-size:10px;color:var(--muted);margin-bottom:8px">
        No results for "${queryUsed}" -- common for older books, essays, and non-indexed work.
        This reference may need a human-written entry instead.
      </div>
      <button class="btn-secondary" style="font-size:10px" onclick="searchEnrichCandidates('${filename}')">&#x21bb; Retry search</button>
    `;
    return;
  }

  const cards = candidates.map((c, idx) => {
    const meta = [c.authors, c.year, c.venue].filter(Boolean).map(escHtml).join(' \u00b7 ');
    return `
      <div style="padding:8px;border:1px solid var(--border);border-radius:4px;margin-bottom:6px;background:var(--surface)">
        <div style="font-size:9px;font-family:monospace;color:var(--muted);margin-bottom:3px">${c.source === 'semantic_scholar' ? 'Semantic Scholar' : 'OpenAlex'}</div>
        <div style="font-weight:600;font-size:11px;margin-bottom:2px">${escHtml(c.title || 'Untitled')}</div>
        <div style="font-size:10px;color:var(--muted);margin-bottom:6px">${meta}</div>
        <div style="font-size:10px;line-height:1.4;margin-bottom:8px;color:var(--text)">${escHtml(c.preview || '')}${c.abstract && c.abstract.length > 220 ? '\u2026' : ''}</div>
        <button class="btn-primary" style="font-size:10px;padding:3px 8px" onclick="selectEnrichCandidate(${idx}, '${escHtml(filename)}')">Use this</button>
      </div>
    `;
  }).join('');

  panel.innerHTML = `
    <div style="font-size:10px;color:var(--muted);margin-bottom:8px">${candidates.length} result(s) for "${queryUsed}" -- pick the correct match, or retry with a different query</div>
    ${cards}
    <button class="btn-secondary" style="font-size:10px;margin-top:4px" onclick="searchEnrichCandidates('${filename}')">&#x21bb; Retry search</button>
  `;
}

// ── selectEnrichCandidate ─────────────────────────────────────────────────────
// Step 2 of the two-step enrich flow: the user picks one of the Semantic
// Scholar / OpenAlex candidates from the search results panel.  Sends the
// selected candidate's data to /api/references/<filename>/enrich to merge
// enriched fields (abstract, DOI, journal, etc.) into the canonical file.
async function selectEnrichCandidate(idx, filename) {
  const candidate = enrichCandidatesCache[idx];
  if (!candidate) return;

  const panel = document.getElementById('edit-enrich-candidates');
  if (panel) panel.innerHTML = '<div style="font-size:10px;color:var(--muted);font-family:monospace">Writing to Abstract field\u2026</div>';

  try {
    const res  = await fetch('/api/references/' + encodeURIComponent(filename) + '/enrich/confirm', {
      method: 'POST', headers: {'Content-Type':'application/json'},
      body: JSON.stringify({ candidate })
    });
    const data = await res.json();

    if (data.status === 'enriched') {
      document.getElementById('edit-abstract').value = candidate.abstract || '';
      const metaEl = document.getElementById('edit-abstract-meta');
      if (metaEl) {
        metaEl.style.display = 'block';
        metaEl.textContent = 'Source: ' + (data.tldr_source || 'academic index') + '\nMatched: "' + (data.matched_title || '') + '"';
      }
      if (panel) panel.innerHTML = '<div style="font-size:10px;color:var(--verified)">\u2713 Written to Abstract field above.</div>';
      await loadRefs();
    } else {
      if (panel) panel.innerHTML = '<div style="font-size:10px;color:#c94242">' + (data.error || 'Write failed') + '</div>';
    }
  } catch(e) {
    if (panel) panel.innerHTML = '<div style="font-size:10px;color:#c94242">Error: ' + e.message + '</div>';
  }
}


// ── Find DOI (v1.8.22 patch) ─────────────────────────────────────────────────
// CrossRef bibliographic search; the researcher picks the match. "Use this
// DOI" saves only the DOI through the normal edit route (normalised, logged
// in history), then runs Re-fetch from DOI, which fills blank fields only.
async function findDoi(filename) {
  if (!filename) return;
  const box = document.getElementById('edit-find-doi-results');
  const status = document.getElementById('edit-find-doi-status');
  status.style.color = 'var(--muted)'; status.textContent = 'Searching CrossRef…';
  box.style.display = 'none'; box.innerHTML = '';
  let data;
  try {
    data = await (await fetch('/api/references/' + encodeURIComponent(filename) + '/doi/search', {
      method: 'POST', headers: {'Content-Type':'application/json'}, body: JSON.stringify({}) })).json();
  } catch (e) { status.textContent = 'Error: ' + e.message; return; }
  if (data.error) { status.style.color = '#c94242'; status.textContent = data.error; return; }
  const c = data.candidates || [], recs = data.records || [];
  const where = (data.checked || ['CrossRef']).join(', ');
  status.textContent = c.length ? 'Pick the work this reference is — or none.'
    : recs.length ? 'No DOI found in ' + where + ', but index records exist (below).'
    : 'No match in ' + where + '. If none exists, tick "No identifier exists": it records that these were searched.';
  if (!c.length && !recs.length) return;
  const q = document.createElement('div');
  q.style.cssText = 'font-family:monospace;font-size:9px;color:var(--muted);margin-bottom:6px';
  q.textContent = 'Searched ' + where + ' for: ' + (data.query_used || '') + ((data.source_errors || []).length ? '  (unreachable: ' + data.source_errors.map(x => x.split(':')[0]).join(', ') + ')' : '');
  box.appendChild(q);
  c.forEach(cand => {
    const row = document.createElement('div');
    row.style.cssText = 'padding:6px 0;border-bottom:1px solid var(--border);font-size:11px';
    const t = document.createElement('div'); t.style.fontWeight = 'bold'; t.textContent = cand.title || '(no title)';
    const m = document.createElement('div'); m.style.cssText = 'color:var(--muted);font-size:10px';
    m.textContent = [cand.authors, cand.year, cand.container, cand.type].filter(Boolean).join(' · ');
    const d = document.createElement('div'); d.style.cssText = 'font-family:monospace;font-size:10px;margin:2px 0';
    d.textContent = cand.doi + (cand.score !== '' && cand.score !== undefined ? '  (score ' + cand.score + ')' : '') + '  · ' + (cand.source || 'CrossRef') + (cand.in_library ? '  — already used by ' + cand.in_library : '');
    const b = document.createElement('button');
    b.className = 'btn-primary'; b.style.cssText = 'font-size:10px;padding:2px 8px'; b.textContent = 'Use this DOI';
    b.onclick = async () => {
      if (cand.in_library && !confirm('This DOI is already on ' + cand.in_library + '. Use it here too?')) return;
      b.disabled = true; b.textContent = 'Saving…';
      const r = await (await fetch('/api/references/' + encodeURIComponent(filename), {
        method: 'PUT', headers: {'Content-Type':'application/json'}, body: JSON.stringify({ url_doi: cand.doi, doi_none: '' }) })).json();
      if (r.error) { alert(r.error); b.disabled = false; b.textContent = 'Use this DOI'; return; }
      _refsDirty = true;
      document.getElementById('edit-doi').value = cand.doi;
      document.getElementById('edit-doi-none').checked = false;
      box.style.display = 'none';
      status.style.color = 'var(--verified)'; status.textContent = '✓ DOI saved. Filling blank fields from CrossRef…';
      await doiRefetch(filename);
    };
    row.appendChild(t); row.appendChild(m); row.appendChild(d); row.appendChild(b);
    box.appendChild(row);
  });
  // v1.8.26: records with no DOI still carry journal / volume / pages and an
  // index ID. "Use this record" fills BLANK fields only.
  if (recs.length) {
    const h = document.createElement('div');
    h.style.cssText = 'font-size:10px;font-weight:bold;margin-top:8px';
    h.textContent = 'Index records without a DOI';
    box.appendChild(h);
  }
  recs.forEach(rec => {
    const row = document.createElement('div');
    row.style.cssText = 'padding:6px 0;border-bottom:1px solid var(--border);font-size:11px';
    const t = document.createElement('div'); t.style.fontWeight = 'bold'; t.textContent = rec.title || '(no title)';
    const m = document.createElement('div'); m.style.cssText = 'color:var(--muted);font-size:10px';
    m.textContent = [rec.authors, rec.year, rec.container, rec.volume ? 'vol. ' + rec.volume : '', rec.pages ? 'pp. ' + rec.pages : '', rec.source + (rec.s2_id ? ' Corpus ID ' + rec.s2_id : rec.openalex_id ? ' ' + rec.openalex_id : '')].filter(Boolean).join(' · ');
    const b = document.createElement('button');
    b.className = 'btn-secondary'; b.style.cssText = 'font-size:10px;padding:2px 8px;margin-top:2px'; b.textContent = 'Use this record (fills blank fields)';
    b.onclick = async () => {
      const ref = (allRefs || []).find(x => x._filename === filename) || {};
      const map = { journal: rec.container, volume: rec.volume, issue: rec.issue, pages: rec.pages, s2_id: rec.s2_id, openalex_id: rec.openalex_id, author_orcids: rec.author_orcids };
      const payload = { _source: rec.source };
      Object.entries(map).forEach(([k, v]) => { if (v && !String(ref[k] || '').trim()) payload[k] = v; });
      if (Object.keys(payload).length === 1) { b.textContent = 'Nothing blank to fill'; return; }
      b.disabled = true; b.textContent = 'Saving…';
      const r = await (await fetch('/api/references/' + encodeURIComponent(filename), { method: 'PUT', headers: {'Content-Type':'application/json'}, body: JSON.stringify(payload) })).json();
      b.textContent = r.error ? 'Failed: ' + r.error : '✓ Filled: ' + Object.keys(payload).filter(k => k !== '_source').join(', ');
      if (!r.error) _refsDirty = true;
    };
    row.appendChild(t); row.appendChild(m); row.appendChild(b);
    box.appendChild(row);
  });
  box.style.display = '';
}

// ── DOI re-fetch — backfill citation fields from CrossRef ────────────────────
async function doiRefetch(filename, confirm) {
  if (!filename) return;
  if (_oclcMove('edit-doi')) return enrichFrom('oclc', filename);
  const btn    = document.getElementById('edit-doi-refetch-btn');
  const status = document.getElementById('edit-doi-refetch-status');
  const force = document.getElementById('edit-doi-refetch-force').checked;
  btn.textContent = 'Fetching…'; btn.disabled = true;
  status.textContent = ''; let data = null;
  try {
    // v1.8.28: the button sits next to the DOI field, so use what is typed
    // there. A changed DOI is saved first (edit history records it).
    const typed = (document.getElementById('edit-doi')?.value || '').trim();
    const stored = String(((allRefs || []).find(r => r._filename === filename) || {}).url_doi || '').trim();
    if (typed && typed !== stored) {
      const sv = await (await fetch('/api/references/' + encodeURIComponent(filename), { method: 'PUT', headers: {'Content-Type':'application/json'}, body: JSON.stringify({ url_doi: typed, _source: 'researcher' }) })).json();
      if (sv.error) throw new Error('could not save the DOI first: ' + sv.error);
      const r0 = (allRefs || []).find(r => r._filename === filename); if (r0) r0.url_doi = typed;
    }
    // v1.8.53: a link that isn't a DOI (arXiv, PubMed, ERIC, WorldCat, a publisher's page)
    if (typed && !/^(https?:\/\/(dx\.)?doi\.org\/|doi:\s*)?10\.\d{4,9}\//i.test(typed)) { btn.textContent = '🔄 Enrich from DOI'; btn.disabled = false; return enrichFrom('link', filename); }
    const res  = await fetch('/api/references/' + encodeURIComponent(filename) + '/enrich/doi-refetch', {
      method: 'POST', headers: {'Content-Type':'application/json'}, body: JSON.stringify({ force, confirm: confirm === true })
    });
    data = await res.json();
    if (data.status === 'mismatch') {   // v1.8.44: nothing was filled in
      status.style.color = '#c9a832';
      status.textContent = '\u26a0 Your reference and the DOI differ. Nothing was filled in.'; const _fd = document.getElementById('edit-find-doi-status'); if (_fd && _fd.textContent) _fd.textContent = '\u2713 DOI saved.';
      openDoiCheck(filename, data);
    } else if (data.status === 'refetched') {
      status.style.color = 'var(--verified)';
      status.textContent = '✓ Updated: ' + data.updated_fields.join(', ') + '. ' + _enrichNotes(data);
      _refsDirty = true;
      // Refresh the edit form fields with new values
      const clean = !_editTouched();   // v1.8.54: nothing typed, so draw the whole form again
      await loadRefs();
      const ref = allRefs.find(r => r._filename === filename), said = status.textContent;
      if (ref && clean && editingFilename === filename) { openEditModal(ref); status.style.color = 'var(--verified)'; status.textContent = said; }
      else if (ref && editingFilename === filename) {
        [['title', 'title'], ['abstract', 'abstract'], ['journal', 'journal'], ['volume', 'volume'], ['issue', 'issue'], ['pages', 'pages'], ['publisher', 'publisher'], ['year', 'year'], ['authors', 'authors'], ['isbn', 'isbn'], ['keywords', 'keywords'], ['editors', 'editors'], ['article-number', 'article_number'], ['event-title', 'event_title'], ['event-place', 'event_place'], ['event-date', 'event_date']].forEach(([id, k]) => { const el = document.getElementById('edit-' + id); if (el && data.updated_fields.includes(k)) el.value = ref[k] || ''; });
        if (data.updated_fields.includes('type')) { setSelectSafe('edit-type', ref.source_type, 'journal'); updateTypeFields('edit'); }
        _showEditors(ref);
      }
    } else if (data.status === 'no_changes') {
      status.style.color = 'var(--muted)';
      status.textContent = ((data.notes || []).length ? 'Nothing new to fill in. ' : 'All fields already populated. ') + _enrichNotes(data);
    } else {
      status.style.color = '#c94242';
      status.textContent = data.error || 'Re-fetch failed';
    }
  } catch(e) {
    status.style.color = '#c94242';
    status.textContent = 'Error: ' + e.message;
  }
  btn.textContent = '🔄 Enrich from DOI'; btn.disabled = false;
  if (data && data.status !== 'mismatch') _seeBoth(data, status, filename);
  if (data && (data.offers || []).length) offerWords(filename, data.offers);
}
const _enrichNotes = d => [d.kept, (d.differs || []).length ? 'Kept yours where the record differs: ' + d.differs.join(', ') + '.' : '', ...(d.notes || [])].filter(Boolean).join(' ');
const _seeBoth = (d, el, f) => { if (d && el && ((d.differs || []).length || d.kept)) { const a = _el('a', 'color:var(--accent);cursor:pointer;text-decoration:underline;margin-left:4px', 'See both'); a.onclick = () => openDoiCheck(f); el.appendChild(a); } };
// Override, but the abstract or keywords may be your own words: ask first.
function offerWords(filename, offers) {
  const o = offers[0]; if (!o) return;
  const box = _overlay('offer-words', 'Use ' + o.from + '\u2019s ' + o.field + '?');
  [['Yours', o.yours], [o.from, o.theirs]].forEach(([k, t]) => { box.appendChild(_el('div', 'font-size:11px;font-weight:bold;margin-top:10px', k)); box.appendChild(_el('div', 'font-size:12px;line-height:1.5;max-height:180px;overflow:auto;white-space:pre-wrap', t)); });
  const foot = _el('div', 'display:flex;gap:8px;margin-top:14px;align-items:center'), msg = _el('span', 'font-size:11px;color:#c9a832');
  const next = () => { document.getElementById('offer-words')?.remove(); offerWords(filename, offers.slice(1)); };
  const yes = _el('button', 'font-size:11px', 'Yes'), no = _el('button', 'font-size:11px', 'No, keep mine'); yes.className = 'btn-primary'; no.className = 'btn-secondary'; no.onclick = next;
  yes.onclick = async () => {
    yes.disabled = true;
    try {
      const body = o.field === 'abstract' ? { abstract: o.theirs, abstract_source: o.source, _source: o.from } : { keywords: o.theirs, _keywords_source: o.source, _source: o.from };
      const r = await fetch('/api/references/' + encodeURIComponent(filename), { method: 'PUT', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body) }); if (!r.ok) throw new Error((await r.json()).error || 'not saved');
      const el = document.getElementById('edit-' + o.field), was = !_editTouched(); await loadReferences();
      if (editingFilename === filename && el) { el.value = o.theirs; if (was) _editSnap = _editState(); const st = document.getElementById('edit-doi-refetch-status'); if (st) { st.style.color = 'var(--verified)'; st.textContent = '\u2713 ' + o.field.charAt(0).toUpperCase() + o.field.slice(1) + ' replaced from ' + o.from + '. Yours is in the edit history.'; } }
      next();
    } catch (e) { msg.textContent = e.message; yes.disabled = false; }
  };
  [yes, no, msg].forEach(x => foot.appendChild(x)); box.appendChild(foot);
}

// ── annotateRef ──────────────────────────────────────────────────────────────
// Triggers the multi-model annotation council for a single reference.
// Sends the ref's filename to /api/annotate, which fans out to the active
// model list, runs synthesis, and writes the annotation back to the
// canonical .md file.  Button text shows progress ("Annotating...") and
// reverts on completion.  Refuses to annotate surfaced (confabulated) refs.
async function annotateRef(filename, btn) {
  if (!filename) return;
  const originalText = btn.textContent;
  btn.textContent = 'Annotating\u2026'; btn.disabled = true;
  const localModels = [...activeModels].filter(m => ['deepseek','qwen','mistral','cohere','gemma','llama'].includes(m));
  const allActive   = [...activeModels];
  const models      = localModels.length > 0 ? localModels.slice(0,2) : allActive.length > 0 ? allActive.slice(0,1) : ['deepseek'];
  try {
    const res  = await fetch('/api/references/' + encodeURIComponent(filename) + '/annotate', {
      method: 'POST', headers: {'Content-Type':'application/json'}, body: JSON.stringify({ models })
    });
    const data = await res.json();
    if (data.status === 'annotated') {
      btn.textContent = '\u2713 Annotated'; btn.style.color = 'var(--verified)';
      await loadRefs();
      setTimeout(() => { btn.textContent = originalText; btn.style.color = ''; btn.disabled = false; }, 3000);
    } else {
      btn.textContent = '\u26a0 ' + (data.error || 'Failed'); btn.style.color = '#c94242';
      setTimeout(() => { btn.textContent = originalText; btn.style.color = ''; btn.disabled = false; }, 4000);
    }
  } catch(e) {
    btn.textContent = '\u26a0 ' + e.message; btn.style.color = '#c94242';
    setTimeout(() => { btn.textContent = originalText; btn.style.color = ''; btn.disabled = false; }, 4000);
  }
}


// ── Library intelligence (alias — do not remove) ──────────────────────────
function runLibrarySynthesis() { runIntelSynthesis(); }


// ── Tag and connection autocomplete ──────────────────────────────────────
// ── Disposition slider ────────────────────────────────────────────────────────
const DISPOSITION_LABELS  = ['build', 'balance', 'challenge'];
const DISPOSITION_DISPLAY = ['Build', 'Balance', 'Challenge'];
const DISPOSITION_DESCS   = [
  'Generative — extend connections, find supporting threads, surface what fits.',
  'Honest — engage with both where the argument holds and where it needs work.',
  'Adversarial — find the weakest point and press it. Do not validate.',
];
function updateDisposition(val) {
  const idx    = parseInt(val);
  const label  = document.getElementById('disposition-label');
  const desc   = document.getElementById('disposition-desc');
  if (label) label.textContent = DISPOSITION_DISPLAY[idx] || 'Balance';
  if (desc)  desc.textContent  = DISPOSITION_DESCS[idx]   || '';
  // v1.8.39: only this key; sending the whole file back could undo another save
  fetch('/api/settings', { method:'POST', headers:{'Content-Type':'application/json'}, body:JSON.stringify({ disposition: DISPOSITION_LABELS[idx] || 'balance' }) }).catch(() => {});
}
(async () => {
  try {
    const res  = await fetch('/api/settings');
    const data = await res.json();
    const disp = data.disposition || 'balance';
    const idx  = DISPOSITION_LABELS.indexOf(disp);
    const slider = document.getElementById('disposition-slider');
    const label  = document.getElementById('disposition-label');
    const desc   = document.getElementById('disposition-desc');
    if (slider) slider.value = idx >= 0 ? idx : 1;
    if (label)  label.textContent = DISPOSITION_DISPLAY[idx >= 0 ? idx : 1];
    if (desc)   desc.textContent  = DISPOSITION_DESCS[idx >= 0 ? idx : 1];
  } catch(e) {}
})();

// ── Active framing preview ────────────────────────────────────────────────────
// Shows the active project's framing below the scope row so the researcher
// can see what context will be injected without leaving the prompt view.
let _framingPreviewExpanded = false;
let _framingCache = {};  // slug → framing text

async function updateFramingPreview() {
  const slug = document.getElementById('session-project-select')?.value?.trim();
  const el   = document.getElementById('framing-preview');
  if (!el) return;
  if (!slug) { el.style.display = 'none'; return; }

  // Use cache if available
  let framing = _framingCache[slug];
  if (!framing) {
    try {
      const res  = await fetch('/api/projects');
      const data = await res.json();
      const proj = data.find(p => (p.slug || (p._filename||'').replace('.md','')) === slug);
      framing = proj?.framing || '';
      _framingCache[slug] = framing;
    } catch(e) { framing = ''; }
  }

  if (!framing) { el.style.display = 'none'; return; }

  el.style.display = 'block';
  if (_framingPreviewExpanded) {
    el.textContent = framing;
  } else {
    el.textContent = framing.slice(0, 100) + (framing.length > 100 ? '\u2026 (click to expand)' : '');
  }
}

function toggleFramingPreview() {
  _framingPreviewExpanded = !_framingPreviewExpanded;
  updateFramingPreview();
}

// ── Argument Connection // autocomplete ──────────────────────────────────────
async function argConnectionAutocomplete(textarea) {
  const val  = textarea.value;
  const pos  = textarea.selectionStart;
  const suggestions = document.getElementById('arg-suggestions');
  if (!suggestions) return;
  const before  = val.slice(0, pos);
  const lastSep = before.lastIndexOf('//');
  if (lastSep === -1) { suggestions.style.display = 'none'; return; }
  const afterSep = before.slice(lastSep + 2).trimStart();
  if (before.slice(lastSep + 2).includes(':')) { suggestions.style.display = 'none'; return; }
  try {
    const res  = await fetch('/api/projects');
    const data = await res.json();
    const slugs = data.filter(p => !p.archived).map(_slugOf).filter(Boolean);
    const matches = slugs.filter(s => s.toLowerCase().startsWith(afterSep.toLowerCase()));
    if (!matches.length) { suggestions.style.display = 'none'; return; }
    suggestions.innerHTML = '';
    suggestions.style.display = 'block';
    matches.forEach(slug => {
      const item = document.createElement('div');
      item.style.cssText = 'padding:6px 10px;cursor:pointer;font-family:monospace;font-size:11px;color:var(--text)';
      item.textContent = slug + ': ';
      item.onmousedown = (e) => {
        e.preventDefault();
        const insertAt = lastSep + 2;
        const newVal = val.slice(0, insertAt) + slug + ': ' + val.slice(pos);
        textarea.value = newVal;
        textarea.selectionStart = textarea.selectionEnd = insertAt + slug.length + 2;
        suggestions.style.display = 'none';
      };
      item.onmouseover = () => item.style.background = 'var(--border)';
      item.onmouseout  = () => item.style.background = '';
      suggestions.appendChild(item);
    });
  } catch(e) { suggestions.style.display = 'none'; }
}
document.addEventListener('click', e => {
  const s = document.getElementById('arg-suggestions');
  if (s && !s.contains(e.target) && e.target.id !== 'edit-argument') s.style.display = 'none';
});

let _allTags = [], _allConns = [];
async function loadAutocomplete() {
  try {
    const [tr, cr] = await Promise.all([fetch('/api/keywords'), fetch('/api/connections')]);
    _allTags  = await tr.json();
    _allConns = await cr.json();
  } catch(e) {}
}
loadAutocomplete();

function tagAutocomplete(input) {
  const parts   = input.value.split(',');
  const current = parts[parts.length - 1].trim().toLowerCase();
  const box     = document.getElementById('tag-suggestions');
  if (!current || current.length < 1) { box.style.display = 'none'; return; }
  const matches = _allTags.filter(t => t.startsWith(current) && !parts.slice(0,-1).map(p=>p.trim()).includes(t));
  if (!matches.length) { box.style.display = 'none'; return; }
  box.innerHTML = '';
  matches.slice(0,6).forEach(m => {
    const opt = document.createElement('div');
    opt.style.cssText = 'padding:5px 10px;cursor:pointer;font-size:12px;font-family:monospace';
    opt.textContent = m;
    opt.onmousedown = (e) => {
      e.preventDefault();
      parts[parts.length - 1] = m;
      input.value = parts.join(', ') + ', ';
      box.style.display = 'none';
    };
    box.appendChild(opt);
  });
  box.style.display = 'block';
}

function connAutocomplete(textarea) {
  const lines   = textarea.value.split('\n');
  const current = lines[lines.length - 1].split('|')[0].trim().toLowerCase();
  const box     = document.getElementById('conn-suggestions');
  if (!current || current.length < 1) { box.style.display = 'none'; return; }
  const matches = _allConns.filter(c => c.startsWith(current) && !_archivedLabel('project', c));
  if (!matches.length) { box.style.display = 'none'; return; }
  box.innerHTML = '';
  matches.slice(0,5).forEach(m => {
    const opt = document.createElement('div');
    opt.style.cssText = 'padding:5px 10px;cursor:pointer;font-size:12px;font-family:monospace';
    opt.textContent = m;
    opt.onmousedown = (e) => {
      e.preventDefault();
      lines[lines.length - 1] = m + ' | ';
      textarea.value = lines.join('\n');
      box.style.display = 'none';
    };
    box.appendChild(opt);
  });
  box.style.display = 'block';
}

document.addEventListener('click', () => {
  const tb = document.getElementById('tag-suggestions');
  const cb = document.getElementById('conn-suggestions');
  if (tb) tb.style.display = 'none';
  if (cb) cb.style.display = 'none';
});

async function launchPromptFromRef(filename) {
  // Build a prompt from the reference, using the active project framing as context
  // if a project is selected. Falls back to a generic editable template if not.
  // Tags from the reference are injected so the researcher sees the conceptual frame.
  const ref = allRefs.find(r => r._filename === filename);
  if (!ref) return;
  showView('prompt', document.querySelectorAll('.nav-btn')[0]);
  const input = document.getElementById('prompt-input');

  const activeProjectSlug = document.getElementById('session-project-select')?.value?.trim() || '';
  const refCitation = ref.authors + ' (' + ref.year + '). ' + ref.title + '.';
  const refTags     = (ref.keywords || '').split(',').map(t => t.trim()).filter(Boolean).join(', ');
  const tagsLine    = refTags ? '\nTags: ' + refTags : '';

  if (activeProjectSlug) {
    // Fetch projects to find framing for the active project
    let framing = '';
    try {
      const res  = await fetch('/api/projects');
      const data = await res.json();
      const proj = (Array.isArray(data) ? data : (data.projects || []))
        .find(p => (p.slug || (p._filename || '').replace('.md', '')) === activeProjectSlug);
      framing = proj?.framing || '';
    } catch(e) {}

    if (framing) {
      input.value = 'How does this source speak to the following research framing?\n\n' +
        'FRAMING: ' + framing + '\n\n' +
        'SOURCE: ' + refCitation + tagsLine;
    } else {
      // Project selected but no framing set -- nudge researcher to add one
      input.value = 'How does this source contribute to project \u201c' + activeProjectSlug + '\u201d?\n' +
        '(Tip: add a framing to this project to sharpen this prompt automatically.)\n\n' +
        'SOURCE: ' + refCitation + tagsLine;
    }
  } else {
    // No project selected -- generic editable template
    input.value = 'What does this source argue, and why does it matter to my research?\n\n' +
      'SOURCE: ' + refCitation + tagsLine;
  }

  input.dispatchEvent(new Event('input'));
}


// ── Projects ──────────────────────────────────────────────────────────────
// ── Project slug autocomplete ─────────────────────────────────────────────────
async function populateProjectSlugs() {
  try {
    const data = await (await fetch('/api/projects')).json(), dl = document.getElementById('project-slugs-list');
    _remember('project', data);
    if (!dl) return;
    dl.innerHTML = ''; data.filter(p => !p.archived).forEach(p => dl.appendChild(_opt(_slugOf(p), p.label || _slugOf(p))));
  } catch(e) {}
}

async function loadProjects() {
  const res  = await fetch('/api/projects');
  const data = await res.json();
  const list = document.getElementById('project-list');
  if (!data.length) {
    list.innerHTML = '<div style="text-align:center;padding:40px;color:var(--muted);font-family:monospace;font-size:12px">No projects yet — create one above, or add a connection slug to a reference</div>';
    return;
  }
  populateRefProjectFilter(data);
  populateSynthProjectDropdown(data);
  populateNoteProjectFilter(data);
  populateSessionScopeSelectors(data);
  populateIngestProjectSelect(data);
  list.innerHTML = '';
  if (data.every(p => p.archived)) list.appendChild(_el('div', 'text-align:center;padding:24px;color:var(--muted);font-family:monospace;font-size:12px', 'Every project is archived. Add one above, or reactivate one below.'));
  data.filter(p => !p.archived).forEach(p => {
    const slug  = p.slug || p.name || (p._filename || '').replace('.md','');
    const label = p.label || slug;
    const card  = document.createElement('div');
    card.style.cssText = 'border:1px solid var(--border);border-left:3px solid var(--accent);border-radius:6px;padding:14px 16px;margin-bottom:10px;background:var(--surface)';
    const headerRow = document.createElement('div');
    headerRow.style.cssText = 'display:flex;align-items:baseline;justify-content:space-between;margin-bottom:4px';
    const labelEl = document.createElement('div');
    labelEl.style.cssText = 'font-family:Georgia,serif;font-size:15px;font-weight:bold;color:var(--text)';
    labelEl.textContent = label;
    const rightRow = document.createElement('div');
    rightRow.style.cssText = 'display:flex;gap:6px;align-items:center';
    const slugChip = document.createElement('span');
    slugChip.style.cssText = 'font-family:monospace;font-size:10px;color:var(--accent);background:var(--accent)11;border:1px solid var(--accent)44;padding:2px 7px;border-radius:3px';
    slugChip.textContent = slug;
    const editBtn = document.createElement('button');
    editBtn.className = 'ref-action';
    editBtn.textContent = 'Edit';
    editBtn.onclick = () => openProjectEdit(p);
    const openBtn = document.createElement('button');   // v1.8.34: project page
    openBtn.className = 'ref-action';
    openBtn.textContent = 'Open';
    openBtn.title = 'Writing, notes, references and sessions in this project; move items; Export for Zotero';
    openBtn.onclick = () => openProjectPage(slug, label);
    const archBtn = _el('button', '', 'Archive'); archBtn.className = 'ref-action'; archBtn.title = 'Put it away. Nothing is deleted or disconnected'; archBtn.onclick = () => archiveProject(p);
    rightRow.appendChild(slugChip); rightRow.appendChild(openBtn); rightRow.appendChild(editBtn); rightRow.appendChild(archBtn);
    headerRow.appendChild(labelEl); headerRow.appendChild(rightRow);
    const framingEl = document.createElement('div');
    framingEl.style.cssText = 'font-size:12px;color:var(--muted);font-style:italic;margin:6px 0 4px';
    framingEl.textContent = p.framing || '— no framing set';
    const abstractEl = document.createElement('div');
    abstractEl.style.cssText = 'font-size:12px;color:var(--text);margin:0 0 8px;line-height:1.5';
    abstractEl.textContent = p.abstract || '';
    abstractEl.style.display = p.abstract ? 'block' : 'none';
    const refsEl = document.createElement('div');
    refsEl.style.cssText = 'font-size:11px;font-family:monospace;color:var(--muted)';
    const projSlug = p.slug || (p._filename || '').replace('.md','');
    if (p.ref_count) {
      const refLink = document.createElement('span');
      refLink.style.cssText = 'color:var(--accent);cursor:pointer;text-decoration:underline dotted';
      refLink.textContent = p.ref_count + ' connected reference' + (p.ref_count !== 1 ? 's' : '');
      refLink.onclick = () => {
        showView('references', document.querySelector('.nav-btn[onclick*="references"]'));
        setTimeout(() => {
          const projFilter = document.getElementById('ref-project-filter');
          if (projFilter) { projFilter.value = projSlug; filterRefs(); }
        }, 300);
      };
      refsEl.appendChild(refLink);
      if (p.ref_titles && p.ref_titles.length) {
        const titlesEl = document.createElement('div');
        titlesEl.style.cssText = 'font-size:10px;color:var(--muted);margin-top:3px';
        titlesEl.textContent = p.ref_titles.join(' · ') + (p.ref_count > 5 ? ' +more' : '');
        refsEl.appendChild(titlesEl);
      }
    } else {
      refsEl.textContent = 'No references connected yet — add this slug to a reference\u2019s Connections field';
    }
    // Research Onion panel
    const onionEl = document.createElement('div');
    onionEl.style.cssText = 'margin-top:8px;padding-top:6px;border-top:1px solid var(--border)';
    const onion = p.research_onion || {};
    const ONION_LAYERS = [
      {key:'philosophy', label:'Philosophy'},
      {key:'approach', label:'Approach'},
      {key:'methodological_choice', label:'Method'},
      {key:'strategy', label:'Strategy'},
      {key:'time_horizon', label:'Time Horizon'},
      {key:'techniques', label:'Techniques'}
    ];
    const hasAny = ONION_LAYERS.some(l => {
      const d = onion[l.key]; return d && ((d.selected && d.selected.length) || d.rationale);
    });
    if (hasAny) {
      const toggle = document.createElement('div');
      toggle.style.cssText = 'font-family:monospace;font-size:10px;color:var(--muted);cursor:pointer;text-transform:uppercase;letter-spacing:.06em';
      toggle.innerHTML = '&#9656; Research Onion';
      const body = document.createElement('div');
      body.style.cssText = 'display:none;margin-top:6px';
      toggle.onclick = () => { body.style.display = body.style.display === 'none' ? 'block' : 'none'; toggle.innerHTML = body.style.display === 'none' ? '&#9656; Research Onion' : '&#9662; Research Onion'; };
      ONION_LAYERS.forEach(l => {
        const d = onion[l.key] || {};
        const sel = (d.selected || []).map(s => s.replace(/_/g,' ')).join(', ');
        if (!sel && !d.rationale) return;
        const row = document.createElement('div');
        row.style.cssText = 'display:flex;gap:6px;margin-bottom:3px;font-size:11px;line-height:1.4';
        row.innerHTML = '<span style="font-weight:600;color:var(--muted);min-width:72px;flex-shrink:0">' + l.label + '</span>' +
          '<span style="color:var(--text)">' + (sel || '<em style="color:var(--muted)">unset</em>') +
          (d.rationale ? ' <span style="color:var(--muted);font-style:italic"> — ' + d.rationale + '</span>' : '') + '</span>';
        body.appendChild(row);
      });
      onionEl.appendChild(toggle);
      onionEl.appendChild(body);
    } else {
      onionEl.innerHTML = '<div style="font-family:monospace;font-size:10px;color:var(--muted);text-transform:uppercase;letter-spacing:.06em;opacity:.5">Research Onion — not set</div>';
    }
    const footerEl = document.createElement('div');
    footerEl.style.cssText = 'font-size:10px;font-family:monospace;color:var(--muted);margin-top:8px;padding-top:6px;border-top:1px solid var(--border)';
    footerEl.textContent = 'Created ' + (p.created_at || '').slice(0,16).replace('T',' ') + ' UTC';
    card.appendChild(headerRow); card.appendChild(framingEl); card.appendChild(abstractEl);
    // v1.8.40: the project's PhDuffins
    const phEl = _el('div', 'margin:6px 0;font-size:11px;display:flex;gap:5px;flex-wrap:wrap;align-items:center');
    const phOpen = _phBtn('PhDuffins', () => openPhduffinList(slug, label), 'Your own terms for this project: list, add, paste'); phEl.appendChild(phOpen);
    loadPhduffins().then(all => all.filter(x => !x.projects.length || x.projects.includes(slug)).slice(0, 14).forEach(x => { const c = _el('span', 'cursor:pointer;border:1px solid var(--border);border-radius:9px;padding:1px 8px' + (x.definition ? '' : ';border-style:dashed'), x.name); c.title = x.definition || 'Not defined yet'; c.onclick = () => openPhduffin(x.id); phEl.appendChild(c); }));
    card.appendChild(refsEl); card.appendChild(phEl); card.appendChild(onionEl); card.appendChild(footerEl);
    list.appendChild(card);
  });
  _archivedShelf(list, 'projects', data.filter(p => p.archived), p => [p.label || _slugOf(p), [_slugOf(p), p.ref_count ? p.ref_count + ' reference' + (p.ref_count > 1 ? 's' : '') : '']],
    p => [['Open', () => openProjectPage(_slugOf(p), p.label || _slugOf(p))], ['Reactivate', async () => { const d = await _archivePost('projects', _slugOf(p), { archived: false }); if (d) { await loadProjects(); refreshWritingPicker(); _shelfSay('projects', (p.label || _slugOf(p)) + ' is back' + (d.writing.length ? ', with ' + d.writing.map(w => '\u201c' + w.title + '\u201d').join(', ') : '') + '.'); } }]]);
  // Populate intelligence project filter
  const sel = document.getElementById('intelligence-project-filter');
  if (sel) _fillFilter(sel, data, [['', 'All references']], p => (p.label || _slugOf(p)) + ' (' + _slugOf(p) + ')');
}

function createProject() {
  const label     = document.getElementById('new-project-label').value.trim();
  if (!label) return;
  const slugInput = document.getElementById('new-project-slug');
  if (!slugInput.value.trim())
    slugInput.value = label.toLowerCase().replace(/[^a-z0-9]+/g,'-').replace(/^-|-$/g,'').slice(0,30);
  document.getElementById('new-project-framing').style.display = 'block';
}
function cancelNewProject() {
  document.getElementById('new-project-framing').style.display = 'none';
  document.getElementById('new-project-label').value = '';
  document.getElementById('new-project-slug').value  = '';
}
async function saveNewProject() {
  const label   = document.getElementById('new-project-label').value.trim();
  const slug    = document.getElementById('new-project-slug').value.trim();
  const framing = document.getElementById('project-framing-input').value.trim();
  if (!label && !slug) return;
  await fetch('/api/projects', { method: 'POST', headers: {'Content-Type':'application/json'}, body: JSON.stringify({ label, slug, framing }) });
  document.getElementById('new-project-label').value = '';
  document.getElementById('new-project-slug').value  = '';
  document.getElementById('project-framing-input').value = '';
  document.getElementById('new-project-framing').style.display = 'none';
  loadProjects();
  loadAutocomplete();
}

let _editingProjectSlug = null;
const ONION_LAYER_KEYS = ['philosophy','approach','methodological_choice','strategy','time_horizon','techniques'];
function openProjectEdit(p) {
  _editingProjectSlug = p.slug || p.name || p._filename.replace('.md','');
  document.getElementById('proj-edit-label').value    = p.label || _editingProjectSlug;
  document.getElementById('proj-edit-slug').value     = p.slug || _editingProjectSlug;
  document.getElementById('proj-edit-framing').value  = p.framing || '';
  document.getElementById('proj-edit-abstract').value = p.abstract || '';
  document.getElementById('proj-edit-context').value  = p.researcher_context || '';
  // Populate onion fields
  const onion = p.research_onion || {};
  ONION_LAYER_KEYS.forEach(k => {
    const d = onion[k] || {};
    const sel = document.getElementById('onion-sel-' + k);
    const customIn = document.getElementById('onion-custom-' + k);
    const ratIn = document.getElementById('onion-rat-' + k);
    if (sel) {
      const selected = d.selected || [];
      const stdOpts = Array.from(sel.options).map(o => o.value);
      const customs = [];
      Array.from(sel.options).forEach(o => o.selected = false);
      selected.forEach(v => {
        if (stdOpts.includes(v)) { sel.querySelector('option[value="' + v + '"]').selected = true; }
        else { customs.push(v); }
      });
      if (customIn) customIn.value = customs.join(', ');
    }
    if (ratIn) ratIn.value = d.rationale || '';
  });
  document.getElementById('onion-edit-body').style.display = 'none';
  document.getElementById('proj-edit-modal').style.display = 'flex';
}
function _collectOnionData() {
  const onion = {};
  ONION_LAYER_KEYS.forEach(k => {
    const sel = document.getElementById('onion-sel-' + k);
    const customIn = document.getElementById('onion-custom-' + k);
    const ratIn = document.getElementById('onion-rat-' + k);
    const selected = sel ? Array.from(sel.selectedOptions).map(o => o.value) : [];
    if (customIn && customIn.value.trim()) {
      customIn.value.split(',').map(s => s.trim()).filter(Boolean).forEach(c => {
        const slug = c.toLowerCase().replace(/[^a-z0-9]+/g,'_').replace(/^_|_$/g,'');
        if (slug && !selected.includes(slug)) selected.push(slug);
      });
    }
    onion[k] = { selected, rationale: (ratIn ? ratIn.value.trim() : '') };
  });
  return onion;
}
function closeProjectEdit() {
  document.getElementById('proj-edit-modal').style.display = 'none';
  _editingProjectSlug = null;
}
async function saveProjectEdit() {
  if (!_editingProjectSlug) return;
  const btn = document.getElementById('proj-edit-save-btn');
  btn.textContent = 'Saving…'; btn.disabled = true;
  await fetch('/api/projects/' + encodeURIComponent(_editingProjectSlug), {
    method: 'PUT', headers: {'Content-Type':'application/json'},
    body: JSON.stringify({
      label:    document.getElementById('proj-edit-label').value.trim(),
      slug:     document.getElementById('proj-edit-slug').value.trim(),
      framing:  document.getElementById('proj-edit-framing').value.trim(),
      abstract: document.getElementById('proj-edit-abstract').value.trim(),
      researcher_context: document.getElementById('proj-edit-context').value.trim(),
      research_onion: _collectOnionData(),
    })
  });
  btn.textContent = 'Save'; btn.disabled = false;
  closeProjectEdit();
  await loadProjects();
  loadResearcherContext();
}


// ── Writing ───────────────────────────────────────────────────────────────
const WRITING_TYPE_LABELS = {
  blog: 'Blog post', conference: 'Conference paper', chapter: 'Dissertation chapter',
  grant: 'Grant', journal: 'Journal article', other: 'Other'
};
async function loadWriting() {
  const res  = await fetch('/api/writing');
  const data = await res.json();
  const list = document.getElementById('writing-list');
  if (!data.length) {
    list.innerHTML = '<div style="text-align:center;padding:40px;color:var(--muted);font-family:monospace;font-size:12px">No writing elements yet</div>';
    return;
  }
  list.innerHTML = '';
  _remember('writing', data); refreshWritingPicker(data);
  if (data.every(w => w.archived)) list.appendChild(_el('div', 'text-align:center;padding:24px;color:var(--muted);font-family:monospace;font-size:12px', 'Every piece is archived. Add one above, or reactivate one below.'));
  // v1.8.31: reference check per piece — APA problems of the refs it cites
  let refcheck = {};
  try { refcheck = await (await fetch('/api/writing/refcheck')).json(); } catch (e) { refcheck = {}; }
  data.filter(w => !w.archived).forEach(w => {
    const card = document.createElement('div');
    card.style.cssText = 'border:1px solid var(--border);border-radius:6px;padding:14px 16px;margin-bottom:10px;background:var(--surface)';
    const top = document.createElement('div');
    top.style.cssText = 'display:flex;justify-content:space-between;align-items:baseline;margin-bottom:4px';
    const titleEl = document.createElement('div');
    titleEl.style.cssText = 'font-family:Georgia,serif;font-size:14px;font-weight:bold;color:var(--text)';
    titleEl.textContent = w.title || '';
    const typeEl = document.createElement('span');
    typeEl.style.cssText = 'font-family:monospace;font-size:10px;color:var(--muted);background:var(--bg);border:1px solid var(--border);padding:2px 7px;border-radius:3px';
    typeEl.textContent = WRITING_TYPE_LABELS[w.type] || w.type || 'other';
    top.appendChild(titleEl); top.appendChild(typeEl);
    const editBtn = document.createElement('button');
    editBtn.className = 'ref-action';
    editBtn.textContent = 'Edit';
    editBtn.onclick = () => openWritingEdit(w);
    // v1.8.34: open the piece (text, citations, notes, versions, Zotero export)
    const _wslug = w.slug || (w._filename || '').replace(/\.md$/, '');
    const openBtn = document.createElement('button');
    openBtn.className = 'ref-action';
    openBtn.textContent = w.text_imported ? 'Open' : '📄 Import text';
    openBtn.title = w.text_imported ? 'Text, outline, cited references, notes, versions, Export for Zotero' : 'Import the finished piece from its Zettlr .md';
    openBtn.onclick = () => w.text_imported ? openWritingPanel(_wslug) : importWritingText(_wslug, () => { loadWriting(); openWritingPanel(_wslug); });
    top.appendChild(openBtn);
    top.appendChild(editBtn);
    const meta = document.createElement('div');
    meta.style.cssText = 'font-size:11px;font-family:monospace;color:var(--muted)';
    meta.textContent = (w.slug || '') + (w.project ? ' · ' + w.project : '') + ' · ' + (w.status || 'drafting') + (w.target ? ' · for ' + w.target : '')
      + (w.text_imported ? ' · text imported ' + new Date(w.text_imported).toLocaleDateString() + (+w.text_versions > 1 ? ' (' + w.text_versions + ' versions)' : '') : ' · no text yet');
    if (w.abstract) {
      const abstractEl = document.createElement('div');
      abstractEl.style.cssText = 'font-size:12px;color:var(--text);margin-top:6px;line-height:1.5';
      abstractEl.textContent = w.abstract;
      card.appendChild(top); card.appendChild(meta); card.appendChild(abstractEl);
    } else {
      card.appendChild(top); card.appendChild(meta);
    }
    const rc = refcheck[w.slug || (w._filename || '').replace(/\.md$/, '')];
    if (rc) card.appendChild(renderWritingRefcheck(rc));
    const kin = _writingKin(w); if (kin) card.appendChild(kin);
    const foot = _el('div', 'display:flex;gap:6px;margin-top:8px');
    [['Use for another target', () => reuseWriting(w), 'A new piece that starts as a copy of this one. This one stays as it is'],
     ['Archive', async () => { if (await _archivePost('writing', _wslug, { archived: true })) { await loadWriting(); _shelfSay('writing', '\u201c' + (w.title || _wslug) + '\u201d is archived, still marked ' + (w.status || 'drafting') + '.'); } }, 'Put it away. Nothing is deleted or disconnected']]
      .forEach(([t, f, tip]) => { const b = _el('button', '', t); b.className = 'ref-action'; b.title = tip; b.onclick = f; foot.appendChild(b); });
    card.appendChild(foot);
    list.appendChild(card);
  });
  _archivedShelf(list, 'writing', data.filter(w => w.archived), w => [w.title || _slugOf(w), [WRITING_TYPE_LABELS[w.type] || w.type || 'other', w.status === 'archived' ? '' : w.status, w.target ? 'for ' + w.target : '', w.project]],
    w => [['Open', () => openWritingPanel(_slugOf(w))], ['Use for another target', () => reuseWriting(w)],
          ['Reactivate', async () => { const d = await _archivePost('writing', _slugOf(w), { archived: false }); if (d) { await loadWriting(); _shelfSay('writing', '\u201c' + (w.title || _slugOf(w)) + '\u201d is back, marked ' + d.piece_status + (w.status === 'archived' ? '. Its earlier status wasn\u2019t kept, so check it in Edit' : '') + '.'); } }]], _writingKin);
}

// v1.8.31: "this needs attention" grows as a piece cites more references.
// Every APA problem of a cited ref is a warning here; anything that prints
// wrong (pasted citation, duplicate, broken link, secondary @-cited) is
// critical, and so is an @key no reference answers to (Pandoc prints ???).
function renderWritingRefcheck(rc) {
  const box = document.createElement('div');
  box.style.cssText = 'margin-top:8px;font-family:monospace;font-size:10px;color:var(--muted)';
  const n = (rc.cited || []).length, unk = (rc.unknown_keys || []).length, att = rc.attention || 0;
  if (!n && !unk) { box.textContent = 'References: none cited yet'; return box; }
  const head = document.createElement('div');
  head.style.cursor = (att || unk) ? 'pointer' : 'default';
  const col = unk || (rc.cited || []).some(x => x.worst === 'critical') ? '#c0392b' : (att ? '#c9a832' : 'var(--accent)');
  head.innerHTML = 'References: ' + n + ' cited · <span style="color:var(--accent)">' + (n - att) + ' clean</span>' +
    (att ? ' · <span style="color:' + col + '">' + att + ' need attention</span>' : '') +
    (unk ? ' · <span style="color:#c0392b">' + unk + ' key' + (unk > 1 ? 's' : '') + ' not in the library</span>' : '') +
    ((att || unk) ? ' <span style="opacity:.7">▾</span>' : '');
  box.appendChild(head);
  if (!att && !unk) return box;
  const body = document.createElement('div');
  body.style.cssText = 'display:none;margin-top:6px;border-top:1px solid var(--border);padding-top:6px';
  head.onclick = () => { body.style.display = body.style.display === 'none' ? 'block' : 'none'; };
  (rc.unknown_keys || []).forEach(k => {
    const d = document.createElement('div');
    d.style.cssText = 'color:#c0392b;margin-bottom:4px';
    d.textContent = '✖ @' + k + ' — no reference has this key; Zettlr prints it as ???';
    body.appendChild(d);
  });
  const SEV = { critical: '#c0392b', warning: '#c9a832' };
  (rc.cited || []).filter(x => x.worst === 'warning' || x.worst === 'critical')
    .sort((a, b) => (a.worst === 'critical' ? 0 : 1) - (b.worst === 'critical' ? 0 : 1))
    .forEach(x => {
      const row = document.createElement('div');
      row.style.cssText = 'margin-bottom:6px';
      const t = document.createElement('div');
      t.style.cssText = 'color:var(--text)';
      t.textContent = '@' + x.key + ' · ' + String(x.title || '').slice(0, 70) + (String(x.title || '').length > 70 ? '…' : '') + ' ';
      const fix = document.createElement('button');
      fix.className = 'ref-action'; fix.style.cssText = 'font-size:9px;padding:0 5px;margin-left:4px';
      fix.textContent = 'Fix'; fix.onclick = () => openFix(x.filename);
      const go = document.createElement('button');
      go.className = 'ref-action'; go.style.cssText = 'font-size:9px;padding:0 5px;margin-left:4px';
      go.textContent = '→'; go.title = 'Find in References';
      go.onclick = () => auditOpenRef(x.filename, x.title || '');
      if (x.issues.some(i => i.field !== 'two_keys' && (i.severity === 'warning' || i.severity === 'critical'))) t.appendChild(fix);   // v1.8.51: two keys are mended in the text, not here
      t.appendChild(go);
      row.appendChild(t);
      x.issues.filter(i => i.severity === 'warning' || i.severity === 'critical').forEach(i => {
        const d = document.createElement('div');
        d.style.cssText = 'color:' + (SEV[i.severity] || 'var(--muted)') + ';padding-left:10px';
        d.textContent = (i.severity === 'critical' ? '✖ ' : '◆ ') + String(i.reason || '').replace(/^review: /, '');
        row.appendChild(d);
      });
      body.appendChild(row);
    });
  box.appendChild(body);
  return box;
}

// ─── Writing piece panel and project page (v1.8.34) ───────────────────────────
// A Writing piece holds the finished text, imported from its Zettlr file. The panel shows its outline,
// the references it cites, the notes it grew from, its versions, and Export
// for Zotero. seeds: writing-harvest

function _panel(id, titleText) {
  let ov = document.getElementById(id);
  if (ov) ov.remove();
  ov = document.createElement('div');
  ov.id = id;
  ov.style.cssText = 'position:fixed;inset:0;background:rgba(0,0,0,.45);z-index:2100;display:flex;align-items:flex-start;justify-content:center;overflow:auto;padding:30px 10px';
  const box = document.createElement('div');
  box.style.cssText = 'background:var(--surface);border:1px solid var(--border);border-radius:8px;padding:18px 20px;width:min(860px,100%);font-family:monospace;font-size:11px;color:var(--text)';
  const head = document.createElement('div');
  head.style.cssText = 'display:flex;justify-content:space-between;align-items:baseline;margin-bottom:10px';
  const t = document.createElement('div');
  t.style.cssText = 'font-family:Georgia,serif;font-size:16px;font-weight:bold';
  t.textContent = titleText;
  const x = document.createElement('button');
  x.className = 'ref-action'; x.textContent = 'Close'; x.setAttribute('aria-label', 'Close');
  x.onclick = () => ov.remove();
  head.appendChild(t); head.appendChild(x);
  box.appendChild(head);
  ov.appendChild(box);
  document.body.appendChild(ov);
  return box;
}

function _section(box, label, hint) {
  const s = document.createElement('div');
  s.style.cssText = 'margin:12px 0 4px;border-top:1px solid var(--border);padding-top:8px';
  const h = document.createElement('div');
  h.style.cssText = 'font-size:10px;letter-spacing:.06em;text-transform:uppercase;color:var(--muted)';
  h.textContent = label;
  s.appendChild(h);
  if (hint) { const p = document.createElement('div'); p.style.cssText = 'font-size:10px;color:var(--muted);margin:2px 0 4px'; p.textContent = hint; s.appendChild(p); }
  box.appendChild(s);
  return s;
}

function _zoteroExportRow(parent, scope, label) {
  const row = document.createElement('div');
  row.style.cssText = 'display:flex;gap:8px;align-items:center;flex-wrap:wrap';
  const dl = document.createElement('a');
  dl.className = 'ref-action'; dl.textContent = '↓ Export for Zotero (.bib)';
  dl.href = '/api/export/bibtex?scope=' + encodeURIComponent(scope);
  dl.setAttribute('download', scope.split(':')[1] + '.bib');
  const save = document.createElement('button');
  save.className = 'ref-action'; save.textContent = 'Save to the Support folder';
  const msg = document.createElement('span'); msg.style.cssText = 'font-size:10px;color:var(--muted)';
  save.onclick = async () => {
    save.disabled = true; msg.textContent = 'Writing…';
    try {
      const r = await fetch('/api/export/zotero', { method: 'POST', headers: {'Content-Type':'application/json'}, body: JSON.stringify({ scope }) });
      const d = await r.json();
      msg.style.color = d.ok ? 'var(--verified, #2e8b57)' : '#c94242';
      msg.textContent = d.ok ? '✓ ' + d.path + ' (' + d.entries + ' entries)' : (d.error || 'Not written');
    } catch (e) { msg.textContent = 'Not written: ' + e.message; }
    save.disabled = false;
  };
  row.appendChild(dl); row.appendChild(save); row.appendChild(msg);
  parent.appendChild(row);
  const note = document.createElement('div');
  note.style.cssText = 'font-size:10px;color:var(--muted);margin-top:3px';
  note.textContent = label + ' BibTeX with your keys; import it into the Zotero group (File → Import). Notes and AI annotations are left out. Check a few Citation Keys in Zotero the first time.';
  parent.appendChild(note);
}

function importWritingText(slug, after) {
  const inp = document.createElement('input');
  inp.type = 'file'; inp.accept = '.md,.markdown,.txt,text/markdown,text/plain';
  inp.onchange = async () => {
    const f = inp.files && inp.files[0];
    if (!f) return;
    const fd = new FormData(); fd.append('file', f);
    try {
      const d = await (await fetch('/api/writing/' + encodeURIComponent(slug) + '/text', { method: 'POST', body: fd })).json();
      if (d.error) { alert(d.error); return; }
      if (d.status === 'unchanged') alert(d.note);
      if (after) after(d);
    } catch (e) { alert('Import failed: ' + e.message); }
  };
  inp.click();
}

async function openWritingPanel(slug, version) {
  let d;
  try { d = await (await fetch('/api/writing/' + encodeURIComponent(slug) + '/text' + (version ? '?version=' + encodeURIComponent(version) : ''))).json(); }
  catch (e) { alert('Could not open: ' + e.message); return; }
  if (d.error) { alert(d.error); return; }
  const box = _panel('writing-panel', d.title || slug);
  const meta = document.createElement('div'); meta.style.color = 'var(--muted)';
  meta.textContent = (d.archived ? 'Archived · ' : '') + slug + (d.project ? ' · ' + d.project : '') + (d.target ? ' · for ' + d.target : '') + (d.version ? ' · text from ' + (d.source || d.version) + (d.imported ? ', imported ' + new Date(d.imported).toLocaleDateString() : '') : ' · no text imported yet');
  box.appendChild(meta);
  if (d.reuse_of) box.appendChild(_el('div', 'color:var(--muted);margin-top:3px', 'Started from \u201c' + (d.reuse_title || d.reuse_of) + '\u201d' + (d.reuse_target ? ' (for ' + d.reuse_target + ')' : '') + '.'));
  const imp = document.createElement('button');
  imp.className = 'ref-action'; imp.style.marginTop = '6px';
  imp.textContent = d.version ? '📄 Import a newer finished version' : '📄 Import finished text';
  imp.onclick = () => importWritingText(slug, () => { openWritingPanel(slug); if (typeof loadWriting === 'function') loadWriting(); });
  box.appendChild(imp);
  const ih = document.createElement('div'); ih.style.cssText = 'font-size:10px;color:var(--muted);margin-top:2px';
  ih.textContent = 'Pick the piece\'s .md from Zettlr. Marginalia keeps a copy as a dated version; it never writes to your file. Earlier versions stay.';
  box.appendChild(ih);

  if (d.outline && d.outline.length) {
    const s = _section(box, 'Outline', 'From the headings of the imported text.');
    d.outline.forEach(o => {
      const li = document.createElement('div');
      li.style.paddingLeft = ((o.level - 1) * 14) + 'px';
      li.textContent = o.title;
      s.appendChild(li);
    });
  }

  const cs = _section(box, 'Cited references (' + (d.cites || []).length + ')', 'Every @key in the imported text. A key no reference answers to prints as ??? in Zettlr.');
  if (!(d.cites || []).length) { const e = document.createElement('div'); e.style.color = 'var(--muted)'; e.textContent = d.version ? 'No @keys in this text.' : 'Import the text to see what it cites.'; cs.appendChild(e); }
  (d.cites || []).forEach(c => {
    const row = document.createElement('div'); row.style.margin = '2px 0';
    if (!c.filename) { row.style.color = '#c0392b'; row.textContent = '✖ @' + c.key + ' — not in the library'; cs.appendChild(row); return; }
    row.textContent = '@' + c.key + ' · ' + (c.authors || '').split(';')[0] + ' ' + (c.year || '') + ' · ' + String(c.title || '').slice(0, 70) + ' ';
    const go = document.createElement('button'); go.className = 'ref-action'; go.style.cssText = 'font-size:9px;padding:0 5px';
    go.textContent = '→'; go.title = 'Find in References';
    go.onclick = () => { document.getElementById('writing-panel').remove(); auditOpenRef(c.filename, c.title || ''); };
    row.appendChild(go);
    const twin = d.cites.filter(x => x.filename === c.filename && x.key !== c.key).map(x => '@' + x.key);   // v1.8.51
    if (twin.length) row.appendChild(_el('div', 'color:#c0392b;padding-left:10px', '✖ same source as ' + twin.join(', ') + '. Use one of them in Zettlr, or it is listed twice.'));
    cs.appendChild(row);
  });

  const ns = _section(box, 'Notes it grew from', 'The raw mess behind the finished piece. You choose them; Marginalia doesn\'t guess.');
  const nl = document.createElement('div'); ns.appendChild(nl);
  const current = (d.notes || []).map(n => n.file);
  const saveNotes = async (files) => {
    const r = await (await fetch('/api/writing/' + encodeURIComponent(slug), { method: 'PUT', headers: {'Content-Type':'application/json'}, body: JSON.stringify({ notes: files }) })).json();
    if (r.error) alert(r.error); else openWritingPanel(slug, version);
  };
  (d.notes || []).forEach(n => {
    const row = document.createElement('div');
    row.textContent = (n.missing ? '⚠ ' + n.file + ' (note not found)' : n.title) + ' ';
    const rm = document.createElement('button'); rm.className = 'ref-action'; rm.style.cssText = 'font-size:9px;padding:0 5px';
    rm.textContent = 'remove'; rm.onclick = () => saveNotes(current.filter(f => f !== n.file));
    row.appendChild(rm); nl.appendChild(row);
  });
  const addSel = document.createElement('select');
  addSel.style.cssText = 'margin-top:4px;max-width:100%;font-family:monospace;font-size:10px';
  addSel.innerHTML = '<option value="">+ link a note…</option>';
  try {
    const all = await (await fetch('/api/notes')).json();
    all.filter(n => !current.includes(n._filename)).forEach(n => {
      const o = document.createElement('option'); o.value = n._filename;
      o.textContent = (n.title || n._filename) + (n.project ? ' · ' + n.project : '');
      addSel.appendChild(o);
    });
  } catch (e) {}
  addSel.onchange = () => { if (addSel.value) saveNotes(current.concat([addSel.value])); };
  ns.appendChild(addSel);

  if ((d.versions || []).length) {
    const vs = _section(box, 'Versions (' + d.versions.length + ')', 'Each import is kept. Pick one to read it.');
    const sel = document.createElement('select'); sel.style.cssText = 'font-family:monospace;font-size:10px';
    d.versions.slice().reverse().forEach(v => {
      const o = document.createElement('option'); o.value = v.name;
      o.textContent = v.imported.replace(/^(\d{4})(\d\d)(\d\d)T(\d\d)(\d\d).*/, '$1-$2-$3 $4:$5 UTC') + ' · ' + v.source;
      if (v.name === d.version) o.selected = true;
      sel.appendChild(o);
    });
    sel.onchange = () => openWritingPanel(slug, sel.value);
    vs.appendChild(sel);
    if (d.versions.length > 1) vs.appendChild(_changesBox(slug, d));
    const det = document.createElement('details'); det.style.marginTop = '6px';
    const sm = document.createElement('summary'); sm.textContent = 'Show the text'; det.appendChild(sm);
    const pre = document.createElement('pre');
    pre.style.cssText = 'white-space:pre-wrap;font-family:Georgia,serif;font-size:12px;line-height:1.5;max-height:420px;overflow:auto;background:var(--bg);padding:8px;border-radius:4px';
    pre.textContent = d.text || '';
    det.appendChild(pre); vs.appendChild(det);
  }

  const zs = _section(box, 'Export for Zotero');
  _zoteroExportRow(zs, 'writing:' + slug, 'The references this piece cites (plus the originals behind any "as cited in"), as');
}

async function openProjectPage(slug, label) {
  let d, projects = [];
  try {
    d = await (await fetch('/api/projects/' + encodeURIComponent(slug) + '/contents')).json();
    projects = await (await fetch('/api/projects')).json();
  } catch (e) { alert('Could not open: ' + e.message); return; }
  if (d.error) { alert(d.error); return; }
  const box = _panel('project-panel', label || slug);
  const sub = document.createElement('div'); sub.style.color = 'var(--muted)';
  const _pa = (projects.find(p => _slugOf(p) === slug) || {}).archived;
  sub.textContent = (_pa ? 'Archived · ' : '') + slug + ' · ' + d.writing.length + ' writing · ' + d.notes.length + ' notes · ' + d.refs.length + ' references · ' + d.sessions.length + ' sessions';
  box.appendChild(sub);
  const slugs = projects.filter(p => !p.archived).map(_slugOf).filter(Boolean);
  const mover = (current, onMove) => {
    const sel = document.createElement('select');
    sel.style.cssText = 'font-family:monospace;font-size:9px;margin-left:6px';
    sel.title = 'Move to another project';
    const o0 = document.createElement('option'); o0.value = '__keep'; o0.textContent = 'move to…'; sel.appendChild(o0);
    slugs.filter(s => s !== current).forEach(s => { const o = document.createElement('option'); o.value = s; o.textContent = s; sel.appendChild(o); });
    const on = document.createElement('option'); on.value = ''; on.textContent = '(no project)'; sel.appendChild(on);
    sel.onchange = async () => {
      if (sel.value === '__keep') return;
      sel.disabled = true;
      const ok = await onMove(sel.value);
      if (ok) openProjectPage(slug, label); else sel.disabled = false;
    };
    return sel;
  };
  const put = async (url, method, body) => {
    const r = await (await fetch(url, { method, headers: {'Content-Type':'application/json'}, body: JSON.stringify(body) })).json();
    if (r.error) { alert(r.error); return false; }
    return true;
  };

  const ws = _section(box, 'Writing (' + d.writing.length + ')', 'Finished pieces. Open one for its text, citations and notes.');
  d.writing.forEach(w => {
    const row = document.createElement('div'); row.style.margin = '3px 0';
    const a = document.createElement('a'); a.href = '#'; a.textContent = w.title;
    a.onclick = (e) => { e.preventDefault(); document.getElementById('project-panel').remove(); openWritingPanel(w.slug); };
    row.appendChild(a);
    row.appendChild(document.createTextNode(' · ' + (w.archived ? 'archived · ' : '') + (w.status || '') + (w.target ? ' · for ' + w.target : '') + (w.text_imported ? ' · text ' + new Date(w.text_imported).toLocaleDateString() : ' · no text yet')));
    row.appendChild(mover(slug, (to) => put('/api/writing/' + encodeURIComponent(w.slug), 'PUT', { project: to })));
    ws.appendChild(row);
  });

  const nsx = _section(box, 'Notes (' + d.notes.length + ')');
  d.notes.forEach(n => {
    const row = document.createElement('div'); row.style.margin = '3px 0';
    row.textContent = n.title + (n.created ? ' · ' + String(n.created).slice(0, 10) : '');
    row.appendChild(mover(slug, (to) => put('/api/notes/' + encodeURIComponent(n.file), 'PUT', { project: to })));
    nsx.appendChild(row);
  });

  const rs = _section(box, 'References (' + d.refs.length + ')', 'Connected to the project, cited in its writing, or both. A reference joins a project through its Connections field in Edit.');
  d.refs.forEach(r => {
    const row = document.createElement('div'); row.style.margin = '2px 0';
    const how = { connected: 'connected', cited: 'cited in ' + (r.cited_in || []).join(', '), both: 'connected · cited in ' + (r.cited_in || []).join(', ') }[r.how] || '';
    row.textContent = (r.authors || '').split(';')[0] + ' ' + (r.year || '') + ' · ' + String(r.title || '').slice(0, 70) + ' · ' + how + ' ';
    const go = document.createElement('button'); go.className = 'ref-action'; go.style.cssText = 'font-size:9px;padding:0 5px';
    go.textContent = '→'; go.title = 'Find in References';
    go.onclick = () => { document.getElementById('project-panel').remove(); auditOpenRef(r.file, r.title || ''); };
    row.appendChild(go);
    rs.appendChild(row);
  });

  const ss = _section(box, 'Sessions (' + d.sessions.length + ')');
  d.sessions.slice(0, 50).forEach(se => {
    const row = document.createElement('div'); row.style.margin = '2px 0';
    row.textContent = (se.created ? String(se.created).slice(0, 10) + ' · ' : '') + se.title + (se.hidden ? ' (hidden)' : '');
    row.appendChild(mover(slug, (to) => put('/api/sessions/' + encodeURIComponent(se.file), 'PATCH', { project: to })));
    ss.appendChild(row);
  });
  if (d.sessions.length > 50) { const m = document.createElement('div'); m.style.color = 'var(--muted)'; m.textContent = '+ ' + (d.sessions.length - 50) + ' more'; ss.appendChild(m); }

  const zs = _section(box, 'Export for Zotero');
  _zoteroExportRow(zs, 'project:' + slug, 'This project\'s references (connected, plus cited in its writing), as');
}

let _editingWritingSlug = null;
function openWritingEdit(w) {
  _editingWritingSlug = w.slug || w._filename.replace('.md','');
  document.getElementById('writing-edit-title').value    = w.title || '';
  document.getElementById('writing-edit-slug').value     = w.slug || _editingWritingSlug;
  document.getElementById('writing-edit-type').value     = w.type || 'other';
  document.getElementById('writing-edit-project').value  = w.project || '';
  const st = document.getElementById('writing-edit-status'); [...st.options].filter(o => o.value === 'archived').forEach(o => o.remove());
  if (w.status === 'archived') st.appendChild(_opt('archived', 'Archived'));   // v1.8.45: the old label; Archive is a button now
  st.value = w.status || 'drafting';
  document.getElementById('writing-edit-target').value   = w.target || '';
  document.getElementById('writing-edit-abstract').value = w.abstract || '';
  document.getElementById('writing-edit-modal').style.display = 'flex';
}
function closeWritingEdit() {
  document.getElementById('writing-edit-modal').style.display = 'none';
  _editingWritingSlug = null;
}
async function saveWritingEdit() {
  if (!_editingWritingSlug) return;
  const btn = document.getElementById('writing-edit-save-btn');
  btn.textContent = 'Saving…'; btn.disabled = true;
  await fetch('/api/writing/' + encodeURIComponent(_editingWritingSlug), {
    method: 'PUT', headers: {'Content-Type':'application/json'},
    body: JSON.stringify({
      title:    document.getElementById('writing-edit-title').value.trim(),
      slug:     document.getElementById('writing-edit-slug').value.trim(),
      type:     document.getElementById('writing-edit-type').value,
      project:  document.getElementById('writing-edit-project').value.trim(),
      status:   document.getElementById('writing-edit-status').value,
      target:   document.getElementById('writing-edit-target').value.trim(),
      abstract: document.getElementById('writing-edit-abstract').value.trim(),
    })
  });
  btn.textContent = 'Save'; btn.disabled = false;
  closeWritingEdit();
  loadWriting();
}

async function createWriting() {
  const title   = document.getElementById('new-writing-title').value.trim();
  const type    = document.getElementById('new-writing-type').value;
  const slug    = document.getElementById('new-writing-slug').value.trim();
  const project = document.getElementById('new-writing-project').value.trim();
  if (!title) return;
  await fetch('/api/writing', { method: 'POST', headers: {'Content-Type':'application/json'}, body: JSON.stringify({ title, type, slug, project }) });
  document.getElementById('new-writing-title').value   = '';
  document.getElementById('new-writing-slug').value    = '';
  document.getElementById('new-writing-project').value = '';
  loadWriting();
}


// ── Intelligence ──────────────────────────────────────────────────────────
let _intelMode     = 'library';
let _allIntelSessions = [];  // full session list cached for client-side filtering
// _lastSynthesis holds the raw text of the most recent synthesis output.
// Used by saveSynthesis() and saveSynthesisToProject() to save to canonical
// without re-reading the DOM (which now contains rendered cards, not text).
let _lastSynthesis = '';
let _intelAbort    = null;

function setIntelMode(mode, btn) {
  setTimeout(refreshIntelEstimate, 0);   // v1.8.27
  _intelMode = mode;
  document.querySelectorAll('#intel-mode-library, #intel-mode-sessions, #intel-mode-both, #intel-mode-predict, #intel-mode-stack, #intel-mode-notes')
    .forEach(b => b.classList.remove('active'));
  btn.classList.add('active');
  const descs = {
    library:  'Themes, tensions, absent voices, and conversations across your connected sources',
    sessions: 'Recurring questions, evolution of thinking, and unresolved threads across your sessions',
    both:     'Full picture — references and sessions synthesised together',
    predict:  'What am I missing? Argument weaknesses, unasked questions, examiner challenges',
    notes:    'Your notes only (Your Notes on references, and your Notes): where they agree, where they pull against each other, words used two ways. Reads your words; pasted model or web lines are left out. Changes nothing.',
    stack:    '+++ Stack — dissects your prompt layers: what each +++ block contributed, where the final question got absorbed, which context layer dominated',
  };
  const descEl = document.getElementById('intel-mode-desc');
  if (descEl) descEl.textContent = descs[mode] || '';
}

function cancelIntelSynthesis() {
  if (_intelAbort) { _intelAbort.abort(); _intelAbort = null; }
  const textEl    = document.getElementById('library-synthesis-text');
  const cancelBtn = document.getElementById('intel-cancel-btn');
  const runBtn    = document.getElementById('intel-run-btn');
  if (textEl)    { textEl.innerHTML = ''; textEl.style.fontStyle = 'italic'; textEl.style.color = 'var(--muted)'; textEl.textContent = 'Cancelled — model may still be running locally.'; }
  if (cancelBtn) cancelBtn.style.display = 'none';
  if (runBtn)    runBtn.disabled = false;
}

// Renders synthesis output as colour-coded section cards.
// Expects ## HEADER format from the model — splits on /\n##\s+/.
// Each section title maps to a colour in sectionColors.
// If the model ignores the format (returns plain text or numbered lists),
// falls back to plain text rendering — no error, just less visual structure.
// The colour assignments are not arbitrary: red=tension/conflict,
// blue=patterns/recurring, purple=absence/missing, green=connection/conversation.
function renderSynthesisMarkdown(text) {
  // Lightweight markdown renderer for synthesis output
  // Handles: **bold**, *italic*, bullet lists (* or - ), model names in bold
  if (!text) return '';
  const lines = text.split('\n');
  let html = '';
  let inList = false;
  for (let line of lines) {
    // v1.8.22 security audit: escape model text before markdown is applied,
    // so HTML in a response is shown, never executed.
    line = escHtml(line);
    const trimmed = line.trim();
    if (!trimmed) {
      if (inList) { html += '</ul>'; inList = false; }
      html += '<br>';
      continue;
    }
    // Bullet list items: * text or - text
    if (/^[\*\-]\s+/.test(trimmed)) {
      if (!inList) { html += '<ul style="margin:6px 0 6px 16px;padding:0">'; inList = true; }
      const content = trimmed.replace(/^[\*\-]\s+/, '');
      html += '<li style="margin-bottom:4px">' + formatInline(content) + '</li>';
      continue;
    }
    if (inList) { html += '</ul>'; inList = false; }
    // Regular paragraph line
    html += '<p style="margin:0 0 6px">' + formatInline(trimmed) + '</p>';
  }
  if (inList) html += '</ul>';
  return html;
}

function formatInline(text) {
  // **bold** → <strong>
  text = text.replace(/\*\*([^*]+)\*\*/g, '<strong>$1</strong>');
  // *italic* → <em> (but not bullet markers)
  text = text.replace(/(?<!\*)\*([^*]+)\*(?!\*)/g, '<em>$1</em>');
  return text;
}

function renderSynthesisSections(raw, container) {
  if (!raw || typeof raw !== 'string') return;
  container.innerHTML = '';
  const sectionColors = {
    'CONSENSUS':            '#3d8b37',
    'DIVERGENCE':           '#c94242',
    'UNIQUE CONTRIBUTIONS': '#4285f4',
    'RECURRING THEMES':     '#4285f4',
    'RECURRING QUESTIONS':  '#4285f4',
    'TENSIONS':             '#c94242',
    'ABSENT VOICES':        '#6e56cf',
    'CONVERSATIONS':        '#3d8b37',
    'UNRESOLVED':           '#c9a832',
    'EVOLUTION':            '#0891b2',
    'MOMENTUM':             '#52c41a',
    'RESEARCH QUESTION FIT':'#8b4513',
    'ASSUMED':              '#0891b2',
    'UNASKED':              '#6e56cf',
    'UNASKED QUESTIONS':    '#6e56cf',
    'ARGUMENT WEAKNESSES':  '#c94242',
    'MISSING PERSPECTIVES': '#0891b2',
    'EXAMINER CHALLENGES':  '#c9a832',
    'NEXT MOVES':           '#3d8b37',
    'SURVIVED':             '#3d8b37',
    'DESTABILIZED':         '#c94242',
    'STILL OPEN':           '#c9a832',
  };
  const parts = raw.split(/\n##\s+/);
  const preamble = parts[0].trim();
  if (preamble && !preamble.startsWith('##')) {
    const pre = document.createElement('div');
    pre.style.cssText = 'font-size:12px;color:var(--muted);font-style:italic;margin-bottom:12px;line-height:1.6';
    pre.innerHTML = renderSynthesisMarkdown(preamble);
    container.appendChild(pre);
  }
  parts.slice(1).forEach(part => {
    const nl = part.indexOf('\n');
    if (nl === -1) return;
    const title   = part.slice(0, nl).trim().toUpperCase();
    const content = part.slice(nl + 1).trim();
    if (!content) return;
    const color = sectionColors[title] || 'var(--accent)';
    const card  = document.createElement('div');
    card.style.cssText = `border:1px solid var(--border);border-left:3px solid ${color};border-radius:4px;padding:12px 14px;margin-bottom:10px;background:var(--surface)`;
    const heading = document.createElement('div');
    heading.style.cssText = `font-family:monospace;font-size:10px;text-transform:uppercase;letter-spacing:.1em;color:${color};margin-bottom:8px`;
    heading.textContent = title.charAt(0) + title.slice(1).toLowerCase().replace(/_/g,' ');
    const body = document.createElement('div');
    body.style.cssText = 'font-size:12px;color:var(--text);line-height:1.7';
    body.innerHTML = renderSynthesisMarkdown(content);
    card.appendChild(heading);
    card.appendChild(body);
    container.appendChild(card);
  });
  if (container.children.length === 0) {
    container.style.cssText = 'white-space:pre-wrap;font-size:12px;line-height:1.7';
    container.textContent = raw;
  }
}

async function runIntelSynthesis() {
  const project   = (document.getElementById('intelligence-project-filter')?.value || '').trim();
  const writing   = (document.getElementById('intelligence-writing-filter')?.value || '').trim();
  const panel     = document.getElementById('library-synthesis-panel');
  const textEl    = document.getElementById('library-synthesis-text');
  const label     = document.getElementById('library-synthesis-label');
  const note      = document.getElementById('intel-scope-note');
  const saveBtn   = document.getElementById('save-synthesis-btn');
  const cancelBtn = document.getElementById('intel-cancel-btn');
  const runBtn    = document.getElementById('intel-run-btn');

  panel.classList.add('visible');
  textEl.innerHTML = '';
  textEl.style.color = 'var(--muted)';
  textEl.style.fontStyle = 'italic';
  const selectedModel = document.getElementById('intel-model-select')?.options[document.getElementById('intel-model-select')?.selectedIndex]?.text || 'DeepSeek R1';
  textEl.textContent = `Reading your research\u2026 ${selectedModel} is mapping your collection.`;
  if (label) label.innerHTML = '\u25C6 Synthesis <span id="intel-pulse" style="font-family:monospace;font-size:10px;color:var(--muted);margin-left:8px"><span id="intel-elapsed" style="color:var(--accent)">0s</span> \u00B7 mapping <span style="display:inline-block;width:5px;height:5px;border-radius:50%;background:var(--accent);margin-left:3px;vertical-align:middle;animation:blink 1s infinite"></span></span>';
  // Start elapsed timer
  let _intelSeconds = 0;
  const _intelTimer = setInterval(() => {
    _intelSeconds++;
    const el = document.getElementById('intel-elapsed');
    if (el) el.textContent = _intelSeconds + 's';
  }, 1000);
  window._intelTimer = _intelTimer;
  if (note)      note.textContent        = '';
  if (saveBtn)   saveBtn.style.display   = 'none';
  if (cancelBtn) cancelBtn.style.display = 'inline-block';
  if (runBtn)    runBtn.disabled         = true;

  window._intelStartedAt = Date.now();
  _intelAbort = new AbortController();
  const signal = _intelAbort.signal;
  const results = {};

  try {
    if (_intelMode === 'library' || _intelMode === 'both') {
      const res  = await fetch('/api/references/library-synthesis', {
        method: 'POST', headers: {'Content-Type':'application/json'},
        body: JSON.stringify({ project, writing, model: document.getElementById('intel-model-select')?.value || 'deepseek' }), signal
      });
      const data = await res.json();
      if (data.error) results.library = '\u26a0 References: ' + data.error;
      else { results.library = data.synthesis; results.refCount = data.ref_count; results.trimmed = data.trimmed || ''; }
    }
    if (_intelMode === 'sessions' || _intelMode === 'both') {
      const res  = await fetch('/api/sessions/synthesis', {
        method: 'POST', headers: {'Content-Type':'application/json'},
        body: JSON.stringify({ project, writing, model: document.getElementById('intel-model-select')?.value || 'deepseek' }), signal
      });
      const data = await res.json();
      if (data.error) results.sessions = '\u26a0 Sessions: ' + data.error;
      else { results.sessions = data.synthesis; results.sessionCount = data.session_count; }
    }

    if (_intelMode === 'notes') {   // v1.8.36
      const res  = await fetch('/api/intelligence/notes-lens', {
        method: 'POST', headers: {'Content-Type':'application/json'},
        body: JSON.stringify({ project, writing, model: document.getElementById('intel-model-select')?.value || 'deepseek' }), signal
      });
      const data = await res.json();
      if (data.error) results.notes = '\u26a0 ' + data.error;
      else { results.notes = data.synthesis; results.refCount = data.ref_count; results.noteCount = data.note_count;
             results.notesUsed = data.used; results.notesAvailable = data.available; }
    }

    if (_intelMode === 'predict') {
      const res  = await fetch('/api/sessions/predict', {
        method: 'POST', headers: {'Content-Type':'application/json'},
        body: JSON.stringify({ project, writing, model: document.getElementById('intel-model-select')?.value || 'deepseek' }), signal
      });
      const data = await res.json();
      if (data.error) results.predict = '\u26a0 ' + data.error;
      else { results.predict = data.synthesis; results.sessionCount = data.session_count; }
    }

    if (_intelMode === 'stack') {
      const strip   = document.getElementById('council-arriving-strip');
      const entries = document.getElementById('council-arriving-entries');
      if (strip && entries) { strip.style.display = 'block'; entries.textContent = 'Analysing +++ stack patterns\u2026'; }
      const res  = await fetch('/api/sessions/stack-analysis', {
        method: 'POST', headers: {'Content-Type':'application/json'},
        body: JSON.stringify({ project, writing, model: document.getElementById('intel-model-select')?.value || 'deepseek' }), signal
      });
      const data = await res.json();
      if (strip) strip.style.display = 'none';
      if (data.error) results.stack = '\u26a0 ' + data.error;
      else { results.stack = data.synthesis; results.sessionCount = data.session_count; }
    }
  } catch(e) {
    if (e.name === 'AbortError') return;
    textEl.textContent = '\u26a0 Error: ' + e.message;
    textEl.style.color = '#c94242';
    if (cancelBtn) cancelBtn.style.display = 'none';
    if (runBtn)    runBtn.disabled = false;
    return;
  }

  _intelAbort = null;
  if (cancelBtn) cancelBtn.style.display = 'none';
  if (runBtn)    runBtn.disabled = false;

  let raw = '';
  if (_intelMode === 'both' && results.library && results.sessions) {
    raw = results.library + '\n\n## SESSIONS \u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\n\n' + results.sessions;
  } else if (_intelMode === 'predict') {
    raw = results.predict || '\u26a0 No results returned.';
  } else if (_intelMode === 'stack') {
    raw = results.stack || '\u26a0 No stack analysis returned.';
  } else if (_intelMode === 'notes') {
    raw = results.notes || '\u26a0 No results returned.';
  } else {
    raw = results.library || results.sessions || '\u26a0 No results returned.';
  }

  _lastSynthesis = raw;
  textEl.style.fontStyle = 'normal';
  textEl.style.color     = 'var(--text)';
  renderSynthesisSections(raw, textEl);

  const parts = [];
  if (_intelMode === 'notes' && results.refCount !== undefined) {
    parts.push(results.refCount + ' references with your notes', (results.noteCount || 0) + ' notes');
    if (results.notesUsed < results.notesAvailable) parts.push('read ' + results.notesUsed + ' of ' + results.notesAvailable + ' (length limit)');
    results.refCount = undefined;
  }
  if (results.refCount     !== undefined) parts.push(results.refCount + ' references' + (results.trimmed ? ' (' + results.trimmed + ')' : ''));
  if (results.sessionCount !== undefined) parts.push(results.sessionCount + ' sessions');
  const scopeLabel = project ? 'project: ' + project : 'all projects';
  if (note) note.textContent = parts.join(' \u00b7 ') + ' \u00b7 ' + scopeLabel;
  if (saveBtn && project) saveBtn.style.display = 'inline-block';
  if (window._intelTimer) { clearInterval(window._intelTimer); window._intelTimer = null; }
  // v1.8.27 (#26): record the run; show actual vs estimate
  try {
    const dur = (Date.now() - (window._intelStartedAt || Date.now())) / 1000;
    const count = results.refCount !== undefined ? results.refCount : (results.sessionCount || 0);
    const est = window._intelEstimate;
    if (note) note.textContent += ' · took ' + _fmtDur(dur) + (est ? ' (estimated ' + _fmtDur(est) + ')' : '');
    fetch('/api/synthesis/history', { method: 'POST', headers: {'Content-Type':'application/json'},
      body: JSON.stringify({ model: document.getElementById('intel-model-select')?.value || '', mode: _intelMode, project, writing, count, duration_s: dur, estimate_s: est || null }) })
      .then(() => refreshIntelEstimate());
  } catch (e) {}
  // Populate network map panel
  populateNetworkMap(textEl.textContent || '');
}

async function populateIntelWritingFilter() {
  const wSel = document.getElementById('intelligence-writing-filter');
  if (!wSel) return;
  try {
    const res  = await fetch('/api/writing');
    const data = await res.json();
    if (Array.isArray(data)) _fillFilter(wSel, data, [['', 'All writing']]);
  } catch(e) {}
}

async function loadIntelligenceProjects() {
  const [projRes, writRes] = await Promise.all([
    fetch('/api/projects'),
    fetch('/api/writing'),
  ]);
  const projects = await projRes.json();
  const writings = await writRes.json();

  const sel  = document.getElementById('intelligence-project-filter');
  if (sel) _fillFilter(sel, projects, [['', 'All projects']]);

  const wSel = document.getElementById('intelligence-writing-filter');
  if (wSel && Array.isArray(writings)) _fillFilter(wSel, writings, [['', 'All writing']]);

  loadIntelSessionList();
}

// ── Intelligence session list ─────────────────────────────────────────────────
// Shows recent sessions with their project/writing tags so the researcher can
// see what Intelligence will draw from — and correct tags retroactively.
let _intelSessionProjects = [];
let _intelSessionWriting  = [];

async function loadIntelSessionList() {
  const list    = document.getElementById('intel-session-list');
  const countEl = document.getElementById('intel-session-count');
  if (!list) return;

  // Show hidden toggle state
  const showHidden = document.getElementById('intel-show-hidden')?.checked || false;

  try {
    const [pr, wr] = await Promise.all([fetch('/api/projects'), fetch('/api/writing')]);
    const pd = await pr.json();
    const wd = await wr.json();
    _intelSessionProjects = pd.map(p => ({ slug: p.slug || (p._filename||'').replace('.md',''), label: p.label || p.slug }));
    _intelSessionWriting  = wd.map(w => ({ slug: w.slug || (w._filename||'').replace('.md',''), label: (w.title || w.slug || '').slice(0,40) }));
  } catch(e) {}

  try {
    const url  = '/api/sessions/list?limit=200' + (showHidden ? '&show_hidden=true' : '');
    const res  = await fetch(url);
    const data = await res.json();
    const sessions = data.sessions || [];
    if (countEl) countEl.textContent = '— ' + sessions.length + (showHidden ? ' (incl. hidden)' : ' active');

    // Cache all sessions for client-side filtering
    _allIntelSessions = sessions;

    // Populate project filter dropdown
    const projFilter = document.getElementById('intel-session-project-filter');
    if (projFilter) {
      const currentProj = projFilter.value;
      projFilter.innerHTML = '<option value="">All projects</option>';
      const projSlugs = [...new Set(sessions.map(s => s.project).filter(Boolean))].sort();
      projSlugs.forEach(slug => {
        const o = document.createElement('option');
        o.value = slug; o.textContent = slug;
        if (slug === currentProj) o.selected = true;
        projFilter.appendChild(o);
      });
    }

    // Populate writing filter dropdown
    const writFilter = document.getElementById('intel-session-writing-filter');
    if (writFilter) {
      const currentWrit = writFilter.value;
      writFilter.innerHTML = '<option value="">All writing</option>';
      const writSlugs = [...new Set(sessions.map(s => s.writing).filter(Boolean))].sort();
      writSlugs.forEach(slug => {
        const o = document.createElement('option');
        o.value = slug; o.textContent = slug;
        if (slug === currentWrit) o.selected = true;
        writFilter.appendChild(o);
      });
    }

    filterIntelSessions();

  } catch(e) {
    const list = document.getElementById('intel-session-list');
    if (list) list.innerHTML = '<div style="font-family:monospace;font-size:11px;color:#c94242">Error loading sessions: ' + e.message + '</div>';
  }
}
function filterIntelSessions() {
  const q       = (document.getElementById('intel-session-search')?.value || '').toLowerCase().trim();
  const proj    = document.getElementById('intel-session-project-filter')?.value || '';
  const writ    = document.getElementById('intel-session-writing-filter')?.value || '';
  const dateQ   = (document.getElementById('intel-session-date-filter')?.value || '').trim();
  const countEl = document.getElementById('intel-session-count');
  const list    = document.getElementById('intel-session-list');
  if (!list) return;

  const filtered = _allIntelSessions.filter(s => {
    const matchQ    = !q || (s.title || s.filename || '').toLowerCase().includes(q);
    const matchProj = !proj || (s.project || '') === proj;
    const matchWrit = !writ || (s.writing || '') === writ;
    const matchDate = !dateQ || (s.created || s.filename || '').includes(dateQ);
    return matchQ && matchProj && matchWrit && matchDate;
  });

  if (countEl) countEl.textContent = '— ' + filtered.length + ' of ' + _allIntelSessions.length;

  if (!filtered.length) {
    list.innerHTML = '<div style="font-family:monospace;font-size:11px;color:var(--muted);font-style:italic;padding:8px 0">No sessions match filters</div>';
    return;
  }

  // Re-render using existing row-building logic from loadIntelSessionList
  // by calling it directly — simpler than duplicating the render logic
  list.innerHTML = '';
  filtered.forEach(s => {
    const isHidden = s.hidden === true || s.hidden === 'true';
    const row = document.createElement('div');
    row.style.cssText = 'padding:6px 0;border-bottom:1px solid var(--border);font-family:monospace;font-size:11px' + (isHidden ? ';opacity:0.5' : '');
    const dateEl = document.createElement('div');
    dateEl.style.cssText = 'font-size:9px;color:var(--muted);margin-bottom:2px';
    dateEl.textContent = (s.created || s.filename || '').slice(0,16).replace('T',' ') + ' UTC' +
      (s.project ? ' · ' + s.project : '') +
      (s.writing ? ' · ' + s.writing : '');
    const titleEl = document.createElement('div');
    titleEl.style.cssText = 'font-family:Georgia,serif;font-size:12px;color:var(--text);cursor:pointer;margin-bottom:3px';
    titleEl.textContent = (s.title || s.filename || '').slice(0, 100);
    titleEl.onclick = () => openSessionModal(s.filename, s.title || s.filename);
    // Tags input — saves on blur
    const tagsRow = document.createElement('div');
    tagsRow.style.cssText = 'display:flex;align-items:center;gap:4px';
    const tagsLabel = document.createElement('span');
    tagsLabel.style.cssText = 'font-size:9px;color:var(--muted);text-transform:uppercase;letter-spacing:.06em';
    tagsLabel.textContent = 'tags';
    const tagsInput = document.createElement('input');
    tagsInput.type = 'text';
    tagsInput.placeholder = 'comma separated…';
    tagsInput.value = s.tags || '';
    tagsInput.style.cssText = 'font-family:monospace;font-size:9px;background:var(--bg);border:1px solid var(--border);border-radius:3px;color:var(--text);padding:2px 6px;flex:1';
    tagsInput.onblur = async () => {
      try {
        await fetch('/api/sessions/' + encodeURIComponent(s.filename), {
          method: 'PATCH', headers: {'Content-Type':'application/json'},
          body: JSON.stringify({ tags: tagsInput.value.trim() })
        });
      } catch(e) {}
    };
    tagsRow.appendChild(tagsLabel);
    tagsRow.appendChild(tagsInput);
    row.appendChild(dateEl);
    row.appendChild(titleEl);
    row.appendChild(tagsRow);
    list.appendChild(row);
  });
}

function sortIntelSessions() {
  const sort = document.getElementById('intel-session-sort')?.value || 'date';
  if (sort === 'name') {
    _allIntelSessions.sort((a, b) =>
      (a.title || a.filename || '').toLowerCase().localeCompare((b.title || b.filename || '').toLowerCase())
    );
  } else if (sort === 'tags') {
    _allIntelSessions.sort((a, b) =>
      (a.tags || '').toLowerCase().localeCompare((b.tags || '').toLowerCase())
    );
  }
  // date: keep existing order (most recent first from API)
  filterIntelSessions();
}

function clearIntelSessionFilters() {
  const ids = ['intel-session-search','intel-session-date-filter'];
  ids.forEach(id => { const el = document.getElementById(id); if (el) el.value = ''; });
  ['intel-session-project-filter','intel-session-writing-filter'].forEach(id => {
    const el = document.getElementById(id); if (el) el.value = '';
  });
  filterIntelSessions();
}

async function saveSynthesis() {
  const project = (document.getElementById('intelligence-project-filter')?.value || '').trim();
  if (!project || !_lastSynthesis) return;
  const btn = document.getElementById('save-synthesis-btn');
  btn.textContent = 'Saving\u2026'; btn.disabled = true;
  await fetch('/api/projects/' + encodeURIComponent(project) + '/synthesis', {
    method: 'POST', headers: {'Content-Type':'application/json'},
    body: JSON.stringify({ synthesis: _lastSynthesis })
  });
  btn.textContent = 'Saved \u2713';
  setTimeout(() => { btn.textContent = 'Save to project'; btn.disabled = false; }, 2000);
}

// ── Broadcast ─────────────────────────────────────────────────────────────
async function checkBroadcast() {
  try {
    const res  = await fetch('/api/broadcast');
    const data = await res.json();
    if (data.title) {
      const textEl = document.getElementById('broadcast-text');
      // Show title + body if body exists, otherwise just title
      // Body carries what changed — bug fixes, new features — so researchers
      // know what's different without having to go looking.
      if (data.body) {
        textEl.innerHTML =
          '<strong>' + data.title + '</strong>' +
          ' &mdash; ' + data.body;
      } else {
        textEl.textContent = data.title;
      }
      document.getElementById('broadcast-banner').style.display = 'flex';
    }
  } catch(e) {}
}


// ── First-run setup check ─────────────────────────────────────────────────
async function checkSetupStatus() {
  try {
    const res  = await fetch('/api/setup-status');
    const data = await res.json();
    if (!data.configured) document.getElementById('setup-warning').style.display = 'block';
  } catch(e) {}
}
function dismissSetup() {
  document.getElementById('setup-warning').style.display = 'none';
}


// ── Save & Break ──────────────────────────────────────────────────────────
// Always writes a full local snapshot zip first (primary safety net).
// Git commit fires only if MARGINALIA_GIT_ENABLED=true in setup.env.
async function saveAndBreak() {
  const btn = document.getElementById('save-break-btn');
  btn.textContent = 'Saving\u2026'; btn.disabled = true;
  try {
    const res  = await fetch('/api/save-break', {
      method: 'POST', headers: {'Content-Type':'application/json'},
      body: JSON.stringify({ message: 'Session \u2014 ' + new Date().toISOString().slice(0,16) })
    });
    const data = await res.json();
    if (data.ok) {
      btn.textContent = 'Saved \u2713';
      // Show amber git indicator if git is enabled but failed
      if (data.git_enabled && !data.git_ok) {
        const indicator = document.getElementById('git-status-indicator');
        if (indicator) { indicator.style.color = '#c9a832'; indicator.title = 'Git push lagging — local backup is safe'; }
      }
    } else {
      btn.textContent = '\u26A0 Backup failed';
      alert('Backup failed: ' + (data.snapshot || 'unknown error'));
    }
  } catch(e) {
    btn.textContent = '\u26A0 Error';
  }
  btn.disabled = false;
  // Track last snapshot time for delta comparison
  window._lastSnapshotAt = new Date().toISOString();
  setTimeout(() => { btn.textContent = '\u2191 Save & Take a Break'; }, 3000);
}


// ── Session timer — rolling delta every 30 min, nudge every 2 hours ──────────
// silentSave fires the delta endpoint -- writes only changed files since last save.
// No prompt, no interruption. The 2h nudge is a gentle banner to take a break.
async function silentSave() {
  // Guard: skip if this tab is hidden (another tab is active).
  if (document.hidden) return;
  try {
    await fetch('/api/save-delta', {
      method: 'POST', headers: {'Content-Type':'application/json'},
      body: JSON.stringify({})   // v1.8.23: the server tracks its own last-backup marker
    });
    window._lastDeltaAt = new Date().toISOString();
  } catch(e) {}
}

// ── 2h nudge banner ───────────────────────────────────────────────────────────
// Gentle reminder to take a break and do a full snapshot.
// Auto-dismisses to delta after 60 seconds if ignored.
// If researcher is away, delta already ran silently -- no stale prompt on return.
function show2hNudge() {
  // Fire delta silently regardless -- catches changes if researcher is away
  silentSave();
  // Only show banner if tab is visible (researcher is present)
  if (document.hidden) return;
  let existing = document.getElementById('nudge-banner');
  if (existing) return; // already showing
  const banner = document.createElement('div');
  banner.id = 'nudge-banner';
  banner.style.cssText = 'position:fixed;bottom:60px;left:50%;transform:translateX(-50%);background:var(--surface);border:1px solid var(--accent);border-radius:6px;padding:10px 16px;font-family:monospace;font-size:12px;color:var(--text);display:flex;gap:12px;align-items:center;z-index:9999;box-shadow:0 2px 8px rgba(0,0,0,0.15)';
  banner.innerHTML = `<span>Two hours in \u2014 time to get up and move.</span>
    <button onclick="saveAndBreak();document.getElementById('nudge-banner').remove()" style="font-family:monospace;font-size:11px;padding:3px 8px;border:1px solid var(--accent);border-radius:3px;background:var(--accent);color:#fff;cursor:pointer">Snapshot & Break</button>
    <button onclick="document.getElementById('nudge-banner').remove()" style="font-family:monospace;font-size:11px;padding:3px 8px;border:1px solid var(--border);border-radius:3px;background:transparent;cursor:pointer">Keep going</button>`;
  document.body.appendChild(banner);
  // Auto-dismiss after 60 seconds
  setTimeout(() => { if (document.getElementById('nudge-banner')) banner.remove(); }, 60000);
}

function showSessionNotePrompt() {
  document.getElementById('session-note-input').value = '';
  document.getElementById('session-note-overlay').style.display = 'flex';
}

async function submitSessionNote() {
  const note = document.getElementById('session-note-input').value.trim();
  const btn  = document.getElementById('session-note-submit');
  btn.textContent = 'Saving\u2026'; btn.disabled = true;
  try {
    await fetch('/api/save-break', {
      method: 'POST', headers: {'Content-Type':'application/json'},
      body: JSON.stringify({ message: note || 'Session note \u2014 ' + new Date().toISOString().slice(0,16) })
    });
  } catch(e) {}
  document.getElementById('session-note-overlay').style.display = 'none';
  btn.textContent = 'Save & Continue'; btn.disabled = false;
}

function dismissSessionNote() {
  document.getElementById('session-note-overlay').style.display = 'none';
}

setInterval(() => {
  sessionMinutes++;
  const h = Math.floor(sessionMinutes / 60), m = sessionMinutes % 60;
  document.getElementById('session-time').textContent =
    h > 0 ? 'Session: ' + h + 'h' + (m > 0 ? ' ' + m + 'm' : '') : 'Session: ' + m + 'm';

  // Rolling delta every 30 min -- silent, no prompt
  if (sessionMinutes % 30 === 0) silentSave();

  // 2h nudge -- gentle banner if researcher is active, delta runs silently if away
  if (sessionMinutes % 120 === 0) show2hNudge();
}, 60000);


// ── Related sessions strip ────────────────────────────────────────────────────
async function showRelatedSessions() {
  const strip    = document.getElementById('related-sessions-strip');
  const linksEl  = document.getElementById('related-sessions-links');
  const basisEl  = document.getElementById('related-sessions-basis');
  if (!strip || !linksEl) return;

  const projectSel = document.getElementById('synth-save-project');
  const project    = projectSel?.value?.trim() || '';
  const url        = '/api/sessions/list?limit=5' + (project ? '&project=' + encodeURIComponent(project) : '');

  try {
    const res  = await fetch(url);
    const data = await res.json();
    const sessions = (data.sessions || []).slice(0, 3);
    if (!sessions.length) { strip.style.display = 'none'; return; }

    // Cluster sessions by date + keyword overlap
    // Sessions from the same date with >40% shared keywords in title merge into one cluster
    const clusters = [];
    sessions.forEach(s => {
      const sDate  = (s.created || s.filename || '').slice(0,10);
      const sWords = new Set((s.title || s.filename || '').toLowerCase().split(/\W+/).filter(w => w.length > 3));
      // Try to merge into existing cluster
      let merged = false;
      for (const cluster of clusters) {
        if (cluster.date !== sDate) continue;
        const overlap = [...sWords].filter(w => cluster.words.has(w)).length;
        const unionSize = new Set([...sWords, ...cluster.words]).size;
        if (unionSize > 0 && overlap / unionSize > 0.3) {
          cluster.sessions.push(s);
          cluster.words = new Set([...cluster.words, ...sWords]);
          merged = true;
          break;
        }
      }
      if (!merged) clusters.push({ date: sDate, sessions: [s], words: sWords });
    });

    // Update basis label
    if (basisEl) {
      basisEl.textContent = project
        ? '— recent in project: ' + project
        : '— most recent sessions';
    }

    linksEl.innerHTML = '';
    clusters.forEach((cluster, i) => {
      if (i > 0) {
        const sep = document.createElement('span');
        sep.innerHTML = ' &nbsp;&middot;&nbsp; ';
        sep.style.color = 'var(--muted)';
        linksEl.appendChild(sep);
      }
      const s       = cluster.sessions[0];
      const count   = cluster.sessions.length;
      const display = (s.title || s.filename || '').slice(0, 70);
      // Truncate at word boundary if mid-word
      const trimmed = display.length < (s.title || '').length
        ? display.slice(0, display.lastIndexOf(' ')) || display
        : display;
      const link    = document.createElement('span');
      link.style.cssText = 'cursor:pointer;text-decoration:underline dotted;color:var(--accent)';
      link.title = count > 1 ? count + ' sessions clustered — click to view' : (s.filename || '');
      link.textContent   = trimmed + (count > 1 ? ' (' + count + ')' : '');
      link.onclick = count > 1
        ? () => openClusterModal(cluster.sessions, display)
        : () => openSessionModal(s.filename, s.title || s.filename);
      linksEl.appendChild(link);
    });
    strip.style.display = 'block';
  } catch(e) {
    strip.style.display = 'none';
  }
}


// ── Cluster modal — view all sessions in a clustered thread ──────────────────
function openClusterModal(sessions, clusterTitle) {
  let modal = document.getElementById('session-view-modal');
  if (!modal) {
    modal = document.createElement('div');
    modal.id = 'session-view-modal';
    modal.style.cssText = 'position:fixed;inset:0;background:rgba(0,0,0,.5);z-index:1000;display:flex;align-items:center;justify-content:center';
    modal.onclick = e => { if (e.target === modal) modal.remove(); };
    document.body.appendChild(modal);
  }
  modal.innerHTML = '<div style="background:var(--bg);border:1px solid var(--border);border-radius:6px;width:min(680px,92vw);max-height:80vh;display:flex;flex-direction:column;overflow:hidden">' +
    '<div style="padding:12px 16px;border-bottom:1px solid var(--border);display:flex;justify-content:space-between;align-items:center">' +
    '<div><span style="font-family:monospace;font-size:12px;color:var(--text)">' + escHtml(clusterTitle) + '</span>' +
    '<span style="font-family:monospace;font-size:10px;color:var(--muted);margin-left:10px">' + sessions.length + ' sessions in this thread</span></div>' +
    '<span onclick="document.getElementById(\'session-view-modal\').remove()" style="cursor:pointer;color:var(--muted);font-size:18px;line-height:1">&times;</span>' +
    '</div>' +
    '<div style="padding:10px 16px;overflow-y:auto;flex:1">' +
    sessions.map(s => '<div style="padding:8px 0;border-bottom:1px solid var(--border)">' +
      '<div style="font-family:monospace;font-size:9px;color:var(--muted);margin-bottom:3px">' + (s.created || s.filename || '').slice(0,16).replace('T',' ') + ' UTC</div>' +
      '<div style="font-family:Georgia,serif;font-size:12px;color:var(--accent);cursor:pointer;text-decoration:underline dotted" data-session="' + escHtml(s.filename) + '" data-title="' + escHtml(s.title || s.filename) + '" onclick="openSessionModal(this.dataset.session, this.dataset.title)">' +
      escHtml(s.title || s.filename) + '</div>' +
      '</div>'
    ).join('') +
    '</div>' +
    '<div style="padding:10px 16px;border-top:1px solid var(--border)">' +
    '<button class="btn-secondary" style="font-size:10px" onclick="document.getElementById(\'session-view-modal\').remove()">Close</button>' +
    '</div></div>';
  modal.style.display = 'flex';
}

// ── Session modal — view related session content, inject or launch ────────────
async function openSessionModal(filename, title) {
  if (!filename) return;
  // Create or reuse modal
  let modal = document.getElementById('session-view-modal');
  if (!modal) {
    modal = document.createElement('div');
    modal.id = 'session-view-modal';
    modal.style.cssText = 'position:fixed;inset:0;background:rgba(0,0,0,.5);z-index:1000;display:flex;align-items:center;justify-content:center';
    modal.onclick = e => { if (e.target === modal) modal.remove(); };
    document.body.appendChild(modal);
  }
  const project = document.getElementById('synth-save-project')?.value?.trim() || '';
  const basisNote = project ? 'recent in project: ' + project : 'most recent sessions';
  modal.innerHTML = '<div style="background:var(--bg);border:1px solid var(--border);border-radius:6px;width:min(680px,92vw);max-height:80vh;display:flex;flex-direction:column;overflow:hidden">' +
    '<div style="padding:12px 16px;border-bottom:1px solid var(--border);display:flex;justify-content:space-between;align-items:center">' +
    '<div><span style="font-family:monospace;font-size:12px;color:var(--text)">' + escHtml(title || '') + '</span>' +
    '<span style="font-family:monospace;font-size:10px;color:var(--muted);margin-left:10px;font-style:italic">surfaced by: ' + basisNote + '</span></div>' +
    '<span onclick="document.getElementById(\'session-view-modal\').remove()" style="cursor:pointer;color:var(--muted);font-size:18px;line-height:1">&times;</span>' +
    '</div>' +
    '<div id="session-modal-body" style="padding:14px 16px;overflow-y:auto;flex:1;font-family:monospace;font-size:11px;color:var(--muted)">Loading\u2026</div>' +
    '<div style="padding:10px 16px;border-top:1px solid var(--border);display:flex;gap:8px">' +
    '<button class="btn-secondary" style="font-size:10px" id="svm-inject">+++ Inject as context</button>' +
    '<button class="btn-secondary" style="font-size:10px" id="svm-reopen" title="The same prompt, sources and settings, back in the prompt box">&#8635; Reopen</button>' +
    '<button class="btn-secondary" style="font-size:10px" id="svm-follow">&#8618; Launch follow-up</button>' +
    '<button class="btn-secondary" style="font-size:10px;margin-left:auto" onclick="document.getElementById(\'session-view-modal\').remove()">Close</button>' +
    '</div></div>';
  modal.style.display = 'flex';
  // v1.8.27: listeners instead of a file name pasted into onclick="…"
  document.getElementById('svm-inject').onclick = () => injectSessionIntoPrompt(filename);
  document.getElementById('svm-reopen').onclick = () => reopenSession(filename);
  document.getElementById('svm-follow').onclick = () => launchFollowUpFromSession(filename);

  try {
    const res  = await fetch('/api/sessions/' + encodeURIComponent(filename) + '/raw');
    const data = await res.json();
    const body = document.getElementById('session-modal-body');
    if (!body) return;
    const content = data.content || '';
    // Extract prompt and synthesis for readable display
    const lines = content.split('\n');
    let display = '';
    let inSection = false;
    lines.forEach(line => {
      if (line.startsWith('## Prompt') || line.startsWith('## Why I ran this') || line.startsWith('## Synthesis') || line.startsWith('## Notes')) {
        inSection = true;
        display += '<div style="color:var(--accent);margin:8px 0 4px;text-transform:uppercase;font-size:10px;letter-spacing:.06em">' + escHtml(line.replace('## ','')) + '</div>';
      } else if (line.startsWith('## ') && inSection) {
        inSection = false;
      } else if (inSection && line.trim()) {
        display += '<div style="color:var(--text);line-height:1.6;margin-bottom:2px">' + escHtml(line) + '</div>';
      }
    });
    body.innerHTML = display || '<div style="color:var(--muted)">No readable content found.</div>';
  } catch(e) {
    const body = document.getElementById('session-modal-body');
    if (body) body.textContent = 'Could not load session.';
  }
}

async function injectSessionIntoPrompt(filename) {
  try {
    const res  = await fetch('/api/sessions/' + encodeURIComponent(filename) + '/raw');
    const data = await res.json();
    const content = data.content || '';
    // Extract just the prompt section for injection
    const promptMatch = content.match(/## Prompt\n([\s\S]*?)(?:\n## |$)/);
    const promptText  = promptMatch ? promptMatch[1].trim() : content.slice(0, 500);
    const input = document.getElementById('prompt-input');
    if (input) {
      input.value = (input.value ? input.value + '\n\n+++\n\n' : '') + promptText;
      input.dispatchEvent(new Event('input'));
    }
    document.getElementById('session-view-modal')?.remove();
    showView('prompt', document.querySelector('.nav-btn[onclick*="prompt"]'));
  } catch(e) {}
}

// v1.8.21: the next prompt fired after "Launch follow-up" records which
// session it followed from (parent_session in the new session's frontmatter).
let pendingParentSession = '';
async function launchFollowUpFromSession(filename) {
  pendingParentSession = filename || '';
  try {
    const res  = await fetch('/api/sessions/' + encodeURIComponent(filename) + '/raw');
    const data = await res.json();
    const content = data.content || '';
    const synthMatch = content.match(/## Synthesis\n([\s\S]*?)(?:\n## |$)/);
    const synthText  = synthMatch ? synthMatch[1].replace(/<!--[\s\S]*?-->/g, '').trim() : '';   // v1.8.43: not the empty-section comment
    const promptMatch = content.match(/## Prompt\n([\s\S]*?)(?:\n## |$)/);
    const promptText  = promptMatch ? promptMatch[1].trim() : '';
    const input = document.getElementById('prompt-input');
    if (input) {
      _setAside(); draftNote();   // v1.8.43: an unsent prompt isn't written over
      input.value = (promptText ? promptText + '\n\n+++\n\n' : '') +
        (synthText ? synthText + '\n\n+++\n\n' : '') +
        'Following up on this session — ';
      input.dispatchEvent(new Event('input'));
    }
    document.getElementById('session-view-modal')?.remove();
    showView('prompt', document.querySelector('.nav-btn[onclick*="prompt"]'));
  } catch(e) {}
}

// ── Separator / prompt stacking ───────────────────────────────────────────────
function getActivePrompt() {
  const raw  = document.getElementById('prompt-input')?.value || '';
  const sep  = '+++';
  const parts = raw.split(sep).map(p => p.trim()).filter(Boolean);
  return parts.length > 0 ? parts[parts.length - 1] : raw;
}


// ── Font size adjustment ──────────────────────────────────────────────────────
// Sets a --ui-scale CSS variable in addition to root font-size.
// Elements using px inline styles are scaled via the variable; rem-based
// elements respond to the root font-size change directly.
const FONT_SIZE_DEFAULT = 14;
function adjustFontSize(delta) {
  const current = parseFloat(getComputedStyle(document.documentElement).fontSize) || FONT_SIZE_DEFAULT;
  const next    = Math.min(Math.max(current + delta, 11), 20);
  _applyFontSize(next);
  localStorage.setItem('marginalia-font-size', next);
  const label = document.getElementById('settings-font-size-label');
  if (label) label.textContent = next + 'px';
}
function resetFontSize() {
  _applyFontSize(FONT_SIZE_DEFAULT);
  localStorage.removeItem('marginalia-font-size');
  const label = document.getElementById('settings-font-size-label');
  if (label) label.textContent = FONT_SIZE_DEFAULT + 'px';
}
function _applyFontSize(px) {
  document.documentElement.style.fontSize = px + 'px';
  // Scale factor relative to default; used by CSS var(--ui-scale) consumers
  document.documentElement.style.setProperty('--ui-scale', (px / FONT_SIZE_DEFAULT).toFixed(3));
}
function initFontSize() {
  const saved = localStorage.getItem('marginalia-font-size');
  const px = saved ? parseFloat(saved) : FONT_SIZE_DEFAULT;
  _applyFontSize(px);
  const label = document.getElementById('settings-font-size-label');
  if (label) label.textContent = px + 'px';
}


// ── Author surname extraction ─────────────────────────────────────────────────
// Handles two canonical author format conventions:
//   "Last, First" (comma-separated, surname is the first token before the comma)
//   "First Last" (space-separated, semicolon between authors)
// Also handles:
//   Particles: Van der Berg, de la Torre, Tuhiwai Smith (preserve full particle+surname)
//   Lowercase names: bell hooks, adrienne maree brown (match as-is)
//   Hyphenated: Merleau-Ponty, Tuhiwai-Smith
// Returns a Set of lowercase surname strings for matching.
const SURNAME_PARTICLES = new Set(['van','de','der','den','la','le','du','di','von','da','al','el','bin','bint','ter','ten']);
function extractSurnames(authorsString) {
  const surnames = new Set();
  if (!authorsString) return surnames;

  // Split on semicolons first (First Last; First Last format), then commas that
  // aren't followed by a space+lowercase (which would be "Last, First" pairs).
  // Strategy: detect format by checking if the string contains ", " — if the
  // first segment has ", " it's likely "Last, First" convention.
  const hasCsvLastFirst = /^[A-Z][a-z]+,\s+[A-Z]/.test(authorsString.trim());

  if (hasCsvLastFirst) {
    // "Last, First M.; Last, First" format — surname is everything before first comma
    authorsString.split(/;\s*|,\s*(?=[A-Z])/).forEach(chunk => {
      const part = chunk.trim();
      if (!part) return;
      // In "Last, First" — last name is the first word(s) before the comma
      const beforeComma = part.split(',')[0].trim();
      const tokens = beforeComma.split(/\s+/);
      // Check for particle prefix: "Van der Berg" → keep "Van der Berg" or just "Berg"
      // We store the final non-particle token as the match surname
      let surname = '';
      for (let i = tokens.length - 1; i >= 0; i--) {
        const t = tokens[i].toLowerCase();
        if (SURNAME_PARTICLES.has(t)) continue;
        surname = tokens.slice(i).join(' ');
        break;
      }
      if (!surname) surname = beforeComma;
      surname = surname.replace(/[^a-zA-Z\-\s]/g, '').trim();
      if (surname.length > 3) surnames.add(surname.toLowerCase());
    });
  } else {
    // "First Last" format — semicolon or & between authors
    authorsString.split(/[;&]/).forEach(chunk => {
      const part = chunk.trim();
      if (!part) return;
      const tokens = part.split(/\s+/);
      if (tokens.length === 0) return;

      // Check for entirely lowercase name (bell hooks, adrienne maree brown)
      const allLower = tokens.every(t => t === t.toLowerCase() && /^[a-z]/.test(t));
      if (allLower) {
        // Use last token as surname key, but also add full name for matching
        const surname = tokens[tokens.length - 1].replace(/[^a-z\-]/g, '');
        if (surname.length > 2) surnames.add(surname);
        return;
      }

      // Normal "First Last" — find the last non-particle token as surname
      // and include any preceding particle in the stored value
      let surnameStart = tokens.length - 1;
      while (surnameStart > 0 && SURNAME_PARTICLES.has(tokens[surnameStart - 1].toLowerCase())) {
        surnameStart--;
      }
      const surnameParts = tokens.slice(surnameStart).join(' ').replace(/[^a-zA-Z\-\s]/g, '').trim();
      if (surnameParts.length > 3) surnames.add(surnameParts.toLowerCase());
    });
  }
  return surnames;
}

// Wrap every whole-word match of `terms` in text nodes of `root` in a <mark>.
// Text already inside a <mark> is left alone; markup is never re-scanned.
function _markTermsIn(root, terms, style) {
  const list = [...new Set((terms || []).map(t => String(t || '').trim()).filter(t => t.length >= 3))]
    .sort((a, b) => b.length - a.length).slice(0, 3000);
  if (!list.length || !root) return;
  const re = new RegExp('\\b(' + list.map(t => t.replace(/[.*+?^${}()|[\]\\]/g, '\\$&')).join('|') + ')\\b', 'gi');
  const walker = document.createTreeWalker(root, NodeFilter.SHOW_TEXT, {
    acceptNode: n => (n.parentNode && n.parentNode.closest && n.parentNode.closest('mark')) ? NodeFilter.FILTER_REJECT : NodeFilter.FILTER_ACCEPT });
  const nodes = [];
  while (walker.nextNode()) nodes.push(walker.currentNode);
  nodes.forEach(node => {
    const text = node.nodeValue;
    re.lastIndex = 0;
    if (!re.test(text)) return;
    re.lastIndex = 0;
    const frag = document.createDocumentFragment();
    let last = 0, m;
    while ((m = re.exec(text)) !== null) {
      if (m.index > last) frag.appendChild(document.createTextNode(text.slice(last, m.index)));
      const mk = document.createElement('mark');
      mk.style.cssText = style;
      mk.textContent = m[0];
      frag.appendChild(mk);
      last = m.index + m[0].length;
      if (m[0].length === 0) re.lastIndex++;
    }
    if (last < text.length) frag.appendChild(document.createTextNode(text.slice(last)));
    node.parentNode.replaceChild(frag, node);
  });
}

// ── Author/reference highlighting in model responses ─────────────────────────
async function highlightAuthorsInResponses() {
  try {
    const [refsRes, tagsRes] = await Promise.all([
      fetch('/api/references'),
      fetch('/api/keywords'),
    ]);
    const refsData = await refsRes.json();
    const refs     = Array.isArray(refsData) ? refsData : (refsData.references || []);   // v1.8.30: the route returns a list; this was always empty
    const allTags  = await tagsRes.json();  // array of keyword strings

    // Build surname set using robust extraction helper
    const surnames = new Set();
    refs.forEach(r => {
      extractSurnames(r.authors || '').forEach(s => surnames.add(s));
    });

    // Build concept set from library tags and themes
    // Tags are hyphen-separated (group-work) — we match each word and the full phrase
    // Themes are comma-separated strings — we match each theme phrase
    const libraryConceptsSet = new Set();
    allTags.forEach(t => {
      libraryConceptsSet.add(t.toLowerCase());
      // Also add individual words from hyphenated tags that are substantive
      t.split('-').forEach(w => { if (w.length > 4) libraryConceptsSet.add(w.toLowerCase()); });
    });
    refs.forEach(r => {
      (r.keywords || '').split(',').forEach(th => {
        const clean = th.trim().toLowerCase();
        if (clean.length > 3) libraryConceptsSet.add(clean);
      });
    });

    // Your own terms that should always surface even if not yet in the library
    // Rose (not in library) if absent from tags/themes, green/yellow if present
    // v1.8.42: they come from your PhDuffins; the fixed list was in public code
    const coreConceptsNotInLibrary = (await loadPhduffins()).map(p => (p.name || '').toLowerCase()).filter(c => c.length > 2 && !libraryConceptsSet.has(c));

    // v1.8.30 patch: highlight by walking text nodes with one pattern per
    // colour. The old code ran one string replace per term over the card's
    // HTML, so later terms also matched inside the <mark style="…"> tags it
    // had just inserted ("color", "style", "border", "background"…). Once
    // 1.8.30 fixed the empty reference list, ~600 surnames plus every keyword
    // went through that loop and the markup grew until the tab froze.
    const conceptStoplist = new Set([
      'learning','teaching','research','practice','knowledge','theory',
      'student','students','teacher','teachers','education','educational',
      'social','cultural','human','people','world','study','studies',
      'approach','process','experience','context','system','systems',
      'model','models','method','methods','analysis','framework',
      'based','using','through','within','across','about','their',
      'these','those','other','which','where','while','after',
      'understanding','development','thinking','reading','writing',
      'academic','university','school','course','class','program',
      'data','results','findings','evidence','review','literature',
    ]);
    const concepts = [...libraryConceptsSet].filter(c => c.length >= 5 && !conceptStoplist.has(c));
    const passes = [
      { terms: [...surnames], style: 'background:rgba(200,146,42,0.25);color:var(--accent);border-radius:2px;padding:0 2px' },
      { terms: concepts, style: 'background:rgba(61,139,55,0.15);color:#3d8b37;border-radius:2px;padding:0 2px' },
      { terms: coreConceptsNotInLibrary, style: 'background:rgba(201,66,98,0.15);color:#c94262;border-radius:2px;padding:0 2px' },
    ];
    document.querySelectorAll('.response-text').forEach(el => {
      if (el.dataset.highlighted) return;
      el.dataset.highlighted = '1';
      passes.forEach(p => _markTermsIn(el, p.terms, p.style));
    });
  } catch(e) {}
}


// v1.8.32: helpers for the surfaced panels
function _isSentenceStart(text, idx) {
  let j = idx - 1;
  while (j >= 0 && /[ \t*_#>`"\u201c\u2018(\[\-\u2013\u2014\u2022]/.test(text[j])) j--;
  if (j < 0) return true;
  return /[.!?:;\n\r]/.test(text[j]);
}
function _citeFollows(text, end) {
  return /^(?:['\u2019]s)?(?:\s+(?:et al\.?|and|&)\s*[A-Za-z\.]*)?,?\s*\(?\s*(?:1[5-9]\d\d|20\d\d)\b/.test(text.slice(end, end + 40));
}

// ── Synthesis refs chunk ──────────────────────────────────────────────────────
// Scans all model responses + synthesis for author surnames. Discounts names
// already present in the prompt (known context). Shows frequency count with
// green/yellow/rose library status. Rose names open search-confirm modal.
async function renderSynthesisRefsChunk(promptText, responsesText, synthesisText) {
  const container = document.getElementById('synth-refs-chunk');
  if (!container) return;

  try {
    const res  = await fetch('/api/references');
    const data = await res.json();
    const refs = Array.isArray(data) ? data : (data.references || []);   // v1.8.30: the route returns a list; this was always empty

    // Build surname → ref map using robust extraction helper
    const surnameMap = {};  // surname (lowercase) → { surname (display), title, status }
    refs.forEach(r => {
      extractSurnames(r.authors || '').forEach(s => {
        // Display form: capitalize first letter of each word
        const display = s.split(/\s+/).map(w => w.charAt(0).toUpperCase() + w.slice(1)).join(' ');
        surnameMap[s] = {
          surname: display,
          title:   r.title,
          status:  r.verification_status || 'surfaced',
        };
      });
    });

    // Extract surnames present in the prompt — these are known context, discount them
    const promptSurnames = new Set();
    const promptWords = promptText.split(/\s+/);
    promptWords.forEach(w => {
      const clean = w.replace(/[^a-zA-Z\-]/g, '').toLowerCase();
      if (clean.length > 3) promptSurnames.add(clean);
    });

    // Count surname appearances across responses + synthesis
    const allText = (responsesText + ' ' + synthesisText).toLowerCase();
    const rawText = responsesText + ' ' + synthesisText;
    const lowerWords = new Set((rawText.match(/\b[a-z][a-z\-]{2,}\b/g) || []));
    const counts  = {};
    Object.keys(surnameMap).forEach(s => {
      if (promptSurnames.has(s)) return;  // discount prompt names
      if (/\s/.test(s)) {   // van Manen, de la Mora: as before
        const re    = new RegExp(`\\b${s.replace(/[.*+?^${}()|[\]\\]/g, '\\$&')}\\b`, 'g');
        const hits  = (allText.match(re) || []).length;
        if (hits > 0) counts[s] = hits;
        return;
      }
      // v1.8.32: a name is a capitalized word in the middle of a sentence, or
      // one followed by a year ("Learning (2019)"). "According" at the start
      // of a sentence and "learning" the common word no longer count; a
      // surname that the answers also use in lowercase needs a year.
      const cap = s.charAt(0).toUpperCase() + s.slice(1);
      const re  = new RegExp(`\\b${cap.replace(/[.*+?^${}()|[\]\\]/g, '\\$&')}\\b`, 'g');
      const common = lowerWords.has(s);
      let hits = 0, m;
      while ((m = re.exec(rawText)) !== null) {
        const cite = _citeFollows(rawText, m.index + cap.length);
        if ((common || _isSentenceStart(rawText, m.index)) && !cite) continue;
        hits++;
      }
      if (hits > 0) counts[s] = hits;
    });

    // Split rose candidates into two buckets:
    // (1) roseNames — surname-shaped tokens (potential missing references)
    // (2) roseConcepts — concept-shaped tokens (potential missing tags/themes)
    // Heuristic: concept suffixes (-tion, -ism, -ity, -ment, -ence, -ogy, -ness, -ing)
    // or known philosophical/academic vocabulary → concept bucket.
    // Single capitalised word or hyphenated name pattern → name bucket.
    const CONCEPT_SUFFIXES = /(?:tion|ism|ity|ment|ence|ogy|ness|ing|ics|phy|sis|centric|esque|ward|esque)$/i;
    const KNOWN_CONCEPTS   = new Set([
      'phenomenology','embodiment','perception','consciousness','intentionality',
      'intersubjectivity','temporality','spatiality','materiality','ontology',
      'epistemology','hermeneutics','dialectics','positionality','relationality',
      'enactivism','autopoiesis','affordance','mediation','abstraction',
      'metacognition','cognition','motivation','regulation','integration',
      'constructivism','behaviourism','behaviorism','pragmatism','empiricism',
      'rationalism','idealism','realism','nominalism','structuralism',
      'poststructuralism','deconstruction','intersectionality',
      // Geographic/cultural adjectives that are concepts not surnames
      'eurocentric','eurocentric','anglocentric','anthropocentric','androcentric',
      'enlightenment','cartesianism','kantianism','hegelianism','marxism',
    ]);

    // Weighted contextual signals — terms appearing after these patterns
    // get higher confidence regardless of frequency count
    const AUTHOR_SIGNAL_PATTERNS = [
      /\blike\s+([A-Z][a-z]{2,}(?:\s+[A-Z][a-z]{2,})?)/g,
      /\bsuch as\s+([A-Z][a-z]{2,}(?:\s+[A-Z][a-z]{2,})?)/g,
      /\bdrawing on\s+([A-Z][a-z]{2,}(?:\s+[A-Z][a-z]{2,})?)/g,
      /\bbuilding on\s+([A-Z][a-z]{2,}(?:\s+[A-Z][a-z]{2,})?)/g,
      /\bfollowing\s+([A-Z][a-z]{2,}(?:\s+[A-Z][a-z]{2,})?)/g,
      /\baccording to\s+([A-Z][a-z]{2,}(?:\s+[A-Z][a-z]{2,})?)/g,
      /\bwork of\s+([A-Z][a-z]{2,}(?:\s+[A-Z][a-z]{2,})?)/g,
      /([A-Z][a-z]{2,}(?:\s+[A-Z][a-z]{2,})?)\s+(?:argues|contends|suggests|proposes|notes|shows|demonstrates|claims)\b/g,
      /\bas\s+([A-Z][a-z]{2,})\s+(?:notes|argues|shows|suggests)\b/g,
      /([A-Z][a-z]{2,})'s\s+(?:concept|framework|account|theory|notion|work)\b/g,
    ];
    const CONCEPT_SIGNAL_PATTERNS = [
      /\bconcept of\s+([a-z][a-z\-]{3,})/g,
      /\bnotion of\s+([a-z][a-z\-]{3,})/g,
      /\bwhat\s+\w+\s+calls\s+([a-z][a-z\-]{3,})/g,
      /\btermed\s+([a-z][a-z\-]{3,})/g,
      /\bknown as\s+([a-z][a-z\-]{3,})/g,
      /\btheory of\s+([a-z][a-z\-]{3,})/g,
      /\bpractice of\s+([a-z][a-z\-]{3,})/g,
      /\bframework of\s+([a-z][a-z\-]{3,})/g,
    ];

    // Build signal-weighted maps
    const authorSignalWeight  = {};  // tl → bonus weight from signal detection
    const conceptSignalWeight = {};
    const fullText = responsesText + ' ' + synthesisText;

    AUTHOR_SIGNAL_PATTERNS.forEach(pattern => {
      let m;
      while ((m = pattern.exec(fullText)) !== null) {
        const name = m[1].trim().toLowerCase();
        if (name.length > 3) authorSignalWeight[name] = (authorSignalWeight[name] || 0) + 2;
      }
    });
    CONCEPT_SIGNAL_PATTERNS.forEach(pattern => {
      let m;
      while ((m = pattern.exec(fullText)) !== null) {
        const term = m[1].trim().toLowerCase();
        if (term.length > 3) conceptSignalWeight[term] = (conceptSignalWeight[term] || 0) + 2;
      }
    });

    const roseNames     = {};  // potential missing references
    const roseConcepts  = {};  // potential missing tags/themes
    const roseContextMap = {};

    const allResponseSentences = (responsesText + ' ' + synthesisText).split(/[.!?]+/);
    // v1.8.31: a capitalized word that also appears in lowercase in the
    // answers is a concept (Relevance, Relationships in a list of the Rs),
    // not a person, unless a citation pattern names it as an author.
    const lowerSeen = new Set((fullText.match(/\b[a-z][a-z\-]{3,}\b/g) || []));
    // v1.8.32: capitalized words at the start of a sentence, a list item or a
    // heading ("According", "Focus", "**Learning**:") are not names or concepts.
    const tokens = [];
    { const tre = /\b[A-Z][a-z]{3,}(?:-[A-Z][a-z]{2,})?\b/g; let tm;
      while ((tm = tre.exec(fullText)) !== null) {
        if (_isSentenceStart(fullText, tm.index) && !authorSignalWeight[tm[0].toLowerCase()] && !_citeFollows(fullText, tm.index + tm[0].length)) continue;
        tokens.push(tm[0]);
      } }

    tokens.forEach(t => {
      const tl = t.toLowerCase();
      if (promptSurnames.has(tl)) return;
      if (surnameMap[tl]) return;
      if (t.includes('-') && t.split('-').some(p => surnameMap[p.toLowerCase()])) return;
      const skip = new Set([
        'this','that','they','their','there','these','those',
        'when','where','while','which','what','with','from','have','will','been',
        'also','into','over','than','then','each','more','most','such','both',
        'very','just','some','only','even','here','after','before','about',
        'through','between','during','however','although','therefore','furthermore',
        'consensus','divergence','unique','absent','voices','contributions',
        'survived','destabilized','unresolved','unasked','assumed','examiner',
        'survey','pressure','test','synthesis','model','research','study',
        'cognitive','embodied','learning','academic','physical','activity',
        'instead','rather','regarding','theory','zone','role','grounding',
        'proximal','concepts','section','above','below','across','within',
        'response','question','argument','approach','framework','perspective',
        'analysis','evidence','context','example','focus','sense','point',
        'given','found','noted','shows','takes','makes','based','used','using',
        'overall','similarly','likewise','furthermore','additionally','however',
        'therefore','specifically','particularly','essentially','generally',
        'bond','course','gauge','mortar','brick','bricks','masonry','mason',
        'simply','merely','directly','currently','recently','typically',
        'your','none','their','these','those','other','which','where',
        'buddhist','christian','islamic','western','eastern','ancient',
        'intentional','traditional','conventional','philosophical','psychological',
        'viewed','defined','without','regarding','stated','argued','noted',
        'proposed','suggested','described','explained','discussed','presented',
        // Geographic/cultural adjectives — concepts not surnames
        'european','american','african','asian','australian','canadian',
        'eurocentric','anglocentric','anthropocentric','androcentric',
        'enlightenment','medieval','colonial','postcolonial','imperial',
        'victorian','cartesian','platonic','aristotelian','socratic',
        // Common first names
        'francisco','rene','immanuel','gottfried','baruch','george','thomas',
        'william','john','david','michael','james','robert','richard','charles',
        'enrique','henri','marie','pierre','jean','hans','karl','heinrich',
        // Model names
        'gemini','deepseek','qwen','mistral','cohere','gemma','llama','claude',
        'openai','anthropic','chatgpt',
        // Calendar
        'january','february','march','april','june','july','august','september',
        'october','november','december','monday','tuesday','wednesday','thursday',
        'friday','saturday','sunday',
      ]);
      if (skip.has(tl)) return;

      // Capture sentence context
      if (!roseContextMap[tl]) {
        const sentence = allResponseSentences.find(s => s.includes(t));
        if (sentence) roseContextMap[tl] = sentence.trim().slice(0, 150);
      }

      // Classify: concept or name?
      // Signal weight boosts confidence regardless of frequency
      const isConceptBySignal = !!conceptSignalWeight[tl];
      const isAuthorBySignal  = !!authorSignalWeight[tl];

      if (CONCEPT_SUFFIXES.test(tl) || KNOWN_CONCEPTS.has(tl) || (isConceptBySignal && !isAuthorBySignal) ||
          (lowerSeen.has(tl) && !isAuthorBySignal)) {
        roseConcepts[tl] = (roseConcepts[tl] || 0) + 1 + (conceptSignalWeight[tl] || 0);
      } else {
        // Apply author signal boost
        roseNames[tl] = (roseNames[tl] || 0) + 1 + (authorSignalWeight[tl] || 0);
      }
    });

    // Also surface any signal-detected authors/concepts that didn't appear as capitalised tokens
    Object.entries(authorSignalWeight).forEach(([name, weight]) => {
      if (!surnameMap[name] && !promptSurnames.has(name) && weight >= 2) {
        roseNames[name] = Math.max(roseNames[name] || 0, weight);
      }
    });
    Object.entries(conceptSignalWeight).forEach(([term, weight]) => {
      if (weight >= 2 && term.length > 4) {
        roseConcepts[term] = Math.max(roseConcepts[term] || 0, weight);
      }
    });

    // Sort library hits by count descending
    const sorted = Object.entries(counts).sort((a, b) => b[1] - a[1]);

    // Filter and sort rose buckets — threshold ≥ 2, cap at 6 each
    const roseNamesFiltered    = Object.entries(roseNames)
      .filter(([, n]) => n >= 2).sort((a, b) => b[1] - a[1]).slice(0, 6);
    const roseConceptsFiltered = Object.entries(roseConcepts)
      .filter(([, n]) => n >= 2).sort((a, b) => b[1] - a[1]).slice(0, 6);

    if (!sorted.length && !roseNamesFiltered.length && !roseConceptsFiltered.length) {
      container.style.display = 'none';
      return;
    }

    container.style.display = 'block';
    container.innerHTML = '';

    // Header
    const hdr = document.createElement('div');
    hdr.style.cssText = 'font-family:monospace;font-size:10px;text-transform:uppercase;letter-spacing:.1em;color:var(--muted);margin-bottom:8px';
    hdr.textContent = 'References surfaced';
    container.appendChild(hdr);

    // Library entries
    sorted.forEach(([sl, count]) => {
      const info   = surnameMap[sl];
      const status = info.status;
      const color  = status === 'verified' ? '#3d8b37' : status === 'located' ? '#c9a832' : '#6e56cf';
      const row    = document.createElement('div');
      row.style.cssText = 'display:flex;align-items:baseline;justify-content:space-between;padding:3px 0;border-bottom:1px solid var(--border)';
      const left = document.createElement('span');
      left.style.cssText = `font-size:11px;color:${color};font-family:monospace`;
      left.textContent = info.surname;
      const right = document.createElement('span');
      right.style.cssText = 'font-size:10px;color:var(--muted);font-family:monospace';
      right.textContent = count + 'x · ' + (info.title || '').slice(0, 40) + (info.title && info.title.length > 40 ? '…' : '');
      row.appendChild(left);
      row.appendChild(right);
      container.appendChild(row);
    });

    // Rose names — potential missing references
    if (roseNamesFiltered.length) {
      const divider = document.createElement('div');
      divider.style.cssText = 'font-family:monospace;font-size:9px;text-transform:uppercase;letter-spacing:.1em;color:#c94262;margin:8px 0 4px';
      divider.textContent = 'Not in library — potential references';
      container.appendChild(divider);

      roseNamesFiltered.forEach(([tl, count]) => {
        const display = tl.split(/\s+/).map(w => w.charAt(0).toUpperCase() + w.slice(1)).join(' ');
        const context = roseContextMap[tl] || '';
        const row     = document.createElement('div');
        row.style.cssText = 'display:flex;align-items:baseline;justify-content:space-between;padding:3px 0;border-bottom:1px solid var(--border);cursor:pointer';
        row.title = context ? 'Context: ' + context : 'Search for ' + display;
        const left = document.createElement('span');
        left.style.cssText = 'font-size:11px;color:#c97a8a;font-family:monospace;text-decoration:underline dotted';
        left.textContent = display;
        const right = document.createElement('div');
        right.style.cssText = 'display:flex;gap:6px;align-items:center';
        const countEl = document.createElement('span');
        countEl.style.cssText = 'font-size:10px;color:var(--muted);font-family:monospace';
        countEl.textContent = count + 'x';
        const searchBtn = document.createElement('span');
        searchBtn.style.cssText = 'font-size:9px;color:#c97a8a;font-family:monospace;text-decoration:underline dotted;cursor:pointer';
        searchBtn.textContent = 'search';
        searchBtn.onclick = (e) => { e.stopPropagation(); openRoseAuthorSearch(display, context, row); };
        right.appendChild(countEl);
        right.appendChild(searchBtn);
        row.appendChild(left);
        row.appendChild(right);
        row.onclick = () => openRoseAuthorSearch(display, context, row);
        container.appendChild(row);
      });
    }

    // Rose concepts — potential missing tags/themes
    if (roseConceptsFiltered.length) {
      const divider2 = document.createElement('div');
      divider2.style.cssText = 'font-family:monospace;font-size:9px;text-transform:uppercase;letter-spacing:.1em;color:#6e56cf;margin:8px 0 4px';
      divider2.textContent = 'Not in library — concepts & themes';
      container.appendChild(divider2);

      roseConceptsFiltered.forEach(([tl, count]) => {
        const display = tl.charAt(0).toUpperCase() + tl.slice(1);
        const context = roseContextMap[tl] || '';
        const row     = document.createElement('div');
        row.style.cssText = 'padding:3px 0;border-bottom:1px solid var(--border)';
        const topRow = document.createElement('div');
        topRow.style.cssText = 'display:flex;align-items:baseline;justify-content:space-between';
        const left = document.createElement('span');
        left.style.cssText = 'font-size:11px;color:#6e56cf;font-family:monospace';
        left.textContent = display;
        const right = document.createElement('div');
        right.style.cssText = 'display:flex;gap:6px;align-items:center';
        const countEl = document.createElement('span');
        countEl.style.cssText = 'font-size:10px;color:var(--muted);font-family:monospace';
        countEl.textContent = count + 'x';
        const addTagBtn = document.createElement('span');
        addTagBtn.style.cssText = 'font-size:9px;color:#6e56cf;font-family:monospace;text-decoration:underline dotted;cursor:pointer';
        addTagBtn.textContent = '+ tag';
        addTagBtn.onclick = () => addConceptToLibrary(tl, 'tag', addTagBtn);
        const addThemeBtn = document.createElement('span');
        addThemeBtn.style.cssText = 'font-size:9px;color:#6e56cf;font-family:monospace;text-decoration:underline dotted;cursor:pointer';
        addThemeBtn.textContent = '+ theme';
        addThemeBtn.onclick = () => addConceptToLibrary(tl, 'theme', addThemeBtn);
        const searchBtn = document.createElement('span');
        searchBtn.style.cssText = 'font-size:9px;color:var(--muted);font-family:monospace;text-decoration:underline dotted;cursor:pointer';
        searchBtn.textContent = 'find sources';
        searchBtn.onclick = () => openRoseConceptSearch(tl, context, row);
        right.appendChild(countEl);
        right.appendChild(addTagBtn);
        right.appendChild(addThemeBtn);
        right.appendChild(searchBtn);
        topRow.appendChild(left);
        topRow.appendChild(right);
        row.appendChild(topRow);
        container.appendChild(row);
      });
    }

  } catch(e) {
    container.style.display = 'none';
  }
}

// Rose name search — fires OpenAlex author search inline below the row
async function openRoseAuthorSearch(name, context, rowEl) {
  // Show inline results below the row rather than navigating away
  let resultsEl = rowEl.nextSibling;
  if (resultsEl && resultsEl.dataset.roseResults) {
    resultsEl.remove(); return;  // toggle off
  }
  resultsEl = document.createElement('div');
  resultsEl.dataset.roseResults = '1';
  resultsEl.style.cssText = 'background:var(--bg);border:1px solid var(--border);border-radius:3px;padding:6px 8px;margin:2px 0 4px;font-family:monospace;font-size:10px';
  resultsEl.textContent = 'Searching\u2026';
  rowEl.parentNode.insertBefore(resultsEl, rowEl.nextSibling);

  try {
    // Use existing academic fetch with the name as query
    const res  = await fetch('/api/academic/fetch', {
      method: 'POST', headers: {'Content-Type':'application/json'},
      body: JSON.stringify({ query: name, doi: '', preferred_source: 'semantic_scholar' })
    });
    if (!res.ok) { resultsEl.textContent = 'No results found.'; return; }
    const data = await res.json();
    resultsEl.innerHTML = '';
    // academic/fetch returns a single best match — surface it with a link to search more
    if (data.title) {
      const item = document.createElement('div');
      item.style.cssText = 'padding:3px 0;cursor:pointer;color:var(--text)';
      // v1.8.22 security audit: external index data is escaped, never inserted as HTML
      item.innerHTML = `<span>${escHtml(data.title.slice(0,60))}</span> <span style="color:var(--muted)">${escHtml(String(data.year||''))} · ${escHtml((data.authors||'').slice(0,30))}</span>`;
      item.onclick = () => {
        showView('references', document.querySelector('.nav-btn[onclick*="references"]'));
        setTimeout(() => {
          const s = document.getElementById('academic-search-input');
          if (s) { s.value = name; s.focus(); }
        }, 300);
      };
      resultsEl.appendChild(item);
      const more = document.createElement('div');
      more.style.cssText = 'font-size:9px;color:var(--muted);margin-top:4px;cursor:pointer;text-decoration:underline dotted';
      more.textContent = 'Search for more \u2192';
      more.onclick = () => openRoseIngestSearch(name, context);
      resultsEl.appendChild(more);
    } else {
      resultsEl.textContent = 'No results — try the academic search manually.';
    }
  } catch(e) {
    resultsEl.textContent = 'Search failed — try the academic search manually.';
  }
}

// Rose concept search — fires local model pass to get refined terms, then OpenAlex
async function openRoseConceptSearch(concept, context, rowEl) {
  let resultsEl = rowEl.nextSibling;
  if (resultsEl && resultsEl.dataset.roseResults) {
    resultsEl.remove(); return;  // toggle off
  }
  resultsEl = document.createElement('div');
  resultsEl.dataset.roseResults = '1';
  resultsEl.style.cssText = 'background:var(--bg);border:1px solid var(--border);border-radius:3px;padding:6px 8px;margin:2px 0 4px;font-family:monospace;font-size:10px;color:var(--muted)';
  resultsEl.textContent = 'Finding related sources\u2026';
  rowEl.parentNode.insertBefore(resultsEl, rowEl.nextSibling);

  try {
    // Ask backend to run a model pass for refined search terms, then search
    const res  = await fetch('/api/refs-chunk/concept-search', {
      method: 'POST', headers: {'Content-Type':'application/json'},
      body: JSON.stringify({ concept, context })
    });
    const data = await res.json();
    const works = data.results || [];
    const terms = data.search_terms || concept;
    if (!works.length) {
      resultsEl.textContent = `No results for "${terms}".`;
      return;
    }
    resultsEl.innerHTML = `<div style="color:var(--muted);margin-bottom:4px">Searched: <em>${escHtml(terms)}</em></div>`;
    works.forEach(w => {
      const item = document.createElement('div');
      item.style.cssText = 'padding:3px 0;border-bottom:1px solid var(--border);cursor:pointer';
      item.innerHTML = `<span style="color:var(--text)">${escHtml((w.title||'').slice(0,60))}</span> <span style="color:var(--muted)">${escHtml(String(w.year||''))} · ${escHtml((w.authors||'').slice(0,30))}</span>`;
      item.onclick = () => {
        showView('references', document.querySelector('.nav-btn[onclick*="references"]'));
        setTimeout(() => {
          const s = document.getElementById('academic-search-input');
          if (s) { s.value = w.title || terms; s.focus(); }
        }, 300);
      };
      resultsEl.appendChild(item);
    });
  } catch(e) {
    resultsEl.textContent = 'Search failed — try the academic search manually.';
  }
}

// Add concept to library vocabulary as tag or theme
// For now surfaces a nudge to add it to a ref's tags/themes manually
// (Full vocabulary management comes in v1.7)
function addConceptToLibrary(concept, type, btn) {
  const original = btn.textContent;
  btn.textContent = '\u2713 noted';
  btn.style.color = '#3d8b37';
  // Route to References search with concept pre-filled so researcher can add it to a ref
  setTimeout(() => {
    showView('references', document.querySelector('.nav-btn[onclick*="references"]'));
    setTimeout(() => {
      const s = document.getElementById('ref-search');
      if (s) { s.value = concept; s.dispatchEvent(new Event('input')); }
    }, 300);
  }, 600);
}

// ── Researcher context block ──────────────────────────────────────────────────
// Stored in settings.json, injected into every model call via call_model().
// Without it the council defaults to assistant mode.
// v1.8.39: each project can have its
// own; a project without one uses the general one. The bar says which is in
// use, and what you type is saved when you click away.
let _ctxBusy = 0;
async function loadResearcherContext() {
  const el = document.getElementById('researcher-context-input'), pv = document.getElementById('researcher-context-preview');
  if (!el || el.dataset.dirty === '1' || document.activeElement === el) return;   // never over what you are typing
  const p = document.getElementById('session-project-select')?.value || '', w = document.getElementById('session-writing-select')?.value || '';
  const run = ++_ctxBusy;
  try {
    const d = await (await fetch('/api/researcher-context?project=' + encodeURIComponent(p) + '&writing=' + encodeURIComponent(w))).json();
    if (run !== _ctxBusy || el.dataset.dirty === '1') return;
    el.value = d.text || ''; el.dataset.saved = el.value; el.dataset.scope = d.scope || '';
    const own = (d.from || '').startsWith('project ');
    if (pv) pv.textContent = d.text ? (own ? _projectLabel(d.from.slice(8)) : 'general') + ': ' + d.text.replace(/\s+/g, ' ').slice(0, 90) + (d.text.length > 90 ? '\u2026' : '') : 'none set';
    const hint = document.getElementById('researcher-context-scope');
    if (hint) hint.textContent = d.scope ? (own || !d.text ? 'Saved in the project ' + _projectLabel(d.scope) + '.' : 'This is your general one. Change it here and ' + _projectLabel(d.scope) + ' gets its own.')
                                         : 'General: used when no project is picked, or the project has none of its own.';
  } catch (e) { if (pv) pv.textContent = 'could not be read'; }
}
function _projectLabel(slug) {
  const o = [...(document.getElementById('session-project-select')?.options || [])].find(x => x.value === slug);
  return o ? o.textContent : (_known.project.get(slug) || {}).label || slug;
}
function toggleResearcherContextEdit() {
  const edit = document.getElementById('researcher-context-edit');
  if (!edit) return;
  edit.style.display = edit.style.display === 'none' ? 'block' : 'none';
}
async function saveResearcherContext() {
  const el = document.getElementById('researcher-context-input'), st = document.getElementById('researcher-context-status');
  if (!el) return;
  if (el.value.trim() === (el.dataset.saved || '').trim()) { el.dataset.dirty = ''; if (st) st.textContent = ''; return; }
  const text = el.value;
  try {
    const r = await fetch('/api/researcher-context', { method: 'POST', headers: {'Content-Type':'application/json'}, body: JSON.stringify({ project: el.dataset.scope || '', text }) });
    const d = await r.json();
    if (!r.ok) throw new Error(d.error || 'not saved');
    el.dataset.saved = text; if (el.value === text) el.dataset.dirty = '';
    if (st) { st.textContent = '\u2713 Saved'; setTimeout(() => { st.textContent = ''; }, 2500); }
    if (document.activeElement !== el) loadResearcherContext();
  } catch (e) { if (st) st.textContent = '\u26a0 Not saved: ' + e.message; }   // what you typed stays in the box
}
async function _onScopeChange() { await saveResearcherContext(); loadResearcherContext(); }

// ── BibTeX export panel ───────────────────────────────────────────────────────
function toggleBibTexPanel() {
  const panel = document.getElementById('bibtex-panel');
  if (!panel) return;
  panel.style.display = panel.style.display === 'none' ? 'block' : 'none';
  if (panel.style.display === 'block') {
    checkExportIncomplete();
    refreshExportReport();
    refreshCslSyncStatus();
  }
}
function copyBibTexUrl() {
  const url = location.origin + '/api/export/bibtex';
  navigator.clipboard.writeText(url).then(() => {
    const btn = document.querySelector('[onclick="copyBibTexUrl()"]');
    if (btn) { const orig = btn.textContent; btn.textContent = '\u2713 Copied'; setTimeout(() => btn.textContent = orig, 2000); }
  });
}

// ── Rose name search — legacy alias ──────────────────────────────────────────
function openRoseIngestSearch(name, context) {
  const query = context || name;
  showView('references', document.querySelector('.nav-btn[onclick*="references"]'));
  setTimeout(() => {
    const searchInput = document.getElementById('academic-search-input');
    if (searchInput) { searchInput.value = query; searchInput.focus(); }
  }, 300);
}

// ── Network map — live session connections ────────────────────────────────────
async function populateNetworkMap(synthesisText) {
  const panel  = document.getElementById('network-map-panel');
  const body   = document.getElementById('network-map-body');
  const status = document.getElementById('network-map-status');
  if (!panel || !body) return;

  try {
    const res  = await fetch('/api/references');
    const data = await res.json();
    const refs = Array.isArray(data) ? data : (data.references || []);   // v1.8.30: the route returns a list; this was always empty

    // Find which authors/titles appear in the synthesis text
    const found = [];
    refs.forEach(r => {
      const authors = (r.authors || '').split(/[,;&]/);
      authors.forEach(a => {
        const surname = a.trim().split(/\s+/).pop()?.replace(/[^a-zA-Z\-]/g, '');
        if (surname && surname.length > 3 && synthesisText.includes(surname)) {
          if (!found.find(f => f.title === r.title)) {
            found.push({ surname, title: r.title, year: r.year, authors: r.authors });
          }
        }
      });
    });

    if (found.length === 0) {
      if (status) status.textContent = '— no canonical references surfaced';
      body.innerHTML = '<span style="color:var(--muted);font-size:11px">No references from your canonical record appeared in this synthesis. Consider adding the sources the model cited.</span>';
      return;
    }

    if (status) status.textContent = `— ${found.length} reference${found.length > 1 ? 's' : ''} surfaced`;
    body.innerHTML = found.map(f =>
      `<div style="padding:3px 0;border-bottom:1px solid var(--border)">
        <span style="color:var(--accent);font-family:monospace;font-size:10px">${f.surname} ${f.year || ''}</span>
        <span style="color:var(--text);font-size:11px;margin-left:6px">${f.title || ''}</span>
      </div>`
    ).join('');
  } catch(e) {
    if (status) status.textContent = '— unavailable';
  }
}

// ── Synthesis mode description ────────────────────────────────────────────────
// Updates the small descriptor line under the mode selector when mode changes,
// and syncs the "Currently: X" indicator at the top of the synthesis panel.
const SYNTH_MODE_DESCRIPTIONS = {
  survey:         'All models respond independently \u2014 find consensus, divergence, and what\u2019s still open.',
  pressure:       'After responses: what survived scrutiny, what was destabilized, what remains unresolved.',
  prompt_pressure:'Examines your question before firing \u2014 what are you assuming? What are you not asking?',
};
const SYNTH_MODE_LABELS = {
  survey:         'Survey',
  pressure:       'Pressure Test',
  prompt_pressure:'Prompt Pressure Test',
};
function updateSynthesisModeDescription() {
  const sel   = document.getElementById('synthesis-mode-select');
  const desc  = document.getElementById('synthesis-mode-desc');
  const label = document.getElementById('synthesis-mode-label');
  if (!sel) return;
  if (desc)  desc.textContent  = SYNTH_MODE_DESCRIPTIONS[sel.value] || '';
  if (label) label.textContent = SYNTH_MODE_LABELS[sel.value] || sel.value;
}

// ── Re-synthesise ─────────────────────────────────────────────────────────────
// Runs synthesis on the current prompt + existing model responses using the
// newly selected mode and model. Does not re-fire the models.
async function reSynthesise() {
  const prompt = document.getElementById('prompt-input')?.value?.trim();
  if (!prompt) { return; }
  const textEl    = document.getElementById('synthesis-text');
  const panel     = document.getElementById('synthesis-panel');
  const btn       = document.getElementById('resynth-btn');
  const synthMode = document.getElementById('synthesis-mode-select')?.value || 'survey';
  const synthModel= document.getElementById('synthesis-model-select')?.value || 'deepseek';

  if (!textEl || !panel) return;

  // Collect current response card text as the responses object
  const responseCards = [...document.querySelectorAll('.response-text')];
  const responses = {};
  responseCards.forEach(el => {
    const card  = el.closest('[id^="card-"]');
    const model = card?.id?.replace('card-', '');
    // v1.8.30: only real answers (error and "still trying" text used to go in)
    if (model && card.dataset.state === 'ok' && el.textContent.trim()) responses[model] = el.textContent.trim();
  });
  const _rb = document.getElementById('resynth-btn'); if (_rb) { _rb.style.outline = ''; }

  if (btn) { btn.textContent = '\u29d7 Synthesising\u2026'; btn.disabled = true; }
  panel.classList.add('pulsing');
  textEl.style.color     = 'var(--muted)';
  textEl.style.fontStyle = 'italic';
  textEl.innerHTML = '<div style="font-family:monospace;font-size:11px;color:var(--muted)">Re-synthesising\u2026</div>';

  try {
    const res  = await fetch('/api/synthesise', {
      method: 'POST', headers: {'Content-Type':'application/json'},
      body: JSON.stringify({ prompt, responses, synthesis_model: synthModel, synth_mode: synthMode,
                             library_refs: [..._libState.ticked], library_passages: _passagePayload().library_passages,
                             phduffins: _phSend() })
    });
    const data = await res.json();
    if (data.link_flags) renderLinkCheck(data.link_flags);   // v1.8.38
    panel.classList.remove('pulsing');
    textEl.style.color     = 'var(--text)';
    textEl.style.fontStyle = 'normal';
    if (data.synthesis) {
      _lastSynthesis = data.synthesis;
      renderSynthesisSections(data.synthesis, textEl);
      showSynthesisInjectRow(synthModel, synthMode);
      updateSynthesisModeDescription();
    } else {
      textEl.textContent = data.error || 'Re-synthesis failed.';
    }
  } catch(e) {
    panel.classList.remove('pulsing');
    textEl.textContent = 'Error: ' + e.message;
  } finally {
    if (btn) { btn.textContent = '\u21ba Re-synthesise'; btn.disabled = false; }
  }
}

// ── Prompt synthesis save to project ─────────────────────────────────────
// ── Prompt Pressure Test ──────────────────────────────────────────────────────
// Examines the researcher's question before firing — what is assumed, what is
// unasked, what would an examiner challenge. Targets the prompt itself, not
// model responses. Hardcore version of shower thought: moves inward not forward.
async function promptPressureTest() {
  const prompt = document.getElementById('prompt-input').value.trim();
  if (!prompt) {
    alert('Write a prompt first — Prompt Pressure Test examines your question before firing.');
    return;
  }
  // Find the button by its onclick attribute so we can show working state
  const btn = document.querySelector('[onclick*="promptPressureTest"]');
  const synthModel = document.getElementById('synthesis-model-select')?.value || 'deepseek';
  const panel      = document.getElementById('synthesis-panel');
  const textEl     = document.getElementById('synthesis-text');
  if (!panel || !textEl) return;

  // Show working state on button and panel immediately
  if (btn) { btn.textContent = '\u29d7 Examining\u2026'; btn.disabled = true; }
  panel.style.display = 'block';
  panel.classList.add('pulsing');
  textEl.style.color     = 'var(--muted)';
  textEl.style.fontStyle = 'italic';
  textEl.innerHTML = '<div style="font-family:monospace;font-size:11px;color:var(--muted)">Examining your prompt \u2014 checking assumptions, gaps, and examiner challenges\u2026</div>';

  try {
    const res  = await fetch('/api/synthesise', {
      method: 'POST',
      headers: {'Content-Type':'application/json'},
      body: JSON.stringify({
        prompt,
        responses: {},
        synthesis_model: synthModel,
        synth_mode: 'prompt_pressure'
      })
    });
    const data = await res.json();
    panel.classList.remove('pulsing');
    textEl.style.color     = 'var(--text)';
    textEl.style.fontStyle = 'normal';
    if (data.synthesis) {
      renderSynthesisSections(data.synthesis, textEl);
      showSynthesisInjectRow(synthModel, 'prompt_pressure');
    } else {
      textEl.textContent = data.error || 'Prompt pressure test unavailable.';
    }
  } catch(e) {
    panel.classList.remove('pulsing');
    textEl.textContent = 'Error: ' + e.message;
  } finally {
    if (btn) { btn.textContent = '\u25c6 Test prompt'; btn.disabled = false; }
  }
}

function showSynthesisInjectRow(modelName, mode) {
  // Show the inject checkbox after synthesis runs, with bias warning
  const row     = document.getElementById('synth-inject-row');
  const warning = document.getElementById('synth-inject-warning');
  if (!row) return;
  row.style.display = 'block';
  if (warning) {
    warning.textContent = '⚠ Synthesis was generated by ' + modelName.toUpperCase() +
      '. Adding it as context may amplify its framing in subsequent prompts.';
  }
}

function getSynthesisContext() {
  // Returns synthesis text if inject checkbox is checked, empty string otherwise
  const checkbox = document.getElementById('synth-inject-checkbox');
  if (!checkbox?.checked) return '';
  const textEl = document.getElementById('synthesis-text');
  return textEl ? textEl.innerText.trim() : '';
}

async function saveSynthesisToProject() {
  const project  = document.getElementById('synth-save-project')?.value?.trim();
  if (!project) { alert('Select a project first.'); return; }
  const synthesis = _lastSynthesis;
  if (!synthesis) return;
  const btn    = document.getElementById('synth-save-btn');
  const status = document.getElementById('synth-save-status');
  btn.disabled = true;
  try {
    await fetch('/api/projects/' + encodeURIComponent(project) + '/synthesis', {
      method: 'POST', headers: {'Content-Type':'application/json'},
      body: JSON.stringify({ synthesis })
    });
    // Retroactive write-back: if the last session was saved without a project,
    // PATCH it now so the canonical file reflects the project connection.
    if (window._lastSessionFilename) {
      const currentProject = document.getElementById('session-project-select')?.value?.trim();
      if (!currentProject) {
        // Session was fired without a project -- write it back now
        try {
          await fetch('/api/sessions/' + encodeURIComponent(window._lastSessionFilename), {
            method: 'PATCH', headers: {'Content-Type':'application/json'},
            body: JSON.stringify({ project })
          });
          // Also update the session-project-select so it reflects the new state
          const sel = document.getElementById('session-project-select');
          if (sel) sel.value = project;
          // Dismiss the no-project nudge
          const nudge = document.getElementById('no-project-nudge');
          if (nudge) nudge.remove();
        } catch(e) {} // write-back is best-effort, don't block on failure
      }
    }
    if (status) { status.style.display = 'inline'; setTimeout(() => { status.style.display = 'none'; }, 3000); }
  } catch(e) { alert('Save failed: ' + e.message); }
  btn.disabled = false;
}

function populateSynthProjectDropdown(projects) {
  const sel = document.getElementById('synth-save-project');
  if (sel) _fillPicker(sel, projects, 'Save to project\u2026', '');
}


// ── PDF folder scan ───────────────────────────────────────────────────────
async function scanPDFFolder() {
  const path     = document.getElementById('pdf-folder-path')?.value?.trim() || '';
  const resultEl = document.getElementById('pdf-scan-result');
  const ocrEl    = document.getElementById('pdf-ocr-needed');
  resultEl.className = 'import-result'; resultEl.style.display = 'none';
  if (ocrEl) ocrEl.style.display = 'none';
  const btn = document.querySelector('[onclick="scanPDFFolder()"]');
  if (btn) { btn.textContent = 'Scanning\u2026'; btn.disabled = true; }
  try {
    const res  = await fetch('/api/ingest/scan-pdf-folder', {
      method: 'POST', headers: {'Content-Type':'application/json'},
      body: JSON.stringify({ path })
    });
    const data = await res.json();
    if (data.error) {
      resultEl.className = 'import-result error'; resultEl.style.display = 'block';
      resultEl.textContent = data.error;
    } else {
      resultEl.className = 'import-result success'; resultEl.style.display = 'block';
      resultEl.textContent = data.message;
      if (data.ocr_needed && data.ocr_needed.length) {
        ocrEl.style.display  = 'block';
        ocrEl.textContent    = '\u26a0 ' + data.ocr_needed.length + ' file(s) need Gemma OCR \u2014 drop them in Capture below: ' + data.ocr_needed.slice(0,5).join(', ') + (data.ocr_needed.length > 5 ? ' +more' : '');
      }
      if (data.imported > 0) loadReferences();
    }
  } catch(e) {
    resultEl.className = 'import-result error'; resultEl.style.display = 'block';
    resultEl.textContent = 'Scan failed: ' + e.message;
  }
  if (btn) { btn.textContent = '\u{1F4C4} Scan'; btn.disabled = false; }
}


// ── Capture OCR ───────────────────────────────────────────────────────────
// ── Capture mode selector hint ────────────────────────────────────────────────
function updateCaptureHint() {
  const mode    = document.querySelector('input[name="capture-mode"]:checked')?.value || 'typed';
  const subtitle = document.querySelector('#view-ingest .import-section .import-section-title + div');
  if (!subtitle) return;
  if (mode === 'handwritten') {
    subtitle.innerHTML = 'Drop a photo or scanned PDF.<br>Gemma 4 OCR will read the handwriting (~15–45s per page). Accuracy on cursive varies — review the output before saving.';
  } else {
    subtitle.innerHTML = 'Drop a typed/digital PDF.<br>Text extracts in seconds via pdfplumber.';
  }
}

function handleCaptureDragOver(e) { e.preventDefault(); document.getElementById('capture-drop-zone').classList.add('drag-over'); }
function handleCaptureDragLeave() { document.getElementById('capture-drop-zone').classList.remove('drag-over'); }
function handleCaptureDrop(e) {
  e.preventDefault();
  document.getElementById('capture-drop-zone').classList.remove('drag-over');
  const f = e.dataTransfer.files[0];
  if (f) stageCapture(f);
}
function handleCaptureSelect(e) {
  const f = e.target.files[0];
  if (f) stageCapture(f);
}

let _stagedCaptureFile = null;

function stageCapture(file) {
  _stagedCaptureFile = file;
  const label  = document.getElementById('capture-drop-label');
  const goBtn  = document.getElementById('capture-go-btn');
  label.textContent = '✓ ' + file.name + ' — set mode above, then click Run Capture';
  if (goBtn) goBtn.style.visibility = 'visible';
}

function runStagedCapture() {
  if (!_stagedCaptureFile) return;
  const goBtn = document.getElementById('capture-go-btn');
  if (goBtn) goBtn.style.visibility = 'hidden';
  runCapture(_stagedCaptureFile);
}

async function runCapture(file) {
  const label    = document.getElementById('capture-drop-label');
  const resultEl = document.getElementById('capture-result');
  const preview  = document.getElementById('capture-text-preview');
  const note     = document.getElementById('capture-note')?.value?.trim() || '';
  resultEl.style.display = 'none';
  preview.style.display  = 'none';

  // Clear any previous action buttons
  const existingActions = document.getElementById('capture-actions');
  if (existingActions) existingActions.remove();

  const mode   = document.querySelector('input[name="capture-mode"]:checked')?.value || 'typed';
  const isPDF  = file.name.toLowerCase().endsWith('.pdf');
  if (mode === 'handwritten') {
    label.textContent = 'Running Gemma 4 OCR… (~15–45s per page)';
  } else {
    label.textContent = isPDF ? 'Extracting…' : 'Running Gemma 4 OCR… (~15–45s)';
  }

  const formData = new FormData();
  formData.append('file', file);
  formData.append('note', note);
  formData.append('mode', mode);

  try {
    const res  = await fetch('/api/ingest/ocr', { method: 'POST', body: formData });
    const data = await res.json();
    if (data.error) {
      resultEl.className = 'import-result error'; resultEl.style.display = 'block';
      resultEl.textContent = data.error;
    } else {
      resultEl.className = 'import-result success'; resultEl.style.display = 'block';
      resultEl.textContent = data.message;
      preview.style.display = 'block';
      preview.textContent   = data.text;

      // Action buttons — save extracted text as Note or Reference
      const actions = document.createElement('div');
      actions.id = 'capture-actions';
      actions.style.cssText = 'display:flex;gap:8px;margin-top:10px;align-items:center';

      const saveNoteBtn = document.createElement('button');
      saveNoteBtn.className = 'btn-primary';
      saveNoteBtn.style.fontSize = '11px';
      saveNoteBtn.textContent = '\u9670 Save as Note';
      saveNoteBtn.onclick = () => captureToNote(data.full_text || data.text, file.name, note, data.original || '');

      const saveRefBtn = document.createElement('button');
      saveRefBtn.className = 'btn-secondary';
      saveRefBtn.style.fontSize = '11px';
      saveRefBtn.textContent = '\u2117 Save as Reference';
      saveRefBtn.onclick = () => captureToReference(data.full_text || data.text, file.name);

      const hint = document.createElement('span');
      hint.style.cssText = 'font-family:monospace;font-size:10px;color:var(--muted)';
      hint.textContent = 'Note = your thinking \u00b7 Reference = someone else\u2019s work';

      actions.appendChild(saveNoteBtn);
      actions.appendChild(saveRefBtn);
      actions.appendChild(hint);
      preview.parentNode.insertBefore(actions, preview.nextSibling);
    }
  } catch(e) {
    resultEl.className = 'import-result error'; resultEl.style.display = 'block';
    resultEl.textContent = 'Capture failed: ' + e.message;
  }
  label.textContent = 'Click to choose or drag and drop';
}

function captureToNote(text, filename, contextNote, original) {
  // Pre-fill note editor and switch to Notes tab.
  // Also auto-saves a draft immediately so OCR text is never lost
  // if the researcher navigates away before hitting Save.
  const titleInput   = document.getElementById('new-note-title');
  const bodyInput    = document.getElementById('new-note-body');
  const sourceInput  = document.getElementById('new-note-source');
  const projectInput = document.getElementById('new-note-project');
  const title = filename.replace(/\.[^.]+$/, '').replace(/[_-]/g, ' ');
  const body  = contextNote ? contextNote + '\n\n---\n\n' + text : text;
  if (titleInput)  titleInput.value  = title;
  if (sourceInput) sourceInput.value = filename;
  if (bodyInput)   bodyInput.value   = body;
  const activeProject = document.getElementById('note-project-filter')?.value?.trim();
  if (projectInput && activeProject && activeProject !== 'all') {
    projectInput.value = activeProject;
  }

  // Auto-save draft to canonical immediately — text survives navigation
  fetch('/api/notes', {
    method: 'POST',
    headers: {'Content-Type':'application/json'},
    body: JSON.stringify({
      title:   '[DRAFT] ' + title,
      body:    body,
      source:  filename,
      original: original || '',   // v1.8.23: link the note to its stored scan
      project: (projectInput && activeProject !== 'all') ? activeProject : '',
      questions_raised: '',
      connections: '',
      writing: ''
    })
  }).then(() => {
    // Refresh note list so draft appears immediately
    if (typeof loadNotes === 'function') loadNotes();
  }).catch(() => {});

  // Switch to Notes tab
  const notesBtn = document.querySelector('[onclick*="notes"]');
  showView('notes', notesBtn);
  setTimeout(() => {
    if (titleInput) titleInput.focus();
    // Banner: remind researcher OCR needs review
    const existing = document.getElementById('ocr-review-banner');
    if (!existing) {
      const banner = document.createElement('div');
      banner.id = 'ocr-review-banner';
      banner.style.cssText = 'background:var(--surface);border:1px solid var(--border);border-left:3px solid var(--accent);border-radius:4px;padding:8px 12px;margin-bottom:10px;font-family:monospace;font-size:11px;color:var(--muted)';
      banner.innerHTML = '&#9685; OCR draft saved — review the text above for accuracy, edit if needed, then save again to confirm. The draft marked [DRAFT] is already in your notes.';
      if (titleInput?.parentNode) titleInput.parentNode.insertBefore(banner, titleInput);
    }
  }, 100);
}

function captureToReference(text, filename) {
  // Pre-fill the Add Reference panel with extracted text as annotation
  openAddPanel();
  const titleInput = document.getElementById('ref-title');
  const annoInput  = document.getElementById('ref-annotation');
  if (titleInput) titleInput.value = filename.replace(/\.[^.]+$/, '').replace(/[_-]/g, ' ');
  if (annoInput)  annoInput.value  = text.slice(0, 1000); // annotation field limit
}


// ── Notes ─────────────────────────────────────────────────────────────────
let allNotes = [];

async function loadNotes() {
  const res  = await fetch('/api/notes');
  allNotes   = await res.json();
  renderNotes();
}

function filterNotes() { renderNotes(); }

function renderNotes() {
  const q       = (document.getElementById('note-search')?.value || '').toLowerCase();
  const project = (document.getElementById('note-project-filter')?.value || '').trim();
  const list    = document.getElementById('note-list');
  if (!list) return;
  const filtered = allNotes.filter(n => {
    const matchSearch  = !q || [n.title, n.body, n.questions, n.connections, n.source].some(f => f && f.toLowerCase().includes(q));
    const matchProject = !project || (n.project || '').trim() === project;
    return matchSearch && matchProject;
  });
  if (!filtered.length) {
    list.innerHTML = '<div style="text-align:center;padding:40px;color:var(--muted);font-family:monospace;font-size:12px">No notes match</div>';
    return;
  }
  list.innerHTML = '';
  filtered.forEach(note => {
    const card = document.createElement('div');
    card.style.cssText = 'border:1px solid var(--border);border-left:3px solid var(--surfaced);border-radius:4px;padding:12px 14px;margin-bottom:8px;background:var(--surface)';
    // Header
    const topRow = document.createElement('div');
    topRow.style.cssText = 'display:flex;justify-content:space-between;align-items:baseline;margin-bottom:6px';
    const titleEl = document.createElement('div');
    titleEl.style.cssText = 'font-family:Georgia,serif;font-size:14px;font-weight:bold;color:var(--text)';
    titleEl.textContent = note.title || '';
    const metaEl = document.createElement('div');
    metaEl.style.cssText = 'font-family:monospace;font-size:10px;color:var(--muted)';
    metaEl.textContent = (note.created_at || '').slice(0,10);
    topRow.appendChild(titleEl);
    topRow.appendChild(metaEl);
    card.appendChild(topRow);
    // Chips
    const chips = [
      note.source  ? { label: '\u2117 ' + decodeURIComponent(note.source),  color: '#4285f4' } : null,
      note.project ? { label: '\u25c6 ' + note.project, color: 'var(--accent)' } : null,
      note.writing ? { label: '\u270e ' + note.writing, color: '#0891b2' } : null,
    ].filter(Boolean);
    if (chips.length) {
      const chipRow = document.createElement('div');
      chipRow.style.cssText = 'margin-bottom:8px';
      chips.forEach(c => {
        const chip = document.createElement('span');
        chip.className = 'tag';
        chip.style.cssText = `background:${c.color}18;color:${c.color};border:1px solid ${c.color}44`;
        chip.textContent = c.label;
        chipRow.appendChild(chip);
      });
      card.appendChild(chipRow);
    }
    // Body preview
    if (note.body) {
      const bodyEl = document.createElement('div');
      bodyEl.style.cssText = 'font-size:12px;color:var(--text);line-height:1.7;margin-bottom:8px;font-family:Georgia,serif';
      bodyEl.textContent = note.body.length > 300 ? note.body.slice(0,300) + '\u2026' : note.body;
      card.appendChild(bodyEl);
    }
    // Questions preview
    if (note.questions) {
      const qEl = document.createElement('div');
      qEl.style.cssText = 'font-size:11px;color:var(--muted);font-style:italic;border-left:2px solid var(--border);padding-left:8px;margin-bottom:8px';
      qEl.textContent = note.questions.length > 150 ? note.questions.slice(0,150) + '\u2026' : note.questions;
      card.appendChild(qEl);
    }
    // Actions
    const actions = document.createElement('div');
    actions.style.cssText = 'display:flex;gap:6px;margin-top:6px';
    const editBtn = document.createElement('button');
    editBtn.className = 'ref-action';
    editBtn.textContent = 'Edit';
    editBtn.onclick = () => openNoteEdit(note);
    const deleteBtn = document.createElement('button');
    deleteBtn.className = 'ref-action ref-action-danger';
    deleteBtn.textContent = '\u2715 Delete';
    deleteBtn.onclick = () => deleteNote(note._filename, deleteBtn);
    actions.appendChild(editBtn);
    // v1.8.23: the original scan/photo behind an OCR note
    if (note.original) {
      const ob = document.createElement('a');
      ob.className = 'ref-action';
      ob.textContent = '\u{1F4CE} Original';
      ob.href = '/api/attachments/' + encodeURIComponent(note.original);
      ob.target = '_blank'; ob.rel = 'noopener';
      ob.title = 'Open the stored original';
      actions.appendChild(ob);
      // v1.8.25: jump to a scan page ("--- Page N ---" / "[scan p. N]" in the text)
      const pages = [...new Set([...String(note.body || '').matchAll(/(?:-{2,}\s*Page\s+(\d{1,4})\s*-{2,}|\[scan p\. (\d{1,4})\])/gi)].map(m => m[1] || m[2]))];
      if (pages.length > 1) {
        const sel = document.createElement('select');
        sel.className = 'ref-action'; sel.style.cssText = 'font-size:10px;padding:2px 4px';
        sel.title = 'Open the original scan at this page';
        const o0 = document.createElement('option'); o0.textContent = 'scan page…'; o0.value = ''; sel.appendChild(o0);
        pages.forEach(n => { const o = document.createElement('option'); o.value = n; o.textContent = 'p. ' + n; sel.appendChild(o); });
        sel.onchange = () => { if (sel.value) window.open('/api/attachments/' + encodeURIComponent(note.original) + '#page=' + sel.value, '_blank', 'noopener'); sel.value = ''; };
        actions.appendChild(sel);
      }
    } else {
      const ab = document.createElement('button');
      ab.className = 'ref-action';
      ab.textContent = '\u{1F4CE} Attach original';
      ab.title = 'Attach the scan or photo this note was transcribed from';
      ab.onclick = () => attachNoteOriginal(note._filename, ab);
      actions.appendChild(ab);
    }
    // v1.8.25: capture cleanup (a new note; this one is never changed)
    if (String(note.body || '').length > 200 && !note.cleaned_from) {
      const cb = document.createElement('button');
      cb.className = 'ref-action';
      cb.textContent = '🧹 Clean up';
      cb.title = 'Make a tidied copy of these notes (repeated pages, broken lines, misread names). This note is never changed.';
      cb.onclick = () => openCleanup(note._filename);
      actions.appendChild(cb);
    }
    actions.appendChild(deleteBtn);
    card.appendChild(actions);
    list.appendChild(card);
  });
}

async function saveNote() {
  const title   = document.getElementById('new-note-title')?.value?.trim();
  const source  = document.getElementById('new-note-source')?.value?.trim() || '';
  const project = document.getElementById('new-note-project')?.value?.trim() || '';
  const writing = document.getElementById('new-note-writing')?.value?.trim() || '';
  const body    = document.getElementById('new-note-body')?.value?.trim() || '';
  if (!title) { alert('Title required.'); return; }
  await fetch('/api/notes', {
    method: 'POST', headers: {'Content-Type':'application/json'},
    body: JSON.stringify({ title, source, project, writing, body })
  });
  document.getElementById('new-note-title').value  = '';
  document.getElementById('new-note-source').value = '';
  document.getElementById('new-note-project').value = '';
  document.getElementById('new-note-writing').value = '';
  document.getElementById('new-note-body').value   = '';
  loadNotes();
}

let _editingNoteFilename = null;
function openNoteEdit(note) {
  _editingNoteFilename = note._filename;
  document.getElementById('note-edit-title').value       = note.title || '';
  document.getElementById('note-edit-source').value      = note.source || '';
  document.getElementById('note-edit-project').value     = note.project || '';
  document.getElementById('note-edit-writing').value     = note.writing || '';
  document.getElementById('note-edit-body').value        = note.body || '';
  document.getElementById('note-edit-questions').value   = note.questions || '';
  document.getElementById('note-edit-connections').value = note.connections || '';
  document.getElementById('note-edit-modal').style.display = 'flex';
}
function closeNoteEdit() {
  document.getElementById('note-edit-modal').style.display = 'none';
  _editingNoteFilename = null;
}
async function saveNoteEdit() {
  if (!_editingNoteFilename) return;
  const btn = document.getElementById('note-edit-save-btn');
  btn.textContent = 'Saving\u2026'; btn.disabled = true;
  await fetch('/api/notes/' + encodeURIComponent(_editingNoteFilename), {
    method: 'PUT', headers: {'Content-Type':'application/json'},
    body: JSON.stringify({
      title:       document.getElementById('note-edit-title').value.trim(),
      source:      document.getElementById('note-edit-source').value.trim(),
      project:     document.getElementById('note-edit-project').value.trim(),
      writing:     document.getElementById('note-edit-writing').value.trim(),
      body:        document.getElementById('note-edit-body').value.trim(),
      questions:   document.getElementById('note-edit-questions').value.trim(),
      connections: document.getElementById('note-edit-connections').value.trim(),
    })
  });
  btn.textContent = 'Save'; btn.disabled = false;
  closeNoteEdit();
  loadNotes();
}
async function deleteNote(filename, btn) {
  if (!filename) return;
  if (!confirm('Move this note to the trash? You can restore it from 🗑 Trash in References.')) return;
  btn.textContent = 'Deleting\u2026'; btn.disabled = true;
  await fetch('/api/notes/' + encodeURIComponent(filename), { method: 'DELETE' });
  loadNotes();
}

function populateNoteProjectFilter(projects) {
  const sel = document.getElementById('note-project-filter');
  if (sel) _fillFilter(sel, projects, [['', 'All projects']]);
}

function populateSessionScopeSelectors(projects) {
  // Populate the "Working on" project + writing selectors above the prompt.
  // Called whenever projects load — preserves current selection.
  const pSel = document.getElementById('session-project-select');
  const wSel = document.getElementById('session-writing-select');
  if (!pSel) return;
  const curP = pSel.value, curW = wSel ? wSel.value : '';
  _remember('project', projects); _fillPicker(pSel, projects, 'No project', curP);
  if (!curP) {
    // No prior selection — apply saved default project if any
    fetch('/api/settings').then(r => r.json()).then(s => {
      if (s.default_project) { pSel.value = s.default_project; loadResearcherContext(); }
    }).catch(() => {});
  }
  // Writing elements loaded separately
  loadWritingForScope(wSel, curW);
}

const _writShort = w => (w.title || _slugOf(w)).slice(0, 40) + (w.target ? ' \u2192 ' + w.target.slice(0, 24) : '');   // two versions of a proposal share a title
async function loadWritingForScope(sel, preserve) {
  if (!sel) return;
  try {
    const res  = await fetch('/api/writing');
    const data = await res.json();
    _remember('writing', data); _fillPicker(sel, data, 'No writing element', preserve, _writShort);
  } catch(e) {}
}


// ── Broadcast detail helper ────────────────────────────────────────────────────
// The broadcast banner now shows what changed, not just that something changed.
// BROADCAST_URL (in paths.py) should serve JSON:
// { "broadcast": { "active": true, "expires": "ISO", "title": "v1.4.0 live",
//   "body": "Session lock, read-only phone mode, what's changed detail in broadcast" } }

// ── UTC clock — updates every minute, visible in status bar ──────────────────
function updateUTCClock() {
  const now = new Date();
  const hh  = String(now.getUTCHours()).padStart(2,'0');
  const mm  = String(now.getUTCMinutes()).padStart(2,'0');
  const dd  = String(now.getUTCDate()).padStart(2,'0');
  const mo  = String(now.getUTCMonth()+1).padStart(2,'0');
  const el  = document.getElementById('utc-clock');
  if (el) el.textContent = `UTC ${hh}:${mm}`;
  // Also store as stamp format for build reference
  const stamp = mo + dd + '-' + hh + mm;
  if (el) el.dataset.stamp = stamp;
}
updateUTCClock();
setInterval(updateUTCClock, 60000);

// ── Init ──────────────────────────────────────────────────────────────────
checkBroadcast();
updateLocalWarning();
const _chipsReady = Promise.all([checkKeyStatus(), checkLocalModels()]);   // v1.8.43: the kept prompt sets its models after these
checkSetupStatus();
loadResearcherContext();
// Check for recently saved session — models may still be running if page was refreshed
(async () => {
  try {
    const res  = await fetch('/api/sessions/list?limit=1');
    const data = await res.json();
    const sessions = data.sessions || data || [];
    if (sessions.length) {
      const latest = sessions[0];
      const created = new Date(latest.created || latest.created_at || 0);
      const ageMs  = Date.now() - created.getTime();
      if (ageMs < 90000) {  // within 90 seconds
        const banner = document.createElement('div');
        banner.id = 'recent-session-banner';
        banner.style.cssText = 'position:fixed;top:0;left:0;right:0;z-index:999;background:#c9a832;color:#1a1a1a;font-family:monospace;font-size:11px;padding:6px 16px;display:flex;align-items:center;justify-content:space-between';
        banner.innerHTML = '<span>&#9711; A session was saved recently — models may still be running. <a href="#" onclick="showView(\'intelligence\',document.querySelector(\'.nav-btn[onclick*=intelligence]\'));document.getElementById(\'recent-session-banner\').remove();return false;" style="color:#1a1a1a;text-decoration:underline">Check Intelligence tab</a></span>' +
          '<span style="cursor:pointer;padding:0 8px" onclick="document.getElementById(\'recent-session-banner\').remove()">&#215;</span>';
        document.body.prepend(banner);
        setTimeout(() => banner.remove(), 15000);
      }
    }
  } catch(e) {}
})();
// Pre-populate session scope selectors and synth save dropdown on load
const _scopeReady = (async () => {
  try {
    const [projRes, writRes] = await Promise.all([
      fetch('/api/projects'),
      fetch('/api/writing'),
    ]);
    const projects = await projRes.json();
    const writings = await writRes.json();
    if (projects.length) {
      populateSessionScopeSelectors(projects);
      populateSynthProjectDropdown(projects);
      populateNoteProjectFilter(projects);
      updateFramingPreview();
    }
    // Writing selector loads independently — not gated on projects existing
    const wSel = document.getElementById('session-writing-select');
    _remember('project', projects); _remember('writing', writings);
    if (wSel && writings.length) _fillPicker(wSel, writings, 'No writing element', wSel.value, _writShort);
  } catch(e) {}
})();


// ── Academic Sources — Semantic Scholar, OpenAlex, Crossref ───────────────────
// Health checks, paper search, save to references, citation leads.
// Source is always stamped. Failover is automatic. Researcher decides what to chase.

let academicSource    = 'semantic_scholar';
let academicResult    = null;   // holds last fetch result for save

function setAcademicSource(src, btn) {
  academicSource = src;
  document.querySelectorAll('#src-ss, #src-oa').forEach(b => b.classList.remove('active'));
  if (btn) btn.classList.add('active');
}

// Health check — called on References tab open
async function checkAcademicHealth() {
  const indicators = {
    'semantic_scholar': document.getElementById('health-ss'),
    'openalex':         document.getElementById('health-oa'),
    'crossref':         document.getElementById('health-cr'),
  };
  // Reset to neutral while checking
  Object.values(indicators).forEach(el => { if (el) el.style.color = 'var(--muted)'; });

  try {
    const res  = await fetch('/api/academic/health');
    const data = await res.json();

    const map = {
      'semantic_scholar': indicators['semantic_scholar'],
      'openalex':         indicators['openalex'],
      'crossref':         indicators['crossref'],
    };
    const sourceMap = {
      'semantic_scholar': data.semantic_scholar,
      'openalex':         data.openalex,
      'crossref':         data.crossref,
    };

    for (const [key, el] of Object.entries(map)) {
      if (!el) continue;
      const status = sourceMap[key];
      if (status && status.status === 'ok') {
        el.style.color = '#7a9e7e';  // muted green -- warm not alarming
        el.title = `${key.replace('_', ' ')}: available`;
      } else if (status && status.status === 'rate_limited') {
        el.style.color = '#c9a04a';  // warm yellow -- distinct from amber/red, "busy not broken"
        el.title = `${key.replace('_', ' ')}: rate limited right now -- the service is up, just temporarily throttling this client. Try again shortly.`;
      } else {
        el.style.color = '#b87a4a';  // amber -- genuinely unreachable
        el.title = `${key.replace('_', ' ')}: unreachable`;
      }
    }
  } catch(e) {
    // Network error -- leave indicators neutral, do not alarm
  }
}

// Search or DOI lookup
async function academicSearch() {
  const input = document.getElementById('academic-search-input');
  const query = input ? input.value.trim() : '';
  if (!query) return;

  const preview = document.getElementById('academic-preview');
  if (preview) preview.style.display = 'none';
  closeLeadsPanel();

  // Determine if input looks like a DOI
  const isDOI = query.startsWith('10.') || query.includes('doi.org/');

  try {
    const res  = await fetch('/api/academic/fetch', {
      method:  'POST',
      headers: { 'Content-Type': 'application/json' },
      body:    JSON.stringify({
        query:            isDOI ? '' : query,
        doi:              isDOI ? query : '',
        preferred_source: academicSource,
      }),
    });

    if (!res.ok) {
      const err = await res.json();
      showAcademicError(err.error || 'No results found');
      return;
    }

    academicResult = await res.json();
    renderAcademicPreview(academicResult);
  } catch(e) {
    showAcademicError('Request failed -- check your connection');
  }
}

function renderAcademicPreview(result) {
  const preview = document.getElementById('academic-preview');
  if (!preview) return;

  const sourceEl   = document.getElementById('academic-preview-source');
  const titleEl    = document.getElementById('academic-preview-title');
  const metaEl     = document.getElementById('academic-preview-meta');
  const abstractEl = document.getElementById('academic-preview-abstract-text');
  const leadsBtn   = document.getElementById('academic-leads-btn');

  if (sourceEl)   sourceEl.textContent   = result.tldr_source || result.source || '';
  if (titleEl)    titleEl.textContent    = result.title || 'Untitled';
  if (metaEl)     metaEl.textContent     = [result.authors, result.year, result.venue].filter(Boolean).join(' · ');
  if (abstractEl) abstractEl.textContent = result.abstract || 'Abstract not available';

  // Show leads button only if DOI is present
  if (leadsBtn) {
    leadsBtn.style.display = result.url_doi ? 'inline-block' : 'none';
  }

  preview.style.display = 'block';
}

function showAcademicError(msg) {
  const preview = document.getElementById('academic-preview');
  if (!preview) return;
  document.getElementById('academic-preview-source').textContent = 'Error';
  document.getElementById('academic-preview-title').textContent  = msg;
  document.getElementById('academic-preview-meta').textContent   = '';
  document.getElementById('academic-preview-abstract-text').textContent = '';
  const leadsBtn = document.getElementById('academic-leads-btn');
  if (leadsBtn) leadsBtn.style.display = 'none';
  preview.style.display = 'block';
  academicResult = null;
}

function closeAcademicPreview() {
  const preview = document.getElementById('academic-preview');
  if (preview) preview.style.display = 'none';
  academicResult = null;
  closeLeadsPanel();
}

async function academicSaveToReferences() {
  if (!academicResult) return;
  try {
    const res  = await fetch('/api/academic/save-to-references', {
      method:  'POST',
      headers: { 'Content-Type': 'application/json' },
      body:    JSON.stringify(academicResult),
    });
    const data = await res.json();
    if (data.status === 'saved') {
      closeAcademicPreview();
      loadReferences();
      const input = document.getElementById('academic-search-input');
      if (input) input.value = '';
    }
  } catch(e) {
    // Silent -- loadReferences will show current state
  }
}

// Citation leads via Crossref
async function academicFetchLeads() {
  if (!academicResult || !academicResult.url_doi) return;

  const panel = document.getElementById('academic-leads-panel');
  const list  = document.getElementById('leads-list');
  const count = document.getElementById('leads-count');

  if (list)  list.innerHTML  = '<div style="font-size:11px;color:var(--muted);font-family:monospace">Fetching from Crossref...</div>';
  if (panel) panel.style.display = 'block';

  try {
    const res  = await fetch('/api/academic/leads', {
      method:  'POST',
      headers: { 'Content-Type': 'application/json' },
      body:    JSON.stringify({ doi: academicResult.url_doi }),
    });
    const data = await res.json();

    if (data.error || !data.leads) {
      if (list) list.innerHTML = `<div style="font-size:11px;color:var(--muted)">No leads available: ${escHtml(data.error || 'empty response')}</div>`;
      return;
    }

    if (count) count.textContent = `(${data.total} references)`;
    renderLeads(data.leads, list);
  } catch(e) {
    if (list) list.innerHTML = '<div style="font-size:11px;color:var(--muted)">Crossref unreachable</div>';
  }
}

// Leads state
let currentLeads = [];   // full leads array from last Crossref fetch

function renderLeads(leads, container) {
  currentLeads = leads || [];
  if (!container) return;
  if (!currentLeads.length) {
    container.innerHTML = '<div style="font-size:11px;color:var(--muted)">No reference list available for this paper</div>';
    updateLeadsSaveBtn();
    return;
  }

  const html = currentLeads.map((lead, idx) => {
    const title  = lead.title || lead.unstructured || 'Untitled reference';
    const meta   = [lead.author, lead.year, lead.journal].filter(Boolean).join(' · ');
    const inLib  = lead.already_in_library;
    const isOA   = lead.is_likely_oa;
    const hasDOI = !!lead.doi;

    const libBadge = inLib
      ? '<span style="font-size:9px;color:#7a9e7e;font-family:monospace;margin-left:4px">in library</span>'
      : '';
    const oaBadge = isOA && hasDOI
      ? '<span style="font-size:9px;color:#7a9e7e;font-family:monospace;margin-left:4px">open access</span>'
      : '';
    const doiLink = hasDOI
      ? `<a href="${lead.doi}" target="_blank" style="font-size:9px;font-family:monospace;color:var(--muted);text-decoration:none;margin-left:4px">${lead.doi_raw}</a>`
      : '';

    // Checkbox: only for leads not already in library
    const checkbox = !inLib
      ? `<input type="checkbox" data-lead-idx="${idx}" onchange="updateLeadsSaveBtn()" style="margin-right:6px;cursor:pointer;accent-color:var(--accent)">`
      : '<span style="display:inline-block;width:18px"></span>';

    // Preview toggle: only for leads with DOI
    const previewBtn = hasDOI && !inLib
      ? `<button onclick="toggleLeadPreview(${idx})" style="font-size:9px;padding:2px 6px;background:transparent;border:1px solid var(--border);border-radius:3px;color:var(--muted);cursor:pointer;margin-left:4px;font-family:monospace" id="lead-preview-btn-${idx}">+ preview</button>`
      : '';

    return `<div id="lead-row-${idx}" style="padding:6px 0;border-bottom:1px solid var(--border);opacity:${inLib ? '0.5' : '1'}">
      <div style="display:flex;align-items:flex-start;gap:4px">
        ${checkbox}
        <div style="flex:1">
          <div style="font-size:11px;font-weight:500;margin-bottom:2px">${title}${libBadge}${oaBadge}</div>
          <div style="font-size:10px;color:var(--muted)">${meta}${doiLink}${previewBtn}</div>
          <div id="lead-preview-${idx}" style="display:none;margin-top:6px;padding:8px;background:var(--bg);border:1px solid var(--border);border-radius:4px;font-size:10px;line-height:1.5;color:var(--text)">
            <span style="color:var(--muted);font-family:monospace">Fetching abstract...</span>
          </div>
        </div>
      </div>
    </div>`;
  }).join('');

  container.innerHTML = html;
  updateLeadsSaveBtn();
}

function updateLeadsSaveBtn() {
  const btn      = document.getElementById('leads-save-btn');
  if (!btn) return;
  const checked  = document.querySelectorAll('input[data-lead-idx]:checked');
  btn.style.display = checked.length > 0 ? 'inline-block' : 'none';
  btn.textContent   = checked.length === 1
    ? 'Save 1 lead to References'
    : `Save ${checked.length} leads to References`;
}

function toggleAllLeads() {
  const boxes   = document.querySelectorAll('input[data-lead-idx]');
  const allOn   = Array.from(boxes).every(b => b.checked);
  boxes.forEach(b => { b.checked = !allOn; });
  updateLeadsSaveBtn();
}

async function toggleLeadPreview(idx) {
  const pane = document.getElementById(`lead-preview-${idx}`);
  const btn  = document.getElementById(`lead-preview-btn-${idx}`);
  if (!pane) return;

  if (pane.style.display !== 'none') {
    pane.style.display = 'none';
    if (btn) btn.textContent = '+ preview';
    return;
  }

  pane.style.display = 'block';
  if (btn) btn.textContent = '- hide';

  const lead = currentLeads[idx];
  if (!lead || !lead.doi_raw) {
    pane.innerHTML = '<span style="color:var(--muted)">No DOI -- abstract unavailable</span>';
    return;
  }

  // Already fetched?
  if (pane.dataset.fetched) return;

  try {
    const res    = await fetch('/api/academic/fetch', {
      method:  'POST',
      headers: { 'Content-Type': 'application/json' },
      body:    JSON.stringify({ doi: lead.doi_raw, preferred_source: academicSource }),
    });
    if (!res.ok) throw new Error('not found');
    const data = await res.json();
    const abstract = data.abstract || 'Abstract not available from index';
    const source   = data.tldr_source || data.source || '';
    pane.innerHTML = `<div style="font-size:9px;color:var(--muted);font-family:monospace;margin-bottom:4px">${escHtml(source)}</div>${escHtml(abstract.replace(/<[^>]+>/g, " "))}`;
    pane.dataset.fetched = '1';
    // Auto-check this lead now that researcher has seen the abstract
    const box = document.querySelector(`input[data-lead-idx="${idx}"]`);
    if (box && !box.checked) box.checked = true;
    updateLeadsSaveBtn();
  } catch(e) {
    pane.innerHTML = '<span style="color:var(--muted)">Abstract unavailable from index</span>';
    pane.dataset.fetched = '1';
  }
}

async function saveCheckedLeads() {
  const checked = Array.from(document.querySelectorAll('input[data-lead-idx]:checked'));
  if (!checked.length) return;

  const btn = document.getElementById('leads-save-btn');
  if (btn) { btn.disabled = true; btn.textContent = 'Saving...'; }

  let saved = 0;
  for (const box of checked) {
    const idx  = parseInt(box.dataset.leadIdx);
    const lead = currentLeads[idx];
    if (!lead) continue;

    try {
      // Fetch full record (abstract etc) if not already previewed
      const pane = document.getElementById(`lead-preview-${idx}`);
      let result = null;

      if (lead.doi_raw) {
        const res = await fetch('/api/academic/fetch', {
          method:  'POST',
          headers: { 'Content-Type': 'application/json' },
          body:    JSON.stringify({ doi: lead.doi_raw, preferred_source: academicSource }),
        });
        if (res.ok) result = await res.json();
      }

      // Fall back to what Crossref gave us if fetch failed or no DOI
      if (!result) {
        result = {
          title:      lead.title || lead.unstructured || '',
          authors:    lead.author || '',
          year:       lead.year || '',
          url_doi:    lead.doi || '',
          abstract:   '',
          tldr_source: 'Crossref lead (no abstract retrieved)',
        };
      }

      await fetch('/api/academic/save-to-references', {
        method:  'POST',
        headers: { 'Content-Type': 'application/json' },
        body:    JSON.stringify(result),
      });
      saved++;

      // Mark row as saved
      box.checked   = false;
      box.disabled  = true;
      const row = document.getElementById(`lead-row-${idx}`);
      if (row) row.style.opacity = '0.4';
    } catch(e) {}
  }

  if (btn) { btn.disabled = false; }
  updateLeadsSaveBtn();
  loadReferences();
  // Refresh leads to update in-library flags
  if (saved > 0) academicFetchLeads();
}

function closeLeadsPanel() {
  const panel = document.getElementById('academic-leads-panel');
  if (panel) panel.style.display = 'none';
  currentLeads = [];
}

// ── Settings modal ────────────────────────────────────────────────────────────
// v1.8.33: the Export panel's "change where" link opens Settings at the box
async function openSettingsAtCsl() {
  await openSettingsModal();
  const el = document.getElementById('settings-csl-sync-path');
  if (el) { el.scrollIntoView({ block: 'center' }); el.focus(); }
}
async function openSettingsModal() {
  const overlay = document.getElementById('settings-modal-overlay');
  if (!overlay) return;
  overlay.style.display = 'flex';
  initFontSize(); // refresh label
  // Load persisted settings into modal
  try {
    const res  = await fetch('/api/settings');
    const data = await res.json();
    const defProj = document.getElementById('settings-default-project');
    const ragCb   = document.getElementById('settings-rag-default');
    const slmSel  = document.getElementById('settings-slm-default');
    if (ragCb)  ragCb.checked  = !!(data.rag_default);
    if (slmSel) slmSel.value   = data.slm_default || 'qwen2.5:0.5b';
    const cslPath = document.getElementById('settings-csl-sync-path');
    if (cslPath) cslPath.value = data.csl_sync_path || '';
    const cslErr = document.getElementById('settings-csl-error'); if (cslErr) cslErr.style.display = 'none';

    // Populate project dropdown
    if (defProj) {
      try {
        const pr = await fetch('/api/projects');
        const ps = await pr.json();
        _fillPicker(defProj, ps, 'No default', data.default_project || '');
      } catch(e) {}
    }
  } catch(e) {}
}

function closeSettingsModal() {
  const overlay = document.getElementById('settings-modal-overlay');
  if (overlay) overlay.style.display = 'none';
}

async function saveSettings() {
  try {
    const data = {};   // v1.8.39: only what this panel sets
    const ragCb   = document.getElementById('settings-rag-default');
    const slmSel  = document.getElementById('settings-slm-default');
    const defProj = document.getElementById('settings-default-project');
    if (ragCb)  data.rag_default     = ragCb.checked;
    if (slmSel) data.slm_default     = slmSel.value;
    if (defProj) data.default_project = defProj.value;
    const cslPath = document.getElementById('settings-csl-sync-path');
    if (cslPath) data.csl_sync_path = cslPath.value.trim();
    const sres = await fetch('/api/settings', {
      method: 'POST', headers: {'Content-Type':'application/json'},
      body: JSON.stringify(data)
    });
    if (!sres.ok) {   // v1.8.32: the CSL file path is checked before saving
      const e = await sres.json().catch(() => ({}));
      const el = document.getElementById('settings-csl-error');
      if (el) { el.textContent = e.error || 'Settings not saved'; el.style.display = ''; }
      return;
    }
    closeSettingsModal();
    if (data.csl_sync_path) fetch('/api/export/csl-json/sync', { method: 'POST' }).then(() => refreshCslSyncStatus()).catch(() => {});
    // Apply default project to session selector if set
    if (defProj) {
      const ss = document.getElementById('session-project-select');
      if (ss) ss.value = defProj.value;
    }
    // Apply RAG default to checkbox
    if (ragCb) {
      const ragEl = document.getElementById('rag-enable');
      if (ragEl && ragEl.checked !== ragCb.checked) ragEl.checked = ragCb.checked;
    }
    // Apply SLM default
    if (slmSel) {
      const slmEl = document.getElementById('slm-model-select');
      if (slmEl) slmEl.value = slmSel.value;
    }
  } catch(e) {}
}

// Apply settings defaults on page load
let _defaultsDone; const _defaultsReady = new Promise(r => { _defaultsDone = r; });
async function applySettingsDefaults() {
  try {
    const res  = await fetch('/api/settings');
    const data = await res.json();
    if (data.default_project) {
      const ss = document.getElementById('session-project-select');
      if (ss) { ss.value = data.default_project; loadResearcherContext(); }
    }
    if (data.rag_default !== undefined) {
      const ragEl = document.getElementById('rag-enable');
      if (ragEl) ragEl.checked = !!data.rag_default;
    }
    if (data.slm_default) {
      const slmEl = document.getElementById('slm-model-select');
      if (slmEl) slmEl.value = data.slm_default;
    }
  } catch(e) {} finally { _defaultsDone(); }
}

// ── RAG status ─────────────────────────────────────────────────────────────
// v1.8.31: RAG_TEMPORAL_PATTERNS / _ragShouldFire removed (dead since RAG
// became an explicit checkbox).
function _ragSetStatus(msg, active) {
  const el = document.getElementById('rag-status-label');
  if (!el) return;
  el.textContent = msg;
  el.style.color = active ? 'var(--text)' : 'var(--muted)';
}

async function _fireRAG(prompt) {
  // Returns { rag_context, rag_coverage } or {} on failure/skip
  const ragEl   = document.getElementById('rag-enable');
  const slmEl   = document.getElementById('slm-model-select');
  if (!ragEl || !ragEl.checked) return {};
  // v1.8.29: ticking ☍ RAG means "search the web for this prompt". It used to
  // fire only on news-style words (today, latest, who is…) and skip silently.
  _ragSetStatus('☍ RAG: fetching…', true);
  try {
    const res  = await fetch('/api/rag-query', {
      method: 'POST', headers: {'Content-Type':'application/json'},
      body: JSON.stringify({ prompt, model: slmEl?.value || 'qwen2.5:0.5b' })
    });
    if (!res.ok) {
      // v1.8.30: show why (hover for the full reason)
      let why = ''; try { why = (await res.json()).error || ''; } catch (e) {}
      _ragSetStatus('☍ RAG: failed' + (why ? ' — ' + why.slice(0, 140) : ''), false);
      const _l = document.getElementById('rag-status-label'); if (_l) _l.title = why || 'Web search failed';
      return {};
    }
    const data = await res.json();
    const count = data.snippet_count || 0;
    _ragSetStatus('☍ RAG: ' + count + ' web snippets', true);
    const _lbl = document.getElementById('rag-status-label'); if (_lbl) _lbl.title = 'Web search used: ' + (data.query_used || '');
    setTimeout(() => _ragSetStatus('☍ RAG', false), 8000);
    return {
      rag_context:  data.context_block   || '',
      rag_coverage: data.coverage_declaration || '',
    };
  } catch(e) { _ragSetStatus('☍ RAG: error', false); return {}; }
}

// ── Boulder/hill footer animation ─────────────────────────────────────────────
// Decorative only. Boulder climbs toward the cog at the hill crest on a 2h
// cycle tied to the autosave nudge timer, then rolls back. The cog is NOT
// a button and NOT connected to the settings modal.
(function initBoulderAnimation() {
  // Hill control points for the boulder path (x, y pairs, matching SVG polyline)
  const HILL_PTS = [
    [0,36],[600,36],[780,28],[850,18],[900,10],[940,6],[980,8],[1010,14],[1050,24],[1100,32],[1200,36]
  ];
  // Two-hour cycle in ms; matches autosave nudge
  const CYCLE_MS = 2 * 60 * 60 * 1000;
  const CREST_X  = 940; // x of hill cog

  function _lerp(a, b, t) { return a + (b - a) * t; }

  // Interpolate y position on hill given x progress (0=left edge, 1=crest)
  function _hillY(progress) {
    // progress 0..1 maps x from 0 to CREST_X
    const x = progress * CREST_X;
    for (let i = 1; i < HILL_PTS.length; i++) {
      const [x0, y0] = HILL_PTS[i-1];
      const [x1, y1] = HILL_PTS[i];
      if (x <= x1) {
        const t = (x - x0) / (x1 - x0);
        return _lerp(y0, y1, t);
      }
    }
    return 36;
  }

  function _updateBoulder(progress) {
    const circle = document.getElementById('boulder-circle');
    const crack  = document.getElementById('boulder-crack');
    if (!circle || !crack) return;
    const r = 5;
    const x = progress * CREST_X;
    const y = _hillY(progress) - r; // sit on top of hill, not through it
    circle.setAttribute('cx', x.toFixed(1));
    circle.setAttribute('cy', y.toFixed(1));
    // Crack rotates with progress to suggest rolling
    const angle = progress * 720;
    const rad   = angle * Math.PI / 180;
    crack.setAttribute('x1', (x + r * Math.cos(rad)).toFixed(1));
    crack.setAttribute('y1', (y + r * Math.sin(rad)).toFixed(1));
    crack.setAttribute('x2', (x - r * Math.cos(rad)).toFixed(1));
    crack.setAttribute('y2', (y - r * Math.sin(rad)).toFixed(1));
  }

  let _boulderStart = Date.now();
  let _rollingBack  = false;

  function _boulderFrame() {
    const elapsed = Date.now() - _boulderStart;
    let progress;
    if (!_rollingBack) {
      // Climb: ease-out over CYCLE_MS
      progress = Math.min(elapsed / CYCLE_MS, 1);
      progress = 1 - Math.pow(1 - progress, 2); // ease-out quad
      if (progress >= 1) { _rollingBack = true; _boulderStart = Date.now(); }
    } else {
      // Roll back: fast, ease-in, over 8 seconds
      progress = Math.max(1 - (elapsed / 8000), 0);
      progress = Math.pow(progress, 2); // ease-in
      if (progress <= 0) { _rollingBack = false; _boulderStart = Date.now(); }
    }
    _updateBoulder(progress);
    requestAnimationFrame(_boulderFrame);
  }

  // Start animation after short delay so page is ready
  setTimeout(() => requestAnimationFrame(_boulderFrame), 500);
})();


// ── Ref View Panel ────────────────────────────────────────────────────────

let _viewingRef = null;
let _citationStyle = 'apa';

function openRefView(ref) {
  _viewingRef = ref;
  _citationStyle = 'apa';

  const panel = document.getElementById('ref-view-panel');

  // Header
  document.getElementById('rvp-title').textContent   = ref.title  || '(no title)';
  document.getElementById('rvp-authors').textContent = ref.authors || '';

  // v1.8.27 (#6): every stored field and identifier, read-only; Edit changes
  // them. Built with textContent (the old block put year and type into HTML
  // unescaped).
  renderRefDetails(ref, document.getElementById('rvp-meta'));

  // Text blocks
  document.getElementById('rvp-abstract').textContent   = ref.abstract            || '';
  document.getElementById('rvp-annotation').textContent = ref.annotation          || '';
  document.getElementById('rvp-notes').textContent      = ref.user_notes          || '';
  document.getElementById('rvp-argument').textContent   = ref.argument_connection || '';
  const _rvi = document.getElementById('rvp-imported');   // v1.8.36
  if (_rvi) _rvi.textContent = ref.imported_notes || '';
  const _rvc = document.getElementById('rvp-connections');
  if (_rvc) { _rvc.innerHTML = ''; _renderCopiedPassages(ref, _rvc, 0); _renderRefConnections(ref, _rvc); }

  // Toggle section block visibility
  const _secMap = { abstract: ref.abstract, annotation: ref.annotation, notes: ref.user_notes, argument: ref.argument_connection, imported: ref.imported_notes };
  ['abstract','annotation','notes','argument','imported'].forEach(k => {
    const sec = document.getElementById('rvp-' + k + '-block');
    if (sec) sec.style.display = _secMap[k] ? '' : 'none';
  });

  // Incomplete warning
  const warnEl = document.getElementById('rvp-incomplete-warning');
  if (warnEl) {
    const missing = [];
    if (!ref.url_doi || !ref.url_doi.trim())  missing.push('DOI');
    if (!ref.journal && !ref.publisher)       missing.push('journal or publisher');
    if (!ref.year)                            missing.push('year');
    if (missing.length) {
      warnEl.style.display = '';
      warnEl.textContent   = '⚠️ Incomplete ref: missing ' + missing.join(', ') + '. Check before export.';
    } else {
      warnEl.style.display = 'none';
    }
  }

  // Render initial citation
  renderCitation(_citationStyle);

  panel.style.display = 'flex';
  // Trigger CSS transition
  requestAnimationFrame(() => panel.classList.add('open'));
}

function closeRefView() {
  const panel = document.getElementById('ref-view-panel');
  panel.classList.remove('open');
  setTimeout(() => { panel.style.display = 'none'; }, 280);
  _viewingRef = null;
}

function openEditFromView() {
  const ref = _viewingRef;
  closeRefView();
  if (ref && ref.filename) openEditModal(ref.filename);
}

function setCitationStyle(style) {
  _citationStyle = style;
  ['apa','mla','chicago'].forEach(s => {
    const btn = document.getElementById('cite-tab-' + s);
    if (!btn) return;
    if (s === style) {
      btn.style.background = 'var(--accent)'; btn.style.color = '#fff';
    } else {
      btn.style.background = 'var(--bg)'; btn.style.color = 'var(--text)';
    }
  });
  renderCitation(style);
}

function renderCitation(style) {
  const el = document.getElementById('rvp-citation-text');
  if (!el || !_viewingRef) return;
  // v1.8.27: formatters return escaped HTML (italics are real, not "<em>" text)
  el.innerHTML = formatCitation(_viewingRef, style);
}

// Copies with italics where the clipboard allows it (Word, Docs, Zettlr
// keep them), plain text otherwise.
function _copyRich(html, btn) {
  const tmp = document.createElement('div'); tmp.innerHTML = html;
  const plain = tmp.textContent;
  const done = () => { if (btn) { const o = btn.textContent; btn.textContent = 'Copied!'; setTimeout(() => btn.textContent = o, 1500); } };
  try {
    if (window.ClipboardItem && navigator.clipboard && navigator.clipboard.write) {
      navigator.clipboard.write([new ClipboardItem({ 'text/html': new Blob([html], { type: 'text/html' }), 'text/plain': new Blob([plain], { type: 'text/plain' }) })]).then(done, () => _copyPlain(plain, done));
      return;
    }
  } catch (e) {}
  _copyPlain(plain, done);
}
function _copyPlain(text, done) {
  if (navigator.clipboard && window.isSecureContext) { navigator.clipboard.writeText(text).then(done); return; }
  const ta = document.createElement('textarea'); ta.value = text; document.body.appendChild(ta); ta.select();
  try { document.execCommand('copy'); done(); } catch (e) {} ta.remove();
}

function copyRefCitation() {
  const el = document.getElementById('rvp-citation-text');
  if (!el) return;
  _copyRich(el.innerHTML, document.querySelector('#rvp-citation button'));
}

// ── Citation Formatters ───────────────────────────────────────────────────

function formatCitation(ref, style) {
  if (style === 'apa')     return _citeAPA(ref);
  if (style === 'mla')     return _citeMLA(ref);
  if (style === 'chicago') return _citeChicago(ref);
  return '';
}

function _authorList(authorsStr, maxFull, style) {
  if (!authorsStr) return '';
  const parts = authorsStr.split(/[,;](?!\s*\w+\s*$)|\sand\s/i).map(a => a.trim()).filter(Boolean);
  // heuristic: if comma-separated with Last, First pattern, handle accordingly
  // For simplicity treat the raw string as the author list
  return authorsStr.trim();
}

// ── v1.8.27: APA 7 reference (escaped HTML) ─────────────────────────────────
function _apaInitials(given) {
  return given.split(/\s+/).filter(Boolean).map(w => w.split('-').map(x => {
    const c = x.replace(/[^A-Za-zÀ-ÿ]/g, '');
    return c ? c[0] + '.' : '';   // case kept: "hooks, b."
  }).filter(Boolean).join('-')).join(' ');
}
function _apaAuthors(str) {
  const toks = String(str || '').split(';').map(t => t.trim()).filter(t => t && !/^(others|et al\.?)$/i.test(t));
  const names = toks.map(t => {
    if (/^\{.*\}$/.test(t)) return t.slice(1, -1);
    if (t.includes(',')) {
      const p = t.split(',').map(x => x.trim()), SX = /^(jr|sr|ii|iii|iv|v)\.?$/i, e = p.length === 2 && p[0].match(/^(.+\S)\s+((?:jr|sr)\.?|ii|iii|iv)$/i);
      if (p.length === 3 && SX.test(p[1])) [p[1], p[2]] = [p[2], p[1]]; else if (e) { p[0] = e[1]; p[2] = e[2]; }   // v1.8.47: "Eagan, Jr., M. K."
      const sfx = p.length === 3 && /^(jr|sr|ii|iii|iv|v)\.?$/i.test(p[2]) ? p[2] : '';
      const ini = _apaInitials(p[1] || '');
      return p[0] + (ini ? ', ' + ini : '') + (sfx ? ', ' + sfx : '');
    }
    const w = t.split(/\s+/);
    if (w.length < 2) return t;
    return w[w.length - 1] + ', ' + _apaInitials(w.slice(0, -1).join(' '));
  });
  if (!names.length) return '';
  if (names.length === 1) return names[0];
  if (names.length === 2) return names[0] + ', & ' + names[1];
  if (names.length <= 20) return names.slice(0, -1).join(', ') + ', & ' + names[names.length - 1];
  return names.slice(0, 19).join(', ') + ', . . . ' + names[names.length - 1];
}
function _endDot(s) { return /[.?!]$/.test(s) ? s : s + '.'; }
function _refLink(ref) {
  const u = String(ref.url_doi || '').trim();
  if (!u || /^(none|other)$/i.test(u)) return '';
  const m = u.match(/(10\.\d{4,9}\/\S+)/);
  if (m && !/hdl\.handle\.net/i.test(u)) return 'https://doi.org/' + m[1];
  return /^https?:\/\//.test(u) ? u : (/^[\w.-]+\.[a-z]{2,}/i.test(u) ? 'https://' + u : '');
}
function _apaEdition(ref) {
  const e = String(ref.edition || '').trim(), n = parseInt(e, 10); if (!e || e === '1') return '';
  if (!/^\d+$/.test(e)) return escHtml(e) + ' ed.';
  return e + (n % 100 > 10 && n % 100 < 14 ? 'th' : ['th', 'st', 'nd', 'rd'][n % 10] || 'th') + ' ed.';
}
function _citeAPA(ref) {
  ref = { ...ref, ...(ref.tidied || {}) };   // v1.8.57: as the export prints it
  const E = s => escHtml(String(s || '').trim());
  const I = s => '<i>' + E(s) + '</i>';
  const type = String(ref.source_type || '').toLowerCase();
  const aae  = String(ref.authors_are_editors || '').toLowerCase() === 'true';
  const auth = _apaAuthors(ref.authors) + (aae && ref.authors ? (String(ref.authors).includes(';') ? ' (Eds.)' : ' (Ed.)') : '');
  const year = '(' + (String(ref.year || '').trim() || 'n.d.') + ').';
  // v1.8.31: the sentence-case title Zettlr will print (server-side rule)
  const title = String(ref.apa_title || ref.title || 'Untitled').trim();
  const italicTitle = ['book', 'report', 'thesis', 'web', 'audiobook', 'dataset'].includes(type);
  let t = italicTitle ? _endDot(I(title)) : E(_endDot(title));
  // v1.8.52: (M. Symons, Trans.; 2nd ed.)
  const inT = [ref.translator ? E(_apaEditors(ref.translator).replace(/ \(Eds?\.\)$/, '')) + ', Trans.' : '', type === 'book' ? _apaEdition(ref) : ''].filter(Boolean).join('; ');
  if (inT) t = (italicTitle ? I(title.replace(/\.$/, '')) : E(title.replace(/\.$/, ''))) + ' (' + inT + ').';
  if (type === 'thesis') {
    const kind = /master/i.test(ref.genre || '') ? "Master's thesis" : 'Doctoral dissertation';
    t = I(title) + ' [' + kind + (ref.publisher ? ', ' + E(ref.publisher) : '') + '].';
  }
  const pages = String(ref.pages || '').replace(/\s*-+\s*/g, '–');
  let src = '';
  if (['journal', 'journal article', 'preprint', 'essay'].includes(type) && ref.journal) {
    src = I(ref.journal) + (ref.volume ? ', ' + I(ref.volume) : '') + (ref.issue ? '(' + E(ref.issue) + ')' : '') +
          (pages ? ', ' + E(pages) : (ref.article_number ? ', Article ' + E(ref.article_number) : '')) + '.';
  } else if (['chapter', 'conference', 'conference paper'].includes(type) && ref.journal) {
    const eds = ref.editors ? _apaEditors(ref.editors) : '';
    const br = [_apaEdition(ref), pages ? 'pp. ' + E(pages) : (type === 'chapter' && ref.chapter_number ? 'Chapter ' + E(ref.chapter_number) : '')].filter(Boolean).join(', ');   // v1.8.52
    src = 'In ' + (eds ? E(eds) + ', ' : '') + I(ref.journal) + (br ? ' (' + br + ')' : '') + '.' + (ref.publisher ? ' ' + E(_endDot(ref.publisher)) : '');
  } else if (type === 'web') {
    const site = ref.journal || ref.publisher || '';
    if (site && site !== auth) src = E(_endDot(site));
  } else if (type !== 'thesis' && ref.publisher && ref.publisher !== auth) {
    src = E(_endDot(ref.publisher));
  } else if (type !== 'thesis' && ref.journal) {
    src = I(ref.journal) + '.';
  }
  const ed = String(ref.eric_only) === 'true' && /^ED\d+$/.test(ref.eric_id || '') && !/10\.\d{4,9}\//.test(ref.url_doi || '') ? ref.eric_id : '';   // v1.8.47: APA 7, only in ERIC
  if (ed) { t = (italicTitle ? I(title.replace(/\.$/, '')) : E(title.replace(/\.$/, ''))) + ' (' + ed + ').'; src = 'ERIC.'; }
  const link = _refLink(ref) || (ed ? 'https://eric.ed.gov/?id=' + ed : '');
  const parts = auth ? [E(_endDot(auth)), year, t] : [t, year];
  if (src) parts.push(src);
  if (link) parts.push(E(link));
  if (/^\d{3,4}$/.test(String(ref.original_year || '').trim())) parts.push('(Original work published ' + E(ref.original_year) + ')');
  return parts.join(' ');
}
// v1.8.31: "R. Hayhoe & J. Pan (Eds.)" — editors are given initials first
function _apaEditors(str) {
  const toks = String(str || '').split(';').map(t => t.trim()).filter(Boolean);
  const names = toks.map(t => {
    if (/^\{.*\}$/.test(t)) return t.slice(1, -1);
    const p = t.split(',').map(x => x.trim());
    return p.length > 1 ? (_apaInitials(p[1]) + ' ' + p[0]).trim() : t;
  });
  const joined = names.length <= 2 ? names.join(' & ') : names.slice(0, -1).join(', ') + ', & ' + names[names.length - 1];
  return joined + (names.length > 1 ? ' (Eds.)' : ' (Ed.)');
}

function _escRef(ref) {
  const o = {};
  Object.keys(ref || {}).forEach(k => { o[k] = typeof ref[k] === 'string' ? escHtml(ref[k]) : ref[k]; });
  return o;
}

function _citeMLA(ref) {
  ref = _escRef(ref);   // v1.8.27: rendered as HTML now; values escaped
  const authors = ref.authors || 'Unknown';
  const title   = '"' + (ref.title || 'Untitled') + '."';
  const journal = ref.journal   || '';
  const volume  = ref.volume    || '';
  const issue   = ref.issue     || '';
  const year    = ref.year      || 'n.d.';
  const pages   = ref.pages     || '';
  const doi     = ref.url_doi   || '';
  const publisher = ref.publisher || '';

  let parts = [_endDot(authors), title];
  if (journal) {
    let src = '<em>' + journal + '</em>';
    if (volume) src += ', vol. ' + volume;
    if (issue)  src += ', no. '  + issue;
    src += ', ' + year;
    if (pages)  src += ', pp. '  + pages;
    parts.push(src + '.');
  } else if (publisher) {
    parts.push(publisher + ', ' + year + '.');
  } else {
    parts.push(year + '.');
  }
  if (doi) parts.push('DOI: ' + doi + '.');
  return parts.join(' ');
}

function _citeChicago(ref) {
  ref = _escRef(ref);   // v1.8.27: rendered as HTML now; values escaped
  const authors = ref.authors || 'Unknown';
  const title   = '"' + (ref.title || 'Untitled') + '."';
  const journal = ref.journal   || '';
  const volume  = ref.volume    || '';
  const issue   = ref.issue     || '';
  const year    = ref.year      || 'n.d.';
  const pages   = ref.pages     || '';
  const doi     = ref.url_doi   || '';
  const publisher = ref.publisher || '';

  let parts = [_endDot(authors), title];
  if (journal) {
    let src = '<em>' + journal + '</em>';
    if (volume) src += ' ' + volume;
    if (issue)  src += ', no. ' + issue;
    src += ' (' + year + ')';
    if (pages)  src += ': ' + pages;
    parts.push(src + '.');
  } else if (publisher) {
    parts.push(publisher + ', ' + year + '.');
  } else {
    parts.push(year + '.');
  }
  if (_refLink(ref)) parts.push(_refLink(ref) + '.');
  return parts.join(' ');
}

// ── Export Incomplete Check ───────────────────────────────────────────────

// v1.8.21 rewrite. The banner states counts by reason and opens the library
// filtered to exactly the flagged refs; each ref's reasons are in its audit
// badge tooltip. 1.8.20 mislabelled any audit issue as "no DOI or failed
// CrossRef enrichment" and offered no way to find the refs.
async function checkExportIncomplete() {
  try {
    const res  = await fetch('/api/export/incomplete-check');
    const data = await res.json();
    const bannerEl = document.getElementById('export-incomplete-banner');
    if (!bannerEl) return;
    const tog = document.getElementById('export-secondary-toggle');
    if (tog) tog.checked = !!data.export_secondary;
    const tl = document.getElementById('export-secondary-label');
    if (tl) tl.textContent = 'Include secondary citations in export' +
      (!data.export_secondary && data.secondary_excluded ? ' (' + data.secondary_excluded + ' left out now)' : '');
    if (data.flagged && data.flagged > 0) {
      const c = data.counts || {};
      const parts = [];
      if (c.no_doi)            parts.push(c.no_doi + ' with no identifier');
      if (c.enrichment_failed) parts.push(c.enrichment_failed + ' DOI but citation fields blank');
      if (c.other)             parts.push(c.other + ' other issues');
      bannerEl.innerHTML = '';
      const txt = document.createElement('span');
      txt.textContent = '⚠️ ' + data.flagged + ' of ' + data.total + ' refs may export badly: ' + parts.join(', ') +
        '. (A ref can have more than one reason.) ';
      const link = document.createElement('a');
      link.href = '#';
      link.textContent = 'Show these ' + data.flagged + ' refs';
      link.style.cssText = 'color:#856404;font-weight:bold';
      link.onclick = (e) => { e.preventDefault(); showExportFlagged(data.refs || []); };
      bannerEl.appendChild(txt);
      bannerEl.appendChild(link);
      bannerEl.style.display = '';
    } else {
      bannerEl.style.display = 'none';
    }
  } catch(e) { /* silent — non-critical */ }
}

function showExportFlagged(refs) {
  exportFlagFilter = new Set(refs.map(r => r.filename));
  let chip = document.getElementById('export-flag-chip');
  const list = document.getElementById('ref-list');
  if (!chip && list) {
    chip = document.createElement('div');
    chip.id = 'export-flag-chip';
    chip.style.cssText = 'font-family:monospace;font-size:11px;background:#fff3cd;border:1px solid #ffc107;color:#856404;border-radius:3px;padding:5px 8px;margin:6px 0';
    list.parentNode.insertBefore(chip, list);
  }
  if (chip) {
    chip.innerHTML = '';
    const t = document.createElement('span');
    t.textContent = 'Showing ' + exportFlagFilter.size + ' refs flagged for export — reasons in each ref\'s audit badge. ';
    const clr = document.createElement('a');
    clr.href = '#'; clr.textContent = 'clear';
    clr.style.color = '#856404';
    clr.onclick = (e) => { e.preventDefault(); exportFlagFilter = null; chip.remove(); renderRefs(); };
    chip.appendChild(t); chip.appendChild(clr);
  }
  renderRefs();
  list?.scrollIntoView({ behavior: 'smooth', block: 'start' });
}

// ── Trash (v1.8.22) ─────────────────────────────────────────────────────────
// Deletes move refs and notes to canonical/trash/. This modal lists them,
// restores them, and is the only place anything is removed for good.
async function openTrash() {
  document.getElementById('trash-modal')?.remove();
  let data;
  try { data = await (await fetch('/api/trash')).json(); }
  catch (e) { alert('Could not load the trash: ' + e.message); return; }
  const overlay = document.createElement('div');
  overlay.id = 'trash-modal';
  overlay.className = 'edit-modal-overlay';
  overlay.style.display = 'flex';
  overlay.onclick = () => overlay.remove();
  const box = document.createElement('div');
  box.className = 'edit-modal';
  box.onclick = (e) => e.stopPropagation();
  const h = document.createElement('h3');
  h.textContent = '🗑 Trash (' + (data.count || 0) + ')';
  box.appendChild(h);
  const note = document.createElement('div');
  note.style.cssText = 'font-family:monospace;font-size:10px;color:var(--muted);margin-bottom:10px';
  note.textContent = 'Deleted references and notes wait here. Restore puts a file back under its original name. Delete forever cannot be undone.';
  box.appendChild(note);
  const list = document.createElement('div');
  if (!data.items || !data.items.length) {
    list.textContent = 'The trash is empty.';
    list.style.cssText = 'font-family:monospace;font-size:11px;color:var(--muted);padding:10px 0';
  }
  (data.items || []).forEach(it => {
    const row = document.createElement('div');
    row.style.cssText = 'display:flex;gap:8px;align-items:center;padding:6px 0;border-bottom:1px solid var(--border);font-size:11px';
    const info = document.createElement('div');
    info.style.cssText = 'flex:1;min-width:0';
    const t = document.createElement('div');
    t.textContent = (it.kind === 'notes' ? '◆ ' : '◎ ') + (it.title || it.original);
    const m = document.createElement('div');
    m.style.cssText = 'font-family:monospace;font-size:9px;color:var(--muted)';
    const d = it.deleted_at || '';
    m.textContent = it.original + ' · deleted ' + d.slice(0,4) + '-' + d.slice(4,6) + '-' + d.slice(6,8) + ' ' + d.slice(9,11) + ':' + d.slice(11,13) + ' UTC' +
      (it.restorable ? '' : ' · a live file with this name exists');
    info.appendChild(t); info.appendChild(m);
    const rb = document.createElement('button');
    rb.className = 'btn-secondary'; rb.style.fontSize = '10px'; rb.textContent = 'Restore';
    rb.disabled = !it.restorable;
    rb.onclick = async () => {
      const r = await (await fetch('/api/trash/restore', { method: 'POST', headers: {'Content-Type':'application/json'},
        body: JSON.stringify({ kind: it.kind, trash_name: it.trash_name }) })).json();
      if (r.status !== 'restored') { alert(r.error || 'Restore failed'); return; }
      if (it.kind === 'references') await loadReferences();
      else if (typeof loadNotes === 'function') await loadNotes();
      openTrash();
    };
    const db = document.createElement('button');
    db.className = 'btn-secondary'; db.style.cssText = 'font-size:10px;color:#c0392b'; db.textContent = 'Delete forever';
    db.onclick = async () => {
      if (!confirm('Permanently delete "' + (it.title || it.original) + '"? This cannot be undone.')) return;
      const r = await (await fetch('/api/trash/empty', { method: 'POST', headers: {'Content-Type':'application/json'},
        body: JSON.stringify({ kind: it.kind, trash_name: it.trash_name, confirm: true }) })).json();
      if (r.status !== 'emptied') { alert(r.error || 'Delete failed'); return; }
      openTrash();
    };
    row.appendChild(info); row.appendChild(rb); row.appendChild(db);
    list.appendChild(row);
  });
  box.appendChild(list);
  const foot = document.createElement('div');
  foot.style.cssText = 'display:flex;gap:8px;justify-content:flex-end;margin-top:12px';
  if (data.items && data.items.length) {
    const eb = document.createElement('button');
    eb.className = 'btn-secondary'; eb.style.color = '#c0392b'; eb.textContent = 'Empty trash';
    eb.onclick = async () => {
      if (!confirm('Permanently delete all ' + data.items.length + ' items in the trash? This cannot be undone.')) return;
      const r = await (await fetch('/api/trash/empty', { method: 'POST', headers: {'Content-Type':'application/json'},
        body: JSON.stringify({ confirm: true }) })).json();
      if (r.status !== 'emptied') { alert(r.error || 'Empty failed'); return; }
      openTrash();
    };
    foot.appendChild(eb);
  }
  const cb = document.createElement('button');
  cb.className = 'btn-primary'; cb.textContent = 'Close';
  cb.onclick = () => overlay.remove();
  foot.appendChild(cb);
  box.appendChild(foot);
  overlay.appendChild(box);
  document.body.appendChild(overlay);
}

// ── v1.8.23.x: blank keywords say how to fill them ───────────────────────────
// The grey placeholder is the instructions: what fills this field for this ref.
function setKeywordsHint(sourceType) {
  const kw = document.getElementById('edit-keywords');
  const doiEl = document.getElementById('edit-doi');
  if (!kw || !doiEl) return;
  const type = sourceType || (document.getElementById('edit-type') || {}).value || '';
  const hasDoi = /10\.\d{4,9}\//.test(doiEl.value || '');
  const book = type === 'book' || type === 'chapter';
  kw.placeholder = hasDoi
    ? 'Empty — click 🔄 Enrich from DOI above to fill from OpenAlex, or type your own (comma separated)'
    : book
      ? 'Empty — books: set the ISBN (Find ISBN), then 🔧 Fix on the card offers library subject headings. Or type keywords, comma separated'
      : 'Empty — no DOI to fetch from. Type keywords (comma separated), or set a DOI first with Find DOI';
  if (!doiEl._kwHint) { doiEl._kwHint = true; doiEl.addEventListener('input', () => setKeywordsHint()); }
  const typeEl = document.getElementById('edit-type');
  if (typeEl && !typeEl._kwHint) { typeEl._kwHint = true; typeEl.addEventListener('change', () => setKeywordsHint()); }
}

// ── v1.8.23: attach an original to a note ────────────────────────────────────
function attachNoteOriginal(filename, btn) {
  const inp = document.createElement('input');
  inp.type = 'file';
  inp.accept = '.pdf,.jpg,.jpeg,.png,.webp,.heic';
  inp.onchange = async () => {
    const f = inp.files && inp.files[0];
    if (!f) return;
    btn.disabled = true; btn.textContent = 'Uploading\u2026';
    const fd = new FormData(); fd.append('file', f);
    try {
      const r = await (await fetch('/api/notes/' + encodeURIComponent(filename) + '/original', { method: 'POST', body: fd })).json();
      if (r.status !== 'attached') throw new Error(r.error || 'failed');
      if (typeof loadNotes === 'function') await loadNotes();
    } catch (e) { alert('Attach failed: ' + e.message); btn.disabled = false; btn.textContent = '\u{1F4CE} Attach original'; }
  };
  inp.click();
}

// ── v1.8.23: export setting for secondary citations ──────────────────────────
async function setExportSecondary(include) {
  try {
    await fetch('/api/settings/export-secondary', { method: 'POST', headers: {'Content-Type':'application/json'},
      body: JSON.stringify({ include: !!include }) });
  } catch (e) {}
  checkExportIncomplete();
}

// ── v1.8.23: backup status in the footer ─────────────────────────────────────
async function refreshBackupStatus() {
  const el = document.getElementById('backup-status');
  if (!el) return;
  try {
    const d = await (await fetch('/api/backup/status')).json();
    // v1.8.39: quiet while starting; an error stays until that backup works, and a click shows it
    el.style.cursor = ''; el.onclick = null;
    if (d.starting) { el.textContent = 'backup starting'; el.title = 'The first copy after a restart. Tried again every minute.'; el.style.color = 'var(--muted)'; return; }
    if (d.last_error) {
      el.textContent = '\u26A0 backup error'; el.title = 'Click to see why'; el.style.color = '#c0392b'; el.style.cursor = 'pointer';
      el.onclick = () => { const b = _overlay('backup-overlay', 'Backup error'); b.appendChild(_el('div', 'font-family:monospace;font-size:11px;white-space:pre-wrap;word-break:break-word;user-select:text', d.last_error));
        b.appendChild(_el('div', 'margin-top:8px;font-size:11px;color:var(--muted)', 'Your library is not affected. It is tried again on its own. Save & Take a Break writes a full copy now.')); };
      return;
    }
    if (!d.mirror_at) { el.textContent = 'mirror pending'; el.style.color = 'var(--muted)'; return; }
    const mins = Math.round((Date.now() - Date.parse(d.mirror_at)) / 60000);
    el.textContent = 'mirror ' + (mins < 1 ? 'just now' : mins + 'm ago');
    el.style.color = mins > 20 ? '#c9a832' : 'var(--muted)';
    el.title = 'Live mirror: ' + d.mirror_files + ' files in ' + d.backup_dir + '/live. Delta zips every 30 min.';
  } catch (e) {}
}
setInterval(refreshBackupStatus, 120000);
setTimeout(refreshBackupStatus, 3000);

// ── v1.8.23: APA "as cited in" for secondary citations ───────────────────────
// Follows cited_via to the first ref actually read; that ref's key is the one
// cited (secondary refs are not in the export, so their own keys would fail).
function apaAsCitedIn(ref) {
  // v1.8.23.x: an empty cited_via must match nothing (it used to match the
  // first ref with no stored cite_key, e.g. "@A._2026_natural-intelligence-").
  const byKey = k => k ? (allRefs || []).find(r => (r.export_key || '') === k || (r.cite_key || '') === k) : null;
  let via = byKey(String(ref.cited_via || '').trim()), guard = 0;
  while (via && String(via.secondary_citation || '').toLowerCase() === 'true' && guard++ < 20) via = byKey(String(via.cited_via || '').trim());
  if (!via || !via.export_key) return null;
  const toks = (ref.authors || '').split(';').map(t => t.trim()).filter(Boolean);
  const sur = t => t.startsWith('{') ? t.replace(/[{}]/g, '') : (t.includes(',') ? t.split(',')[0].trim() : t.split(/\s+/).pop());
  const names = toks.length === 0 ? 'Anon.' : toks.length === 1 ? sur(toks[0]) : toks.length === 2 ? sur(toks[0]) + ' & ' + sur(toks[1]) : sur(toks[0]) + ' et al.';
  return '[' + names + ', ' + (ref.year || 'n.d.') + ', as cited in @' + via.export_key + ']';
}

// v1.8.22: copy a cite key; falls back to a temporary textarea where the
// Clipboard API is unavailable (plain http on the Tailscale address).
function copyCiteKey(key, el) {
  const done = () => { if (!el) return; const t = el.textContent; el.textContent = 'copied ' + (key.startsWith('[') ? key : '@' + key); setTimeout(() => { el.textContent = t; }, 1200); };
  if (navigator.clipboard && window.isSecureContext) {
    navigator.clipboard.writeText(key).then(done).catch(() => fallback());
  } else { fallback(); }
  function fallback() {
    const ta = document.createElement('textarea');
    ta.value = key; ta.style.position = 'fixed'; ta.style.opacity = '0';
    document.body.appendChild(ta); ta.select();
    try { document.execCommand('copy'); done(); } catch (e) { prompt('Copy the cite key:', key); }
    ta.remove();
  }
}

// v1.8.21: follow a cited_via pointer to the ref that was actually read.
function jumpToCiteKey(key) {
  const target = (allRefs || []).find(r => (r.cite_key || '') === key || (r.export_key || '') === key);
  if (!target) { alert('No ref with cite key "' + key + '" in the library.'); return; }
  let card = document.querySelector('.ref-card[data-filename="' + CSS.escape(target._filename) + '"]');
  if (!card) {
    resetAllRefFilters();
    card = document.querySelector('.ref-card[data-filename="' + CSS.escape(target._filename) + '"]');
  }
  if (card) {
    card.scrollIntoView({ behavior: 'smooth', block: 'center' });
    card.style.outline = '2px solid #8e6bb8';
    setTimeout(() => { card.style.outline = ''; }, 2000);
  }
}

// ── v1.8.24: Fix panel, holding pen review, Find ISBN, Cited via picker ──────
// and "UI hidden in layers without
// explanation is not good". Fix proposes; nothing is saved until Apply ticked.
// All text from sources goes in via textContent (security audit).

function _el(tag, css, text) {
  const e = document.createElement(tag);
  if (css) e.style.cssText = css;
  if (text !== undefined) e.textContent = text;
  return e;
}

function _overlay(id, title) {
  let ov = document.getElementById(id);
  if (ov) ov.remove();
  ov = _el('div', 'position:fixed;inset:0;background:rgba(0,0,0,.45);z-index:3000;display:flex;align-items:flex-start;justify-content:center;overflow-y:auto;padding:40px 12px');
  ov.id = id;
  const box = _el('div', 'background:var(--surface, var(--bg));color:var(--text);border:1px solid var(--border);border-radius:6px;max-width:780px;width:100%;padding:16px 18px;font-size:12px');
  const head = _el('div', 'display:flex;justify-content:space-between;align-items:baseline;margin-bottom:8px');
  head.appendChild(_el('div', 'font-weight:bold;font-size:14px', title));
  const x = _el('button', 'font-size:12px', '×'); x.className = 'btn-secondary';
  x.onclick = () => ov.remove();
  head.appendChild(x);
  box.appendChild(head);
  ov.appendChild(box);
  document.body.appendChild(ov);
  return box;
}

function _refLabel(r) {
  const a = String(r.authors || '').split(';')[0].replace(/[{}]/g, '').split(',')[0].trim();
  return (a || 'Anon.') + ' ' + (r.year || 'n.d.') + ' — ' + String(r.title || '').slice(0, 90);
}

const _FIX_KIND_HELP = {
  set: 'Ticked changes are saved when you click Apply ticked.',
  choose: 'Tick the terms to keep as keywords.',
  pick: 'Choose one.',
};

// Renders one pen entry (proposals for one ref) into `host`. Returns a
// function that applies the ticked proposals.
function renderFixEntry(entry, host, onDone) {
  host.innerHTML = '';
  // v1.8.50: answers to one question stand together and only one can be picked
  const raw = entry.proposals || [], props = [], count = g => raw.filter(x => x.group === g && x.kind === 'set').length;
  raw.forEach(p => { if (props.includes(p)) return; props.push(p); if (p.group) raw.forEach(q => { if (q.group === p.group && !props.includes(q)) props.push(q); }); });
  const ASK = { argconn: 'Where does this text belong?', year_mismatch: 'The cite key and the year disagree. Which is right?', absmodel: 'How much of the Abstract is model text?' }, asked = new Set();
  const clash = (p, q) => p !== q && ((p.group && p.group === q.group) || (p.field === q.field && !(p.append && q.append)));
  const writable = props.filter(p => ['set', 'choose', 'pick'].includes(p.kind));
  if (!props.length) {
    host.appendChild(_el('div', 'color:var(--muted);padding:6px 0', 'Nothing to fix here that Fix knows how to propose.'));
    return null;
  }
  const state = {};
  props.forEach(p => {
    const either = p.kind === 'set' && p.group && count(p.group) > 1;
    if (either && !asked.has(p.group)) { asked.add(p.group); const h = _el('div', 'margin-top:8px;font-size:12px;font-weight:bold', ASK[p.group] || 'These are alternatives.'); h.appendChild(_el('span', 'font-weight:normal;color:var(--muted)', '  Pick one. Click it again to leave things as they are.')); host.appendChild(h); }
    const row = _el('div', 'padding:7px 0;border-bottom:1px solid var(--border)' + (either ? ';padding-left:12px' : ''));
    const top = _el('div', 'display:flex;gap:8px;align-items:flex-start');
    const label = _el('div', 'flex:1');
    const fieldName = ({ _library: 'library', key_year_ok: 'keep both as they are', url_doi: 'DOI / URL', user_notes: 'Your Notes', imported_notes: 'Imported notes', cite_key: 'cite key' })[p.field] || p.field;
    label.appendChild(_el('span', 'font-family:monospace;font-size:10px;color:var(--muted);margin-right:6px', fieldName));
    const src = _el('span', 'font-size:9px;border:1px solid var(--border);border-radius:3px;padding:0 4px;color:var(--muted)', p.source || '');
    if (p.kind === 'set') {
      const cb = document.createElement('input'); cb.type = either ? 'radio' : 'checkbox'; cb.style.cursor = 'pointer';
      cb.checked = !!p.ticked && !props.some(q => state[q.id] && state[q.id].cb && state[q.id].cb.checked && clash(p, q));
      let on = cb.checked;
      cb.onclick = () => {
        cb.checked = on = !on;
        if (on) props.forEach(q => { const o = state[q.id]; if (o && o.cb && clash(p, q)) o.off(); });
      };
      state[p.id] = { cb, off: () => { cb.checked = on = false; } };
      top.appendChild(cb);
      const diff = _el('div', 'margin-top:2px');
      if (p.append) {   // v1.8.36: a move adds to the field; nothing there is removed
        const fromF = Object.keys(p.clear || {})[0] || '';
        const stays = (p.clear && p.clear.abstract && !p.clear.abstract.startsWith('<!--')) ? p.clear.abstract : '';   // v1.8.37
        const fromName = stays ? '' : ({ abstract: 'Abstract', argument_connection: 'Argument Connection', user_notes: 'Your Notes', annotation: 'Annotation' })[fromF] || fromF;
        diff.appendChild(_el('div', 'color:var(--muted);font-size:10px', 'Adds to ' + ({ user_notes: 'Your Notes', imported_notes: 'Imported notes' }[p.field] || p.field)
          + (fromName ? ', and empties ' + fromName : '') + ':'));
        diff.appendChild(_el('div', 'color:var(--verified, #2e8b57);word-break:break-word;white-space:pre-wrap', (p.proposed || '').slice(0, 600)));
        if (stays) {
          diff.appendChild(_el('div', 'color:var(--muted);font-size:10px;margin-top:4px', 'Stays in Abstract:'));
          diff.appendChild(_el('div', 'word-break:break-word;white-space:pre-wrap', stays.slice(0, 600)));
        }
      } else {
      diff.appendChild(_el('div', 'color:#c94242;text-decoration:line-through;word-break:break-word', p.current ? p.current.slice(0, 400) : '(empty)'));
      diff.appendChild(_el('div', 'color:var(--verified, #2e8b57);word-break:break-word', p.proposed ? p.proposed.slice(0, 400) : '(cleared)'));
      }
      label.appendChild(src); label.appendChild(diff);
    } else if (p.kind === 'choose') {
      const chips = _el('div', 'display:flex;flex-wrap:wrap;gap:4px;margin-top:4px');
      state[p.id] = { chips: [] };
      (p.candidates || []).forEach(c => {
        const lab = _el('label', 'border:1px solid var(--border);border-radius:10px;padding:1px 7px;cursor:pointer;font-size:11px' + (c.in_library ? ';border-color:var(--verified, #2e8b57)' : '')
          + (c.broad ? ';border-style:dashed;color:var(--muted)' : ''));
        const cb = document.createElement('input'); cb.type = 'checkbox'; cb.checked = !!c.ticked; cb.style.marginRight = '4px';
        lab.appendChild(cb); lab.appendChild(document.createTextNode(c.value + (c.broad ? ' (broad)' : '')));
        if (c.in_library) lab.title = 'Already a keyword in your library';
        if (c.broad) lab.title = (lab.title ? lab.title + '\n' : '') + 'Unticked: ' + c.broad + '. Tick it if you want it anyway.';   // v1.8.36
        state[p.id].chips.push({ cb, value: c.value });
        chips.appendChild(lab);
      });
      label.appendChild(src); label.appendChild(chips);
    } else if (p.kind === 'pick') {
      const sel = document.createElement('select'); sel.style.cssText = 'font-size:11px;margin-left:6px';
      sel.appendChild(_el('option', '', '— leave as is —')).value = '';
      (p.candidates || []).forEach(v => { const o = _el('option', '', v); o.value = v; sel.appendChild(o); });
      state[p.id] = { sel };
      label.appendChild(src); label.appendChild(sel);
    } else if (p.kind === 'action') {
      label.appendChild(_el('span', 'color:var(--text)', p.note || ''));
      const btns = _el('div', 'margin-top:4px;display:flex;gap:6px;flex-wrap:wrap');
      if (p.proposed === 'find_doi') {
        const b = _el('button', 'font-size:10px', 'Find DOI'); b.className = 'btn-secondary';
        b.onclick = () => { const r = (allRefs || []).find(x => x._filename === entry.ref); if (r) { document.getElementById('fix-overlay')?.remove(); document.getElementById('pen-overlay')?.remove(); openEditModal(r); setTimeout(() => findDoi(entry.ref), 200); } };
        const n = _el('button', 'font-size:10px', 'None exists for this work'); n.className = 'btn-secondary';
        n.onclick = async () => { n.disabled = true; await fetch('/api/references/' + encodeURIComponent(entry.ref), { method: 'PUT', headers: {'Content-Type':'application/json'}, body: JSON.stringify({ doi_none: 'true', _source: 'researcher' }) }); n.textContent = '✓ marked'; };
        btns.appendChild(b); if (!(((allRefs || []).find(x => x._filename === entry.ref) || {}).core_id || {}).kind) btns.appendChild(n);   // v1.8.50: it has an identifier already
      } else if (p.proposed === 'doi_check') {   // v1.8.44
        const b = _el('button', 'font-size:10px', 'Look at both'); b.className = 'btn-secondary';
        b.onclick = () => { document.getElementById('fix-overlay')?.remove(); document.getElementById('pen-overlay')?.remove(); openDoiCheck(entry.ref); };
        btns.appendChild(b);
      } else if (p.proposed === 'apa_none') {   // v1.8.59
        const b = _el('button', 'font-size:10px', 'There is none'); b.className = 'btn-secondary'; b.title = 'This work doesn\u2019t have it. Not asked again';
        b.onclick = () => apaNone(entry.ref, p.apa_field, b).then(ok => { if (ok) row.remove(); }); btns.appendChild(b);
      } else if (p.proposed === 'merge') {
        const b = _el('button', 'font-size:10px', 'Compare and merge'); b.className = 'btn-secondary';
        b.onclick = () => { document.getElementById('fix-overlay')?.remove(); document.getElementById('pen-overlay')?.remove(); openMerge(entry.ref, (p.candidates || [])[0]); };
        btns.appendChild(b);
      } else if (p.proposed === 'suggest_keywords') {
        const b = _el('button', 'font-size:10px', 'Suggest keywords (local model)'); b.className = 'btn-secondary';
        const m = _el('span', 'font-size:10px;color:var(--muted)');
        b.onclick = async () => {
          b.disabled = true; b.textContent = 'Asking the local model…';
          let e2;
          try { e2 = await (await fetch('/api/fix/' + encodeURIComponent(entry.ref) + '/suggest-keywords', { method: 'POST' })).json(); }
          catch (e) { e2 = { error: e.message }; }
          if (e2.error) { m.style.color = '#c94242'; m.textContent = e2.error; b.disabled = false; b.textContent = 'Suggest keywords (local model)'; return; }
          const again = renderFixEntry(e2, host, onDone);
          const foot = document.querySelector('#fix-overlay .fix-foot');
          if (again && foot) { foot.innerHTML = ''; const ap = _el('button', 'font-size:11px', 'Apply ticked'); ap.className = 'btn-primary'; ap.onclick = () => again(ap); foot.appendChild(ap); }
        };
        btns.appendChild(b); btns.appendChild(m);
      } else if (p.proposed === 'find_url') {
        const r0 = (allRefs || []).find(x => x._filename === entry.ref) || entry;
        const q = [String(r0.title || ''), String(r0.authors || '').split(';')[0].replace(/[{}]/g, ''), r0.year || ''].join(' ');
        const s = _el('button', 'font-size:10px', '🔎 Search the web'); s.className = 'btn-secondary';
        s.title = 'Opens a DuckDuckGo search for this title in a new tab';
        s.onclick = () => window.open('https://duckduckgo.com/?q=' + encodeURIComponent(q), '_blank', 'noopener');
        const inp = _el('input', 'flex:1;min-width:220px;font-size:11px'); inp.type = 'url'; inp.placeholder = 'paste the page address (https://…)';
        const sv = _el('button', 'font-size:10px', 'Save URL'); sv.className = 'btn-primary';
        const msg = _el('span', 'font-size:10px;color:var(--muted)');
        sv.onclick = async () => {
          const u = inp.value.trim();
          if (!/^https?:\/\/\S+\.\S+/.test(u)) { msg.style.color = '#c94242'; msg.textContent = 'Needs a full address starting with https://'; return; }
          sv.disabled = true; sv.textContent = 'Saving…';
          const r = await (await fetch('/api/references/' + encodeURIComponent(entry.ref), { method: 'PUT', headers: {'Content-Type':'application/json'}, body: JSON.stringify({ url_doi: u, _source: 'researcher' }) })).json();
          if (r.error) { msg.style.color = '#c94242'; msg.textContent = r.error; sv.disabled = false; sv.textContent = 'Save URL'; return; }
          const e2 = await (await fetch('/api/fix/' + encodeURIComponent(entry.ref), { method: 'POST' })).json(); renderFixEntry(e2, host, onDone);
        };
        btns.appendChild(s); btns.appendChild(inp); btns.appendChild(sv); btns.appendChild(msg);
      } else if (p.proposed === 'find_isbn') {
        const b = _el('button', 'font-size:10px', 'Find ISBN'); b.className = 'btn-secondary';
        const res = _el('div', 'margin-top:6px');
        b.onclick = () => findIsbn(entry.ref, res, async () => { const e2 = await (await fetch('/api/fix/' + encodeURIComponent(entry.ref), { method: 'POST' })).json(); renderFixEntry(e2, host, onDone); });
        btns.appendChild(b); label.appendChild(btns); label.appendChild(res);
      }
      if (!label.contains(btns)) label.appendChild(btns);
    } else {
      label.appendChild(_el('span', 'color:var(--muted)', 'ℹ ' + (p.note || '')));
    }
    if (p.note && p.kind !== 'action' && p.kind !== 'info') label.appendChild(_el('div', 'font-size:10px;color:var(--muted);margin-top:2px', p.note));
    top.appendChild(label);
    if (['set', 'choose', 'pick'].includes(p.kind)) {
      const rj = _el('button', 'font-size:10px', 'Reject'); rj.className = 'btn-secondary';
      rj.title = 'Drop this change; Fix will not offer it again';
      rj.onclick = async () => {
        await fetch('/api/pen/reject', { method: 'POST', headers: {'Content-Type':'application/json'}, body: JSON.stringify({ ref: entry.ref, ids: [p.id] }) });
        row.remove(); refreshPenCount();
      };
      top.appendChild(rj);
    }
    row.appendChild(top);
    host.appendChild(row);
  });
  if (!writable.length) return null;
  const apply = async (btn) => {
    const accept = [];
    writable.forEach(p => {
      const s = state[p.id]; if (!s || !document.body.contains(s.cb || (s.chips && s.chips[0] && s.chips[0].cb) || s.sel)) return;
      if (p.kind === 'set' && s.cb.checked) accept.push({ id: p.id });
      if (p.kind === 'choose') { const v = s.chips.filter(c => c.cb.checked).map(c => c.value); if (v.length) accept.push({ id: p.id, values: v }); }
      if (p.kind === 'pick' && s.sel.value) accept.push({ id: p.id, values: [s.sel.value] });
    });
    if (!accept.length) { if (btn) btn.textContent = 'Nothing ticked'; return false; }
    if (btn) { btn.disabled = true; btn.textContent = 'Saving…'; }
    // v1.8.24 patch: every failure is shown (a non-JSON error page used to
    // leave the button on "Saving…" with no message).
    let r;
    try {
      const resp = await fetch('/api/pen/apply', { method: 'POST', headers: {'Content-Type':'application/json'}, body: JSON.stringify({ ref: entry.ref, accept }) });
      const txt = await resp.text();
      try { r = JSON.parse(txt); } catch (e) { r = { error: 'server error ' + resp.status + ': ' + txt.replace(/<[^>]+>/g, ' ').slice(0, 200) }; }
    } catch (e) { r = { error: 'could not reach the server: ' + e.message }; }
    if (r.error) { alert('Not saved: ' + r.error); if (btn) { btn.disabled = false; btn.textContent = 'Apply ticked'; } return false; }
    if (r.unchanged && r.unchanged.length) {
      alert('Saved, but these did not change as proposed:\n\n' + r.unchanged.map(u => u.field + '\n  wanted: ' + u.wanted + '\n  stored: ' + u.stored).join('\n\n') + '\n\nPlease send this to Claude.');
    }
    if (onDone) await onDone(r);
    return true;
  };
  return apply;
}

async function openFix(filename) {
  const ref = (allRefs || []).find(r => r._filename === filename) || { title: filename };
  const box = _overlay('fix-overlay', '🔧 Fix — ' + _refLabel(ref));
  box.appendChild(_el('div', 'color:var(--muted);font-size:11px;margin-bottom:8px',
    'Proposed changes for this reference. Nothing is saved until you click Apply ticked. Changes from a source (CrossRef, OpenAlex, Open Library) and simple cleanups come ticked; guesses come unticked. Every applied change goes into the edit history with its source.'));
  const host = _el('div', '', 'Checking sources…');
  box.appendChild(host);
  let entry;
  try { entry = await (await fetch('/api/fix/' + encodeURIComponent(filename), { method: 'POST' })).json(); }
  catch (e) { host.textContent = 'Error: ' + e.message; return; }
  if (entry.error) { host.textContent = entry.error; return; }
  const foot = _el('div', 'margin-top:10px;display:flex;gap:8px;justify-content:flex-end');
  foot.className = 'fix-foot';
  const done = async () => { document.getElementById('fix-overlay')?.remove(); await loadReferences(); refreshPenCount(); };
  const apply = renderFixEntry(entry, host, done);
  if (apply) {
    const b = _el('button', 'font-size:11px', 'Apply ticked'); b.className = 'btn-primary';
    b.onclick = () => apply(b);
    foot.appendChild(b);
  }
  box.appendChild(foot);
}

// Holding pen: every ref with proposals waiting, from batch Fix or a closed panel.
// v1.8.57: a few questions, not hundreds of rows. Yes, No, or See each.
const _PEN_ASKS = [
  ['details', 'Missing citation details', 'From CrossRef or Open Library, into empty fields. These print.'],
  ['abstract', 'Abstracts', 'The publisher\u2019s, from CrossRef, OpenAlex or Semantic Scholar, into empty ones. Your prompts use them.'],
  ['keywords', 'Keywords', 'From OpenAlex or Open Library, into empty ones. The broad ones are left out.'],
  ['moved', 'Old import notes, stored out of sight', 'They came in with a BibTeX file. Yes puts them under Imported notes, where you can read them.'],
  ['tidy', 'Small cleanups of the stored text', 'They print right either way.'],
];
function _penKind(p) {
  if (!['set', 'choose', 'pick'].includes(p.kind)) return '';   // "nothing found" isn't a question
  const ok = p.kind === 'set' ? p.ticked : p.kind === 'choose' ? (p.candidates || []).some(c => c.ticked) : false;
  if (!ok) return 'eye';
  const rule = /^rule/.test(p.source || '');
  return p.append ? 'moved' : p.field === 'abstract' ? 'abstract' : p.field === 'keywords' ? 'keywords' : rule ? 'tidy' : p.current ? 'eye' : 'details';
}
async function openPen() {
  const box = _overlay('pen-overlay', '🔧 Review'), host = _el('div', '', 'Loading…'); box.appendChild(host);
  const d = await (await fetch('/api/pen')).json(), by = {};
  (d.items || []).forEach(e => e.proposals.forEach(p => {
    const mates = p.group ? e.proposals.filter(q => q.group === p.group && q.kind === 'set') : [], k = mates.length > 1 ? 'eye' : _penKind(p); if (!k) return;   // alternatives: yours to pick
    const g = by[k] = by[k] || new Map(); if (!g.has(e.ref)) g.set(e.ref, { ...e, proposals: [] }); g.get(e.ref).proposals.push(p);
  }));
  host.innerHTML = '';
  const draw = (k, title, why) => {
    const entries = by[k] ? [...by[k].values()] : []; if (!entries.length) return;
    const card = _el('div', 'border:1px solid var(--border);border-radius:4px;padding:10px 12px;margin-bottom:10px'), list = _el('div', 'margin-top:8px;max-height:420px;overflow:auto;display:none'), applies = [];
    const head = _el('div', 'font-size:14px;font-weight:bold', title + ': ' + entries.length), foot = _el('div', 'display:flex;gap:8px;align-items:center;margin-top:8px'), msg = _el('span', 'font-size:11px;color:var(--muted)');
    card.appendChild(head); card.appendChild(_el('div', 'font-size:12px;color:var(--muted);margin-top:2px', why)); card.appendChild(foot); card.appendChild(list); host.appendChild(card);
    entries.forEach(e => {
      const one = _el('div', 'border-top:1px solid var(--border);padding:8px 0'), inner = _el('div'); one.appendChild(_el('div', 'font-weight:bold;font-size:12px', _refLabel(e))); one.appendChild(inner); list.appendChild(one);
      const ap = renderFixEntry(e, inner, async () => { one.remove(); refreshPenCount(); });
      if (ap) { applies.push(ap); if (k === 'eye') { const b = _el('button', 'font-size:10px;margin-top:6px', 'Apply ticked'); b.className = 'btn-primary'; b.onclick = () => ap(b); one.appendChild(b); } }
    });
    const btn = (t, cls, f) => { const b = _el('button', 'font-size:11px', t); b.className = cls; b.onclick = f; foot.appendChild(b); return b; };
    const see = () => { const shut = list.style.display === 'none'; list.style.display = shut ? '' : 'none'; };
    const busy = on => foot.querySelectorAll('button').forEach(b => { b.disabled = on; });
    const over = async t => { await loadReferences(); await refreshPenCount(); card.innerHTML = ''; card.appendChild(_el('div', 'font-size:12px;color:var(--verified)', '\u2713 ' + title + ': ' + t)); };
    if (k !== 'eye') {
      btn('Yes', 'btn-primary', async () => { busy(true); let n = 0, bad = 0; for (const a of applies) { msg.textContent = 'Saving ' + (n + 1) + ' of ' + applies.length + '\u2026'; (await a(null)) === false ? bad++ : 0; n++; } await over((n - bad) + ' saved' + (bad ? ', ' + bad + ' left as they were' : '')); });
      btn('No', 'btn-secondary', async () => { busy(true); msg.textContent = 'Saving\u2026'; for (const e of entries) await fetch('/api/pen/reject', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ ref: e.ref, ids: e.proposals.map(p => p.id) }) }); await over('left as they were, and not offered again'); });
    }
    btn('See each', 'btn-secondary', see); foot.appendChild(msg);
  };
  _PEN_ASKS.forEach(a => draw(...a)); draw('eye', 'Need your eye', 'Guesses, and places where only you know the answer. Nothing is ticked for you.');
  if (!host.children.length) host.appendChild(_el('div', 'color:var(--muted)', 'Nothing waiting for review.'));
  else host.insertBefore(_el('div', 'font-size:11px;color:var(--muted);margin-bottom:10px', 'Yes saves that kind for every reference listed. No leaves them and doesn\u2019t ask again. What was there stays in the edit history.'), host.firstChild);
}

async function refreshPenCount() {
  const b = document.getElementById('pen-btn'); if (!b) return;
  try {
    const d = await (await fetch('/api/pen')).json();
    b.style.display = d.count ? '' : 'none';
    b.textContent = 'Review (' + d.count + ')';
  } catch (e) {}
}

// Batch: run Fix over the references currently shown (after filters).
function _refNeedsFix(r) {
  let iss = r.audit_issues; try { if (typeof iss === 'string') iss = JSON.parse(iss); } catch (e) { iss = []; }
  return (Array.isArray(iss) && iss.length > 0) || !String(r.keywords || '').trim()
    || (Array.isArray(r.apa) && r.apa.some(i => i.cls !== 'case'))   // v1.8.56: a missing publisher, a title cut off
    || !!String(r.argument_connection || '').trim() || !!r._hidden_note || !!r._hidden_annote   // v1.8.36
    || /^[ \t]*(claude|chatgpt|gpt(-?\d[\w.]*)?|gemini)\b[ \t]*:/im.test(String(r.abstract || ''));   // v1.8.37
}
// v1.8.58: one row. Pick a kind on it, and the button beside it acts on what is shown.
const _ACTS = { missing: ['missing', 'Look up'], noise: ['fix', 'Fix'], warning: ['fix', 'Fix'], critical: ['fix', 'Fix'] };
const _act = () => _ACTS[activeAuditFilter] || (activeAuditFilter === 'all' && activeReadingFilter === 'no-keywords' ? ['keywords', 'Find keywords'] : null);
function updateFixShownBtn() {
  const b = document.getElementById('audit-act'), a = _act(); if (!b) return;
  b.style.display = a && (window._shownRefs || []).length ? '' : 'none'; if (a) b.textContent = '🔧 ' + a[1];
  b.title = 'Asks CrossRef, OpenAlex and Open Library. What they find goes to Review; nothing is saved until you say Yes';
}
async function fixShown() {
  if (!_act()) return;
  const files = (window._shownRefs || []).map(r => r._filename).slice(0, 500);
  if (!files.length) return;
  if (!confirm('Look up fixes for ' + files.length + ' references? This asks CrossRef, OpenAlex and Open Library and puts proposals in Review. Nothing in your library changes until you apply.')) return;
  const b = document.getElementById('audit-act');
  const r = await (await fetch('/api/fix/batch', { method: 'POST', headers: {'Content-Type':'application/json'}, body: JSON.stringify({ files }) })).json();
  if (r.error && !r.running) { alert(r.error); return; }
  b.disabled = true;
  const poll = setInterval(async () => {
    const s = await (await fetch('/api/fix/batch')).json();
    b.textContent = '🔧 Checking ' + s.done + ' / ' + s.total + '…';
    if (!s.running) { clearInterval(poll); b.disabled = false; updateFixShownBtn(); await refreshPenCount(); openPen(); }
  }, 1500);
}

// Find ISBN: work first, then the edition actually read.
// v1.8.33: both forms of one ISBN ("9780415908078 · ISBN-10 0415908078")
function _isbnBoth(raw) {
  const d = String(raw || '').replace(/[^0-9Xx]/g, '').toUpperCase();
  if (d.length === 10) {
    const core = '978' + d.slice(0, 9);
    let s = 0; for (let i = 0; i < 12; i++) s += +core[i] * (i % 2 ? 3 : 1);
    return core + ((10 - s % 10) % 10) + ' · ISBN-10 ' + d;
  }
  if (d.length === 13 && d.startsWith('978')) {
    const core = d.slice(3, 12);
    let s = 0; for (let i = 0; i < 9; i++) s += (10 - i) * +core[i];
    const r = (11 - s % 11) % 11;
    return d + ' · ISBN-10 ' + core + (r === 10 ? 'X' : r);
  }
  return d || String(raw || '');
}
// v1.8.36: Connections = where this source lives in the work. Projects are
// the Connections lines you set; Writing and Notes are read live (citations in
// imported Writing text, @keys in your notes), so they never go stale.
// seeds: connections-field
// ── v1.8.38: Copied from source ──────────────────────────────────────────────
// The source's own words, with a page. Not his notes, not a
// model's text. Everything here is drawn with textContent.
function _renderCopiedPassages(ref, card, max) {
  const ps = ref.source_passages || [];
  if (!ps.length) return;
  const label = document.createElement('div');
  label.style.cssText = 'font-size:10px;font-family:monospace;text-transform:uppercase;letter-spacing:.08em;color:var(--muted);margin:8px 0 4px';
  label.textContent = 'Copied from source (' + ps.length + ')';
  card.appendChild(label);
  const cut = t => (max && t.length > max) ? t.slice(0, max) + '\u2026' : t;
  (max ? ps.slice(0, 3) : ps).forEach(p => {
    const el = document.createElement('div');
    el.className = 'ref-annotation-preview';
    el.style.cssText = 'white-space:pre-wrap;margin-bottom:6px;border-left:2px solid var(--border);padding-left:8px';
    el.textContent = (p.where || 'no page') + ': ' + cut(p.text)
      + (!max && p.before ? '\n\nJust before: ' + p.before : '') + (!max && p.after ? '\n\nJust after: ' + p.after : '')
      + ((p.keys || []).length ? '\nCites: ' + p.keys.map(k => '@' + k).join(', ') : '');
    card.appendChild(el);
  });
  if (max && ps.length > 3) { const m = document.createElement('div'); m.style.cssText = 'font-size:10px;color:var(--muted)'; m.textContent = '+ ' + (ps.length - 3) + ' more in View'; card.appendChild(m); }
}

function loadPassageEditor(ps) {
  const host = document.getElementById('edit-passages');
  if (!host) return;
  host.innerHTML = '';
  ps.forEach(p => addPassage(p));
}

function addPassage(p) {
  const host = document.getElementById('edit-passages');
  if (!host) return;
  const fresh = !p; p = p || {};
  const box = document.createElement('div');
  box.className = 'passage-box';
  box.style.cssText = 'border:1px solid var(--border);border-radius:4px;padding:8px;margin-bottom:8px';
  box._keys = [...(p.keys || [])];
  const top = document.createElement('div'); top.style.cssText = 'display:flex;gap:8px;align-items:center;margin-bottom:4px';
  const where = document.createElement('input'); where.type = 'text'; where.className = 'passage-where'; where.value = p.where || '';
  where.placeholder = 'p. 112 (or chapter, or 1:04:30)'; where.maxLength = 60; where.style.cssText = 'flex:1;min-width:0';
  const rm = document.createElement('button'); rm.type = 'button'; rm.className = 'btn-secondary'; rm.style.fontSize = '10px'; rm.textContent = 'Remove';
  rm.onclick = () => { if (!box.querySelector('.passage-text').value.trim() || confirm('Remove this passage? It goes when you save.')) box.remove(); };
  top.appendChild(where); top.appendChild(rm); box.appendChild(top);
  const area = (cls, rows, ph, val) => {
    const t = document.createElement('textarea'); t.className = cls; t.rows = rows; t.placeholder = ph; t.value = val || '';
    t.style.cssText = 'width:100%;margin-bottom:4px'; return t;
  };
  const text = area('passage-text', 4, 'Paste the passage, word for word', p.text);
  box.appendChild(text);
  const det = document.createElement('details'); det.open = !!(p.before || p.after);
  const sm = document.createElement('summary'); sm.style.cssText = 'font-size:10px;color:var(--muted);cursor:pointer';
  sm.textContent = 'What comes just before and after (for books; an attached PDF is read for you)';
  det.appendChild(sm);
  det.appendChild(area('passage-before', 2, 'Just before it', p.before));
  det.appendChild(area('passage-after', 2, 'Just after it', p.after));
  box.appendChild(det);
  const cites = document.createElement('div'); cites.style.cssText = 'font-size:10px;font-family:monospace;color:var(--muted)';
  box.appendChild(cites);
  const draw = (offers) => {
    cites.innerHTML = '';
    if (box._keys.length) {
      cites.appendChild(document.createTextNode('Cites: '));
      box._keys.forEach(k => {
        const b = document.createElement('button'); b.type = 'button'; b.className = 'ref-action'; b.style.cssText = 'font-size:10px;margin-right:4px';
        b.textContent = '@' + k + ' \u00d7'; b.title = 'Remove'; b.onclick = () => { box._keys = box._keys.filter(x => x !== k); draw(offers); };
        cites.appendChild(b);
      });
    }
    const left = (offers || []).filter(o => !box._keys.includes(o.key));
    if (left.length) {
      cites.appendChild(document.createTextNode((box._keys.length ? ' \u00b7 ' : '') + 'In your library, and cited here? '));
      left.forEach(o => {
        const b = document.createElement('button'); b.type = 'button'; b.className = 'ref-action'; b.style.cssText = 'font-size:10px;margin-right:4px';
        b.textContent = '+ ' + o.label; b.title = 'Add @' + o.key; b.onclick = () => { box._keys.push(o.key); draw(offers); };
        cites.appendChild(b);
      });
    }
  };
  draw([]);
  const look = async () => {
    if (!/(1[5-9]|20)\d\d/.test(text.value)) { draw([]); return; }
    try {
      const d = await (await fetch('/api/passages/cites', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ text: text.value }) })).json();
      const own = (allRefs || []).find(r => r._filename === editingFilename) || {};
      draw((d.cites || []).filter(o => o.key !== own.export_key));
    } catch (e) {}
  };
  text.addEventListener('change', look);
  host.appendChild(box);
  if (fresh) where.focus(); else look();
}

function readPassageEditor() {
  return [...document.querySelectorAll('#edit-passages .passage-box')].map(b => ({
    where: b.querySelector('.passage-where').value.trim(), text: b.querySelector('.passage-text').value.trim(),
    before: b.querySelector('.passage-before').value.trim(), after: b.querySelector('.passage-after').value.trim(), keys: b._keys }))
    .filter(p => p.text);
}

function _renderRefConnections(ref, card) {
  const projects = (ref.conn_list || []).map(c => c.split('|')[0].trim()).filter(Boolean);
  const writing = ref.cited_in || [];
  const to = ref.notes_link_to || [], from = ref.notes_linked_from || [], ment = ref.notes_mentions || [];
  if (!writing.length && !to.length && !from.length && !ment.length) return;   // projects alone already show as chips
  const box = document.createElement('div');
  box.style.cssText = 'font-size:11px;font-family:monospace;color:var(--muted);margin-top:8px;line-height:1.7';
  const head = document.createElement('div');
  head.style.cssText = 'font-size:10px;text-transform:uppercase;letter-spacing:.08em;margin-bottom:2px';
  head.textContent = 'Connections';
  head.title = 'Projects: the Connections lines you set (Edit). Writing: pieces whose imported text cites this key. Notes: @keys in your own notes. Writing and Notes are read live; delete the key and the link goes.';
  box.appendChild(head);
  const line = (label, items, mk) => {
    if (!items.length) return;
    const d = document.createElement('div');
    d.appendChild(document.createTextNode(label + ': '));
    items.forEach((it, i) => { if (i) d.appendChild(document.createTextNode(' \u00b7 ')); d.appendChild(mk(it)); });
    box.appendChild(d);
  };
  const refLink = (it) => {
    const a = document.createElement('a'); a.href = '#'; a.textContent = it.label;
    a.onclick = (e) => { e.preventDefault(); auditOpenRef(it.file, it.label); };
    return a;
  };
  const txt = (t) => document.createTextNode(t);
  line('Projects', projects, txt);
  line('Writing (cited in)', writing, txt);
  line('Your notes link to', to, refLink);
  line('Linked from notes on', from, refLink);
  line('Mentioned in notes', ment.map(m => m.title), txt);
  card.appendChild(box);
}

// v1.8.36: insert a cite key into Your Notes at the cursor (same search as Cited via)
function notesInsertKey(textareaId) {
  const ta = document.getElementById(textareaId);
  if (!ta) return;
  const host = document.getElementById(textareaId + '-keypick');
  if (!host) return;
  if (host.style.display !== 'none' && host.innerHTML) { host.style.display = 'none'; host.innerHTML = ''; return; }
  host.style.display = 'block'; host.innerHTML = '';
  const inp = document.createElement('input');
  inp.id = textareaId + '-keypick-input'; inp.type = 'text';
  inp.placeholder = 'Search author, year or title\u2026 then Enter';
  inp.style.cssText = 'width:100%;font-family:monospace;font-size:11px;padding:4px 6px;background:var(--bg);color:var(--text);border:1px solid var(--border);border-radius:4px';
  host.appendChild(inp);
  const go = document.createElement('button');
  go.className = 'btn-secondary'; go.style.cssText = 'font-size:10px;margin-top:4px'; go.textContent = 'Insert';
  host.appendChild(go);
  const insert = () => {
    const k = inp.value.trim().replace(/^@/, '');
    if (!k || /\s/.test(k)) return;
    const pos = ta.selectionStart != null ? ta.selectionStart : ta.value.length;
    const before = ta.value.slice(0, pos), after = ta.value.slice(pos);
    const ins = (before && !/[\s(\[]$/.test(before) ? ' ' : '') + '@' + k;
    ta.value = before + ins + after;
    ta.focus(); ta.selectionStart = ta.selectionEnd = pos + ins.length;
    host.style.display = 'none'; host.innerHTML = '';
  };
  go.onclick = insert;
  inp.addEventListener('keydown', (e) => { if (e.key === 'Enter') { e.preventDefault(); insert(); } });
  try { attachRefPicker(inp.id); } catch (e) {}
  inp.focus();
}

// v1.8.53: every number enriches the way a DOI does (Raj). Blanks are filled;
// if the record and yours disagree, both are shown with yes / no / cancel.
// seeds: one-enrich
const _ID_UI = { isbn: ['edit-isbn', 'edit-isbn-enrich-btn', 'edit-isbn-status', 'Add the ISBN of the edition you read first, or use Find ISBN.', 'Open Library'],
  oclc: ['edit-oclc', 'edit-oclc-enrich-btn', 'edit-oclc-status', 'Type the OCLC number first.', 'Open Library'],
  eric: ['edit-eric', 'edit-eric-fill-btn', 'edit-eric-status', 'Type an ERIC number first, or use Find in ERIC.', 'ERIC'],
  link: ['edit-doi', 'edit-doi-refetch-btn', 'edit-doi-refetch-status', '', 'the record'] };
const _idStatus = kind => (_ID_UI[kind] || _ID_UI.link)[2];
// An OCLC number typed in the ISBN or DOI box goes to its own.
function _oclcMove(from) {
  const el = document.getElementById(from), v = (el?.value || '').trim(), to = document.getElementById('edit-oclc');
  if (!to || !/^(?:\(?OCoLC\)?|ocm|ocn|on|oclc)[\s:#]*\d{4,12}$|^\d{6,9}$/i.test(v)) return false;
  _toOclc(el); return true;
}
// v1.8.58: said out loud, where it was typed
function _toOclc(el) {
  const to = document.getElementById('edit-oclc'); to.value = el.value.replace(/\D/g, '').replace(/^0+/, ''); el.value = ''; updateTypeFields('edit');
  const st = document.getElementById(el.id === 'edit-isbn' ? 'edit-isbn-status' : 'edit-doi-refetch-status');
  st.style.color = 'var(--verified)'; st.textContent = '\u2713 ' + to.value + ' is an OCLC number. It is in the OCLC box' + (el.id === 'edit-isbn' ? ' just below.' : '.');
}
const _isbnOk = v => { const d = v.replace(/[^0-9Xx]/g, '').toUpperCase(); return d.length === 13 ? [...d].reduce((t, c, i) => t + c * (i % 2 ? 3 : 1), 0) % 10 === 0 : d.length === 10 && [...d].reduce((t, c, i) => t + (c === 'X' ? 10 : +c) * (10 - i), 0) % 11 === 0; };
function numberTyped(id) {
  const el = document.getElementById(id), v = el.value.trim(), st = document.getElementById('edit-isbn-status'); if (!v || _oclcMove(id) || id !== 'edit-isbn') return;
  if (_isbnOk(v)) { st.textContent = ''; return; }
  st.style.color = '#c9a832'; st.textContent = '\u26a0 Not a valid ISBN: a digit is off. ';   // newer OCLC numbers have ten digits too
  if (/^\d{10}$/.test(v)) { const a = _el('a', 'color:var(--accent);cursor:pointer;text-decoration:underline', 'It\u2019s an OCLC number'); a.onclick = () => _toOclc(el); st.appendChild(a); }
}
['edit-isbn', 'edit-doi'].forEach(i => document.getElementById(i)?.addEventListener('change', () => numberTyped(i)));
async function enrichFrom(kind, filename) {
  if (!filename) return;
  if (kind === 'isbn' && _oclcMove('edit-isbn')) kind = 'oclc';
  const [inp, btn, , empty, from] = _ID_UI[kind], b = document.getElementById(btn), id = document.getElementById(inp).value.trim();
  const say = (t, ok) => { const e = document.getElementById(_idStatus(kind)); e.style.color = ok === true ? 'var(--verified)' : ok === false ? '#c9a832' : 'var(--muted)'; e.textContent = t; };
  if (!id) { say(empty, false); return; }
  if (_editTouched() && !window.confirm('This reloads the Edit form. Anything you typed there and haven\u2019t saved is lost. Go on?')) return;
  b.disabled = true; say('Asking ' + from + '\u2026');
  try {
    const r = await fetch('/api/references/' + encodeURIComponent(filename) + '/enrich', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ kind, id, action: 'fill' }) }), d = await r.json();
    if (d.status === 'mismatch') { say('\u26a0 Your reference and ' + d.src.from + '\u2019s record differ. Nothing was filled in.', false); openDoiCheck(filename, d); }
    else if (!r.ok) throw new Error(d.error || 'not saved');
    else if (d.status === 'doi') { document.getElementById('edit-doi').value = d.doi; b.disabled = false; return doiRefetch(filename); }
    else {
      await loadReferences(); const ref = (allRefs || []).find(x => x._filename === filename); if (ref && editingFilename === filename) openEditModal(ref);
      const n = f => ({ source_type: 'type', isbn: 'ISBN', publisher_place: 'place of publication', journal: ref && ref.source_type === 'chapter' ? 'book title' : 'journal' }[f] || f.replace('_', ' '));
      say('\u2713 ' + (kind === 'link' ? '' : d.label + ' saved. ') + (d.updated.length ? 'Filled: ' + d.updated.map(n).join(', ') + '.' + (from === 'Open Library' && d.updated.some(f => f === 'editors' || f === 'authors') ? ' Check the order of the names.' : '') : (d.notes || []).length ? 'Nothing new to fill in.' : 'Nothing was blank.') + (_enrichNotes(d) ? ' ' + _enrichNotes(d) : ''), true);
    }
  } catch (e) { say(e.message, false); }
  b.disabled = false;
}

async function findIsbn(filename, box, onPicked) {
  box.innerHTML = ''; box.style.display = '';
  const st = _el('div', 'font-size:10px;color:var(--muted)', 'Searching Open Library…'); box.appendChild(st);
  let d;
  try { d = await (await fetch('/api/references/' + encodeURIComponent(filename) + '/isbn/search', { method: 'POST', headers: {'Content-Type':'application/json'}, body: '{}' })).json(); }
  catch (e) { st.textContent = 'Error: ' + e.message; return; }
  if (d.error) { st.textContent = d.error; return; }
  const works = d.works || [];
  st.textContent = works.length ? 'Step 1 of 2: pick the work.' : 'No match on Open Library for "' + (d.query_used || {}).title + '".';
  works.forEach(w => {
    const row = _el('div', 'padding:5px 0;border-bottom:1px solid var(--border)');
    row.appendChild(_el('div', 'font-weight:bold', w.title));
    row.appendChild(_el('div', 'font-size:10px;color:var(--muted)', [w.authors, w.year, w.editions + ' editions'].filter(Boolean).join(' · ')));
    const b = _el('button', 'font-size:10px;margin-top:2px', 'Show editions'); b.className = 'btn-secondary';
    b.onclick = async () => {
      st.textContent = 'Loading editions…';
      const e = await (await fetch('/api/openlibrary/editions/' + encodeURIComponent(w.work))).json();
      box.innerHTML = '';
      if (e.error) { box.appendChild(_el('div', 'color:#c94242', e.error)); return; }
      box.appendChild(_el('div', 'font-size:10px;color:var(--muted);margin-bottom:4px', 'Step 2 of 2: pick the edition you read (its ISBN; page numbers follow the edition).'));
      (e.editions || []).forEach(ed => {
        const r2 = _el('div', 'padding:4px 0;border-bottom:1px solid var(--border);font-size:11px');
        r2.appendChild(_el('div', '', [ed.title, ed.publishers, ed.date].filter(Boolean).join(' · ')));
        r2.appendChild(_el('div', 'font-size:10px;color:var(--muted)', [ed.isbn ? 'ISBN ' + ed.isbn + (ed.isbn10 ? ' (10: ' + ed.isbn10 + ')' : '') : 'no ISBN', ed.languages, ed.format, ed.pages ? ed.pages + ' pp.' : '', ed.subjects ? ed.subjects + ' subjects' : ''].filter(Boolean).join(' · ')));
        if (ed.in_library && ed.in_library !== filename) r2.appendChild(_el('div', 'font-size:10px;color:#c9a832', '\u26a0 This edition is already on ' + ed.in_library + ' (possible duplicate).'));
        else if (ed.in_library === filename) r2.appendChild(_el('div', 'font-size:10px;color:var(--verified, #2e8b57)', '\u2713 This reference already has this edition.'));
        if (ed.isbn) {
          // v1.8.32: a blank publisher is filled from the edition you pick
          const _ref = (typeof allRefs !== 'undefined' ? allRefs : []).find(r => r._filename === filename) || {};
          const _pubField = (editingFilename === filename) ? document.getElementById('edit-publisher') : null;
          const _curPub = String((_pubField ? _pubField.value : _ref.publisher) || '').trim();
          const _edPub = String(ed.publishers || '').split(';')[0].trim();
          const _fillPub = !_curPub && !!_edPub;
          const _lab = _fillPub ? 'Use this ISBN + publisher' : 'Use this ISBN';
          const u = _el('button', 'font-size:10px;margin-top:2px', _lab); u.className = 'btn-primary';
          if (_fillPub) u.title = 'Also saves the publisher: ' + _edPub;
          u.onclick = async () => {
            u.disabled = true; u.textContent = 'Saving…';
            const body = { isbn: ed.isbn, _source: 'Open Library' };
            if (_fillPub) body.publisher = _edPub;
            const s = await (await fetch('/api/references/' + encodeURIComponent(filename), { method: 'PUT', headers: {'Content-Type':'application/json'}, body: JSON.stringify(body) })).json();
            if (s.error) { alert(s.error); u.disabled = false; u.textContent = _lab; return; }
            _refsDirty = true;
            const f = document.getElementById('edit-isbn'); if (f && editingFilename === filename) f.value = ed.isbn;
            if (_fillPub && _pubField) _pubField.value = _edPub;
            if (_fillPub && _ref) _ref.publisher = _edPub;
            box.innerHTML = ''; box.appendChild(_el('div', 'color:var(--verified, #2e8b57)', '✓ ISBN ' + ed.isbn + ' saved' + (_fillPub ? ', publisher ' + _edPub : '') + '.'));
            if (onPicked) await onPicked(ed.isbn);
          };
          r2.appendChild(u);
        }
        box.appendChild(r2);
      });
    };
    row.appendChild(b);
    box.appendChild(row);
  });
}

// Cited via: search by author, year, title or key (the old browser list only
// matched the start of the key, and Safari hid the author labels).
function attachRefPicker(inputId) {
  const input = document.getElementById(inputId);
  if (!input) return;
  input.removeAttribute('list');
  const wrap = input.parentElement; wrap.style.position = 'relative';
  let dd = document.getElementById(inputId + '-picker');
  let st = document.getElementById(inputId + '-resolved');
  if (!dd) {
    dd = _el('div', 'position:absolute;left:0;right:0;z-index:50;background:var(--bg);border:1px solid var(--border);border-radius:4px;max-height:240px;overflow-y:auto;display:none;font-size:11px');
    dd.id = inputId + '-picker';
    st = _el('div', 'font-size:10px;color:var(--muted);margin-top:2px');
    st.id = inputId + '-resolved';
    input.insertAdjacentElement('afterend', st);
    st.insertAdjacentElement('afterend', dd);
    input.placeholder = inputId === 'line-b' ? 'a second source, or an idea' : 'type an author, year, title or key';
    input.autocomplete = 'off';
    input.addEventListener('input', () => { show(); resolve(); });
    input.addEventListener('focus', show);
    input.addEventListener('blur', () => setTimeout(() => { dd.style.display = 'none'; }, 200));
  }
  function show() {
    const toks = input.value.toLowerCase().split(/\s+/).filter(Boolean);
    dd.innerHTML = '';
    if (!toks.length) { dd.style.display = 'none'; return; }
    const hits = (allRefs || []).filter(r => r._filename !== editingFilename).filter(r => {
      const hay = [r.authors, r.year, r.title, r.export_key, r.cite_key].join(' ').toLowerCase();
      return toks.every(t => hay.includes(t));
    }).slice(0, 10);
    if (!hits.length) { dd.appendChild(_el('div', 'padding:4px 6px;color:var(--muted)', 'No reference matches')); }
    hits.forEach(r => {
      const o = _el('div', 'padding:4px 6px;cursor:pointer;border-bottom:1px solid var(--border)');
      o.appendChild(_el('div', '', _refLabel(r)));
      o.appendChild(_el('div', 'font-family:monospace;font-size:9px;color:var(--muted)', '@' + (r.export_key || r.cite_key || '') + (String(r.secondary_citation || '') === 'true' ? '  (also secondary)' : '')));
      o.onmousedown = (e) => { e.preventDefault(); input.value = r.export_key || r.cite_key || ''; dd.style.display = 'none'; resolve(); };
      dd.appendChild(o);
    });
    dd.style.display = '';
  }
  function resolve() {
    const k = input.value.trim();
    if (!k) { st.textContent = ''; return; }
    const r = (allRefs || []).find(x => (x.export_key || '') === k || (x.cite_key || '') === k);
    st.style.color = r ? 'var(--muted)' : '#c9a832';
    st.textContent = r ? '→ ' + _refLabel(r) : (input === document.activeElement ? '' : (_libState.phd || []).concat(_phAll || []).some(p => p.name.toLowerCase() === input.value.trim().toLowerCase()) ? 'your PhDuffin' : inputId === 'line-b' ? 'an idea, not a source' : '⚠ no reference has this key');
  }
  resolve();
}

setTimeout(refreshPenCount, 2500);

// ── v1.8.25: capture cleanup panel ───────────────────────────────────────────
// Pass 1 (rules) and pass 2 (library names) run when the panel opens; pass 3
// (local model) only when asked. Nothing is ticked: every name and word change
// is the researcher's call. The result is a NEW note; the source never changes.
async function openCleanup(filename) {
  const note = (typeof allNotes !== 'undefined' ? allNotes : []).find(n => n._filename === filename) || {};
  const box = _overlay('cleanup-overlay', '🧹 Clean up — ' + String(note.title || filename).replace(/^\[DRAFT\]\s*/, ''));
  box.appendChild(_el('div', 'color:var(--muted);font-size:11px;margin-bottom:8px',
    'Makes a tidied copy as a new note. This note is never changed. Rules handle repeated pages, broken lines, bullets and page anchors; name and word changes below are only applied if you tick them. The new note ends with a Cleanup record listing every change.'));
  const host = _el('div', '', 'Running the rules…'); box.appendChild(host);
  let e;
  try { e = await (await fetch('/api/notes/' + encodeURIComponent(filename) + '/cleanup/preview', { method: 'POST' })).json(); }
  catch (err) { host.textContent = 'Error: ' + err.message; return; }
  if (e.error) { host.textContent = e.error; return; }
  renderCleanup(filename, e, host);
}

function renderCleanup(filename, e, host) {
  host.innerHTML = '';
  const st = e.stats || {};
  const rep = (st.repeated_pages_removed || []).map(r => 'p. ' + r.page + ' (= p. ' + r.repeats + ')').join(', ');
  host.appendChild(_el('div', 'font-size:11px;margin-bottom:8px',
    'Rules: ' + (st.scan_pages || 0) + ' scan pages · repeated pages removed: ' + (rep || 'none') + ' · ' +
    (st.lines_joined || 0) + ' broken lines rejoined · ' + (st.bullets || 0) + ' bullets · ' +
    (st.book_page_refs || 0) + ' book page refs marked [book p. N] · ' + (st.notebook_page_numbers || 0) + ' notebook page numbers kept [nb p. N]'));
  const props = e.proposals || [];
  const checks = [];
  const names = props.filter(p => p.kind === 'name'), words = props.filter(p => p.kind === 'word');
  function section(title, help, list) {
    host.appendChild(_el('div', 'font-weight:bold;margin-top:8px', title));
    host.appendChild(_el('div', 'font-size:10px;color:var(--muted);margin-bottom:4px', help));
    if (!list.length) { host.appendChild(_el('div', 'font-size:11px;color:var(--muted)', 'none')); return; }
    list.forEach(p => {
      const row = _el('label', 'display:flex;gap:6px;align-items:baseline;padding:2px 0;font-size:11px;cursor:pointer');
      const cb = document.createElement('input'); cb.type = 'checkbox'; cb.checked = !!p.ticked;
      checks.push({ cb, id: p.id });
      row.appendChild(cb);
      row.appendChild(_el('span', 'color:#c94242;text-decoration:line-through', p.from));
      row.appendChild(_el('span', '', '→'));
      row.appendChild(_el('span', 'color:var(--verified, #2e8b57)', p.to + (p.kind === 'word' && !p.sure ? ' [?]' : '')));
      const extra = p.kind === 'name' ? (p.count + '× · ' + (p.refs || []).join(', ') + ' · match ' + p.ratio) : (p.count + '× · ' + (p.sure ? '' : 'model unsure · ') + p.source);
      row.appendChild(_el('span', 'color:var(--muted);font-size:10px', extra));
      host.appendChild(row);
    });
  }
  section('Names (library authors)', 'OCR spellings close to an author in your library. Tick the ones that are misreadings.', names);
  if (names.length > 1) {
    const all = _el('button', 'font-size:10px;margin:2px 0', 'Tick all names'); all.className = 'btn-secondary';
    all.onclick = () => checks.filter(c => c.id.startsWith('name:')).forEach(c => c.cb.checked = true);
    host.appendChild(all);
  }
  const m = e.model || {};
  section('Word corrections (local model)',
    m.state === 'done' ? (m.suggested + ' suggested by ' + m.model + '; ' + m.rejected + ' rejected for changing more than a word or two' + ((m.errors || []).length ? '; errors: ' + m.errors.join('; ') : '') + '. [?] = the model was unsure.')
                       : 'Optional and slow (the local model reads every page). Suggestions that add or rewrite text are rejected automatically.', words);
  if (m.state !== 'done') {
    const mb = _el('button', 'font-size:10px;margin-top:4px', 'Ask the local model for word corrections'); mb.className = 'btn-secondary';
    const mp = _el('span', 'font-size:10px;color:var(--muted);margin-left:6px');
    mb.onclick = async () => {
      mb.disabled = true;
      const r = await (await fetch('/api/notes/' + encodeURIComponent(filename) + '/cleanup/model', { method: 'POST' })).json();
      if (r.error) { mp.textContent = r.error; mb.disabled = false; return; }
      const poll = setInterval(async () => {
        const j = await (await fetch('/api/notes/' + encodeURIComponent(filename) + '/cleanup/model')).json();
        mp.textContent = (j.model || '') + ': ' + (j.done || 0) + ' / ' + (j.total || '?') + ' sections…';
        if (j.state === 'done' || j.state === 'error') {
          clearInterval(poll);
          if (j.state === 'error') { mp.textContent = 'Model error: ' + (j.error || ''); mb.disabled = false; return; }
          const again = await (await fetch('/api/notes/' + encodeURIComponent(filename) + '/cleanup/preview-state')).json();
          renderCleanup(filename, again, host);
        }
      }, 2000);
    };
    host.appendChild(mb); host.appendChild(mp);
  }
  host.appendChild(_el('div', 'font-weight:bold;margin-top:10px', 'Preview (rules applied; ticked changes are added when you create the note)'));
  const pre = _el('div', 'white-space:pre-wrap;font-family:monospace;font-size:10px;max-height:260px;overflow-y:auto;border:1px solid var(--border);border-radius:4px;padding:6px;background:var(--bg)', e.text || '');
  host.appendChild(pre);
  const foot = _el('div', 'margin-top:10px;display:flex;gap:8px;justify-content:flex-end;align-items:center');
  const msg = _el('span', 'font-size:10px;color:var(--muted)');
  const go = _el('button', 'font-size:11px', 'Create cleaned note'); go.className = 'btn-primary';
  go.onclick = async () => {
    go.disabled = true; go.textContent = 'Writing…';
    const accept = checks.filter(c => c.cb.checked).map(c => c.id);
    let r;
    try { r = await (await fetch('/api/notes/' + encodeURIComponent(filename) + '/cleanup/apply', { method: 'POST', headers: {'Content-Type':'application/json'}, body: JSON.stringify({ accept }) })).json(); }
    catch (err) { r = { error: err.message }; }
    if (r.error) { msg.style.color = '#c94242'; msg.textContent = r.error; go.disabled = false; go.textContent = 'Create cleaned note'; return; }
    msg.style.color = 'var(--verified, #2e8b57)';
    msg.textContent = '✓ Created ' + r.filename + ' (' + r.applied + ' name/word changes). The original note is unchanged.';
    go.textContent = 'Done';
    if (typeof loadNotes === 'function') loadNotes();
  };
  foot.appendChild(msg); foot.appendChild(go);
  host.appendChild(foot);
}

// ── v1.8.26: export report (nothing leaves the export without being named) ───
async function refreshExportReport() {
  const el = document.getElementById('export-report');
  if (!el) return;
  try {
    const d = await (await fetch('/api/export/report')).json();
    el.innerHTML = '';
    el.style.display = '';
    const line = _el('div', '', 'Export: ' + d.csl.exported + ' of ' + d.total + ' references' +
      (d.csl.aliases ? ' + ' + d.csl.aliases + ' alias key' + (d.csl.aliases > 1 ? 's' : '') : '') +
      (d.secondary.length ? ' · ' + d.secondary.length + ' secondary left out' : '') +
      (d.failed.length ? ' · ' : ' · nothing failed'));
    if (d.failed.length) {
      const f = _el('span', 'color:#c94242;font-weight:bold', d.failed.length + ' FAILED (not in Zettlr):');
      line.appendChild(f);
      el.style.borderColor = '#c94242';
    } else { el.style.borderColor = 'var(--border)'; }
    el.appendChild(line);
    d.failed.forEach(x => {
      const r = _el('div', 'margin-left:8px;cursor:pointer;text-decoration:underline', '• ' + (x.title || x.file) + ' — ' + x.error);
      r.onclick = () => { const ref = (allRefs || []).find(z => z._filename === x.file); if (ref) openEditModal(ref); };
      el.appendChild(r);
    });
  } catch (e) { el.style.display = 'none'; }
}

// ── v1.8.26: merge duplicates ────────────────────────────────────────────────
// the other ref's key stays as an alias, so documents that cite it
// still resolve. The other ref goes to Trash (restorable).
async function openMerge(a, b, keep) {
  const box = _overlay('merge-overlay', '⇄ Compare and merge');
  const host = _el('div', '', 'Loading…'); box.appendChild(host);
  let d;
  try { d = await (await fetch('/api/references/merge/preview', { method: 'POST', headers: {'Content-Type':'application/json'}, body: JSON.stringify({ a, b, keep }) })).json(); }
  catch (e) { host.textContent = 'Error: ' + e.message; return; }
  if (d.error) { host.textContent = d.error; return; }
  renderMerge(d, host);
}

function renderMerge(d, host) {
  host.innerHTML = '';
  host.appendChild(_el('div', 'font-size:11px;color:var(--muted);margin-bottom:8px',
    'Keeping the reference on the left. For each field that differs, choose which value to keep. ' +
    'The right-hand reference goes to Trash (restorable), and its cite key @' + d.drop.key + ' keeps exporting as an alias, so documents that already cite it still work.'));
  const sw = _el('button', 'font-size:10px;margin-bottom:6px', '⇄ Keep the other one instead'); sw.className = 'btn-secondary';
  sw.onclick = () => openMerge(d.drop.file, d.keep.file, d.drop.file);   // v1.8.44: it used to swap back
  host.appendChild(sw);
  const head = _el('div', 'display:grid;grid-template-columns:110px 1fr 1fr;gap:6px;font-weight:bold;font-size:11px;border-bottom:1px solid var(--border);padding-bottom:4px');
  head.appendChild(_el('div', '', ''));
  head.appendChild(_el('div', '', 'Keep: @' + d.keep.key));
  head.appendChild(_el('div', '', 'Merge in: @' + d.drop.key));
  host.appendChild(head);
  const picks = {};
  if (!d.rows.length) host.appendChild(_el('div', 'font-size:11px;color:var(--muted);padding:6px 0', 'The two records hold the same values; merging only moves the key.'));
  d.rows.forEach(r => {
    picks[r.field] = r.pick;
    const row = _el('div', 'display:grid;grid-template-columns:110px 1fr 1fr;gap:6px;font-size:11px;padding:5px 0;border-bottom:1px solid var(--border);align-items:start');
    row.appendChild(_el('div', 'font-family:monospace;font-size:10px;color:var(--muted)', r.field));
    const opts = r.section ? ['keep', 'drop', 'both'] : ['keep', 'drop'];
    const cells = { keep: _el('label', 'cursor:pointer;word-break:break-word'), drop: _el('label', 'cursor:pointer;word-break:break-word') };
    const name = 'm_' + r.field;
    ['keep', 'drop'].forEach(side => {
      const rb = document.createElement('input'); rb.type = 'radio'; rb.name = name; rb.checked = r.pick === side; rb.style.marginRight = '4px';
      rb.onchange = () => { picks[r.field] = side; };
      cells[side].appendChild(rb);
      cells[side].appendChild(document.createTextNode((r[side] || '(empty)').slice(0, 300)));
      row.appendChild(cells[side]);
    });
    if (r.section) {
      const both = _el('label', 'grid-column:2 / span 2;font-size:10px;color:var(--muted);cursor:pointer');
      const rb = document.createElement('input'); rb.type = 'radio'; rb.name = name; rb.checked = r.pick === 'both'; rb.style.marginRight = '4px';
      rb.onchange = () => { picks[r.field] = 'both'; };
      both.appendChild(rb); both.appendChild(document.createTextNode('keep both texts (the merged one is labelled)'));
      row.appendChild(_el('div')); row.appendChild(both);
    }
    host.appendChild(row);
  });
  const foot = _el('div', 'margin-top:10px;display:flex;gap:8px;justify-content:flex-end;align-items:center');
  const msg = _el('span', 'font-size:10px;color:var(--muted)');
  const go = _el('button', 'font-size:11px', 'Merge'); go.className = 'btn-primary';
  go.onclick = async () => {
    go.disabled = true; go.textContent = 'Merging…';
    let r;
    try { r = await (await fetch('/api/references/merge', { method: 'POST', headers: {'Content-Type':'application/json'}, body: JSON.stringify({ keep: d.keep.file, drop: d.drop.file, picks }) })).json(); }
    catch (e) { r = { error: e.message }; }
    if (r.error) { msg.style.color = '#c94242'; msg.textContent = r.error; go.disabled = false; go.textContent = 'Merge'; return; }
    msg.style.color = 'var(--verified, #2e8b57)';
    msg.textContent = '✓ Merged. @' + (r.aliases || []).join(', @') + ' now also export from ' + r.kept +
      (r.cited_via_moved.length ? '; ' + r.cited_via_moved.length + ' secondary citation(s) repointed' : '') + '. The other file is in Trash.';
    go.textContent = 'Done';
    await loadReferences();
  };
  foot.appendChild(msg); foot.appendChild(go);
  host.appendChild(foot);
}

// ── v1.8.27: View = the whole record, read-only (#5, #6) ─────────────────────
function renderRefDetails(ref, el) {
  if (!el) return;
  el.innerHTML = '';
  el.style.lineHeight = '1.7';
  const row = (label, value, href) => {
    if (value === undefined || value === null || String(value).trim() === '') return;
    const r = document.createElement('div');
    r.style.cssText = 'display:grid;grid-template-columns:120px 1fr;gap:8px';
    const l = document.createElement('span'); l.textContent = label; l.style.color = 'var(--muted)';
    let v;
    if (href) { v = document.createElement('a'); v.href = href; v.target = '_blank'; v.rel = 'noopener'; }
    else v = document.createElement('span');
    v.textContent = String(value); v.style.cssText = 'color:var(--text);word-break:break-word';
    r.appendChild(l); r.appendChild(v); el.appendChild(r);
  };
  const head = (t) => { const h = document.createElement('div'); h.textContent = t; h.style.cssText = 'margin-top:6px;font-size:9px;text-transform:uppercase;letter-spacing:.08em;color:var(--muted)'; el.appendChild(h); };
  head('Citation data');
  row('cite key', '@' + (ref.export_key || ''));
  row('also exports as', String(ref.cite_key_aliases || '').split(/[,\s]+/).filter(Boolean).map(k => '@' + k).join(', '));
  row('type', [ref.source_type === 'journal' ? 'journal article' : ref.source_type, ref.genre].filter(Boolean).join(' · '));
  row('year', ref.year);
  const _vf = _FORM[ref.source_type] || {};   // v1.8.52
  row((_vf.journal || 'journal / container').toLowerCase(), ref.journal);
  row('editors', ref.editors); row('translators', ref.translator);
  row('volume · issue', [ref.volume, ref.issue ? '(' + ref.issue + ')' : ''].filter(Boolean).join(' '));
  row('pages', ref.pages);
  row('chapter number', ref.chapter_number); row('article number', ref.article_number); row('edition', ref.edition); row('original year', ref.original_year);
  row((_vf.publisher || 'publisher').toLowerCase(), ref.publisher); row('place of publication', ref.publisher_place);
  row('conference', [ref.event_title, ref.event_place, ref.event_date].filter(Boolean).join(' · '));
  if ((ref.core_id || {}).kind && !/^(DOI|link)$/.test(ref.core_id.kind)) row('identified by', ref.core_id.kind + ' ' + ref.core_id.value, ref.core_id.url);
  const link = _refLink(ref);
  row(/doi\.org/.test(link) ? 'DOI' : (/hdl\.handle\.net/.test(link) ? 'Handle' : 'URL'), ref.url_doi, link || null);
  if (String(ref.doi_none) === 'true') row('identifier', 'none exists' + (ref.doi_checked ? ' — checked ' + ref.doi_checked : ''));
  row('ISBN', ref.isbn ? _isbnBoth(ref.isbn) : '', ref.isbn ? 'https://openlibrary.org/isbn/' + encodeURIComponent(ref.isbn) : null);
  row('OCLC', ref.oclc, ref.oclc ? 'https://search.worldcat.org/title/' + encodeURIComponent(ref.oclc) : null);
  row('accessed', ref.accessed);
  if (String(ref.secondary_citation) === 'true') row('secondary', 'not read directly' + (ref.cited_via ? ' — cited via @' + ref.cited_via : ' — no Cited via set'));
  head('Keywords and status');
  row('keywords', ref.keywords);
  row('keywords from', ref.keywords_source);
  row('status', [ref.verification_status, ref.reading_status].filter(Boolean).join(' · '));
  row('holding', [ref.physical_holding, ref.holding_location].filter(x => x && x !== 'none').join(' · '));
  if (ref.pdf_file) row('PDF', ref.pdf_file, '/api/attachments/' + encodeURIComponent(ref.pdf_file));
  const ids = [ref.eric_id, ref.s2_id, ref.openalex_id, ref.author_orcids].some(x => String(x || '').trim());
  if (ids) head('Identifiers');
  row('ERIC', ref.eric_id ? ref.eric_id + (String(ref.eric_only) === 'true' ? ' (only in ERIC)' : '') : '', ref.eric_id ? 'https://eric.ed.gov/?id=' + encodeURIComponent(ref.eric_id) : null);
  row('Semantic Scholar', ref.s2_id ? 'Corpus ID ' + ref.s2_id : '', ref.s2_id ? 'https://api.semanticscholar.org/CorpusID:' + encodeURIComponent(ref.s2_id) : null);
  row('OpenAlex', ref.openalex_id, ref.openalex_id ? 'https://openalex.org/' + encodeURIComponent(ref.openalex_id) : null);
  String(ref.author_orcids || '').split(';').map(x => x.trim()).filter(Boolean).forEach(o => {
    const [nm, id] = o.split('=');
    if (id && /^\d{4}-\d{4}-\d{4}-\d{3}[\dX]$/.test(id.trim())) row('ORCID ' + nm.trim(), id.trim(), 'https://orcid.org/' + id.trim());
  });
  // Attach PDF (v1.8.27): stored with the ref in canonical/attachments
  const pr = document.createElement('div'); pr.style.marginTop = '8px';
  const pb = document.createElement('button'); pb.className = 'btn-secondary'; pb.style.fontSize = '10px';
  pb.textContent = ref.pdf_file ? '📄 Replace PDF' : '📄 Attach PDF';
  pb.title = 'Keep a PDF of this source with the reference (backed up, never in git)';
  pb.onclick = () => attachRefPdf(ref._filename, pb);
  pr.appendChild(pb); el.appendChild(pr);
}

function attachRefPdf(filename, btn) {
  const inp = document.createElement('input'); inp.type = 'file'; inp.accept = '.pdf,application/pdf';
  inp.onchange = async () => {
    const f = inp.files && inp.files[0]; if (!f) return;
    btn.disabled = true; btn.textContent = 'Uploading…';
    const fd = new FormData(); fd.append('file', f);
    let r;
    try { r = await (await fetch('/api/references/' + encodeURIComponent(filename) + '/pdf', { method: 'POST', body: fd })).json(); }
    catch (e) { r = { error: e.message }; }
    if (r.error) { alert('Not attached: ' + r.error); btn.disabled = false; btn.textContent = '📄 Attach PDF'; return; }
    btn.textContent = '✓ Attached';
    await loadReferences();
    const ref = (allRefs || []).find(x => x._filename === filename);
    if (ref && document.getElementById('ref-view-panel')?.style.display !== 'none') openRefView(ref);
  };
  inp.click();
}

// ── v1.8.27: synthesis time estimate (#26) ───────────────────────────────────
// Informational, not a gate. Median of past runs for model × mode × size,
// shown ×1.2; needs 3 runs at that size first.
function _fmtDur(sec) {
  sec = Math.round(sec);
  return sec < 60 ? sec + 's' : Math.floor(sec / 60) + 'm ' + String(sec % 60).padStart(2, '0') + 's';
}
async function refreshIntelEstimate() {
  const el = document.getElementById('intel-estimate'); if (!el) return;
  const q = new URLSearchParams({
    model: document.getElementById('intel-model-select')?.value || '',
    mode: typeof _intelMode !== 'undefined' ? _intelMode : 'library',
    project: (document.getElementById('intelligence-project-filter')?.value || '').trim(),
    writing: (document.getElementById('intelligence-writing-filter')?.value || '').trim() });
  try {
    const d = await (await fetch('/api/synthesis/estimate?' + q)).json();
    window._intelEstimate = d.estimate_s || null;
    el.textContent = d.estimate_s ? 'about ' + _fmtDur(d.estimate_s) + ' (' + d.runs + ' past runs, ' + d.bucket + ')'
                                  : (d.note || '');
  } catch (e) { el.textContent = ''; }
}
setTimeout(() => {
  ['intel-model-select', 'intelligence-project-filter', 'intelligence-writing-filter'].forEach(id => {
    const x = document.getElementById(id); if (x) x.addEventListener('change', refreshIntelEstimate);
  });
  refreshIntelEstimate();
}, 3000);


// ── v1.8.29: library check under the prompt ──────────────────────────────────
// Matches on keywords (the flags), titles and your own notes. Ticked refs go to
// every model as library context; refs missing context say what is missing and
// who can fill it. Never blocks a prompt.
let _libState = { prompt: null, matches: [], ticked: new Set(), named: [], auto: new Set(), touched: new Set() };
// v1.8.35: who ticked each source. auto = ticked by the library check;
// touched = you changed its tick. Saved with the session (spark graph:
// "who made the move"). seeds: spark-graph
let _libTimer = null;
Object.assign(_libState, { caps: {}, passOff: new Set(), around: {}, aroundOff: new Set() });   // v1.8.38

function _libScope() {
  return { project: document.getElementById('session-project-select')?.value || '',
           writing: document.getElementById('session-writing-select')?.value || '' };
}

// ── v1.8.39: sounding, or one line first ─────────────────────────────────────
// a quick thought goes at ~50 words with nothing to fill in; a
// longer answer needs a connection between two sources, or a reading of one.
// The council never sees the line. seeds: the-compass
let _lineSentFor = null;
const _lv = id => (document.getElementById(id)?.value || '').trim();
function _isSounding() { return _lv('output-length-select') === '75'; }
function updateLineBox() {
  const so = _isSounding(), read = _lv('line-kind') === 'read';
  const show = (id, on, how) => { const e = document.getElementById(id); if (e) e.style.display = on ? (how || '') : 'none'; };
  show('line-sounding', so); show('line-form', !so);
  document.querySelectorAll('.line-connect').forEach(e => { e.style.display = read ? 'none' : ''; });
  document.querySelectorAll('.line-read').forEach(e => { e.style.display = read ? 'flex' : 'none'; });
  if (!so && !(allRefs || []).length) loadReferences().then(_fillLineSlots).catch(() => {});
  if (!so) { attachRefPicker('line-a'); attachRefPicker('line-b'); _fillLineSlots(); }
  _lineNote('');
}
function _lineNote(t) {
  const n = document.getElementById('line-note'); if (!n) return;
  n.textContent = t || 'Your line, before the longer answers. Saved with the session; no model sees it.';
  n.style.color = t ? '#c9a832' : 'var(--muted)';
}
// The slots take the sources the prompt names, then the ones you ticked. A
// slot you typed in is left alone; the reason is never filled in for you.
function _fillLineSlots() {
  const q = (_libState.prompt || '').toLowerCase();
  const at = m => { const a = (m.why && m.why.author && m.why.author[0]) || ''; const i = a ? q.indexOf(a.toLowerCase()) : -1; return i < 0 ? 1e6 : i; };
  const ms = [...(_libState.matches || [])], named = ms.filter(m => at(m) < 1e6).sort((x, y) => at(x) - at(y));
  const seen = new Set(), pick = [];
  named.forEach(m => { const a = m.why.author[0]; if (!seen.has(a)) { seen.add(a); pick.push(m); } });
  ms.filter(m => _libState.ticked.has(m.file) && !pick.includes(m)).forEach(m => pick.push(m));
  const mine = ['line-a', 'line-b'].map(id => document.getElementById(id)).filter(e => e && e.value && e.value !== e.dataset.auto).map(e => e.value.trim().replace(/^@/, ''));
  const keys = pick.map(m => m.key).concat((_libState.phd || []).filter(p => (_libState.phOn || new Set()).has(p.id)).map(p => p.name)).filter(k => k && !mine.includes(k));
  ['line-a', 'line-b'].forEach(id => {
    const e = document.getElementById(id); if (!e || (e.value && e.value !== e.dataset.auto)) return;
    e.value = e.dataset.auto = keys.shift() || '';
    attachRefPicker(id);
  });
}
function _clearLine() {
  ['line-a', 'line-b', 'line-because', 'line-x', 'line-y', 'line-sure', 'line-verb'].forEach(id => { const e = document.getElementById(id); if (e) { e.value = ''; e.dataset.auto = ''; } });
}
function _readLine() {
  const slot = id => _lv(id).replace(/^@/, '').trim();
  const known = k => !(allRefs || []).length || !!_refByKey(k) || allRefs.some(r => r._filename === k) || (_libState.matches || []).some(m => m.key === k)
    || (_libState.phd || []).concat(_phAll || []).some(p => [p.name].concat(p.also || []).some(n => n.toLowerCase() === k.toLowerCase()));   // v1.8.40
  if (_lv('line-kind') === 'read') {
    const data = { form: 'read', a: slot('line-a'), x: _lv('line-x'), y: _lv('line-y') };
    const need = !data.a || !known(data.a) ? ['line-a', 'Pick the source you are trying to read.'] : !data.x ? ['line-x', 'It could mean this\u2026'] : !data.y ? ['line-y', '\u2026or that.'] : null;
    return { ok: !need, need, data };
  }
  const data = { form: 'connect', a: slot('line-a'), sure: _lv('line-sure'), verb: _lv('line-verb'), b: slot('line-b'), because: _lv('line-because') };
  const need = !data.a ? ['line-a', 'Pick the first source.'] : !data.b ? ['line-b', 'Connect it to what?'] : data.a.toLowerCase() === data.b.toLowerCase() ? ['line-b', 'Those are the same. Pick another, or switch to Read.']
    : !known(data.a) && !known(data.b) ? ['line-a', 'One of the two has to be a source in your library or a PhDuffin.']
    : !data.sure ? ['line-sure', 'How sure are you?'] : !data.verb ? ['line-verb', 'What does the first do to the second?'] : !data.because ? ['line-because', 'Because\u2026?'] : null;
  return { ok: !need, need, data };
}
function _lineMissing(need) {
  _lineNote(need[1] + ' Or drop to ~50 words and just sound it out.');
  document.getElementById(need[0])?.focus();
}

// v1.8.32: the prompt is compared trimmed (the send trims; the panel did not,
// so every send re-ran the check). autotick=false: new matches are shown but
// none is ticked — used at send time, when you have not seen them.
async function runLibraryCheck(prompt, autotick = true) {
  const panel = document.getElementById('library-panel');
  const key = String(prompt || '').trim();
  const fresh = _lineSentFor !== null && key !== _lineSentFor;
  if (fresh) { _clearLine(); _lineSentFor = null; }   // a new question needs its own line
  // v1.8.43: a source you ticked stays listed while you work on the prompt, even
  // if new words rank it lower. The next question starts without that.
  const hold = fresh ? new Set() : _held();
  if (!key) { _libState = { prompt: '', matches: [], ticked: new Set(), named: [], unseen: false, auto: new Set(), touched: new Set(), caps: {}, passOff: new Set(), around: {}, aroundOff: new Set() }; renderLibraryPanel(); _fillLineSlots(); return; }
  let d;
  try { d = await (await fetch('/api/library-check', { method: 'POST', headers: {'Content-Type':'application/json'}, body: JSON.stringify({ prompt: key, keep: [...hold], ..._libScope() }) })).json(); }
  catch (e) { return; }
  const prev = _libState.matches || [];
  // keep your ticks; newly matched refs start ticked when the check says so
  // (abstract or your notes, or the author the prompt names)
  const inNew = f => (d.matches || []).some(m => m.file === f || (m.links || []).some(l => l.file === f));
  const phPrev = _libState.phd || [], phOn = new Set(), phTouched = _libState.phTouched || new Set();   // v1.8.40
  (d.phduffins || []).forEach(p => { const was = phPrev.some(x => x.id === p.id); if (was || phTouched.has(p.id) ? (_libState.phOn || new Set()).has(p.id) : (autotick && p.tick)) phOn.add(p.id); });
  const keep = new Set([..._libState.ticked].filter(inNew));
  const auto = new Set([...(_libState.auto || [])].filter(inNew));
  const touched = new Set([...(_libState.touched || [])].filter(inNew));
  if (autotick) (d.matches || []).forEach(m => { const t = (m.tick !== undefined) ? m.tick : m.useful; if (!prev.some(x => x.file === m.file) && t) { keep.add(m.file); auto.add(m.file); } });
  _libState = { prompt: key, matches: d.matches || [], ticked: keep, named: d.named || [], maybe: d.maybe || [], unseen: !autotick, auto, touched,
                caps: d.caps || {}, passOff: _libState.passOff || new Set(), around: _libState.around || {}, aroundOff: _libState.aroundOff || new Set(),
                phd: d.phduffins || [], phOn, phTouched, hold: new Set([...hold].filter(f => keep.has(f))), phThen: _libState.phThen || {} };
  renderLibraryPanel();
  if (!_isSounding()) _fillLineSlots();
}

const _held = () => new Set([...(_libState.hold || []), ...(_libState.touched || [])].filter(f => _libState.ticked.has(f)));

function renderLibraryPanel() {
  const panel = document.getElementById('library-panel');
  if (!panel) return;
  panel.innerHTML = '';
  panel.style.display = '';
  const ms = _libState.matches.filter(m => !m.stub);
  if (!_libState.prompt) {   // v1.8.39: the box says where it is before there is a prompt
    const e = document.createElement('div'); e.style.cssText = 'font-size:10px;color:var(--muted)';
    e.textContent = '\u25ce In your library: write a prompt and the sources it touches are listed here. Tick the ones to send to the council.';
    panel.appendChild(e); return;
  }
  (_libState.maybe || []).forEach(x => {   // v1.8.39: "Smiht"
    const e = document.createElement('div'); e.style.cssText = 'font-size:10px;margin-bottom:2px;color:#c9a832';
    e.appendChild(document.createTextNode('"' + x.typed + '" is not an author in your library. Did you mean '));
    x.names.forEach((n, i) => {
      if (i) e.appendChild(document.createTextNode(' or '));
      const b = document.createElement('button'); b.className = 'ref-action'; b.style.fontSize = '10px'; b.textContent = n; b.title = 'Change it in the prompt';
      b.onclick = () => { const inp = document.getElementById('prompt-input'); inp.value = inp.value.split(x.typed).join(n); inp.dispatchEvent(new Event('input')); runLibraryCheck(inp.value); };
      e.appendChild(b);
    });
    e.appendChild(document.createTextNode('?')); panel.appendChild(e);
  });
  // v1.8.30: the specific things the prompt names (a numbered framework, a quoted phrase, an
  // acronym) — whether anything in the library mentions them at all.
  (_libState.named || []).forEach(nt => {
    const n = document.createElement('div');
    n.style.cssText = 'font-size:10px;margin-bottom:2px;color:' + (nt.found ? 'var(--muted)' : '#c9a832');
    n.textContent = nt.found
      ? '\u2713 "' + nt.label + '" appears in ' + nt.found + ' of your sources (' + (nt.keys || []).map(k => '@' + k).join(', ') + ')'
      : '\u26a0 No source in your library mentions "' + nt.label + '"' + ((nt.others || []).length ? ' (it has ' + nt.others.join(', ') + ')' : '')
        + '. The models will be told not to attribute it to your sources.';
    panel.appendChild(n);
  });
  _renderPanelPhduffins(panel);   // v1.8.40
  const head = document.createElement('div');
  head.style.cssText = 'font-size:10px;color:var(--muted);margin-bottom:3px';
  if (!ms.length && _libState.matches.length) { head.textContent = '\u25ce Looking in your library\u2026'; panel.appendChild(head); return; }
  if (!ms.length) {
    head.textContent = '◎ Library check: no matching source. The models will be told your library has nothing on this, and to flag claims they cannot verify.';
    panel.appendChild(head); return;
  }
  head.textContent = '◎ In your library (' + ms.length + ') — ticked sources go to every model as library context (abstract, library description, your own notes, your links and copied passages; pasted model/web text and AI annotations are never sent). Title-only sources start unticked unless the prompt names their author:';
  panel.appendChild(head);
  if (_libState.unseen) {
    const u = document.createElement('div'); u.style.cssText = 'font-size:10px;color:#c9a832;margin-bottom:3px';
    u.textContent = '\u26a0 The prompt changed after this list last updated. Only sources you had ticked were sent; tick any of these and send again if you want them.';
    panel.appendChild(u);
  }
  ms.forEach(m => {
    const row = document.createElement('div'); row.style.cssText = 'font-size:11px;padding:2px 0';
    const lab = document.createElement('label'); lab.style.cursor = 'pointer';
    const cb = document.createElement('input'); cb.type = 'checkbox'; cb.checked = _libState.ticked.has(m.file); cb.style.marginRight = '4px';
    cb.onchange = () => { if (cb.checked) _libState.ticked.add(m.file); else _libState.ticked.delete(m.file); (_libState.touched = _libState.touched || new Set()).add(m.file); _libState.unseen = false; if ((m.passages || []).length) renderLibraryPanel(); };
    lab.appendChild(cb);
    const a = String(m.authors || '').split(';')[0].replace(/[{}]/g, '').split(',')[0].trim();
    lab.appendChild(document.createTextNode((a || 'Anon.') + ' ' + (m.year || 'n.d.') + ' — ' + String(m.title || '').slice(0, 90)));
    row.appendChild(lab);
    const why = Object.entries(m.why || {}).map(([f, ts]) => f + ': ' + ts.slice(0, 3).join(', ')).join(' · ');
    const w = document.createElement('span'); w.style.cssText = 'font-size:9px;color:var(--muted);margin-left:6px';
    w.textContent = '@' + m.key + (m.weight ? ' · ' + m.weight : '') + (m.secondary ? ' · secondary' : '') + (m.status && m.status !== 'verified' ? ' · ' + m.status : '') + (why ? ' · matched ' + why : '') + (m.kept ? ' · still here because you ticked it' : '');
    row.appendChild(w);
    const ed = _el('button', 'font-size:9px;margin-left:6px', 'edit'); ed.className = 'ref-action'; ed.title = 'Opens over the prompt; you come back here when you save';
    ed.onclick = () => editFromPrompt(m.file); row.appendChild(ed);
    (m.thin || []).forEach(t => {
      const n = document.createElement('div'); n.style.cssText = 'font-size:9px;color:#c9a832;margin-left:20px';
      n.textContent = '⚠ ' + t;
      if (/Fix can/.test(t) && typeof openFix === 'function') { n.style.cursor = 'pointer'; n.title = 'Open Fix for this reference'; n.onclick = () => openFix(m.file); }
      row.appendChild(n);
    });
    if (_libState.ticked.has(m.file)) _renderPanelPassages(m, row);
    // v1.8.38: a source too new for the council; the ones you linked it to give it a footing
    (m.links || []).forEach(l => {
      const lr = document.createElement('label'); lr.style.cssText = 'display:block;font-size:10px;margin-left:20px;cursor:pointer;color:var(--muted)';
      const c = document.createElement('input'); c.type = 'checkbox'; c.checked = _libState.ticked.has(l.file); c.style.marginRight = '4px';
      c.onchange = () => { if (c.checked) _libState.ticked.add(l.file); else _libState.ticked.delete(l.file); _libState.touched.add(l.file); _libState.unseen = false; };
      lr.appendChild(c); lr.appendChild(document.createTextNode('you link it to ' + l.label + ' \u2014 ' + l.title + (l.new ? ' (also too new)' : '') + '. Send that too?'));
      row.appendChild(lr);
    });
    panel.appendChild(row);
  });
  const total = _sentPassages().reduce((n, x) => n + x.p.chars, 0), cap = (_libState.caps || {}).all || 15000;
  if (total > cap) {
    const w = document.createElement('div'); w.style.cssText = 'font-size:10px;color:#c9a832;margin-top:3px';
    w.textContent = '\u26a0 Copied passages come to ' + total + ' characters; the council takes ' + cap + '. Untick some, or the last ones are left out.';
    panel.appendChild(w);
  }
}

// ── v1.8.40: PhDuffins ───────────────────────────────────────────────────────
// the researcher's own terms: only a name is needed, the definition can come
// later and change. seeds: phduffins
let _phAll = [];
const _phApi = async (path, method, body) => {
  const r = await fetch('/api/phduffins' + path, { method: method || 'GET', headers: { 'Content-Type': 'application/json' }, body: body ? JSON.stringify(body) : undefined });
  const d = await r.json(); if (!r.ok) { const e = new Error(d.error || 'It was not saved'); e.id = d.id; throw e; } return d;
};
async function loadPhduffins() { try { _phAll = await _phApi(''); } catch (e) {} return _phAll; }
const _phBtn = (t, fn, title) => { const b = _el('button', 'font-size:10px', t); b.type = 'button'; b.className = 'ref-action'; if (title) b.title = title; b.onclick = fn; return b; };
const _phNow = p => p.definition ? 'v' + p.version : 'undefined', _phV = v => v === 'undefined' ? 'not defined' : v;
const _phThenOf = p => { const t = (_libState.phThen || {})[p.id]; return t && t.v !== _phNow(p) ? t : null; };
// The ids that go to the council; "id@v2" asks for the wording used then.
const _phSend = () => (_libState.phd || []).filter(p => (_libState.phOn || new Set()).has(p.id)).map(p => { const t = _phThenOf(p); return p.id + (t && t.use === 'then' ? '@' + t.v : ''); });
const _phWhen = iso => (iso || '').slice(0, 10);
async function _phChanged() {   // after any save: the box, the cards and the counts follow
  await loadPhduffins();
  if (_libState.prompt) await runLibraryCheck(_libState.prompt);
  if (document.getElementById('view-projects')?.classList.contains('active')) loadProjects();
  if (document.getElementById('view-intelligence')?.classList.contains('active')) loadPhduffinUses();
}

function _renderPanelPhduffins(panel) {
  const wrap = _el('div', 'margin-bottom:5px');
  (_libState.phd || []).forEach(p => {
    const row = _el('div', 'font-size:11px;padding:2px 0'), lab = _el('label', 'cursor:pointer'), cb = document.createElement('input');
    cb.type = 'checkbox'; cb.style.marginRight = '4px'; cb.checked = _libState.phOn.has(p.id);
    cb.onchange = () => { if (cb.checked) _libState.phOn.add(p.id); else _libState.phOn.delete(p.id); _libState.phTouched.add(p.id); renderLibraryPanel(); };
    lab.appendChild(cb); lab.appendChild(document.createTextNode('\u25c9 ' + p.name)); row.appendChild(lab);
    row.appendChild(_el('span', 'font-size:9px;color:var(--muted);margin-left:6px', 'your PhDuffin \u00b7 ' + (p.state === 'name only' ? 'not defined yet' : p.state === 'construct' ? 'construct, v' + p.version : 'v' + p.version + ', ' + _phWhen(p.defined_at))));
    const ed = _phBtn('edit', () => { box.style.display = box.style.display === 'none' ? 'block' : 'none'; if (box.style.display === 'block') ta.focus(); }); ed.style.cssText = 'font-size:9px;margin-left:6px'; row.appendChild(ed);
    const more = _phBtn('more', () => openPhduffin(p.id)); more.style.cssText = 'font-size:9px;margin-left:4px'; row.appendChild(more);
    const on = _libState.phOn.has(p.id), th = _phThenOf(p);
    const say = th && th.use === 'then' && on ? null : !on ? (p.tick || _libState.phTouched.has(p.id) ? 'The council gets the words cold: it won\u2019t know they are yours.' : '\u201c' + p.words + '\u201d is an ordinary word too. Tick this if you mean yours.')
      : p.definition ? p.definition.replace(/\s+/g, ' ').slice(0, 180) + (p.definition.length > 180 ? '\u2026' : '') : 'The council is told it is yours, still being worked out, and not to define it for you.';
    if (say !== null) row.appendChild(_el('div', 'font-size:10px;margin-left:20px;color:var(--muted)', say));
    if (th && on) ['now', 'then'].forEach(u => {   // v1.8.43: a reopened session, and the wording has changed
      const l = _el('label', 'display:block;font-size:10px;margin-left:20px;cursor:pointer'), r = document.createElement('input');
      r.type = 'radio'; r.name = 'phthen-' + p.id; r.checked = th.use === u; r.style.marginRight = '4px'; r.onchange = () => { th.use = u; renderLibraryPanel(); };
      l.appendChild(r); l.appendChild(document.createTextNode(u === 'now' ? 'as you put it now (' + _phV(_phNow(p)) + ')' : 'as it was then (' + _phV(th.v) + '): ' + (th.text ? th.text.replace(/\s+/g, ' ').slice(0, 180) + ' The definition only: your other answers aren\u2019t kept by date.' : 'no definition yet')));
      row.appendChild(l);
    });
    const box = _el('div', 'display:none;margin:3px 0 4px 20px'), ta = _el('textarea', 'width:100%;box-sizing:border-box;min-height:54px;font-size:11px;padding:5px;background:var(--bg);color:var(--text);border:1px solid var(--border);border-radius:3px');
    ta.value = p.definition; ta.maxLength = 2000; ta.placeholder = 'What you mean by it, in your words. It can change; the old wording is kept.';
    const msg = _el('span', 'font-size:10px;color:#c9a832;margin-left:6px');
    const sv = _phBtn('Save and use it', async () => { try { await _phApi('/' + p.id, 'PUT', { definition: ta.value }); await _phChanged(); } catch (e) { msg.textContent = '\u26a0 ' + e.message; } });
    box.appendChild(ta); box.appendChild(sv); box.appendChild(msg); row.appendChild(box);
    attachLookup(ta, 'at');
    wrap.appendChild(row);
  });
  const add = _phBtn('+ PhDuffin from selected words', () => {
    const i = document.getElementById('prompt-input'), t = i.value.slice(i.selectionStart, i.selectionEnd).trim();
    openPhduffin(null, { name: t.length <= 120 ? t.replace(/\s+/g, ' ') : '', project: _libScope().project });
  }, 'Select your words in the prompt first, or type a name in the box that opens');
  add.style.cssText = 'font-size:9px'; wrap.appendChild(add);
  panel.appendChild(wrap);
}

async function editFromPrompt(file) {   // the edit window sits over the prompt; saving comes back to it
  if (!(allRefs || []).some(r => r._filename === file)) await loadReferences();
  const r = (allRefs || []).find(x => x._filename === file);
  if (r) openEditModal(r);
}

// v1.8.41: look-up while typing. mode 'keys' and 'projects' work on a comma
// list (the piece being typed); mode 'at' works on an @ in running text.
function attachLookup(input, mode) {
  if (!input || input.dataset.lookup) return;
  input.dataset.lookup = mode; input.autocomplete = 'off';
  const holder = _el('div', 'position:relative'), st = _el('div', 'font-size:10px;color:var(--muted);margin-top:2px');
  const dd = _el('div', 'position:absolute;left:0;right:0;top:0;z-index:60;background:var(--bg);border:1px solid var(--border);border-radius:4px;max-height:220px;overflow-y:auto;display:none;font-size:11px');
  dd.className = 'lookup-list'; st.className = 'lookup-state'; holder.appendChild(dd); input.insertAdjacentElement('afterend', holder); if (mode !== 'at') holder.insertAdjacentElement('afterend', st);
  const slugs = () => [...(document.getElementById('session-project-select')?.options || [])].filter(o => o.value && !_archivedLabel('project', o.value)).map(o => ({ v: o.value, t: o.textContent }));
  const keyOf = r => r.export_key || r.cite_key || '';
  let hits = [], span = null;
  const piece = () => {   // the part under the cursor, and where it sits
    const c = input.selectionStart ?? input.value.length, before = input.value.slice(0, c);
    if (mode === 'at') { const m = before.match(/(?:^|[\s(\["“])@([^\s@,;()]{0,60})$/); return m ? { from: c - m[1].length - 1, to: c, q: m[1] } : null; }
    const from = before.lastIndexOf(',') + 1, next = input.value.indexOf(',', c);
    return { from, to: next < 0 ? input.value.length : next, q: before.slice(from).trim().replace(/^@/, '') };
  };
  const hide = () => { dd.style.display = 'none'; hits = []; };
  const pick = h => {
    const pre = input.value.slice(0, span.from), post = input.value.slice(span.to);
    const put = mode === 'at' ? '@' + h.v + (/^\s/.test(post) ? '' : ' ') : (pre ? ' ' : '') + h.v + (post ? '' : ', ');
    input.value = pre + put + post; const at = (pre + put).length; input.focus(); input.setSelectionRange(at, at); hide(); say();
  };
  const show = () => {
    span = piece(); dd.innerHTML = '';
    const toks = span ? span.q.toLowerCase().split(/[\s_]+/).filter(Boolean) : [];
    if (!span || !toks.length) { hide(); return; }
    const pool = mode === 'projects' ? slugs().map(p => ({ v: p.v, l: p.t, hay: p.v + ' ' + p.t })) : (allRefs || []).filter(keyOf).map(r => ({ v: keyOf(r), l: _refLabel(r), hay: [r.authors, r.year, r.title, keyOf(r)].join(' ') }));
    hits = pool.filter(p => { const h = p.hay.toLowerCase(); return toks.every(t => h.includes(t)); }).slice(0, 10);
    if (hits.length === 1 && hits[0].v === span.q) { hide(); return; }
    if (!hits.length) dd.appendChild(_el('div', 'padding:4px 6px;color:var(--muted)', mode === 'projects' ? 'No project matches' : 'No reference matches'));
    hits.forEach(h => { const o = _el('div', 'padding:4px 6px;cursor:pointer;border-bottom:1px solid var(--border)'); o.appendChild(_el('div', '', h.l)); o.appendChild(_el('div', 'font-family:monospace;font-size:9px;color:var(--muted)', (mode === 'projects' ? '' : '@') + h.v)); o.onmousedown = e => { e.preventDefault(); pick(h); }; dd.appendChild(o); });
    dd.style.display = '';
  };
  const say = () => {   // under the box: what each finished entry is
    if (mode === 'at') return;
    st.innerHTML = '';
    input.value.split(',').map(x => x.trim().replace(/^@/, '')).filter(Boolean).forEach(k => {
      const old = mode === 'projects' && _archivedLabel('project', k);
      const r = mode === 'projects' ? slugs().find(p => p.v === k) || (old ? { v: k, t: old } : null) : _refByKey(k);
      if (!r && input === document.activeElement) return;
      const e = _el('div', r ? '' : 'color:#c9a832', r ? '\u2192 ' + (mode === 'projects' ? r.t : _refLabel(r)) : '\u26a0 ' + k + ': ' + (mode === 'projects' ? 'no project has this slug' : 'no reference has this key')); st.appendChild(e);
    });
  };
  input.addEventListener('input', () => { show(); say(); });
  input.addEventListener('keydown', e => {
    if (dd.style.display === 'none') return;
    if (e.key === 'Escape') { e.stopPropagation(); hide(); }
    else if ((e.key === 'Enter' || e.key === 'Tab') && hits.length) { e.preventDefault(); pick(hits[0]); }
  });
  input.addEventListener('blur', () => setTimeout(() => { if (input !== document.activeElement) { hide(); say(); } }, 200));
  if (mode !== 'projects' && !(allRefs || []).length) loadReferences().then(say).catch(() => {}); else say();
}

// One PhDuffin: everything about it. Opens over whatever you were doing.
async function openPhduffin(id, start) {
  const isNew = !id; let p;
  try { p = isNew ? { name: (start || {}).name || '', also: [], projects: (start || {}).project ? [start.project] : [], sources: [], definition: '', know: '', absent: '', escape: '', history: [], uses: [], state: 'name only', status: 'active' } : await _phApi('/' + id); }
  catch (e) { alert(e.message); return; }
  const box = _overlay('phduffin-overlay', isNew ? 'New PhDuffin' : p.name), F = {};
  const IN = 'width:100%;box-sizing:border-box;font-size:12px;padding:5px 7px;background:var(--bg);color:var(--text);border:1px solid var(--border);border-radius:3px';
  box.appendChild(_el('div', 'font-size:11px;color:var(--muted);margin-bottom:8px', isNew ? 'A name is enough. The rest can come when it comes.' : (p.state === 'construct' ? 'A construct: you can say how you would know it.' : p.state === 'defined' ? 'Defined, v' + p.version + ', ' + _phWhen(p.defined_at) + '.' : 'Not defined yet, and that is fine.') + (p.origin ? ' Origin: ' + p.origin + '.' : '')));
  let host = box;
  const field = (k, label, hint, area, val) => {
    host.appendChild(_el('div', 'font-size:11px;font-weight:bold;margin-top:8px', label));
    if (hint) host.appendChild(_el('div', 'font-size:10px;color:var(--muted);margin-bottom:2px', hint));
    const e = _el(area ? 'textarea' : 'input', IN + (area ? ';min-height:' + area + 'px' : '')); e.id = 'ph-' + k; e.value = val || ''; host.appendChild(e); F[k] = e;
  };
  // v1.8.43: two questions first; the rest opens when it's wanted, and a
  // closed part says what is in it. seeds: phduffins
  const part = (id, title, open, inside) => {
    const d = _el('details', 'margin-top:12px;border-top:1px solid var(--border);padding-top:6px'), sm = _el('summary', 'cursor:pointer;font-size:11px;font-weight:bold', title), has = _el('span', 'font-weight:normal;color:var(--muted);margin-left:6px');
    d.id = id; d.open = open; sm.appendChild(has); d.appendChild(sm); box.appendChild(d); host = d;
    return () => { const t = inside(); has.textContent = t ? '\u00b7 ' + t : ''; };
  };
  field('name', 'Name', '', 0, p.name);
  field('definition', 'What you mean by it', 'What has to be in place goes here too.' + (isNew ? '' : ' Changing it keeps the old wording, with its dates.'), 70, p.definition);
  const full = k => F[k] && F[k].value.trim(), many = (k, sep, one, more) => { const n = F[k].value.split(sep).filter(x => x.trim()).length; return n ? n + ' ' + (n > 1 ? more : one) : ''; };
  const say1 = part('ph-construct', 'Make it a construct', !!(p.know || p.absent || p.escape), () => [full('know') && 'there', full('absent') && 'missing', full('escape') && 'looks like it'].filter(Boolean).join(', '));
  field('know', 'What would I see if it\u2019s there?', 'With this filled in it becomes a construct: the start of an operational definition.', 40, p.know);
  field('absent', 'What would I see if it\u2019s missing?', 'Can stay blank: some have no clean opposite. The council is told these are signs of its absence.', 40, p.absent);
  field('escape', 'What looks like it but isn\u2019t?', 'An example, if you have one. This is what keeps it from meaning everything.', 40, p.escape);
  const say2 = part('ph-more', 'Other ways you say it, sources, projects', false, () => [many('also', ';', 'other way', 'other ways'), many('sources', ',', 'source', 'sources'), many('projects', ',', 'project', 'projects')].filter(Boolean).join(', '));
  field('also', 'Other ways you say it', 'Separate with ; . A prompt that uses any of these finds it. Endings are handled: opening, opened and open count as one.', 0, (p.also || []).join('; '));
  field('sources', 'Sources it leans on', 'Type an author, year or title and pick; add more after a comma. For you: the council isn\u2019t told these sources use it.', 0, (p.sources || []).join(', '));
  field('projects', 'Projects', 'Type a name and pick. Empty means every project.', 0, (p.projects || []).join(', '));
  host = box; const sayAll = () => { say1(); say2(); }; sayAll(); box.addEventListener('input', sayAll); box.addEventListener('focusout', sayAll);
  attachLookup(F.sources, 'keys'); attachLookup(F.projects, 'projects');
  ['definition', 'know', 'absent', 'escape'].forEach(k => attachLookup(F[k], 'at'));   // @ in running text
  const bar = _el('div', 'display:flex;gap:6px;align-items:center;margin-top:10px;flex-wrap:wrap'), msg = _el('span', 'font-size:11px;color:#c9a832');
  const save = _el('button', 'font-size:12px', isNew ? 'Create' : 'Save'); save.className = 'btn-primary'; save.id = 'ph-save';
  save.onclick = async () => {
    const body = {}; Object.keys(F).forEach(k => { body[k] = F[k].value; });
    ['sources', 'projects'].forEach(k => { body[k] = body[k].split(',').map(x => x.trim().replace(/^@/, '')).filter(Boolean).join(', '); });
    if (!isNew) { const same = { name: p.name, also: (p.also || []).join('; '), definition: p.definition, know: p.know, absent: p.absent, escape: p.escape, sources: (p.sources || []).join(', '), projects: (p.projects || []).join(', ') }; Object.keys(same).forEach(k => { if (body[k] === same[k]) delete body[k]; }); if (!Object.keys(body).length) { box.parentElement.remove(); return; } }
    save.disabled = true;
    try { await _phApi(isNew ? '' : '/' + id, isNew ? 'POST' : 'PUT', body); box.parentElement.remove(); await _phChanged(); }
    catch (e) { save.disabled = false; msg.textContent = '\u26a0 ' + e.message; if (e.id) { msg.appendChild(document.createTextNode(' ')); msg.appendChild(_phBtn('Open that one', () => openPhduffin(e.id))); } }
  };
  bar.appendChild(save);
  if (!isNew) {
    const hz = _el('button', 'font-size:12px', 'Is it a horse?'); hz.className = 'btn-secondary'; hz.title = 'Ask the council for the plainest explanation that already exists, without telling it your term'; hz.onclick = () => openHorseCheck(p); bar.appendChild(hz);
    const rt = _el('button', 'font-size:12px', p.status === 'retired' ? 'Bring back' : 'Retire'); rt.className = 'btn-secondary'; rt.title = 'Retired ones are kept but no longer looked for in prompts';
    rt.onclick = async () => { try { await _phApi('/' + id, 'PUT', { status: p.status === 'retired' ? 'active' : 'retired' }); box.parentElement.remove(); await _phChanged(); } catch (e) { msg.textContent = '\u26a0 ' + e.message; } }; bar.appendChild(rt);
  }
  bar.appendChild(msg); box.appendChild(bar);
  const list = (title, items) => { if (!items.length) return; const d = _el('details', 'margin-top:10px;font-size:11px'); d.appendChild(_el('summary', 'cursor:pointer;color:var(--muted)', title + ' (' + items.length + ')')); items.forEach(t => d.appendChild(_el('div', 'margin:4px 0;white-space:pre-wrap', t))); box.appendChild(d); };
  list('Earlier definitions', (p.history || []).slice().reverse().map(x => 'v' + x.version + ', ' + _phWhen(x.from) + ' to ' + _phWhen(x.to) + '\n' + x.text));
  list('Early uses, in your words', p.uses || []);
  if (p.import_note) list('Note from the thread it came from', [p.import_note]);
  F.name.focus();
}

// A project's list, with the paste box.
async function openPhduffinList(project, label) {
  const box = _overlay('phduffin-list', 'PhDuffins' + (label ? ', ' + label : '')), rows = _el('div', ''), out = _el('div', 'margin-top:8px');
  const draw = async () => {
    rows.innerHTML = ''; let d = []; try { d = await _phApi('?retired=1&project=' + encodeURIComponent(project || '')); } catch (e) { rows.textContent = e.message; return; }
    if (!d.length) rows.appendChild(_el('div', 'color:var(--muted)', 'None yet. Terms of your own that keep pulling your thinking along, defined or not.'));
    d.forEach(p => { const r = _el('div', 'padding:3px 0;cursor:pointer' + (p.status === 'retired' ? ';opacity:.5' : '')); r.appendChild(_el('b', '', p.name)); r.appendChild(_el('span', 'color:var(--muted)', '  ' + (p.status === 'retired' ? 'retired' : p.state === 'defined' ? 'v' + p.version : p.state) + (p.definition ? ' \u00b7 ' + p.definition.slice(0, 110) : ''))); r.onclick = () => openPhduffin(p.id); rows.appendChild(r); });
  };
  box.appendChild(rows);
  const nb = _el('button', 'font-size:12px;margin:8px 0', '+ New'); nb.className = 'btn-secondary'; nb.onclick = () => openPhduffin(null, { project }); box.appendChild(nb);
  const det = _el('details', 'font-size:11px'); det.appendChild(_el('summary', 'cursor:pointer;color:var(--muted)', 'Paste a list (NAME / ALSO / SAID / WHERE / ORIGIN / NOTE)'));
  const ta = _el('textarea', 'width:100%;box-sizing:border-box;min-height:110px;margin-top:6px;font-size:11px;font-family:monospace;background:var(--bg);color:var(--text);border:1px solid var(--border)'); ta.id = 'ph-paste'; det.appendChild(ta);
  const look = _el('button', 'font-size:11px', 'Look at it'); look.className = 'btn-secondary'; look.id = 'ph-look';
  look.onclick = async () => {
    out.innerHTML = ''; let d; try { d = await _phApi('/import', 'POST', { text: ta.value }); } catch (e) { out.textContent = e.message; return; }
    if (!d.items.length) { out.textContent = 'No NAME: lines found in that.'; return; }
    out.appendChild(_el('div', 'color:var(--muted)', 'Nothing is saved yet. Untick what isn\u2019t yours.'));
    const picks = d.items.map(it => {
      const l = _el('label', 'display:block;padding:3px 0;cursor:pointer'), c = document.createElement('input'); c.type = 'checkbox'; c.style.marginRight = '5px'; c.checked = !/not sure|not mine|someone else('s)?$/i.test(it.origin) || /^mine/i.test(it.origin);
      l.appendChild(c); l.appendChild(_el('b', '', it.name)); if (it.also.length) l.appendChild(document.createTextNode('  (' + it.also.join('; ') + ')'));
      if (it.match) l.appendChild(_el('span', 'color:#c9a832', '  you have \u201c' + it.match.name + '\u201d: the uses are added to it'));
      const q = _el('div', 'margin-left:20px;color:var(--muted);font-size:10px', it.said.length ? '\u201c' + it.said[0].slice(0, 160) + '\u201d' + (it.said.length > 1 ? ' and ' + (it.said.length - 1) + ' more' : '') : 'no words of yours given'); l.appendChild(q);
      if (it.origin) l.appendChild(_el('div', 'margin-left:20px;color:var(--muted);font-size:10px', 'origin: ' + it.origin));
      if (it.had_definition) l.appendChild(_el('div', 'margin-left:20px;color:#c9a832;font-size:10px', 'It came with a definition, which is left out: that part is yours to write.'));
      out.appendChild(l); return { c, it };
    });
    const go = _el('button', 'font-size:12px;margin-top:6px', 'Save the ticked ones'); go.className = 'btn-primary'; go.id = 'ph-import';
    go.onclick = async () => { go.disabled = true; try { const r = await _phApi('/import', 'POST', { project, items: picks.filter(x => x.c.checked).map(x => x.it) }); out.innerHTML = ''; out.textContent = '\u2713 ' + r.created.length + ' new, ' + r.merged.length + ' added to ones you have' + (r.skipped.length ? ', skipped: ' + r.skipped.join('; ') : '') + '.'; ta.value = ''; await draw(); _phChanged(); } catch (e) { go.disabled = false; out.appendChild(_el('div', 'color:#c9a832', e.message)); } };
    out.appendChild(go);
  };
  det.appendChild(look); det.appendChild(out); box.appendChild(det); await draw();
}

// "Sometimes a zebra is just a horse": the case, without the term.
let _horseTimer = null;
function openHorseCheck(p) {
  const box = _overlay('horse-overlay', 'Is it a horse?');
  box.appendChild(_el('div', 'font-size:11px;color:var(--muted);margin-bottom:6px', 'Describe one case in plain words: what happens, who does what, what changes. Leave out \u201c' + p.name + '\u201d and your definition. The council is asked what it already has a name for, and what that name doesn\u2019t cover.'));
  const ta = _el('textarea', 'width:100%;box-sizing:border-box;min-height:80px;font-size:12px;padding:6px;background:var(--bg);color:var(--text);border:1px solid var(--border)'); ta.id = 'horse-case'; ta.maxLength = 3000; box.appendChild(ta);
  const go = _el('button', 'font-size:12px;margin-top:6px', 'Ask'); go.className = 'btn-primary'; go.id = 'horse-go';
  const msg = _el('div', 'font-size:11px;color:#c9a832;margin-top:4px'), out = _el('div', 'margin-top:8px'); out.id = 'horse-out';
  go.onclick = async () => {
    msg.textContent = '';
    const r = await fetch('/api/horse-check', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ id: p.id, case: ta.value, project: _libScope().project, models: [...activeModels] }) });
    const d = await r.json(); if (!r.ok) { msg.textContent = '\u26a0 ' + d.error; return; }
    go.disabled = true; pollHorse(p, go);
  };
  box.appendChild(go); box.appendChild(msg); box.appendChild(out);
  pollHorse(p, go);   // one may still be running, or just finished
}
async function pollHorse(p, go) {
  clearTimeout(_horseTimer);
  const out = document.getElementById('horse-out'); if (!out) return;
  let d; try { d = await (await fetch('/api/horse-check')).json(); } catch (e) { return; }
  out.innerHTML = ''; if (d.id !== p.id) { go.disabled = !!d.running; if (d.running) out.textContent = 'A check on \u201c' + d.name + '\u201d is still running.'; }
  else {
    go.disabled = !!d.running;
    const ta = document.getElementById('horse-case'); if (ta && !ta.value) ta.value = d.case || '';
    out.appendChild(_el('div', 'color:var(--muted);font-size:11px', d.running ? 'Asking ' + (d.now || '\u2026') + ' (' + d.rows.length + ' of ' + d.models.length + ')' : d.rows.length + ' asked. ' + (d.session ? 'Saved as a session.' : 'Nothing was saved.')));
    if ((d.barn || []).length) { out.appendChild(_el('div', 'font-weight:bold;margin-top:6px', 'Possible horses already in your library')); d.barn.forEach(b => out.appendChild(_el('div', 'font-size:11px', '\u2022 @' + b.key + ' \u2014 ' + b.title))); }
    if (p.definition) { out.appendChild(_el('div', 'font-weight:bold;margin-top:6px', 'Yours')); out.appendChild(_el('div', 'font-size:12px;white-space:pre-wrap', p.definition)); }
    d.rows.forEach(r => { out.appendChild(_el('div', 'font-weight:bold;margin-top:8px;text-transform:uppercase;font-size:10px', r.model)); out.appendChild(_el('div', 'font-size:12px;white-space:pre-wrap', r.text || '\u26a0 ' + r.error)); });
    if (d.error) out.appendChild(_el('div', 'color:#c9a832', d.error));
    if (!d.running && d.rows.length) out.appendChild(_el('div', 'color:var(--muted);font-size:11px;margin-top:8px', 'What none of these explains is the part to look at. Check any name they give before you use it.'));
  }
  if (d.running) _horseTimer = setTimeout(() => pollHorse(p, go), 3000);
}

// Intelligence: how often you used each one. Your prompts and lines only.
async function loadPhduffinUses() {
  const el = document.getElementById('phduffin-uses'); if (!el) return;
  let d; try { d = await (await fetch('/api/phduffins/uses?project=' + encodeURIComponent(document.getElementById('intelligence-project-filter')?.value || ''))).json(); } catch (e) { el.textContent = 'Could not count: ' + e.message; return; }
  el.innerHTML = '';
  if (!d.phduffins.length) { el.textContent = 'None yet. Add them on a project\u2019s card.'; return; }
  el.appendChild(_el('div', 'font-size:10px;color:var(--muted);margin-bottom:6px', 'Counted in ' + d.sessions + ' sessions: what you asked, not what the council said back.'));
  const months = [...new Set(d.phduffins.flatMap(p => Object.keys(p.months)))].sort().slice(-12), max = Math.max(1, ...d.phduffins.flatMap(p => Object.values(p.months)));
  d.phduffins.forEach(p => {
    const r = _el('div', 'padding:4px 0;border-top:1px solid var(--border)'), top = _el('div', 'display:flex;gap:8px;align-items:center');
    const n = _el('span', 'cursor:pointer;color:var(--text);flex:1', p.name); n.onclick = () => openPhduffin(p.id); top.appendChild(n);
    const bars = _el('span', 'display:inline-flex;gap:2px;align-items:flex-end;height:18px');
    months.forEach(m => { const v = p.months[m] || 0, b = _el('span', 'width:6px;background:' + (v ? 'var(--accent)' : 'var(--border)') + ';height:' + (v ? Math.max(3, Math.round(18 * v / max)) : 1) + 'px'); b.title = m + ': ' + v; bars.appendChild(b); });
    top.appendChild(bars); top.appendChild(_el('span', 'min-width:26px;text-align:right', String(p.total))); r.appendChild(top);
    const bits = [p.state === 'defined' ? 'v' + p.version : p.state];
    if (p.first) bits.push('first used ' + p.first + (p.defined_at && p.version === 1 && p.first < _phWhen(p.defined_at) ? ', defined ' + _phWhen(p.defined_at) : ''));
    if (p.changes.length) bits.push('definition changed ' + p.changes.length + '\u00d7');
    if (p.with.length) bits.push('with ' + p.with.slice(0, 4).map(x => '@' + x.key + ' ' + x.n).join(', '));
    if (p.among.length) bits.push('beside ' + p.among.slice(0, 3).map(x => x.key).join(', '));
    r.appendChild(_el('div', 'font-size:10px;color:var(--muted)', bits.join(' \u00b7 ')));
    if (p.total >= 10 && !p.escape) r.appendChild(_el('div', 'font-size:10px;color:var(--muted);font-style:italic', 'Used often, with nothing yet under \u201cWhat looks like it but isn\u2019t?\u201d'));
    el.appendChild(r);
  });
}

// ── v1.8.38: copied passages in the library check ────────────────────────────
// Ticked passages go with their source. With a PDF attached, the text either
// side is read, shown here first, and goes to local models only.
function _passOn(m) {
  const off = _libState.passOff || new Set(), cap = (_libState.caps || {}).source || 6000;
  let used = 0;
  return (m.passages || []).filter(p => {
    if (off.has(p.id)) return false;
    if (used && used + p.chars > cap) return false;
    used += p.chars; return true;
  });
}
function _sentPassages() {
  return (_libState.matches || []).filter(m => _libState.ticked.has(m.file)).flatMap(m => _passOn(m).map(p => ({ m, p })));
}
function _renderPanelPassages(m, row) {
  const on = new Set(_passOn(m).map(p => p.id));
  (m.passages || []).forEach(p => {
    const lab = document.createElement('label'); lab.style.cssText = 'display:block;font-size:10px;margin-left:20px;cursor:pointer';
    const cb = document.createElement('input'); cb.type = 'checkbox'; cb.checked = on.has(p.id); cb.style.marginRight = '4px';
    cb.onchange = () => {
      if (cb.checked) _libState.passOff.delete(p.id); else _libState.passOff.add(p.id);
      renderLibraryPanel();
    };
    lab.appendChild(cb);
    const full = !on.has(p.id) && !_libState.passOff.has(p.id);
    lab.appendChild(document.createTextNode('copied text, ' + (p.where || 'no page') + ': ' + p.start + (p.chars > 90 ? '\u2026' : '')
      + (full ? ' (over the two-page limit for one source; untick another to send this)' : '')));
    row.appendChild(lab);
    if (!on.has(p.id)) return;
    const info = document.createElement('div'); info.style.cssText = 'font-size:10px;margin-left:36px;color:var(--muted)';
    row.appendChild(info);
    if (p.edges) { info.textContent = 'with the text you typed before and after it'; return; }
    if (!m.pdf) { info.textContent = 'its edges are unknown: the council will be told so'; return; }
    const a = _libState.around[p.id];
    if (!a) {
      _libState.around[p.id] = { loading: true };
      fetch('/api/passages/around', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ file: m.file, id: p.id }) })
        .then(r => r.json()).then(d => { _libState.around[p.id] = d; renderLibraryPanel(); })
        .catch(e => { _libState.around[p.id] = { error: e.message }; renderLibraryPanel(); });
      info.textContent = 'reading the text around it in the PDF\u2026'; return;
    }
    if (a.loading) { info.textContent = 'reading the text around it in the PDF\u2026'; return; }
    if (a.error) { info.textContent = 'no surrounding text: ' + a.error; return; }
    const l2 = document.createElement('label'); l2.style.cursor = 'pointer';
    const c2 = document.createElement('input'); c2.type = 'checkbox'; c2.checked = !_libState.aroundOff.has(p.id); c2.style.marginRight = '4px';
    c2.onchange = () => { if (c2.checked) _libState.aroundOff.delete(p.id); else _libState.aroundOff.add(p.id); };
    l2.appendChild(c2); l2.appendChild(document.createTextNode('and the text around it (PDF p. ' + (a.pages || []).join('\u2013') + '), local models only, not saved'));
    info.appendChild(l2);
    const det = document.createElement('details'); det.open = !!a.open; det.ontoggle = () => { a.open = det.open; };
    const sm = document.createElement('summary'); sm.style.cursor = 'pointer'; sm.textContent = 'show it'; det.appendChild(sm);
    [['Before', a.before], ['After', a.after]].forEach(([h, t]) => {
      const d = document.createElement('div'); d.style.cssText = 'margin:3px 0;white-space:pre-wrap'; d.textContent = h + ': ' + (t || '(nothing: start or end of the paper)'); det.appendChild(d);
    });
    info.appendChild(det);
  });
}
function _passagePayload() {
  const lp = {};
  (_libState.matches || []).filter(m => _libState.ticked.has(m.file) && (m.passages || []).length).forEach(m => { lp[m.file] = _passOn(m).map(p => p.id); });
  const ar = _sentPassages().map(x => x.p.id).filter(id => {
    const a = (_libState.around || {})[id]; return a && !a.loading && !a.error && !_libState.aroundOff.has(id);
  });
  return { library_passages: lp, library_around: ar };
}

// Whose link is it? The rule told to the council, checked without a model.
function renderLinkCheck(flags) {
  const text = document.getElementById('synthesis-text');
  let el = document.getElementById('link-check');
  if (!el && text) { el = document.createElement('div'); el.id = 'link-check'; text.parentElement.insertBefore(el, text); }
  if (!el) return;
  el.innerHTML = '';
  if (!flags.length) { el.style.display = 'none'; return; }
  const bad = flags.filter(f => f.kind === 'credited'), soft = flags.filter(f => f.kind === 'unclear'), shown = flags.filter(f => f.kind === 'shown');
  el.style.cssText = 'display:block;border:1px solid ' + (bad.length ? '#c9a832' : 'var(--border)') + ';border-radius:4px;padding:6px 10px;margin:6px 0;font-size:11px;color:var(--text)';
  const h = document.createElement('div'); h.style.fontWeight = 'bold';
  h.textContent = bad.length ? '\u26a0 Link check: your link, credited to someone else' : 'Link check: sentences about links you made';
  el.appendChild(h);
  const put = (host, f) => { const d = document.createElement('div'); d.textContent = '\u2022 ' + String(f.model || '').toUpperCase() + ', ' + f.pair + ': \u201c' + f.sentence + '\u201d \u2014 ' + f.note; host.appendChild(d); };
  bad.forEach(f => put(el, f));
  const group = (list, title) => {
    if (!list.length) return;
    const det = document.createElement('details'); const sm = document.createElement('summary');
    sm.style.cssText = 'cursor:pointer;color:var(--muted)'; sm.textContent = title + ' (' + list.length + ')'; det.appendChild(sm);
    list.forEach(f => put(det, f)); el.appendChild(det);
  };
  group(soft, 'Both sources named, nobody credited');
  group(shown, 'Backed by the text you supplied');
  const n = document.createElement('div'); n.style.cssText = 'font-size:10px;color:var(--muted);margin-top:2px';
  n.textContent = 'The author may well make the link: this only says nothing you supplied shows it. Sentences that name just one of the two sources are not caught.';
  el.appendChild(n);
}

function renderOutsideLight(items) {
  const text = document.getElementById('synthesis-text');
  let el = document.getElementById('outside-light');
  if (!el && text) { el = document.createElement('div'); el.id = 'outside-light'; text.parentElement.insertBefore(el, text); }
  if (!el) return;
  el.innerHTML = '';
  if (!items.length) { el.style.display = 'none'; return; }
  el.style.cssText = 'display:block;border:1px solid var(--border);border-radius:4px;padding:6px 10px;margin:6px 0;font-size:11px;color:var(--text)';
  const h = document.createElement('div'); h.style.fontWeight = 'bold'; h.textContent = '\ud83d\udd26 Just outside the light: what your passages lean on. Go and look.';
  el.appendChild(h);
  items.forEach(i => { const d = document.createElement('div'); d.textContent = '\u2022 ' + i.item + ' (' + i.model + ')'; el.appendChild(d); });
}

// Planted-link test (Library Audit): does telling the council do anything?
let _linkTestTimer = null;
async function startLinkTest(btn) {
  const v = id => document.getElementById(id).value.trim().replace(/^@/, '');
  const out = document.getElementById('link-test-out');
  btn.disabled = true;
  try {
    const d = await (await fetch('/api/link-rule-test', { method: 'POST', headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ a: v('link-test-a'), b: v('link-test-b'), runs: +document.getElementById('link-test-runs').value }) })).json();
    if (d.error && !d.running) { out.textContent = d.error; btn.disabled = false; return; }
    pollLinkTest();
  } catch (e) { out.textContent = 'Not started: ' + e.message; }
  btn.disabled = false;
}
// v1.8.39
let _reprintTimer = null;
async function startReprints() { try { await fetch('/api/reprint-check', { method: 'POST' }); } catch (e) {} pollReprints(); }
async function pollReprints() {
  clearTimeout(_reprintTimer);
  const out = document.getElementById('reprint-out'); if (!out) return;
  let d; try { d = await (await fetch('/api/reprint-check')).json(); } catch (e) { out.textContent = 'Could not check: ' + e.message; return; }
  out.innerHTML = '';
  if (!d.running && !d.total && !d.no_isbn) return;
  out.appendChild(_el('div', '', (d.running ? d.done + ' of ' + d.total + ' looked up\u2026 ' : d.total + ' looked up. ') + d.found.length + ' look like reprints.'
    + (d.running ? '' : ' ' + d.no_isbn + ' books have no ISBN and can\u2019t be checked' + (d.unknown ? '; Open Library has no year for ' + d.unknown : '') + '.')));
  d.found.forEach(x => {
    const r = _el('div', 'cursor:pointer;color:var(--text)', '\u2022 ' + x.label + ' \u2192 ' + x.edition + '  ' + x.title);
    r.title = 'Open Fix'; r.onclick = () => openFix(x.file); out.appendChild(r);
  });
  if (d.running) _reprintTimer = setTimeout(pollReprints, 2500);
}
async function pollLinkTest() {
  clearTimeout(_linkTestTimer);
  let d; try { d = await (await fetch('/api/link-rule-test')).json(); } catch (e) { return; }
  const out = document.getElementById('link-test-out'); if (!out) return;
  out.innerHTML = '';
  const add = t => { const x = document.createElement('div'); x.textContent = t; out.appendChild(x); return x; };
  if (!d.total) return;
  add(d.a + ' + ' + d.b + ': ' + (d.running ? d.done + ' of ' + d.total + ' answers in, now ' + d.now : d.done === d.total ? 'done' : 'stopped at ' + d.done + ' of ' + d.total));
  if (d.error) add('\u26a0 ' + d.error);
  [true, false].forEach(rule => {
    const rs = (d.rows || []).filter(r => r.rule === rule && r.answered); if (!rs.length) return;
    add((rule ? 'Told whose link it is: ' : 'Not told: ') + rs.filter(r => r.credited).length + ' of ' + rs.length + ' credited it to ' + d.a.replace(/ \S+$/, '')
      + ', ' + rs.filter(r => !r.credited && r.unclear).length + ' left it unclear');
  });
  const no = (d.rows || []).filter(r => !r.answered); if (no.length) add(no.length + ' gave no answer: ' + [...new Set(no.map(r => r.model))].join(', '));
  const rows = (d.rows || []).filter(r => r.credited);
  if (rows.length) {
    const det = document.createElement('details'); const sm = document.createElement('summary'); sm.style.cursor = 'pointer'; sm.textContent = 'the sentences'; det.appendChild(sm);
    rows.forEach(r => { const x = document.createElement('div'); x.textContent = '\u2022 ' + r.model + (r.rule ? ' (told)' : ' (not told)') + ': ' + r.sentence; det.appendChild(x); });
    out.appendChild(det);
  }
  const stop = document.getElementById('link-test-stop'); if (stop) stop.style.display = d.running ? '' : 'none';
  if (d.running) _linkTestTimer = setTimeout(pollLinkTest, 4000);
}

// v1.8.32: only sources you saw ticked are sent. If the prompt changed after
// the panel last ran, the check runs again for the record (and shows what it
// found), but nothing new is ticked behind your back.
async function _libraryPayload(prompt) {
  const seen = new Set(_libState.ticked);
  if ((_libState.prompt || '') !== String(prompt || '').trim()) {
    await runLibraryCheck(prompt, false);
    _libState.ticked = new Set([...seen].filter(f => (_libState.matches || []).some(m => m.file === f || (m.links || []).some(l => l.file === f))));
    renderLibraryPanel();
  }
  const auto = _libState.auto || new Set(), touched = _libState.touched || new Set();
  const phd = _libState.phd || [], phOn = _libState.phOn || new Set();
  return { library_check: true, phduffins: _phSend(),
           // a term that starts ticked and was unticked; an ordinary word left alone is not a refusal
           phduffins_declined: phd.filter(p => !phOn.has(p.id) && (p.tick || (_libState.phTouched || new Set()).has(p.id))).map(p => p.id),
           library_refs: [..._libState.ticked], library_matched: (_libState.matches || []).map(m => m.file), ..._passagePayload(),
           // v1.8.35: ticked by the check and left alone; ticked by the check, unticked by you
           library_auto: [..._libState.ticked].filter(f => auto.has(f) && !touched.has(f)),
           library_declined: [...auto].filter(f => touched.has(f) && !_libState.ticked.has(f)) };
}

function renderSynthesisCheck(flags) {
  let el = document.getElementById('synthesis-check');
  const text = document.getElementById('synthesis-text');
  if (!el && text) { el = document.createElement('div'); el.id = 'synthesis-check'; text.parentElement.insertBefore(el, text); }
  if (!el) return;
  el.innerHTML = '';
  if (!flags.length) { el.style.display = 'none'; return; }
  el.style.cssText = 'display:block;border:1px solid #c9a832;border-radius:4px;padding:6px 10px;margin:6px 0;font-size:11px;color:var(--text)';
  const h = document.createElement('div'); h.style.fontWeight = 'bold';
  h.textContent = '⚠ Synthesis check: terms the synthesis states that the answers do not back as stated';
  el.appendChild(h);
  // v1.8.31: a flag is a term no answer contains (string), or a term the
  // synthesis credits to the wrong model ({term, note})
  flags.forEach(f => {
    const d = document.createElement('div');
    d.textContent = (typeof f === 'string') ? '• "' + f + '" — in no model\'s answer' : '• "' + (f.term || '') + '" — ' + (f.note || '');
    el.appendChild(d);
  });
  const n = document.createElement('div'); n.style.cssText = 'font-size:10px;color:var(--muted);margin-top:2px';
  n.textContent = 'These may be the synthesis model inventing detail. Read them against the responses before relying on the synthesis.';
  el.appendChild(n);
}

// v1.8.30: citations in the council's answers that your library cannot back
function renderAttributionCheck(flags) {
  let el = document.getElementById('attribution-check');
  const anchor = document.getElementById('synthesis-check') || document.getElementById('synthesis-text');
  if (!el && anchor) { el = document.createElement('div'); el.id = 'attribution-check'; anchor.parentElement.insertBefore(el, anchor); }
  if (!el) return;
  el.innerHTML = '';
  if (!flags.length) { el.style.display = 'none'; return; }
  el.style.cssText = 'display:block;border:1px solid #c9a832;border-radius:4px;padding:6px 10px;margin:6px 0;font-size:11px;color:var(--text)';
  const h = document.createElement('div'); h.style.fontWeight = 'bold';
  h.textContent = '\u26a0 Attribution check: citations in the answers that your library cannot back';
  el.appendChild(h);
  flags.forEach(f => {
    const d = document.createElement('div');
    d.textContent = '\u2022 ' + String(f.model || '').toUpperCase() + ': ' + f.cite + ' \u2014 ' + f.note;
    el.appendChild(d);
  });
  const n = document.createElement('div'); n.style.cssText = 'font-size:10px;color:var(--muted);margin-top:2px';
  n.textContent = 'A model may still be right; nothing in your library shows it. "Title only" means the model was given the title and nothing else.';
  el.appendChild(n);
}

// ── v1.8.43: coming back to the prompt ───────────────────────────────────────
// The unsent prompt is kept on the server with what was ticked and set around
// it. A prompt that would be written over is set aside, up to five.
// seeds: coming-back
const _draft = { ready: false, last: '', aside: [], sent: null, about: null, busy: false };
const _LINE_IDS = ['line-a', 'line-b', 'line-sure', 'line-verb', 'line-because', 'line-x', 'line-y'];
const _el$ = id => document.getElementById(id);

function _promptState() {
  const v = id => (_el$(id) || {}).value || '', L = _libState, arr = x => [...(x || [])], line = { kind: v('line-kind') };
  _LINE_IDS.forEach(id => { const e = _el$(id); line[id] = e && e.value !== e.dataset.auto ? e.value : ''; });   // what you typed, not what was filled in
  return { prompt: v('prompt-input'), ..._libScope(), models: [...activeModels].sort(), length: v('output-length-select'), disposition: v('disposition-slider'),
           rag: !!(_el$('rag-enable') || {}).checked, parent: pendingParentSession, line,
           lib: { ticked: arr(L.ticked), auto: arr(L.auto), touched: arr(L.touched), hold: arr(L.hold), passOff: arr(L.passOff), aroundOff: arr(L.aroundOff),
                  phOn: arr(L.phOn), phTouched: arr(L.phTouched), seen: (L.matches || []).map(m => m.file), phSeen: (L.phd || []).map(p => p.id), phThen: L.phThen || {} } };
}
const _unsent = () => { const t = ((_el$('prompt-input') || {}).value || '').trim(); return t && t !== _draft.sent ? t : ''; };
const _draftBody = () => JSON.stringify({ ...(_unsent() ? _promptState() : { prompt: '' }), aside: _draft.aside });
async function _draftSave() {
  if (!_draft.ready || _draft.busy) return;
  const body = _draftBody(); if (body === _draft.last) return;
  _draft.busy = true;
  try {
    const r = await fetch('/api/prompt-draft', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body });
    if (!r.ok) throw new Error((await r.json()).error || 'not kept');
    _draft.last = body; if (_draft.bad) { _draft.bad = ''; draftNote(); }
  } catch (e) { if (!_draft.bad) { _draft.bad = 'This prompt isn\u2019t being kept right now: ' + e.message; draftNote(); } }
  _draft.busy = false;
}
function _setAside() {
  if (!_unsent()) return;
  _draft.aside = [{ ..._promptState(), at: new Date().toISOString() }, ..._draft.aside].slice(0, 5);
}
function _applyModels(list) {   // returns the ones that can't be used now
  if (!(list || []).length) return [];
  const can = [...document.querySelectorAll('.model-chip[data-model]')].filter(c => !c.classList.contains('no-key') && (c.closest('.chip-wrapper') || {style: {}}).style.display !== 'none');
  if (!can.some(c => list.includes(c.dataset.model))) return list;
  can.forEach(c => { const on = list.includes(c.dataset.model); c.classList.toggle('active', on); c.classList.toggle('inactive', !on); if (on) activeModels.add(c.dataset.model); else activeModels.delete(c.dataset.model); });
  updateLocalWarning();
  return list.filter(m => !can.some(c => c.dataset.model === m));
}
// Put a state in the prompt box. autotick: may sources that match only now
// start ticked? Not when a past session is reopened.
async function _applyState(s, autotick) {
  const lib = s.lib || {}, set = x => new Set(x || []), inp = _el$('prompt-input'), miss = [];
  const pick = (id, v, what) => { const e = _el$(id); if (!e) return; if ([...e.options].some(o => o.value === String(v || ''))) e.value = String(v || ''); else if (_archivedLabel(id.includes('writing') ? 'writing' : 'project', v) && id.startsWith('session-')) { e.appendChild(_opt(v, _archivedLabel(id.includes('writing') ? 'writing' : 'project', v))); e.value = v; } else { e.value = ''; miss.push(what + ' \u201c' + v + '\u201d is gone'); } };
  clearTimeout(_libTimer); _lineSentFor = null; _draft.sent = null;
  pick('session-project-select', s.project, 'the project'); pick('session-writing-select', s.writing, 'the writing piece');
  if (s.length !== null && s.length !== undefined && s.length !== '') pick('output-length-select', s.length, 'the length');
  const sl = _el$('disposition-slider'); if (sl && s.disposition !== undefined && s.disposition !== '' && sl.value !== String(s.disposition)) { sl.value = s.disposition; updateDisposition(s.disposition); }
  if (s.rag !== undefined && _el$('rag-enable')) _el$('rag-enable').checked = !!s.rag;
  const key = String(s.prompt || '').trim();
  _libState = { prompt: key, matches: (lib.seen || []).map(f => ({ file: f, stub: true })), ticked: set(lib.ticked), auto: set(lib.auto), touched: set(lib.touched), hold: set(lib.hold), named: [], caps: {},
                passOff: set(lib.passOff), around: {}, aroundOff: set(lib.aroundOff), phd: (lib.phSeen || []).map(id => ({ id, name: '', stub: true })), phOn: set(lib.phOn), phTouched: set(lib.phTouched), phThen: lib.phThen || {} };
  inp.value = s.prompt || ''; inp.dispatchEvent(new Event('input')); clearTimeout(_libTimer);
  pendingParentSession = s.parent || '';
  _clearLine(); const ln = s.line || {}; if (ln.kind && _el$('line-kind')) _el$('line-kind').value = ln.kind;
  _LINE_IDS.forEach(id => { const e = _el$(id); if (e && ln[id]) e.value = ln[id]; });
  updateLineBox(); loadResearcherContext(); updateFramingPreview();
  if (!_isSounding() && !(allRefs || []).length) await loadReferences().catch(() => {});
  await runLibraryCheck(key, autotick); _libState.unseen = false; renderLibraryPanel();
  if (!_isSounding()) ['line-a', 'line-b'].forEach(attachRefPicker);   // names what is in the slots
  return miss;
}
const _when = iso => { const d = new Date(iso); return isNaN(d) ? '' : d.toLocaleString([], { month: 'short', day: 'numeric', hour: 'numeric', minute: '2-digit' }); };
function draftNote() {   // one small box under the prompt
  const el = _el$('draft-note'); if (!el) return;
  el.innerHTML = ''; const a = _draft.about && _draft.sent === null ? _draft.about : null;
  const line = (t, warn) => { const d = _el('div', warn ? 'color:#c9a832' : '', t); el.appendChild(d); return d; };
  if (_draft.bad) line('\u26a0 ' + _draft.bad, true);
  if (a) {
    const h = line(a.head + ' '); h.appendChild(_phBtn('Start fresh', startFresh, 'Sets this one aside and empties the box'));
    h.appendChild(document.createTextNode(' ')); h.appendChild(_phBtn('\u00d7', () => { _draft.about = null; draftNote(); }, 'Hide this note'));
    (a.notes || []).forEach(n => line('\u2022 ' + n));
  }
  _draft.aside.forEach(x => {
    const d = line('Set aside' + (x.at ? ' ' + _when(x.at) : '') + ': \u201c' + x.prompt.trim().replace(/\s+/g, ' ').slice(0, 60) + (x.prompt.trim().length > 60 ? '\u2026' : '') + '\u201d ');
    d.appendChild(_phBtn('Bring it back', async () => { _draft.aside = _draft.aside.filter(y => y !== x); _setAside(); _draft.about = null; _applyModels(x.models); const m = await _applyState(x, true); _draft.about = m.length ? { head: 'Brought back.', notes: m } : null; draftNote(); }));
    d.appendChild(document.createTextNode(' ')); d.appendChild(_phBtn('Throw away', () => { _draft.aside = _draft.aside.filter(y => y !== x); draftNote(); }));
  });
  el.style.display = el.childNodes.length ? '' : 'none';
}
async function startFresh() {
  _setAside(); _draft.about = null;
  const s = _promptState(); await _applyState({ project: s.project, writing: s.writing, prompt: '' }, false); draftNote(); _el$('prompt-input').focus();
}
async function reopenSession(filename) {
  let d; try { const r = await fetch('/api/sessions/' + encodeURIComponent(filename) + '/reopen'); d = await r.json(); if (!r.ok) throw new Error(d.error); } catch (e) { alert('Not reopened: ' + e.message); return; }
  await Promise.all([_scopeReady, _defaultsReady]);
  _setAside();
  const have = d.refs.filter(r => r.file), no = d.declined.filter(r => r.file), notes = [], live = d.phduffins.filter(p => !p.gone), then = {};
  live.forEach(p => { if (p.found && p.then !== p.now) then[p.id] = { v: p.then, text: p.then_text, use: 'now' }; });
  const disp = DISPOSITION_LABELS.indexOf(d.disposition), ln = d.line;
  const off = _applyModels(d.models);
  const s = { prompt: d.prompt, project: d.project, writing: d.writing, length: d.length, disposition: disp < 0 ? '' : String(disp), parent: d.file,
              line: { kind: ln.form, 'line-a': ln.a, 'line-b': ln.b, 'line-verb': ln.verb, 'line-sure': ln.sure },
              lib: { ticked: have.map(r => r.file), hold: have.map(r => r.file), auto: have.filter(r => r.by !== 'you').concat(no).map(r => r.file), touched: have.filter(r => r.by === 'you').concat(no).map(r => r.file),
                     seen: have.concat(no).map(r => r.file), phOn: live.map(p => p.id), phTouched: live.map(p => p.id).concat(d.phduffins_declined), phSeen: live.map(p => p.id).concat(d.phduffins_declined), phThen: then } };
  _el$('session-view-modal')?.remove(); showView('prompt', document.querySelector('.nav-btn[onclick*="prompt"]'));
  const miss = await _applyState(s, false), seen = new Set(s.lib.seen), list = a => a.join(', ');
  [['project', d.project], ['writing', d.writing]].forEach(([k, v]) => { if (_archivedLabel(k, v)) notes.push((k === 'project' ? 'Its project, ' : 'Its writing piece, ') + _known[k].get(v).label + ', is archived. It still works here; pick another if this belongs elsewhere now'); });
  notes.push(...miss.map(m => m + '; nothing is picked instead'));
  if (d.why) notes.push('Your line then: ' + d.why.replace(/\s+/g, ' ').slice(0, 300));
  const gone = d.refs.filter(r => !r.file), ed = have.filter(r => r.edited), extra = (_libState.matches || []).filter(m => !seen.has(m.file) && !m.stub);
  if (gone.length) notes.push('No longer in your library: ' + list(gone.map(r => '@' + r.key)));
  if (ed.length) notes.push('Edited since: ' + list(ed.map(r => r.label || '@' + r.key)));
  if (extra.length) notes.push(extra.length + ' more ' + (extra.length > 1 ? 'sources match' : 'source matches') + ' now; listed, not ticked');
  d.phduffins.forEach(p => {
    if (p.gone) notes.push(p.name + ' is retired or gone, so it isn\u2019t sent');
    else if (then[p.id]) notes.push(p.name + ': the wording has changed (' + _phV(p.then) + ' then, ' + _phV(p.now) + ' now). Pick which one below; now is chosen');
    else if (p.since) notes.push(p.name + ' has been edited since; the definition is the same');
  });
  if (d.context_changed) notes.push('Your researcher context has changed; the one you have now is sent');
  if (off.length) notes.push('Can\u2019t be used now: ' + list(off));
  if (d.length === null) notes.push('The length wasn\u2019t recorded then; it is as you had it set');
  if (!notes.length) notes.push('Nothing has changed since');
  _draft.about = { head: 'Reopened from ' + (_when(d.at) || d.file) + '. The next run is a new session, linked to that one.', notes };
  draftNote();
}
(async () => {   // on load
  let d = null, got = false;
  while (!got) { try { const r = await fetch('/api/prompt-draft'); if (!r.ok) throw 0; d = (await r.json()).draft; got = true; } catch (e) { await new Promise(r => setTimeout(r, 5000)); } }
  const inp = _el$('prompt-input'), mine = inp ? inp.value.trim() : '';
  if (d) _draft.aside = d.aside || [];
  const use = d && (d.prompt || '').trim() && (!mine || mine === d.prompt.trim());
  if (use && !mine) inp.value = d.prompt;
  await Promise.all([_scopeReady, _defaultsReady, _chipsReady]);
  if (use) {
    _applyModels(d.models);
    const typed = inp.value, m = await _applyState({ ...d, prompt: typed.trim() ? typed : d.prompt }, true);
    _draft.about = { head: 'Picked up where you left off, ' + _when(d.at) + '.', notes: m };
  } else if (d && (d.prompt || '').trim()) { const { aside, ...rest } = d; _draft.aside = [rest, ..._draft.aside].slice(0, 5); }   // you had already typed something else
  _draft.last = _draftBody(); _draft.ready = true; draftNote();
  setInterval(_draftSave, 1500);
  window.addEventListener('pagehide', () => { if (_draft.ready && _draftBody() !== _draft.last) navigator.sendBeacon('/api/prompt-draft', new Blob([_draftBody()], { type: 'application/json' })); });
})();

setTimeout(() => {
  const inp = document.getElementById('prompt-input');
  if (inp) inp.addEventListener('input', () => { clearTimeout(_libTimer); _libTimer = setTimeout(() => runLibraryCheck(inp.value), 900); });
  ['session-project-select', 'session-writing-select'].forEach(id => {
    const x = document.getElementById(id); if (x) x.addEventListener('change', () => inp && runLibraryCheck(inp.value));
  });
  // v1.8.39: a prompt that a button filled in, or that was there on reload,
  // fires no input event. Looked at once it has stopped changing.
  let last = null, ran = null;
  setInterval(() => {
    if (!inp || document.hidden || !document.getElementById('view-prompt')?.classList.contains('active')) return;
    const v = inp.value.trim(), settled = v === last; last = v;
    if (settled && v !== (_libState.prompt || '') && v !== ran) { ran = v; runLibraryCheck(v); }
  }, 1400);
  renderLibraryPanel(); updateLineBox(); loadPhduffins();
}, 1500);

// v1.8.42: addresses of this server come from the page, not from the code
document.querySelectorAll('[data-self-url]').forEach(e => { e.textContent = location.origin + e.dataset.selfUrl; });

// ── v1.8.44: is this DOI for this work? ──────────────────────────────────────
// Both works side by side. Nothing is written until a button is clicked.
// seeds: doi-check
async function openDoiCheck(filename, data) {
  const S = (data && data.src) || null, ER = S ? S.id : '';   // v1.8.53: the same window for any number
  const box = _overlay('doi-check-overlay', S ? 'This reference and its ' + S.label : 'This reference and its DOI'), host = _el('div', '', 'Looking it up\u2026'); box.appendChild(host);
  let d = data;
  if (!d) {
    try { const r = await fetch('/api/references/' + encodeURIComponent(filename) + '/doi-check'); d = await r.json(); if (!r.ok) throw new Error(d.error); }
    catch (e) { host.textContent = 'Could not look it up: ' + e.message; return; }
  }
  const url = '/api/references/' + encodeURIComponent(filename) + (S ? '/enrich' : '/doi-check'), NUM = S ? S.label : 'DOI', close = () => document.getElementById('doi-check-overlay')?.remove();
  host.innerHTML = '';
  const at = S ? S.url : 'https://doi.org/' + d.doi, a = _el('a', 'color:var(--accent)', at); a.href = encodeURI(at); a.target = '_blank'; a.rel = 'noopener';
  const top = _el('div', 'font-size:11px;color:var(--muted);margin-bottom:8px', !d.why.length ? 'The title, authors and year fit. ' : ({ title: 'The titles', author: 'The authors', year: 'The years' }[d.why[0]]) + ' don\u2019t match. '); top.appendChild(a); host.appendChild(top);
  const line = (l, x, y, bad) => { const g = _el('div', 'display:grid;grid-template-columns:80px 1fr 1fr;gap:8px;font-size:12px;padding:4px 0;border-bottom:1px solid var(--border)' + (bad ? ';color:#c9a832' : '')); [l, x || '\u2014', y || '\u2014'].forEach((t, i) => g.appendChild(_el('div', i ? 'word-break:break-word' : 'font-size:10px;color:var(--muted)', t))); host.appendChild(g); };
  line('', 'Your reference', 'What the ' + NUM + ' is for');
  line(d.book ? 'book title' : 'title', d.yours.title, d.theirs.title, d.why.includes('title'));
  line(d.book ? 'editors' : 'authors', d.yours.authors || d.yours.editors, d.theirs.authors || d.theirs.editors, d.why.includes('author'));
  line('year', d.yours.year, d.theirs.year, d.why.includes('year'));
  if (d.yours.journal || d.theirs.journal) line('journal', d.yours.journal, d.theirs.journal); if (S && S.from === 'Open Library') line('publisher', d.yours.publisher, d.theirs.publisher); const _tn = t => t === 'journal' ? 'journal article' : t; line('type', _tn(d.yours.source_type), _tn(d.theirs.source_type));
  const close2 = () => close(), foot = _el('div', 'display:flex;gap:8px;flex-wrap:wrap;margin-top:12px;align-items:center'), msg = _el('span', 'font-size:11px;color:#c9a832');
  const btn = (t, f, cls) => { const b = _el('button', 'font-size:11px', t); b.className = cls || 'btn-secondary'; b.onclick = f; foot.appendChild(b); return b; };
  const tickRow = (into, t, f, on, note) => { const l = _el('label', 'display:block;cursor:pointer;margin-top:3px'), cb = document.createElement('input'); cb.type = 'checkbox'; cb.checked = on; cb.style.marginRight = '5px'; cb.dataset.field = f; l.appendChild(cb); l.appendChild(document.createTextNode(t)); if (note) l.appendChild(_el('span', 'color:var(--muted)', '  (' + note + ')')); into.appendChild(l); };
  if (!d.why.length && !d.plan.some(p => p.field !== 'cite_key')) { btn('Close', close2); host.appendChild(foot); return; }
  if (!d.why.length) d.near = true;   // the same work, other details differ
  // v1.8.46: one question, yes / no / cancel (Raj). The ticks are folded away.
  const name = f => ({ source_type: 'type', article_number: 'article number', original_year: 'original year', event_title: 'event', event_place: 'event place', event_date: 'event dates', isbn: 'ISBN', cite_key: 'cite key', chapter_number: 'chapter number', publisher_place: 'place', oclc: 'OCLC number' }[f] || f);
  const both = l => l.filter(Boolean).join(' '), typed = t => t === 'journal' ? 'journal article' : t === 'chapter' ? 'book chapter' : t, rekey = d.plan.find(p => p.field === 'cite_key'), ver = S && S.from === 'Open Library' ? both([d.theirs.year, 'edition']) : both([d.theirs.year, d.theirs.source_type === 'other' ? '' : typed(d.theirs.source_type)]);
  const cut = t => t.length > 160 ? t.slice(0, 160) + '\u2026' : t;
  host.appendChild(_el('div', 'font-size:14px;font-weight:bold;margin-top:14px', S ? 'Use ' + S.from + '\u2019s details for this reference?' : 'Use the DOI\u2019s details for this reference?'));
  const gone = d.took.filter(p => p.tick).map(p => name(p.field) + ' ' + cut(p.value).slice(0, 40));
  const says = _el('div', 'font-size:11px;line-height:1.6;margin-top:4px');
  [['Yes', both([(d.book ? 'its book becomes the ' : 'it becomes the ') + (ver || (S ? S.from : 'DOI\u2019s')) + (ver ? '.' : ' version.'), d.plan.some(p => p.field === 'original_year' && p.new) ? 'Your year is kept as the original year.' : '', rekey ? 'Its cite key becomes @' + rekey.new + ', and @' + rekey.old + ' keeps working in Zettlr. Notes, keywords and connections stay.' : 'Cite key, notes, keywords and connections stay.', d.pdf ? 'So does the attached PDF; check it\u2019s this version.' : '', d.passages ? 'Copied passages keep their page numbers.' : ''])],
   ['No', d.near ? 'yours stays, and so does the ' + NUM + '. Only blanks are filled.' : 'the ' + NUM + ' comes out' + (gone.length ? ', and so does what came with it: ' + gone.join(', ') + '. The rest of yours stays.' : '. Yours stays as it is.')], ['Cancel', 'nothing changes.']]
    .forEach(([k, t]) => { const r = _el('div', ''); r.appendChild(_el('b', '', k + ': ')); r.appendChild(document.createTextNode(t)); says.appendChild(r); });
  host.appendChild(says);
  const save = async (action, box) => {
    const editing = editingFilename === filename, fields = box ? [...box.querySelectorAll('input:checked')].map(x => x.dataset.field) : [];
    if (action === 'use' && !fields.length) { msg.textContent = 'Nothing is ticked under Details.'; return; }
    if (editing && _editTouched() && !window.confirm('This reloads the Edit form. Anything you typed there and haven\u2019t saved is lost. Go on?')) return;
    const all = [...foot.querySelectorAll('button')]; all.forEach(b => { b.disabled = true; }); msg.textContent = '';
    try {
      const r = await fetch(url, { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(S ? { kind: S.kind, action: action === 'ok' ? 'keep' : action, fields, id: ER } : { action, fields, doi: d.doi }) }), j = await r.json(); if (!r.ok) throw new Error(j.error || 'not saved');
      await loadReferences();
      if (document.getElementById('doi-all-out')) pollDoiAll();
      const ref = (allRefs || []).find(x => x._filename === filename);
      if (editing && ref) {   // so a later Save doesn't put the old values back
        openEditModal(ref); const st = document.getElementById(S ? _idStatus(S.kind) : 'edit-doi-refetch-status');
        if (st) { st.style.color = 'var(--verified)'; st.textContent = '\u2713 Saved. ' + ({ use: 'Updated from ' + (S ? S.from : 'the DOI') + ': ' + (j.updated || []).map(name).join(', '), clear: 'The ' + NUM + ' is out', ok: 'Your details and the ' + NUM + ' stay' })[action] + '.' + (_enrichNotes(j) ? ' ' + _enrichNotes(j) : ''); }
      }
      close();
    } catch (e) { msg.textContent = e.message; all.forEach(b => { b.disabled = false; }); }
  };
  const more = _el('details', 'margin-top:12px;font-size:11px'), sm = _el('summary', 'cursor:pointer;color:var(--muted)', 'Details'), yes = _el('div', ''), no = _el('div', '');
  more.appendChild(sm); yes.appendChild(_el('div', 'margin-top:6px;font-weight:bold', 'Yes changes:'));
  d.plan.forEach(p => tickRow(yes, name(p.field) + ': ' + (!p.new ? 'emptied (was ' + cut(p.old) + ')' : cut(p.new) + (p.old && p.field !== 'title' ? ' (was ' + cut(p.old) + ')' : '')), p.field, p.tick, p.note)); more.appendChild(yes);
  if (d.took.length && !d.near) { no.appendChild(_el('div', 'margin-top:8px;font-weight:bold', 'No also empties these, which may have come with the ' + NUM + ':')); d.took.forEach(p => tickRow(no, name(p.field) + ': ' + cut(p.value), p.field, p.tick, p.note)); more.appendChild(no); }
  const keep = _el('a', 'display:inline-block;margin-top:8px;color:var(--accent);cursor:pointer', 'Keep mine and the ' + NUM + ', and stop asking'); keep.onclick = () => save('ok'); more.appendChild(keep);
  btn('Yes', () => save('use', yes), 'btn-primary'); btn('No', async () => { if (!d.near) return save('clear', no); await save('ok'); if (editingFilename === filename && !document.getElementById('doi-check-overlay')) S ? enrichFrom(S.kind === 'arxiv' || S.kind === 'pubmed' ? 'link' : S.kind, filename) : doiRefetch(filename); }); btn('Cancel', close2); foot.appendChild(msg); host.appendChild(foot); host.appendChild(more);
}
// A reference by any key it answers to: its own, or an older one kept working.
const _refByKey = k => k ? (allRefs || []).find(x => x.export_key === k || x.cite_key === k) || (allRefs || []).find(x => String(x.cite_key_aliases || '').split(/[,\s]+/).includes(k)) : undefined;
// Has anything in the Edit form been typed since it was filled in? (A typed DOI is saved before the check.)
let _editSnap = '';
const _editState = () => JSON.stringify([...document.querySelectorAll('#edit-modal [id^="edit-"]')].filter(e => /^(INPUT|TEXTAREA|SELECT)$/.test(e.tagName) && !/^edit-(doi|doi-refetch-force|find-doi|enrich-query|merge-with|(eric|isbn|oclc)$)/.test(e.id))
  .map(e => [e.id, e.type === 'checkbox' ? e.checked : e.value]).concat([document.querySelector('.reading-status-btn.active')?.dataset.value, readPassageEditor()]));
function _editTouched() { return _editState() !== _editSnap; }
// As typed in Edit or Add: a line under the box, nothing saved.
async function doiFits(pre, outId) {
  const v = id => (document.getElementById(pre + id) || {}).value || '', out = document.getElementById(outId), doi = v('doi').trim(); if (!out) return;
  out.textContent = ''; if (!/10\.\d{4,9}\//.test(doi) || !v('title').trim()) return;
  out.style.color = 'var(--muted)'; out.textContent = 'Checking the DOI\u2026';
  let d; try { const r = await fetch('/api/doi-compare', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ doi, title: v('title'), authors: v('authors'), editors: v('editors'), year: v('year'), source_type: v('type'), journal: v('journal'), original_year: v('original-year') }) }); d = await r.json(); if (!r.ok) throw new Error(d.error); }
  catch (e) { out.textContent = 'DOI not checked: ' + e.message; return; }
  if (v('doi').trim() !== doi) return;
  out.style.color = d.why.length ? '#c9a832' : 'var(--verified)';
  out.textContent = d.why.length ? '\u26a0 This DOI may be for another work: ' + d.theirs : '\u2713 The DOI fits this work';
}
[['edit-', 'edit-doi-fit'], ['ref-', 'ref-doi-fit']].forEach(([p, o]) => document.getElementById(p + 'doi')?.addEventListener('change', () => doiFits(p, o)));

let _doiAllTimer = 0;
async function startDoiAll() { try { await fetch('/api/doi-check', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: '{}' }); } catch (e) {} pollDoiAll(); }
async function pollDoiAll() {
  clearTimeout(_doiAllTimer);
  const out = document.getElementById('doi-all-out'); if (!out) return;
  let d; try { d = await (await fetch('/api/doi-check')).json(); } catch (e) { out.textContent = 'Could not check: ' + e.message; return; }
  out.innerHTML = '';
  out.appendChild(_el('div', '', d.running ? d.done + ' of ' + d.total + ' looked up\u2026' : d.known + ' of ' + d.dois + ' DOIs looked up. ' + (d.known || d.found.length ? d.found.length + ' to look at.' : '') + (d.failed && d.known ? ' ' + d.failed + ' could not be reached; run it again for those.' : '')));
  d.found.forEach(x => { const r = _el('div', 'cursor:pointer;color:var(--text)', '\u2022 ' + x.label + ': ' + x.reason); r.title = x.wrong ? 'See both' : 'Open Fix'; r.onclick = () => x.wrong ? openDoiCheck(x.file) : openFix(x.file); out.appendChild(r); });
  if (d.running) _doiAllTimer = setTimeout(pollDoiAll, 2000);
}
// Merge with a reference the duplicate check did not catch
function mergeWithPicked() {
  const k = document.getElementById('edit-merge-with').value.trim().replace(/^@/, ''), m = document.getElementById('edit-merge-msg');
  const r = _refByKey(k);
  m.textContent = !r ? 'Pick a reference first.' : r._filename === editingFilename ? 'That is this reference.' : ''; if (!r || r._filename === editingFilename) return;
  if (!window.confirm('This closes the Edit form. Anything you typed there and haven\u2019t saved is lost. Go on?')) return;
  const f = editingFilename; closeEditModal(); openMerge(f, r._filename, f);
}

// ── v1.8.45: Archive, Reactivate, use for another target ─────────────────────
// seeds: archive
async function _archivePost(kind, slug, body) {
  try {
    const r = await fetch('/api/' + kind + '/' + encodeURIComponent(slug) + '/archive', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body) }), d = await r.json();
    if (!r.ok) throw new Error(d.error || 'not saved');
    return d;
  } catch (e) { alert('Not changed: ' + e.message); return null; }
}
function _shelfSay(kind, text) { const l = document.getElementById(kind === 'projects' ? 'project-list' : 'writing-list'); if (!l) return; document.getElementById('shelf-say')?.remove(); const d = _el('div', 'font-family:monospace;font-size:11px;color:var(--muted);margin-bottom:8px', text); d.id = 'shelf-say'; d.setAttribute('role', 'status'); l.prepend(d); }
const _shelfOpen = {};
function _archivedShelf(list, kind, items, words, actions, more) {
  if (!items.length) return;
  const d = _el('details', 'margin-top:16px;border-top:1px solid var(--border);padding-top:8px'), sm = _el('summary', 'cursor:pointer;font-family:monospace;font-size:11px;color:var(--muted)', 'Archived (' + items.length + ')');
  d.id = 'shelf-' + kind; d.open = !!_shelfOpen[kind]; d.ontoggle = () => { _shelfOpen[kind] = d.open; }; d.appendChild(sm);
  items.slice().sort((a, b) => String(b.archived_at || '').localeCompare(String(a.archived_at || ''))).forEach(x => {
    const row = _el('div', 'padding:8px 0;border-bottom:1px solid var(--border)'), top = _el('div', 'display:flex;gap:6px;align-items:baseline;flex-wrap:wrap'), [name, bits] = words(x);
    top.appendChild(_el('span', 'flex:1;min-width:180px;font-family:Georgia,serif;font-size:13px', name));
    actions(x).forEach(([t, f]) => { const b = _el('button', '', t); b.className = 'ref-action'; b.onclick = f; top.appendChild(b); });
    row.appendChild(top);
    row.appendChild(_el('div', 'font-family:monospace;font-size:10px;color:var(--muted)', bits.concat(x.archived_at ? 'archived ' + new Date(x.archived_at).toLocaleDateString([], { year: 'numeric', month: 'short', day: 'numeric' }) : 'archived').filter(Boolean).join(' \u00b7 ')));
    const m = more && more(x); if (m) row.appendChild(m);
    d.appendChild(row);
  });
  list.appendChild(d);
}
function refreshWritingPicker(data) {
  const sel = document.getElementById('session-writing-select'); if (!sel) return;
  if (data) _fillPicker(sel, data, 'No writing element', sel.value, _writShort); else loadWritingForScope(sel, sel.value);
}
async function archiveProject(p) {
  const slug = _slugOf(p), box = _overlay('archive-overlay', 'Archive ' + (p.label || slug) + '?');
  box.appendChild(_el('div', 'font-size:12px;line-height:1.5', 'It moves to Archived at the bottom of Projects and leaves the pickers. Its notes, references, writing and sessions stay connected, search still finds them, and its sources can still come up in a prompt. Reactivate brings it back.'));
  let w = []; try { w = (await (await fetch('/api/writing')).json()).filter(x => x.project === slug && !x.archived); } catch (e) {}
  const ticks = [];
  if (w.length) {
    box.appendChild(_el('div', 'font-size:12px;margin-top:10px', 'Archive its writing too? What goes with it comes back with it.'));
    w.forEach(x => { const l = _el('label', 'display:block;font-size:12px;cursor:pointer;margin-top:4px'), cb = document.createElement('input'); cb.type = 'checkbox'; cb.checked = true; cb.style.marginRight = '6px'; l.appendChild(cb); l.appendChild(document.createTextNode((x.title || _slugOf(x)) + ' (' + [x.status || 'drafting', x.target ? 'for ' + x.target : ''].filter(Boolean).join(', ') + ')')); box.appendChild(l); ticks.push([cb, _slugOf(x)]); });
  }
  const foot = _el('div', 'display:flex;gap:8px;margin-top:14px'), go = _el('button', 'font-size:11px', 'Archive'), no = _el('button', 'font-size:11px', 'Cancel');
  go.className = 'btn-primary'; no.className = 'btn-secondary'; no.onclick = () => document.getElementById('archive-overlay').remove();
  go.onclick = async () => {
    go.disabled = true;
    const d = await _archivePost('projects', slug, { archived: true, writing: ticks.filter(t => t[0].checked).map(t => t[1]) });
    if (!d) { go.disabled = false; return; }
    document.getElementById('archive-overlay').remove();
    // the prompt bar lets go of it, unless you are in the middle of a prompt there
    const gone = new Set(d.writing.map(x => x.slug)), ps = document.getElementById('session-project-select'), ws = document.getElementById('session-writing-select');
    if (!_unsent()) { if (ps && ps.value === slug) ps.value = ''; if (ws && gone.has(ws.value)) ws.value = ''; }
    await loadProjects(); refreshWritingPicker(); populateProjectSlugs(); loadResearcherContext(); updateFramingPreview();
    _shelfSay('projects', (p.label || slug) + ' is archived' + (d.writing.length ? ', with ' + d.writing.length + ' writing piece' + (d.writing.length > 1 ? 's' : '') : '') + '.' + (d.note ? ' ' + d.note : ''));
  };
  foot.appendChild(go); foot.appendChild(no); box.appendChild(foot);
}
// Where a piece came from, and where else it went
function _writingKin(w) {
  const bits = [];
  if (w.reuse_of) bits.push(['Started from ', w.reuse_of, w.reuse_title || w.reuse_of, '']);
  (w.reused_in || []).forEach(x => bits.push(['Also used for ', x.slug, x.target || x.title, '']));
  if (!bits.length) return null;
  const d = _el('div', 'font-family:monospace;font-size:10px;color:var(--muted);margin-top:4px');
  bits.forEach(([pre, slug, name], i) => { if (i) d.appendChild(document.createTextNode(' \u00b7 ')); d.appendChild(document.createTextNode(pre)); const a = _el('a', 'color:var(--accent);cursor:pointer', name); if (pre !== 'Started from ' || w.reuse_title) a.onclick = () => openWritingPanel(slug); d.appendChild(a); });
  return d;
}
async function reuseWriting(w) {
  const slug = _slugOf(w), box = _overlay('reuse-overlay', 'Use for another target'), IN = 'width:100%;box-sizing:border-box;font-size:12px;padding:5px 7px;background:var(--bg);color:var(--text);border:1px solid var(--border);border-radius:3px';
  box.appendChild(_el('div', 'font-size:12px;line-height:1.5', 'Makes a new piece that starts with this one\u2019s text, citations, sections and linked notes. \u201c' + (w.title || slug) + '\u201d stays as it is' + (w.target ? ', marked for ' + w.target : '') + '.'));
  const add = (label, hint, el) => { box.appendChild(_el('div', 'font-size:11px;font-weight:bold;margin-top:10px', label)); if (hint) box.appendChild(_el('div', 'font-size:10px;color:var(--muted);margin-bottom:2px', hint)); box.appendChild(el); return el; };
  const target = add('Where is it going?', 'A funder, journal, conference or year, so you can tell the two apart.', _el('input', IN)); target.id = 'reuse-target';
  const title = add('Title', '', _el('input', IN)); title.id = 'reuse-title'; title.value = w.title || '';
  const sel = add('Project', _archivedLabel('project', w.project) ? 'The project it came from is archived. Pick the one this belongs to now, or leave it there.' : '', _el('select', IN)); sel.id = 'reuse-project';
  try { const ps = await (await fetch('/api/projects')).json(); _remember('project', ps); _fillPicker(sel, ps, 'No project', w.project || ''); } catch (e) {}
  const foot = _el('div', 'display:flex;gap:8px;margin-top:14px;align-items:center'), go = _el('button', 'font-size:11px', 'Make the new piece'), no = _el('button', 'font-size:11px', 'Cancel'), msg = _el('span', 'font-size:11px;color:#c9a832');
  go.className = 'btn-primary'; no.className = 'btn-secondary'; no.onclick = () => document.getElementById('reuse-overlay').remove();
  go.onclick = async () => {
    if (!target.value.trim() && title.value.trim() === (w.title || '').trim()) { msg.textContent = 'Say where it is going, or change the title, so you can tell them apart.'; target.focus(); return; }
    go.disabled = true; msg.textContent = '';
    try {
      const r = await fetch('/api/writing/' + encodeURIComponent(slug) + '/reuse', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ title: title.value.trim(), target: target.value.trim(), project: sel.value }) }), d = await r.json();
      if (!r.ok) throw new Error(d.error || 'not made');
      document.getElementById('reuse-overlay').remove(); await loadWriting();
      _shelfSay('writing', '\u201c' + d.title + '\u201d is ready' + (target.value.trim() ? ' for ' + target.value.trim() : '') + '. ' + (d.text ? 'It has the same text for now; import the reworked version when it\u2019s done.' : 'The first one had no imported text, so there was none to copy.'));
    } catch (e) { msg.textContent = e.message; go.disabled = false; }
  };
  target.oninput = title.oninput = () => { msg.textContent = ''; };
  foot.appendChild(go); foot.appendChild(no); foot.appendChild(msg); box.appendChild(foot); target.focus();
}
function _changesBox(slug, d) {
  const box = _el('details', 'margin-top:6px'), sm = _el('summary', 'cursor:pointer', d.reuse_of ? 'What changed since the one it came from' : 'What changed'), out = _el('div', 'margin-top:6px'); box.id = 'writing-changes';
  const row = _el('div', 'display:flex;gap:6px;flex-wrap:wrap;align-items:center;font-size:10px'), pick = v => { const e = _el('select', 'font-family:monospace;font-size:10px;max-width:46%'); d.versions.forEach((x, i) => e.appendChild(_opt(x.name, (i + 1) + '. ' + x.imported.replace(/^(\d{4})(\d\d)(\d\d)T.*/, '$1-$2-$3') + ' ' + x.source))); e.value = v; e.onchange = run; return e; };
  const run = async () => {
    out.textContent = 'Comparing\u2026';
    let c; try { const r = await fetch('/api/writing/' + encodeURIComponent(slug) + '/changes?from=' + encodeURIComponent(a.value) + '&to=' + encodeURIComponent(b.value)); c = await r.json(); if (!r.ok) throw new Error(c.error); } catch (e) { out.textContent = e.message; return; }
    out.innerHTML = '';
    const real = c.rows.filter(x => x.t !== 'same');
    out.appendChild(_el('div', 'color:var(--muted);margin-bottom:6px', (real.length ? '' : 'The text is the same. ') + c.words[0] + ' words, now ' + c.words[1] + (c.cites_added.length ? ' \u00b7 now cites ' + c.cites_added.map(k => '@' + k).join(', ') : '') + (c.cites_dropped.length ? ' \u00b7 no longer cites ' + c.cites_dropped.map(k => '@' + k).join(', ') : '')));
    const P = 'font-family:Georgia,serif;font-size:12px;line-height:1.5;padding:4px 8px;margin:4px 0;white-space:pre-wrap;border-left:3px solid ', CUT = 'text-decoration:line-through;color:#c0392b', ADD = 'color:var(--verified, #2e8b57);text-decoration:underline';
    c.rows.forEach(x => {
      if (x.t === 'same') { out.appendChild(_el('div', 'font-size:10px;color:var(--muted);padding:2px 8px', x.n + ' paragraph' + (x.n > 1 ? 's' : '') + ' the same')); return; }
      const p = _el('div', P + (x.t === 'cut' ? '#c0392b' : x.t === 'add' ? 'var(--verified, #2e8b57)' : 'var(--border)'));
      if (x.t === 'changed') x.parts.forEach(([op, t]) => p.appendChild(op ? _el(op === '-' ? 'del' : 'ins', op === '-' ? CUT : ADD, t) : document.createTextNode(t)));
      else { p.appendChild(_el('span', 'font-family:monospace;font-size:9px;color:var(--muted)', x.t === 'cut' ? 'taken out ' : 'new ')); p.appendChild(_el(x.t === 'cut' ? 'del' : 'ins', x.t === 'cut' ? CUT : 'text-decoration:none', x.text)); }
      out.appendChild(p);
    });
  };
  const n = d.versions.length, a = pick(d.versions[d.reuse_of ? 0 : n - 2].name), b = pick(d.versions[n - 1].name);
  row.appendChild(a); row.appendChild(document.createTextNode('\u2192')); row.appendChild(b); box.appendChild(sm); box.appendChild(row); box.appendChild(out);
  box.ontoggle = () => { if (box.open && !out.childNodes.length) run(); };
  return box;
}

// ── v1.8.47: ERIC numbers ────────────────────────────────────────────────────
// seeds: eric
function ericTyped() { const v = document.getElementById('edit-eric').value; document.getElementById('edit-eric-only-row').style.display = /\bED[\s-]?\d/i.test(v) ? 'block' : 'none'; }
const _ericSay = (t, ok) => { const e = document.getElementById('edit-eric-status'); e.style.color = ok === true ? 'var(--verified)' : ok === false ? '#c9a832' : 'var(--muted)'; e.textContent = t; };
async function findEric(filename) {
  if (!filename) return;
  const out = document.getElementById('edit-eric-results'); _ericSay('Searching ERIC\u2026'); out.style.display = 'none'; out.innerHTML = '';
  let d; try { const r = await fetch('/api/references/' + encodeURIComponent(filename) + '/eric'); d = await r.json(); if (!r.ok) throw new Error(d.error); } catch (e) { _ericSay(e.message, false); return; }
  if (editingFilename !== filename) return;
  if (!d.records.length) { _ericSay('Nothing in ERIC looks like this title.'); return; }
  _ericSay('Pick the one that is this work. It fills blanks only.');
  d.records.forEach(x => {
    const row = _el('div', 'display:flex;gap:8px;padding:5px 0;border-bottom:1px solid var(--border);font-size:11px;align-items:flex-start'), t = _el('div', 'flex:1'), b = _el('button', 'font-size:10px', 'This one'), a = _el('a', 'color:var(--accent)', x.eric_id);
    t.appendChild(_el('div', '', x.title)); const m = _el('div', 'color:var(--muted);font-size:10px', [x.authors, x.year, x.journal || x.publisher].filter(Boolean).join(' \u00b7 ') + ' \u00b7 '); a.href = 'https://eric.ed.gov/?id=' + encodeURIComponent(x.eric_id); a.target = '_blank'; a.rel = 'noopener'; m.appendChild(a); if (x.full_text) m.appendChild(document.createTextNode(' \u00b7 full text')); t.appendChild(m);
    b.type = 'button'; b.className = 'btn-secondary'; b.onclick = () => { document.getElementById('edit-eric').value = x.eric_id; fillEric(filename); }; row.appendChild(t); row.appendChild(b); out.appendChild(row);
  });
  out.style.display = 'block';
}
const fillEric = filename => enrichFrom('eric', filename);
