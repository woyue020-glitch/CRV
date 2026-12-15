// Gallery frontend for the Directus media library.
// All requests go to /api/* which Caddy proxies to Directus with a read-only
// token injected server-side. The browser never sees the token.

const API = '/api';
const state = { items: [], tags: [], activeTag: null, query: '' };

const $ = (sel) => document.querySelector(sel);

async function getJSON(path) {
  const res = await fetch(API + path, { headers: { Accept: 'application/json' } });
  if (!res.ok) throw new Error(`${res.status} ${res.statusText}`);
  const json = await res.json();
  return json.data;
}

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

function tagNames(item) {
  return (item.tags || []).map((t) => t.tags_id && t.tags_id.name).filter(Boolean);
}

function matches(item) {
  if (state.activeTag && !tagNames(item).includes(state.activeTag)) return false;
  if (!state.query) return true;
  const q = state.query.toLowerCase();
  return (
    (item.title || '').toLowerCase().includes(q) ||
    (item.notes || '').toLowerCase().includes(q)
  );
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

function renderGrid() {
  const grid = $('#grid');
  grid.innerHTML = '';
  const visible = state.items.filter(matches);
  $('#empty').hidden = visible.length > 0;

  for (const item of visible) {
    const card = document.createElement('article');
    card.className = 'card';
    card.tabIndex = 0;
    card.onclick = () => openDetail(item);
    card.onkeydown = (e) => { if (e.key === 'Enter') openDetail(item); };

    const thumb = document.createElement('div');
    thumb.className = 'thumb';
    const ref = item.cover || item.file;
    const cover = assetUrl(fileId(ref), 480);
    if (cover && isVideoRef(ref)) {
      // Video: show the first frame as a silent, non-interactive preview.
      const vid = document.createElement('video');
      vid.src = cover;
      vid.muted = true;
      vid.playsInline = true;
      vid.preload = 'metadata';
      vid.className = 'thumb-video';
      vid.onloadeddata = () => { try { vid.currentTime = 0.1; } catch (_) {} };
      vid.onerror = () => { vid.remove(); thumb.textContent = '无预览'; };
      thumb.appendChild(vid);
    } else if (cover) {
      const img = document.createElement('img');
      img.src = cover;
      img.loading = 'lazy';
      img.alt = item.title || '';
      img.onerror = () => { img.remove(); thumb.textContent = '无预览'; };
      thumb.appendChild(img);
    } else {
      thumb.textContent = '无预览';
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

function openDetail(item) {
  const dlg = $('#detail');
  const body = $('#detail-body');
  body.innerHTML = '';

  const h2 = document.createElement('h2');
  h2.textContent = item.title || '(未命名)';
  body.appendChild(h2);

  const ref = item.file || item.cover;
  if (ref) {
    const url = assetUrl(fileId(ref));
    const isVideo = isVideoRef(ref);
    const el = document.createElement(isVideo ? 'video' : 'img');
    el.className = 'media';
    el.src = url;
    if (isVideo) { el.controls = true; el.preload = 'metadata'; }
    body.appendChild(el);
  }

  const dl = document.createElement('dl');
  const rows = [
    ['日期', item.date_added ? new Date(item.date_added).toLocaleString() : '—'],
    ['评分', item.rating != null ? String(item.rating) : '—'],
    ['标签', tagNames(item).join('、') || '—'],
  ];
  for (const [k, v] of rows) {
    const dt = document.createElement('dt');
    dt.textContent = k;
    const dd = document.createElement('dd');
    dd.textContent = v;
    dl.append(dt, dd);
  }
  body.appendChild(dl);

  if (item.notes) {
    const p = document.createElement('p');
    p.className = 'notes';
    p.textContent = item.notes;
    body.appendChild(p);
  }

  dlg.showModal();
}

function render() {
  renderTags();
  renderGrid();
}

async function init() {
  try {
    const [items, tags] = await Promise.all([
      getJSON('/items/items?fields=id,title,rating,notes,date_added,cover.id,cover.type,cover.filename_download,file.id,file.type,file.filename_download,tags.tags_id.name&sort=-date_added&limit=200'),
      getJSON('/items/tags?fields=id,name&sort=name&limit=200'),
    ]);
    state.items = items || [];
    state.tags = tags || [];
    render();
  } catch (err) {
    $('#grid').innerHTML = `<p class="empty">加载失败：${err.message}</p>`;
  }
}

$('#search').addEventListener('input', (e) => { state.query = e.target.value.trim(); renderGrid(); });
$('#close').addEventListener('click', () => $('#detail').close());
$('#detail').addEventListener('click', (e) => { if (e.target.id === 'detail') $('#detail').close(); });

init();
