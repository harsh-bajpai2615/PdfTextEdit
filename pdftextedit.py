# -*- coding: utf-8 -*-
"""Edit words inside a PDF's own text layer, keeping it real text.

Not an overlay. It rewrites the glyph codes in the page content stream, so the result
stays selectable, searchable and vector-sharp, and prints identically to the original.

Written for one-page form-style documents where a couple of fields (a name, a reference
number) need changing and the file has to stay a real PDF. The three things that make
this harder than it looks are documented in README.md; this file implements the fixes
for all three.

Usage
-----
    from pdftextedit import PdfTextEditor
    ed = PdfTextEditor("in.pdf")
    ed.report()                                # see what's on the page
    ed.replace_word("Rohan", "Priya")          # positions of later words are recomputed
    ed.replace_word("Deshmukh", "Nair")
    ed.replace_word("261073",  "261090")       # '9' is absent from the subset: grafted in
    ed.save("out.pdf")

Only handles the common LibreOffice/Word export shape: Type0 (CID) fonts with an
Identity encoding, one TJ/Tj per word, absolute Td per word. `report()` tells you
whether your file matches; if it does not, it says so rather than corrupting the file.
"""
import io
import re
import copy

import pypdf
from pypdf.generic import DecodedStreamObject, NameObject, NumberObject
from fontTools.ttLib import TTFont

# Fallback fonts to graft a missing glyph from, in order of preference.
SYSTEM_FONTS = {
    "TimesNewRomanPSMT":      "/System/Library/Fonts/Supplemental/Times New Roman.ttf",
    "TimesNewRomanPS-BoldMT": "/System/Library/Fonts/Supplemental/Times New Roman Bold.ttf",
    "Arial-BoldMT":           "/System/Library/Fonts/Supplemental/Arial Bold.ttf",
    "ArialMT":                "/System/Library/Fonts/Supplemental/Arial.ttf",
    "Calibri":                "/System/Library/Fonts/Supplemental/Calibri.ttf",
}

TJ = re.compile(r'<([0-9A-Fa-f]+)>\s*Tj')
TD = re.compile(r'^(-?[\d.]+)\s+(-?[\d.]+)\s+Td\s+<([0-9A-Fa-f]+)>\s*Tj\s*$')


class PdfTextEditor:
    def __init__(self, path, page=0):
        self.path = path
        self.pageno = page
        self.reader = pypdf.PdfReader(path)
        self.writer = pypdf.PdfWriter(clone_from=path)
        self.page = self.writer.pages[page]
        self.content = self.page.get_contents().get_data().decode("latin-1")
        self.fonts = {}          # "/F4" -> dict(offset, ttf, widths, dw, basefont, obj)
        self._patched = set()
        self._load_fonts()

    # ------------------------------------------------------------------ setup
    def _load_fonts(self):
        res = self.page["/Resources"]
        for key, ref in res.get("/Font", {}).items():
            f = ref.get_object()
            if f.get("/Subtype") != "/Type0":
                continue
            df = f["/DescendantFonts"][0].get_object()
            fd = df["/FontDescriptor"].get_object()
            if "/FontFile2" not in fd:
                continue
            ttf = TTFont(io.BytesIO(fd["/FontFile2"].get_data()))
            self.fonts[key] = dict(
                obj=f, desc=df, fd=fd, ttf=ttf,
                basefont=str(f["/BaseFont"]).split("+")[-1],
                widths=self._parse_w(df), dw=float(df.get("/DW", 1000)),
                offset=None, dirty=False,
            )
            self.fonts[key]["offset"] = self._infer_offset(key)

    @staticmethod
    def _parse_w(df):
        """The /W array -> {glyph code: width per 1000}."""
        out, W = {}, [x.get_object() if hasattr(x, "get_object") else x
                      for x in df.get("/W", [])]
        i = 0
        while i < len(W):
            a = W[i]
            nxt = W[i + 1]
            if isinstance(nxt, (list, tuple)) or hasattr(nxt, "__len__"):
                for j, x in enumerate(nxt):
                    out[int(a) + j] = float(x)
                i += 2
            else:
                for g in range(int(a), int(nxt) + 1):
                    out[g] = float(W[i + 2])
                i += 3
        return out

    def _infer_offset(self, key):
        """These exports map ASCII to glyph ids by a constant offset (usually 29).

        Derive it from the ToUnicode CMap rather than assuming, and return None if
        the file does not actually have a constant offset -- in which case this tool
        must refuse to touch it.
        """
        f = self.fonts[key]["obj"]
        if "/ToUnicode" not in f:
            return None
        cmap = f["/ToUnicode"].get_data().decode("latin-1")
        pairs = []
        # bfchar and bfrange must be parsed from their OWN sections. A bfrange line
        # is <lo> <hi> <dst>, and a two-<hex> pattern happily matches its first two
        # entries, which silently yields a wrong offset.
        for body in re.findall(r"beginbfrange(.*?)endbfrange", cmap, re.S):
            for lo, _hi, dst in re.findall(
                    r"<([0-9A-Fa-f]{4})>\s*<([0-9A-Fa-f]{4})>\s*<([0-9A-Fa-f]{4})>", body):
                pairs.append((int(lo, 16), int(dst, 16)))
        for body in re.findall(r"beginbfchar(.*?)endbfchar", cmap, re.S):
            for src, dst in re.findall(
                    r"<([0-9A-Fa-f]{4})>\s*<([0-9A-Fa-f]{4})>", body):
                pairs.append((int(src, 16), int(dst, 16)))
        offs = {d - s for s, d in pairs if 0x20 <= d < 0x7F}
        return offs.pop() if len(offs) == 1 else None

    # ------------------------------------------------------- codes and widths
    def gid(self, key, ch):
        return ord(ch) - self.fonts[key]["offset"]

    def hexcodes(self, key, text):
        return "".join("%04X" % self.gid(key, c) for c in text)

    def width(self, key, text, size):
        f = self.fonts[key]
        return sum(f["widths"].get(self.gid(key, c), f["dw"]) for c in text) * size / 1000.0

    # ---------------------------------------------------------- introspection
    def words(self):
        """[(font, size, x, y, text, whole_line)] for every Tj on the page."""
        out, font, size = [], None, None
        for line in self.content.split("\n"):
            m = re.match(r"^/(\w+)\s+([\d.]+)\s+Tf$", line.strip())
            if m:
                font, size = "/" + m.group(1), float(m.group(2))
                continue
            m = TD.match(line.strip())
            if m and font in self.fonts and self.fonts[font]["offset"] is not None:
                x, y, hx = float(m.group(1)), float(m.group(2)), m.group(3)
                txt = "".join(chr(int(hx[i:i + 4], 16) + self.fonts[font]["offset"])
                              for i in range(0, len(hx), 4))
                out.append((font, size, x, y, txt, line))
        return out

    def report(self):
        print("file      :", self.path)
        for k, f in self.fonts.items():
            print("font %-4s : %-28s offset=%s  %s" % (
                k, f["basefont"], f["offset"],
                "OK" if f["offset"] is not None else "UNSUPPORTED - do not edit"))
        print("words on page %d:" % self.pageno)
        for font, size, x, y, txt, _ in self.words():
            if txt.strip():
                print("   %-4s %5.1fpt  x=%8.2f  %r" % (font, size, x, txt))

    # -------------------------------------------------------------- the edit
    def replace_word(self, old, new, occurrence=0):
        """Swap one whole word, then shift every later word on that same line.

        Word positions are absolute, so a longer or shorter replacement would
        otherwise overlap the next word or leave a gap.
        """
        hits = [w for w in self.words() if w[4] == old]
        if not hits:
            raise ValueError("word not found on page: %r" % old)
        font, size, x, y, _, oldline = hits[occurrence]

        for ch in new:
            self._ensure_glyph(font, ch)

        newline = oldline.replace("<%s>" % self.hexcodes(font, old),
                                  "<%s>" % self.hexcodes(font, new))
        assert self.content.count(oldline) >= 1
        self.content = self.content.replace(oldline, newline, 1)

        shift = self.width(font, new, size) - self.width(font, old, size)
        if abs(shift) > 1e-9:
            self._shift_rest_of_line(font, size, y, x, shift)
        return shift

    def _shift_rest_of_line(self, font, size, y, after_x, shift):
        """Move every word further right on the same baseline by `shift`."""
        def fmt(v):
            return ("%.5f" % v).rstrip("0").rstrip(".")
        for f2, s2, x2, y2, _txt, line in self.words():
            if f2 != font or abs(y2 - y) > 1e-6 or x2 <= after_x + 1e-9:
                continue
            m = TD.match(line.strip())
            newline = line.replace("%s %s Td" % (m.group(1), m.group(2)),
                                   "%s %s Td" % (fmt(x2 + shift), m.group(2)), 1)
            self.content = self.content.replace(line, newline, 1)

    # ------------------------------------------------------- missing glyphs
    def _ensure_glyph(self, key, ch):
        """Subset fonts only carry the glyphs the original page used.

        A character that never appeared on the page has an EMPTY outline and would
        print as a blank. Graft it in from the matching system font.
        """
        f = self.fonts[key]
        g = self.gid(key, ch)
        order = f["ttf"].getGlyphOrder()
        if g >= len(order):
            raise ValueError("glyph id %d for %r is outside the subset font" % (g, ch))
        name = order[g]
        if f["ttf"]["glyf"][name].numberOfContours != 0:
            return                                      # already present
        src_path = SYSTEM_FONTS.get(f["basefont"])
        if not src_path:
            raise ValueError("%r is missing from the subset of %s and no system font "
                             "is mapped for it" % (ch, f["basefont"]))
        src = TTFont(src_path)
        cmap = src.getBestCmap()
        if ord(ch) not in cmap:
            raise ValueError("%r not in %s" % (ch, src_path))
        sname = cmap[ord(ch)]
        sg = src["glyf"][sname]
        sg.expand(src["glyf"])
        f["ttf"]["glyf"][name] = copy.deepcopy(sg)
        f["ttf"]["hmtx"][name] = src["hmtx"][sname]
        f["dirty"] = True
        self._patched.add((key, ch))
        # the code must also decode back to the right character on copy-paste
        self._add_tounicode(key, self.gid(key, ch), ord(ch))

    def _add_tounicode(self, key, code, uni):
        f = self.fonts[key]["obj"]
        cmap = f["/ToUnicode"].get_data().decode("latin-1")
        if re.search(r"<%04X>\s*<" % code, cmap):
            return
        m = re.search(r"(\d+)\s+beginbfchar", cmap)
        n = int(m.group(1)) if m else 0
        cmap = (cmap.replace("%d beginbfchar" % n, "%d beginbfchar" % (n + 1), 1)
                if m else cmap.replace("endcodespacerange",
                                       "endcodespacerange\n1 beginbfchar\nendbfchar", 1))
        cmap = cmap.replace("endbfchar", "<%04X> <%04X>\nendbfchar" % (code, uni), 1)
        st = DecodedStreamObject(); st.set_data(cmap.encode("latin-1"))
        f[NameObject("/ToUnicode")] = self.writer._add_object(st)

    # ---------------------------------------------------------------- output
    def save(self, out_path, compress=True):
        cs = DecodedStreamObject(); cs.set_data(self.content.encode("latin-1"))
        self.page[NameObject("/Contents")] = self.writer._add_object(cs)

        for key, f in self.fonts.items():
            if not f["dirty"]:
                continue
            buf = io.BytesIO(); f["ttf"].save(buf); data = buf.getvalue()
            st = DecodedStreamObject(); st.set_data(data)
            st[NameObject("/Length1")] = NumberObject(len(data))
            f["fd"][NameObject("/FontFile2")] = self.writer._add_object(st)

        self.writer.write(out_path)
        if compress:
            w = pypdf.PdfWriter(clone_from=out_path)
            for p in w.pages:
                p.compress_content_streams()
            w.compress_identical_objects()
            w.write(out_path)
        if self._patched:
            print("grafted missing glyphs:",
                  ", ".join("%r into %s" % (c, k) for k, c in sorted(self._patched)))
        print("wrote", out_path)
        return out_path


def verify(original, edited, expect_text=(), forbid_text=()):
    """Prove the edit did what was intended and nothing else moved.

    Renders both files and reports which pixels changed, so an unintended shift
    somewhere else on the page cannot pass silently.
    """
    import subprocess, tempfile, os
    a = pypdf.PdfReader(edited).pages[0].extract_text()
    for t in expect_text:
        assert t in a, "expected text missing from result: %r" % t
    for t in forbid_text:
        assert t not in a, "text that should have been replaced is still there: %r" % t
    try:
        import numpy as np
        from PIL import Image
    except ImportError:
        print("text checks passed (install pillow+numpy for the pixel check)")
        return
    with tempfile.TemporaryDirectory() as d:
        for tag, f in (("a", original), ("b", edited)):
            subprocess.run(["pdftoppm", "-r", "150", "-png", "-f", "1", "-l", "1",
                            f, os.path.join(d, tag)], check=True)
        A = np.asarray(Image.open(os.path.join(d, "a-1.png")).convert("L")).astype(int)
        B = np.asarray(Image.open(os.path.join(d, "b-1.png")).convert("L")).astype(int)
        if A.shape != B.shape:
            print("page size changed!"); return
        ys, xs = np.where(np.abs(A - B) > 60)
        if len(ys) == 0:
            print("no visible change at all - did the edit apply?")
        else:
            bands, cur = [], None
            for y in sorted(set(ys // 10 * 10)):
                if cur and y - cur[1] <= 20:
                    cur[1] = y
                else:
                    cur = [y, y]; bands.append(cur)
            print("text checks passed; pixels changed only in %d band(s): %s"
                  % (len(bands), ", ".join("y=%d-%d" % (b[0], b[1] + 10) for b in bands)))


if __name__ == "__main__":
    import sys
    if len(sys.argv) >= 2:
        PdfTextEditor(sys.argv[1]).report()
    else:
        print(__doc__)
