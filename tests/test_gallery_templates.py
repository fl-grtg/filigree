"""Every template of the New project dialog compiles without an error or a warning."""
import ast
import re
import shutil
import subprocess
from pathlib import Path

import pytest

GALLERY = (Path(__file__).resolve().parents[1] / "web/js/features/gallery.js").read_text(encoding="utf-8")
TEMPLATES = {name: ast.literal_eval(src) for name, src in re.findall(r"\{ id: '(\w+)'.*?src: ('(?:[^'\\]|\\.)*') \}", GALLERY)}


def test_all_templates_are_found():
    assert len(TEMPLATES) == len(re.findall(r"^  \{ id: '\w+', tk: 'gallery\.g", GALLERY, re.M)) > 1


@pytest.mark.skipif(not shutil.which("typst"), reason="needs the Typst CLI")
@pytest.mark.parametrize("name", TEMPLATES)
def test_template_compiles_cleanly(name, tmp_path):
    source = tmp_path / "main.typ"
    source.write_text(TEMPLATES[name], encoding="utf-8")
    done = subprocess.run(["typst", "compile", str(source), str(tmp_path / "out.pdf")], capture_output=True, text=True, encoding="utf-8", timeout=60)
    assert (done.returncode, done.stderr) == (0, "")
