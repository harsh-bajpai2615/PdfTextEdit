# -*- coding: utf-8 -*-
"""Regression test / demo: edit the sample cover page and prove nothing else moved.

    python3 demo.py

Rebuilds `samples/cover-EDITED.pdf` from the untouched `samples/cover-ORIGINAL.pdf`.
The three replacements below are chosen to exercise all three hard cases in the README:

  * "Rohan" -> "Priya"       different width, so the words after it on the line must shift
  * "Deshmukh" -> "Nair"     the word that has to be shifted
  * "261073" -> "261090"     the digit '9' appears nowhere on the page, so its outline is
                             missing from the embedded subset and has to be grafted in
"""
from pdftextedit import PdfTextEditor, verify

SRC = "samples/cover-ORIGINAL.pdf"
OUT = "samples/cover-EDITED.pdf"

ed = PdfTextEditor(SRC)
ed.replace_word("Rohan", "Priya")
ed.replace_word("Deshmukh", "Nair")
ed.replace_word("261073", "261090")
ed.save(OUT)

verify(SRC, OUT,
       expect_text=["Priya", "Nair", "261090"],
       forbid_text=["Rohan", "Deshmukh", "261073"])
