"""Every place that pins a Typst or typst.ts version agrees, and one command moves them all."""
import shutil

import pytest

from scripts import bump_typst, vendor
from tools.compiler import install


def test_the_pinned_versions_agree():
    assert bump_typst.check() == []


def test_a_bump_moves_every_pin(tmp_path):
    pins = [*bump_typst.TS_PINS.values(), *bump_typst.CLI_PINS.values(), *bump_typst.BUILD_PINS.values()]
    for path in {path for path, _ in pins} | {".github/workflows/ci.yml", ".github/workflows/typst-compiler.yml", "vendor/manifest.json"}:
        (tmp_path / path).parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(bump_typst.ROOT / path, tmp_path / path)

    bump_typst.bump("9.8.7-rc1", {"typst": "6.5.4", "rust": "3.2.1", "bindgen": "1.0.9"},
                    {"x86_64": "a" * 64, "aarch64": "b" * 64}, tmp_path)
    assert [bump_typst._find(tmp_path, *pin) for pin in bump_typst.CLI_SUMS.values()] == [["a" * 64], ["b" * 64]]
    for group, want in ((bump_typst.TS_PINS, "9.8.7-rc1"), (bump_typst.CLI_PINS, "6.5.4")):
        for name, pin in group.items():
            assert set(bump_typst._find(tmp_path, *pin)) == {want}, name
    assert "TYPST_VERSION = (6, 5, 4)" in (tmp_path / "backend/services/package_index.py").read_text("utf-8")

    # The vendored files are still the old ones until vendor.py and build.sh ran.
    entry = bump_typst.json.loads((tmp_path / "vendor/manifest.json").read_text("utf-8"))["entry"]
    (tmp_path / "vendor" / entry["typst-compiler-wasm"]).write_bytes(b"/typst-assets-6.5.3/")
    problems = "\n".join(bump_typst.check(tmp_path))
    assert "not from typst.ts 9.8.7-rc1" in problems
    assert "contains Typst 6.5.3" in problems


def test_a_single_changed_pin_is_reported(tmp_path, monkeypatch):
    read = bump_typst._read
    monkeypatch.setattr(bump_typst, "_read", lambda root, path: read(root, path).replace(
        "ENV TYPST_VERSION=", "ENV TYPST_VERSION=9") if path == "Dockerfile" else read(root, path))
    assert any(p.startswith("Typst CLI versions disagree") for p in bump_typst.check())


def test_files_of_a_release_candidate_are_not_the_final_release(monkeypatch):
    ts = bump_typst._find(bump_typst.ROOT, *bump_typst.TS_PINS["vendor.py"])[0]
    entry = {"typst": "typst-all-in-one-{}-0a1b.js", "typst-renderer-wasm": "typst-renderer-{}-0a1b.wasm"}
    read = bump_typst._read

    def manifest(version):
        def fake(root, path):
            if path != "vendor/manifest.json":
                return read(root, path)
            data = bump_typst.json.loads(read(root, path))
            data["entry"].update({key: name.format(version) for key, name in entry.items()})
            return bump_typst.json.dumps(data)
        monkeypatch.setattr(bump_typst, "_read", fake)
        return [p for p in bump_typst.check() if "is not from typst.ts" in p]

    assert manifest(ts) == []
    assert len(manifest(f"{ts}-rc1")) == 2


def test_a_release_with_an_older_typst_is_refused(monkeypatch):
    monkeypatch.setattr(bump_typst.sys, "argv", ["bump_typst.py", "bump", "0.8.0-rc3"])
    monkeypatch.setattr(bump_typst, "upstream", lambda version: {"typst": "0.1.0", "rust": "1", "bindgen": "1"})
    monkeypatch.setattr(bump_typst, "_get", lambda url: b"")
    monkeypatch.setattr(bump_typst, "bump", lambda *a: pytest.fail("wrote the pins"))
    with pytest.raises(SystemExit, match="older than the server's"):
        bump_typst.main()


def test_checksums_come_from_the_release_and_must_all_be_there(monkeypatch):
    assets = [{"name": f"typst-{arch}-unknown-linux-musl.tar.xz", "digest": "sha256:" + char * 64} for arch, char in (("x86_64", "a"), ("aarch64", "b"))]
    monkeypatch.setattr(bump_typst, "_get", lambda url: bump_typst.json.dumps({"assets": assets}).encode())
    assert bump_typst.checksums("0.15.1") == {"x86_64": "a" * 64, "aarch64": "b" * 64}
    assets[1]["digest"] = None
    with pytest.raises(SystemExit, match="aarch64"):
        bump_typst.checksums("0.15.1")


def test_only_newer_releases_count():
    tags = ["v0.7.0", "v0.8.0-rc2", "v0.8.0-rc10", "v0.8.0-rc4", "nightly"]
    assert bump_typst.newer("0.8.0-rc3", tags) == "0.8.0-rc10"
    assert bump_typst.newer("0.8.0-rc10", tags) == ""
    assert bump_typst.newer("0.8.0-rc10", [*tags, "v0.8.0"]) == "0.8.0"


def test_a_typst_update_leaves_the_other_vendored_files(tmp_path, monkeypatch):
    shutil.copytree(vendor.ROOT / "web/js", tmp_path / "web/js")
    (tmp_path / "vendor").mkdir()
    before = vendor.json.loads(vendor.MANIFEST.read_text("utf-8"))
    for name in before["files"]:
        (tmp_path / "vendor" / name).write_bytes(b"kept")
    for attr, value in (("ROOT", tmp_path), ("VENDOR", tmp_path / "vendor"), ("MANIFEST", tmp_path / "vendor/manifest.json")):
        monkeypatch.setattr(vendor, attr, value)
    vendor.MANIFEST.write_text(vendor.json.dumps(before), encoding="utf-8")

    embedded = b'A = "data:application/wasm;base64,AGFzbQE=";'

    def fetched(url):
        return (embedded * 2 if "all-in-one" in url else url.encode()), url

    def broken(url):
        if "renderer" in url:
            raise OSError
        return fetched(url)

    monkeypatch.setattr(vendor, "_get", broken)
    with pytest.raises(OSError):
        vendor.update_typst()
    assert sorted(p.name for p in vendor.VENDOR.iterdir() if p.name != "manifest.json") == before["files"]

    monkeypatch.setattr(vendor, "_get", fetched)
    vendor.update_typst()
    after = vendor.json.loads(vendor.MANIFEST.read_text("utf-8"))
    changed = {key for key, name in after["entry"].items() if before["entry"][key] != name}
    assert changed == {"typst", "typst-renderer-wasm"}
    assert sorted(p.name for p in vendor.VENDOR.iterdir() if p.name != "manifest.json") == after["files"]
    page = (tmp_path / "web/js/50-preview.js").read_text("utf-8")
    for key in changed:
        assert after["entry"][key] in page and before["entry"][key] not in page
    assert (vendor.VENDOR / after["entry"]["typst"]).read_text("utf-8").endswith('\nA = "";A = "";')

    # A bundle that changed its shape must not slip through with its copies.
    monkeypatch.setattr(vendor, "_get", lambda url: (embedded, url))
    with pytest.raises(SystemExit):
        vendor.update_typst()


def test_the_helpers_get_the_numbers_of_the_published_glue():
    def glue(closure, invoke):
        return (f"makeMutClosure(arg0, arg1, __wasm_bindgen_func_elem_{closure});"
                f"return __wasm_bindgen_func_elem_{invoke}(a, state0.b, arg0, arg1)")

    names = "__wasm_bindgen_func_elem_{}|__wasm_bindgen_func_elem_{}"
    # swapped numbers: a new name may equal the other helper's old one
    wasm, bundle = names.format(11, 22).encode(), names.format(22, 11)
    assert install.rename(wasm, glue(11, 22), glue(22, 11), bundle) == bundle.encode()
    with pytest.raises(SystemExit):
        install.rename(wasm, glue(11, 22), glue(33, 44), bundle)
