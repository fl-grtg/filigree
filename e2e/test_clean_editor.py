"""The compact toolbar keeps insertion and staged uploads reachable."""

from playwright.sync_api import expect

from e2e.helpers import (
    create_doc,
    modules_panel,
    register,
    register_api,
)


def _open_form(page, name, content):
    """One's own .bib modules open as a form; those of a project have the Sources panel."""
    register_api(page, name)
    assert page.request.post('/api/templates', data={'name': 'mine.bib', 'content': content}).ok
    page.goto("/")
    modules_panel(page)
    page.locator('#tpls .doc', has_text='mine.bib').locator('.t').click()
    expect(page.locator('.bibForm')).to_be_visible()


def _add_field(page, name):
    page.get_by_role('button', name='Add field', exact=True).click()
    page.fill('.bibInlineAdd input', name)
    page.keyboard.press('Enter')


def test_bib_form_add_field_accepts_ui_label_names(page):
    _open_form(page, 'bib_add_field_labels', '@book{key, title={Sample}, author={Doe, Jane}, year={2026}}\n')
    for name, value in [('Type', 'article'), ('constructor', 'value')]:
        _add_field(page, name)
        row = page.locator(f'.bibField[data-field="{name}"]')
        expect(row.locator('input')).to_have_count(1)
        expect(row.locator('label').first).to_have_text(name)
        row.locator('input').fill(value)
        expect(page.locator('#cm .cm-content')).to_contain_text(f'{name} = {{{value}}}')


def test_document_only_guest_can_still_propose_text(page, browser, base_url):
    register(page, 'proposal_owner')
    response = page.request.post('/api/docs/create', data={'title': 'Shared proposal', 'content': 'Original shared'})
    document = response.json()['id']
    other = browser.new_context(base_url=base_url, locale='en-US')
    peer = other.new_page()
    try:
        register(peer, 'proposal_guest')
        assert page.request.post(f'/api/docs/{document}/share', data={'username': 'proposal_guest', 'role': 'reviewer'}).ok
        peer.reload()
        peer.locator('#shared :is(.fhd.project b, .doc .t)').filter(has_text='Shared proposal').first.click()
        expect(peer.locator('#cm .cm-content')).to_have_text('Original shared')
        expect(peer.locator('#wsTxt')).to_have_text('Live')
        peer.locator('#suggestionToggle').click()
        peer.wait_for_function('!!window.suggestionDraft')
        expect(peer.locator('.package-tools')).not_to_be_visible()
        peer.locator('#cm .cm-content').click()
        peer.keyboard.press('ControlOrMeta+A')
        peer.keyboard.insert_text('Suggested shared')
        peer.keyboard.press('ControlOrMeta+S')
        peer.wait_for_function('!window.suggestionDraft')
        assert page.request.get(f'/api/docs/{document}').json()['content'] == 'Original shared'
        comments = page.request.get(f'/api/docs/{document}/comments').json()['comments']
        assert comments[0]['suggestion_status'] == 'pending'
        assert comments[0]['replacement'] == 'Suggested shared'
    finally:
        other.close()


def test_large_binary_draft_survives_reload(page):
    register(page, 'large_proposal')
    create_doc(page, 'Large proposal')
    page.locator('#suggestionToggle').click()
    expect(page.locator('#suggestionToggle')).to_have_attribute('aria-pressed', 'true')
    page.locator('#imgPick').set_input_files({'name': 'large.png', 'mimeType': 'image/png', 'buffer': b'\0' * (4 * 1024 * 1024)})
    expect(page.locator('.package-file .t').filter(has_text='large.png')).to_be_visible()
    page.wait_for_function('window.changeSession?.stashFailed === false')
    assert page.evaluate("""async () => {
      const s = window.changeSession
      const request = indexedDB.open('typst-proposal-drafts', 1)
      const db = await new Promise((resolve, reject) => { request.onsuccess = () => resolve(request.result); request.onerror = () => reject(request.error) })
      const read = db.transaction('drafts').objectStore('drafts').get('typst-package-large_proposal-' + s.project)
      const saved = await new Promise(resolve => { read.onsuccess = () => resolve(read.result) })
      db.close()
      return window.changeSession === s && saved?.files.some(f => f.path === 'large.png' && f.content.length > 5 * 1024 * 1024)
    }""")
    page.once('dialog', lambda dialog: dialog.accept())
    page.reload()
    restored = page.evaluate("""async () => {
      const request = indexedDB.open('typst-proposal-drafts', 1)
      const db = await new Promise(resolve => { request.onsuccess = () => resolve(request.result) })
      const read = db.transaction('drafts').objectStore('drafts').getAll()
      const rows = await new Promise(resolve => { read.onsuccess = () => resolve(read.result) })
      db.close()
      return rows.map(row => ({ package: row.package, files: row.files.map(file => file.path) }))
    }""")
    assert any('large.png' in row['files'] for row in restored), restored
    page.locator(':is(#own, #wsFiles) .doc .t').filter(has_text='Large proposal').click()
    expect(page.locator('#title')).to_have_text('Large proposal')
    page.locator('#suggestionToggle').click()
    expect(page.locator('#modal')).to_be_visible()
    page.click('#mYes')
    expect(page.locator('.package-file .t').filter(has_text='large.png')).to_be_visible()
