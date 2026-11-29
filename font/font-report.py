#!/usr/bin/env -S uv run --script
# /// script
# requires-python = ">=3.12"
# dependencies = ["fonttools[woff]"]
# ///
"""Build a self-contained HTML report of the symbols in one or more fonts.

Usage: font-report.py INPUT... [OUTPUT.html]

INPUT is a .ttc, .ttf, .otf, .woff or .woff2 file. Faces from all inputs go
into one report, with controls to switch between them. OUTPUT defaults to the
first input's path with the .html extension.

The report lists every codepoint grouped by Unicode block, with Nerd Font icons
grouped by icon set, and compares each optional OpenType feature off and on.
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
}

LIGATURE_SAMPLES = [
    '->', '=>', '<-', '<=', '>=', '==', '!=', '===', '!==', '<=>', ':=', '::',
    '...', '|>', '<|', '<>', '</', '/>', '</>', '<!--', '-->', '>>=', '<<=',
    '&&', '||', '++', '--', '**', '//', '/*', '*/', '##', '#{', '~>', '<~',
    '=<<', '>>-', '<*>', '<$>', '|=', '^=', '0x1F', 'www',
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


@dataclass
class Feature:
    """
    An optional GSUB feature with the sample text that shows its effect.
    """
    tag: str
    name: str
    sample: str
    default_on: bool


@dataclass
class Section:
    """
    A titled group of codepoints: a Unicode block or a Nerd Font icon set.
    """
    id: str
    title: str
    group: str
    codepoints: list[int] = field(default_factory=list)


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

    return Face(path, index, font, family, subfamily, weight, width, style, font.getBestCmap() or {})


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
    the OpenType registry.

    :param params: The feature's FeatureParams, which can hold a name ID.
    """
    name_id = getattr(params, 'UINameID', None) or getattr(params, 'FeatUILabelNameID', None)
    if name_id:
        return face.font['name'].getDebugName(name_id) or tag

    if re.fullmatch(r'ss\d\d', tag):
        return f'Stylistic Set {int(tag[2:])}'
    if re.fullmatch(r'cv\d\d', tag):
        return f'Character Variant {int(tag[2:])}'

    return FEATURE_NAMES.get(tag, '')


def collect_features(faces: list[Face]) -> list[Feature]:
    """
    Collect optional GSUB features from all faces, with sample text.

    A feature that substitutes single glyphs gets those characters as sample.
    Other features get a ligature sample string.
    """
    features: dict[str, Feature] = {}
    for face in faces:
        if 'GSUB' not in face.font or not face.font['GSUB'].table.FeatureList:
            continue

        gsub = face.font['GSUB'].table
        glyph_codepoints: dict[str, int] = {}
        for codepoint, glyph in sorted(face.cmap.items(), reverse=True):
            glyph_codepoints[glyph] = codepoint

        lookups: dict[str, list[int]] = {}
        params: dict[str, object] = {}
        for record in gsub.FeatureList.FeatureRecord:
            lookups.setdefault(record.FeatureTag, []).extend(record.Feature.LookupListIndex)
            params.setdefault(record.FeatureTag, record.Feature.FeatureParams)

        for tag, lookup_indices in lookups.items():
            if tag in features or tag in HIDDEN_FEATURES:
                continue

            glyphs = substitution_inputs(gsub, lookup_indices)
            codepoints = sorted({glyph_codepoints[glyph] for glyph in glyphs if glyph in glyph_codepoints})
            sample = FEATURE_SAMPLES.get(tag) or ''.join(map(chr, codepoints[:64])) or ' '.join(LIGATURE_SAMPLES)
            features[tag] = Feature(tag, name_feature(tag, face, params[tag]), sample, tag in DEFAULT_ON_FEATURES)

    return sorted(features.values(), key=lambda feature: (feature.tag.islower(), feature.tag))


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
                start, end = blocks.starts[position], blocks.ends[position]
                title = f'{blocks.names[position]} U+{start:04X}–U+{end:04X}'
            else:
                title = 'No Block'
            section = unicode_sections.setdefault(title, Section(f'block-{slugify(title)}', title, 'unicode'))
        section.codepoints.append(codepoint)

    nerd_sorted = sorted(nerd_sections.values(), key=lambda section: section.codepoints[0])
    return list(unicode_sections.values()) + nerd_sorted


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
            {'family': face.family, 'weight': str(face.weight), 'width': str(face.width), 'style': face.style}
            for face in faces
        ],
        'dimensions': describe_dimensions(faces),
        'axes': collect_axes(faces),
        'features': [vars(feature) for feature in features],
        'ligatures': LIGATURE_SAMPLES if has_ligatures else [],
        'sections': [
            {'id': section.id, 'title': section.title, 'group': section.group, 'codepoints': section.codepoints}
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


def render_table(header: list[str], rows: list[list[str]], row_attributes: list[str] | None = None) -> str:
    """
    Render an HTML table from already escaped cell content.

    :param row_attributes: Extra attributes for each body row.
    """
    head = ''.join(f'<th>{cell}</th>' for cell in header)
    body = ''.join(
        f'<tr{row_attributes[index] if row_attributes else ""}>'
        + ''.join(f'<td>{cell}</td>' for cell in row) + '</tr>'
        for index, row in enumerate(rows)
    )

    return f'<table><thead><tr>{head}</tr></thead><tbody>{body}</tbody></table>'


def format_size(size: int) -> str:
    """
    Format a byte count in KB or MB.
    """
    return f'{size / 1024 / 1024:.1f} MB' if size >= 1024 * 1024 else f'{size / 1024:.0f} KB'


def render_summary(paths: list[Path], faces: list[Face], sections: list[Section], features: list[Feature]) -> str:
    """
    Render the summary: input files, faces, font info, features and contents.
    """
    escape = html.escape
    parts = []

    file_rows = [
        [escape(path.name), path.suffix.lstrip('.').upper(), format_size(path.stat().st_size),
         str(sum(face.path == path for face in faces))]
        for path in paths
    ]
    parts.append('<h3>Files</h3>' + render_table(['File', 'Format', 'Size', 'Faces'], file_rows))

    face_rows = [
        [str(face_index), escape(face.path.name) + ('' if face.index is None else f' #{face.index}'),
         escape(face.family), escape(face.subfamily), label_weight(face.weight),
         f'{WIDTH_NAMES[face.width]} {face.width}', STYLE_NAMES[face.style],
         str(face.font['maxp'].numGlyphs), str(len(face.cmap))]
        for face_index, face in enumerate(faces)
    ]
    face_attributes = [f' data-face="{face_index}"' for face_index in range(len(faces))]
    parts.append('<h3>Faces</h3>' + render_table(
        ['#', 'Source', 'Family', 'Subfamily', 'Weight', 'Width', 'Style', 'Glyphs', 'Codepoints'],
        face_rows, face_attributes,
    ))

    info_rows = []
    for name_id, title in NAME_FIELDS.items():
        value = faces[0].font['name'].getDebugName(name_id)
        if value:
            info_rows.append([title, escape(value)])
    parts.append('<h3>Font Info</h3>' + render_table(['Field', 'Value'], info_rows))

    gsub_tags, gpos_tags = set(), set()
    for face in faces:
        for table, tags in (('GSUB', gsub_tags), ('GPOS', gpos_tags)):
            if table in face.font and face.font[table].table.FeatureList:
                tags.update(record.FeatureTag for record in face.font[table].table.FeatureList.FeatureRecord)
    feature_rows = [
        [table, ' '.join(f'<code>{escape(tag)}</code>' for tag in sorted(tags))]
        for table, tags in (('GSUB', gsub_tags), ('GPOS', gpos_tags)) if tags
    ]
    if feature_rows:
        parts.append('<h3>OpenType Features</h3>' + render_table(['Table', 'Tags'], feature_rows))

    codepoint_count = len({codepoint for face in faces for codepoint in face.cmap})
    contents = []
    if features:
        contents.append(f'<li><a href="#features">Features</a> ({len(features)})</li>')
    if any(feature.tag in LIGATURE_FEATURES for feature in features):
        contents.append('<li><a href="#ligatures">Ligatures</a></li>')
    for group, title in (('unicode', 'Unicode Blocks'), ('nerd', 'Nerd Font Icons')):
        group_sections = [section for section in sections if section.group == group]
        if not group_sections:
            continue
        count = sum(len(section.codepoints) for section in group_sections)
        links = ''.join(
            f'<li><a href="#{section.id}">{escape(section.title)}</a> ({len(section.codepoints)})</li>'
            for section in group_sections
        )
        contents.append(f'<li><a href="#{group}">{title}</a> ({count})<ul class="columns">{links}</ul></li>')
    parts.append(f'<h3>Contents</h3><p>{codepoint_count} codepoints in total.</p><ul>{"".join(contents)}</ul>')

    return '\n'.join(parts)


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
  --bg: #fff;
  --fg: #1d1d1f;
  --muted: #6e6e73;
  --line: #d2d2d7;
  --panel: #f5f5f7;
  --accent: #0a66c2;
  color-scheme: light dark;
}
@media (prefers-color-scheme: dark) {
  :root {
    --bg: #1c1c1e;
    --fg: #f2f2f7;
    --muted: #98989f;
    --line: #3a3a3c;
    --panel: #2c2c2e;
    --accent: #4ea1ff;
  }
}
body {
  margin: 0;
  background: var(--bg);
  color: var(--fg);
  font: 14px/1.4 system-ui, sans-serif;
}
main { padding: 0 24px 48px; }
a { color: var(--accent); }
code { font-family: ui-monospace, monospace; }
h1 { margin: 24px 0 8px; }
h2 { margin-top: 40px; border-bottom: 1px solid var(--line); padding-bottom: 4px; }
h3 { margin: 24px 0 8px; font-size: 16px; }
h3 .count { color: var(--muted); font-weight: normal; }
table { border-collapse: collapse; }
th, td { border: 1px solid var(--line); padding: 4px 8px; text-align: left; vertical-align: top; }
th { background: var(--panel); }
tr.selected td { background: color-mix(in srgb, var(--accent) 15%, transparent); }
ul.columns { columns: 18em; padding-left: 20px; }

#controls {
  position: sticky;
  top: 0;
  z-index: 1;
  display: flex;
  flex-wrap: wrap;
  gap: 8px 24px;
  align-items: center;
  padding: 8px 24px;
  background: var(--panel);
  border-bottom: 1px solid var(--line);
}
#controls fieldset { display: flex; gap: 8px; border: 0; margin: 0; padding: 0; }
#controls legend { float: left; margin-right: 4px; color: var(--muted); }
#controls label { white-space: nowrap; }
#controls details { flex-basis: 100%; }
#controls details[hidden] { display: none; }
#controls summary { cursor: pointer; color: var(--muted); }
#feature-controls, #axis-controls { display: flex; flex-wrap: wrap; gap: 4px 16px; padding: 8px 0; }

.face {
  font-family: var(--face);
  font-size: var(--size);
  font-feature-settings: var(--features);
  font-variation-settings: var(--variations);
  font-synthesis: none;
}
.grid {
  display: grid;
  grid-template-columns: repeat(auto-fill, minmax(calc(var(--size) * 2 + 16px), 1fr));
  gap: 4px;
}
.cell {
  display: flex;
  flex-direction: column;
  align-items: center;
  padding: 4px 2px;
  border: 1px solid var(--line);
  border-radius: 4px;
  overflow: hidden;
}
.cell .face { line-height: 1.4; white-space: pre; }
.cell .code { font-size: 10px; color: var(--muted); font-family: ui-monospace, monospace; }
.cell.missing { border-style: dashed; }
.cell.missing .face { visibility: hidden; }
.ligatures .cell { padding: 8px; }
section.glyphs { content-visibility: auto; contain-intrinsic-size: auto 400px; }

.features td.sample { white-space: pre-wrap; word-break: break-all; max-width: 40vw; }
.features .face { font-size: calc(var(--size) * 0.75); }
</style>
</head>
<body>
<div id="controls">
  <div id="face-controls" style="display: contents"></div>
  <label>Size <input id="size" type="range" min="10" max="96" value="32"> <span id="size-value">32px</span></label>
  <details id="feature-details" hidden>
    <summary>Features</summary>
    <div id="feature-controls"></div>
  </details>
  <details id="axis-details" hidden>
    <summary>Variable Axes</summary>
    <div id="axis-controls"></div>
  </details>
</div>
<main>
<h1>__TITLE__</h1>
<h2 id="summary">Summary</h2>
__SUMMARY__
<div id="report"></div>
</main>
<script type="application/json" id="data">__DATA__</script>
<script>
const DATA = JSON.parse(document.getElementById('data').textContent);
const root = document.documentElement;
const marks = new Set(DATA.marks);
const partialCells = new Map();
const state = {};

function element(tag, attributes = {}, children = []) {
  const node = document.createElement(tag);
  for (const [name, value] of Object.entries(attributes)) {
    if (name === 'text')
      node.textContent = value;
    else
      node.setAttribute(name, value);
  }
  node.append(...children);
  return node;
}

function formatCodepoint(codepoint) {
  return 'U+' + codepoint.toString(16).toUpperCase().padStart(4, '0');
}

function buildFaceControls() {
  const box = document.getElementById('face-controls');
  for (const dimension of DATA.dimensions) {
    const fieldset = element('fieldset', {}, [element('legend', { text: dimension.title })]);
    for (const [value, label] of dimension.options) {
      const input = element('input', { type: 'radio', name: dimension.key, value });
      input.disabled = dimension.options.length === 1;
      input.addEventListener('change', () => {
        state[dimension.key] = value;
        selectFace(dimension.key);
      });
      fieldset.append(element('label', {}, [input, ' ' + label]));
    }
    box.append(fieldset);
  }
}

// Pick the face that keeps the changed value and differs least in the others
function selectFace(changedKey) {
  const keys = DATA.dimensions.map(dimension => dimension.key);
  const differences = face => keys.filter(key => face[key] !== state[key]).length;
  const candidates = DATA.faces
    .map((face, index) => ({ face, index }))
    .filter(({ face }) => face[changedKey] === state[changedKey])
    .sort((first, second) => differences(first.face) - differences(second.face));
  applyFace(candidates[0].index);
}

function applyFace(faceIndex) {
  const face = DATA.faces[faceIndex];
  for (const dimension of DATA.dimensions) {
    state[dimension.key] = face[dimension.key];
    const selector = `input[name="${dimension.key}"][value="${CSS.escape(face[dimension.key])}"]`;
    document.querySelector(selector).checked = true;
  }
  root.style.setProperty('--face', `"face-${faceIndex}"`);

  for (const [codepoint, cell] of partialCells)
    cell.classList.toggle('missing', !DATA.partial[codepoint].includes(faceIndex));
  for (const row of document.querySelectorAll('tr[data-face]'))
    row.classList.toggle('selected', row.dataset.face === String(faceIndex));
}

function buildSizeControl() {
  const input = document.getElementById('size');
  const value = document.getElementById('size-value');
  input.addEventListener('input', () => {
    root.style.setProperty('--size', input.value + 'px');
    value.textContent = input.value + 'px';
  });
}

function buildFeatureControls() {
  if (!DATA.features.length)
    return;

  const box = document.getElementById('feature-controls');
  const checkboxes = DATA.features.map(feature => {
    const input = element('input', { type: 'checkbox' });
    input.checked = feature.default_on;
    input.addEventListener('change', applyFeatures);
    box.append(element('label', { title: feature.name }, [input, ' ', element('code', { text: feature.tag })]));
    return input;
  });

  function applyFeatures() {
    const settings = DATA.features.map((feature, index) => `"${feature.tag}" ${checkboxes[index].checked ? 1 : 0}`);
    root.style.setProperty('--features', settings.join(', '));
  }

  document.getElementById('feature-details').hidden = false;
  applyFeatures();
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

function renderFeatures(report) {
  if (!DATA.features.length)
    return;

  const rows = DATA.features.map(feature => element('tr', {}, [
    element('td', {}, [element('code', { text: feature.tag })]),
    element('td', { text: feature.name }),
    element('td', { class: 'sample' }, [
      element('span', { class: 'face', style: `font-feature-settings: "${feature.tag}" 0`, text: feature.sample }),
    ]),
    element('td', { class: 'sample' }, [
      element('span', { class: 'face', style: `font-feature-settings: "${feature.tag}" 1`, text: feature.sample }),
    ]),
  ]));
  const header = element('tr', {}, ['Tag', 'Name', 'Off', 'On'].map(text => element('th', { text })));

  report.append(
    element('h2', { id: 'features', text: 'Features' }),
    element('p', { text: 'Each feature off and on, with the other features at browser defaults.' }),
    element('table', { class: 'features' }, [element('thead', {}, [header]), element('tbody', {}, rows)]),
  );
}

function renderLigatures(report) {
  if (!DATA.ligatures.length)
    return;

  const cells = DATA.ligatures.map(sample => element('div', { class: 'cell' }, [
    element('span', { class: 'face', text: sample }),
    element('span', { class: 'code', text: sample }),
  ]));

  report.append(
    element('h2', { id: 'ligatures', text: 'Ligatures' }),
    element('p', { text: 'Rendered with the features selected in the controls.' }),
    element('div', { class: 'grid ligatures' }, cells),
  );
}

function renderCell(codepoint) {
  const name = DATA.names[codepoint] || '';
  const text = (marks.has(codepoint) ? '\u25cc' : '') + String.fromCodePoint(codepoint);
  const cell = element('div', { class: 'cell', title: `${formatCodepoint(codepoint)} ${name}`.trim() }, [
    element('span', { class: 'face', text }),
    element('span', { class: 'code', text: codepoint.toString(16).toUpperCase().padStart(4, '0') }),
  ]);
  if (codepoint in DATA.partial)
    partialCells.set(codepoint, cell);
  return cell;
}

function renderSections(report) {
  const groups = { unicode: 'Unicode Blocks', nerd: 'Nerd Font Icons' };
  for (const [group, title] of Object.entries(groups)) {
    const sections = DATA.sections.filter(section => section.group === group);
    if (!sections.length)
      continue;

    report.append(element('h2', { id: group, text: title }));
    for (const section of sections) {
      const heading = element('h3', { id: section.id }, [
        section.title + ' ',
        element('span', { class: 'count', text: `(${section.codepoints.length})` }),
      ]);
      const grid = element('div', { class: 'grid' }, section.codepoints.map(renderCell));
      report.append(element('section', { class: 'glyphs' }, [heading, grid]));
    }
  }
}

const report = document.getElementById('report');
renderFeatures(report);
renderLigatures(report);
renderSections(report);
buildFaceControls();
buildSizeControl();
buildFeatureControls();
buildAxisControls();
applyFace(0);
if (location.hash)
  document.getElementById(decodeURIComponent(location.hash.slice(1)))?.scrollIntoView();
</script>
</body>
</html>
"""


if __name__ == '__main__':
    sys.exit(main())
