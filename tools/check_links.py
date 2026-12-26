"""Check relative Markdown links from the repository root, without network access.

Recognize single-line inline links (including images) and reference definitions.
This covers the specification's Markdown, not all of CommonMark.
"""

import html
import os
from pathlib import Path
import re
import sys
from urllib.parse import unquote


DESTINATION = r'(<[^>]*>|(?:\\.|[^\s()\\]|\([^()]*\))+)'
LINK = re.compile(
    r'(?<!\\)\[([^\[\]]*)\]\(\s*' + DESTINATION
    + r'''(?:\s+(?:"[^"]*"|'[^']*'|\([^)]*\)))?\s*\)'''
)
DEFINITION = re.compile(r'^[ ]{0,3}\[[^\]]+\]:\s*' + DESTINATION)
FENCE = re.compile(r'^[ ]{0,3}(`{3,}|~{3,})')
INLINE = re.compile(r'<!--|(?<![\\`])(`+)(?!`).*?(?<!`)\1(?!`)')


def markdown_lines(text):
    """Yield line number, heading source and link source with code masked."""
    fence = None
    comment = False
    for number, line in enumerate(text.splitlines(), 1):
        if fence:
            if fence.fullmatch(line):
                fence = None
            continue
        if not comment:
            opening = FENCE.match(line)
            if opening:
                marker = opening[1]
                fence = re.compile(r'^[ ]{0,3}%s{%d,}\s*' % (marker[0], len(marker)))
                continue
            if line.startswith(('    ', '\t')):
                continue

        visible = masked = ''
        pos = 0
        while pos < len(line):
            if comment:
                end = line.find('-->', pos)
                if end == -1:
                    break
                comment = False
                pos = end + 3
                continue
            token = INLINE.search(line, pos)
            if not token:
                visible += line[pos:]
                masked += line[pos:]
                break
            visible += line[pos:token.start()]
            masked += line[pos:token.start()]
            if token[1]:
                visible += token[0]
                masked += 'x'  # Keep links with code-formatted labels intact.
            else:
                comment = True
            pos = token.end()
        yield number, visible, masked


def slug(title):
    title = LINK.sub(r'\1', title)
    title = re.sub(r'<[^>]+>', '', title)
    title = html.unescape(title).strip().lower()
    return re.sub(r'[^\w -]', '', title).replace(' ', '-')


def parse(text):
    headings = set()
    links = []
    previous = ''
    last = 0
    for number, visible, masked in markdown_lines(text):
        heading = re.match(r'^ {0,3}#{1,6}\s+(.+)', visible)
        title = None
        if heading:
            title = re.sub(r'\s+#+\s*$', '', heading[1])
        elif (previous and last == number - 1
              and re.fullmatch(r' {0,3}(?:=+|-+)\s*', visible)):
            title = previous
        if title is not None:
            base = anchor = slug(title)
            suffix = 0
            while anchor in headings:
                suffix += 1
                anchor = f'{base}-{suffix}'
            headings.add(anchor)
        previous = visible.strip() if title is None else ''
        last = number

        definition = DEFINITION.match(masked)
        if definition:
            links.append((number, definition[1]))
        else:
            links.extend((number, match[2]) for match in LINK.finditer(masked))
    return headings, links


def check(root):
    root = root.resolve()
    documents = {}
    for folder, dirs, files in os.walk(root):
        dirs[:] = [d for d in dirs if d not in {'.git', '.polis'}]
        for name in files:
            path = Path(folder, name)
            if path.suffix.lower() == '.md' and not path.is_symlink():
                documents[path] = parse(path.read_text(encoding='utf-8'))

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
