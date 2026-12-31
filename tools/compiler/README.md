# Patched Typst compiler

The preview runs `typst-ts-web-compiler` 0.8.0-rc4 with one addition: after a compile it can also say, for every
printed letter, where it sits on the page, which characters of which source file produced it, and which paragraph,
cell or heading it belongs to. Typst knows all of this while laying out a page, but the PDF no longer contains it.
Selecting, copying and commenting on text in the preview are built on it (`web/js/features/paper*.js`).

- `glyph_map.rs`: the addition. It reads the finished pages and changes nothing about compiling or the PDF.
- `typst.ts.patch`: registers it as output format `3` (`map`) next to the PDF.
- `build.sh <work folder>`: clones, patches, builds and installs into `vendor/`.
- `install.py`: gives the result the names the published JavaScript bundle expects.

## Format

Little endian. Four `u32` sizes: run fields, glyph fields, text bytes, file name bytes. Then:

| Part | Per item |
| --- | --- |
| Runs, 18 fields | page, first glyph, glyph count, text start, text length, block id, block kind, enclosing kinds (bit set), cell id, transform (6 × `f32`), size, ascender, descender (`f32`) |
| Glyphs, 6 fields | x, width (`f32`), start and end in the run's text (2 × 16 bit), file number × 2 + exact, source start, source end |
| Text | UTF-8, the runs one after another |
| Files | one Typst file id per line |

"Exact" means the source range is this very letter. Otherwise it is the piece of code that printed it, such as `#name`.
Letters without any source (list markers, numbers) have file number `0xffffffff`.

Typst forgets where a string given to a function was written (`caption: "..."`, a table cell, `strong("...")`). Such a
text is matched with the string literals of the source: only one that is the whole text, letter by letter, counts. A
string in the code of an element is printed by that element and nowhere else. If it stays open which of several equal
strings it is, or if the text is generated (a number, the word "Figure"), it has no source.

## Updating Typst

The workflow `typst-compiler` does it: weekly for a new typst.ts release, or by hand with a version. It opens a draft
pull request, or fails and says why. It never merges. Close and reopen that pull request to start the CI checks, which
GitHub does not do for pull requests opened by a workflow.

By hand, in this order:

```bash
python scripts/bump_typst.py bump <typst.ts version>  # every pinned version, Typst CLI included
python scripts/vendor.py --typst                      # the published bundle (without its WASM copies) and renderer
tools/compiler/build.sh <work folder>                       # this compiler
pytest tests/test_typst_pins.py tests/test_compiler.py e2e/test_paper.py
```

The preview compiler and the Typst CLI must have the same Typst version; `tests/test_typst_pins.py` checks that and
every other pin. Only `0.8.0-rc3` is let through: it has Typst 0.15.0 next to the 0.15.1 CLI.
