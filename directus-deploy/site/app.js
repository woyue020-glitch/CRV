// Gallery frontend for the Directus media library.
// All requests go to /api/* which Caddy proxies to Directus with a token
// injected server-side. The browser never sees the token. The token's policy
// is read-only except for tagging: it may create tags and create/delete
// items_tags junction rows, nothing else (see README "打标签").

const API = '/api';
const state = { items: [], tags: [], sections: [], activeTag: null, query: '', section: null, content: 'all' };

const $ = (sel) => document.querySelector(sel);

async function requestJSON(method, path, body) {
  const res = await fetch(API + path, {
    method,
    headers: { Accept: 'application/json', ...(body ? { 'Content-Type': 'application/json' } : {}) },
    body: body ? JSON.stringify(body) : undefined,
  });
  const json = res.status === 204 ? null : await res.json().catch(() => null);
  if (!res.ok) {
    const msg = (json && json.errors && json.errors[0] && json.errors[0].message) || `${res.status} ${res.statusText}`;
    throw new Error(msg);
  }
  return json ? json.data : null;
}

const getJSON = (path) => requestJSON('GET', path);

function assetUrl(id, width) {
  if (!id) return null;
  return `${API}/assets/${id}${width ? `?width=${width}&fit=cover` : ''}`;
}

// cover/file come back as { id, type, filename_download } (expanded in init()).
function fileId(ref) {
  return ref && typeof ref === 'object' ? ref.id : ref;
}

function isVideoRef(ref) {
  return !!(ref && typeof ref === 'object' && /^video\//.test(ref.type || ''));
}

// ---- video thumbnails -------------------------------------------------
// Same idea as Telegram Web: load the video, seek to a frame, draw it to a
// canvas and keep the resulting data URL. A static image is cheap to keep in
// the grid and does not keep a decoder alive per card.
const thumbCache = new Map();   // fileId -> data URL (or null on failure)
const thumbQueue = [];          // pending { id, url, resolve }
let thumbRunning = 0;
const THUMB_CONCURRENCY = 2;

// Mean brightness of a 32x32 downscale, 0-255. Used to reject a frame that is
// still black because the decoder has not painted anything yet.
function frameBrightness(v) {
  try {
    const c = document.createElement('canvas');
    c.width = 32; c.height = 32;
    const ctx = c.getContext('2d');
    ctx.drawImage(v, 0, 0, 32, 32);
    const d = ctx.getImageData(0, 0, 32, 32).data;
    let sum = 0;
    for (let i = 0; i < d.length; i += 4) sum += d[i] + d[i + 1] + d[i + 2];
    return sum / (32 * 32 * 3);
  } catch (_) {
    return null;
  }
}

function captureFrame(url) {
  return new Promise((resolve) => {
    const v = document.createElement('video');
    v.muted = true;
    v.playsInline = true;
    // 'metadata' only fetches the header (moov) — seeking then pulls just the
    // bytes around the target frame. 'auto' would pull the whole file.
    v.preload = 'metadata';
    v.crossOrigin = 'anonymous';
    let done = false;
    let timer = null;
    let fallback = null;   // first frame captured, even if dark

    const finish = (result) => {
      if (done) return;
      done = true;
      clearTimeout(timer);
      v.onloadedmetadata = v.onloadeddata = v.onseeked = v.onerror = null;
      v.removeAttribute('src');
      v.load();
      resolve(result);
    };

    const grab = () => {
      if (!v.videoWidth || !v.videoHeight) return null;
      try {
        const w = 480;
        const h = Math.max(1, Math.round(w * (v.videoHeight / v.videoWidth)));
        const c = document.createElement('canvas');
        c.width = w; c.height = h;
        c.getContext('2d').drawImage(v, 0, 0, w, h);
        return {
          dataUrl: c.toDataURL('image/jpeg', 0.72),
          duration: Number.isFinite(v.duration) ? v.duration : 0,
        };
      } catch (_) {
        return null;
      }
    };

    // Try a few timestamps; a clip often fades in from black, and the decoder
    // can paint an empty frame right after `loadeddata`.
    let targets = null;
    let idx = 0;

    const tryNext = () => {
      if (done) return;
      if (!targets) {
        const d = v.duration || 1;
        targets = [0.5, 1.5, 3, 0.1, Math.min(d * 0.25, 5)].filter((t) => t < d);
      }
      if (idx >= targets.length) {
        finish(fallback);
        return;
      }
      const t = targets[idx++];
      clearTimeout(timer);
      timer = setTimeout(() => finish(fallback), 4000);
      try { v.currentTime = t; } catch (_) { finish(fallback); }
    };

    v.onerror = () => finish(fallback);
    // With preload='metadata' the duration is known here; loadeddata would not
    // fire until the decoder has pulled a frame, so drive the seek from here.
    v.onloadedmetadata = () => tryNext();
    v.onseeked = () => {
      const bright = frameBrightness(v);
      if (bright === null) { finish(fallback); return; }
      const shot = grab();
      if (shot && (!fallback || bright > 12)) fallback = shot;
      if (bright > 12) { finish(shot); return; }
      tryNext();
    };

    timer = setTimeout(() => finish(fallback), 12000);
    v.src = url;
  });
}

function pumpThumbs() {
  while (thumbRunning < THUMB_CONCURRENCY && thumbQueue.length) {
    const job = thumbQueue.shift();
    thumbRunning++;
    captureFrame(job.url).then((shot) => {
      thumbCache.set(job.id, shot);
      thumbRunning--;
      job.resolve(shot);
      pumpThumbs();
    });
  }
}

function getVideoThumb(id, url) {
  if (thumbCache.has(id)) return Promise.resolve(thumbCache.get(id));
  return new Promise((resolve) => {
    thumbQueue.push({ id, url, resolve });
    pumpThumbs();
  });
}

function clearThumbQueue() {
  while (thumbQueue.length) {
    thumbQueue.shift().resolve(null);
  }
}

// 12:34 style, or 1:02:03 for over an hour.
function formatDuration(sec) {
  if (!sec || !isFinite(sec)) return '';
  const s = Math.round(sec);
  const h = Math.floor(s / 3600);
  const m = Math.floor((s % 3600) / 60);
  const r = s % 60;
  const mm = h ? String(m).padStart(2, '0') : String(m);
  return (h ? h + ':' : '') + mm + ':' + String(r).padStart(2, '0');
}

function tagNames(item) {
  return (item.tags || []).map((t) => t.tags_id && t.tags_id.name).filter(Boolean);
}

function sectionRef(item) {
  return item.section && typeof item.section === 'object' ? item.section : null;
}
function sectionSlug(item) {
  const s = sectionRef(item);
  return s ? s.slug : null;
}
function sectionName(item) {
  const s = sectionRef(item);
  return s ? s.name : '';
}
function contentLabel(c) {
  return c === 'sensitive' ? '非正常' : c === 'normal' ? '正常' : '未设置';
}

// Junction rows behind an item's tags: { junctionId, tagId, name }.
// init() asks for tags.id (junction pk) and tags.tags_id.id/.name. Removing a
// tag deletes its junction row, so the junction id is what deletion needs.
function tagEntries(item) {
  return (item.tags || []).map((t) => ({
    junctionId: t.id,
    tagId: t.tags_id && typeof t.tags_id === 'object' ? t.tags_id.id : t.tags_id,
    name: t.tags_id && typeof t.tags_id === 'object' ? t.tags_id.name : null,
  })).filter((e) => e.name);
}

function matches(item) {
  if (state.section && sectionSlug(item) !== state.section) return false;
  if (state.content !== 'all' && item.content !== state.content) return false;
  if (state.activeTag && !tagNames(item).includes(state.activeTag)) return false;
  if (!state.query) return true;
  const q = state.query.toLowerCase();
  return (
    (item.title || '').toLowerCase().includes(q) ||
    (item.notes || '').toLowerCase().includes(q) ||
    tagNames(item).some((name) => name.toLowerCase().includes(q))
  );
}

// ---- sections + content filter -----------------------------------------
// Tab counts ignore tag/search on purpose: a tab's number must match what
// clicking it shows, and tags/search keep narrowing afterwards.
function sectionCount(slug) {
  return state.items.filter((i) =>
    (!slug || sectionSlug(i) === slug) &&
    (state.content === 'all' || i.content === state.content)
  ).length;
}

// Keep ?section= and ?content= in the address bar so a filtered view can be
// bookmarked or shared. replaceState: filtering must not spam the back button.
function syncUrl() {
  const params = new URLSearchParams(location.search);
  if (state.section) params.set('section', state.section); else params.delete('section');
  if (state.content !== 'all') params.set('content', state.content); else params.delete('content');
  const qs = params.toString();
  history.replaceState(null, '', location.pathname + (qs ? '?' + qs : ''));
}

function setContent(value) {
  state.content = value;
  // Keep the active section even if it becomes empty: its tab stays visible
  // with a 0 count (renderSections never hides the active tab), so the view
  // does not jump under the user's cursor.
  syncUrl();
  render();
}

function renderSections() {
  const nav = $('#sections');
  nav.innerHTML = '';
  const entries = [{ slug: null, name: '全部' }].concat(
    state.sections.map((s) => ({ slug: s.slug, name: s.name }))
  );
  for (const sec of entries) {
    const count = sectionCount(sec.slug);
    if (sec.slug !== null && count === 0 && state.section !== sec.slug) continue;
    const b = document.createElement('button');
    b.className = 'section-tab';
    b.setAttribute('aria-pressed', String(state.section === sec.slug));
    b.append(document.createTextNode(sec.name));
    const n = document.createElement('span');
    n.className = 'count';
    n.textContent = String(count);
    b.appendChild(n);
    b.onclick = () => {
      state.section = state.section === sec.slug ? null : sec.slug;
      syncUrl();
      render();
    };
    nav.appendChild(b);
  }
}

const CONTENT_OPTIONS = [
  { value: 'all', label: '全部' },
  { value: 'normal', label: '正常' },
  { value: 'sensitive', label: '非正常' },
];

function renderContentFilter() {
  const box = $('#content-filter');
  box.innerHTML = '';
  for (const opt of CONTENT_OPTIONS) {
    const b = document.createElement('button');
    b.className = 'seg';
    b.textContent = opt.label;
    b.setAttribute('aria-pressed', String(state.content === opt.value));
    b.onclick = () => setContent(opt.value);
    box.appendChild(b);
  }
}

function renderTags() {
  const nav = $('#tags');
  nav.innerHTML = '';
  const all = document.createElement('button');
  all.className = 'tag';
  all.textContent = '全部';
  all.setAttribute('aria-pressed', String(state.activeTag === null));
  all.onclick = () => { state.activeTag = null; render(); };
  nav.appendChild(all);

  for (const tag of state.tags) {
    const b = document.createElement('button');
    b.className = 'tag';
    b.textContent = tag.name;
    b.setAttribute('aria-pressed', String(state.activeTag === tag.name));
    b.onclick = () => { state.activeTag = state.activeTag === tag.name ? null : tag.name; render(); };
    nav.appendChild(b);
  }
}

// ---- lazy thumbnails ---------------------------------------------------
// Only cards near the viewport get their thumbnail loaded / frame captured.
// A grid of a few hundred videos would otherwise decode every clip at once.
const thumbObserver = new IntersectionObserver((entries) => {
  for (const entry of entries) {
    if (!entry.isIntersecting) continue;
    thumbObserver.unobserve(entry.target);
    const run = entry.target._loadThumb;
    if (run) run();
  }
}, { rootMargin: '300px 0px' });

function observeThumb(el, load) {
  el._loadThumb = load;
  thumbObserver.observe(el);
}

// Build an <img> for a card thumbnail and append it to `thumb`. On failure it
// removes itself and leaves the "无预览" text behind (after `onError`, if any).
function addThumbImg(thumb, src, alt, onLoad, onError) {
  const img = document.createElement('img');
  img.src = src;
  img.alt = alt || '';
  if (onLoad) img.onload = onLoad;
  img.onerror = () => {
    img.remove();
    if (onError) onError();
    thumb.textContent = '无预览';
  };
  thumb.appendChild(img);
  return img;
}

function renderGrid() {
  const grid = $('#grid');
  thumbObserver.disconnect();
  clearThumbQueue();
  grid.innerHTML = '';
  const visible = state.items.filter(matches);
  $('#empty').hidden = visible.length > 0;

  for (const item of visible) {
    const card = document.createElement('article');
    card.className = 'card';
    card.tabIndex = 0;
    card.setAttribute('role', 'button');
    card.onclick = () => openDetail(item);
    card.onkeydown = (e) => {
      if (e.key === 'Enter' || e.key === ' ') {
        e.preventDefault();
        openDetail(item);
      }
    };

    const thumb = document.createElement('div');
    thumb.className = 'thumb';
    const ref = item.cover || item.file;
    const isVid = isVideoRef(ref);
    const cover = isVid ? assetUrl(fileId(ref)) : assetUrl(fileId(ref), 480);
    const showDuration = (sec) => {
      if (!sec) return;
      const d = document.createElement('span');
      d.className = 'duration';
      d.textContent = formatDuration(sec);
      thumb.appendChild(d);
    };

    if (item.thumb) {
      // Server-generated poster (thumbs.sh), stored in R2. No decoding here.
      // A tiny blurred copy (LQIP) shows immediately; the full poster replaces
      // it when the card nears the viewport.
      const lqip = document.createElement('img');
      lqip.className = 'lqip';
      lqip.src = assetUrl(fileId(item.thumb), 32);
      lqip.alt = '';
      lqip.onerror = () => lqip.remove();
      thumb.appendChild(lqip);

      observeThumb(thumb, () => {
        addThumbImg(thumb, assetUrl(fileId(item.thumb), 480), item.title,
          () => { lqip.classList.add('hidden'); setTimeout(() => lqip.remove(), 300); },
          () => lqip.remove());
      });
      showDuration(item.duration);
    } else if (cover && isVid) {
      // No poster yet: capture a frame client-side (Telegram-style), falling
      // back to a plain <video> element if the capture fails.
      const id = fileId(ref);
      const showShot = (shot) => {
        thumb.textContent = '';
        addThumbImg(thumb, shot.dataUrl, item.title);
        showDuration(shot.duration || item.duration);
      };
      const fallbackVideo = () => {
        const vid = document.createElement('video');
        vid.src = cover;
        vid.muted = true;
        vid.playsInline = true;
        vid.preload = 'metadata';
        vid.className = 'thumb-video';
        vid.onloadedmetadata = () => { try { vid.currentTime = 0.1; } catch (_) {} };
        vid.onerror = () => { vid.remove(); thumb.textContent = '无预览'; };
        thumb.textContent = '';
        thumb.appendChild(vid);
        showDuration(item.duration);
      };
      if (thumbCache.has(id)) {
        const cached = thumbCache.get(id);
        if (cached) showShot(cached);
        else fallbackVideo();
      } else {
        thumb.textContent = '…';
        observeThumb(thumb, () => {
          getVideoThumb(id, cover).then((shot) => {
            if (!thumb.isConnected) return;
            if (shot) {
              showShot(shot);
            } else {
              fallbackVideo();
            }
          });
        });
      }
    } else if (cover) {
      observeThumb(thumb, () => addThumbImg(thumb, cover, item.title));
    } else {
      thumb.textContent = '无预览';
    }

    // Section badge only makes sense in the "all" view.
    const secName = sectionName(item);
    if (state.section === null && secName) {
      const badge = document.createElement('span');
      badge.className = 'thumb-badge';
      badge.textContent = secName;
      thumb.appendChild(badge);
    }

    const body = document.createElement('div');
    body.className = 'card-body';
    const title = document.createElement('p');
    title.className = 'card-title';
    title.textContent = item.title || '(未命名)';
    const meta = document.createElement('div');
    meta.className = 'card-meta';
    if (item.rating != null) {
      const r = document.createElement('span');
      r.className = 'rating';
      r.textContent = '★ ' + item.rating;
      meta.appendChild(r);
    }
    const names = tagNames(item);
    if (names.length) {
      const t = document.createElement('span');
      t.textContent = names.join(' · ');
      meta.appendChild(t);
    }
    body.append(title, meta);
    card.append(thumb, body);
    grid.appendChild(card);
  }
}

let detailIndex = -1;   // index into the currently visible list

function visibleItems() {
  return state.items.filter(matches);
}

// After a tag change, refresh the filter bar and the grid behind the dialog
// and re-derive detailIndex (stepDetail walks visibleItems() by index).
function syncAfterTagChange(item) {
  state.tags.sort((a, b) => a.name.localeCompare(b.name));
  renderTags();
  renderGrid();
  const idx = visibleItems().findIndex((i) => i.id === item.id);
  if (idx >= 0) detailIndex = idx;
}

// Tag editor inside the detail dialog: chips for the item's current tags
// (× removes that junction row), plus an input with a datalist of existing
// tag names. Typing a new name creates the tag, then links it to the item.
function buildTagEditor(item) {
  const wrap = document.createElement('div');
  wrap.className = 'tag-editor';

  const head = document.createElement('div');
  head.className = 'tag-editor-head';
  const label = document.createElement('span');
  label.className = 'tag-editor-label';
  label.textContent = '标签';
  head.appendChild(label);
  wrap.appendChild(head);

  const chips = document.createElement('div');
  chips.className = 'tag-chips';
  wrap.appendChild(chips);

  const form = document.createElement('form');
  form.className = 'tag-add-row';
  const input = document.createElement('input');
  input.type = 'text';
  input.placeholder = '添加标签，回车确认';
  input.setAttribute('aria-label', '添加标签');
  input.setAttribute('autocomplete', 'off');
  input.maxLength = 255;
  const listId = 'tag-options';
  input.setAttribute('list', listId);
  const datalist = document.createElement('datalist');
  datalist.id = listId;
  const addBtn = document.createElement('button');
  addBtn.type = 'submit';
  addBtn.className = 'nav-btn';
  addBtn.textContent = '添加';
  form.append(input, addBtn, datalist);
  wrap.appendChild(form);

  const status = document.createElement('p');
  status.className = 'tag-status';
  status.setAttribute('aria-live', 'polite');
  status.hidden = true;
  wrap.appendChild(status);

  const setStatus = (msg, isError) => {
    status.textContent = msg || '';
    status.hidden = !msg;
    status.classList.toggle('error', !!isError);
  };
  const setBusy = (busy) => {
    input.disabled = busy;
    addBtn.disabled = busy;
    chips.querySelectorAll('button').forEach((b) => { b.disabled = busy; });
  };

  const refreshOptions = () => {
    const taken = new Set(tagEntries(item).map((e) => e.name.toLowerCase()));
    datalist.innerHTML = '';
    for (const tag of state.tags) {
      if (taken.has(tag.name.toLowerCase())) continue;
      const opt = document.createElement('option');
      opt.value = tag.name;
      datalist.appendChild(opt);
    }
  };

  const refreshChips = () => {
    chips.innerHTML = '';
    const entries = tagEntries(item);
    if (!entries.length) {
      const none = document.createElement('span');
      none.className = 'tag-none';
      none.textContent = '暂无标签';
      chips.appendChild(none);
    }
    for (const entry of entries) {
      const chip = document.createElement('span');
      chip.className = 'tag-chip';
      chip.appendChild(document.createTextNode(entry.name));
      const rm = document.createElement('button');
      rm.type = 'button';
      rm.className = 'tag-remove';
      rm.textContent = '×';
      rm.title = `移除「${entry.name}」`;
      rm.setAttribute('aria-label', `移除标签 ${entry.name}`);
      rm.onclick = () => removeTag(entry);
      chip.appendChild(rm);
      chips.appendChild(chip);
    }
    refreshOptions();
  };

  async function removeTag(entry) {
    setBusy(true);
    setStatus('保存中…');
    try {
      await requestJSON('DELETE', `/items/items_tags/${entry.junctionId}`);
      item.tags = (item.tags || []).filter((t) => t.id !== entry.junctionId);
      refreshChips();
      syncAfterTagChange(item);
      setStatus(`已移除「${entry.name}」`);
    } catch (err) {
      setStatus(`保存失败：${err.message}`, true);
    } finally {
      setBusy(false);
    }
  }

  async function addTag(raw) {
    const name = (raw || '').trim();
    if (!name) return;
    if (tagEntries(item).some((e) => e.name.toLowerCase() === name.toLowerCase())) {
      setStatus(`已有标签「${name}」`, true);
      input.select();
      return;
    }
    setBusy(true);
    setStatus('保存中…');
    try {
      let tag = state.tags.find((t) => t.name.toLowerCase() === name.toLowerCase());
      if (!tag) {
        tag = await requestJSON('POST', '/items/tags', { name });
        state.tags.push(tag);
      }
      const junction = await requestJSON('POST', '/items/items_tags',
        { items_id: item.id, tags_id: tag.id });
      item.tags.push({ id: junction.id, tags_id: { id: tag.id, name: tag.name } });
      input.value = '';
      refreshChips();
      syncAfterTagChange(item);
      setStatus(`已添加「${tag.name}」`);
    } catch (err) {
      setStatus(`保存失败：${err.message}`, true);
    } finally {
      setBusy(false);
      if (input.isConnected) input.focus();
    }
  }

  form.addEventListener('submit', (e) => {
    e.preventDefault();
    addTag(input.value);
  });

  refreshChips();
  return wrap;
}

// ---- rename requests ---------------------------------------------------
// The gallery token may only CREATE rename_requests rows (no read), so the
// "already asked" state is remembered locally per item id.
const RENAME_KEY = 'renameRequested:';
const renameRequested = (id) => {
  try { return localStorage.getItem(RENAME_KEY + id) === '1'; } catch (_) { return false; }
};
const markRenameRequested = (id) => {
  try { localStorage.setItem(RENAME_KEY + id, '1'); } catch (_) {}
};

function buildRenameForm(item) {
  const wrap = document.createElement('div');
  wrap.className = 'rename-form';
  wrap.hidden = true;

  const titleLabel = document.createElement('label');
  titleLabel.className = 'rename-label';
  titleLabel.textContent = '新标题';
  const titleInput = document.createElement('input');
  titleInput.type = 'text';
  titleInput.className = 'rename-input';
  titleInput.maxLength = 200;
  titleInput.value = item.title || '';
  titleInput.setAttribute('aria-label', '新标题');

  const reasonLabel = document.createElement('label');
  reasonLabel.className = 'rename-label';
  reasonLabel.textContent = '理由（可选）';
  const reasonInput = document.createElement('textarea');
  reasonInput.className = 'rename-input rename-reason';
  reasonInput.rows = 2;
  reasonInput.maxLength = 500;
  reasonInput.setAttribute('aria-label', '申请理由');

  const row = document.createElement('div');
  row.className = 'rename-row';
  const submit = document.createElement('button');
  submit.type = 'submit';
  submit.className = 'nav-btn';
  submit.textContent = '提交申请';
  const cancel = document.createElement('button');
  cancel.type = 'button';
  cancel.className = 'nav-btn';
  cancel.textContent = '取消';
  row.append(submit, cancel);

  const status = document.createElement('p');
  status.className = 'tag-status';
  status.setAttribute('aria-live', 'polite');
  status.hidden = true;

  const form = document.createElement('form');
  form.append(titleLabel, titleInput, reasonLabel, reasonInput, row);
  wrap.append(form, status);

  const setStatus = (msg, isError) => {
    status.textContent = msg || '';
    status.hidden = !msg;
    status.classList.toggle('error', !!isError);
  };

  cancel.onclick = () => {
    wrap.hidden = true;
    setStatus('');
  };

  form.addEventListener('submit', async (e) => {
    e.preventDefault();
    const requested = titleInput.value.trim();
    const current = (item.title || '').trim();
    if (!requested) { setStatus('新标题不能为空', true); titleInput.focus(); return; }
    if (requested === current) { setStatus('新标题与当前标题相同', true); titleInput.focus(); return; }
    if (requested.length > 200) { setStatus('新标题不能超过 200 字', true); return; }
    submit.disabled = true;
    cancel.disabled = true;
    setStatus('提交中…');
    try {
      await requestJSON('POST', '/items/rename_requests', {
        item: item.id,
        current_title: current,
        requested_title: requested,
        reason: reasonInput.value.trim() || null,
      });
      markRenameRequested(item.id);
      setStatus('已提交，等待管理员审核');
      titleInput.disabled = true;
      reasonInput.disabled = true;
      submit.disabled = true;
      cancel.textContent = '关闭';
      cancel.disabled = false;
    } catch (err) {
      submit.disabled = false;
      cancel.disabled = false;
      setStatus(`提交失败：${err.message}`, true);
    }
  });

  return { wrap, titleInput };
}

function cleanupDetailMedia() {
  const body = $('#detail-body');
  const vid = body.querySelector('video');
  if (vid) {
    vid.pause();
    vid.removeAttribute('src');
    vid.load();
  }
  body.innerHTML = '';
}

function openDetail(item) {
  const dlg = $('#detail');
  const body = $('#detail-body');
  cleanupDetailMedia();
  body.scrollTop = 0;

  const list = visibleItems();
  detailIndex = list.findIndex((i) => i.id === item.id);

  const h2 = document.createElement('h2');
  h2.textContent = item.title || '(未命名)';
  body.appendChild(h2);

  const ref = item.file || item.cover;
  const mediaUrl = ref ? assetUrl(fileId(ref)) : null;
  if (mediaUrl) {
    const isVideo = isVideoRef(ref);
    const el = document.createElement(isVideo ? 'video' : 'img');
    el.className = 'media';
    el.src = mediaUrl;
    if (isVideo) { el.controls = true; el.playsInline = true; el.preload = 'metadata'; }
    body.appendChild(el);
  }

  const meta = document.createElement('dl');
  const rows = [
    ['日期', item.date_added ? new Date(item.date_added).toLocaleString() : '—'],
    ['评分', item.rating != null ? String(item.rating) : '—'],
    ['分区', sectionName(item) || '未分区'],
    ['内容', contentLabel(item.content)],
  ];
  for (const [k, v] of rows) {
    const dt = document.createElement('dt');
    dt.textContent = k;
    const dd = document.createElement('dd');
    dd.textContent = v;
    meta.append(dt, dd);
  }
  body.appendChild(meta);
  body.appendChild(buildTagEditor(item));

  if (item.notes) {
    const p = document.createElement('p');
    p.className = 'notes';
    p.textContent = item.notes;
    body.appendChild(p);
  }

  // Download + share link, like Telegram's media viewer.
  const actions = document.createElement('div');
  actions.className = 'detail-actions';
  if (mediaUrl) {
    const download = document.createElement('a');
    download.className = 'nav-btn';
    download.textContent = '下载';
    download.href = mediaUrl + '?download';
    download.setAttribute('download', '');
    actions.appendChild(download);
  }
  const share = document.createElement('button');
  share.className = 'nav-btn';
  share.textContent = '复制链接';
  share.onclick = async () => {
    const url = location.origin + location.pathname + '?item=' + encodeURIComponent(item.id);
    let ok = false;
    try {
      await navigator.clipboard.writeText(url);
      ok = true;
    } catch (_) {
      // Clipboard API needs a secure context / permission. Fall back to a
      // hidden textarea + execCommand, which still works in most browsers.
      try {
        const ta = document.createElement('textarea');
        ta.value = url;
        ta.style.position = 'fixed';
        ta.style.opacity = '0';
        document.body.appendChild(ta);
        ta.select();
        ok = document.execCommand('copy');
        ta.remove();
      } catch (_) { ok = false; }
    }
    if (ok) {
      share.textContent = '已复制';
      setTimeout(() => { share.textContent = '复制链接'; }, 1500);
    } else {
      // Last resort: show the link so it can be selected and copied by hand.
      let box = actions.querySelector('.share-url');
      if (!box) {
        box = document.createElement('input');
        box.className = 'share-url';
        box.value = url;
        box.readOnly = true;
        box.onclick = () => box.select();
        actions.appendChild(box);
      }
      box.select();
    }
  };
  actions.appendChild(share);

  const rename = buildRenameForm(item);
  const renameBtn = document.createElement('button');
  renameBtn.className = 'nav-btn';
  renameBtn.textContent = renameRequested(item.id) ? '已申请改名' : '申请改名';
  renameBtn.onclick = () => {
    rename.wrap.hidden = !rename.wrap.hidden;
    if (!rename.wrap.hidden) rename.titleInput.focus();
  };
  actions.appendChild(renameBtn);
  body.appendChild(actions);
  body.appendChild(rename.wrap);

  // Prev / next, like Telegram's media viewer.
  const nav = document.createElement('div');
  nav.className = 'detail-nav';
  const prev = document.createElement('button');
  prev.className = 'nav-btn';
  prev.textContent = '‹ 上一张';
  prev.disabled = detailIndex <= 0;
  prev.onclick = () => stepDetail(-1);
  const next = document.createElement('button');
  next.className = 'nav-btn';
  next.textContent = '下一张 ›';
  next.disabled = detailIndex < 0 || detailIndex >= list.length - 1;
  next.onclick = () => stepDetail(1);
  nav.append(prev, next);
  body.appendChild(nav);

  // showModal() throws InvalidStateError if the dialog is already open
  // (Firefox/Safari enforce this; Chromium tolerates it). Prev/next reuses the
  // same dialog, so only open it when it is closed.
  if (!dlg.open) dlg.showModal();
}

function stepDetail(delta) {
  const list = visibleItems();
  const i = detailIndex + delta;
  if (i < 0 || i >= list.length) return;
  openDetail(list[i]);
}

document.addEventListener('keydown', (e) => {
  const dlg = $('#detail');
  if (!dlg.open) return;
  // Arrow keys in the tag input move the text cursor, they must not step.
  const t = e.target;
  if (t && (t.tagName === 'INPUT' || t.tagName === 'TEXTAREA' || t.tagName === 'SELECT' || t.isContentEditable)) return;
  if (e.key === 'ArrowLeft') { e.preventDefault(); stepDetail(-1); }
  if (e.key === 'ArrowRight') { e.preventDefault(); stepDetail(1); }
});

function render() {
  renderSections();
  renderContentFilter();
  renderTags();
  renderGrid();
}

async function init() {
  try {
    const [items, tags, sections] = await Promise.all([
      getJSON('/items/items?fields=id,title,rating,notes,date_added,thumb.id,thumb.type,duration,cover.id,cover.type,cover.filename_download,file.id,file.type,file.filename_download,tags.id,tags.tags_id.id,tags.tags_id.name,section.id,section.name,section.slug,content&sort=-date_added&limit=-1'),
      getJSON('/items/tags?fields=id,name&sort=name&limit=-1'),
      getJSON('/items/sections?fields=id,name,slug,sort&sort=sort&limit=-1'),
    ]);
    state.items = items || [];
    state.tags = tags || [];
    state.sections = sections || [];

    const params = new URLSearchParams(location.search);
    const wantSection = params.get('section');
    state.section = wantSection && state.sections.some((s) => s.slug === wantSection) ? wantSection : null;
    const wantContent = params.get('content');
    state.content = wantContent === 'normal' || wantContent === 'sensitive' ? wantContent : 'all';
    render();

    // Deep link: /gallery/?item=<id> opens that item straight away. If the
    // URL's filters hide it, relax them so the item is shown.
    const wanted = params.get('item');
    if (wanted) {
      const hit = state.items.find((i) => String(i.id) === wanted);
      if (hit) {
        if (!visibleItems().includes(hit)) {
          state.section = null;
          state.content = 'all';
          state.activeTag = null;
          state.query = '';
          $('#search').value = '';
          render();
        }
        openDetail(hit);
      }
    }
  } catch (err) {
    const errEl = document.createElement('p');
    errEl.className = 'empty';
    errEl.textContent = `加载失败：${err.message}`;
    $('#grid').replaceChildren(errEl);
  }
}

let searchTimer = null;
$('#search').addEventListener('input', (e) => {
  const q = e.target.value.trim();
  clearTimeout(searchTimer);
  searchTimer = setTimeout(() => {
    state.query = q;
    renderGrid();
  }, 150);
});
$('#close').addEventListener('click', () => $('#detail').close());
$('#detail').addEventListener('click', (e) => { if (e.target.id === 'detail') $('#detail').close(); });
$('#detail').addEventListener('close', cleanupDetailMedia);

init();
