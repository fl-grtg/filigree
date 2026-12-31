"""web/build.py writes CSS lengths as rem, so the root font size scales the interface."""
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "web"))

import build  # noqa: E402


def test_css_lengths_become_exact_rem():
    css = "a { margin: 0 -8px 13.5px; padding: calc(100% - 16px); width: 0px; border: .5px solid; --h: 24px }"
    assert build.scalable_css(css) == (
        "a { margin: 0 -.5rem .84375rem; padding: calc(100% - 1rem); width: 0rem; border: .03125rem solid; --h: 1.5rem }")


def test_what_does_not_scale_stays():
    for css in ("html { font-size: 16PX; }", "@media (max-width: 720px) {", 'a { background: url("data:image/svg+xml,<svg width=\'6px\'/>") }',
                "#a1px .b2px { top: 5% }"):
        assert build.scalable_css(css) == css
    assert build.scalable_css("@container (width < 510px) { a { top: 1px } }") == "@container (width < 31.875rem) { a { top: .0625rem } }"


def test_icons_scale_but_not_the_drawing_inside():
    svg = '<svg width="14" height="14" viewBox="0 0 16 16" stroke-width="1.5"><rect width="6" height="3"/></svg>'
    assert build.scalable_icons(svg) == svg.replace('width="14" height="14"', 'width=".875rem" height=".875rem"')


def _selectors(css):
    """Every complex selector of a sheet with the line it starts on."""
    css = re.sub(r"/\*.*?\*/", lambda m: re.sub(r"[^\n]", " ", m[0]), css, flags=re.S)
    for rule in re.finditer(r"([^{};]+)\{", css):
        depth, start = 0, 0
        for i, ch in enumerate(rule[1] + ","):
            depth += (ch in "([") - (ch in ")]")
            if ch == "," and not depth:
                yield css[:rule.start() + start].count("\n") + 1, rule[1][start:i].strip()
                start = i + 1


def test_no_has_rule_ends_on_a_bare_tag():
    """Chromium merges the ends of all rules with :has(): one `:has(…) button` restyles every button of the app on almost every change
    of the page. End on a class or an id, or set a custom property on the element with :has() and read it in the tag's own rule."""
    slow = []
    for path in sorted((build.WEB / "css").glob("*.css")):
        for line, selector in _selectors(path.read_text(encoding="utf-8")):
            depth, end = 0, 0
            for i, ch in enumerate(selector):
                depth += (ch in "([") - (ch in ")]")
                if ch in " >~+" and not depth:
                    end = i + 1
            if ":has(" in selector[:end] and not selector.startswith("@") and not re.search(r"[.#\[]", selector[end:]):
                slow.append(f"{path.name}:{line} {selector}")
    assert not slow, slow


def test_no_name_looks_like_an_advert():
    """Ad blockers hide .adMain, .adHead, #ad-box and the like: the administration page was blank with one."""
    web = Path(build.__file__).parent
    names = {f"{f.name}: {m[0]}" for f in web.rglob("*.css") for m in re.finditer(r"[.#]ads?(?=[A-Z_-])[\w-]*", f.read_text("utf-8"))}
    assert not names
