#!/usr/bin/env -S uv run --script
# /// script
# requires-python = ">=3.12"
# dependencies = ["fonttools[woff]", "uharfbuzz"]
# ///
"""Build a self-contained HTML report of the symbols in one or more fonts.

Usage: font-report.py INPUT... [OUTPUT.html]

INPUT is a .ttc, .ttf, .otf, .woff or .woff2 file. Faces from all inputs go
into one report, with controls to switch between them. OUTPUT defaults to the
first input's path with the .html extension.

The report lists every codepoint grouped by Unicode block, with Nerd Font icons
grouped by icon set, and compares each optional OpenType feature off and on.
A playground renders custom text, and a search box filters the glyphs.
"""
import argparse
import base64
import html
import io
import json
import os
import re
import sys
import unicodedata
import urllib.request
from bisect import bisect_right
from concurrent.futures import ProcessPoolExecutor
from dataclasses import dataclass, field
from pathlib import Path

import uharfbuzz as hb
from fontTools.ttLib import TTCollection, TTFont

BLOCKS_URL = 'https://www.unicode.org/Public/UCD/latest/ucd/Blocks.txt'
NERD_NAMES_URL = 'https://raw.githubusercontent.com/ryanoasis/nerd-fonts/master/glyphnames.json'
CACHE_DIR = Path(os.environ.get('XDG_CACHE_HOME', Path.home() / '.cache')) / 'font-report'

# Nerd Font icon name prefixes from glyphnames.json, mapped to the set names
# used in the Nerd Fonts wiki (Glyph Sets and Code Points)
NERD_SETS: dict[str, str] = {
    'cod': 'Codicons',
    'custom': 'Seti-UI + Custom',
    'dev': 'Devicons',
    'extra': 'Progress',
    'fa': 'Font Awesome',
    'fae': 'Font Awesome Extension',
    'iec': 'IEC Power Symbols',
    'indent': 'Seti-UI + Custom',
    'indentation': 'Seti-UI + Custom',
    'linux': 'Font Logos',
    'md': 'Material Design Icons',
    'oct': 'Octicons',
    'pl': 'Powerline Symbols',
    'ple': 'Powerline Extra Symbols',
    'pom': 'Pomicons',
    'seti': 'Seti-UI + Custom',
    'weather': 'Weather Icons',
}

PRIVATE_USE_RANGES = ((0xE000, 0xF8FF), (0xF0000, 0xFFFFD), (0x100000, 0x10FFFD))

# Shaping features that browsers always apply, so an on/off switch means nothing
HIDDEN_FEATURES = {'ccmp', 'locl', 'rlig', 'rclt', 'rvrn', 'init', 'medi', 'fina', 'isol'}
DEFAULT_ON_FEATURES = {'calt', 'clig', 'liga'}
LIGATURE_FEATURES = {'calt', 'clig', 'dlig', 'liga'}
NUMERAL_FEATURES = {
    'dnom', 'frac', 'lnum', 'numr', 'onum', 'ordn', 'pnum', 'sinf', 'subs', 'sups', 'tnum', 'zero', 'THND',
}
WIDTH_FEATURES = {'fwid', 'hwid', 'pwid', 'twid', 'NWID', 'WWID'}

FEATURE_GROUPS = (
    'Ligatures', 'Ligation Sets', 'Numerals', 'Width', 'Stylistic Sets', 'Character Variants', 'Other',
)

# Iosevka's language-specific ligation sets, from its params/ligation-set.toml.
# Each one replaces the default ligation set in calt.
LIGATION_SETS: dict[str, str] = {
    'CLIK': 'C-Like', 'COQX': 'Coq', 'DFNY': 'Dafny', 'ELMX': 'Elm', 'ERLA': 'Erlang',
    'FSHP': 'F#', 'FSTA': 'F*', 'HSKL': 'Haskell', 'IDRS': 'Idris', 'JLIA': 'Julia',
    'JSPT': 'JavaScript', 'MLXX': 'ML', 'MTLB': 'Matlab', 'PHPX': 'PHP', 'PURS': 'PureScript',
    'RAKU': 'Raku', 'SWFT': 'Swift', 'VRLG': 'Verilog', 'WFLM': 'Wolfram Language',
}
LIGATION_SET_BASE = 'calt'

# Other Iosevka custom feature tags, from its packages/font-otl sources
CUSTOM_FEATURE_NAMES: dict[str, str] = {
    'APLF': 'APL Forms',
    'MOSC': 'Mosaic Forms',
    'NWID': 'Narrow Width',
    'THND': 'Thousands Grouping',
    'WWID': 'Wide Width',
}

FEATURE_DESCRIPTIONS: dict[str, str] = {
    'calt': 'Default ligatures and shapes that depend on nearby characters. On by default.',
    'case': 'Punctuation moved up to fit capital letters.',
    'clig': 'Ligatures that depend on nearby characters. On by default.',
    'dlig': 'Extra ligatures that are off by default.',
    'dnom': 'Digits shaped as fraction denominators.',
    'frac': 'Digits around a slash shaped as a fraction.',
    'liga': 'Standard ligatures. On by default.',
    'lnum': 'Digits at the height of capital letters.',
    'numr': 'Digits shaped as fraction numerators.',
    'onum': 'Digits that rise and fall like lowercase letters.',
    'ordn': 'Ordinal forms, like in 1st.',
    'pnum': 'Digits with their own widths.',
    'salt': 'Alternative shapes of some characters.',
    'sinf': 'Small digits below the baseline, for chemical formulas.',
    'smcp': 'Lowercase letters as small capitals.',
    'subs': 'Subscript forms.',
    'sups': 'Superscript forms.',
    'tnum': 'Digits with one shared width, for tables.',
    'zero': 'Zero with a slash or dot, so it differs from the letter O.',
    'APLF': 'Alternative shapes of APL symbols.',
    'MOSC': 'Mosaic forms of geometric shapes.',
    'NWID': 'Narrow forms of symbols that are wide by default.',
    'THND': 'Marks the groups of thousands in long numbers.',
    'WWID': 'Wide forms of symbols that are narrow by default.',
}

FEATURE_NAMES: dict[str, str] = {
    'aalt': 'Access All Alternates',
    'c2sc': 'Small Capitals From Capitals',
    'calt': 'Contextual Alternates',
    'case': 'Case-Sensitive Forms',
    'clig': 'Contextual Ligatures',
    'dlig': 'Discretionary Ligatures',
    'dnom': 'Denominators',
    'frac': 'Fractions',
    'hist': 'Historical Forms',
    'liga': 'Standard Ligatures',
    'lnum': 'Lining Figures',
    'numr': 'Numerators',
    'onum': 'Oldstyle Figures',
    'ordn': 'Ordinals',
    'pnum': 'Proportional Figures',
    'salt': 'Stylistic Alternates',
    'sinf': 'Scientific Inferiors',
    'smcp': 'Small Capitals',
    'subs': 'Subscript',
    'sups': 'Superscript',
    'swsh': 'Swash',
    'tnum': 'Tabular Figures',
    'zero': 'Slashed Zero',
}

# Samples for features that substitute only in context, so their affected
# characters can't be read from a plain substitution table
FEATURE_SAMPLES: dict[str, str] = {
    'frac': '1/2 3/4 7/8 10/16',
    'THND': '1234567890 0.1234567',
}
NUMERAL_SAMPLE = '0123456789'
MAX_SAMPLE_TOKENS = 64
NO_EFFECT_SAMPLE_TOKENS = 12

LIGATURE_SAMPLES = [
    '->', '=>', '<-', '<=', '>=', '==', '!=', '===', '!==', '<=>', ':=', '::',
    '...', '|>', '<|', '<>', '</', '/>', '</>', '<!--', '-->', '>>=', '<<=',
    '&&', '||', '++', '--', '**', '//', '/*', '*/', '##', '#{', '~>', '<~',
    '=<<', '>>-', '<*>', '<$>', '|=', '^=', '0x1F', 'www',
    '<<', '>>', '<<<', '>>>', '/=', '=/=', '<:', ':>', '-<', '>-', '<->', '<==>',
    '<~>', '~~', '\\/', '/\\', '|||', '..<', '::=', '?.', '??', '#[', '#(', '#!',
]

WEIGHT_NAMES: dict[int, str] = {
    100: 'Thin', 200: 'ExtraLight', 300: 'Light', 400: 'Regular', 500: 'Medium',
    600: 'SemiBold', 700: 'Bold', 800: 'ExtraBold', 900: 'Black',
}

WIDTH_NAMES: dict[int, str] = {
    1: 'UltraCondensed', 2: 'ExtraCondensed', 3: 'Condensed', 4: 'SemiCondensed',
    5: 'Normal', 6: 'SemiExpanded', 7: 'Expanded', 8: 'ExtraExpanded', 9: 'UltraExpanded',
}

# CSS font-stretch percentages for OS/2 usWidthClass values
WIDTH_PERCENTS: dict[int, int] = {1: 50, 2: 62, 3: 75, 4: 87, 5: 100, 6: 112, 7: 125, 8: 150, 9: 200}

STYLE_ORDER = ('normal', 'italic', 'oblique')
STYLE_NAMES = {'normal': 'Upright', 'italic': 'Italic', 'oblique': 'Oblique'}

NAME_FIELDS: dict[int, str] = {
    0: 'Copyright',
    5: 'Version',
    8: 'Manufacturer',
    9: 'Designer',
    11: 'Vendor URL',
    12: 'Designer URL',
    13: 'License',
    14: 'License URL',
}

DOTTED_CIRCLE = '\u25cc'


@dataclass
class Metrics:
    """
    Vertical metrics and the advance width of digit zero, in font units.

    Descender is positive, measured down from the baseline.
    """
    units_per_em: int
    ascender: int
    descender: int
    line_gap: int
    cap_height: int
    x_height: int
    advance: int


@dataclass
class Face:
    """
    One font face read from an input file.
    """
    path: Path
    index: int | None
    font: TTFont
    family: str
    subfamily: str
    weight: int
    width: int
    style: str
    cmap: dict[int, str]
    metrics: Metrics


@dataclass
class Feature:
    """
    An optional GSUB feature with the sample text that shows its effect.

    The sample holds only the parts that the feature changes, unless
    has_effect is false. Replaces names a feature that must be off while this
    one is on, like calt for a ligation set.
    """
    tag: str
    name: str
    description: str
    group: str
    sample: str
    has_effect: bool
    default_on: bool
    replaces: str
    codepoints: list[int]


@dataclass
class Section:
    """
    A titled group of codepoints: a Unicode block or a Nerd Font icon set.

    Start and end hold the block range, or the first and last icon of a set.
    """
    id: str
    title: str
    group: str
    codepoints: list[int] = field(default_factory=list)
    start: int | None = None
    end: int | None = None


@dataclass
class Blocks:
    """
    Unicode blocks sorted by start codepoint, for bisect lookups.
    """
    starts: list[int]
    ends: list[int]
    names: list[str]


def parse_args() -> tuple[list[Path], Path]:
    """
    Parse the command line into input font paths and the output HTML path.

    :returns: Input paths and the output path. The output is the last argument
        when it ends with .html, otherwise the first input with .html extension.
    """
    parser = argparse.ArgumentParser(
        description='Build an HTML report of the symbols in fonts.',
    )
    parser.add_argument(
        'paths', nargs='+', type=Path, metavar='INPUT... [OUTPUT.html]',
        help='font files (.ttc, .ttf, .otf, .woff, .woff2), optionally followed by the report path',
    )
    paths = parser.parse_args().paths

    output = None
    if paths[-1].suffix.lower() == '.html':
        output = paths.pop()
    if not paths:
        parser.error('no input font given')

    for path in paths:
        if not path.is_file():
            parser.error(f'not a file: {path}')

    return paths, output or paths[0].with_suffix('.html')


def log(message: str) -> None:
    """
    Print a progress message to stderr.
    """
    print(message, file=sys.stderr, flush=True)


def fetch_cached(url: str) -> str:
    """
    Download a text file once and reuse the cached copy afterwards.

    :param url: File URL, its last path part names the cache file.
    :returns: File content.
    """
    cache_file = CACHE_DIR / url.rsplit('/', 1)[-1]
    if not cache_file.exists():
        log(f'Downloading {url}')
        with urllib.request.urlopen(url, timeout=60) as response:
            data = response.read()
        CACHE_DIR.mkdir(parents=True, exist_ok=True)
        cache_file.write_bytes(data)

    return cache_file.read_text(encoding='utf-8')


def load_blocks() -> Blocks:
    """
    Load Unicode block ranges from Blocks.txt.
    """
    blocks = Blocks([], [], [])
    for line in fetch_cached(BLOCKS_URL).splitlines():
        match = re.match(r'([0-9A-F]+)\.\.([0-9A-F]+);\s*(.+)', line)
        if match:
            blocks.starts.append(int(match[1], 16))
            blocks.ends.append(int(match[2], 16))
            blocks.names.append(match[3].strip())

    return blocks


def load_nerd_names() -> dict[int, list[str]]:
    """
    Load Nerd Font icon names from glyphnames.json.

    :returns: Icon names (like `pl-branch`) by codepoint, in file order.
    """
    names: dict[int, list[str]] = {}
    for name, info in json.loads(fetch_cached(NERD_NAMES_URL)).items():
        if name != 'METADATA':
            names.setdefault(int(info['code'], 16), []).append(name)

    return names


def is_private_use(codepoint: int) -> bool:
    """
    Check whether a codepoint is in a Unicode Private Use Area.
    """
    return any(start <= codepoint <= end for start, end in PRIVATE_USE_RANGES)


def read_face(path: Path, index: int | None, font: TTFont) -> Face:
    """
    Read the naming, style and codepoints of a face.

    :param index: Face index in a collection, None for a single-font file.
    """
    names = font['name']
    family = names.getDebugName(16) or names.getDebugName(1) or path.stem
    subfamily = names.getDebugName(17) or names.getDebugName(2) or ''

    os2 = font['OS/2'] if 'OS/2' in font else None
    weight = os2.usWeightClass if os2 else 400
    width = os2.usWidthClass if os2 and os2.usWidthClass in WIDTH_NAMES else 5

    fs_selection = os2.fsSelection if os2 else 0
    if fs_selection & (1 << 9):
        style = 'oblique'
    elif fs_selection & 1 or font['head'].macStyle & 2:
        style = 'italic'
    else:
        style = 'normal'

    cmap = font.getBestCmap() or {}
    return Face(path, index, font, family, subfamily, weight, width, style, cmap, read_metrics(font, cmap))


def read_metrics(font: TTFont, cmap: dict[int, str]) -> Metrics:
    """
    Read the vertical metrics of a face, preferring OS/2 typo values over hhea.
    """
    os2 = font['OS/2'] if 'OS/2' in font else None
    hhea = font['hhea']
    if os2:
        ascender, descender, line_gap = os2.sTypoAscender, -os2.sTypoDescender, os2.sTypoLineGap
    else:
        ascender, descender, line_gap = hhea.ascent, -hhea.descent, hhea.lineGap

    glyph = cmap.get(ord('0')) or cmap.get(ord(' '))
    return Metrics(
        units_per_em=font['head'].unitsPerEm,
        ascender=ascender,
        descender=descender,
        line_gap=line_gap,
        cap_height=getattr(os2, 'sCapHeight', 0),
        x_height=getattr(os2, 'sxHeight', 0),
        advance=font['hmtx'][glyph][0] if glyph else 0,
    )


def load_faces(paths: list[Path]) -> list[Face]:
    """
    Open all input files and read their faces, skipping duplicate faces.

    :returns: Faces sorted so the most regular one (upright, normal width,
        weight closest to 400) comes first and is shown initially.
    """
    faces: list[Face] = []
    seen: set[tuple[str, int, int, str]] = set()
    for path in paths:
        if path.read_bytes()[:4] == b'ttcf':
            fonts = list(enumerate(TTCollection(path, lazy=True).fonts))
        else:
            fonts = [(None, TTFont(path, lazy=True))]

        for index, font in fonts:
            face = read_face(path, index, font)
            key = (face.family, face.weight, face.width, face.style)
            if key in seen:
                log(f'Skipping duplicate face: {face.family} {face.subfamily} in {path}')
                continue
            seen.add(key)
            faces.append(face)

    faces.sort(key=lambda face: (
        face.family, STYLE_ORDER.index(face.style), abs(face.width - 5), abs(face.weight - 400), face.weight,
    ))
    return faces


def encode_face(path: Path, index: int | None) -> tuple[str, str]:
    """
    Encode a face as base64 for a CSS data URL, compressing it to WOFF2.

    Files that are already WOFF or WOFF2 keep their bytes.

    :returns: Base64 data and its CSS format name.
    """
    font = TTFont(path, fontNumber=index if index is not None else -1)
    if index is None and font.flavor in ('woff', 'woff2'):
        return base64.b64encode(path.read_bytes()).decode(), font.flavor

    font.flavor = 'woff2'
    buffer = io.BytesIO()
    font.save(buffer)

    return base64.b64encode(buffer.getvalue()).decode(), 'woff2'


def encode_faces(faces: list[Face]) -> list[tuple[str, str]]:
    """
    Encode all faces in parallel, as WOFF2 compression is slow for big fonts.
    """
    log(f'Embedding {len(faces)} face(s)')
    with ProcessPoolExecutor() as executor:
        return list(executor.map(encode_face, [face.path for face in faces], [face.index for face in faces]))


def substitution_inputs(gsub: object, lookup_indices: list[int]) -> set[str]:
    """
    Collect the glyphs that single or alternate substitutions replace.

    Contextual and ligature lookups are skipped, as their effect depends on
    surrounding glyphs.

    :param gsub: GSUB table of a face.
    """
    glyphs: set[str] = set()
    for lookup_index in lookup_indices:
        for subtable in gsub.LookupList.Lookup[lookup_index].SubTable:
            subtable = getattr(subtable, 'ExtSubTable', subtable)
            if type(subtable).__name__ == 'SingleSubst':
                glyphs.update(subtable.mapping)
            elif type(subtable).__name__ == 'AlternateSubst':
                glyphs.update(subtable.alternates)

    return glyphs


def name_feature(tag: str, face: Face, params: object) -> str:
    """
    Get a readable feature name: from the font for ssXX and cvXX, else from
    the OpenType registry or the known Iosevka tags.

    :param params: The feature's FeatureParams, which can hold a name ID.
    """
    name_id = getattr(params, 'UINameID', None) or getattr(params, 'FeatUILabelNameID', None)
    if name_id:
        return face.font['name'].getDebugName(name_id) or tag

    if tag in LIGATION_SETS:
        return f'{LIGATION_SETS[tag]} Ligations'
    if re.fullmatch(r'ss\d\d', tag):
        return f'Stylistic Set {int(tag[2:])}'
    if re.fullmatch(r'cv\d\d', tag):
        return f'Character Variant {int(tag[2:])}'

    return FEATURE_NAMES.get(tag) or CUSTOM_FEATURE_NAMES.get(tag, '')


def describe_feature(tag: str) -> str:
    """
    Get a one-line explanation of what a feature does, empty when unknown.
    """
    if tag in LIGATION_SETS:
        return f'Ligatures for {LIGATION_SETS[tag]}. Replaces the default {LIGATION_SET_BASE} set.'
    if re.fullmatch(r'ss\d\d', tag):
        return 'A set of alternative shapes picked by the font designer.'
    if re.fullmatch(r'cv\d\d', tag):
        return 'Alternative shapes of one character.'

    return FEATURE_DESCRIPTIONS.get(tag, '')


def group_feature(tag: str) -> str:
    """
    Get the title of the feature group a tag belongs to, one of FEATURE_GROUPS.
    """
    if tag in LIGATURE_FEATURES:
        return 'Ligatures'
    if tag in LIGATION_SETS:
        return 'Ligation Sets'
    if tag in NUMERAL_FEATURES:
        return 'Numerals'
    if tag in WIDTH_FEATURES:
        return 'Width'
    if re.fullmatch(r'ss\d\d', tag):
        return 'Stylistic Sets'
    if re.fullmatch(r'cv\d\d', tag):
        return 'Character Variants'

    return 'Other'


def read_font_bytes(path: Path) -> bytes:
    """
    Read a font file as raw SFNT data for HarfBuzz, decompressing WOFF and WOFF2.
    """
    if path.suffix.lower() not in ('.woff', '.woff2'):
        return path.read_bytes()

    font = TTFont(path)
    font.flavor = None
    buffer = io.BytesIO()
    font.save(buffer)

    return buffer.getvalue()


def shape_glyphs(shaper: hb.Font, text: str, features: dict[str, bool]) -> list[int]:
    """
    Shape text with HarfBuzz and return the resulting glyph IDs.

    :param features: Features to switch on or off, others keep HarfBuzz defaults.
    """
    buffer = hb.Buffer()
    buffer.add_str(text)
    buffer.guess_segment_properties()
    hb.shape(shaper, buffer, features)

    return [info.codepoint for info in buffer.glyph_infos]


def choose_sample_tokens(tag: str, group: str, codepoints: list[int]) -> tuple[list[str], str]:
    """
    Choose the sample parts to test a feature on.

    :param codepoints: Characters that the feature substitutes directly.
    :returns: Sample tokens and the separator to join them with.
    """
    if tag in FEATURE_SAMPLES:
        return [FEATURE_SAMPLES[tag]], ''
    if codepoints:
        return [chr(codepoint) for codepoint in codepoints], ''
    if group == 'Numerals':
        return [NUMERAL_SAMPLE], ''

    return LIGATURE_SAMPLES, ' '


def build_feature(tag: str, name: str, codepoints: list[int], shaper: hb.Font) -> Feature:
    """
    Build a feature with a sample that keeps only the tokens it changes.

    Each token is shaped with the feature off and on. When no token changes,
    the whole sample is kept and the feature is marked as having no effect.

    :param codepoints: Characters that the feature substitutes directly.
    """
    group = group_feature(tag)
    replaces = LIGATION_SET_BASE if tag in LIGATION_SETS else ''
    tokens, separator = choose_sample_tokens(tag, group, codepoints)

    off_features = {tag: False}
    on_features = {tag: True, replaces: False} if replaces else {tag: True}
    changed = [
        token for token in tokens
        if shape_glyphs(shaper, token, off_features) != shape_glyphs(shaper, token, on_features)
    ]
    sample = separator.join(changed[:MAX_SAMPLE_TOKENS] or tokens[:NO_EFFECT_SAMPLE_TOKENS])

    return Feature(
        tag=tag,
        name=name,
        description=describe_feature(tag),
        group=group,
        sample=sample,
        has_effect=bool(changed),
        default_on=tag in DEFAULT_ON_FEATURES,
        replaces=replaces,
        codepoints=codepoints,
    )


def read_feature_lookups(gsub: object) -> tuple[dict[str, list[int]], dict[str, object]]:
    """
    Merge the lookups of each GSUB feature tag across scripts and languages.

    :returns: Lookup indices by tag, and the FeatureParams of each tag.
    """
    lookups: dict[str, list[int]] = {}
    params: dict[str, object] = {}
    for record in gsub.FeatureList.FeatureRecord:
        lookups.setdefault(record.FeatureTag, []).extend(record.Feature.LookupListIndex)
        params.setdefault(record.FeatureTag, record.Feature.FeatureParams)

    return lookups, params


def collect_features(faces: list[Face]) -> list[Feature]:
    """
    Collect optional GSUB features from all faces, with sample text.

    A feature that substitutes single glyphs gets those characters as sample.
    Other features get a ligature sample string.
    """
    features: dict[str, Feature] = {}
    font_bytes: dict[Path, bytes] = {}
    for face in faces:
        if 'GSUB' not in face.font or not face.font['GSUB'].table.FeatureList:
            continue

        gsub = face.font['GSUB'].table
        glyph_codepoints: dict[str, int] = {}
        for codepoint, glyph in sorted(face.cmap.items(), reverse=True):
            glyph_codepoints[glyph] = codepoint

        lookups, params = read_feature_lookups(gsub)
        if face.path not in font_bytes:
            font_bytes[face.path] = read_font_bytes(face.path)
        shaper = hb.Font(hb.Face(font_bytes[face.path], face.index or 0))

        for tag, lookup_indices in lookups.items():
            if tag in features or tag in HIDDEN_FEATURES:
                continue

            glyphs = substitution_inputs(gsub, lookup_indices)
            codepoints = sorted({glyph_codepoints[glyph] for glyph in glyphs if glyph in glyph_codepoints})
            features[tag] = build_feature(tag, name_feature(tag, face, params[tag]), codepoints, shaper)

    return sorted(features.values(), key=lambda feature: (FEATURE_GROUPS.index(feature.group), feature.tag))


def slugify(text: str) -> str:
    """
    Make an HTML id from a title.
    """
    return re.sub(r'[^a-z0-9]+', '-', text.lower()).strip('-')


def group_codepoints(
    codepoints: list[int],
    blocks: Blocks,
    nerd_names: dict[int, list[str]],
) -> list[Section]:
    """
    Group codepoints into Unicode block sections, then Nerd Font set sections.

    Only Private Use Area codepoints go to Nerd Font sets, so standard symbols
    that Nerd Fonts also lists (like box drawing) stay in their Unicode block.

    :param codepoints: Codepoints in ascending order.
    """
    unicode_sections: dict[str, Section] = {}
    nerd_sections: dict[str, Section] = {}
    for codepoint in codepoints:
        if is_private_use(codepoint) and codepoint in nerd_names:
            prefix = nerd_names[codepoint][0].split('-')[0]
            title = NERD_SETS.get(prefix, prefix)
            section = nerd_sections.setdefault(title, Section(f'nerd-{slugify(title)}', title, 'nerd'))
        else:
            position = bisect_right(blocks.starts, codepoint) - 1
            if position >= 0 and codepoint <= blocks.ends[position]:
                title = blocks.names[position]
                start, end = blocks.starts[position], blocks.ends[position]
            else:
                title = 'No Block'
                start = end = None
            section = unicode_sections.setdefault(
                title, Section(f'block-{slugify(title)}', title, 'unicode', start=start, end=end),
            )
        section.codepoints.append(codepoint)

    for section in nerd_sections.values():
        section.start, section.end = section.codepoints[0], section.codepoints[-1]

    nerd_sorted = sorted(nerd_sections.values(), key=lambda section: section.codepoints[0])
    return list(unicode_sections.values()) + nerd_sorted


def format_range(section: Section) -> str:
    """
    Format the codepoint range of a section, empty when it has none.
    """
    if section.start is None:
        return ''

    return f'U+{section.start:04X}–U+{section.end:04X}'


def name_codepoints(codepoints: list[int], nerd_names: dict[int, list[str]]) -> dict[str, str]:
    """
    Name each codepoint: the Unicode name, or Nerd Font icon names for the
    Private Use Area.

    :returns: Names by codepoint as a string, ready for JSON.
    """
    names: dict[str, str] = {}
    for codepoint in codepoints:
        if is_private_use(codepoint) and codepoint in nerd_names:
            name = ', '.join(f'nf-{icon}' for icon in nerd_names[codepoint])
        else:
            name = unicodedata.name(chr(codepoint), '')
        if name:
            names[str(codepoint)] = name

    return names


def collect_axes(faces: list[Face]) -> list[dict[str, object]]:
    """
    Collect variable font axes from all faces, widening ranges on overlap.
    """
    axes: dict[str, dict[str, object]] = {}
    for face in faces:
        if 'fvar' not in face.font:
            continue
        for axis in face.font['fvar'].axes:
            name = face.font['name'].getDebugName(axis.axisNameID) or axis.axisTag
            known = axes.setdefault(axis.axisTag, {
                'tag': axis.axisTag, 'name': name,
                'min': axis.minValue, 'max': axis.maxValue, 'default': axis.defaultValue,
            })
            known['min'] = min(known['min'], axis.minValue)
            known['max'] = max(known['max'], axis.maxValue)

    return list(axes.values())


def describe_dimensions(faces: list[Face]) -> list[dict[str, object]]:
    """
    Describe the face controls: one radio group per family, weight, width and
    style, with options sorted in natural order.
    """
    families = sorted({face.family for face in faces})
    weights = sorted({face.weight for face in faces})
    widths = sorted({face.width for face in faces})
    styles = sorted({face.style for face in faces}, key=STYLE_ORDER.index)

    return [
        {'key': 'family', 'title': 'Family', 'options': [[value, value] for value in families]},
        {'key': 'weight', 'title': 'Weight', 'options': [[str(value), label_weight(value)] for value in weights]},
        {'key': 'width', 'title': 'Width', 'options': [[str(value), WIDTH_NAMES[value]] for value in widths]},
        {'key': 'style', 'title': 'Style', 'options': [[value, STYLE_NAMES[value]] for value in styles]},
    ]


def label_weight(weight: int) -> str:
    """
    Name a weight class, keeping the number for non-standard values.
    """
    return f'{WEIGHT_NAMES[weight]} {weight}' if weight in WEIGHT_NAMES else str(weight)


def format_em(units: int, metrics: Metrics) -> str:
    """
    Format a length in font units as em.
    """
    return f'{units / metrics.units_per_em:.3f} em'


def label_width(face: Face) -> str:
    """
    Describe a face's width: class name and number, the advance of digit zero,
    and the nominal CSS font-stretch of the class.
    """
    name = f'{WIDTH_NAMES[face.width]} ({face.width})'
    advance = f' · {format_em(face.metrics.advance, face.metrics)}' if face.metrics.advance else ''
    return f'{name}{advance} · {WIDTH_PERCENTS[face.width]}%'


def describe_face_metrics(metrics: Metrics) -> dict[str, float]:
    """
    Convert the metrics that the glyph guides draw to em fractions for JSON.
    """
    units = metrics.units_per_em
    return {
        'ascender': metrics.ascender / units,
        'descender': metrics.descender / units,
        'capHeight': metrics.cap_height / units,
        'xHeight': metrics.x_height / units,
    }


def build_data(
    faces: list[Face],
    sections: list[Section],
    features: list[Feature],
    names: dict[str, str],
) -> dict[str, object]:
    """
    Build the JSON data that the report's script renders.
    """
    codepoint_faces: dict[int, list[int]] = {}
    for face_index, face in enumerate(faces):
        for codepoint in face.cmap:
            codepoint_faces.setdefault(codepoint, []).append(face_index)
    partial = {
        str(codepoint): face_indices
        for codepoint, face_indices in codepoint_faces.items()
        if len(face_indices) < len(faces)
    }
    marks = [
        codepoint for codepoint in codepoint_faces
        if unicodedata.category(chr(codepoint)).startswith('M')
    ]

    has_ligatures = any(feature.tag in LIGATURE_FEATURES for feature in features)
    return {
        'faces': [
            {
                'family': face.family, 'weight': str(face.weight), 'width': str(face.width), 'style': face.style,
                'label': face.subfamily or f'{label_weight(face.weight)} {STYLE_NAMES[face.style]}',
                'metrics': describe_face_metrics(face.metrics),
            }
            for face in faces
        ],
        'dimensions': describe_dimensions(faces),
        'axes': collect_axes(faces),
        'features': [vars(feature) for feature in features],
        'ligatures': LIGATURE_SAMPLES if has_ligatures else [],
        'sections': [
            {
                'id': section.id, 'title': section.title, 'range': format_range(section),
                'group': section.group, 'codepoints': section.codepoints,
            }
            for section in sections
        ],
        'names': names,
        'partial': partial,
        'marks': marks,
    }


def render_font_faces(faces: list[Face], encoded: list[tuple[str, str]]) -> str:
    """
    Render @font-face rules that embed each face under its own family name.
    """
    rules = []
    for face_index, (data, css_format) in enumerate(encoded):
        rules.append(
            f'@font-face {{ font-family: "face-{face_index}"; font-display: block; '
            f'src: url(data:font/{css_format};base64,{data}) format("{css_format}"); }}'
        )

    return '\n'.join(rules)


def render_table(
    header: list[str],
    rows: list[list[str]],
    row_attributes: list[str] | None = None,
    table_class: str = '',
) -> str:
    """
    Render an HTML table from already escaped cell content.

    :param row_attributes: Extra attributes for each body row.
    :param table_class: CSS class of the table, none when empty.
    """
    head = ''.join(f'<th>{cell}</th>' for cell in header)
    body = ''.join(
        f'<tr{row_attributes[index] if row_attributes else ""}>'
        + ''.join(f'<td>{cell}</td>' for cell in row) + '</tr>'
        for index, row in enumerate(rows)
    )
    class_attribute = f' class="{table_class}"' if table_class else ''

    return f'<table{class_attribute}><thead><tr>{head}</tr></thead><tbody>{body}</tbody></table>'


def format_size(size: int) -> str:
    """
    Format a byte count in KB or MB.
    """
    return f'{size / 1024 / 1024:.1f} MB' if size >= 1024 * 1024 else f'{size / 1024:.0f} KB'


def render_files(paths: list[Path], faces: list[Face]) -> str:
    """
    Render the table of input files.
    """
    rows = [
        [html.escape(path.name), path.suffix.lstrip('.').upper(), format_size(path.stat().st_size),
         str(sum(face.path == path for face in faces))]
        for path in paths
    ]
    return '<h3>Files</h3>' + render_table(['File', 'Format', 'Size', 'Faces'], rows)


def render_faces(faces: list[Face]) -> str:
    """
    Render the table of faces, whose rows the script highlights on selection.
    """
    escape = html.escape
    rows = [
        [str(face_index), escape(face.path.name) + ('' if face.index is None else f' #{face.index}'),
         escape(face.family), escape(face.subfamily), label_weight(face.weight),
         label_width(face), STYLE_NAMES[face.style],
         str(face.font['maxp'].numGlyphs), str(len(face.cmap))]
        for face_index, face in enumerate(faces)
    ]
    attributes = [f' data-face="{face_index}"' for face_index in range(len(faces))]
    return '<h3>Faces</h3>' + render_table(
        ['#', 'Source', 'Family', 'Subfamily', 'Weight', 'Width', 'Style', 'Glyphs', 'Codepoints'],
        rows, attributes, table_class='faces',
    )


def render_metrics(face: Face) -> str:
    """
    Render the vertical metrics of a face in font units and em.
    """
    metrics = face.metrics
    values = [
        ('Ascender', metrics.ascender),
        ('Descender', metrics.descender),
        ('Line gap', metrics.line_gap),
        ('Cap height', metrics.cap_height),
        ('x-height', metrics.x_height),
        ('Advance of "0"', metrics.advance),
    ]
    rows = [['Units per em', str(metrics.units_per_em), '1.000 em']] + [
        [title, str(units), format_em(units, metrics)] for title, units in values if units
    ]
    return '<h3>Metrics</h3>' + render_table(['Metric', 'Units', 'Size'], rows, table_class='numbers')


def render_info_value(title: str, value: str) -> str:
    """
    Render a font info value: URLs as links, long text folded into details.
    """
    escaped = html.escape(value)
    if title.endswith('URL') and re.match(r'https?://', value):
        return f'<a href="{escaped}">{escaped}</a>'
    if len(value) > 160:
        return f'<details><summary>{html.escape(value[:100])}…</summary>{escaped}</details>'

    return escaped


def render_font_info(face: Face) -> str:
    """
    Render the naming table fields of a face.
    """
    rows = []
    for name_id, title in NAME_FIELDS.items():
        value = face.font['name'].getDebugName(name_id)
        if value:
            rows.append([title, render_info_value(title, value)])

    return '<h3>Font Info</h3>' + render_table(['Field', 'Value'], rows, table_class='info')


def render_opentype_features(faces: list[Face], features: list[Feature]) -> str:
    """
    Render the GSUB and GPOS feature tags, linking optional GSUB features to
    the Features section.
    """
    gsub_tags, gpos_tags = set(), set()
    for face in faces:
        for table, tags in (('GSUB', gsub_tags), ('GPOS', gpos_tags)):
            if table in face.font and face.font[table].table.FeatureList:
                tags.update(record.FeatureTag for record in face.font[table].table.FeatureList.FeatureRecord)

    def render_tags(tags: set[str]) -> str:
        return ' '.join(f'<code>{html.escape(tag)}</code>' for tag in sorted(tags))

    rows = []
    if gsub_tags:
        parts = []
        if features:
            parts.append(f'<a href="#features">{len(features)} optional features</a>')
        always_on = gsub_tags & HIDDEN_FEATURES
        if always_on:
            parts.append(f'always applied: {render_tags(always_on)}')
        rows.append(['GSUB', ', '.join(parts)])
    if gpos_tags:
        rows.append(['GPOS', render_tags(gpos_tags)])
    if not rows:
        return ''

    return '<h3>OpenType Features</h3>' + render_table(['Table', 'Tags'], rows)


def render_contents(faces: list[Face], sections: list[Section], features: list[Feature]) -> str:
    """
    Render the table of contents with aligned block ranges and counts.
    """
    escape = html.escape
    items = ['<li><a href="#playground">Playground</a></li>']
    if features:
        items.append(f'<li><a href="#features">Features</a> <span class="badge">{len(features)}</span></li>')
    if any(feature.tag in LIGATURE_FEATURES for feature in features):
        items.append('<li><a href="#ligatures">Ligatures</a></li>')

    for group, title in (('unicode', 'Unicode Blocks'), ('nerd', 'Nerd Font Icons')):
        group_sections = [section for section in sections if section.group == group]
        if not group_sections:
            continue
        count = sum(len(section.codepoints) for section in group_sections)
        links = ''.join(
            f'<li><a href="#{section.id}"><span class="range">{format_range(section)}</span>'
            f'<span>{escape(section.title)}</span><span class="count">{len(section.codepoints)}</span></a></li>'
            for section in group_sections
        )
        items.append(
            f'<li><a href="#{group}">{title}</a> <span class="badge">{count}</span>'
            f'<ul class="blocks">{links}</ul></li>'
        )

    codepoint_count = len({codepoint for face in faces for codepoint in face.cmap})
    return (
        f'<h3>Contents</h3><p>{codepoint_count} codepoints in total.</p>'
        f'<ul class="contents">{"".join(items)}</ul>'
    )


def render_summary(paths: list[Path], faces: list[Face], sections: list[Section], features: list[Feature]) -> str:
    """
    Render the summary: input files, faces, metrics, font info, features and
    contents.
    """
    parts = [
        render_files(paths, faces),
        render_faces(faces),
        render_metrics(faces[0]),
        render_font_info(faces[0]),
        render_opentype_features(faces, features),
        render_contents(faces, sections, features),
    ]
    return '\n'.join(part for part in parts if part)


def render_html(title: str, font_faces: str, summary: str, data: dict[str, object]) -> str:
    """
    Fill the HTML template with the report parts.
    """
    data_json = json.dumps(data, separators=(',', ':')).replace('</', '<\\/')
    return (
        HTML_TEMPLATE
        .replace('__TITLE__', html.escape(title))
        .replace('__FONT_FACES__', font_faces)
        .replace('__SUMMARY__', summary)
        .replace('__DATA__', data_json)
    )


def main() -> int:
    paths, output = parse_args()

    log('Reading fonts')
    faces = load_faces(paths)
    blocks = load_blocks()
    nerd_names = load_nerd_names()

    codepoints = sorted({codepoint for face in faces for codepoint in face.cmap})
    sections = group_codepoints(codepoints, blocks, nerd_names)
    features = collect_features(faces)
    names = name_codepoints(codepoints, nerd_names)

    encoded = encode_faces(faces)

    title = ', '.join(dict.fromkeys(face.family for face in faces))
    summary = render_summary(paths, faces, sections, features)
    data = build_data(faces, sections, features, names)
    output.write_text(render_html(title, render_font_faces(faces, encoded), summary, data), encoding='utf-8')

    log(f'Report: {output} ({format_size(output.stat().st_size)})')
    return 0


HTML_TEMPLATE = r"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>__TITLE__ Font Report</title>
<style>
__FONT_FACES__

:root {
  --face: "face-0";
  --size: 32px;
  --features: normal;
  --variations: normal;
  --header-height: 56px;
  --ascender: 0.8;
  --descender: 0.2;
  --cap-height: 0.7;
  --x-height: 0.5;
  --mono: ui-monospace, "SF Mono", Menlo, Consolas, monospace;
  --bg: #f6f4ef;
  --fg: #26241f;
  --muted: #7a756c;
  --line: #e3ded4;
  --panel: #fbfaf7;
  --card: #fffefb;
  --accent: #2f6db5;
  --on-accent: #fff;
  --changed: #c77700;
  --missing: #c8453b;
  --shadow: 0 1px 2px rgb(0 0 0 / 6%), 0 6px 18px rgb(0 0 0 / 9%);
  --guide: color-mix(in srgb, var(--accent) 45%, transparent);
  --guide-faint: color-mix(in srgb, var(--accent) 22%, transparent);
  color-scheme: light;
}
@media (prefers-color-scheme: dark) {
  :root:not([data-theme="light"]) {
    --bg: #14161b;
    --fg: #e4e6eb;
    --muted: #8d939e;
    --line: #2c3038;
    --panel: #1b1e25;
    --card: #1c1f26;
    --accent: #79a8ff;
    --on-accent: #10131a;
    --changed: #f0a830;
    --missing: #ff6b5e;
    --shadow: 0 6px 22px rgb(0 0 0 / 50%);
    color-scheme: dark;
  }
}
:root[data-theme="dark"] {
  --bg: #14161b;
  --fg: #e4e6eb;
  --muted: #8d939e;
  --line: #2c3038;
  --panel: #1b1e25;
  --card: #1c1f26;
  --accent: #79a8ff;
  --on-accent: #10131a;
  --changed: #f0a830;
  --missing: #ff6b5e;
  --shadow: 0 6px 22px rgb(0 0 0 / 50%);
  color-scheme: dark;
}

body {
  margin: 0;
  background: var(--bg);
  color: var(--fg);
  font: 15px/1.5 system-ui, sans-serif;
}
a { color: var(--accent); text-decoration-thickness: 1px; text-underline-offset: 2px; }
code, .range { font-family: var(--mono); }
[id] { scroll-margin-top: calc(var(--header-height) + 12px); }
[hidden] { display: none !important; }
h1 { margin: 28px 0 4px; font-size: 32px; letter-spacing: -0.01em; }
h2 { margin: 56px 0 16px; padding-bottom: 6px; border-bottom: 1px solid var(--line); font-size: 24px; }
h3 { display: flex; flex-wrap: wrap; align-items: baseline; gap: 10px; margin: 28px 0 10px; font-size: 16px; }
.range { color: var(--muted); font-size: 12px; font-weight: normal; font-variant-numeric: tabular-nums; }
.badge {
  display: inline-block;
  padding: 0 8px;
  border: 1px solid var(--line);
  border-radius: 999px;
  background: var(--card);
  color: var(--muted);
  font-size: 12px;
  font-weight: 500;
  font-variant-numeric: tabular-nums;
}
.muted { color: var(--muted); }
.hint { color: var(--muted); font-size: 13px; }
button, select, input[type="search"] {
  font: inherit;
  font-size: 13px;
  color: var(--fg);
  background: var(--card);
  border: 1px solid var(--line);
  border-radius: 6px;
}
button { padding: 3px 10px; cursor: pointer; }
button:hover { border-color: var(--accent); }
select { padding: 3px 6px; }

table {
  border-collapse: separate;
  border-spacing: 0;
  border: 1px solid var(--line);
  border-radius: 8px;
  overflow: hidden;
  background: var(--card);
  font-variant-numeric: tabular-nums;
}
th, td { padding: 6px 12px; border-bottom: 1px solid var(--line); text-align: left; vertical-align: top; }
tbody tr:last-child > * { border-bottom: 0; }
thead th {
  background: var(--panel);
  color: var(--muted);
  font-size: 12px;
  font-weight: 600;
  letter-spacing: 0.04em;
  text-transform: uppercase;
}
tbody tr:nth-child(even) > td { background: color-mix(in srgb, var(--fg) 2.5%, transparent); }
tbody tr.selected > td { background: color-mix(in srgb, var(--accent) 14%, transparent); }
table.numbers td:not(:first-child) { text-align: right; }
table.info td:last-child { max-width: 70ch; }
table.faces td { white-space: nowrap; }
details summary { cursor: pointer; }

#controls {
  position: sticky;
  top: 0;
  z-index: 10;
  display: flex;
  flex-wrap: wrap;
  gap: 8px 20px;
  align-items: center;
  padding: 10px 24px;
  background: color-mix(in srgb, var(--panel) 88%, transparent);
  backdrop-filter: blur(10px);
  border-bottom: 1px solid var(--line);
}
#controls > .tools { display: flex; flex-wrap: wrap; gap: 8px 14px; align-items: center; margin-left: auto; }
#controls label { white-space: nowrap; }
.caption { color: var(--muted); font-size: 11px; font-weight: 600; letter-spacing: 0.05em; text-transform: uppercase; }
.segmented { display: flex; gap: 6px; align-items: center; }
.segmented .options {
  display: inline-flex;
  border: 1px solid var(--line);
  border-radius: 8px;
  overflow: hidden;
  background: var(--card);
  font-size: 13px;
}
.segmented label { padding: 3px 10px; cursor: pointer; }
.segmented label + label { border-left: 1px solid var(--line); }
.segmented input { position: absolute; opacity: 0; pointer-events: none; }
.segmented label:has(input:checked) { background: var(--accent); color: var(--on-accent); }
.segmented label:has(input:focus-visible) { outline: 2px solid var(--accent); outline-offset: -2px; }
.segmented label:has(input:disabled) { cursor: default; }
.size { display: flex; gap: 6px; align-items: center; font-size: 13px; }
.size input { width: 110px; accent-color: var(--accent); }
#size-value { min-width: 4ch; font-variant-numeric: tabular-nums; }
.search { display: flex; align-items: center; gap: 8px; }
#search { width: 360px; padding: 4px 10px; }
#search:focus { outline: 2px solid var(--accent); outline-offset: -1px; }
#search.no-match { border-color: var(--missing); }
#search-count { min-width: 15ch; color: var(--muted); font-size: 12px; font-variant-numeric: tabular-nums; }
#feature-status { font-size: 13px; text-decoration: none; }
#feature-status.changed { color: var(--changed); font-weight: 600; }
#controls details { flex-basis: 100%; }
#controls summary { color: var(--muted); font-size: 13px; }
#axis-controls { display: flex; flex-wrap: wrap; gap: 4px 16px; padding: 8px 0; }

.layout { display: grid; grid-template-columns: minmax(0, 1fr); }
#toc { display: none; }
main { min-width: 0; max-width: 1600px; padding: 0 32px 80px; }
@media (min-width: 1300px) {
  .layout { grid-template-columns: 260px minmax(0, 1fr); }
  #toc {
    display: block;
    position: sticky;
    top: var(--header-height);
    align-self: start;
    max-height: calc(100vh - var(--header-height));
    overflow-y: auto;
    padding: 20px 8px 40px 16px;
    border-right: 1px solid var(--line);
    font-size: 13px;
  }
}
#toc ul { list-style: none; margin: 0; padding: 0; }
#toc ul ul { margin: 2px 0 8px; padding-left: 10px; border-left: 1px solid var(--line); }
#toc a {
  display: flex;
  justify-content: space-between;
  gap: 8px;
  padding: 2px 8px;
  border-radius: 6px;
  color: var(--muted);
  text-decoration: none;
}
#toc a > span:first-child { overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
#toc a:hover { color: var(--fg); background: var(--card); }
#toc a.active { color: var(--accent); background: color-mix(in srgb, var(--accent) 12%, transparent); font-weight: 600; }
#toc .count { opacity: 0.7; font-variant-numeric: tabular-nums; }

ul.contents { list-style: none; padding: 0; }
ul.contents > li { margin: 8px 0; }
ul.blocks { list-style: none; padding: 6px 0 0 12px; columns: 30em; column-gap: 32px; }
ul.blocks a {
  display: grid;
  grid-template-columns: max-content minmax(0, 1fr) auto;
  gap: 12px;
  align-items: baseline;
  padding: 2px 8px;
  border-radius: 6px;
  color: var(--fg);
  text-decoration: none;
  break-inside: avoid;
}
ul.blocks a:hover { background: var(--card); color: var(--accent); }
ul.blocks .range { width: 17ch; }
ul.blocks .count { color: var(--muted); text-align: right; font-variant-numeric: tabular-nums; }

.face {
  font-family: var(--face);
  font-size: var(--size);
  font-feature-settings: var(--features);
  font-variation-settings: var(--variations);
  font-synthesis: none;
}

#tester {
  display: block;
  width: 100%;
  box-sizing: border-box;
  min-height: calc(var(--size) * 3);
  padding: 12px 16px;
  border: 1px solid var(--line);
  border-radius: 10px;
  background: var(--card);
  color: var(--fg);
  line-height: 1.35;
  resize: vertical;
  field-sizing: content;
}
#tester:focus { outline: 2px solid var(--accent); outline-offset: -1px; }
.presets { display: flex; flex-wrap: wrap; gap: 6px; align-items: center; margin: 0 0 10px; }
.chips { display: flex; flex-wrap: wrap; gap: 4px; margin-top: 10px; }
.chip {
  display: inline-flex;
  align-items: baseline;
  gap: 5px;
  padding: 1px 6px;
  border: 1px solid var(--line);
  border-radius: 6px;
  background: var(--card);
  color: var(--muted);
  font: 11px var(--mono);
  cursor: pointer;
}
.chip .face { font-size: 16px; color: var(--fg); white-space: pre; }
.chip.missing { border-color: var(--missing); color: var(--missing); }

.grid {
  display: grid;
  grid-template-columns: repeat(auto-fill, minmax(calc(var(--size) * 2 + 16px), 1fr));
  gap: 6px;
}
.cell {
  position: relative;
  display: flex;
  flex-direction: column;
  align-items: center;
  padding: 6px 2px 4px;
  border: 1px solid var(--line);
  border-radius: 8px;
  background: var(--card);
  overflow: hidden;
  transition: border-color 0.12s, box-shadow 0.12s;
}
.cell[data-cp] { cursor: pointer; user-select: none; }
.cell .face { line-height: 1.4; white-space: pre; transition: transform 0.12s; }
.cell .code { color: var(--muted); font: 10px var(--mono); }
.cell:hover, .cell.active { border-color: var(--accent); box-shadow: var(--shadow); }
.cell[data-cp]:hover .face { transform: scale(1.12); }
.cell.changed { border-color: var(--changed); }
.cell.changed::after {
  content: "";
  position: absolute;
  top: 5px;
  right: 5px;
  width: 6px;
  height: 6px;
  border-radius: 50%;
  background: var(--changed);
}
.cell.missing { border-style: dashed; background: transparent; }
.cell.missing .face { visibility: hidden; }
.cell.filtered { display: none; }
.ligatures .cell { padding: 8px; }
section.glyphs { content-visibility: auto; contain-intrinsic-size: auto 400px; }

/* An empty inline-block has its baseline at the bottom margin edge, so the
   negative bottom margin puts the glyph baseline at --ascender from its top */
.show-metrics .grid .face::before {
  content: "";
  display: inline-block;
  box-sizing: border-box;
  width: 8em;
  height: calc((var(--ascender) + var(--descender)) * 1em);
  margin: 0 -4em calc(var(--descender) * -1em);
  vertical-align: baseline;
  border-block: 1px dashed var(--guide);
  background:
    linear-gradient(var(--guide), var(--guide)) 0 calc((var(--ascender) - var(--cap-height)) * 1em) / 100% 1px no-repeat,
    linear-gradient(var(--guide), var(--guide)) 0 calc((var(--ascender) - var(--x-height)) * 1em) / 100% 1px no-repeat,
    linear-gradient(var(--accent), var(--accent)) 0 calc(var(--ascender) * 1em) / 100% 1px no-repeat;
  pointer-events: none;
}
/* The face span shrinks to its text, so its edges are the advance box */
.show-metrics .grid .face {
  background:
    linear-gradient(var(--guide), var(--guide)) left / 1px 100% no-repeat,
    linear-gradient(var(--guide), var(--guide)) right / 1px 100% no-repeat,
    linear-gradient(var(--guide-faint), var(--guide-faint)) center / 1px 100% no-repeat;
}

.legend { display: flex; flex-wrap: wrap; gap: 4px 20px; color: var(--muted); font-size: 13px; }
.swatch {
  display: inline-block;
  width: 12px;
  height: 12px;
  margin-right: 6px;
  border: 1px solid var(--line);
  border-radius: 4px;
  vertical-align: -1px;
}
.swatch.changed { border-color: var(--changed); background: var(--changed); }
.swatch.missing { border: 1px dashed var(--fg); }

table.features { width: 100%; }
table.features tr.group > th {
  padding-top: 14px;
  background: var(--panel);
  color: var(--fg);
  font-size: 14px;
  font-weight: 600;
  letter-spacing: 0;
  text-transform: none;
}
table.features tr.group .hint { margin-left: 8px; font-weight: normal; }
table.features td.apply { width: 1%; text-align: center; }
table.features td.apply input { accent-color: var(--accent); width: 16px; height: 16px; cursor: pointer; }
table.features td.name { min-width: 14em; }
table.features td.sample { white-space: pre-wrap; overflow-wrap: anywhere; max-width: 30vw; }
table.features .face { font-size: calc(var(--size) * 0.75); }
table.features tr.no-effect td.sample .face { opacity: 0.4; }
table.features tr.active > td { background: color-mix(in srgb, var(--changed) 10%, transparent); }

#popover {
  position: absolute;
  z-index: 20;
  width: 360px;
  box-sizing: border-box;
  padding: 14px;
  border: 1px solid var(--line);
  border-radius: 12px;
  background: var(--panel);
  box-shadow: var(--shadow);
  font-size: 13px;
}
#popover .preview {
  margin-bottom: 10px;
  border: 1px solid var(--line);
  border-radius: 8px;
  background: var(--card);
  font-size: 72px;
  line-height: 1.3;
  text-align: center;
  white-space: pre;
}
#popover .name { font-weight: 600; overflow-wrap: anywhere; }
#popover .meta { margin-bottom: 8px; color: var(--muted); }
#popover .meta .missing { color: var(--missing); }
#popover table { width: 100%; border: 0; background: none; }
#popover th, #popover td { padding: 2px 4px; border: 0; background: none; vertical-align: middle; }
#popover th { color: var(--muted); font-weight: normal; white-space: nowrap; }
#popover td.value { font-family: var(--mono); overflow-wrap: anywhere; }
#popover td.action { width: 1%; }
#popover button { padding: 1px 8px; font-size: 12px; }
#popover .footer { display: flex; justify-content: space-between; align-items: center; margin-top: 8px; color: var(--muted); font-size: 12px; }

#toast {
  position: fixed;
  bottom: 24px;
  left: 50%;
  z-index: 30;
  max-width: 80vw;
  padding: 8px 16px;
  border-radius: 8px;
  background: var(--fg);
  color: var(--bg);
  font-size: 13px;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
  opacity: 0;
  transform: translate(-50%, 8px);
  transition: opacity 0.15s, transform 0.15s;
  pointer-events: none;
}
#toast.visible { opacity: 1; transform: translate(-50%, 0); }
#to-top {
  position: fixed;
  right: 24px;
  bottom: 24px;
  z-index: 10;
  width: 40px;
  height: 40px;
  border-radius: 50%;
  box-shadow: var(--shadow);
  font-size: 18px;
  opacity: 0;
  pointer-events: none;
  transition: opacity 0.2s;
}
#to-top.visible { opacity: 1; pointer-events: auto; }
</style>
</head>
<body>
<header id="controls">
  <div id="face-controls" style="display: contents"></div>
  <label class="size"><span class="caption">Size</span>
    <input id="size" type="range" min="10" max="96" value="32"> <span id="size-value">32px</span></label>
  <div class="search">
    <input id="search" type="search" placeholder="Search: →  U+2192  2500-257F  arrow"
      title="A character, a code (U+2192, 2192, 0x2192), a range (2500-257F) or name words. Press / to focus.">
    <span id="search-count"></span>
  </div>
  <div class="tools">
    <span><a id="feature-status" href="#features" hidden>Features: default</a>
      <button id="feature-reset" type="button" hidden>Reset</button></span>
    <label title="Draw ascender, cap height, x-height, baseline, descender, and the advance edges and center on the glyphs">
      <input id="metrics" type="checkbox"> Metrics</label>
    <select id="theme" aria-label="Theme">
      <option value="auto">Auto theme</option>
      <option value="light">Light</option>
      <option value="dark">Dark</option>
    </select>
  </div>
  <details id="axis-details" hidden>
    <summary>Variable Axes</summary>
    <div id="axis-controls"></div>
  </details>
</header>
<div class="layout">
<nav id="toc" aria-label="Contents"></nav>
<main>
<h1>__TITLE__</h1>
<section id="playground-section">
<h2 id="playground">Playground</h2>
<div class="presets" id="presets"><span class="caption">Samples</span></div>
<textarea id="tester" class="face" rows="3" spellcheck="false" aria-label="Text to render"></textarea>
<div class="hint" id="tester-summary"></div>
<div class="chips" id="tester-chips"></div>
</section>
<section id="summary-section">
<h2 id="summary">Summary</h2>
__SUMMARY__
</section>
<div id="report"></div>
</main>
</div>
<div id="popover" hidden></div>
<div id="toast" role="status"></div>
<button id="to-top" type="button" title="Back to top" aria-label="Back to top">↑</button>
<script type="application/json" id="data">__DATA__</script>
<script>
const DATA = JSON.parse(document.getElementById('data').textContent);
const root = document.documentElement;
const marks = new Set(DATA.marks);
const allCodepoints = new Set(DATA.sections.flatMap(section => section.codepoints));
const cells = new Map();
const sectionOf = new Map();
const featureInputs = new Map();
const glyphGroups = [];
const spyTargets = [];
const faceState = {};
const MAX_CHIPS = 400;
let currentFace = 0;
let changedCells = [];

function element(tag, attributes = {}, children = []) {
  const node = document.createElement(tag);
  for (const [name, value] of Object.entries(attributes)) {
    if (name === 'text')
      node.textContent = value;
    else
      node.setAttribute(name, value);
  }
  node.append(...children.filter(child => child !== null && child !== undefined && child !== false));
  return node;
}

function hex(codepoint) {
  return codepoint.toString(16).toUpperCase().padStart(4, '0');
}

function formatCodepoint(codepoint) {
  return 'U+' + hex(codepoint);
}

// Combining marks get a dotted circle base, so they don't attach to nothing
function glyphText(codepoint) {
  return (marks.has(codepoint) ? '\u25cc' : '') + String.fromCodePoint(codepoint);
}

function hasGlyph(codepoint, faceIndex) {
  if (!allCodepoints.has(codepoint))
    return false;
  return !(codepoint in DATA.partial) || DATA.partial[codepoint].includes(faceIndex);
}

function isTyping(target) {
  return target.matches('input, textarea, select') || target.isContentEditable;
}

// Storage can be blocked for file:// pages, the report then just forgets settings
function readSetting(name) {
  try {
    return localStorage.getItem('font-report:' + name);
  } catch {
    return null;
  }
}

function saveSetting(name, value) {
  try {
    localStorage.setItem('font-report:' + name, value);
  } catch {
    // Settings are a convenience, so a failed save is ignored
  }
}

let toastTimer = 0;
function showToast(text) {
  const toast = document.getElementById('toast');
  toast.textContent = text;
  toast.classList.add('visible');
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => toast.classList.remove('visible'), 1600);
}

async function copyText(text, label) {
  try {
    await navigator.clipboard.writeText(text);
  } catch {
    const area = element('textarea', { style: 'position: fixed; opacity: 0' });
    area.value = text;
    document.body.append(area);
    area.select();
    document.execCommand('copy');
    area.remove();
  }
  showToast(`Copied ${label}: ${text}`);
}

function buildFaceControls() {
  const box = document.getElementById('face-controls');
  for (const dimension of DATA.dimensions) {
    const options = element('div', { class: 'options' });
    for (const [value, label] of dimension.options) {
      const input = element('input', { type: 'radio', name: dimension.key, value });
      input.disabled = dimension.options.length === 1;
      input.addEventListener('change', () => {
        faceState[dimension.key] = value;
        selectFace(dimension.key);
      });
      options.append(element('label', {}, [input, label]));
    }
    box.append(element('div', { class: 'segmented', role: 'radiogroup', 'aria-label': dimension.title }, [
      element('span', { class: 'caption', text: dimension.title }),
      options,
    ]));
  }
}

// Pick the face that keeps the changed value and differs least in the others
function selectFace(changedKey) {
  const keys = DATA.dimensions.map(dimension => dimension.key);
  const differences = face => keys.filter(key => face[key] !== faceState[key]).length;
  const candidates = DATA.faces
    .map((face, index) => ({ face, index }))
    .filter(({ face }) => face[changedKey] === faceState[changedKey])
    .sort((first, second) => differences(first.face) - differences(second.face));
  applyFace(candidates[0].index);
}

function applyFace(faceIndex) {
  currentFace = faceIndex;
  const face = DATA.faces[faceIndex];
  for (const dimension of DATA.dimensions) {
    faceState[dimension.key] = face[dimension.key];
    const selector = `input[name="${dimension.key}"][value="${CSS.escape(face[dimension.key])}"]`;
    document.querySelector(selector).checked = true;
  }
  root.style.setProperty('--face', `"face-${faceIndex}"`);
  root.style.setProperty('--ascender', face.metrics.ascender);
  root.style.setProperty('--descender', face.metrics.descender);
  root.style.setProperty('--cap-height', face.metrics.capHeight);
  root.style.setProperty('--x-height', face.metrics.xHeight);

  for (const codepoint of Object.keys(DATA.partial))
    cells.get(Number(codepoint))?.classList.toggle('missing', !DATA.partial[codepoint].includes(faceIndex));
  for (const row of document.querySelectorAll('tr[data-face]'))
    row.classList.toggle('selected', row.dataset.face === String(faceIndex));
  updateTester();
}

function buildSizeControl() {
  const input = document.getElementById('size');
  const value = document.getElementById('size-value');
  input.addEventListener('input', () => {
    root.style.setProperty('--size', input.value + 'px');
    value.textContent = input.value + 'px';
  });
}

function buildThemeControl() {
  const select = document.getElementById('theme');
  select.value = readSetting('theme') || 'auto';
  const apply = () => {
    if (select.value === 'auto')
      delete root.dataset.theme;
    else
      root.dataset.theme = select.value;
    saveSetting('theme', select.value);
  };
  select.addEventListener('change', apply);
  apply();
}

function buildMetricsControl() {
  const input = document.getElementById('metrics');
  input.checked = readSetting('metrics') === '1';
  const apply = () => {
    root.classList.toggle('show-metrics', input.checked);
    saveSetting('metrics', input.checked ? '1' : '0');
  };
  input.addEventListener('change', apply);
  apply();
}

function buildAxisControls() {
  if (!DATA.axes.length)
    return;

  const box = document.getElementById('axis-controls');
  const sliders = DATA.axes.map(axis => {
    const value = element('span', { text: String(axis.default) });
    const input = element('input', { type: 'range', min: axis.min, max: axis.max, step: 'any', value: axis.default });
    input.addEventListener('input', () => {
      value.textContent = Number(input.value).toFixed(0);
      applyAxes();
    });
    box.append(element('label', {}, [`${axis.name} `, input, ' ', value]));
    return input;
  });

  function applyAxes() {
    const settings = DATA.axes.map((axis, index) => `"${axis.tag}" ${sliders[index].value}`);
    root.style.setProperty('--variations', settings.join(', '));
  }

  document.getElementById('axis-details').hidden = false;
}

function presetSamples() {
  const presets = [
    ['Pangram', 'The quick brown fox jumps over the lazy dog.\nTHE QUICK BROWN FOX JUMPS OVER THE LAZY DOG!\nIl1| O0o {}[]() <> ,.;: \'"` ~^ @#$%&*'],
    ['Code', 'const add = (a, b) => a + b;\nif (x != y && y >= 0) return x ?? y;\n// TODO: a -> b <= c === d </> <!-- -->'],
    ['Numerals', '0123456789 1/2 3/4 3.14159 1234567 0x1F\n⁰¹²³⁴⁵⁶⁷⁸⁹ ₀₁₂₃₄₅₆₇₈₉ ½ ¾ ⅓'],
    ['Box Drawing', '┌──┬──┐ ╔══╦══╗ ╭──╮\n│ab│cd│ ║ab║cd║ │ab│\n├──┼──┤ ╠══╬══╣ ╰──╯\n└──┴──┘ ╚══╩══╝ ░▒▓█▀▄▌▐'],
  ];
  if (allCodepoints.has(0xE0B0))
    presets.push(['Prompt', '\ue0b6 ~/projects \ue0b0 \ue0a0 main \ue0b0 ✔ 12:34 \ue0b4']);

  const icons = DATA.sections
    .filter(section => section.group === 'nerd')
    .flatMap(section => section.codepoints.slice(0, 6))
    .map(codepoint => String.fromCodePoint(codepoint));
  if (icons.length)
    presets.push(['Icons', icons.join(' ')]);
  return presets;
}

function buildPlayground() {
  const tester = document.getElementById('tester');
  const box = document.getElementById('presets');
  const presets = presetSamples();
  for (const [label, text] of presets) {
    const button = element('button', { type: 'button', text: label });
    button.addEventListener('click', () => {
      tester.value = text;
      saveSetting('tester', text);
      updateTester();
    });
    box.append(button);
  }

  tester.value = readSetting('tester') ?? presets[0][1];
  tester.addEventListener('input', () => {
    saveSetting('tester', tester.value);
    updateTester();
  });
}

// List the distinct typed characters as chips, marking those the selected face lacks
function updateTester() {
  const tester = document.getElementById('tester');
  const typed = [...tester.value].map(char => char.codePointAt(0)).filter(codepoint => codepoint > 0x1F);
  const codepoints = [...new Set(typed)];
  const missing = codepoints.filter(codepoint => !hasGlyph(codepoint, currentFace));

  const chips = codepoints.slice(0, MAX_CHIPS).map(codepoint => element('span', {
    class: hasGlyph(codepoint, currentFace) ? 'chip' : 'chip missing',
    'data-cp': codepoint,
  }, [element('span', { class: 'face', text: glyphText(codepoint) }), hex(codepoint)]));
  document.getElementById('tester-chips').replaceChildren(...chips);

  let summary = `${typed.length} characters, ${codepoints.length} distinct`;
  if (missing.length)
    summary += `, ${missing.length} missing in the selected face (red)`;
  if (codepoints.length > MAX_CHIPS)
    summary += `, first ${MAX_CHIPS} listed`;
  document.getElementById('tester-summary').textContent = summary + '. Click a character for details.';
}

function renderFeatureInput(feature) {
  const input = feature.replaces
    ? element('input', { type: 'radio', name: 'ligation-set', value: feature.tag })
    : element('input', { type: 'checkbox', value: feature.tag });
  input.checked = feature.default_on;
  input.setAttribute('aria-label', `Apply ${feature.tag}`);
  input.addEventListener('change', applyFeatures);
  featureInputs.set(feature.tag, input);
  return input;
}

function renderFeatureRow(feature) {
  const sample = (settings) => element('td', { class: 'sample' }, [
    element('span', { class: 'face', style: `font-feature-settings: ${settings}`, text: feature.sample }),
  ]);
  const onSettings = feature.replaces ? `"${feature.tag}" 1, "${feature.replaces}" 0` : `"${feature.tag}" 1`;

  const row = element('tr', { 'data-tag': feature.tag, class: feature.has_effect ? '' : 'no-effect' }, [
    element('td', { class: 'apply' }, [renderFeatureInput(feature)]),
    element('td', {}, [element('code', { text: feature.tag })]),
    element('td', { class: 'name' }, [
      element('div', { text: feature.name || feature.tag }),
      feature.description && element('div', { class: 'hint', text: feature.description }),
      !feature.has_effect && element('div', { class: 'hint', text: 'No visible change on this sample.' }),
    ]),
    sample(`"${feature.tag}" 0`),
    sample(onSettings),
  ]);
  return row;
}

function renderNoLigationSetRow() {
  const input = element('input', { type: 'radio', name: 'ligation-set', value: '', 'aria-label': 'No ligation set' });
  input.checked = true;
  input.addEventListener('change', applyFeatures);
  featureInputs.set('', input);
  return element('tr', {}, [
    element('td', { class: 'apply' }, [input]),
    element('td', {}, ['—']),
    element('td', { class: 'name', colspan: 3 }, [element('div', { text: 'None, use the default set' })]),
  ]);
}

function renderFeatures(report) {
  if (!DATA.features.length)
    return;

  const body = element('tbody');
  let group = null;
  for (const feature of DATA.features) {
    if (feature.group !== group) {
      group = feature.group;
      const note = feature.replaces ? `Pick one. It replaces the default ${feature.replaces} ligatures.` : '';
      body.append(element('tr', { class: 'group' }, [
        element('th', { colspan: 5 }, [group, note && element('span', { class: 'hint', text: note })]),
      ]));
      if (feature.replaces)
        body.append(renderNoLigationSetRow());
    }
    body.append(renderFeatureRow(feature));
  }
  const header = element('tr', {}, ['Apply', 'Tag', 'Feature', 'Off', 'On'].map(text => element('th', { text })));

  const section = element('section', {}, [
    element('h2', { id: 'features', text: 'Features' }),
    element('p', { class: 'hint', text:
      'Off and On compare each feature alone, the sample keeps only the parts it changes. '
      + 'Apply turns a feature on for the whole report: playground, ligatures and glyph grids. '
      + 'Glyphs changed by applied features get an orange dot.' }),
    element('table', { class: 'features' }, [element('thead', {}, [header]), body]),
  ]);
  report.append(section);
  spyTargets.push({ id: 'features', element: section });
}

function applyFeatures() {
  const ligationSet = DATA.features.find(feature => feature.replaces && featureInputs.get(feature.tag).checked);
  const settings = [];
  const changed = [];
  for (const feature of DATA.features) {
    if (feature.replaces)
      continue;
    const input = featureInputs.get(feature.tag);
    input.disabled = ligationSet?.replaces === feature.tag;
    settings.push(`"${feature.tag}" ${input.checked ? 1 : 0}`);
    if (input.checked !== feature.default_on)
      changed.push(feature);
  }
  // A later duplicate tag wins in font-feature-settings, so this overrides the replaced feature
  if (ligationSet) {
    settings.push(`"${ligationSet.tag}" 1`, `"${ligationSet.replaces}" 0`);
    changed.push(ligationSet);
  }
  root.style.setProperty('--features', settings.join(', ') || 'normal');

  for (const row of document.querySelectorAll('table.features tr[data-tag]'))
    row.classList.toggle('active', changed.some(feature => feature.tag === row.dataset.tag));
  showFeatureStatus(changed);
  markChangedCells(changed);
}

function showFeatureStatus(changed) {
  const status = document.getElementById('feature-status');
  const tags = changed.map(feature => feature.tag);
  const shown = tags.slice(0, 3).join(', ') + (tags.length > 3 ? ` +${tags.length - 3}` : '');
  status.textContent = tags.length ? `Features: ${shown}` : 'Features: default';
  status.title = 'Features applied to the whole report. Click to change them.';
  status.classList.toggle('changed', tags.length > 0);
  document.getElementById('feature-reset').hidden = !tags.length;
}

function markChangedCells(changed) {
  for (const cell of changedCells)
    cell.classList.remove('changed');
  changedCells = changed.flatMap(feature => feature.codepoints).map(codepoint => cells.get(codepoint)).filter(Boolean);
  for (const cell of changedCells)
    cell.classList.add('changed');
}

function buildFeatureControls() {
  if (!DATA.features.length)
    return;

  document.getElementById('feature-status').hidden = false;
  document.getElementById('feature-reset').addEventListener('click', () => {
    for (const feature of DATA.features)
      featureInputs.get(feature.tag).checked = feature.default_on;
    featureInputs.get('')?.click();
    applyFeatures();
  });
  applyFeatures();
}

function renderLigatures(report) {
  if (!DATA.ligatures.length)
    return;

  const cells = DATA.ligatures.map(sample => element('div', { class: 'cell' }, [
    element('span', { class: 'face', text: sample }),
    element('span', { class: 'code', text: sample }),
  ]));

  const section = element('section', {}, [
    element('h2', { id: 'ligatures', text: 'Ligatures' }),
    element('p', { class: 'hint', text: 'Rendered with the features applied in the Features section.' }),
    element('div', { class: 'grid ligatures' }, cells),
  ]);
  report.append(section);
  spyTargets.push({ id: 'ligatures', element: section });
}

function renderLegend() {
  const items = [
    element('span', { text: 'Hover a glyph for details, click to pin them, double-click to copy the glyph.' }),
    element('span', {}, [element('span', { class: 'swatch changed' }), 'Changed by applied features']),
  ];
  if (Object.keys(DATA.partial).length)
    items.push(element('span', {}, [element('span', { class: 'swatch missing' }), 'Missing in the selected face']));
  return element('p', { class: 'legend' }, items);
}

function renderCell(codepoint, section) {
  const cell = element('div', { class: 'cell', 'data-cp': codepoint }, [
    element('span', { class: 'face', text: glyphText(codepoint) }),
    element('span', { class: 'code', text: hex(codepoint) }),
  ]);
  cells.set(codepoint, cell);
  sectionOf.set(codepoint, section);
  return cell;
}

function renderSections(report) {
  const titles = { unicode: 'Unicode Blocks', nerd: 'Nerd Font Icons' };
  for (const [group, title] of Object.entries(titles)) {
    const sections = DATA.sections.filter(section => section.group === group);
    if (!sections.length)
      continue;

    const container = element('div', {}, [element('h2', { id: group, text: title }), renderLegend()]);
    const entry = { id: group, title, element: container, sections: [] };
    spyTargets.push(entry);
    for (const section of sections) {
      const badge = element('span', { class: 'badge', text: String(section.codepoints.length) });
      const heading = element('h3', { id: section.id }, [
        section.range && element('span', { class: 'range', text: section.range }),
        section.title,
        badge,
      ]);
      const cellList = section.codepoints.map(codepoint => renderCell(codepoint, section));
      const grid = element('div', { class: 'grid' }, cellList);
      const block = element('section', { class: 'glyphs' }, [heading, grid]);
      container.append(block);

      const sectionEntry = { id: section.id, data: section, element: block, badge };
      entry.sections.push(sectionEntry);
      spyTargets.push(sectionEntry);
    }
    report.append(container);
    glyphGroups.push(entry);
  }
}

// Turn a search query into a codepoint test, null for an empty query
function parseQuery(query) {
  const text = query.trim();
  if (!text)
    return null;

  const range = text.match(/^(?:u\+|0x)?([0-9a-f]{1,6})\s*(?:-|–|\.\.)\s*(?:u\+|0x)?([0-9a-f]{1,6})$/i);
  if (range) {
    const [start, end] = [parseInt(range[1], 16), parseInt(range[2], 16)].sort((first, second) => first - second);
    return codepoint => codepoint >= start && codepoint <= end;
  }

  if ([...text].length === 1) {
    const target = text.codePointAt(0);
    return codepoint => codepoint === target;
  }

  const words = text.toLowerCase().split(/\s+/);
  const matchesName = codepoint => {
    const name = (DATA.names[codepoint] || '').toLowerCase();
    return words.every(word => name.includes(word));
  };
  const code = text.match(/^(u\+|0x)?([0-9a-f]{2,6})$/i);
  if (code) {
    const target = parseInt(code[2], 16);
    return code[1] ? codepoint => codepoint === target : codepoint => codepoint === target || matchesName(codepoint);
  }
  return matchesName;
}

function filterGlyphs(query) {
  const matches = parseQuery(query);
  let shown = 0;
  let total = 0;
  for (const group of glyphGroups) {
    for (const entry of group.sections) {
      let visible = 0;
      for (const codepoint of entry.data.codepoints) {
        const match = !matches || matches(codepoint);
        cells.get(codepoint).classList.toggle('filtered', !match);
        visible += match;
      }
      entry.element.hidden = visible === 0;
      entry.link.parentElement.hidden = visible === 0;
      const count = entry.data.codepoints.length;
      entry.badge.textContent = matches ? `${visible} of ${count}` : count;
      shown += visible;
      total += count;
    }
    group.element.hidden = group.sections.every(entry => entry.element.hidden);
    group.link.parentElement.hidden = group.element.hidden;
  }

  document.getElementById('search-count').textContent = matches ? `${shown} of ${total}` : '';
  document.getElementById('search').classList.toggle('no-match', Boolean(matches) && !shown);
}

function buildSearch() {
  const input = document.getElementById('search');
  let timer = 0;
  input.addEventListener('input', () => {
    clearTimeout(timer);
    timer = setTimeout(() => filterGlyphs(input.value), 150);
  });
  input.addEventListener('keydown', event => {
    if (event.key === 'Enter') {
      clearTimeout(timer);
      filterGlyphs(input.value);
      const first = glyphGroups.flatMap(group => group.sections).find(entry => !entry.element.hidden);
      first?.element.scrollIntoView();
    } else if (event.key === 'Escape') {
      input.value = '';
      filterGlyphs('');
      input.blur();
    }
  });
  document.addEventListener('keydown', event => {
    if (event.key === '/' && !isTyping(event.target)) {
      event.preventDefault();
      input.focus();
      input.select();
    }
  });
}

function buildToc() {
  const toc = document.getElementById('toc');
  const link = (id, text, count) => element('a', { href: '#' + id, title: text }, [
    element('span', { text }),
    count !== undefined && element('span', { class: 'count', text: String(count) }),
  ]);

  spyTargets.unshift(
    { id: 'playground', element: document.getElementById('playground-section') },
    { id: 'summary', element: document.getElementById('summary-section') },
  );
  const list = element('ul');
  for (const [id, text] of [['playground', 'Playground'], ['summary', 'Summary']]) {
    const entry = spyTargets.find(target => target.id === id);
    entry.link = link(id, text);
    list.append(element('li', {}, [entry.link]));
  }
  for (const id of ['features', 'ligatures']) {
    const entry = spyTargets.find(target => target.id === id);
    if (!entry)
      continue;
    entry.link = link(id, id === 'features' ? 'Features' : 'Ligatures');
    list.append(element('li', {}, [entry.link]));
  }
  for (const group of glyphGroups) {
    group.link = link(group.id, group.title);
    const sublist = element('ul');
    for (const entry of group.sections) {
      entry.link = link(entry.id, entry.data.title, entry.data.codepoints.length);
      sublist.append(element('li', {}, [entry.link]));
    }
    list.append(element('li', {}, [group.link, sublist]));
  }
  toc.append(list);
}

// Highlight the TOC entry of the last target that scrolled under the header
function updateScrollState() {
  document.getElementById('to-top').classList.toggle('visible', scrollY > 1000);

  const toc = document.getElementById('toc');
  if (!toc.offsetWidth)
    return;

  const limit = document.getElementById('controls').offsetHeight + 24;
  let current = spyTargets[0];
  for (const target of spyTargets) {
    const rect = target.element.getBoundingClientRect();
    if (rect.height && rect.top <= limit)
      current = target;
  }
  for (const target of spyTargets)
    target.link?.classList.toggle('active', target === current);

  const link = current.link;
  if (link && (link.offsetTop < toc.scrollTop || link.offsetTop > toc.scrollTop + toc.clientHeight - 40))
    toc.scrollTop = link.offsetTop - toc.clientHeight / 3;
}

function buildScrollTracking() {
  const header = document.getElementById('controls');
  new ResizeObserver(() => {
    root.style.setProperty('--header-height', header.offsetHeight + 'px');
  }).observe(header);

  let pending = false;
  addEventListener('scroll', () => {
    if (pending)
      return;
    pending = true;
    requestAnimationFrame(() => {
      pending = false;
      updateScrollState();
    });
  }, { passive: true });
  document.getElementById('to-top').addEventListener('click', () => scrollTo({ top: 0, behavior: 'smooth' }));
  updateScrollState();
}

function describeAvailability(codepoint) {
  if (!allCodepoints.has(codepoint))
    return element('span', { class: 'missing', text: 'Not in this font' });

  const missing = DATA.faces.filter((face, index) => !hasGlyph(codepoint, index)).map(face => face.label);
  if (missing.length)
    return element('span', { class: 'missing', text: 'Missing in: ' + missing.join(', ') });
  return DATA.faces.length > 1 ? 'In all faces' : null;
}

function renderPopoverContent(codepoint, pinned) {
  const char = String.fromCodePoint(codepoint);
  const name = DATA.names[codepoint] || '';
  const section = sectionOf.get(codepoint);
  const utf8 = [...new TextEncoder().encode(char)].map(byte => byte.toString(16).toUpperCase().padStart(2, '0'));
  const values = [
    ['Glyph', char],
    ['Code', formatCodepoint(codepoint)],
    name && ['Name', name],
    ['HTML', `&#x${hex(codepoint)};`],
    ['CSS', '\\' + codepoint.toString(16)],
    ['UTF-8', utf8.join(' ')],
  ].filter(Boolean);

  const rows = values.map(([label, value]) => {
    const button = element('button', { type: 'button', text: 'Copy' });
    button.addEventListener('click', () => copyText(value, label.toLowerCase()));
    return element('tr', {}, [
      element('th', { text: label }),
      element('td', { class: 'value', text: value }),
      element('td', { class: 'action' }, [button]),
    ]);
  });

  const meta = [section && `${section.title} ${section.range}`.trim(), describeAvailability(codepoint)]
    .filter(Boolean)
    .flatMap((part, index) => index ? [' · ', part] : [part]);

  const close = element('button', { type: 'button', text: 'Close' });
  close.addEventListener('click', hidePopover);
  return [
    element('div', { class: 'preview face', text: glyphText(codepoint) }),
    element('div', { class: 'name', text: name || formatCodepoint(codepoint) }),
    element('div', { class: 'meta' }, meta),
    element('table', {}, [element('tbody', {}, rows)]),
    element('div', { class: 'footer' }, [
      pinned ? 'Pinned · Esc to close' : 'Click the glyph to pin',
      pinned && close,
    ]),
  ];
}

let popoverAnchor = null;
let popoverPinned = false;
let hoverTimer = 0;
let hideTimer = 0;

function showPopover(anchor, pinned) {
  const popover = document.getElementById('popover');
  popoverAnchor?.classList.remove('active');
  popoverAnchor = anchor;
  popoverPinned = pinned;
  anchor.classList.add('active');
  popover.replaceChildren(...renderPopoverContent(Number(anchor.dataset.cp), pinned));
  popover.hidden = false;

  const rect = anchor.getBoundingClientRect();
  const left = Math.max(8, Math.min(rect.left + rect.width / 2 - popover.offsetWidth / 2,
    innerWidth - popover.offsetWidth - 8));
  let top = rect.bottom + 6;
  if (top + popover.offsetHeight > innerHeight - 8)
    top = rect.top - popover.offsetHeight - 6;
  popover.style.left = `${left + scrollX}px`;
  popover.style.top = `${top + scrollY}px`;
}

function hidePopover() {
  clearTimeout(hoverTimer);
  clearTimeout(hideTimer);
  popoverAnchor?.classList.remove('active');
  popoverAnchor = null;
  popoverPinned = false;
  document.getElementById('popover').hidden = true;
}

function buildPopover() {
  const popover = document.getElementById('popover');
  const scheduleHide = () => {
    clearTimeout(hideTimer);
    hideTimer = setTimeout(hidePopover, 200);
  };

  document.addEventListener('mouseover', event => {
    const anchor = event.target.closest('[data-cp]');
    if (!anchor || popoverPinned)
      return;
    clearTimeout(hideTimer);
    clearTimeout(hoverTimer);
    if (anchor !== popoverAnchor)
      hoverTimer = setTimeout(() => showPopover(anchor, false), popover.hidden ? 350 : 60);
  });
  document.addEventListener('mouseout', event => {
    const anchor = event.target.closest('[data-cp]');
    if (!anchor || popoverPinned || anchor.contains(event.relatedTarget))
      return;
    clearTimeout(hoverTimer);
    scheduleHide();
  });
  popover.addEventListener('mouseenter', () => clearTimeout(hideTimer));
  popover.addEventListener('mouseleave', () => {
    if (!popoverPinned)
      scheduleHide();
  });

  document.addEventListener('click', event => {
    if (popover.contains(event.target))
      return;
    const anchor = event.target.closest('[data-cp]');
    if (anchor) {
      clearTimeout(hoverTimer);
      showPopover(anchor, true);
    } else if (!popover.hidden) {
      hidePopover();
    }
  });
  document.addEventListener('dblclick', event => {
    const anchor = event.target.closest('[data-cp]');
    if (anchor)
      copyText(String.fromCodePoint(Number(anchor.dataset.cp)), 'glyph');
  });
  document.addEventListener('keydown', event => {
    if (event.key === 'Escape' && !popover.hidden)
      hidePopover();
  });
}

const report = document.getElementById('report');
renderFeatures(report);
renderLigatures(report);
renderSections(report);
buildFaceControls();
buildSizeControl();
buildThemeControl();
buildMetricsControl();
buildAxisControls();
buildPlayground();
buildFeatureControls();
buildToc();
buildSearch();
buildPopover();
buildScrollTracking();
applyFace(0);
if (location.hash)
  document.getElementById(decodeURIComponent(location.hash.slice(1)))?.scrollIntoView();
</script>
</body>
</html>
"""


if __name__ == '__main__':
    sys.exit(main())
