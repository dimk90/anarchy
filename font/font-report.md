# Font Report

`font-report.py` builds a self-contained HTML report of the symbols in one or
more fonts. Open the report in any browser.

The report contains:
- **Playground:** a text box rendered with the selected face, with sample
  texts and a list of the typed characters. Characters that the face lacks
  are marked red.
- **Summary:** input files, a table of faces with the advance width in em,
  vertical metrics, font info (version, designer, license), OpenType feature
  tags, and a table of contents with block ranges and codepoint counts.
- **Features:** each optional GSUB feature rendered off and on, grouped and
  explained. The sample keeps only the parts that the feature changes, found
  by shaping with HarfBuzz. Apply turns a feature on for the whole report.
- **Ligatures:** common coding ligatures rendered with the applied features.
- **Unicode Blocks:** every codepoint grouped by
  [Unicode block](https://www.unicode.org/Public/UCD/latest/ucd/Blocks.txt).
- **Nerd Font Icons:** Private Use Area codepoints grouped by
  [Nerd Font glyph set](https://github.com/ryanoasis/nerd-fonts/wiki/Glyph-Sets-and-Code-Points).


## Requirements

Only [uv](https://docs.astral.sh/uv/) is needed:
```shell
sudo pacman -S uv
```

## Usage

```shell
uv run font/font-report.py INPUT... [OUTPUT.html]
```

- `INPUT` is a `.ttc`, `.ttf`, `.otf`, `.woff` or `.woff2` file. Faces from all
  inputs go into one report.
- `OUTPUT.html` defaults to the first input's path with the `.html` extension.

The script is executable, so `./font/font-report.py` works too. It runs
without a clone, straight from the published site:
```shell
uv run https://dimk90.github.io/anarchy/font/font-report.py IosevkaTerm.ttc
```

Examples:

```shell
# All four faces of the collection -> font/Iosevka/IosevkaTerm.html
uv run font/font-report.py font/Iosevka/IosevkaTerm.ttc
```

```shell
# Separate files of one family, explicit output
uv run font/font-report.py font/Iosevka/IosevkaCode-*.woff2 /tmp/IosevkaCode.html
```

> [!NOTE]
> Faces are embedded as WOFF2. Compressing big fonts is slow (about 15 s per
> Iosevka face, run in parallel). WOFF and WOFF2 inputs are embedded as is.
> A report of the four IosevkaTerm faces is about 9 MB.


## Cache

The first run downloads Unicode `Blocks.txt` and Nerd Fonts `glyphnames.json`
into `~/.cache/font-report/`. Delete that directory to fetch newer versions.
