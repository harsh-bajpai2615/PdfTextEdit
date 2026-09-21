# pdf-text-edit — change words inside a PDF, keeping them real text

Replace a word in a PDF and get back a file that is still a PDF: the new text is
**selectable, searchable and copy-pasteable**, in the document's own embedded font, at the
right position.

**It is not an overlay.** White-boxing the old text and drawing new text on top is the
usual trick, and it is wrong: the result stops being selectable, stops being searchable,
and prints slightly differently. This rewrites the glyph codes in the page's own content
stream, so the file stays exactly what it was, with different words in it.

```bash
python3 pdftextedit.py some.pdf     # what's on the page, and can it be edited?
python3 demo.py                     # runnable example + regression test
```

```python
from pdftextedit import PdfTextEditor, verify

ed = PdfTextEditor("in.pdf")
ed.replace_word("Rohan", "Priya")
ed.replace_word("261073", "261090")
ed.save("out.pdf")

verify("in.pdf", "out.pdf", expect_text=["261090"], forbid_text=["261073"])
```

---

## The three things that make this harder than it looks

Each of these silently produces a *plausible but wrong* file. None of them throws an error.

### ① Word positions are absolute, so a longer word overlaps the next one

Word- and LibreOffice-style exports emit one `Td` per word with an **absolute** x, not a
relative advance. Straight out of the sample file:

```
385.96875 -17.822266 Td <0031004400500048> Tj       % "Name"
440.94922 -17.822266 Td <001D> Tj                   % ":"
452.60938 -17.822266 Td <00350052004B00440051> Tj   % "Rohan"
509.29883 -17.822266 Td <0003> Tj                   % space
```

Nothing here says "advance by the width of the previous word" — each word is placed at a
fixed coordinate. So if the replacement is a different width, every later word on that
line has to move. `replace_word()` recomputes the difference from the font's own `/W`
array and shifts every later word **on the same baseline**.

Widths come from `/W`, and **a glyph missing from `/W` is not an error** — it means the
width equals `/DW`. Times New Roman Bold `a` is 500, which is also the `/DW`, so it is
simply absent from the array. Reading a missing entry as zero silently mis-positions
everything after it.

### ② The embedded font is a SUBSET — the character you need may have no outline

This is the one that will bite. The font in a PDF carries only the glyphs the page
actually used.

The sample cover page contains no digit `9` anywhere — not in `27.08.2026`, not in
`2026-28`, not in `261073`. Its glyph is present in the font, present in the `cmap`,
correctly sized in `/W`, and **empty**. Writing `261090` naively prints `26109 0`, with a
blank where the `9` should be — and every check short of looking at the rendered pixels
passes.

`_ensure_glyph()` detects the empty outline (`numberOfContours == 0`) and grafts the real
glyph in from the matching system font. Run `demo.py` and you will see it happen:

```
grafted missing glyphs: '9' into /F4
```

Adding a glyph also means adding a `ToUnicode` entry for its code, or the new character
copy-pastes as nothing.

**Side effect, accepted:** re-saving the font through fontTools changes glyph-edge
antialiasing very slightly at screen resolution. Metrics, positions and bounding boxes are
identical. It is invisible in print, and `verify()` reports which horizontal bands changed
so this is never mistaken for a real edit.

### ③ Glyph code ≠ character code

These fonts use Identity encoding, where the code in the content stream is a glyph id, not
a character. For this export family glyph id = ASCII − 29 — you can check it against the
block above: `R` is ASCII 82 and encodes as `0x35` = 53.

**Do not hardcode 29.** `_infer_offset()` derives it from the `ToUnicode` CMap and returns
`None` if the file has no single constant offset, in which case the tool refuses to edit
rather than corrupting the file.

Parse `beginbfchar` and `beginbfrange` from their **own sections**. A bfrange entry is
`<lo> <hi> <dst>`, and a two-hex-value regex cheerfully matches its first two entries and
hands back a wrong offset. That bug made the tool report "UNSUPPORTED" on a file it had
already successfully edited by hand.

---

## Verify by looking at the pixels

`verify()` does two things a text check cannot:

- confirms the new text is present and the old text is gone, **and**
- renders before and after at 150 dpi and reports **which horizontal bands changed**.

If a shift somewhere else on the page went wrong, a text extraction still looks perfect.
The pixel diff is what proves nothing else moved. Expect one band per edited line, plus —
if a glyph was grafted — a faint band wherever that font is used, from ②.

Three renderers were checked and all agreed: poppler (`pdftoppm`), Ghostscript, and macOS
CoreGraphics (`qlmanage`).

---

## Scope

Handles the common Word/LibreOffice export: **Type0 (CID) fonts, Identity encoding,
embedded TrueType (`FontFile2`), one `Tj` per word, absolute `Td`**. `report()` tells you
up front whether a file matches — run it before assuming anything.

It does **not** handle Type1/CFF fonts, non-embedded fonts, re-flowing a paragraph, or
changing the number of lines.

Glyph grafting pulls from system fonts, so a file whose embedded font has no local
counterpart can be inspected and shifted, but not given new characters.

## Requirements

Python 3, [`fontTools`](https://github.com/fonttools/fonttools), and `pdftotext` +
`pdftoppm` (poppler) for `verify()`.

```bash
pip install fonttools
brew install poppler     # or: apt install poppler-utils
```

## Files

| | |
|---|---|
| `pdftextedit.py` | the tool |
| `demo.py` | runnable example and regression test |
| `samples/cover-ORIGINAL.pdf` | a sample cover page — synthetic, no real person's details |

## Licence

MIT.
