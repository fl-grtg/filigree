"""Open the demo like a visitor and use it: python docker/demo/check.py <address>"""
import sys
import time

from playwright.sync_api import expect, sync_playwright


def main(url: str) -> None:
    start = time.monotonic()
    with sync_playwright() as p:
        browser = p.chromium.launch()
        context = browser.new_context(locale="en-US", viewport={"width": 1440, "height": 900})
        context.set_default_timeout(60_000)
        page, failed = context.new_page(), []
        page.on("response", lambda r: failed.append(f"{r.status} {r.url.split('?')[0]}") if r.status >= 400 else None)
        try:
            page.goto(url, wait_until="commit")
            page.wait_for_url("**/typst/**", timeout=600_000, wait_until="commit")
            base = page.url.split("/typst/")[0] + "/typst/"
            text = page.locator("#cm .cm-content")
            expect(text).to_contain_text("Welcome to Typst Editor", timeout=60_000)
            print(f"{time.monotonic() - start:.1f}s the sample is open")
            page.wait_for_selector("#preview .pvPage[data-done] canvas")
            print(f"{time.monotonic() - start:.1f}s the preview is there")
            page.reload()  # from the address the editor has written by now
            expect(text).to_contain_text("Welcome to Typst Editor", timeout=60_000)
            assert page.url.startswith(base), page.url
            second = context.new_page()
            second.goto(base)
            other = second.locator("#cm .cm-content")
            expect(other).to_contain_text("Welcome to Typst Editor", timeout=60_000)
            other.click()
            second.keyboard.press("Control+Home")
            second.keyboard.type("// typed in the second tab\n")
            expect(text).to_contain_text("typed in the second tab", timeout=15_000)
            page.wait_for_selector("#preview .pvPage[data-done] canvas")
            print(f"{time.monotonic() - start:.1f}s typing in a second tab arrives")
            doc = page.evaluate("url => fetch(url).then(r => r.json())", base + "api/docs")["own"]
            doc = next(d["id"] for d in doc if d["title"] == "Start here")
            pdf = page.request.post(f"{base}api/docs/{doc}/export?format=pdf")
            assert pdf.ok and pdf.body().startswith(b"%PDF"), pdf.status
            print(f"{time.monotonic() - start:.1f}s the PDF export works")
            assert not failed, failed
        finally:
            browser.close()


if __name__ == "__main__":
    main(sys.argv[1])
