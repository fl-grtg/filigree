//! Exact paper -> source map: for every glyph on every page, where its text came from.
use std::cmp::Ordering;
use std::collections::HashMap;
use std::ops::Range;
use std::rc::Rc;

use ::typst::foundations::{Content, Regex, StyleChain};
use ::typst::introspection::{Location, Tag};
use ::typst::layout::{Frame, FrameItem, GridCell, RepeatElem, Transform};
use ::typst::math::EquationElem;
use ::typst::model::{
    FigureCaption, FootnoteEntry, HeadingElem, OutlineEntry, ParElem, TableCell, TitleElem,
};
use ::typst::pdf::{ArtifactElem, ArtifactKind, PdfMarkerTag, PdfMarkerTagKind};
use ::typst::syntax::{FileId, LinkedNode, Source, Span, SyntaxKind};
use ::typst::text::{Glyph, RawLine, TextItem};
use ::typst::World;

type Node = (Range<usize>, SyntaxKind);

struct File {
    id: FileId,
    src: Source,
    nodes: HashMap<Span, Node>,
    strings: Strings,
}

#[derive(Default)]
struct Strings {
    /// String literals that can print text of their own, in source order.
    literals: Vec<Str>,
    /// What show rules search for. They cut a text into slices.
    cuts: Vec<Pattern>,
}

struct Str {
    range: Range<usize>,
    role: Role,
    /// Start of the outermost `let` around it.
    binding: Option<usize>,
    /// Start of the innermost function or loop around it, which can print it often. Table headers do anyway: the maximum.
    repeats: Option<usize>,
}

/// Where the code puts a string.
#[derive(Clone, Copy, PartialEq, Eq, Hash)]
enum Role {
    Text,
    /// The page header, footer, background or foreground.
    Margin,
    /// The word in front of a number, as in "Figure 1".
    Supplement,
    /// The title of the document.
    Title,
    /// A heading or figure again, as an outline lists it.
    Listed,
}

enum Pattern {
    Text(String),
    Regex(Regex),
}

/// Text without a span, as one text element printed it: a string given to a function
/// (`caption: "..."`, a table cell, `strong("...")`), a slice of one, or generated text such as a number.
struct Piece {
    glyphs: Vec<Loose>,
    block: Block,
    scopes: Scopes,
}

/// The elements around a text that know their code, innermost last.
type Scopes = Rc<Vec<(Location, Span)>>;
/// Id and kind of the innermost structure element, and whether it is in the page margin.
type Block = (u32, u32, bool);
/// File, start and end of a piece of code.
type Code = (usize, usize, usize);
/// A text, the innermost element whose code holds it, and its role.
type Owned = (usize, Option<Code>, Role);
/// Glyph, whether its place is exact (not a hyphen of the layout), and its range in the text of the string.
type Place = (usize, bool, Range<usize>);

#[derive(Clone)]
struct Loose {
    glyph: usize,
    /// In its text element.
    offset: usize,
    cluster: String,
    /// Draws the same character as the glyph before.
    again: bool,
}

impl Loose {
    /// Another glyph of the same letter, such as its accent.
    fn joins(&self, other: &Loose) -> bool {
        self.offset == other.offset && self.cluster == other.cluster && !self.cluster.is_ascii()
    }
}

/// The loose glyphs of one text item, in reading order. `None` stands for text with a span.
struct Item {
    glyphs: Vec<Option<Loose>>,
    scopes: Scopes,
    /// Left and right edge.
    x: (f64, f64),
    rtl: bool,
    /// Has letters or digits.
    word: bool,
    /// Only digits: they stay in the run of right-to-left words around them.
    number: bool,
    /// Has a mark because it runs against its paragraph.
    against: bool,
}

#[derive(Default)]
struct Direction {
    /// From right to left, once a line has shown it.
    back: Option<bool>,
    /// Width of the right-to-left words, less that of the others.
    words: f64,
}

/// A line with right-to-left words is not drawn in reading order: sort it by place, then turn the words that run the
/// other way around. The paragraph runs against the words with a direction mark, else it is the direction in which more
/// letters follow their predecessor, else the one of its lines before, else that of most of its words.
/// `before`: offset of the last letter in the line before, where a text can go on.
fn reorder(line: &mut Vec<Item>, before: Option<usize>, known: &mut Direction) {
    let order = |items: &[Item], back: bool| {
        let mut at: Vec<_> = (0..items.len()).collect();
        at.sort_by(|a, b| if back { items[*b].x.1.total_cmp(&items[*a].x.1) } else { items[*a].x.0.total_cmp(&items[*b].x.0) });
        let mut i = 0;
        while i < at.len() {
            let mut end = i;
            if items[at[i]].word && items[at[i]].rtl != back {
                for k in i + 1..at.len() {
                    let item = &items[at[k]];
                    if item.word && !item.number && item.rtl == back { break }
                    if item.word && item.rtl != back { end = k }
                }
                at[i..=end].reverse();
            }
            i = end + 1;
        }
        at
    };
    let follows = |at: &[usize]| {
        let letters = at.iter().flat_map(|i| line[*i].glyphs.iter().flatten().map(|g| g.offset));
        let all: Vec<_> = before.into_iter().chain(letters).collect();
        all.windows(2).filter(|w| w[1] > w[0]).count()
    };
    let (on, back) = (order(line, false), order(line, true));
    let sure = line.iter().find(|i| i.against).map(|i| !i.rtl).or_else(|| match follows(&back).cmp(&follows(&on)) {
        Ordering::Equal => None,
        more => Some(more == Ordering::Greater),
    });
    known.back = sure.or(known.back);
    let best = if known.back.unwrap_or(known.words > 0.0) { back } else { on };
    let mut items: Vec<_> = line.drain(..).map(Some).collect();
    line.extend(best.into_iter().filter_map(|i| items[i].take()));
}

struct Literal<'a> {
    file: usize,
    str: &'a Str,
    /// Its text and the source offset of every byte of it, and of its end.
    text: usize,
    from: Vec<usize>,
}

/// What one or more literals say.
struct Text {
    text: String,
    /// Where show rules can cut it, with both ends, and whether the part after each cut is what a rule found.
    cuts: Vec<(usize, bool)>,
    /// Printed in full somewhere.
    whole: bool,
}

struct Walk<'a> {
    world: &'a dyn World,
    files: Vec<File>,
    known: HashMap<FileId, Option<usize>>,
    /// Open structure elements, innermost last: (location, block id, kind).
    open: Vec<(Location, u32, u32)>,
    blocks: u32,
    /// Every open element that knows its code, innermost last.
    scopes: Vec<(Location, Span)>,
    /// The line being read, its block and height.
    line: Vec<Item>,
    line_at: (Block, f64),
    pieces: Vec<Piece>,
    /// Block id -> its last piece, which may go on in the next line or on the next page.
    last: HashMap<u32, usize>,
    /// Of each block.
    directions: HashMap<u32, Direction>,
}

fn index(src: &str, node: &LinkedNode, nodes: &mut HashMap<Span, Node>, strings: &mut Strings) {
    nodes.insert(node.span(), (node.range(), node.kind()));
    if node.kind() == SyntaxKind::Str {
        strings.add(src, node);
    }
    for child in node.children() {
        index(src, &child, nodes, strings);
    }
}

impl Strings {
    fn add(&mut self, src: &str, node: &LinkedNode) {
        // Settings such as `numbering: "1"` look like the numbers they generate.
        const SETTINGS: [&str; 7] = ["numbering", "kind", "font", "lang", "region", "style", "weight"];
        // The strings of these functions are names.
        const NAMES: [&str; 6] = ["numbering", "counter", "state", "label", "image", "bibliography"];
        let mut at = node.parent();
        while let Some(up) = at {
            let first = up.children().next().map_or("", |n| &src[n.range()]);
            match up.kind() {
                SyntaxKind::Named if SETTINGS.contains(&first) => return,
                SyntaxKind::Keyed if first == &src[node.range()] => return, // the key of a dictionary
                SyntaxKind::Binary if !up.children().any(|c| c.kind() == SyntaxKind::Plus) => return, // a comparison
                SyntaxKind::FuncCall if first == "regex" => {
                    let text = unescape(&src[node.range()]).0;
                    return self.cuts.extend(Regex::new(&text).ok().map(Pattern::Regex));
                }
                SyntaxKind::ShowRule => {
                    let colon = up.children().find(|c| c.kind() == SyntaxKind::Colon);
                    if colon.is_none_or(|c| node.offset() < c.offset()) {
                        return self.cuts.push(Pattern::Text(unescape(&src[node.range()]).0));
                    }
                    break; // the replacement
                }
                SyntaxKind::FuncCall if NAMES.contains(&first) || first.ends_with(".display") => return,
                SyntaxKind::Named | SyntaxKind::Keyed | SyntaxKind::Spread | SyntaxKind::Args | SyntaxKind::Array
                | SyntaxKind::Dict | SyntaxKind::Parenthesized | SyntaxKind::Binary => at = up.parent(),
                _ => break,
            }
        }
        let (mut role, mut binding, mut repeats) = (Role::Text, None, None);
        let mut at = node.parent();
        while let Some(up) = at {
            match up.kind() {
                SyntaxKind::LetBinding => binding = Some(up.offset()),
                SyntaxKind::Closure | SyntaxKind::ForLoop | SyntaxKind::WhileLoop => repeats = repeats.or(Some(up.offset())),
                SyntaxKind::FuncCall if [".header", ".footer"].iter().any(|n| callee(src, up).ends_with(n)) => {
                    repeats = Some(usize::MAX)
                }
                _ => {}
            }
            if up.kind() == SyntaxKind::Named {
                let call = up.parent().and_then(|args| args.parent()).map_or("", |call| callee(src, call));
                match up.children().next().map_or("", |n| &src[n.range()]) {
                    "header" | "footer" | "background" | "foreground" if call == "page" => role = Role::Margin,
                    "supplement" => role = Role::Supplement,
                    "title" if call == "document" => role = Role::Title,
                    _ if call == "document" => return,
                    _ => {}
                }
            }
            at = up.parent();
        }
        self.literals.push(Str { range: node.range(), role, binding, repeats });
    }
}

/// The function of a call or set rule.
fn callee<'a>(src: &'a str, call: &LinkedNode) -> &'a str {
    call.children().find(|c| matches!(c.kind(), SyntaxKind::Ident | SyntaxKind::FieldAccess)).map_or("", |c| &src[c.range()])
}

/// The text of a string node and the offset of each byte in it. An escape prints one letter for several.
fn unescape(source: &str) -> (String, Vec<usize>) {
    let (mut text, mut from) = (String::new(), vec![]);
    let inner = source.strip_prefix('"').unwrap_or(source);
    let inner = inner.strip_suffix('"').unwrap_or(inner);
    let mut rest = inner;
    while let Some(c) = rest.chars().next() {
        let at = 1 + inner.len() - rest.len();
        let (out, len) = match rest.strip_prefix('\\').and_then(|r| r.chars().next()) {
            Some('n') => ('\n', 2),
            Some('r') => ('\r', 2),
            Some('t') => ('\t', 2),
            Some(e @ ('"' | '\\')) => (e, 2),
            Some('u') if rest[2..].starts_with('{') => {
                let end = rest.find('}').unwrap_or(2);
                let code = rest.get(3..end).and_then(|h| u32::from_str_radix(h, 16).ok()).and_then(char::from_u32);
                code.map_or((c, 1), |code| (code, end + 1))
            }
            _ => (c, c.len_utf8()),
        };
        text.push(out);
        from.resize(text.len(), at);
        rest = &rest[len..];
    }
    from.push(1 + inner.len());
    (text, from)
}

fn rtl(c: char) -> bool {
    matches!(c, '\u{590}'..='\u{8ff}' | '\u{fb1d}'..='\u{fdff}' | '\u{fe70}'..='\u{fefc}')
}

/// Invisible: the layout marks a change of direction with it.
fn mark(c: char) -> bool {
    matches!(c, '\u{200e}' | '\u{200f}' | '\u{202a}'..='\u{202e}' | '\u{2066}'..='\u{2069}')
}

fn hyphen(cluster: &str) -> bool {
    matches!(cluster, "\u{ad}" | "-")
}

/// To look a text up: a line break swallows spaces and can add a hyphen.
fn key<'a>(parts: impl Iterator<Item = &'a str>) -> String {
    parts.flat_map(str::chars).filter(|c| !c.is_whitespace() && !matches!(c, '-' | '\u{ad}')).flat_map(char::to_lowercase).collect()
}

impl Text {
    fn new(text: String, patterns: &[&Pattern]) -> Self {
        let mut found = vec![];
        for p in patterns {
            match p {
                Pattern::Text(t) if t.is_empty() => {}
                Pattern::Text(t) => found.extend(text.match_indices(t.as_str()).map(|(i, t)| i..i + t.len())),
                Pattern::Regex(r) => found.extend(r.find_iter(&text).map(|m| m.range()).filter(|r| !r.is_empty())),
            }
        }
        let mut at: Vec<_> = found.iter().flat_map(|r| [r.start, r.end]).chain([0, text.len()]).collect();
        at.sort_unstable();
        at.dedup();
        if at.len() > 64 {
            at = vec![0, text.len()];
        }
        let cuts = at.into_iter().map(|a| (a, found.iter().any(|r| r.contains(&a)))).collect();
        Self { text, cuts, whole: false }
    }

    fn blank(&self, range: Range<usize>) -> bool {
        self.text.get(range).is_some_and(|t| t.trim().is_empty())
    }

    /// Puts a piece at a cut, letter by letter. Gives the cut it reaches.
    /// Text that runs against its paragraph has a direction mark of three bytes in front.
    fn place(&self, p: &Piece, cut: usize, out: &mut Vec<Place>) -> Option<usize> {
        [0, 3].into_iter().find_map(|mark| self.place_after(mark, p, cut, out))
    }

    fn place_after(&self, mark: usize, p: &Piece, cut: usize, out: &mut Vec<Place>) -> Option<usize> {
        let base = self.cuts[cut].0;
        let (mut at, before) = (base, out.len());
        for g in &p.glyphs {
            let from = base + g.offset.saturating_sub(mark); // the first letter can hold the mark
            let rest = self.text.get(from..).unwrap_or_default();
            let n: usize = rest.chars().take(g.cluster.chars().count()).map(char::len_utf8).sum();
            if n > 0 && same(&rest[..n], &g.cluster) && (from < at || self.blank(at..from)) {
                at = at.max(from + n);
                out.push((g.glyph, true, from..from + n));
            } else if hyphen(&g.cluster) {
                out.push((g.glyph, false, 0..0)); // added by the layout
            } else {
                out.truncate(before);
                return None;
            }
        }
        // a line end swallows spaces
        let end = (cut + 1..self.cuts.len()).rev().find(|c| {
            let end = self.cuts[*c].0;
            if end < at { self.blank(end..at) } else { self.blank(at..end) }
        });
        if end.is_none() {
            out.truncate(before);
        }
        end
    }

    /// Finds the whole text in the pieces from the first one on. `lost`: what a show rule replaced may be missing.
    fn read(&self, pieces: &[Piece], order: &[usize], lost: bool) -> Option<(Vec<Place>, Vec<usize>)> {
        let last = self.cuts.len() - 1;
        let gone = |c: usize| c < last && (lost && self.cuts[c].1 || self.blank(self.cuts[c].0..self.cuts[c + 1].0));
        let (mut out, mut read) = (vec![], vec![]);
        let mut cut = 0;
        let mut rest = order;
        while cut < last {
            let mut hit = None;
            'cuts: for c in cut..last {
                let window = if lost && c > cut && !read.is_empty() { 16 } else { 1 }; // behind the replacement
                for (i, p) in rest.iter().take(window).enumerate() {
                    if let Some(end) = self.place(&pieces[*p], c, &mut out) {
                        hit = Some((i, end));
                        break 'cuts;
                    }
                }
                if !gone(c) {
                    break;
                }
            }
            let Some((i, end)) = hit else {
                if !read.is_empty() && (cut..last).all(gone) {
                    break;
                }
                return None;
            };
            read.push(rest[i]);
            rest = &rest[i + 1..];
            cut = end;
        }
        Some((out, read))
    }
}

/// The literals of each text, by the innermost element whose code holds them, of those that print text. A string in the
/// code of a table is printed by that table and nowhere else. `None`: no element, such as `let` or a set rule.
fn owned(literals: &[Literal], mut elements: Vec<Code>) -> HashMap<Owned, Vec<usize>> {
    elements.sort_unstable_by_key(|e| (e.0, e.1, std::cmp::Reverse(e.2)));
    elements.dedup();
    let mut next = elements.into_iter().peekable();
    let mut open: Vec<Code> = vec![];
    let mut out: HashMap<_, Vec<usize>> = HashMap::new();
    for (i, l) in literals.iter().enumerate() {
        while let Some(e) = next.next_if(|e| (e.0, e.1) <= (l.file, l.str.range.start)) {
            open.retain(|o| o.0 == e.0 && o.2 > e.1);
            open.push(e);
        }
        open.retain(|o| o.0 == l.file && o.2 > l.str.range.start);
        out.entry((l.text, open.last().copied(), l.str.role)).or_default().push(i);
    }
    out
}

fn same(a: &str, b: &str) -> bool {
    a == b || a.to_lowercase() == b.to_lowercase()
}

impl Walk<'_> {
    fn file(&mut self, id: FileId) -> Option<usize> {
        if let Some(hit) = self.known.get(&id) {
            return *hit;
        }
        let hit = self.world.source(id).ok().map(|src| {
            let (mut nodes, mut strings) = (HashMap::new(), Strings::default());
            index(src.text(), &LinkedNode::new(src.root()), &mut nodes, &mut strings);
            self.files.push(File { id, src, nodes, strings });
            self.files.len() - 1
        });
        self.known.insert(id, hit);
        hit
    }

    /// One origin per glyph: [file << 1 | exact, from, to] in UTF-8 offsets.
    /// Glyphs of one source node are checked as a whole string: a show rule that
    /// splits a text restarts the offsets, and one letter can match by accident.
    fn origins(&mut self, t: &TextItem) -> Vec<[u32; 3]> {
        let mut out = Vec::with_capacity(t.glyphs.len());
        let mut i = 0;
        while i < t.glyphs.len() {
            let span = t.glyphs[i].span.0;
            let mut j = i + 1;
            while j < t.glyphs.len() && t.glyphs[j].span.0 == span {
                j += 1;
            }
            let part = &t.glyphs[i..j];
            i = j;
            let hit = span.id().and_then(|id| self.file(id));
            let node = hit.and_then(|fi| Some((fi, self.files[fi].nodes.get(&span)?.clone())));
            let Some((fi, (range, kind))) = node else {
                out.extend(part.iter().map(|_| NONE));
                continue;
            };
            let src = &self.files[fi].src;
            let body = &src.text()[range.clone()];
            let whole = [(fi as u32) << 1, range.start as u32, range.end as u32];
            if !matches!(kind, SyntaxKind::Text | SyntaxKind::MathText | SyntaxKind::Str) {
                out.extend(part.iter().map(|_| whole));
                continue;
            }
            // (offset, printed cluster), without glyphs the layout inserted (hyphens)
            let own = |g: &Glyph| !hyphen(&t.text[g.range()]);
            let fits = |shift: isize| {
                part.iter().filter(|g| own(g)).all(|g| {
                    let from = g.span.1 as isize + shift;
                    let c = &t.text[g.range()];
                    from >= 0
                        && body.get(from as usize..).is_some_and(|rest| {
                            let n: usize = rest.chars().take(c.chars().count()).map(char::len_utf8).sum();
                            same(&rest[..n], c)
                        })
                })
            };
            let mut shift = fits(0).then_some(0);
            if shift.is_none() {
                // a sliced text: unique place in its node, or the node as a whole
                let first = part.iter().map(|g| g.span.1).min().unwrap_or(0) as isize;
                let mut all = body.char_indices().map(|(b, _)| b as isize - first).filter(|s| fits(*s));
                shift = all.next();
                if all.next().is_some() {
                    shift = None;
                }
            }
            for g in part {
                let c = &t.text[g.range()];
                let exact = shift.and_then(|s| {
                    let from = (g.span.1 as isize + s) as usize;
                    let rest = body.get(from..)?;
                    let n: usize = rest.chars().take(c.chars().count()).map(char::len_utf8).sum();
                    let from = range.start + from;
                    same(&rest[..n], c).then(|| [(fi as u32) << 1 | 1, from as u32, (from + n) as u32])
                });
                out.push(exact.unwrap_or_else(|| whole));
            }
        }
        out
    }

    /// Collects the text without a span, line by line.
    fn loose(&mut self, t: &TextItem, first: usize, (x, y): (f64, f64)) {
        let margin = self.open.iter().any(|o| o.2 == MARGIN);
        let block = self.open.last().map_or((0, 0, false), |o| (o.1, o.2, margin));
        if block.1 == FILL || t.glyphs.is_empty() {
            return;
        }
        // marks on a letter are items of their own, a bit higher or lower
        if self.line_at.0 != block || (self.line_at.1 - y).abs() > t.size.to_pt() / 2.0 {
            self.end_line();
        }
        self.line_at = (block, y);
        let word = t.text.chars().any(char::is_alphanumeric);
        let number = word && !t.text.chars().any(char::is_alphabetic);
        let x = (x, x + t.width().to_pt());
        let mut item = Item { glyphs: vec![None], scopes: Rc::default(), x, rtl: t.text.chars().any(rtl), word, number,
            against: word && !number && t.text.contains(['\u{202a}', '\u{202b}', '\u{202c}']) };
        if t.glyphs.iter().any(|g| g.span.0.is_detached()) {
            item.scopes = Rc::new(self.scopes.clone());
            let mut order: Vec<_> = (0..t.glyphs.len()).collect();
            if t.glyphs[0].range.start > t.glyphs[t.glyphs.len() - 1].range.start {
                order.reverse();
            }
            item.glyphs = order.iter().enumerate().map(|(k, i)| {
                let g = &t.glyphs[*i];
                g.span.0.is_detached().then(|| Loose {
                    glyph: first + i,
                    offset: g.span.1 as usize,
                    cluster: t.text[g.range()].chars().filter(|c| !mark(*c)).collect(),
                    again: k > 0 && t.glyphs[order[k - 1]].range == g.range,
                })
            }).collect();
        }
        // Marks on a letter can be items of their own. They must stay with it when the line is sorted.
        let joins = |a: Option<&Option<Loose>>, b: Option<&Option<Loose>>| matches!((a, b), (Some(Some(a)), Some(Some(b))) if a.joins(b));
        match self.line.last_mut() {
            Some(left) if !item.rtl && joins(left.glyphs.last(), item.glyphs.first()) => {
                left.glyphs.append(&mut item.glyphs);
                left.x.1 = left.x.1.max(item.x.1);
                left.against |= item.against;
            }
            Some(left) if item.rtl && joins(left.glyphs.first(), item.glyphs.last()) => {
                item.glyphs.append(&mut left.glyphs);
                item.x = (item.x.0.min(left.x.0), item.x.1.max(left.x.1));
                item.against |= left.against;
                *left = item;
            }
            _ => self.line.push(item),
        }
    }

    /// Cuts a line into pieces. Offsets start anew in every text element, so they tell where one ends.
    fn end_line(&mut self) {
        let mut line = std::mem::take(&mut self.line);
        let block = self.line_at.0;
        let known = self.directions.entry(block.0).or_default();
        for i in line.iter().filter(|i| i.word && !i.number) {
            known.words += if i.rtl { i.x.1 - i.x.0 } else { i.x.0 - i.x.1 };
        }
        if line.iter().any(|i| i.rtl) {
            let before = self.last.get(&block.0).and_then(|p| self.pieces[*p].glyphs.last());
            reorder(&mut line, before.map(|g| g.offset), known);
        }
        for (g, scopes) in line.into_iter().flat_map(|i| i.glyphs.into_iter().map(move |g| (g, i.scopes.clone()))) {
            let Some(mut g) = g else {
                self.last.remove(&block.0);
                continue;
            };
            if g.cluster.is_empty() {
                continue;
            }
            let on = self.last.get(&block.0).copied().filter(|p| {
                // a hyphen added at a line end has the offset of the letter after it
                let tail = self.pieces[*p].glyphs.last().unwrap();
                g.offset > tail.offset || g.offset == tail.offset && (g.again || g.joins(tail) || hyphen(&tail.cluster))
            });
            let at = on.unwrap_or_else(|| {
                self.pieces.push(Piece { glyphs: vec![], block, scopes });
                self.pieces.len() - 1
            });
            self.last.insert(block.0, at);
            let glyphs = &mut self.pieces[at].glyphs;
            g.again |= glyphs.last().is_some_and(|tail| g.joins(tail));
            glyphs.push(g);
        }
    }

    /// Gives the letters of a string argument their place in the source. Typst drops the span of such a string, but
    /// its text element is the string itself: only a literal that is the whole element, letter by letter, counts.
    /// It must also belong there (see `owned`), and of several equal ones it must be clear which one it is.
    fn strings(&mut self, glyphs: &mut [u32]) {
        self.end_line();
        let pieces = std::mem::take(&mut self.pieces);
        let mut code: HashMap<Span, Option<Code>> = HashMap::new();
        for span in pieces.iter().flat_map(|p| p.scopes.iter()).map(|s| s.1) {
            if !code.contains_key(&span) {
                let file = span.id().and_then(|id| self.file(id));
                let at = file.and_then(|f| self.files[f].nodes.get(&span).map(|n| (f, n.0.start, n.0.end)));
                code.insert(span, at);
            }
        }
        let patterns: Vec<_> = self.files.iter().flat_map(|f| &f.strings.cuts).collect();
        let (mut literals, mut texts): (Vec<Literal>, Vec<Text>) = (vec![], vec![]);
        let mut same_text: HashMap<String, usize> = HashMap::new();
        for (file, f) in self.files.iter().enumerate() {
            for str in &f.strings.literals {
                let (text, from) = unescape(&f.src.text()[str.range.clone()]);
                let text = *same_text.entry(text).or_insert_with_key(|text| {
                    texts.push(Text::new(text.clone(), &patterns));
                    texts.len() - 1
                });
                literals.push(Literal { file, str, text, from });
            }
        }
        // every text the first piece of a string can have
        let mut known: HashMap<String, Vec<usize>> = HashMap::new();
        let mut full: HashMap<String, Vec<usize>> = HashMap::new();
        for (i, t) in texts.iter().enumerate() {
            full.entry(key([t.text.as_str()].into_iter())).or_default().push(i);
            let last = t.cuts.len() - 1;
            let starts = (0..last).take_while(|c| *c == 0 || t.cuts[c - 1].1);
            let mut keys: Vec<_> = starts.flat_map(|c| (c + 1..=last).map(move |e| (c, e)))
                .map(|(c, e)| key([&t.text[t.cuts[c].0..t.cuts[e].0]].into_iter())).collect();
            keys.sort_unstable();
            keys.dedup();
            for k in keys {
                known.entry(k).or_default().push(i);
            }
        }
        let mut owned = owned(&literals, code.values().flatten().copied().collect());
        let listed: Vec<_> = owned.iter().filter(|(of, _)| of.1.is_some_and(|(file, from, _)| {
            let code = &self.files[file].src.text()[from..];
            code.starts_with("heading(") || code.starts_with("figure(")
        })).map(|(of, l)| ((of.0, None, Role::Listed), l.clone())).collect();
        for (of, l) in listed {
            let all = owned.entry(of).or_default();
            all.extend(l);
            all.sort_unstable();
        }
        let mut order: HashMap<u32, Vec<usize>> = HashMap::new();
        for (i, p) in pieces.iter().enumerate() {
            order.entry(p.block.0).or_default().push(i);
        }
        // The letters of every string found, by its text and the element that prints it.
        let mut found: Vec<(Owned, Vec<Vec<Place>>)> = vec![];
        let mut groups: HashMap<(Option<Location>, Owned), usize> = HashMap::new();
        let mut done = vec![false; pieces.len()];
        // First every string that is printed in full. Only one that is not can have lost a word to a show rule.
        for (lost, (i, p)) in [false, true].into_iter().flat_map(|lost| pieces.iter().enumerate().map(move |p| (lost, p))) {
            if done[i] {
                continue;
            }
            let word = key(p.glyphs.iter().filter(|g| !g.again).map(|g| g.cluster.as_str()));
            let Some(alike) = known.get(&word).filter(|_| !word.is_empty()) else { continue };
            // A number or a single letter is generated, unless it is what the innermost element around it was given.
            let short = word.chars().filter(|c| c.is_alphabetic()).count() < 2;
            if short && !matches!(p.block.1, 0 | PAR | CELL) {
                continue;
            }
            let after = &order[&p.block.0];
            let after = &after[after.partition_point(|k| *k < i)..];
            // Many strings can begin alike ("Item 1", "Item 2" ... with a rule for the numbers): look the whole text up.
            let mut whole = vec![];
            if alike.len() > 16 {
                let mut text = String::new();
                for k in after.iter().take(if lost { 0 } else { 32 }) {
                    text.push_str(&key(pieces[*k].glyphs.iter().filter(|g| !g.again).map(|g| g.cluster.as_str())));
                    whole.extend(full.get(&text).into_iter().flatten().copied());
                }
            }
            let alike = if alike.len() > 16 { &whole } else { alike };
            let numbered = after.get(1).is_some_and(|k| pieces[*k].glyphs[0].cluster.starts_with('\u{a0}'));
            let roles: &[Role] = match (numbered, p.block.1) {
                (true, _) => &[Role::Supplement],
                _ if p.block.2 => &[Role::Margin, Role::Text, Role::Supplement],
                (_, HEADING) => &[Role::Text, Role::Supplement, Role::Title],
                (_, ENTRY) => &[Role::Listed, Role::Text, Role::Supplement],
                _ => &[Role::Text, Role::Supplement],
            };
            let around = p.scopes.iter().rev().take(if short { 1 } else { usize::MAX });
            let mut scopes: Vec<_> = around.filter_map(|s| Some((Some(s.0), Some(code[&s.1]?)))).collect();
            if !short {
                scopes.push((None, None));
            }
            let belongs = |t: usize| scopes.iter().find_map(|(at, owner)| {
                roles.iter().map(|role| (t, *owner, *role)).find(|of| owned.contains_key(of)).map(|of| (*at, of))
            });
            // the exact spelling before one that a show rule could have turned into capitals
            let hit = alike.iter().filter(|t| !lost || !texts[**t].whole).filter_map(|t| {
                let (at, of) = belongs(*t)?;
                let (places, read) = texts[*t].read(&pieces, after, lost)?;
                read.iter().all(|k| !done[*k]).then_some(((at, of), places, read))
            }).min_by_key(|((_, of), ..)| !texts[of.0].text.starts_with(p.glyphs[0].cluster.as_str()));
            let Some(((at, of), places, read)) = hit else { continue };
            texts[of.0].whole |= !lost;
            for k in read {
                done[k] = true;
            }
            let group = *groups.entry((at, of)).or_insert_with(|| {
                found.push((of, vec![]));
                found.len() - 1
            });
            found[group].1.push(places);
        }
        for (of, prints) in found {
            // One literal prints often if a function, loop or header repeats it, else the others are computed. Several
            // equal ones print in the order they are written, each once, if they stand together.
            let same = &owned[&of];
            let (first, n) = (&literals[same[0]], prints.len());
            let clear = match of.1 {
                Some(element) if same.len() == 1 => n == 1 || first.str.repeats.is_some_and(|at| at > element.1),
                None if same.len() > 1 => n == same.len()
                    && same.iter().all(|l| (literals[*l].file, literals[*l].str.binding) == (first.file, first.str.binding)),
                _ => same.len() == 1 || n == same.len(),
            };
            if !clear {
                continue;
            }
            for (i, places) in prints.into_iter().enumerate() {
                let l = &literals[same[i.min(same.len() - 1)]];
                for (glyph, exact, range) in places {
                    let at = if exact { l.from[range.start]..l.from[range.end] } else { 0..l.str.range.len() };
                    glyphs[glyph * 6 + 3..glyph * 6 + 6].copy_from_slice(
                        &[(l.file as u32) << 1 | exact as u32, (l.str.range.start + at.start) as u32, (l.str.range.start + at.end) as u32]);
                }
            }
        }
    }

    fn frame(&mut self, frame: &Frame, ts: Transform, page: u32, out: &mut Out) {
        for (pos, item) in frame.items() {
            let ts = ts.pre_concat(Transform::translate(pos.x, pos.y));
            match item {
                FrameItem::Group(g) => self.frame(&g.frame, ts.pre_concat(g.transform), page, out),
                FrameItem::Tag(Tag::Start(elem, _)) => {
                    if !elem.span().is_detached() {
                        self.scopes.push((elem.location().unwrap(), elem.span()));
                    }
                    let kind = kind(elem);
                    if kind != 0 {
                        self.blocks += 1;
                        self.open.push((elem.location().unwrap(), self.blocks, kind));
                    }
                }
                // Elements can end on a later page, after other ones started: close by identity.
                FrameItem::Tag(Tag::End(loc, ..)) => {
                    if let Some(i) = self.open.iter().rposition(|o| o.0 == *loc) {
                        self.open.remove(i);
                    }
                    if let Some(i) = self.scopes.iter().rposition(|s| s.0 == *loc) {
                        self.scopes.remove(i);
                    }
                }
                FrameItem::Text(t) => {
                    let origins = self.origins(t);
                    self.loose(t, out.glyphs.len() / 6, (ts.tx.to_pt(), ts.ty.to_pt()));
                    let m = t.font.metrics();
                    out.runs.extend([page, out.glyphs.len() as u32 / 6, t.glyphs.len() as u32, out.text.len() as u32, t.text.len() as u32]);
                    let last = self.open.last().map_or((0, 0), |o| (o.1, o.2));
                    let all = self.open.iter().fold(0, |a, o| a | 1 << o.2);
                    let cell = self.open.iter().rev().find(|o| o.2 == CELL).map_or(0, |o| o.1);
                    out.runs.extend([last.0, last.1, all, cell]);
                    out.runs.extend(
                        [ts.sx.get(), ts.ky.get(), ts.kx.get(), ts.sy.get(), ts.tx.to_pt(), ts.ty.to_pt(),
                         t.size.to_pt(), m.ascender.at(t.size).to_pt(), m.descender.at(t.size).to_pt()]
                        .map(|v| (v as f32).to_bits()));
                    out.text.push_str(&t.text);
                    let mut x = 0.0;
                    for (g, [f, from, to]) in t.glyphs.iter().zip(origins) {
                        let w = g.x_advance.at(t.size).to_pt();
                        out.glyphs.extend([(x as f32).to_bits(), (w as f32).to_bits(),
                            (g.range.start as u32) << 16 | g.range.end as u32, f, from, to]);
                        x += w;
                    }
                }
                _ => {}
            }
        }
    }
}

// Structure kinds, shared with web/js/features/paper.js.
const PAR: u32 = 1;
const HEADING: u32 = 2;
const CELL: u32 = 4;
const ENTRY: u32 = 7;
const MARGIN: u32 = 10;
const FILL: u32 = 11;
fn kind(elem: &Content) -> u32 {
    if elem.is::<ParElem>() { PAR }
    else if elem.is::<HeadingElem>() || elem.is::<TitleElem>() { HEADING }
    else if let Some(t) = elem.to_packed::<PdfMarkerTag>() {
        use PdfMarkerTagKind::*;
        if matches!(t.kind, ListItemLabel | ListItemBody | TermsItemBody) { 3 } else { 0 }
    }
    else if elem.is::<TableCell>() || elem.is::<GridCell>() { CELL }
    else if elem.is::<FigureCaption>() { 5 }
    else if elem.is::<FootnoteEntry>() { 6 }
    else if elem.is::<OutlineEntry>() { ENTRY }
    else if elem.is::<RawLine>() { 8 }
    else if elem.to_packed::<EquationElem>().is_some_and(|e| e.block.get(StyleChain::default())) { 9 }
    else if elem.is::<RepeatElem>() { FILL }
    else if let Some(a) = elem.to_packed::<ArtifactElem>() {
        // Headers, footers, watermarks and line numbers; other artifacts are ordinary decoration.
        if a.kind.get(StyleChain::default()) == ArtifactKind::Other { 0 } else { MARGIN }
    }
    else { 0 }
}

const NONE: [u32; 3] = [u32::MAX, 0, 0];

#[derive(Default)]
struct Out {
    runs: Vec<u32>,
    glyphs: Vec<u32>,
    text: String,
}

pub fn glyph_map<'a>(world: &dyn World, frames: impl Iterator<Item = &'a Frame>) -> Vec<u8> {
    let mut w = Walk { world, files: vec![], known: HashMap::new(), open: vec![], blocks: 0, scopes: vec![], line: vec![],
        line_at: ((0, 0, false), 0.0), pieces: vec![], last: HashMap::new(), directions: HashMap::new() };
    w.file(world.main());
    let mut out = Out::default();
    for (i, f) in frames.enumerate() {
        w.frame(f, Transform::identity(), i as u32, &mut out);
    }
    w.strings(&mut out.glyphs);
    let files: Vec<String> = w.files.iter().map(|f| format!("{:?}", f.id)).collect();
    let files = files.join("\n");
    let mut bytes = Vec::new();
    for n in [out.runs.len(), out.glyphs.len(), out.text.len(), files.len()] {
        bytes.extend((n as u32).to_le_bytes());
    }
    for v in out.runs.iter().chain(&out.glyphs) {
        bytes.extend(v.to_le_bytes());
    }
    bytes.extend(out.text.as_bytes());
    bytes.extend(files.as_bytes());
    bytes
}
