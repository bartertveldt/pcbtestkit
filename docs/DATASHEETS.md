# Datasheets, and PDF datasheets in your own style

Every run writes a datasheet for everything it makes that someone prints, orders or plugs in: every printed part
(jigs, nests, press plates, the drop-in placer's parts, the clearing strip, the paste stencil), every printer bed
and every KiCad board (the fixture board in depth, the station boards of an environment build). You find them in
`production_test/datasheets/`:

| File | What |
|---|---|
| `index.html` | the list, with a link to every datasheet and its PDF |
| `<file>.html` | one datasheet as a page |
| `<file>.json` | the same content as JSON (MCP `get_datasheet` reads it) |
| `<file>.pdf` | the same datasheet as a PDF, in your style |
| `<board>-datasheets.pdf` | **the book**: every datasheet in one PDF, with a cover, contents that link to every datasheet and a bookmark per datasheet |

`MANIFEST.json` (next to the guide) lists every file of the folder with its kind, size, SHA-256 and datasheet.

## Your own look

The PDFs follow a **style file**: a small JSON file with your page size and margins, fonts, colours, logo, company
name, header and footer, a letterhead (your own PDF, or an image) under every page, a watermark, and how titles,
headings and tables look. What you leave out keeps its default, so a style can be three lines:

```json
{"company": "ACME Test Engineering", "logo": {"file": "acme-logo.png"}, "colors": {"accent": "#2f6fb2"}}
```

### In four steps

1. Write a starter style with every key, its default and what it does (`_help`):

   ```bash
   python3 -m pcbtestkit datasheet-style init datasheet-style.json
   ```

2. Edit it. File names in it (logo, letterhead, fonts) are relative to the style file.
3. Check it:

   ```bash
   python3 -m pcbtestkit datasheet-style check datasheet-style.json
   ```

4. Try it on a board you already ran, in a second, without running the board again:

   ```bash
   python3 -m pcbtestkit datasheet-style render path/to/board/production_test --style datasheet-style.json
   ```

### Where the style comes from

The first one found:

1. `datasheets.style` in the board's `pcbtestkit.json` (relative to the project), set by `run --datasheet-style FILE`
   for one run, by the KiCad dialog's **Outputs** tab (*Datasheets as PDF, in the style*), or by MCP
   `set_datasheet_options`;
2. `datasheet-style.json` next to the board;
3. the style you use for every project: `python3 -m pcbtestkit datasheet-style use FILE` (`--forget` to stop);
4. the default look (the same colours as the guide).

Station boards of an environment build use a `datasheet-style.json` in their folder or up to three folders above it
(put one in the environment's folder), else the one for every project.

`datasheets.pdf: false` (or `run --no-datasheet-pdf`, or the dialog's box) leaves the PDFs out; the pages and JSON
are still written.

### Every key

| Key | What it does | Default |
|---|---|---|
| `page.size` | `A4`, `A3`, `A5`, `Letter`, `Legal`, `Tabloid`, or `[width_mm, height_mm]` | `A4` |
| `page.orientation` | `portrait` or `landscape` | `portrait` |
| `page.margins_mm` | `[top, right, bottom, left]`, `[vertical, horizontal]` or one number; the header and footer sit inside them | `[16, 16, 14, 16]` |
| `fonts.body` | `helvetica`, `times`, `courier` (built into every PDF reader), or a TrueType `.ttf` file (embedded with only the characters used) | `helvetica` |
| `fonts.bold` | titles, headings, table heads: `""` = the body font's bold (a `.ttf` body is drawn bold), or a font as above | `""` |
| `fonts.mono` | file names and commands | `courier` |
| `sizes.body` / `small` / `table` / `heading` / `title` | font sizes in points | 9 / 7.5 / 8 / 11.5 / 19 |
| `line_height` | line spacing, times the font size | 1.32 |
| `colors.*` | `text`, `muted`, `accent` (label, heading bar, the line under the title), `rule` (table lines), `heading`, `key` (left column of key/value tables), `title`, `table_head_bg`, `table_head_text`, `stripe`, `band` and `band_text` (the title band, band headings), `link`; `"#rrggbb"`, `"#rgb"` or `""` for none (no stripes, ...) | the guide's |
| `company` | your company: `{company}` in the header, footer and on the cover | `""` |
| `logo.file` | PNG (transparency kept) or JPEG; in the header of every page and on the cover | `""` |
| `logo.height_mm`, `logo.position` | its height; `left` or `right` of the header | 9, `right` |
| `header.left` / `center` / `right` | texts with placeholders (below) | `{company}`, `""`, `{board} - datasheets` |
| `header.rule` | a line under the header | `true` |
| `footer.*` | as the header | `{title}`, `""`, `Page {page} of {pages}` |
| `letterhead.file` | your letterhead under every page: a **PDF** (a page of it, with its own fonts and pictures) or a PNG / JPEG | `""` |
| `letterhead.first_page` | the PDF's page under a datasheet's first page (1 = the first; 0 = none) | 1 |
| `letterhead.other_pages` | the PDF's page under the other pages (a slimmer follow-on letterhead, say; 0 = none) | 1 |
| `letterhead.fit` | `keep` (its proportions, centred) or `page` (stretched to the page: for a letterhead made for another paper size) | `keep` |
| `watermark.text` | a large rotated see-through text over every page, e.g. `DRAFT`, `CONFIDENTIAL` (placeholders work) | `""` |
| `watermark.color` / `opacity` / `size` / `angle` | its colour, opacity (0-1), size in points, angle in degrees | `#9aa3ae` / 0.18 / 64 / 45 |
| `title_block.style` | `rule` (the title, then a line in the accent colour), `band` (the title on a coloured band) or `plain` | `rule` |
| `title_block.label` | the small line above the title | `Datasheet - {kind}` |
| `title_block.summary`, `.files` | the summary and the file list under the title | `true` |
| `headings.style` | `bar` (an accent bar before it), `rule` (a line under it), `band` (on a band) or `plain` | `bar` |
| `headings.uppercase` | headings in capitals | `false` |
| `tables.stripes` | every other row shaded | `true` |
| `tables.lines` | `rows` (a line under every row), `grid` (every cell boxed) or `none` | `rows` |
| `tables.key_width` | the left column of key/value tables, as a fraction of the width (0.1-0.8) | 0.36 |
| `tables.padding_mm` | room around the text in a cell | 1.1 |
| `image.show`, `image.max_height_mm` | the part's or board's picture under the title, and its largest height | `true`, 80 |
| `sections.hide` | section titles to leave out; wildcards, any case: `["Life and care", "Bill of materials*"]` | `[]` |
| `sections.order` | section titles to put first, in this order | `[]` |
| `sections.page_break_before` | section titles that start on a new page | `[]` |
| `sections.files` | the list of the item's files at the end | `true` |
| `notice` | a closing line on every datasheet: a disclaimer, your address, ... | `""` |
| `book.enabled` | write the book | `true` |
| `book.cover`, `book.cover_image`, `book.contents` | its cover, the board's 3D picture on it, the contents | `true` |
| `book.title`, `book.subtitle`, `book.text` | the cover's texts | `{board}`, `Datasheets`, a sentence |

**Placeholders** in the header, footer, title label, watermark, notice and book texts: `{company}`, `{board}`,
`{revision}` (the board's revision from its title block), `{title}` (the datasheet's), `{kind}` (KiCad project,
printed part, paste stencil, printer bed), `{file}`, `{generator}` (PCB TestKit and its version), `{version}`,
`{page}`, `{pages}` (of the datasheet's PDF; of the whole book in the book).

### A letterhead

Export your letterhead as a PDF (one page, or two: a first page and a follow-on page), then set the margins to the
part of the page it leaves free:

```json
{
  "page": {"size": "A4", "margins_mm": [36, 18, 24, 18]},
  "letterhead": {"file": "letterhead.pdf", "first_page": 1, "other_pages": 2},
  "header": {"left": "", "right": "{title} - rev {revision}"},
  "footer": {"left": "{company} - confidential", "center": "{file}", "right": "{page}/{pages}"},
  "company": "ACME Test Engineering"
}
```

The page is copied into every PDF as it is (its fonts, pictures and vector art), so it prints as sharp as the
original.

### Your fonts

```json
{"fonts": {"body": "fonts/SourceSans3-Regular.ttf", "bold": "fonts/SourceSans3-Bold.ttf"}}
```

TrueType fonts (`.ttf`, or the first font of a `.ttc`) are embedded with only the characters the datasheet uses,
with their Unicode map, so the text can be searched and copied. A font whose licence forbids embedding (its
`fsType`) is refused with a note. Fonts with PostScript outlines (most `.otf` files) are not supported: use the
family's `.ttf`. The standard fonts (`helvetica`, `times`, `courier`) need no file but only know the Windows-1252
characters: anything else is written the way a datasheet would spell it (`>=` for ≥, `Ohm` for Ω) or as `?`.

### When something is wrong

A style never stops a run. An unknown key, a colour that is not a colour, a size out of range, a file that is not
there, a letterhead that cannot be read (an encrypted PDF, say) or a font that cannot be used is reported (in the
run's warnings, by `check`, by `render`) and its default used instead.

## For agents

- MCP `set_datasheet_options` (`pdf`, `style`) sets them in `pcbtestkit.json`; `get_datasheet` reads a datasheet's
  JSON (with a JSON pointer).
- The PDFs and the book are listed in `MANIFEST.json` (kind `pdf`) and, for a run, in its paths
  (`datasheets_pdf` is the book).
