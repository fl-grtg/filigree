"""Suggestions keep their place while the text moves on, and nothing anybody wrote is lost on the way."""
from playwright.sync_api import expect

from e2e.helpers import put_source, register, register_api, wait_doc_sync, wait_until


def _seed(page, user, title, content):
    register_api(page, user)
    return page.request.post('/api/docs/create', data={'title': title, 'content': content}).json()['id']


def _open(page, title):
    page.goto('/')
    page.locator('#nav .fhd.project b', has_text=title).click()
    wait_doc_sync(page)


def _suggest(page, did, *changes):
    answer = page.request.post(f'/api/docs/{did}/suggestions/batch', data={'changes': [{'old_string': a, 'new_string': b} for a, b in changes]})
    assert answer.ok, answer.text()
    return [s['id'] for s in answer.json()['suggestions']]


def _content(page, did, content):
    wait_until(page, lambda: page.request.get(f'/api/docs/{did}').json()['content'] == content, f'the text {content!r}')


def _retype(page, old, new):
    """Select a word in the editor and type over it, as a person does; the rest of the text keeps its identity."""
    page.locator('#cm .cm-content').focus()
    page.evaluate("""word => {
        const walk = document.createTreeWalker(document.querySelector('#cm .cm-content'), NodeFilter.SHOW_TEXT)
        while (walk.nextNode()) {
            const at = walk.currentNode.data.indexOf(word)
            if (at >= 0) { getSelection().setBaseAndExtent(walk.currentNode, at, walk.currentNode, at + word.length); return }
        }
        throw Error('no ' + word)
    }""", old)
    page.evaluate('() => new Promise(done => requestAnimationFrame(() => requestAnimationFrame(done)))')
    page.keyboard.insert_text(new)


def _mark(page, sid):
    return page.locator(f'[data-suggestion-id="{sid}"]')


def test_two_suggestions_in_one_line_are_accepted_one_after_the_other_and_undone(page):
    did = _seed(page, 'suggest_line', 'Suggest line', 'Zurück 😀 one two three\nlast')
    note = page.request.post(f'/api/docs/{did}/comments', data={'anchor': 1, 'quote': 'three', 'anchor_quote': 'three', 'text': 'Keep me'}).json()['id']
    first, = _suggest(page, did, ('one two', 'ONE two'))
    second, = _suggest(page, did, ('two three', 'TWO three'))
    _open(page, 'Suggest line')
    expect(page.locator(f'[data-comment-id="{note}"]')).to_have_text('three')
    expect(page.locator('.suggestionDeleted')).to_have_text(['one', 'two'])
    _mark(page, first).first.click()
    page.locator('#pop [id^="r_"]').fill('Good point')  # typed, not sent
    page.locator('#pop .sugAccept').click()
    _content(page, did, 'Zurück 😀 ONE two three\nlast')
    expect(_mark(page, first)).to_have_count(0)
    page.locator('.toast', has=page.get_by_role('button', name='Undo', exact=True)).get_by_role('button', name='Close').click()
    expect(page.locator('.suggestionDeleted')).to_have_text('two')
    expect(page.locator(f'[data-comment-id="{note}"]')).to_have_text('three')
    _mark(page, second).first.click()
    page.locator('#pop .sugAccept').click()
    _content(page, did, 'Zurück 😀 ONE TWO three\nlast')
    page.get_by_role('button', name='Undo', exact=True).click()
    _content(page, did, 'Zurück 😀 ONE two three\nlast')
    expect(page.locator('.suggestionDeleted')).to_have_text('two')

    page.locator('#cBadge').click()  # what was decided stays readable, with its answers
    page.locator('#commentsPop .reviewStatus').click()
    page.locator('#menu button', has_text='Resolved').click()
    row = page.locator('#commentsPop .cRow')
    expect(row.locator('.cRowRep')).to_have_attribute('title', '+1 reply')
    row.click()
    expect(page.locator('#pop')).to_contain_text('Good point')
    page.locator('#pop button[title="Undo"]').click()
    _content(page, did, 'Zurück 😀 one two three\nlast')


def test_an_edit_at_the_same_place_shows_both_texts_and_leaves_the_choice(page):
    did = _seed(page, 'suggest_clash', 'Suggest clash', 'first\nthe old word here\nlast')
    used, = _suggest(page, did, ('the old word here', 'the new word here'))
    _open(page, 'Suggest clash')
    expect(_mark(page, used).first).to_be_visible()
    _retype(page, 'first', 'intro and first')
    _retype(page, 'old', 'other')
    expect(page.locator('.cm-suggestion-conflict')).to_have_text('the other word here')
    page.locator('.cm-suggestion-conflict').click()
    card = page.locator('#pop')
    expect(card.locator('.sugNow')).to_have_text('the other word here')
    expect(card.locator('.sugAdd')).to_have_text('new')
    card.locator('.sugAccept', has_text='Use the suggestion').click()
    _content(page, did, 'intro and first\nthe new word here\nlast')


def test_a_draft_is_sent_though_the_text_moved_on_and_its_author_can_withdraw(page, browser, base_url):
    did = _seed(page, 'draft_owner', 'Draft moves', 'alpha beta\ngamma delta\n')
    _open(page, 'Draft moves')
    other = browser.new_context(base_url=base_url, locale='en-US')
    peer = other.new_page()
    try:
        register(peer, 'draft_guest')
        assert page.request.post(f'/api/docs/{did}/share', data={'username': 'draft_guest', 'role': 'reviewer'}).ok
        peer.reload()
        peer.locator('#shared :is(.fhd.project b, .doc .t)').filter(has_text='Draft moves').first.click()
        wait_doc_sync(peer)
        peer.locator('#suggestionToggle').click()
        peer.wait_for_function('!!window.suggestionDraft')
        _retype(peer, 'gamma', 'GAMMA')
        put_source(page, 'new first line\nalpha beta\ngamma DELTA\n')  # the same line, another word
        _content(page, did, 'new first line\nalpha beta\ngamma DELTA\n')
        peer.locator('#sugSend').click()
        peer.wait_for_function('!window.suggestionDraft')
        expect(peer.locator('.suggestionDeleted')).to_have_text('gamma')
        expect(page.locator('.suggestionDeleted')).to_have_text('gamma')
        assert page.request.get(f'/api/docs/{did}').json()['content'] == 'new first line\nalpha beta\ngamma DELTA\n'
        peer.locator('[data-suggestion-id]').first.click()
        expect(peer.locator('#pop .sugAccept')).to_have_count(0)
        peer.locator('#pop button[title="Withdraw change"]').click()
        expect(page.locator('[data-suggestion-id]')).to_have_count(0)
    finally:
        other.close()


def test_an_open_proposal_follows_the_text_and_a_clash_is_settled_in_it(page, browser, base_url):
    did = _seed(page, 'proposal_moves', 'Proposal moves', 'one\ntwo words\nthree\n')
    project = page.request.get(f'/api/docs/{did}').json()['project_id']
    base = 'one\ntwo words\nthree\n'
    package = page.request.post(f'/api/projects/{project}/proposals', data={'title': 'Two edits', 'files': [{
        'kind': 'document', 'doc_id': did, 'path': '', 'action': 'modify', 'base': base, 'content': 'one\ntwo rows\nTHREE\n',
        'changes': [{'old_string': 'two words\n', 'new_string': 'two rows\n'}, {'old_string': 'three\n', 'new_string': 'THREE\n'}]}]})
    assert package.ok, package.text()
    _open(page, 'Proposal moves')
    page.evaluate('a => window.openTopPackage({ project: a[0], id: a[1] })', [project, package.json()['id']])
    expect(page.locator('.cm-draft-change')).to_have_text(['row', 'THREE'])
    other = browser.new_context(base_url=base_url, locale='en-US', storage_state=page.context.storage_state())
    peer = other.new_page()
    try:
        _open(peer, 'Proposal moves')
        _retype(peer, 'one', 'zero one')
        _retype(peer, 'words', 'lines')
        clash = page.locator('.cm-suggestion-conflict')
        expect(clash).to_have_count(1)
        expect(page.locator('#cm .cm-content')).to_contain_text('zero')
        expect(page.locator('.cm-draft-change')).to_have_text('THREE')
        held, released = [], []
        page.route('**/api/projects', lambda route: route.continue_() if released else held.append(route))  # the sidebar is still reloading while the next decision is made
        page.locator('#sugSend').click()  # accept all: what fits goes in, the clash stays
        _content(page, did, 'zero one\ntwo lines\nTHREE\n')
        expect(page.locator('.cm-draft-change')).to_have_count(0)  # the answer is there
        expect(clash).to_have_count(1)
        clash.click()
        expect(page.locator('#pop .sugNow')).to_contain_text('lines')
        page.locator('#pop .sugAccept', has_text='Use the suggestion').click()
        expect(page.locator('.cm-draft-change')).to_contain_text('row')
        page.locator('#pop .sugAccept', has_text='Accept').click()
        assert held
        released.append(True)
        for route in held:
            route.continue_()
        _content(page, did, 'zero one\ntwo rows\nTHREE\n')
        expect(page.locator('#sugBar')).to_be_hidden()
    finally:
        other.close()


def test_lists_show_the_changed_words_and_a_reply_is_edited_in_its_card(page):
    did = _seed(page, 'suggestion_lists', 'Changed words', 'We should go\nAn old tree\n')
    url = f'/api/docs/{did}'
    note = page.request.post(url + '/comments', data={'anchor': 2, 'quote': 'tree', 'anchor_quote': 'tree', 'text': 'Which one?'}).json()['id']
    assert page.request.post(url + '/comments', data={'anchor': 2, 'text': 'The oak', 'parent_id': note}).ok
    _suggest(page, did, ('should', 'must'))
    done, = _suggest(page, did, ('old', 'ancient'))
    assert page.request.post(f'{url}/suggestions/{done}/accept').ok
    _open(page, 'Changed words')
    page.locator(f'[data-comment-id="{note}"]').first.click()
    card = page.locator('#pop')
    card.locator('.rp button[title="Edit"]').click()
    expect(card.locator('.rp button[title="Edit"]')).to_be_hidden()  # only Save and Cancel while editing
    left = card.locator('.thTop .tx').bounding_box()['x']
    assert card.locator('.commentEdit').bounding_box()['x'] == left
    assert abs(card.locator(f'#r_{note}').bounding_box()['x'] - left) <= 1  # the reply line starts where the texts start
    card.locator('#commentEdit').fill('The beech')
    card.locator('#commentEdit').press('Escape')
    expect(card.locator('#commentEdit')).to_have_count(0)
    expect(card).to_contain_text('The oak')
    card.locator('.rp button[title="Edit"]').click()
    card.locator('#commentEdit').fill('The birch')
    card.locator('.commentEdit').get_by_role('button', name='Save').click()
    expect(card.locator('.rp')).to_contain_text('The birch')
    expect(card.locator('#commentEdit')).to_have_count(0)
    page.keyboard.press('Escape')
    page.locator('#cBadge').click()
    lines = page.locator('#commentsPop .sugLine')
    expect(lines).to_have_text(['shouldmust'])
    page.locator('#commentsPop .reviewStatus').click()
    page.locator('#menu button', has_text='All').click()
    expect(lines).to_have_text(['shouldmust', 'oldancient'])
    page.keyboard.press('Escape')
    page.click('#reviewRail')
    expect(page.locator('#reviewSide .sugLine')).to_have_text(['shouldmust'])


def test_the_first_comment_and_the_reply_line_stay_in_view(page):
    did = _seed(page, 'long_thread', 'Long thread', 'one\n\nA tree grows here\n')
    url = f'/api/docs/{did}'
    note = page.request.post(url + '/comments', data={'anchor': 3, 'quote': 'tree', 'anchor_quote': 'tree', 'text': 'Which one?'}).json()['id']
    for n in range(12):
        assert page.request.post(url + '/comments', data={'anchor': 3, 'text': f'Reply {n}', 'parent_id': note}).ok
    _open(page, 'Long thread')
    page.locator(f'[data-comment-id="{note}"]').first.click()
    card = page.locator('#pop')
    first, field = card.locator('.thTop .tx'), card.locator(f'#r_{note}')
    last = card.locator('.rp').last

    def shown(item):
        a, b = item.bounding_box(), card.bounding_box()
        return a['y'] >= b['y'] - 1 and a['y'] + a['height'] <= b['y'] + b['height'] + 1

    wait_until(page, lambda: shown(first) and shown(field), 'the first comment and the reply line')
    assert not shown(last)
    expect(card).to_contain_class('moreBelow')
    card.evaluate('box => { box.scrollTop = box.scrollHeight }')
    wait_until(page, lambda: shown(last), 'the last reply')
    expect(card).to_contain_class('moreAbove')
    expect(card).not_to_contain_class('moreBelow')
    assert shown(first) and shown(field)
    card.evaluate('box => { box.scrollTop = 0 }')
    field.fill('The newest one')
    field.press('Enter')
    expect(last).to_contain_text('The newest one')
    wait_until(page, lambda: shown(last) and shown(first) and shown(field), 'the reply that was just sent')

    def between(item):  # neither behind the first comment nor behind the reply line
        a, top, end = item.bounding_box(), card.locator('.thTop').bounding_box(), card.locator('.rr').bounding_box()
        return a['y'] >= top['y'] + top['height'] - 1 and a['y'] + a['height'] <= end['y'] + 1

    edit = card.locator('.commentEdit')
    for n in (12, 4):  # the last one, which opens towards the reply line, and one further up
        card.locator('.rp').nth(n).locator('button[title="Edit"]').evaluate('b => b.click()')
        wait_until(page, lambda: between(edit), 'the whole field with its buttons')
    edit.locator('#commentEdit').fill('A much longer text. ' * 12)
    wait_until(page, lambda: between(edit), 'the grown field with its buttons')
