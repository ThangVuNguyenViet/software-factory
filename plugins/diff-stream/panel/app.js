// Diff Stream panel: oldest first, newest at the bottom like a chat log; filter by file type and workspace, Orca's own diff one click away.
(function () {
  var api = window.orca
  var stream = document.getElementById('stream')
  var empty = document.getElementById('empty')
    var wsSelect = document.getElementById('ws')
  var pauseBtn = document.getElementById('pause')
  var readBtn = document.getElementById('read')
  var viewer = document.getElementById('viewer')
  var PREFS = 'diff-stream:prefs'
  var PAGE = 60
  var THUMB_PX = 320
  var prefs = { kind: 'code', ws: '', scratch: false, unattr: false }
  try { Object.assign(prefs, JSON.parse(localStorage.getItem(PREFS) || '{}')) } catch (e) {}
  var entries = []
  var held = []
  var paused = false
  var lastReadAt = 0
  var limit = PAGE
  var pending = 0 // entries that arrived below the view while the reader was scrolled up
  var older = document.getElementById('more')
  var newer = document.getElementById('newer')

  function savePrefs() { try { localStorage.setItem(PREFS, JSON.stringify(prefs)) } catch (e) {} }
  function esc(s) { return String(s).replace(/[&<>"']/g, function (c) { return { '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c] }) }
  function wsName(p) { return p ? p.split('/').slice(-2).join('/') : '' }
  function ago(at) {
    var s = Math.max(0, Math.round((Date.now() - at) / 1000))
    return s < 60 ? s + 's ago' : s < 3600 ? Math.round(s / 60) + 'm ago' : s < 86400 ? Math.round(s / 3600) + 'h ago' : Math.round(s / 86400) + 'd ago'
  }
  function shown(e) {
    if (prefs.ws && e.workspacePath !== prefs.ws) return false
    if (e.scratch && !prefs.scratch) return false
    if (e.unattributed && !prefs.unattr) return false
    return prefs.kind === 'all' || e.kind === prefs.kind
  }
  function unreadCount() { return entries.filter(function (e) { return e.at > lastReadAt }).length }
  // A filter that hides entries says so, with one click back to everything.
  var hiddenNote = document.getElementById('hidden')
  var hiddenText = document.getElementById('hiddenText')
  function updateHidden() {
    var n = entries.length - entries.filter(shown).length
    hiddenNote.hidden = n === 0
    if (n) {
      var why = []
      if (prefs.kind !== 'all') why.push(prefs.kind === 'code' ? 'Code' : prefs.kind === 'docs' ? 'Docs' : 'Images')
      if (!prefs.scratch && entries.some(function (e) { return e.scratch })) why.push('scratch hidden')
      if (!prefs.unattr && entries.some(function (e) { return e.unattributed })) why.push('unattributed hidden')
      if (prefs.ws) why.push(wsName(prefs.ws))
      hiddenText.textContent = n + (n === 1 ? ' change' : ' changes') + ' hidden by the filter (' + why.join(', ') + ')'
    }
    empty.textContent = n ? 'Nothing here matches the filter.' : 'No changes yet.'
  }
  document.getElementById('showAll').addEventListener('click', function () {
    prefs.kind = 'all'; prefs.ws = ''; prefs.scratch = true; prefs.unattr = true; limit = PAGE; savePrefs(); rebuildWorkspaces(); renderAll('bottom')
  })
  function updateRead() {
    updateHidden()
    var n = unreadCount()
    readBtn.textContent = n ? 'Mark ' + n + ' read' : 'All read'
    readBtn.disabled = !n
  }

  // Every diff is drawn in full; the stream is read by scrolling.
  function renderDiff(el, patch) {
    if (window.Diff2HtmlUI) {
      var ui = new window.Diff2HtmlUI(el, patch, {
        drawFileList: false, matching: 'lines', outputFormat: 'line-by-line', highlight: true, wrapLines: true,
        fileContentToggle: false, synchronisedScroll: false, renderNothingWhenEmpty: false
      })
      ui.draw()
      ui.highlightCode()
    } else {
      el.textContent = patch
    }
  }

  // Orca limits a panel's requests; a stream with many images asks for many thumbnails at once.
  // Requests for images go one at a time, and one refused as rate_limited waits and tries again.
  function request(name, input, tries) {
    tries = tries === undefined ? 6 : tries
    return api.plugin.request(name, input).catch(function (err) {
      if (tries > 0 && err && err.code === 'rate_limited') {
        return new Promise(function (r) { setTimeout(r, Math.max(250, Number(err.retryAfterMs) || 1000)) }).then(function () { return request(name, input, tries - 1) })
      }
      throw err
    })
  }
  var imageQueue = Promise.resolve()
  function queued(job) {
    var run = imageQueue.then(job, job)
    imageQueue = run.catch(function () {})
    return run
  }

  // Images: pixels come in chunks from the worker; the panel makes the thumbnail and hands it back.
  function fetchImage(id) {
    var parts = []
    function next(offset) {
      return request('stream.image', { id: id, offset: offset }).then(function (r) {
        if (!r || r.missing) return null
        parts.push(r.chunk)
        var got = offset + r.chunk.length
        return got < r.total ? next(got) : parts.join('')
      })
    }
    return next(0)
  }
  function makeThumb(dataUrl) {
    return new Promise(function (resolve) {
      var img = new Image()
      img.onload = function () {
        var scale = Math.min(1, THUMB_PX / Math.max(img.naturalWidth, img.naturalHeight, 1))
        var c = document.createElement('canvas')
        c.width = Math.max(1, Math.round(img.naturalWidth * scale))
        c.height = Math.max(1, Math.round(img.naturalHeight * scale))
        c.getContext('2d').drawImage(img, 0, 0, c.width, c.height)
        var out = c.toDataURL('image/webp', 0.8)
        if (out.indexOf('data:image/webp') !== 0 || out.length > 60000) out = c.toDataURL('image/jpeg', 0.75)
        resolve(out)
      }
      img.onerror = function () { resolve(null) }
      img.src = dataUrl
    })
  }
  function loadThumb(e, img, note) {
    queued(function () {
    var stored = e.thumb ? request('stream.getThumb', { id: e.id }).then(function (r) { return r && r.data }) : Promise.resolve(null)
    return stored.then(function (data) {
      if (data) { img.src = data; return }
      return fetchImage(e.id).then(function (full) {
        if (!full) { note.textContent = 'Image no longer available'; img.remove(); return }
        return makeThumb(full).then(function (t) {
          img.src = t || full
          if (t) { e.thumb = true; return request('stream.thumb', { id: e.id, data: t }) }
        })
      })
    }).catch(function () { note.textContent = 'Image no longer available' })
    })
  }
  function openViewer(e) {
    viewer.hidden = false
    viewer.innerHTML = '<p class="muted">Loading ' + esc(e.file) + '…</p>'
    fetchImage(e.id).then(function (full) {
      viewer.innerHTML = full ? '<img alt="' + esc(e.file) + '" src="' + full + '"><p>' + esc(e.file) + '</p>' : '<p>Image no longer available</p>'
    })
  }
  viewer.addEventListener('click', function () { viewer.hidden = true; viewer.innerHTML = '' })
  document.addEventListener('keydown', function (ev) { if (ev.key === 'Escape') { viewer.hidden = true; viewer.innerHTML = '' } })

  function card(e) {
    var div = document.createElement('article')
    div.className = 'entry' + (e.at > lastReadAt ? ' unread' : '')
    div.dataset.id = e.id
    var counts = e.kind === 'image' ? '<span class="muted">viewed</span>' : '<span class="add">+' + e.added + '</span><span class="del">-' + e.removed + '</span>'
    var flags = (e.truncated ? '<span class="flag">cut to fit</span>' : '') + (e.redacted ? '<span class="flag">secret hidden</span>' : '')
    div.innerHTML =
      '<div class="meta"><span class="dot" aria-hidden="true"></span><span class="file">' + esc(e.file) + '</span>' + counts + flags +
      '<span class="muted">' + esc(wsName(e.workspacePath)) + ' · ' + esc(e.agent) + (e.source === 'git' ? ' (turn)' : '') + (e.host ? ' · ' + esc(e.host) : '') + (e.scratch ? ' · scratch' : '') + ' · <time data-at="' + e.at + '">' + ago(e.at) + '</time></span>' +
      (e.kind !== 'image' && !e.host ? '<button class="chip open" data-open="' + esc(e.id) + '" title="Open this file\'s diff in Orca, where you can add notes for the AI">Open diff</button>' : '') +
      '</div><div class="body"></div>'
    var body = div.querySelector('.body')
    if (e.kind === 'image') {
      var img = document.createElement('img')
      img.className = 'thumb'
      img.alt = e.file
      img.title = 'Show full size'
      img.addEventListener('click', function () { openViewer(e) })
      var note = document.createElement('p')
      note.className = 'muted note'
      body.appendChild(img)
      body.appendChild(note)
      loadThumb(e, img, note)
    } else {
      renderDiff(body, e.patch)
    }
    return div
  }

  function rebuildWorkspaces() {
    var seen = {}
    entries.forEach(function (e) { if (e.workspacePath) seen[e.workspacePath] = true })
    wsSelect.innerHTML = '<option value="">All workspaces</option>' + Object.keys(seen).sort().map(function (p) {
      return '<option value="' + esc(p) + '">' + esc(wsName(p)) + '</option>'
    }).join('')
    if (prefs.ws && !seen[prefs.ws]) { prefs.ws = ''; savePrefs() } // a workspace with no entries must not hide the rest
    wsSelect.value = prefs.ws
  }

  // ---- scrolling: the newest entry is at the bottom ----
  function scrollHeight() { return document.documentElement.scrollHeight }
  function nearBottom() { return scrollHeight() - window.innerHeight - window.scrollY <= window.innerHeight } // within a screen
  function toBottom() { window.scrollTo(0, scrollHeight()) }
  function updateNewer() {
    newer.hidden = pending === 0
    newer.textContent = pending + ' new'
  }
  /** The first card in view and where it sits, so a redraw can put it back. */
  function anchor() {
    var cards = stream.children
    for (var i = 0; i < cards.length; i++) {
      var r = cards[i].getBoundingClientRect()
      if (r.bottom > 0) return { id: cards[i].dataset.id, top: r.top }
    }
    return null
  }
  function restore(a) {
    if (!a) return
    var c = stream.querySelector('[data-id="' + CSS.escape(a.id) + '"]')
    if (c) window.scrollBy(0, c.getBoundingClientRect().top - a.top)
  }
  function olderLabel(start) { older.hidden = start <= 0; older.textContent = 'Show ' + Math.min(PAGE, Math.max(start, 0)) + ' older' }

  // mode: 'bottom' opens at the newest entry, 'keep' leaves the reader where they were.
  function renderAll(mode) {
    var a = mode === 'keep' ? anchor() : null
    stream.innerHTML = ''
    var list = entries.filter(shown)
    var start = Math.max(0, list.length - limit)
    list.slice(start).forEach(function (e) { stream.appendChild(card(e)) })
    empty.hidden = list.length > 0
    olderLabel(start)
    document.querySelectorAll('.chip[data-kind]').forEach(function (b) { b.classList.toggle('on', b.dataset.kind === prefs.kind) })
    syncToggles()
    pending = 0
    updateNewer()
    updateRead()
    if (mode === 'bottom') toBottom()
    else restore(a)
    fillIfShort()
  }
  // A short list leaves no room to scroll up for older entries, so bring them in until the page fills.
  function fillIfShort() {
    var guard = 0
    while (!older.hidden && scrollHeight() > 0 && scrollHeight() <= window.innerHeight && guard++ < 20) showOlder()
  }
  /** Older entries go in above, and the view stays on what the reader was looking at. */
  function showOlder() {
    var list = entries.filter(shown)
    var end = list.length - stream.children.length
    if (end <= 0) { older.hidden = true; return }
    var from = Math.max(0, end - PAGE)
    var before = scrollHeight()
    var y = window.scrollY
    var frag = document.createDocumentFragment()
    list.slice(from, end).forEach(function (e) { frag.appendChild(card(e)) })
    stream.insertBefore(frag, stream.firstChild)
    limit += end - from
    olderLabel(from)
    window.scrollTo(0, y + (scrollHeight() - before))
  }

  function addEntries(list) {
    var stick = nearBottom()
    var fresh = false
    var reorder = false
    var newShown = 0
    var last = entries.length ? entries[entries.length - 1].at : -1
    var have = {}
    entries.forEach(function (x) { have[x.id] = true })
    list.forEach(function (e) {
      if (e.replaces) { // a richer source reported the change the watcher had shown: it takes that card's place
        var old = entries.findIndex(function (x) { return x.id === e.replaces })
        if (old >= 0) { entries.splice(old, 1); delete have[e.replaces]; var card0 = stream.querySelector('[data-id="' + CSS.escape(e.replaces) + '"]'); if (card0) card0.remove() }
      }
      if (have[e.id]) return
      have[e.id] = true
      if (e.at < last) reorder = true // history read back by the worker, not the next change
      else last = e.at
      entries.push(e)
      if (e.workspacePath && !wsSelect.querySelector('option[value="' + CSS.escape(e.workspacePath) + '"]')) fresh = true
      if (!shown(e)) return
      newShown++
      if (reorder) return
      stream.appendChild(card(e))
      empty.hidden = true
    })
    if (reorder) entries.sort(function (a, b) { return a.at - b.at })
    if (entries.length > 400) entries.splice(0, entries.length - 400)
    if (fresh) rebuildWorkspaces()
    if (reorder) {
      renderAll(stick ? 'bottom' : 'keep')
      if (!stick) { pending = newShown; updateNewer() }
      return
    }
    if (stick) {
      while (stream.children.length > limit) stream.removeChild(stream.firstChild)
      olderLabel(entries.filter(shown).length - stream.children.length)
      toBottom()
    } else if (newShown) {
      pending += newShown
      updateNewer()
    }
    updateRead()
  }

  function syncToggles() {
    ;[['scratch', 'scratch'], ['unattr', 'unattr']].forEach(function (p) {
      var b = document.getElementById(p[0])
      b.classList.toggle('on', Boolean(prefs[p[1]]))
      b.setAttribute('aria-pressed', prefs[p[1]] ? 'true' : 'false')
    })
  }
  ;['scratch', 'unattr'].forEach(function (k) {
    document.getElementById(k).addEventListener('click', function () { prefs[k] = !prefs[k]; limit = PAGE; savePrefs(); renderAll('bottom') })
  })
  document.querySelectorAll('.chip[data-kind]').forEach(function (b) {
    b.addEventListener('click', function () { prefs.kind = b.dataset.kind; limit = PAGE; savePrefs(); renderAll('bottom') })
  })
  wsSelect.addEventListener('change', function () { prefs.ws = wsSelect.value; limit = PAGE; savePrefs(); renderAll('bottom') })
  older.addEventListener('click', showOlder)
  newer.addEventListener('click', function () { pending = 0; updateNewer(); toBottom() })
  // Older entries load as the reader scrolls up to the top; the button hides once the reader is back near the bottom.
  window.addEventListener('scroll', function () {
    if (!older.hidden && window.scrollY < 600) showOlder()
    if (nearBottom()) { pending = 0; updateNewer() }
  }, { passive: true })
  // Pictures and diffs settle after they are drawn; a reader at the bottom stays at the bottom.
  var stuck = true
  window.addEventListener('scroll', function () { stuck = nearBottom() }, { passive: true })
  if (window.ResizeObserver) new window.ResizeObserver(function () { if (stuck) toBottom() }).observe(stream)
  pauseBtn.addEventListener('click', function () {
    paused = !paused
    pauseBtn.classList.toggle('on', paused)
    pauseBtn.textContent = paused ? 'Resume (' + held.length + ')' : 'Pause'
    if (!paused) { var h = held; held = []; addEntries(h) }
  })
  readBtn.addEventListener('click', function () {
    lastReadAt = entries.length ? entries[entries.length - 1].at : Date.now()
    api.plugin.request('stream.markRead', { at: lastReadAt })
    document.querySelectorAll('article.unread').forEach(function (a) { a.classList.remove('unread') })
    updateRead()
  })
  document.getElementById('clear').addEventListener('click', function () {
    entries = []; held = []; api.plugin.request('stream.clear', {}); rebuildWorkspaces(); renderAll('bottom')
  })
  stream.addEventListener('click', function (ev) {
    var b = ev.target.closest('[data-open]')
    if (!b) return
    b.disabled = true
    api.plugin.request('stream.openDiff', { id: b.dataset.open }).then(function (r) {
      b.disabled = false
      b.textContent = r && r.opened ? 'Opened' : 'Not opened'
    }, function () { b.disabled = false; b.textContent = 'Not opened' })
  })
  setInterval(function () {
    document.querySelectorAll('time[data-at]').forEach(function (t) { t.textContent = ago(Number(t.dataset.at)) })
  }, 30000)

  // Match Orca's editor font.
  if (api.host && api.host.call) {
    api.host.call('editor.readTypography', {}).then(function (t) {
      if (!t) return
      document.documentElement.style.setProperty('--ds-mono', t.cssFontFamily)
      document.documentElement.style.setProperty('--ds-size', Math.max(10, t.fontSize - 1) + 'px')
    }, function () {})
  }

  api.plugin.on('stream.entries', function (p) {
    var list = (p && p.entries) || []
    if (paused) { held = held.concat(list); pauseBtn.textContent = 'Resume (' + held.length + ')'; return }
    addEntries(list)
  })
  api.plugin.on('stream.cleared', function () { entries = []; held = []; rebuildWorkspaces(); renderAll('bottom') })
  // The worker answers in pieces (Orca refuses a panel answer over 1 MiB); the first fills the screen,
  // the rest are merged in as they arrive. A failed request is retried, then said, never shown as an empty stream.
  function loadStream(offset, attempt, merge) {
    api.plugin.request('stream.list', { offset: offset }).then(function (r) {
      var got = (r && r.entries) || []
      if (!offset && !merge) {
        entries = got.slice().reverse().sort(function (a, b) { return a.at - b.at }) // the worker sends newest first; ties keep arrival order
        lastReadAt = (r && r.lastReadAt) || 0
        rebuildWorkspaces()
        renderAll('bottom')
      } else {
        var stick = nearBottom()
        var have = {}
        entries.forEach(function (e) { have[e.id] = true })
        var newest = entries.length ? entries[entries.length - 1].at : -1
        var fresh = got.slice().reverse().filter(function (e) { return !have[e.id] })
        fresh.forEach(function (e) { entries.push(e) })
        entries.sort(function (a, b) { return a.at - b.at })
        rebuildWorkspaces()
        renderAll(stick ? 'bottom' : 'keep')
        if (!stick) { pending = fresh.filter(function (e) { return e.at > newest && shown(e) }).length; updateNewer() }
      }
      if (r && typeof r.next === 'number') loadStream(r.next, 0, merge)
    }, function (err) {
      if (attempt < 3) { setTimeout(function () { loadStream(offset, attempt + 1, merge) }, 1000 * (attempt + 1)); return }
      if (merge) return
      empty.hidden = false
      empty.textContent = 'The stream could not be loaded' + (err && err.message ? ': ' + err.message : '') + '. Close and reopen this tab to try again.'
    })
  }
  loadStream(0, 0, false)
  // A panel that was open while the worker restarted, or whose posts were refused, would stay behind: every 10 s
  // it asks for the newest entry and, when it does not have it, merges the stream in again.
  setInterval(function () {
    api.plugin.request('stream.head', {}).then(function (h) {
      if (!h || paused) return
      if (h.id && !entries.some(function (e) { return e.id === h.id })) loadStream(0, 0, true)
      else if (!h.id && entries.length && !held.length) { entries = []; rebuildWorkspaces(); renderAll('bottom') } // the worker's stream was cleared
    }, function () {})
  }, 10000)
})()
