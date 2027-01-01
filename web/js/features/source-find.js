// The one search for sources: to add one in the Sources panel, and to cite one from the text.
function paperBy(paper) { // Kim et al. 2021
  const names = paper.authors.map(n => n.includes(',') ? n.split(',')[0] : n.split(/\s+/).at(-1))
  return [names.length > 2 || paper.more_authors ? t('sources.etAl', { name: names[0] }) : names.join(' & '), paper.year].filter(Boolean).join(' ')
}
function paperEntry(entries, paper) { // the project entry of a found paper
  const doi = zoteroNormDoi(paper.doi), title = zoteroNorm(paper.title)
  const arxiv = citeArxiv({ doi: paper.doi })
  return entries.find(e => doi && doi === zoteroNormDoi(e.doi) || arxiv && arxiv === citeArxiv(e)) ||
    entries.find(e => !(doi && e.doi) && title && title === zoteroNorm(e.title) && (!paper.year || !e.year || e.year.includes(paper.year))) || null
}
const PAPER_KINDS = { article: 'sources.kindArticle', review: 'sources.kindReview', preprint: 'sources.kindPreprint', book: 'sources.kindBook', 'book-chapter': 'sources.kindChapter', dissertation: 'sources.kindThesis', report: 'sources.kindReport' }
const PAPER_SORTS = { '': 'sources.sortBest', cited: 'sources.sortCited', new: 'sources.sortNew' }
const PAPER_LANGS = ['en', 'de', 'fr', 'es', 'it', 'nl', 'pl', 'pt', 'zh', 'ja']
const paperNumber = n => n.toLocaleString(document.documentElement.lang || undefined)
const paperLang = code => new Intl.DisplayNames([document.documentElement.lang || 'en'], { type: 'language' }).of(code)
const paperNarrowed = f => !!(f.from || f.to || f.kinds?.length || f.author || f.cited || f.lang || f.titleOnly || f.free)
const paperAsk = f => new URLSearchParams(Object.entries({ q: f.q, year_from: f.from, year_to: f.to, type: f.kinds?.join(','), author: f.author, cited: f.cited, language: f.lang, title: f.titleOnly, free: f.free, sort: f.sort }).filter(([, v]) => v))

// The funnel beside the field, as in the side panels, with everything that narrows or sorts. A finished change searches again.
function mountPaperFilters(state, changed) {
  const button = icoBtn('paperTune', '<svg class="funnel" width="15" height="15" viewBox="0 0 16 16" fill="none" stroke="currentColor" stroke-width="1.5" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M2 3h12l-4.5 5.4V13l-3 1.5V8.4L2 3z"/></svg>')
  const pop = el('aside', 'panelMenu'), box = el('div', 'panelOptions'), none = el('div', 'histEmpty', t('sources.noOptions')), parts = [], paints = []
  const paint = () => {
    for (const run of paints) run()
    const on = paperNarrowed(state) || !!state.sort
    frame.reset.disabled = !on; button.classList.toggle('has-filters', on)
  }
  const done = () => { paint(); changed() }
  const part = (name, ...rows) => { // rows: [what the search field finds, node]
    const group = el('div', 'paperPart')
    group.setAttribute('role', 'group'); group.setAttribute('aria-label', t(name))
    group.append(el('div', 'mh', t(name)), ...rows.map(r => r[1])); box.append(group); parts.push({ group, name: t(name).toLowerCase(), rows })
  }
  const field = (key, name, hint, number = true) => { // key: in state
    const inp = el('input')
    inp.type = number ? 'number' : 'text'; inp.placeholder = t(hint); inp.setAttribute('aria-label', t(name) + (hint === name ? '' : ': ' + inp.placeholder))
    if (number) inp.min = 0; else inp.maxLength = 100
    inp.onchange = () => {
      const value = number ? Math.max(0, Math.min(key === 'cited' ? 1e7 : 2200, Math.floor(+inp.value) || 0)) : inp.value.trim()
      if (value !== (state[key] || (number ? 0 : ''))) { state[key] = value; done() }
    }
    paints.push(() => { inp.value = state[key] || '' })
    return inp
  }
  const fields = (...inputs) => { const r = el('div', 'sideSearch'); r.append(...inputs); return ['', r] }
  const option = (label, on, pick, hint = '') => {
    const b = filterOption(el('span', 'reviewName', label))
    if (hint) b.title = t(hint)
    b.onclick = () => { pick(!on()); done() }
    paints.push(() => b.setAttribute('aria-pressed', String(on())))
    return [label.toLowerCase(), b]
  }
  part('sources.sort', ...Object.entries(PAPER_SORTS).map(([value, label]) => option(t(label), () => (state.sort || '') === value, () => { state.sort = value })))
  part('sources.year', fields(field('from', 'sources.year', 'sources.fromYear'), field('to', 'sources.year', 'sources.toYear')))
  part('sources.author', fields(field('author', 'sources.author', 'sources.authorPh', false)))
  part('sources.content', option(t('sources.titleOnly'), () => !!state.titleOnly, on => { state.titleOnly = on }, 'sources.titleOnlyHint'), option(t('sources.onlyFree'), () => !!state.free, on => { state.free = on }, 'sources.onlyFreeHint'))
  part('sources.kind', ...Object.entries(PAPER_KINDS).map(([kind, label]) => option(t(label), () => !!state.kinds?.includes(kind), on => { state.kinds = Object.keys(PAPER_KINDS).filter(k => k === kind ? on : state.kinds?.includes(k)) })))
  part('sources.citations', fields(field('cited', 'sources.citations', 'sources.leastPh')))
  part('sources.language', ...PAPER_LANGS.map(code => option(paperLang(code), () => state.lang === code, on => { state.lang = on ? code : '' })))
  box.append(none); pop.append(box)
  pop.popover = 'auto'; pop.setAttribute('role', 'dialog'); pop.setAttribute('aria-label', t('docs.sfTitle'))
  button.type = 'button'; button.title = t('docs.sfTitle'); button.setAttribute('aria-label', button.title); button.setAttribute('aria-haspopup', 'dialog'); button.setAttribute('aria-expanded', 'false')
  button.popoverTargetElement = pop
  const frame = filterMenu(pop, button, 'sources.findFilter', {
    render: q => {
      for (const { group, name, rows } of parts) {
        const all = name.includes(q)
        for (const [words, row] of rows) row.hidden = !all && !(words && words.includes(q))
        group.hidden = rows.every(r => r[1].hidden)
      }
      none.hidden = parts.some(p => !p.group.hidden)
    },
    clearAll: () => { Object.assign(state, { from: 0, to: 0, kinds: [], author: '', cited: 0, lang: '', titleOnly: false, free: false, sort: '' }); done() },
  })
  paint()
  return { button, pop }
}

// entries(): of the project's .bib files, fresh. now: those known at once. zotero(item), paste(BibTeX) and own(title) add in other ways, web: false for a proposal.
// add(paper) and cite(entry) may reject: the message lands at the paper.
// Without cite the pane stays open and add() shows the paper elsewhere at once; coming(paper): it is still on its way.
function mountPaperFind(pane, { state, entries, now, canAdd, coming = () => false, add, cite, zotero, paste, own, upload, connect, connectMendeley, web = true }) {
  pane.replaceChildren()
  pane.classList.add('paperPane')
  const form = el('form', 'paperHead'), field = el('div', 'paperField'), inp = el('input'), clear = icoBtn('qClear', ICO_X), total = el('span', 'paperTotal'), out = el('div', 'paperList'), foot = el('div', 'paperFoot'), wrong = el('span', 'zoteroErr'), pick = el('button', 'btn')
  inp.type = 'search'; inp.value = state.q || ''; inp.placeholder = t(web ? 'sources.findPh' : 'sources.filter'); inp.maxLength = 300; inp.autocomplete = 'off'; inp.enterKeyHint = 'search'
  inp.setAttribute('aria-label', inp.placeholder)
  const filters = mountPaperFilters(state, () => { if (state.papers || inp.value.trim() || state.author) start() })
  clear.type = 'button'; clear.title = t('docs.clearSearch'); clear.setAttribute('aria-label', clear.title)
  clear.onclick = () => { inp.value = ''; start(); inp.focus() }
  field.append(navGlyph(navIcons.search), inp, clear)
  form.append(field, ...web ? [filters.button] : [])
  out.setAttribute('aria-live', 'polite'); total.setAttribute('role', 'status')
  const first = el('div', 'paperStart') // before the first search: only the field, and a place for a PDF one already has
  const ways = el('div', 'paperWays'), way = (glyph, name, hint, run, tip) => {
    const b = el('button', 'galDrop'), info = el('span', 'galInfo'), icon = el('span', 'galIco')
    b.type = 'button'; b.onclick = run; icon.innerHTML = glyph
    info.append(el('b', null, t(name))); if (tip) b.title = t(hint); else info.append(el('span', null, t(hint))); b.append(icon, info); ways.append(b)
  }
  if (upload) way(welcomeIcon(wIco('upload'), 20), 'sources.uploadPdf', 'sources.dropPdf', () => upload())
  if (connect) way(svgI('<path d="M3.500 3h9L3.500 13h9"/>'), 'sources.connect', 'sources.connectHint', connect, true)
  if (connectMendeley) way(svgI('<path d="M3 13V3l5 6 5-6v10"/>'), 'mendeley.connectSource', 'sources.connectHint', connectMendeley, true)
  if (own && canAdd()) {
    const write = el('form', 'paperWrite'), name = el('input'), key = el('input'), take = el('button', 'btn primary', t('sources.addSource')), back = el('button', 'btn', t('common.cancel')), bad = el('span', 'zoteroErr')
    let chosen = false // the key follows the title until one writes it oneself
    const field = (text, inp, cls) => { const box = el('label', 'paperLabel ' + cls); box.append(el('span', null, text), inp); inp.type = 'text'; inp.required = true; inp.autocomplete = 'off'; return box }
    const taken = () => [...known.map(e => e.key).filter(Boolean)]
    const suggest = () => { if (!chosen) { const base = citeTitleKey(name.value); key.value = base && citeFreeKey(base, taken()) } }
    const check = () => {
      const value = key.value.trim()
      bad.textContent = !value ? '' : !/^[\w:.-]+$/.test(value) ? t('editor.entryKeyInvalid') : taken().some(k => k.toLowerCase() === value.toLowerCase()) ? t('sources.keyUsed') : ''
      key.setAttribute('aria-invalid', String(!!bad.textContent))
      return !bad.textContent
    }
    const turn = on => { pane.classList.toggle('writing', on); if (on) { name.focus(); refresh().then(() => { suggest(); check() }, () => {}) } else inp.focus() }
    name.maxLength = 500; key.maxLength = 200; key.spellcheck = false; key.autocapitalize = 'none'; bad.setAttribute('role', 'alert')
    name.oninput = () => { suggest(); check() }
    key.oninput = () => { chosen = !!key.value; check() }
    take.type = 'submit'; back.type = 'button'; back.onclick = () => turn(false)
    write.onkeydown = e => { if (e.key === 'Escape') { e.preventDefault(); e.stopPropagation(); turn(false) } }
    write.onsubmit = async e => {
      e.preventDefault()
      const title = name.value.trim()
      if (!title || take.disabled || !check()) return
      take.disabled = true
      try { await own(title, key.value.trim()) } catch (e) { bad.textContent = e.detail?.code === 'key_used' ? t('sources.keyUsed') : citeLookupError(e) } finally { take.disabled = false }
    }
    const end = el('div', 'paperEnd'); end.append(bad, back, take)
    write.append(field(t('editor.field_title'), name, ''), field(t('editor.entryKey'), key, 'ofKey'), end); first.append(write)
    way(ICO_EDIT, 'sources.ownSource', 'sources.ownSourceHint', () => turn(true), true)
  }
  if (ways.childElementCount) first.append(ways)
  if (upload) {
    pane.ondragover = e => { if (e.dataTransfer?.types?.includes('Files')) { e.preventDefault(); e.stopPropagation(); e.dataTransfer.dropEffect = 'copy' } }
    pane.ondrop = e => { if (e.dataTransfer?.files.length) { e.preventDefault(); e.stopPropagation(); upload([...e.dataTransfer.files]) } }
  }
  pick.type = 'button'; pick.classList.add('primary')
  wrong.setAttribute('role', 'alert'); foot.append(total, wrong)
  foot.append(pick)
  pane.append(form, first, out, foot, filters.pop)

  // Three kinds share the list: own sources (only to cite one), those of the member's Zotero and Mendeley, and papers of the catalogues.
  let known = [], zot = state.zotero || [], seq = 0, asking = '', failed = null, webError = null, moved = false, typing = false, timer = 0 // typing: this search came by itself, so Enter does not take its only paper yet
  const words = () => (state.q || '').toLowerCase().split(/\s+/).filter(Boolean)
  const mine = () => {
    if (!cite) return []
    const doi = zoteroNormDoi(state.q), all = known.filter(e => !e.wrong || e.wrong.kind === 'double'), many = new Set(all.map(e => e.path)).size > 1
    return srcGroups(all).map(g => srcHere(g)[0]).filter(e => doi && doi === zoteroNormDoi(e.doi) || words().every(w => (srcWords(e) + ' ' + e.path.toLowerCase()).includes(w))).slice(0, 80)
      .map(e => ({ id: 'own|' + e.path + '|' + e.key, entry: e, title: srcNameOf(e), about: [srcPeople(e), (/\d{4}/.exec(e.year) || [''])[0], '@' + e.key, many && e.path] }))
  }
  const ofZotero = () => zot.map(z => ({ id: 'z|' + [bibFrom(z), z.library_type, z.library_id, z.item_key].join('|'), zotero: z, title: z.title, year: z.year, doi: z.doi || '', about: [z.authors, z.year, z.library_name] }))
  const groups = () => {
    const own = mine(), theirs = ofZotero().filter(z => !own.some(o => o.entry === paperEntry(known, z)))
    return { own, theirs, web: (state.papers || []).filter(p => !own.some(o => o.entry === paperEntry(known, p))) }
  }
  const items = () => { const { own, theirs, web } = groups(); return [...own, ...theirs, ...web] }
  const itemOf = id => id ? items().find(p => p.id === id) : null, cardOf = id => [...out.querySelectorAll('.paperCard')].find(card => card.dataset.id === id)
  const act = paper => { // what the button does with it now: { label, run }
    const entry = paper.entry || paperEntry(known, paper)
    if (cite && entry) return { label: t('sources.cite'), run: () => cite(entry) }
    if (entry || coming(paper)) return { label: t('sources.inProject') }
    const take = paper.zotero ? () => zotero(paper.zotero) : () => add(paper)
    return canAdd() ? { label: t(cite ? 'sources.addCite' : 'sources.addSource'), run: () => cite ? take().then(refresh) : take() } : null
  }
  const paintPick = () => {
    const paper = itemOf(state.open), action = paper && act(paper)
    pick.textContent = action?.label || t(cite ? web ? 'sources.addCite' : 'sources.cite' : 'sources.addSource')
    pick.disabled = !action?.run || !!state.picking
    wrong.textContent = failed && (!failed.id || failed.id === state.open) ? failed.text : ''
  }
  const guarded = async (id, work, said = citeLookupError) => { // one at a time; what goes wrong lands below
    failed = null
    if (cite) state.picking = true
    try { const running = work(); paint(); await running } catch (e) { failed = { id, text: e.shown || said(e) } } finally {
      if (cite) state.picking = false
      if (pane.isConnected) { if (!cite) await refresh().catch(() => {}); paint() }
    }
  }
  const run = paper => {
    const action = act(paper)
    if (action?.run && !state.picking) return guarded(paper.id, action.run)
  }
  pick.onclick = () => { const paper = itemOf(state.open); if (paper) run(paper) }
  const detail = paper => {
    const box = el('div', 'paperDetail')
    if (paper.zotero) return box
    box.append(el('div', null, [paper.authors.join(', ') + (paper.more_authors ? ' …' : ''), PAPER_KINDS[paper.type] && t(PAPER_KINDS[paper.type])].filter(Boolean).join(' · ')))
    if (paper.doi) {
      const link = el('a', null, paper.doi)
      link.href = 'https://doi.org/' + encodeURI(paper.doi); link.target = '_blank'; link.rel = 'noopener noreferrer'
      box.append(link)
    }
    if (paper.abstract) {
      const text = el('p', 'paperAbstract', paper.abstract), more = el('button', 'paperClear', t('sources.more'))
      more.type = 'button'; more.onclick = () => { const all = text.classList.toggle('all'); more.textContent = all ? t('sources.less') : t('sources.more'); if (!all) text.closest('.paperCard')?.scrollIntoView({ block: 'nearest' }) }
      box.append(text, more)
      requestAnimationFrame(() => { if (text.scrollHeight <= text.clientHeight + 1) more.remove() })
    }
    return box
  }
  const select = (id, scroll = false) => { // the one that was clicked stays under the pointer
    const shown = !scroll && cardOf(id || state.open), before = shown && shown.offsetTop - out.scrollTop
    state.open = id
    for (const card of out.querySelectorAll('.paperCard')) {
      const on = card.dataset.id === id, own = card.classList.contains('own')
      card.classList.toggle('on', on); if (!own) card.firstChild.setAttribute('aria-expanded', String(on))
      card.querySelector('.paperDetail')?.remove()
      if (on && !own) card.firstChild.after(detail(itemOf(id)))
      if (on && scroll) card.scrollIntoView({ block: 'nearest' })
    }
    if (shown) out.scrollTop = shown.offsetTop - before
    paintPick()
  }
  const card = paper => {
    const box = el('article', 'paperCard'), text = el('div', 'paperText'), action = act(paper), title = el('div', 'paperTitle')
    box.dataset.id = paper.id; box.classList.toggle('own', !!paper.entry)
    title.append(el('span', null, paper.title))
    if (!paper.entry && (action && !action.run || cite && paperEntry(known, paper))) { const has = el('span', 'paperHas'); has.innerHTML = ICO_CHECK; has.title = t('sources.inProject'); has.append(has.title); title.append(has) }
    text.append(title, el('div', 'paperMeta', (paper.about || [paperBy(paper), paper.cited > 1 && t('sources.citedBy', { n: paperNumber(paper.cited) }), paper.free_pdf && t('sources.freePdf'), paper.container]).filter(Boolean).join(' · ')))
    const open = () => { if (!getSelection().isCollapsed) return; if (paper.entry) return run(paper); moved = true; select(state.open === paper.id ? '' : paper.id) } // an own source has nothing more to show
    text.addEventListener('keydown', e => { // Enter opens it and then takes it; the space bar folds it again
      if (e.key !== 'Enter' || state.open !== paper.id) return
      e.preventDefault(); e.stopImmediatePropagation(); run(paper)
    }, true)
    text.onclick = open; kb(text, open)
    box.append(text)
    return box
  }
  const idle = (text, icon = navGlyph(navIcons.search)) => { const box = el('div', 'paperIdle'); box.append(icon, el('span', null, text)); return box }
  const busy = on => { pane.classList.toggle('busy', on); out.setAttribute('aria-busy', String(on)) }
  const waiting = () => { const box = idle(t('sources.searching'), el('span', 'spin')); box.classList.add('paperWait'); return box }
  const ownRow = () => { // for what no catalogue knows
    const q = (state.q || '').trim(), row = el('button', 'paperOwn')
    row.type = 'button'; row.innerHTML = ICO_EDIT; row.append(el('span', null, t('sources.writeOwn', { q })))
    row.disabled = !!state.picking
    row.onclick = () => guarded('', () => own(q))
    return row
  }
  const paint = () => {
    const papers = state.papers, held = out.contains(document.activeElement) && document.activeElement.closest('.paperCard')?.dataset.id, top = out.scrollTop, q = (state.q || '').trim()
    const { own: ours, theirs, web: found } = groups(), some = ours.length + theirs.length, parts = [], loading = !!asking && !papers
    busy(!!asking); clear.hidden = !inp.value
    total.textContent = found.length ? t(state.total === 1 ? 'sources.oneHit' : 'sources.hits', { n: paperNumber(state.total || papers.length) }) : ''
    const idleNow = web && !papers && !asking && !webError && !some && !(cite && q)
    pane.classList.toggle('fresh', idleNow)
    const named = [ours, theirs, theirs.some(z => bibFrom(z.zotero) !== bibFrom(theirs[0].zotero)) ? [1] : [], found.length || loading || webError ? [1] : []].filter(g => g.length).length > 1
    const group = (name, nodes) => { if (nodes.length) parts.push(...named ? [el('div', 'paperGroup', name)] : [], ...nodes) }
    group(t('sources.inProject'), ours.map(card))
    group('Zotero', theirs.filter(z => bibFrom(z.zotero) === 'zotero').map(card))
    group('Mendeley', theirs.filter(z => bibFrom(z.zotero) === 'mendeley').map(card))
    const web1 = found.map(card)
    if (webError) web1.unshift(webError)
    if (loading) web1.push(waiting())
    if (state.more && papers) {
      const more = el('button', 'btn paperMore', t('sources.more'))
      more.type = 'button'; more.onclick = () => search(state.page + 1, more)
      web1.push(more)
    }
    group(t('sources.online'), web1)
    if (!parts.length && (!web || papers)) parts.push(idle(t(web ? 'sources.noPapers' : known.length ? 'sources.noMatch' : 'sources.empty')))
    if (own && canAdd() && q.length > 2 && !typedId(q) && !asking && (papers || webError)) parts.push(ownRow())
    out.classList.toggle('empty', !some && !found.length)
    out.replaceChildren(...parts)
    select(itemOf(state.open) ? state.open : '')
    out.scrollTop = top
    if (held) cardOf(held)?.firstChild.focus({ preventScroll: true })
  }
  const typedId = q => /^(https?:|www\.|doi|arxiv|10\.|[\d\s-]+x?$)/i.test(q)
  const refresh = async () => { known = await entries(); if (pane.contains(out)) paint() }
  const askZotero = async my => { // quietly: the search works without it
    if (!zotero || !canAdd() || !state.q) return
    const q = state.q, found = {}
    const ask = async (from, status) => {
      if (!(await status)?.connected) return
      const { items: hits = [] } = await api('GET', `/api/${from}/search?` + new URLSearchParams({ q, library_type: 'all', limit: 15 })).catch(() => ({}))
      if (my !== seq || !pane.isConnected) return
      found[from] = hits.map(h => ({ ...h, provider: from }))
      zot = state.zotero = [...found.zotero || [], ...found.mendeley || []]; paint()
    }
    await Promise.all([ask('zotero', loadZoteroStatus(false)), mendeleyOn && ask('mendeley', loadMendeleyStatus())])
  }
  const search = async (page, button = null) => {
    const ask = paperAsk(state)
    ask.set('page', page)
    if (asking === String(ask)) return
    const my = ++seq
    asking = String(ask); webError = null
    if (button) button.disabled = true
    if (page === 1) { if (zot.length && state.asked !== state.q) zot = state.zotero = []; askZotero(my) }
    paint()
    try {
      const [found, now] = await Promise.all([api('GET', '/api/papers/search?' + ask), entries()])
      if (my !== seq) return
      known = now; asking = ''
      const shown = page === 1 ? [] : state.papers
      if (page === 1) { moved = !typing && found.papers.length === 1; state.open = found.papers.length === 1 ? found.papers[0].id : ''; out.scrollTop = 0; state.asked = state.q }
      Object.assign(state, { page, more: found.more, total: found.total, papers: [...shown, ...found.papers.filter(p => !shown.some(x => x.id === p.id))] })
      if (moved && !itemOf(state.open)) state.open = mine()[0]?.id || '' // it is one of the project's own
      paint()
    } catch (e) {
      if (my !== seq) return
      asking = ''
      webError = el('div', 'citeNote')
      const again = el('button', 'btn', t('common.retry'))
      again.type = 'button'; again.onclick = () => search(page)
      webError.append(el('span', 'zoteroErr', e.detail?.code === 'invalid' ? t('sources.findPh') : citeLookupError(e)), again)
      paint()
    } finally { if (button) button.disabled = false }
  }
  const start = (live = false) => {
    clearTimeout(timer); typing = live; failed = null
    state.q = inp.value.trim()
    if (web && (state.q || state.author)) return search(1)
    ++seq; asking = ''; webError = null; zot = state.zotero = []; state.papers = state.asked = null; state.more = false; paint(); if (!live) inp.focus()
  }
  let listing = null, held = '' // listing: the project's own sources are on their way, held: the text whose Enter waits for them
  const submit = () => { // one chosen with the arrow keys is taken, or the first of the project's own; else it searches
    const same = state.asked === inp.value.trim(), chosen = moved && itemOf(state.open) || cite && !moved && inp.value.trim() && mine()[0]
    if (chosen) run(chosen); else if (same && !asking && state.papers?.length === 1) { moved = true } else if (listing && inp.value.trim()) {
      const waits = !!held
      held = inp.value; clearTimeout(timer); busy(true)
      if (!waits) listing.then(() => { const q = held; held = ''; if (!pane.isConnected) return; busy(!!asking); if (inp.value === q) submit() })
    } else start()
  }
  form.onsubmit = e => { e.preventDefault(); submit() }
  inp.oninput = e => { // searches when the typing rests; a number is only looked up when it is whole: pasted, or with Enter
    state.q = inp.value.trim(); moved = false; clear.hidden = !inp.value
    clearTimeout(timer)
    const q = state.q
    if (!q || e.inputType === 'insertFromPaste') return start(!q)
    if (cite) paint()
    if (web && q.length > 2 && !typedId(q)) timer = setTimeout(() => { if (pane.isConnected && q !== state.asked) start(true) }, 500)
  }
  inp.addEventListener('paste', e => { // BibTeX from a publisher's page or another program
    const text = e.clipboardData?.getData('text/plain') || ''
    if (!paste || !canAdd() || !/@\w+\s*[{(]\s*[^\s,{}]+\s*,/.test(text)) return
    e.preventDefault()
    guarded('', () => paste(text), bibPasteError)
  })
  pane.addEventListener('keydown', e => {
    const step = { ArrowDown: 1, ArrowUp: -1 }[e.key], all = step && (e.target === inp || out.contains(e.target)) ? items() : []
    if (!all.length) return
    e.preventDefault()
    moved = true
    select(all[Math.max(0, Math.min(all.length - 1, all.findIndex(p => p.id === state.open) + step))].id, true)
    if (e.target !== inp) cardOf(state.open).firstChild.focus({ preventScroll: true })
  })
  if (cite) known = now || []
  paint()
  const listed = state.papers || cite ? refresh().catch(() => {}) : null
  if (cite) listing = listed.then(() => { listing = null })
  return { focus: () => { inp.focus(); inp.select() }, start, refresh }
}
