"""Check relative Markdown links from the repository root, without network access.

Handle inline links and images within paragraphs, single-line reference
definitions, common lists, headings and HTML anchors. Not a CommonMark parser:
block quotes, complex list continuations, overlapping HTML and code, and
GitHub heading slugs are approximate. Destinations may start on the next
line but cannot contain literal newlines or deeply nested parentheses.
Does not resolve reference uses, HTML hrefs or generated footnote anchors.
"""

from bisect import bisect_right
import html
from html.parser import HTMLParser
import os
from pathlib import Path
import re
import sys
from urllib.parse import unquote


DESTINATION = r'(<[^>\n]*>|(?:\\.|[^\s()\\]|\([^()\n]*\))+)'
ADDRESS = re.compile(
    r'\(\s*' + DESTINATION
    + r'''(?:\s+(?:"[^"]*"|'[^']*'|\([^)]*\)))?\s*\)'''
)
DEFINITION = re.compile(r'^ {0,3}\[(?!\^)[^\]\n]+\]:[ \t]*' + DESTINATION, re.M)
ITEM = re.compile(r' {0,3}(?:[-+*]|\d{1,9}[.)])(?: {1,4}(?! )| |$)')
FENCE = re.compile(r'^ {0,3}(`{3,}|~{3,})')
SETEXT = re.compile(r' {0,3}(?:=+|-+)\s*')
HEADING = re.compile(r'^ {0,3}#{1,6}\s+(.+)')
INLINE = re.compile(r'<!--|(?<![\\`])(`+)(?!`).*?(?<!`)\1(?!`)', re.S)


class Anchors(HTMLParser):
    def __init__(self):
        super().__init__()
        self.names = set()

    def handle_starttag(self, tag, attrs):
        for key, value in attrs:
            if value and (key == 'id' or (tag == 'a' and key == 'name')):
                self.names.add(value)


def paragraphs(text):
    """Yield contiguous source lines, stripping container indentation only."""
    columns = [0]  # Absolute text column of each enclosing list item.
    lines = []
    fence = None
    comment = False
    for number, line in enumerate(text.expandtabs(4).splitlines(), 1):
        indent = len(line) - len(line.lstrip(' '))
        if fence:
            if not line.strip() or indent >= columns[-1]:
                if fence.fullmatch(line[columns[-1]:]):
                    fence = None
                continue
            fence = None  # Leaving the list also ends its unclosed fence.

        if not comment and line.strip():
            while indent < columns[-1]:
                columns.pop()
            line = line[columns[-1]:]
            if lines and SETEXT.fullmatch(line):
                yield start, lines + [line]
                lines = []
                continue
            while marker := ITEM.match(line):
                if lines:
                    yield start, lines
                    lines = []
                columns.append(columns[-1] + marker.end())
                line = line[marker.end():]
            if not lines and line.startswith('    '):
                continue  # Indented code cannot interrupt a paragraph.
            opening = FENCE.match(line)
            if opening:
                if lines:
                    yield start, lines
                    lines = []
                mark = opening[1]
                fence = re.compile(r' {0,3}%s{%d,}\s*' % (mark[0], len(mark)))
                continue

        # A comment can span blank lines and contain apparent fence markers.
        pos = 0
        while pos < len(line):
            if comment:
                end = line.find('-->', pos)
                if end < 0:
                    line = line[:pos]
                    break
                line = line[:pos] + line[end + 3:]
                comment = False
            token = INLINE.search(line, pos)
            if not token:
                break
            comment = not token[1]
            pos = token.start() if comment else token.end()

        heading = HEADING.match(line)
        if lines and (heading or not line.strip()):
            yield start, lines
            lines = []
        if line.strip():
            if not lines:
                start = number
            lines.append(line)
            if heading:
                yield start, lines
                lines = []
    if lines:
        yield start, lines


def inline_links(text):
    """Match balanced labels; keep scanning inside labels for linked images."""
    stack = []
    pos = 0
    while pos < len(text):
        char = text[pos]
        if char == '\\':
            pos += 2
            continue
        if char == '[':
            stack.append(pos)
        elif char == ']' and stack:
            start = stack.pop()
            address = ADDRESS.match(text, pos + 1)
            if address:
                yield start, pos, address
                pos = address.end()
                continue
        pos += 1


def slug(title):
    # Keep offsets stable even for multiple links and linked images.
    chars = list(title)
    for _, end, address in inline_links(title):
        chars[end:address.end()] = [''] * (address.end() - end)
    title = ''.join(chars)
    title = re.sub(r'<[^>]+>', '', title)
    title = html.unescape(title).strip().lower()
    return re.sub(r'[^\w -]', '', title).replace(' ', '-')


def parse(text):
    headings = set()
    anchors = set()
    links = []
    for number, lines in paragraphs(text):
        heading = HEADING.match(lines[0])
        title = None
        if heading:
            title = re.sub(r'\s+#+\s*$', '', heading[1])
        elif len(lines) > 1 and SETEXT.fullmatch(lines[-1]):
            title = lines[-2]
        if title is not None:
            base = anchor = slug(title)
            suffix = 0
            while anchor in headings:
                suffix += 1
                anchor = f'{base}-{suffix}'
            headings.add(anchor)

        # Mask code without losing the original source line of later links.
        masked = INLINE.sub(lambda m: 'x' + '\n' * m[0].count('\n'), '\n'.join(lines))
        parser = Anchors()
        # Markdown prose may contain invalid HTML declarations.
        parser.feed(masked.replace('<!', '&lt;!'))
        anchors.update(parser.names)
        breaks = [i for i, char in enumerate(masked) if char == '\n']
        found = [(m.start(), m[1]) for m in DEFINITION.finditer(masked)]
        found.extend((start, addr[1]) for start, _, addr in inline_links(masked))
        for offset, raw in sorted(found):
            links.append((number + bisect_right(breaks, offset), raw))
    return headings | anchors, links


def check(root):
    root = root.resolve()
    documents = {}
    for folder, dirs, files in os.walk(root):
        dirs[:] = [d for d in dirs if d not in {'.git', '.polis'}]
        for name in files:
            path = Path(folder, name)
            if path.suffix.lower() == '.md' and not path.is_symlink():
                try:
                    text = path.read_text(encoding='utf-8')
                except UnicodeDecodeError:
                    yield f'{path.relative_to(root)}: invalid UTF-8'
                    continue
                documents[path] = parse(text)

    for source, (_, links) in sorted(documents.items()):
        for number, raw in links:
            url = html.unescape(raw.removeprefix('<').removesuffix('>'))
            if re.match(r'^[a-zA-Z][\w+.-]*:|^/', url):
                continue
            path, _, fragment = url.partition('#')
            path = unquote(path.partition('?')[0])
            path = re.sub(r'\\([()])', r'\1', path)
            location = f'{source.relative_to(root)}:{number}: {raw}'
            try:
                target = (source.parent / path).resolve() if path else source
            except (OSError, RuntimeError, ValueError):
                yield f'{location}: invalid path'
                continue
            if not target.is_relative_to(root) or not target.exists():
                yield f'{location}: missing file'
            elif fragment and target in documents:
                headings, _ = documents[target]
                if unquote(fragment) not in headings:
                    yield f'{location}: missing heading'


def main():
    errors = list(check(Path.cwd()))
    for error in errors:
        print(error, file=sys.stderr)
    return int(bool(errors))


if __name__ == '__main__':
    sys.exit(main())
