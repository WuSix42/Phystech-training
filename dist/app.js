(() => {
  'use strict';

  const STORAGE_PROGRESS = 'phystech_progress_v1';
  const STORAGE_VARIANT = 'phystech_last_variant_v1';
  const STORAGE_GIST = 'phystech_gist_v1';
  const STORAGE_TIMER = 'phystech_timer_v1';
  const STORAGE_THEME = 'phystech_theme_v1';
  const STORAGE_INVERT_DIAGRAMS = 'phystech_invert_diagrams_v1';
  const GIST_FILENAME = 'phystech-progress.json';
  const PAGE_SIZE = 25;
  const FOUR_HOURS = 4 * 3600;

  // KaTeX HTML caches keyed by problem ID
  const statementMathCache = new Map();
  const solutionMathCache = new Map();
  const clonesMathCache = new Map();

  const state = {
    problems: [],
    byId: new Map(),
    topics: [], // [{ name, total, subtopics: [{ name, total }] }]
    mode: 'catalog',
    progress: {
      solved: {},
      favorites: {},
      notes: {},
      updatedAt: null
    },
    filters: {
      topic: null,
      subtopic: null,
      search: '',
      status: 'all',
      diffMin: 1,
      diffMax: 10,
      yearMin: null,
      yearMax: null
    },
    filteredProblems: [],
    renderedCount: 0,
    catalogLimit: PAGE_SIZE,
    expandedTopics: new Set(),
    lastVariant: null, // { ids: [], config: {}, createdAt }
    gist: { token: '', gistId: '', lastSyncedAt: null },
    timer: { remaining: FOUR_HOURS, running: false, lastTick: null }
  };

  let syncDebounceTimer = null;
  let filterDebounceTimer = null;
  let timerInterval = null;

  // --- Helpers ---
  const $ = (sel) => document.querySelector(sel);
  const $$ = (sel) => Array.from(document.querySelectorAll(sel));

  function escapeHtml(str) {
    return String(str ?? '')
      .replace(/&/g, '&amp;')
      .replace(/</g, '&lt;')
      .replace(/>/g, '&gt;')
      .replace(/"/g, '&quot;');
  }

  function showToast(msg) {
    const box = $('#toast-container');
    const el = document.createElement('div');
    el.className = 'toast';
    el.textContent = msg;
    box.appendChild(el);
    setTimeout(() => el.remove(), 3500);
  }

  const KATEX_OPTS = {
    delimiters: [
      { left: '$$', right: '$$', display: true },
      { left: '$', right: '$', display: false },
      { left: '\\[', right: '\\]', display: true },
      { left: '\\(', right: '\\)', display: false }
    ],
    throwOnError: false,
    macros: {
      '\\tg': '\\operatorname{tg}',
      '\\ctg': '\\operatorname{ctg}',
      '\\arctg': '\\operatorname{arctg}',
      '\\arcctg': '\\operatorname{arcctg}',
      '\\cosec': '\\operatorname{cosec}',
      '\\sign': '\\operatorname{sign}'
    }
  };

  function renderMathWithCache(el, cacheMap, cacheKey) {
    if (!el) return;
    if (cacheMap && cacheMap.has(cacheKey)) {
      el.innerHTML = cacheMap.get(cacheKey);
      return;
    }
    if (typeof window.renderMathInElement !== 'function') {
      window.addEventListener('load', () => renderMathWithCache(el, cacheMap, cacheKey), { once: true });
      return;
    }
    try {
      window.renderMathInElement(el, KATEX_OPTS);
      if (cacheMap && cacheKey) {
        cacheMap.set(cacheKey, el.innerHTML);
      }
    } catch (err) {
      console.warn('KaTeX render warning:', err);
    }
  }

  function getDiffClass(d) {
    if (d <= 3) return 'diff-easy';
    if (d <= 6) return 'diff-med';
    if (d <= 8) return 'diff-hard';
    return 'diff-olymp';
  }

  function renderStarSvg(active) {
    return `<svg width="17" height="17" viewBox="0 0 24 24" fill="${active ? 'currentColor' : 'none'}" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><polygon points="12 2 15.09 8.26 22 9.27 17 14.14 18.18 21.02 12 17.77 5.82 21.02 7 14.14 2 9.27 8.91 8.26 12 2"/></svg>`;
  }

  // --- Theme & UI Preferences ---
  function applyTheme(theme) {
    const t = theme === 'dark' ? 'dark' : 'light';
    document.documentElement.setAttribute('data-theme', t);
    const meta = $('#theme-color-meta');
    if (meta) meta.setAttribute('content', t === 'dark' ? '#0f1117' : '#f5f7fb');
    const btn = $('#theme-toggle-btn');
    if (btn) {
      const label = t === 'dark' ? 'Включить светлую тему' : 'Включить тёмную тему';
      btn.setAttribute('aria-label', label);
      btn.setAttribute('title', label);
    }
  }

  function initTheme() {
    let saved = null;
    try { saved = localStorage.getItem(STORAGE_THEME); } catch {}
    const mql = window.matchMedia ? window.matchMedia('(prefers-color-scheme: dark)') : null;
    const initial = (saved === 'dark' || saved === 'light') ? saved : (mql && mql.matches ? 'dark' : 'light');
    applyTheme(initial);

    if (mql && typeof mql.addEventListener === 'function') {
      mql.addEventListener('change', (e) => {
        try {
          if (!localStorage.getItem(STORAGE_THEME)) {
            applyTheme(e.matches ? 'dark' : 'light');
          }
        } catch {}
      });
    }

    let inv = false;
    try { inv = localStorage.getItem(STORAGE_INVERT_DIAGRAMS) === '1'; } catch {}
    const invToggle = $('#invert-diagrams-toggle');
    if (invToggle) {
      invToggle.checked = inv;
      document.documentElement.toggleAttribute('data-invert-diagrams', inv);
    }
  }

  function syncHeaderHeightVar() {
    const hdr = $('.app-header');
    if (!hdr) return;
    const update = () => {
      document.documentElement.style.setProperty('--header-h', `${Math.ceil(hdr.getBoundingClientRect().height)}px`);
    };
    update();
    if (typeof ResizeObserver === 'function') {
      new ResizeObserver(update).observe(hdr);
    }
  }

  // --- Persistence ---
  function loadLocalState() {
    try {
      const p = JSON.parse(localStorage.getItem(STORAGE_PROGRESS) || 'null');
      if (p && typeof p === 'object') {
        state.progress = {
          solved: p.solved || {},
          favorites: p.favorites || {},
          notes: p.notes || {},
          updatedAt: p.updatedAt || null
        };
      }
    } catch {}

    try {
      const v = JSON.parse(localStorage.getItem(STORAGE_VARIANT) || 'null');
      if (v && Array.isArray(v.ids)) {
        state.lastVariant = v;
      }
    } catch {}

    try {
      const g = JSON.parse(localStorage.getItem(STORAGE_GIST) || 'null');
      if (g && typeof g === 'object') {
        state.gist = { token: g.token || '', gistId: g.gistId || '', lastSyncedAt: g.lastSyncedAt || null };
      }
    } catch {}

    try {
      const t = JSON.parse(localStorage.getItem(STORAGE_TIMER) || 'null');
      if (t && typeof t.remaining === 'number') {
        state.timer = t;
        if (state.timer.running && state.timer.lastTick) {
          const elapsed = Math.floor((Date.now() - state.timer.lastTick) / 1000);
          state.timer.remaining = Math.max(0, state.timer.remaining - elapsed);
          state.timer.lastTick = Date.now();
          if (state.timer.remaining === 0) state.timer.running = false;
        }
      }
    } catch {}
  }

  function saveProgress(triggerSync = true) {
    state.progress.updatedAt = new Date().toISOString();
    localStorage.setItem(STORAGE_PROGRESS, JSON.stringify(state.progress));
    if (triggerSync && state.gist.token && state.gist.gistId) {
      scheduleAutoSync();
    }
  }

  function saveVariant() {
    if (state.lastVariant) {
      localStorage.setItem(STORAGE_VARIANT, JSON.stringify(state.lastVariant));
    } else {
      localStorage.removeItem(STORAGE_VARIANT);
    }
  }

  function saveGistConfig() {
    localStorage.setItem(STORAGE_GIST, JSON.stringify(state.gist));
    updateSyncIndicator();
  }

  function saveTimer() {
    localStorage.setItem(STORAGE_TIMER, JSON.stringify(state.timer));
  }

  // --- Data Indexing ---
  function buildTopicIndex() {
    const topicMap = new Map();
    for (const p of state.problems) {
      // Pre-compute lowercase search index once for instant synchronous filtering
      p._searchText = [
        p.year,
        p.variant,
        p.id,
        p.topic,
        p.subtopic,
        p.statement,
        p.solution,
        p.answer
      ].filter(Boolean).join(' ').toLowerCase();

      state.byId.set(p.id, p);
      if (!topicMap.has(p.topic)) {
        topicMap.set(p.topic, { name: p.topic, total: 0, subMap: new Map() });
      }
      const tObj = topicMap.get(p.topic);
      tObj.total += 1;
      tObj.subMap.set(p.subtopic, (tObj.subMap.get(p.subtopic) || 0) + 1);
    }

    state.topics = Array.from(topicMap.values())
      .sort((a, b) => b.total - a.total)
      .map((t) => ({
        name: t.name,
        total: t.total,
        subtopics: Array.from(t.subMap.entries())
          .sort((a, b) => b[1] - a[1])
          .map(([name, total]) => ({ name, total }))
      }));
  }

  // --- Mode Switching ---
  function updateBottomNavActive() {
    const sidebarOpen = $('#topic-sidebar')?.classList.contains('open');
    $('#bnav-catalog')?.classList.toggle('active', state.mode === 'catalog' && !sidebarOpen);
    $('#bnav-topics')?.classList.toggle('active', Boolean(sidebarOpen));
    $('#bnav-builder')?.classList.toggle('active', state.mode === 'builder' && !sidebarOpen);
  }

  function updateActiveFiltersUI() {
    const { topic, subtopic, status, diffMin, diffMax, yearMin, yearMax } = state.filters;
    let count = 0;
    if (status !== 'all') count++;
    if (diffMin > 1 || diffMax < 10) count++;
    if (yearMin !== null || yearMax !== null) count++;

    const badge = $('#active-filters-badge');
    if (badge) {
      badge.textContent = String(count);
      badge.hidden = count === 0;
    }

    const topicChip = $('#active-topic-chip');
    const topicLabel = $('#active-topic-label');
    if (topicChip && topicLabel) {
      if (topic) {
        topicLabel.textContent = subtopic ? `${topic} → ${subtopic}` : topic;
        topicChip.hidden = false;
      } else {
        topicChip.hidden = true;
      }
    }

    $$('.year-presets .chip').forEach((chip) => {
      const cMin = chip.dataset.ymin ? parseInt(chip.dataset.ymin, 10) : null;
      const cMax = chip.dataset.ymax ? parseInt(chip.dataset.ymax, 10) : null;
      chip.classList.toggle('active', cMin === yearMin && cMax === yearMax);
    });
  }

  function setMode(mode) {
    const modeChanged = state.mode !== mode;
    state.mode = mode;
    closeMobileSidebar();
    const isCat = mode === 'catalog';
    $('#catalog-view').hidden = !isCat;
    $('#builder-view').hidden = isCat;
    $('#tab-catalog').classList.toggle('active', isCat);
    $('#tab-catalog').setAttribute('aria-selected', String(isCat));
    $('#tab-builder').classList.toggle('active', !isCat);
    $('#tab-builder').setAttribute('aria-selected', String(!isCat));
    $('#mobile-menu-btn').style.visibility = isCat ? 'visible' : 'hidden';
    updateBottomNavActive();

    if (modeChanged) {
      window.scrollTo({ top: 0, behavior: 'instant' });
    }

    if (!isCat) {
      updateBuilderAvailableHint();
      if (state.lastVariant) renderVariant();
    } else {
      renderTopicTree();
      applyCatalogFilters(false);
    }
  }

  // --- Topic Tree (Catalog Sidebar) ---
  function renderTopicTree() {
    const totalAll = state.problems.length;
    const solvedAll = state.problems.reduce((acc, p) => acc + (state.progress.solved[p.id] ? 1 : 0), 0);

    $('#global-progress-text').textContent = `Решено: ${solvedAll} / ${totalAll}`;
    const pct = totalAll ? Math.round((solvedAll / totalAll) * 100) : 0;
    $('#global-progress-fill').style.width = `${pct}%`;

    const hdrText = $('#header-progress-text');
    const hdrFill = $('#header-progress-fill');
    if (hdrText) hdrText.textContent = `${solvedAll}/${totalAll}`;
    if (hdrFill) hdrFill.style.width = `${pct}%`;

    const container = $('#topic-tree');
    const frag = document.createDocumentFragment();

    const allBtn = document.createElement('button');
    allBtn.className = `topic-node-btn ${!state.filters.topic ? 'active' : ''}`;
    allBtn.innerHTML = `
      <span class="topic-title-wrap"><span class="topic-name">Все темы</span></span>
      <span class="topic-counter">${solvedAll} / ${totalAll}</span>
    `;
    allBtn.addEventListener('click', () => {
      state.filters.topic = null;
      state.filters.subtopic = null;
      closeMobileSidebar();
      renderTopicTree();
      applyCatalogFilters(true);
    });
    frag.appendChild(allBtn);

    for (const t of state.topics) {
      const tSolved = state.problems.reduce(
        (acc, p) => acc + (p.topic === t.name && state.progress.solved[p.id] ? 1 : 0),
        0
      );
      const isActiveTopic = state.filters.topic === t.name && !state.filters.subtopic;
      const isExpanded = state.expandedTopics.has(t.name) || state.filters.topic === t.name;

      const wrap = document.createElement('div');
      const btn = document.createElement('button');
      btn.className = `topic-node-btn ${isActiveTopic ? 'active' : ''}`;
      btn.innerHTML = `
        <span class="topic-title-wrap">
          <span>${isExpanded ? '▾' : '▸'}</span>
          <span class="topic-name" title="${escapeHtml(t.name)}">${escapeHtml(t.name)}</span>
        </span>
        <span class="topic-counter">${tSolved} / ${t.total}</span>
      `;
      btn.addEventListener('click', () => {
        if (state.filters.topic === t.name && !state.filters.subtopic) {
          if (state.expandedTopics.has(t.name)) state.expandedTopics.delete(t.name);
          else state.expandedTopics.add(t.name);
        } else {
          state.filters.topic = t.name;
          state.filters.subtopic = null;
          state.expandedTopics.add(t.name);
          closeMobileSidebar();
          applyCatalogFilters(true);
        }
        renderTopicTree();
      });
      wrap.appendChild(btn);

      if (isExpanded) {
        const subList = document.createElement('div');
        subList.className = 'subtopic-list';
        for (const s of t.subtopics) {
          const sSolved = state.problems.reduce(
            (acc, p) => acc + (p.topic === t.name && p.subtopic === s.name && state.progress.solved[p.id] ? 1 : 0),
            0
          );
          const sActive = state.filters.topic === t.name && state.filters.subtopic === s.name;
          const sBtn = document.createElement('button');
          sBtn.className = `topic-node-btn subtopic-btn ${sActive ? 'active' : ''}`;
          sBtn.innerHTML = `
            <span class="topic-name" title="${escapeHtml(s.name)}">${escapeHtml(s.name)}</span>
            <span class="topic-counter">${sSolved} / ${s.total}</span>
          `;
          sBtn.addEventListener('click', () => {
            state.filters.topic = t.name;
            state.filters.subtopic = s.name;
            closeMobileSidebar();
            renderTopicTree();
            applyCatalogFilters(true);
          });
          subList.appendChild(sBtn);
        }
        wrap.appendChild(subList);
      }

      frag.appendChild(wrap);
    }

    container.innerHTML = '';
    container.appendChild(frag);
  }

  function openMobileSidebar() {
    $('#topic-sidebar').classList.add('open');
    $('#sidebar-backdrop').classList.add('open');
    updateBottomNavActive();
  }

  function closeMobileSidebar() {
    $('#topic-sidebar').classList.remove('open');
    $('#sidebar-backdrop').classList.remove('open');
    updateBottomNavActive();
  }

  // --- Catalog Filtering (Synchronous & Pre-indexed) ---
  function applyCatalogFilters(resetPage = true) {
    if (resetPage) {
      state.catalogLimit = PAGE_SIZE;
    }

    const rawQuery = state.filters.search.trim().toLowerCase();
    const tokens = rawQuery ? rawQuery.split(/\s+/).filter(Boolean) : [];
    const { topic, subtopic, status, diffMin, diffMax, yearMin, yearMax } = state.filters;

    state.filteredProblems = state.problems.filter((p) => {
      if (topic && p.topic !== topic) return false;
      if (subtopic && p.subtopic !== subtopic) return false;

      const isSolved = Boolean(state.progress.solved[p.id]);
      const isFav = Boolean(state.progress.favorites[p.id]);
      if (status === 'solved' && !isSolved) return false;
      if (status === 'unsolved' && isSolved) return false;
      if (status === 'favorite' && !isFav) return false;

      const d = p.difficulty || 5;
      if (diffMin && d < diffMin) return false;
      if (diffMax && d > diffMax) return false;

      if (yearMin && (!p.year || p.year < yearMin)) return false;
      if (yearMax && (!p.year || p.year > yearMax)) return false;

      if (tokens.length > 0) {
        for (let i = 0; i < tokens.length; i++) {
          if (!p._searchText.includes(tokens[i])) return false;
        }
      }

      return true;
    });

    $('#results-count').textContent = `Найдено: ${state.filteredProblems.length} задач`;
    updateActiveFiltersUI();
    renderCatalogList(true);
  }

  function scheduleCatalogFilter(resetPage = true) {
    clearTimeout(filterDebounceTimer);
    filterDebounceTimer = setTimeout(() => applyCatalogFilters(resetPage), 250);
  }

  function renderCatalogList(clearFirst = true) {
    const listEl = $('#catalog-list');
    if (clearFirst) {
      listEl.innerHTML = '';
      state.renderedCount = 0;
    }

    if (state.filteredProblems.length === 0) {
      listEl.innerHTML = '<div class="card" style="padding:24px;text-align:center;color:var(--text-muted)">По заданным фильтрам задачи не найдены.</div>';
      $('#catalog-pagination').hidden = true;
      return;
    }

    const targetEnd = Math.min(state.catalogLimit, state.filteredProblems.length);
    if (targetEnd > state.renderedCount) {
      const frag = document.createDocumentFragment();
      for (let i = state.renderedCount; i < targetEnd; i++) {
        frag.appendChild(createProblemCard(state.filteredProblems[i], { isVariant: false }));
      }
      listEl.appendChild(frag);
      state.renderedCount = targetEnd;
    }

    const hasMore = state.filteredProblems.length > state.renderedCount;
    $('#catalog-pagination').hidden = !hasMore;
    if (hasMore) {
      const rem = state.filteredProblems.length - state.renderedCount;
      $('#load-more-btn').textContent = `Показать ещё ${Math.min(PAGE_SIZE, rem)} (осталось ${rem})`;
    }
  }

  // --- Problem Card Builder ---
  function renderImagesHtml(imgs) {
    if (!imgs || !imgs.length) return '';
    return `<div class="problem-images">${imgs.map((src) => `<img src="${escapeHtml(src)}" alt="Чертёж к задаче" loading="lazy">`).join('')}</div>`;
  }

  function bindImageLightboxes(root) {
    root.querySelectorAll('.problem-images img').forEach((img) => {
      if (img.dataset.lbBound) return;
      img.dataset.lbBound = '1';
      img.addEventListener('click', () => openLightbox(img.src));
    });
  }

  function createProblemCard(p, opts = {}) {
    const { isVariant = false, variantIndex = 0, onReplace = null } = opts;
    const isSolved = Boolean(state.progress.solved[p.id]);
    const isFav = Boolean(state.progress.favorites[p.id]);
    const noteVal = state.progress.notes[p.id] || '';

    const card = document.createElement('article');
    card.className = `problem-card card ${isSolved ? 'is-solved' : ''}`;
    card.dataset.id = p.id;

    // Meta badges
    const metaParts = [];
    if (isVariant) {
      metaParts.push(`<span class="meta-badge" style="background:var(--primary);color:#fff">Задача ${variantIndex + 1}</span>`);
    }
    if (p.year) metaParts.push(`<span class="meta-badge meta-year">${p.year}</span>`);
    if (p.grade) metaParts.push(`<span class="meta-badge">${p.grade} кл.</span>`);
    if (p.variant) metaParts.push(`<span class="meta-badge">${escapeHtml(p.variant)}</span>`);
    if (p.problem_number != null) metaParts.push(`<span class="meta-badge">№ ${p.problem_number}</span>`);
    if (p.points != null) metaParts.push(`<span class="meta-badge">${p.points} б.</span>`);

    const d = p.difficulty || 5;
    metaParts.push(`<span class="diff-badge ${getDiffClass(d)}">Сложность ${d}/10</span>`);

    const replaceBtnHtml = isVariant
      ? `<button class="btn btn-outline btn-sm replace-btn" title="Заменить на другую случайную задачу">↻ Заменить задачу</button>`
      : '';

    const stmtImagesHtml = renderImagesHtml(p.statement_images);
    const solImagesHtml = renderImagesHtml(p.solution_images);

    const hasSol = Boolean((p.solution || '').trim() || (p.answer || '').trim() || (p.solution_images && p.solution_images.length));
    const solHtml = hasSol
      ? `
        <details class="spoiler spoiler-solution">
          <summary>Показать решение и ответ</summary>
          <div class="spoiler-body">
            ${p.solution ? `<div style="white-space:pre-wrap">${escapeHtml(p.solution)}</div>` : ''}
            ${solImagesHtml}
            ${p.answer ? `<div class="answer-box"><strong>Ответ:</strong> <span style="white-space:pre-wrap">${escapeHtml(p.answer)}</span></div>` : ''}
          </div>
        </details>
      `
      : '';

    const clones = p.clones || [];
    const clonesHtml = (!isVariant && clones.length > 0)
      ? `
        <details class="spoiler spoiler-clones">
          <summary>Похожие задачи из других вариантов (${clones.length})</summary>
          <div class="spoiler-body">
            ${clones.map((c) => `
              <div class="clone-item">
                <div class="clone-meta">${c.year || ''} ${c.variant ? '• ' + escapeHtml(c.variant) : ''} ${c.problem_number != null ? '• № ' + c.problem_number : ''}</div>
                ${c.statement ? `<div style="white-space:pre-wrap">${escapeHtml(c.statement)}</div>` : ''}
                ${renderImagesHtml(c.statement_images)}
                ${c.answer ? `<div class="answer-box"><strong>Ответ:</strong> ${escapeHtml(c.answer)}</div>` : ''}
              </div>
            `).join('')}
          </div>
        </details>
      `
      : '';

    const notesHtml = `
      <details class="spoiler spoiler-notes">
        <summary>Личные заметки к задаче${noteVal.trim() ? ' (есть заметка)' : ''}</summary>
        <div class="spoiler-body">
          <textarea class="notes-textarea" placeholder="Запишите идею решения, ошибку или комментарий…">${escapeHtml(noteVal)}</textarea>
        </div>
      </details>
    `;

    card.innerHTML = `
      <div class="problem-header">
        <div class="problem-meta">${metaParts.join('')}</div>
        <div class="problem-actions">
          ${replaceBtnHtml}
          <label class="solved-toggle ${isSolved ? 'checked' : ''}">
            <input type="checkbox" class="solved-checkbox" ${isSolved ? 'checked' : ''}>
            <span>Решено</span>
          </label>
          <button class="fav-btn ${isFav ? 'active' : ''}" title="В избранное" aria-label="Избранное">${renderStarSvg(isFav)}</button>
        </div>
      </div>
      <div class="problem-topics-row">${escapeHtml(p.topic)} → ${escapeHtml(p.subtopic)}</div>
      <div class="problem-statement">${escapeHtml(p.statement)}</div>
      ${stmtImagesHtml}
      ${solHtml}
      ${clonesHtml}
      ${notesHtml}
    `;

    // Render KaTeX ONLY on visible statement (with cache!)
    const stmtEl = card.querySelector('.problem-statement');
    renderMathWithCache(stmtEl, statementMathCache, p.id);
    bindImageLightboxes(card);

    // Lazy KaTeX rendering on spoilers ONLY when opened
    const solDet = card.querySelector('.spoiler-solution');
    if (solDet) {
      solDet.addEventListener('toggle', () => {
        if (solDet.open && !solDet.dataset.mathRendered) {
          const body = solDet.querySelector('.spoiler-body');
          renderMathWithCache(body, solutionMathCache, p.id);
          bindImageLightboxes(body);
          solDet.dataset.mathRendered = '1';
        }
      });
    }

    const clonesDet = card.querySelector('.spoiler-clones');
    if (clonesDet) {
      clonesDet.addEventListener('toggle', () => {
        if (clonesDet.open && !clonesDet.dataset.mathRendered) {
          const body = clonesDet.querySelector('.spoiler-body');
          renderMathWithCache(body, clonesMathCache, p.id);
          bindImageLightboxes(body);
          clonesDet.dataset.mathRendered = '1';
        }
      });
    }

    // Event bindings
    const solvedCb = card.querySelector('.solved-checkbox');
    const solvedLabel = card.querySelector('.solved-toggle');
    solvedCb.addEventListener('change', () => {
      if (solvedCb.checked) {
        state.progress.solved[p.id] = true;
      } else {
        delete state.progress.solved[p.id];
      }
      card.classList.toggle('is-solved', solvedCb.checked);
      solvedLabel.classList.toggle('checked', solvedCb.checked);
      saveProgress(true);
      if (state.mode === 'catalog') {
        renderTopicTree();
      } else {
        const totalAll = state.problems.length;
        const solvedAll = state.problems.reduce((acc, pr) => acc + (state.progress.solved[pr.id] ? 1 : 0), 0);
        const pct = totalAll ? Math.round((solvedAll / totalAll) * 100) : 0;
        const hdrText = $('#header-progress-text');
        const hdrFill = $('#header-progress-fill');
        if (hdrText) hdrText.textContent = `${solvedAll}/${totalAll}`;
        if (hdrFill) hdrFill.style.width = `${pct}%`;
        updateBuilderAvailableHint();
      }
    });

    const favBtn = card.querySelector('.fav-btn');
    favBtn.addEventListener('click', () => {
      const nowFav = !state.progress.favorites[p.id];
      if (nowFav) state.progress.favorites[p.id] = true;
      else delete state.progress.favorites[p.id];
      favBtn.classList.toggle('active', nowFav);
      favBtn.innerHTML = renderStarSvg(nowFav);
      saveProgress(true);
    });

    const noteArea = card.querySelector('.notes-textarea');
    const noteSummary = card.querySelector('.spoiler-notes summary');
    let noteTimer = null;
    noteArea.addEventListener('input', () => {
      clearTimeout(noteTimer);
      noteTimer = setTimeout(() => {
        const val = noteArea.value;
        if (val.trim()) state.progress.notes[p.id] = val;
        else delete state.progress.notes[p.id];
        noteSummary.textContent = `Личные заметки к задаче${val.trim() ? ' (есть заметка)' : ''}`;
        saveProgress(true);
      }, 400);
    });

    if (isVariant && onReplace) {
      card.querySelector('.replace-btn').addEventListener('click', () => onReplace(variantIndex));
    }

    return card;
  }

  // --- Lightbox ---
  function openLightbox(src) {
    $('#lightbox-img').src = src;
    $('#lightbox-dialog').showModal();
  }

  // --- Mode 2: Variant Builder ---
  function renderBuilderTopics() {
    const grid = $('#builder-topics');
    grid.innerHTML = '';
    for (const t of state.topics) {
      const lbl = document.createElement('label');
      lbl.className = 'topic-check-card';
      lbl.innerHTML = `
        <input type="checkbox" class="builder-topic-cb" value="${escapeHtml(t.name)}" checked>
        <span>${escapeHtml(t.name)} <small class="muted-hint">(${t.total})</small></span>
      `;
      lbl.querySelector('input').addEventListener('change', updateBuilderAvailableHint);
      grid.appendChild(lbl);
    }
  }

  function getBuilderConfig() {
    const selectedTopics = $$('.builder-topic-cb:checked').map((cb) => cb.value);
    const count = Math.max(1, Math.min(15, parseInt($('#builder-count').value, 10) || 7));
    const diffMin = Math.max(1, Math.min(10, parseInt($('#builder-diff-min').value, 10) || 1));
    const diffMax = Math.max(1, Math.min(10, parseInt($('#builder-diff-max').value, 10) || 10));
    const yMinRaw = parseInt($('#builder-year-min').value, 10);
    const yMaxRaw = parseInt($('#builder-year-max').value, 10);
    const yearMin = Number.isFinite(yMinRaw) ? yMinRaw : null;
    const yearMax = Number.isFinite(yMaxRaw) ? yMaxRaw : null;
    const excludeSolved = $('#builder-exclude-solved').checked;
    const sortAsc = $('#builder-sort-asc').checked;

    return { selectedTopics, count, diffMin, diffMax, yearMin, yearMax, excludeSolved, sortAsc };
  }

  function getMatchingPool(cfg) {
    const topicSet = new Set(cfg.selectedTopics);
    return state.problems.filter((p) => {
      if (!topicSet.has(p.topic)) return false;
      const d = p.difficulty || 5;
      if (d < cfg.diffMin || d > cfg.diffMax) return false;
      if (cfg.yearMin && (!p.year || p.year < cfg.yearMin)) return false;
      if (cfg.yearMax && (!p.year || p.year > cfg.yearMax)) return false;
      if (cfg.excludeSolved && state.progress.solved[p.id]) return false;
      return true;
    });
  }

  function updateBuilderAvailableHint() {
    const cfg = getBuilderConfig();
    const pool = getMatchingPool(cfg);
    $('#builder-available-hint').textContent = `Доступно подходящих задач: ${pool.length}`;
  }

  function shuffleArray(arr) {
    const copy = arr.slice();
    for (let i = copy.length - 1; i > 0; i--) {
      const j = Math.floor(Math.random() * (i + 1));
      [copy[i], copy[j]] = [copy[j], copy[i]];
    }
    return copy;
  }

  function pickDiverseVariant(pool, cfg) {
    const targetCount = Math.min(cfg.count, pool.length);
    const byTopic = new Map();
    for (const p of pool) {
      if (!byTopic.has(p.topic)) byTopic.set(p.topic, []);
      byTopic.get(p.topic).push(p);
    }

    const topicUsage = new Map();
    for (const t of byTopic.keys()) topicUsage.set(t, 0);
    const usedSubtopics = new Set();
    const picked = [];

    const pickFromTopic = (topicName, targetDiff = null) => {
      const list = byTopic.get(topicName);
      const freshSub = list.filter((p) => !usedSubtopics.has(p.subtopic));
      const candidates = freshSub.length > 0 ? freshSub : list;

      let chosen;
      if (targetDiff === null) {
        chosen = candidates[Math.floor(Math.random() * candidates.length)];
      } else {
        let bestDist = Infinity;
        let bestList = [];
        for (const p of candidates) {
          const dist = Math.abs((p.difficulty || 5) - targetDiff);
          if (dist < bestDist) {
            bestDist = dist;
            bestList = [p];
          } else if (dist === bestDist) {
            bestList.push(p);
          }
        }
        chosen = bestList[Math.floor(Math.random() * bestList.length)];
      }

      const idx = list.indexOf(chosen);
      list.splice(idx, 1);
      if (list.length === 0) byTopic.delete(topicName);
      topicUsage.set(topicName, (topicUsage.get(topicName) || 0) + 1);
      usedSubtopics.add(chosen.subtopic);
      return chosen;
    };

    if (cfg.sortAsc) {
      const minD = cfg.diffMin;
      const maxD = cfg.diffMax;
      for (let i = 0; i < targetCount; i++) {
        const targetDiff = targetCount === 1
          ? (minD + maxD) / 2
          : minD + ((maxD - minD) * i) / (targetCount - 1);

        let minUsage = Infinity;
        let leastUsedTopics = [];
        for (const t of byTopic.keys()) {
          const u = topicUsage.get(t) || 0;
          if (u < minUsage) {
            minUsage = u;
            leastUsedTopics = [t];
          } else if (u === minUsage) {
            leastUsedTopics.push(t);
          }
        }
        const chosenTopic = leastUsedTopics[Math.floor(Math.random() * leastUsedTopics.length)];
        picked.push(pickFromTopic(chosenTopic, targetDiff));
      }
      picked.sort((a, b) => (a.difficulty || 5) - (b.difficulty || 5));
    } else {
      // Round-robin across shuffled topics
      while (picked.length < targetCount && byTopic.size > 0) {
        const roundTopics = shuffleArray(Array.from(byTopic.keys()));
        for (const t of roundTopics) {
          if (picked.length >= targetCount) break;
          if (!byTopic.has(t)) continue;
          picked.push(pickFromTopic(t, null));
        }
      }
    }

    return picked;
  }

  function generateVariant() {
    const cfg = getBuilderConfig();
    const warningEl = $('#builder-warning');
    warningEl.hidden = true;

    if (cfg.selectedTopics.length === 0) {
      warningEl.textContent = 'Выберите хотя бы одну тему для генерации варианта.';
      warningEl.hidden = false;
      return;
    }

    const pool = getMatchingPool(cfg);
    if (pool.length === 0) {
      warningEl.textContent = 'Под заданные фильтры не найдено ни одной задачи (возможно, все подходящие уже решены).';
      warningEl.hidden = false;
      return;
    }

    if (pool.length < cfg.count) {
      warningEl.textContent = `Внимание: под заданные фильтры осталось только ${pool.length} задач(и) (запрошено ${cfg.count}). Сформирован вариант из ${pool.length} задач.`;
      warningEl.hidden = false;
    }

    const picked = pickDiverseVariant(pool, cfg);

    state.lastVariant = {
      ids: picked.map((p) => p.id),
      config: cfg,
      createdAt: new Date().toISOString()
    };
    saveVariant();
    renderVariant();
    $('#variant-area').scrollIntoView({ behavior: 'smooth', block: 'start' });
  }

  function replaceVariantProblem(slotIdx) {
    if (!state.lastVariant) return;
    const cfg = state.lastVariant.config || getBuilderConfig();
    const currentIds = new Set(state.lastVariant.ids);
    const oldProb = state.byId.get(state.lastVariant.ids[slotIdx]);
    const pool = getMatchingPool(cfg).filter((p) => !currentIds.has(p.id));

    if (pool.length === 0) {
      showToast('Больше нет других подходящих задач под эти фильтры.');
      return;
    }

    let candidates = [];
    if (oldProb) {
      const sameTopic = pool.filter((p) => p.topic === oldProb.topic);
      if (sameTopic.length > 0) {
        const oldDiff = oldProb.difficulty || 5;
        const nearDiff = sameTopic.filter((p) => Math.abs((p.difficulty || 5) - oldDiff) <= 1);
        candidates = nearDiff.length > 0 ? nearDiff : sameTopic;
      }
    }

    if (candidates.length === 0) {
      // Fallback: pick from least-represented topic in current variant
      const topicCounts = new Map();
      state.lastVariant.ids.forEach((id, idx) => {
        if (idx === slotIdx) return;
        const pr = state.byId.get(id);
        if (pr) topicCounts.set(pr.topic, (topicCounts.get(pr.topic) || 0) + 1);
      });

      let minCount = Infinity;
      for (const p of pool) {
        const c = topicCounts.get(p.topic) || 0;
        if (c < minCount) minCount = c;
      }
      candidates = pool.filter((p) => (topicCounts.get(p.topic) || 0) === minCount);
    }

    const replacement = candidates[Math.floor(Math.random() * candidates.length)];
    state.lastVariant.ids[slotIdx] = replacement.id;
    saveVariant();
    renderVariant();
    showToast('Задача заменена.');
  }

  function renderVariant() {
    if (!state.lastVariant || !state.lastVariant.ids.length) {
      $('#variant-area').hidden = true;
      return;
    }

    const problems = state.lastVariant.ids.map((id) => state.byId.get(id)).filter(Boolean);
    if (problems.length === 0) {
      $('#variant-area').hidden = true;
      return;
    }

    $('#variant-area').hidden = false;
    $('#variant-title').textContent = `Тренировочный вариант — ${problems.length} задач`;
    const dt = state.lastVariant.createdAt
      ? new Date(state.lastVariant.createdAt).toLocaleString('ru-RU', { day: '2-digit', month: '2-digit', hour: '2-digit', minute: '2-digit' })
      : '';
    $('#variant-meta').textContent = dt ? `Создан: ${dt}` : '';

    const listEl = $('#variant-list');
    listEl.innerHTML = '';
    const frag = document.createDocumentFragment();
    problems.forEach((p, idx) => {
      frag.appendChild(createProblemCard(p, {
        isVariant: true,
        variantIndex: idx,
        onReplace: replaceVariantProblem
      }));
    });
    listEl.appendChild(frag);
  }

  // --- Timer ---
  function formatTime(sec) {
    const h = Math.floor(sec / 3600);
    const m = Math.floor((sec % 3600) / 60);
    const s = sec % 60;
    return [h, m, s].map((v) => String(v).padStart(2, '0')).join(':');
  }

  function updateTimerUI() {
    $('#timer-display').textContent = formatTime(state.timer.remaining);
    $('#timer-start-btn').textContent = state.timer.running ? 'Пауза' : 'Старт';
  }

  function startTimerLoop() {
    clearInterval(timerInterval);
    if (!state.timer.running) return;
    timerInterval = setInterval(() => {
      if (state.timer.remaining > 0) {
        state.timer.remaining -= 1;
        state.timer.lastTick = Date.now();
        saveTimer();
        updateTimerUI();
      } else {
        state.timer.running = false;
        saveTimer();
        updateTimerUI();
        clearInterval(timerInterval);
        showToast('Время олимпиады (4 часа) вышло!');
      }
    }, 1000);
  }

  // --- GitHub Gist Sync ---
  function setSyncingState(isSyncing) {
    $('#sync-dot')?.classList.toggle('syncing', isSyncing);
    $('#bnav-sync-dot')?.classList.toggle('syncing', isSyncing);
  }

  function updateSyncIndicator() {
    const dot = $('#sync-dot');
    const bnavDot = $('#bnav-sync-dot');
    const box = $('#sync-status-box');
    const connected = Boolean(state.gist.token && state.gist.gistId);
    if (dot) dot.classList.toggle('connected', connected);
    if (bnavDot) bnavDot.classList.toggle('connected', connected);
    if (connected) {
      const dt = state.gist.lastSyncedAt ? new Date(state.gist.lastSyncedAt).toLocaleString('ru-RU') : 'ещё не выполнялась';
      box.textContent = `Статус: подключено (Gist ID: ${state.gist.gistId}). Последняя синхронизация: ${dt}`;
    } else {
      box.textContent = 'Статус: не подключено';
    }
  }

  async function githubRequest(url, options = {}) {
    const token = $('#gist-token-input').value.trim() || state.gist.token;
    if (!token) throw new Error('Введите GitHub Token');
    const res = await fetch(url, {
      ...options,
      headers: {
        'Accept': 'application/vnd.github+json',
        'Authorization': `Bearer ${token}`,
        'Content-Type': 'application/json',
        ...(options.headers || {})
      }
    });
    if (!res.ok) {
      const errBody = await res.json().catch(() => ({}));
      throw new Error(errBody.message || `HTTP ${res.status}`);
    }
    return res.json();
  }

  async function createPrivateGist() {
    const token = $('#gist-token-input').value.trim();
    if (!token) return showToast('Введите GitHub Personal Access Token.');
    setSyncingState(true);
    try {
      const data = await githubRequest('https://api.github.com/gists', {
        method: 'POST',
        body: JSON.stringify({
          description: 'Физтех Задачник — прогресс пользователя',
          public: false,
          files: {
            [GIST_FILENAME]: {
              content: JSON.stringify(state.progress, null, 2)
            }
          }
        })
      });
      state.gist = { token, gistId: data.id, lastSyncedAt: new Date().toISOString() };
      $('#gist-id-input').value = data.id;
      saveGistConfig();
      showToast('Приватный Gist создан и синхронизирован!');
    } catch (err) {
      showToast(`Ошибка создания Gist: ${err.message}`);
    } finally {
      setSyncingState(false);
    }
  }

  async function findExistingGist() {
    const token = $('#gist-token-input').value.trim();
    if (!token) return showToast('Введите GitHub Token.');
    setSyncingState(true);
    try {
      const gists = await githubRequest('https://api.github.com/gists?per_page=50');
      const found = gists.find((g) => g.files && g.files[GIST_FILENAME]);
      if (!found) {
        showToast('Существующий Gist с прогрессом не найден. Создайте новый.');
        return;
      }
      state.gist.token = token;
      state.gist.gistId = found.id;
      $('#gist-id-input').value = found.id;
      saveGistConfig();
      await syncNow(true);
    } catch (err) {
      showToast(`Ошибка поиска Gist: ${err.message}`);
    } finally {
      setSyncingState(false);
    }
  }

  async function syncNow(preferRemoteIfNewer = true) {
    const token = $('#gist-token-input').value.trim() || state.gist.token;
    const gistId = $('#gist-id-input').value.trim() || state.gist.gistId;
    if (!token || !gistId) return;

    state.gist.token = token;
    state.gist.gistId = gistId;
    setSyncingState(true);

    try {
      const remoteGist = await githubRequest(`https://api.github.com/gists/${gistId}`);
      const file = remoteGist.files && remoteGist.files[GIST_FILENAME];
      let remoteData = null;
      if (file && file.content) {
        try { remoteData = JSON.parse(file.content); } catch {}
      }

      const localTime = state.progress.updatedAt ? Date.parse(state.progress.updatedAt) : 0;
      const remoteTime = remoteData && remoteData.updatedAt ? Date.parse(remoteData.updatedAt) : 0;

      if (preferRemoteIfNewer && remoteData && remoteTime > localTime) {
        state.progress = {
          solved: remoteData.solved || {},
          favorites: remoteData.favorites || {},
          notes: remoteData.notes || {},
          updatedAt: remoteData.updatedAt
        };
        localStorage.setItem(STORAGE_PROGRESS, JSON.stringify(state.progress));
        renderTopicTree();
        if (state.mode === 'catalog') applyCatalogFilters(false);
        else renderVariant();
        showToast('Прогресс загружен из GitHub Gist.');
      } else {
        await githubRequest(`https://api.github.com/gists/${gistId}`, {
          method: 'PATCH',
          body: JSON.stringify({
            files: {
              [GIST_FILENAME]: {
                content: JSON.stringify(state.progress, null, 2)
              }
            }
          })
        });
      }

      state.gist.lastSyncedAt = new Date().toISOString();
      saveGistConfig();
    } catch (err) {
      console.warn('Gist sync error:', err);
      showToast(`Ошибка синхронизации: ${err.message}`);
    } finally {
      setSyncingState(false);
    }
  }

  function scheduleAutoSync() {
    clearTimeout(syncDebounceTimer);
    syncDebounceTimer = setTimeout(() => syncNow(false), 1800);
  }

  // --- Event Setup ---
  function bindEvents() {
    $('#tab-catalog').addEventListener('click', () => setMode('catalog'));
    $('#tab-builder').addEventListener('click', () => setMode('builder'));

    $('#theme-toggle-btn')?.addEventListener('click', () => {
      const current = document.documentElement.getAttribute('data-theme') === 'dark' ? 'dark' : 'light';
      const next = current === 'dark' ? 'light' : 'dark';
      try { localStorage.setItem(STORAGE_THEME, next); } catch {}
      applyTheme(next);
    });

    $('#invert-diagrams-toggle')?.addEventListener('change', (e) => {
      const enabled = e.target.checked;
      try { localStorage.setItem(STORAGE_INVERT_DIAGRAMS, enabled ? '1' : '0'); } catch {}
      document.documentElement.toggleAttribute('data-invert-diagrams', enabled);
    });

    $('#mobile-menu-btn').addEventListener('click', openMobileSidebar);
    $('#close-sidebar-btn').addEventListener('click', closeMobileSidebar);
    $('#sidebar-backdrop').addEventListener('click', closeMobileSidebar);

    // Mobile bottom navigation
    $('#bnav-catalog')?.addEventListener('click', () => setMode('catalog'));
    $('#bnav-builder')?.addEventListener('click', () => setMode('builder'));
    $('#bnav-topics')?.addEventListener('click', () => {
      const sidebarOpen = $('#topic-sidebar').classList.contains('open');
      if (state.mode !== 'catalog') {
        setMode('catalog');
        openMobileSidebar();
      } else if (sidebarOpen) {
        closeMobileSidebar();
      } else {
        openMobileSidebar();
      }
    });

    // Collapsible mobile filters
    $('#toggle-filters-btn')?.addEventListener('click', () => {
      const panel = $('#filters-panel');
      const expanded = panel.classList.toggle('filters-expanded');
      $('#toggle-filters-btn').setAttribute('aria-expanded', String(expanded));
    });

    $('#active-topic-chip')?.addEventListener('click', () => {
      state.filters.topic = null;
      state.filters.subtopic = null;
      renderTopicTree();
      applyCatalogFilters(true);
    });

    // Search & Filters (debounced 250ms)
    $('#filter-search').addEventListener('input', (e) => {
      state.filters.search = e.target.value;
      scheduleCatalogFilter(true);
    });

    $$('.status-pills .pill').forEach((btn) => {
      btn.addEventListener('click', () => {
        $$('.status-pills .pill').forEach((b) => b.classList.remove('active'));
        btn.classList.add('active');
        state.filters.status = btn.dataset.status;
        applyCatalogFilters(true);
      });
    });

    $('#filter-diff-min').addEventListener('input', (e) => {
      state.filters.diffMin = Math.max(1, Math.min(10, parseInt(e.target.value, 10) || 1));
      scheduleCatalogFilter(true);
    });
    $('#filter-diff-max').addEventListener('input', (e) => {
      state.filters.diffMax = Math.max(1, Math.min(10, parseInt(e.target.value, 10) || 10));
      scheduleCatalogFilter(true);
    });

    $('#filter-year-min').addEventListener('input', (e) => {
      const v = parseInt(e.target.value, 10);
      state.filters.yearMin = Number.isFinite(v) ? v : null;
      scheduleCatalogFilter(true);
    });
    $('#filter-year-max').addEventListener('input', (e) => {
      const v = parseInt(e.target.value, 10);
      state.filters.yearMax = Number.isFinite(v) ? v : null;
      scheduleCatalogFilter(true);
    });

    $$('.year-presets .chip').forEach((chip) => {
      chip.addEventListener('click', () => {
        const yMin = chip.dataset.ymin ? parseInt(chip.dataset.ymin, 10) : null;
        const yMax = chip.dataset.ymax ? parseInt(chip.dataset.ymax, 10) : null;
        state.filters.yearMin = yMin;
        state.filters.yearMax = yMax;
        $('#filter-year-min').value = yMin || '';
        $('#filter-year-max').value = yMax || '';
        applyCatalogFilters(true);
      });
    });

    $('#reset-filters-btn').addEventListener('click', () => {
      clearTimeout(filterDebounceTimer);
      state.filters = {
        topic: null,
        subtopic: null,
        search: '',
        status: 'all',
        diffMin: 1,
        diffMax: 10,
        yearMin: null,
        yearMax: null
      };
      $('#filter-search').value = '';
      $('#filter-diff-min').value = 1;
      $('#filter-diff-max').value = 10;
      $('#filter-year-min').value = '';
      $('#filter-year-max').value = '';
      $$('.status-pills .pill').forEach((b) => b.classList.toggle('active', b.dataset.status === 'all'));
      renderTopicTree();
      applyCatalogFilters(true);
    });

    // Incremental pagination (appends only new 25 cards without rebuilding existing DOM)
    $('#load-more-btn').addEventListener('click', () => {
      state.catalogLimit += PAGE_SIZE;
      renderCatalogList(false);
    });

    // Builder
    $('#builder-select-all').addEventListener('click', () => {
      $$('.builder-topic-cb').forEach((cb) => { cb.checked = true; });
      updateBuilderAvailableHint();
    });
    $('#builder-deselect-all').addEventListener('click', () => {
      $$('.builder-topic-cb').forEach((cb) => { cb.checked = false; });
      updateBuilderAvailableHint();
    });

    ['#builder-count', '#builder-diff-min', '#builder-diff-max', '#builder-year-min', '#builder-year-max', '#builder-exclude-solved']
      .forEach((sel) => $(sel).addEventListener('change', updateBuilderAvailableHint));

    $('#generate-variant-btn').addEventListener('click', generateVariant);
    $('#regenerate-variant-btn').addEventListener('click', generateVariant);

    // Timer
    $('#timer-start-btn').addEventListener('click', () => {
      state.timer.running = !state.timer.running;
      state.timer.lastTick = Date.now();
      saveTimer();
      updateTimerUI();
      if (state.timer.running) startTimerLoop();
      else clearInterval(timerInterval);
    });
    $('#timer-reset-btn').addEventListener('click', () => {
      state.timer = { remaining: FOUR_HOURS, running: false, lastTick: null };
      clearInterval(timerInterval);
      saveTimer();
      updateTimerUI();
    });

    // Lightbox
    const lb = $('#lightbox-dialog');
    $('#lightbox-close').addEventListener('click', () => lb.close());
    lb.addEventListener('click', (e) => {
      if (e.target === lb) lb.close();
    });

    // Sync Dialog
    const syncDlg = $('#sync-dialog');
    const openSyncDialog = () => {
      $('#gist-token-input').value = state.gist.token;
      $('#gist-id-input').value = state.gist.gistId;
      updateSyncIndicator();
      syncDlg.showModal();
    };
    $('#sync-btn').addEventListener('click', openSyncDialog);
    $('#bnav-sync')?.addEventListener('click', openSyncDialog);
    $('#sync-close-btn').addEventListener('click', () => syncDlg.close());
    syncDlg.addEventListener('click', (e) => {
      if (e.target === syncDlg) syncDlg.close();
    });
    $('#create-gist-btn').addEventListener('click', createPrivateGist);
    $('#find-gist-btn').addEventListener('click', findExistingGist);
    $('#sync-now-btn').addEventListener('click', () => syncNow(true));
    $('#disconnect-gist-btn').addEventListener('click', () => {
      state.gist = { token: '', gistId: '', lastSyncedAt: null };
      $('#gist-token-input').value = '';
      $('#gist-id-input').value = '';
      saveGistConfig();
      showToast('Синхронизация отключена.');
    });
  }

  // --- Init ---
  async function init() {
    initTheme();
    syncHeaderHeightVar();
    loadLocalState();
    bindEvents();
    updateSyncIndicator();
    updateTimerUI();
    updateBottomNavActive();
    if (state.timer.running) startTimerLoop();

    if ('serviceWorker' in navigator) {
      navigator.serviceWorker.register('./sw.js').catch(() => {});
    }

    try {
      const resp = await fetch('./problems.json');
      if (!resp.ok) throw new Error(`HTTP ${resp.status}`);
      state.problems = await resp.json();
      buildTopicIndex();
      renderTopicTree();
      renderBuilderTopics();
      applyCatalogFilters(true);
      if (state.lastVariant) renderVariant();
      if (state.gist.token && state.gist.gistId) {
        syncNow(true);
      }
    } catch (err) {
      console.error(err);
      $('#catalog-list').innerHTML = `<div class="card" style="padding:24px;color:var(--danger)">Ошибка загрузки базы задач: ${escapeHtml(err.message)}</div>`;
    } finally {
      $('#loading-overlay').hidden = true;
    }
  }

  if (document.readyState === 'loading') {
    document.addEventListener('DOMContentLoaded', init);
  } else {
    init();
  }
})();
