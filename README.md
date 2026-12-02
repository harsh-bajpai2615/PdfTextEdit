# PdfTextEdit

Replace a word in a PDF and get back a file that is still a PDF. The new text is selectable, searchable and copy-pasteable, in the document's own embedded font, at the right position

The usual approach is to white-box the old text and draw the new text on top. The result is no longer selectable or searchable, and it prints slightly differently. This tool rewrites the glyph codes in the page's own content stream instead, so the file stays the same apart from the changed words

```bash
python3 pdftextedit.py some.pdf     # show what's on the page and whether it can be edited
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

## Three pitfalls

Each of these silently produces a plausible but wrong file, and none of them raises an error

### 1. Word positions are absolute, so a longer word overlaps the next one

Word- and LibreOffice-style exports emit one `Td` per word with an absolute x, not a
relative advance. From the sample file:

```
385.96875 -17.822266 Td <0031004400500048> Tj       % "Name"
440.94922 -17.822266 Td <001D> Tj                   % ":"
452.60938 -17.822266 Td <00350052004B00440051> Tj   % "Rohan"
509.29883 -17.822266 Td <0003> Tj                   % space
```

Nothing here says "advance by the width of the previous word": each word is placed at a
fixed coordinate. So if the replacement is a different width, every later word on that
line has to move. `replace_word()` recomputes the difference from the font's own `/W`
array and shifts every later word on the same baseline

Widths come from `/W`, and a glyph missing from `/W` is not an error. It means the
width equals `/DW`. Times New Roman Bold `a` is 500, which is also the `/DW`, so it is
absent from the array. Reading a missing entry as zero mis-positions everything after it
without any error

### 2. The embedded font is a subset, so the character you need may have no outline

The font in a PDF carries only the glyphs the page actually used

The sample cover page contains no digit `9` anywhere (not in `27.08.2026`, not in
`2026-28`, not in `261073`). The glyph is present in the font, present in the `cmap`,
correctly sized in `/W`, and empty. Writing `261090` naively prints `26109 0`, with a
blank where the `9` should be, and every check short of looking at the rendered pixels
passes

`_ensure_glyph()` detects the empty outline (`numberOfContours == 0`) and grafts the real
glyph in from the matching system font. Running `demo.py` shows it happen:

```
grafted missing glyphs: '9' into /F4
```

Adding a glyph also means adding a `ToUnicode` entry for its code, or the new character
copy-pastes as nothing

Known side effect: re-saving the font through fontTools changes glyph-edge
antialiasing very slightly at screen resolution. Metrics, positions and bounding boxes are
identical. It is invisible in print, and `verify()` reports which horizontal bands changed
so this is never mistaken for a real edit

### 3. Glyph code is not the character code

These fonts use Identity encoding, where the code in the content stream is a glyph id, not
a character. For this export family glyph id = ASCII - 29, which you can check against the
block above: `R` is ASCII 82 and encodes as `0x35` = 53

Don't hardcode 29. `_infer_offset()` derives it from the `ToUnicode` CMap and returns
`None` if the file has no single constant offset, in which case the tool refuses to edit
rather than corrupting the file

Parse `beginbfchar` and `beginbfrange` from their own sections. A bfrange entry is
`<lo> <hi> <dst>`, and a regex that looks for two hex values matches the first two values
of it and hands back a wrong offset. That bug made the tool report "UNSUPPORTED" on a file
it had already successfully edited by hand

## Verify by looking at the pixels

`verify()` does two things a text check cannot:

- confirms the new text is present and the old text is gone
- renders before and after at 150 dpi and reports which horizontal bands changed

If a shift somewhere else on the page went wrong, a text extraction still looks fine.
The pixel diff is what shows that nothing else moved. Expect one band per edited line, plus,
if a glyph was grafted, a faint band wherever that font is used (see pitfall 2)

Three renderers were checked and all agreed: poppler (`pdftoppm`), Ghostscript, and macOS
CoreGraphics (`qlmanage`)

## Scope

Handles the common Word/LibreOffice export: Type0 (CID) fonts, Identity encoding,
embedded TrueType (`FontFile2`), one `Tj` per word, absolute `Td`. `report()` tells you
up front whether a file matches, so run it before assuming anything

It does not handle Type1/CFF fonts, non-embedded fonts, re-flowing a paragraph, or
changing the number of lines

Glyph grafting pulls from system fonts, so a file whose embedded font has no local
counterpart can be inspected and shifted, but not given new characters

## Requirements

Python 3, [`fontTools`](https://github.com/fonttools/fonttools), and `pdftotext` and
`pdftoppm` (poppler) for `verify()`

```bash
pip install fonttools
brew install poppler     # or: apt install poppler-utils
```

## Files

| | |
|---|---|
| `pdftextedit.py` | the tool |
| `demo.py` | runnable example and regression test |
| `samples/cover-ORIGINAL.pdf` | a sample cover page, synthetic, with no real person's details |

## Licence

MIT

---

A [personal project](https://ramyaventures.in/projects/pdf-text-edit) of [Harsh Bajpai](https://ramyaventures.in/people/harsh), co-founder of [Ramya Ventures Private Limited](https://ramyaventures.in).
