async function paintImageFile(name) { // every file that is no text: a picture, a font sample, or a card with what one can do
  let imageFile = $('imageFile')
  if (!imageFile) { imageFile = el('div', 'imageFile'); imageFile.id = 'imageFile'; $('editWrap').appendChild(imageFile) }
  const font = FONT_EXT.test(name)
  const on = !!name && !!docId && !!activeFile && !tplName && !TEXT_EXT.test(activeFile)
  imageFile.hidden = !on
  const clear = () => {
    if (imageFile.dataset.url) URL.revokeObjectURL(imageFile.dataset.url)
    if (imageFile.fontFace) document.fonts.delete(imageFile.fontFace)
    delete imageFile.dataset.url; imageFile.fontFace = null; imageFile.replaceChildren()
  }
  if (!on) {
    if (imageFile.dataset.key && !/\.(bib|csv|tsv)$/i.test(name)) $('cmWrap').hidden = false
    imageFile.dataset.key = ''; clear(); return
  }
  const version = lastFiles.find(f => f.path === name)?.version
  const session = window.changeSession
  const proposed = session?.files.get(sessionKey({ kind: 'file', path: name }))
  const key = docProject + '/' + name + '@' + (version || '') + (session ? ':' + session.previewRevision + ':' + session.original : '')
  $('cmWrap').hidden = true
  if (key === imageFile.dataset.key) return
  clear()
  imageFile.dataset.key = key
  if (!font && !/\.(png|jpe?g|gif|webp|svg|avif|bmp|ico)$/i.test(name)) { paintFileCard(imageFile, name); return }
  const view = el('img')
  view.alt = name
  view.onerror = () => { if (imageFile.dataset.key === key) { clear(); paintFileCard(imageFile, name) } }
  try {
    const staged = proposed ? sessionBytes(proposed, session.original || proposed.action === 'delete') : null
    if (proposed && staged == null) { toast(t('packages.fileAbsent')); view.onerror(); return }
    const response = staged ? new Response(staged) : await fetch(fileUrl(name))
    if (!response.ok) throw Error(response.status)
    const bytes = await response.arrayBuffer()
    if (imageFile.dataset.key !== key) return
    if (font) { await paintFontFile(imageFile, name, bytes, key); return }
    const ext = name.split('.').pop().toLowerCase()
    const type = { jpg: 'image/jpeg', jpeg: 'image/jpeg', svg: 'image/svg+xml', ico: 'image/x-icon' }[ext] || 'image/' + ext
    imageFile.dataset.url = URL.createObjectURL(new Blob([bytes], { type }))
    view.src = imageFile.dataset.url
    imageFile.replaceChildren(view)
    view.addEventListener('load', () => { const fd = $('fdims'); if (fd && activeFile === name && view.naturalWidth) fd.textContent = `${view.naturalWidth} \u00d7 ${view.naturalHeight} px` }) // first load lands after paintFileInfo ran
  } catch (e) { view.onerror() }
}
function paintFileCard(box, name) { // a file the editor cannot show
  const path = activeFile, project = projects.find(p => p.id === docProject), size = lastFiles.find(f => f.path === path)?.size
  const wrap = el('div', 'fontFile'), acts = el('div', 'fileActs'), ext = fileExt(name)
  const convert = importable(name) && project && projectEditable(project) && !openedTrashed && !window.changeSession && !window.suggestionDraft
  if (convert) {
    const b = el('button', 'save primary', t('import.convert'))
    b.type = 'button'; acts.append(b)
    b.onclick = async () => {
      b.disabled = true
      try {
        const response = await fetch(fileUrl(path))
        if (!response.ok) throw Error(expMsg(await response.text()))
        await importInto(project, new File([await response.blob()], path.split('/').pop()), path.split('/').slice(0, -1).join('/'))
      } catch (e) { toast(e.message) } finally { b.disabled = false }
    }
  }
  const save = el('button', 'btn', t('files.download'))
  save.type = 'button'; save.onclick = () => $('dlTyp').onclick(); acts.append(save)
  if (ext) wrap.append(el('div', 'fontKind', ext))
  wrap.append(el('div', 'fontName', path.split('/').pop()))
  if (size != null) wrap.append(el('div', null, fmtSize(size)))
  wrap.append(el('p', null, t(convert ? 'files.noViewConvert' : 'files.noView')), acts)
  box.replaceChildren(wrap)
}
let fontFaceN = 0
const fontRange = (a, z) => Array.from({ length: z.charCodeAt(0) - a.charCodeAt(0) + 1 }, (_, i) => String.fromCharCode(a.charCodeAt(0) + i))
const FONT_SETS = [['files.fontLetters', [...fontRange('A', 'Z'), ...'ÄÖÜ'].map(c => c + c.toLowerCase()).concat('ß')],
  ['files.fontSymbols', [...fontRange('0', '9'), ...'.,:;!?&@#%*+-=/()[]{}<>„“”‚‘’«»–—…€$§']]]
async function paintFontFile(box, name, bytes, key) { // font tab: quiet card like the preview empty state, "Aa" and glyph lists in the font itself
  const family = parseFontFamiliesJS(new Uint8Array(bytes))[0] || name.split('/').pop().replace(/\.[^.]+$/, '')
  const face = new FontFace('typst-editor-font-' + (++fontFaceN), bytes)
  await face.load() // unsupported for the browser (e.g. some collections): the file card is shown instead
  if (box.dataset.key !== key) return
  document.fonts.add(face); box.fontFace = face
  const ff = '"' + face.family + '"'
  const sample = el('div', 'fontSample', 'Aa')
  sample.style.fontFamily = ff
  const wrap = el('div', 'fontFile')
  wrap.append(el('div', 'fontKind', t('editor.fontProject') + ' · ' + name.split('.').pop().toUpperCase()), sample, el('div', 'fontName', family),
    el('div', null, `${name} · ${t('files.sizeKb', { kb: Math.round(bytes.byteLength / 1024) })}`))
  const usage = `#text(font: ${typstStr(family)})[]`, use = el('div', 'fontUse'), copy = icoBtn('ibtn', ICO_DUP)
  copy.title = t('common.copy'); copy.setAttribute('aria-label', copy.title)
  copy.onclick = () => copyTxt(usage)
  use.append(el('code', null, usage), copy)
  wrap.append(use)
  for (const [label, chars] of FONT_SETS) {
    const set = el('details', 'fontSet'), grid = el('div', 'fontGlyphs')
    grid.style.fontFamily = ff
    grid.append(...chars.map(ch => el('span', null, ch)))
    set.append(el('summary', null, t(label)), grid)
    wrap.append(set)
  }
  box.replaceChildren(wrap)
}
