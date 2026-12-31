#!/usr/bin/env bash
# Builds the patched Typst compiler and installs it into vendor/. See README.md.
# Run `scripts/vendor.py --typst` first. Needs git, rustup, node and python. Takes about 15 minutes; the work folder holds several GB.
set -euo pipefail
here=$(cd "$(dirname "$0")" && pwd)
work=${1:?usage: build.sh <work folder>}
tag=v0.8.0-rc4 typst=0.15.1 rust=1.92.0 bindgen=0.2.118 binaryen=123

# Says why the build stopped, also as an annotation on GitHub.
die() { echo "::error::$1" >&2; exit 1; }

mkdir -p "$work" && cd "$work"
[ -d typst.ts ] || git clone --depth 1 --branch "$tag" https://github.com/Myriad-Dreamin/typst.ts
git -C typst.ts fetch -q --depth 1 origin "refs/tags/$tag"
git -C typst.ts checkout -qf FETCH_HEAD
git -C typst.ts apply "$here/typst.ts.patch" || die "tools/compiler/typst.ts.patch does not apply to typst.ts $tag (Typst $typst). Port the patch."
cp "$here/glyph_map.rs" typst.ts/packages/compiler/src/

rustup toolchain install "$rust" --profile minimal --target wasm32-unknown-unknown
cargo "+$rust" install wasm-bindgen-cli --version "$bindgen" --root tools
(cd typst.ts && CARGO_PROFILE_RELEASE_LTO=thin cargo "+$rust" build --release --target wasm32-unknown-unknown \
  -p typst-ts-web-compiler --no-default-features --features web,misc) \
  || die "The patched compiler $tag does not build, see the log. tools/compiler/glyph_map.rs may need changes for Typst $typst."
tools/bin/wasm-bindgen --target web --out-dir pkg typst.ts/target/wasm32-unknown-unknown/release/typst_ts_web_compiler.wasm
npx --yes -p "binaryen@$binaryen" wasm-opt -Os --all-features pkg/typst_ts_web_compiler_bg.wasm -o pkg/opt.wasm
mv pkg/opt.wasm pkg/typst_ts_web_compiler_bg.wasm
python "$here/install.py" pkg
