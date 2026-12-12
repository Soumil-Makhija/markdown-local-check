"""Read-only checking for a deliberately small, documented Markdown subset."""
from __future__ import annotations

import re
import unicodedata
from bisect import bisect_right
from pathlib import Path
from typing import Iterable
from urllib.parse import unquote, urlsplit

MAX_DOCUMENT_BYTES = 2 * 1024 * 1024
_MARKDOWN_SUFFIXES = {'.md', '.markdown'}
_SCHEME = re.compile(r'^[A-Za-z][A-Za-z0-9+.-]*:')
_FENCE_OPEN = re.compile(r' {0,3}(`{3,}|~{3,})([^\r\n]*)')
_ATX_OPEN = re.compile(r' {0,3}#{1,6}(?:[ \t]|\r?$)')


def _blank(text: str) -> str:
    return ''.join('\n' if char == '\n' else ' ' for char in text)


def _escaped(text: str, position: int) -> bool:
    count = 0
    position -= 1
    while position >= 0 and text[position] == '\\':
        count += 1
        position -= 1
    return bool(count % 2)


def _mask(text: str, *, inline: bool = True) -> str:
    """Mask code/comments while preserving source offsets and line numbers."""
    # Consume each ignored region before looking for another opener. Separate
    # passes let a fence inside a comment (or a comment inside code) swallow
    # real links after that region has ended.
    # Inline code cannot consume a later block's delimiter. Compute boundaries
    # once so unmatched openers do not rescan every subsequent line.
    block_starts = []
    for line in re.finditer(r'^[^\n]*', text, re.MULTILINE):
        opening = _FENCE_OPEN.match(text, line.start())
        fence = opening and not (opening[1][0] == '`' and '`' in opening[2])
        if not line[0].strip() or fence or _ATX_OPEN.match(line[0]):
            block_starts.append(line.start())
    chars = list(text)
    position = 0
    while position < len(text):
        if position == 0 or text[position - 1] == '\n':
            opening = _FENCE_OPEN.match(text, position)
            if opening and not (opening[1][0] == '`' and '`' in opening[2]):
                closing = re.compile(r' {0,3}' + re.escape(opening[1][0])
                                     + '{' + str(len(opening[1])) + r',}[ \t]*\r?$')
                end = text.find('\n', position)
                end = len(text) if end < 0 else end + 1
                while end < len(text):
                    next_end = text.find('\n', end)
                    next_end = len(text) if next_end < 0 else next_end + 1
                    if closing.fullmatch(text[end:next_end].rstrip('\n')):
                        end = next_end
                        break
                    end = next_end
                chars[position:end] = _blank(text[position:end])
                position = end
                continue
        if text.startswith('<!--', position) and not _escaped(text, position):
            end = text.find('-->', position + 4)
            end = len(text) if end < 0 else end + 3
            chars[position:end] = _blank(text[position:end])
            position = end
            continue
        if text[position] != '`' or _escaped(text, position):
            position += 1
            continue
        end = position + 1
        while end < len(text) and text[end] == '`':
            end += 1
        marker = text[position:end]
        next_block = bisect_right(block_starts, position)
        limit = block_starts[next_block] if next_block < len(block_starts) else len(text)
        closing = end
        while True:
            closing = text.find(marker, closing, limit)
            if closing < 0:
                break
            if text[closing - 1] != '`' and (closing + len(marker) == len(text) or text[closing + len(marker)] != '`'):
                # Keep inline-code contents for heading slugs, while still
                # protecting literal comment markers from interpretation.
                if inline:
                    chars[position:closing + len(marker)] = _blank(text[position:closing + len(marker)])
                position = closing + len(marker)
                break
            closing += len(marker)
        if closing < 0:
            position = end
    return ''.join(chars)


def _unescape(text: str) -> str:
    return re.sub(r'\\([!"#$%&\'()*+,\-./:;<=>?@\[\\\]^_`{|}~])', r'\1', text)


def _destination(text: str, position: int, *, inline: bool) -> tuple[str, int] | None:
    """Parse destination and optional title; position follows opening parenthesis."""
    while position < len(text) and text[position].isspace():
        position += 1
    start = position
    if position < len(text) and text[position] == '<':
        position += 1
        start = position
        while position < len(text) and not (text[position] == '>' and not _escaped(text, position)):
            if text[position] in '\r\n':
                return None
            position += 1
        if position == len(text):
            return None
        destination = text[start:position]
        position += 1
    else:
        depth = 0
        while position < len(text):
            char = text[position]
            if char == '\\' and position + 1 < len(text):
                position += 2
                continue
            if char == '(':
                depth += 1
            elif char == ')':
                if depth == 0:
                    break
                depth -= 1
            elif char.isspace() and depth == 0:
                break
            position += 1
        if depth:
            return None
        destination = text[start:position]
    whitespace_start = position
    while position < len(text) and text[position].isspace():
        position += 1
    if position > whitespace_start and position < len(text) and text[position] in '\"\'(':
        delimiter = ')' if text[position] == '(' else text[position]
        position += 1
        while position < len(text) and not (text[position] == delimiter and not _escaped(text, position)):
            position += 1
        if position == len(text):
            return None
        position += 1
        while position < len(text) and text[position].isspace():
            position += 1
    if inline:
        if position >= len(text) or text[position] != ')':
            return None
        return _unescape(destination), position + 1
    if position != len(text):
        return None
    return _unescape(destination), position


def _label_end(text: str, position: int) -> int | None:
    depth = 1
    position += 1
    while position < len(text):
        if text[position] == '\\':
            position += 2
            continue
        if text[position] == '[':
            depth += 1
        elif text[position] == ']':
            depth -= 1
            if depth == 0:
                return position
        position += 1
    return None


def _normalize_label(label: str) -> str:
    return ' '.join(_unescape(label).split()).casefold()


def _links(text: str) -> list[tuple[int, str, bool, bool]]:
    """Yield (offset, target, image, unresolved reference)."""
    masked = _mask(text)
    references: dict[str, str] = {}
    chars = list(masked)
    for match in re.finditer(r'^ {0,3}\[([^\]\n]+)\]:[ \t]*(.*)$', masked, re.MULTILINE):
        parsed = _destination(match[2].rstrip('\r'), 0, inline=False)
        if parsed:
            references.setdefault(_normalize_label(match[1]), parsed[0])
            chars[match.start():match.end()] = _blank(match[0])
    masked = ''.join(chars)
    found = []
    position = 0
    # Revisit link labels so linked images are checked too, while skipping the
    # enclosing link destination. An explicit stack avoids recursive parsing.
    label_ranges: list[tuple[int, int]] = []
    limit = len(masked)
    while position < len(masked):
        if position >= limit:
            if not label_ranges:
                break
            position, limit = label_ranges.pop()
            continue
        if masked[position] != '[' or _escaped(masked, position):
            position += 1
            continue
        end = _label_end(masked, position)
        if end is None or end >= limit:
            position += 1
            continue
        image = position > 0 and masked[position - 1] == '!' and not _escaped(masked, position - 1)
        after = end + 1
        if after < len(masked) and masked[after] == '(':
            parsed = _destination(masked, after + 1, inline=True)
            if parsed:
                found.append((position, parsed[0], image, False))
                label_ranges.append((parsed[1], limit))
                limit = end
                position += 1
                continue
        elif after < len(masked) and masked[after] == '[':
            reference_end = _label_end(masked, after)
            if reference_end is not None:
                label = masked[after + 1:reference_end] or masked[position + 1:end]
                normalized = _normalize_label(label)
                found.append((position, references.get(normalized, label), image, normalized not in references))
                label_ranges.append((reference_end + 1, limit))
                limit = end
                position += 1
                continue
        position += 1
    return found


def _slug(text: str) -> str:
    # Keep inline-code contents in headings; remove lightweight formatting marks.
    text = re.sub(r'!?(\[([^\]]+)\])\([^)]*\)', r'\2', text)
    text = re.sub(r'<[^>]*>', '', text)
    text = _unescape(text).strip().lower()
    text = ''.join(char for char in text if char in '-_' or char.isspace() or not unicodedata.category(char).startswith(('P', 'S')))
    return re.sub(r'\s+', '-', text)


def _anchors(text: str) -> set[str]:
    lines = _mask(text, inline=False).splitlines()
    headings = []
    for index, line in enumerate(lines):
        atx = re.match(r'^ {0,3}#{1,6}(?:[ \t]+(.*?)|[ \t]*)$', line)
        if atx:
            content = atx[1] or ''
            headings.append(re.sub(r'[ \t]+#+[ \t]*$', '', content))
        elif index and re.fullmatch(r' {0,3}(?:=+|-+)[ \t]*', line) and lines[index - 1].strip():
            previous = lines[index - 1]
            if not re.match(r'^ {0,3}#{1,6}(?:\s|$)', previous):
                headings.append(previous.strip())
    anchors: set[str] = set()
    for heading in headings:
        base = _slug(heading)
        candidate = base
        suffix = 0
        while candidate in anchors:
            suffix += 1
            candidate = f'{base}-{suffix}'
        anchors.add(candidate)
    return anchors


def _read_markdown(path: Path) -> str:
    with path.open('rb') as source:
        data = source.read(MAX_DOCUMENT_BYTES + 1)
    if len(data) > MAX_DOCUMENT_BYTES:
        raise ValueError('Markdown document exceeds the 2 MiB limit')
    return data.decode('utf-8-sig')


def check_paths(paths: Iterable[Path], *, root: Path | None = None, max_issues: int = 100) -> dict:
    """Check individual Markdown source files without modifying inputs or using networking."""
    if isinstance(max_issues, bool) or not isinstance(max_issues, int) or max_issues < 0:
        raise ValueError('max_issues must be a nonnegative integer')
    root = Path.cwd().resolve() if root is None else Path(root).resolve()
    report = {'status': 'ok', 'files_checked': 0, 'links_checked': 0, 'links_skipped': 0,
              'issue_count': 0, 'issues': [], 'truncated': False}
    cache: dict[Path, tuple[str, set[str]]] = {}

    def issue(path: Path, line: int, target: str, code: str, message: str, *, error: bool = False) -> None:
        report['issue_count'] += 1
        if len(report['issues']) < max_issues:
            report['issues'].append({'path': str(path), 'line': line, 'target': target, 'code': code, 'message': message})
        if error:
            report['status'] = 'error'
        elif report['status'] == 'ok':
            report['status'] = 'broken'

    def document(path: Path) -> tuple[str, set[str]]:
        if path not in cache:
            content = _read_markdown(path)
            cache[path] = (content, _anchors(content))
        return cache[path]

    seen: set[Path] = set()
    for provided in paths:
        source = Path(provided).absolute()
        try:
            source = source.resolve()
            if not source.is_relative_to(root):
                issue(source, 0, '', 'source_outside_root', 'Source file is outside the configured root', error=True)
                continue
            if source in seen:
                continue
            seen.add(source)
            content, _ = document(source)
        except (OSError, UnicodeError, ValueError, RuntimeError) as exc:
            issue(source, 0, '', 'source_io', f'Cannot read Markdown source: {type(exc).__name__}: {exc}', error=True)
            continue
        report['files_checked'] += 1
        for offset, target, image, unresolved in _links(content):
            line = content.count('\n', 0, offset) + 1
            if unresolved:
                report['links_checked'] += 1
                issue(source, line, target, 'undefined_reference', 'Explicit link reference has no matching definition')
                continue
            if _SCHEME.match(target) or target.startswith('//'):
                report['links_skipped'] += 1
                continue
            report['links_checked'] += 1
            try:
                parts = urlsplit(target)
                path_part = unquote(parts.path, errors='strict')
                fragment = unquote(parts.fragment, errors='strict')
                if '\x00' in path_part or '\x00' in fragment:
                    raise ValueError('NUL is not a valid path or fragment character')
                if path_part.startswith('/'):
                    destination = root / path_part.lstrip('/')
                elif path_part:
                    destination = source.parent / path_part
                else:
                    destination = source
                destination = destination.resolve()
                if not destination.is_relative_to(root):
                    issue(source, line, target, 'outside_root', 'Link resolves outside the configured root')
                    continue
                try:
                    destination.stat()
                except (FileNotFoundError, NotADirectoryError):
                    issue(source, line, target, 'missing_target', 'Local link target does not exist')
                    continue
                if fragment and not image and destination.suffix.lower() in _MARKDOWN_SUFFIXES:
                    try:
                        _, anchors = document(destination)
                    except (OSError, UnicodeError, ValueError, RuntimeError) as exc:
                        issue(source, line, target, 'target_io', f'Cannot read Markdown target: {type(exc).__name__}: {exc}', error=True)
                        continue
                    if fragment not in anchors:
                        issue(source, line, target, 'missing_anchor', 'Markdown heading anchor does not exist')
            except (UnicodeError, ValueError) as exc:
                issue(source, line, target, 'invalid_target', f'Invalid link target: {exc}')
            except (OSError, RuntimeError) as exc:
                issue(source, line, target, 'target_io', f'Cannot inspect local link target: {type(exc).__name__}: {exc}', error=True)
    report['truncated'] = report['issue_count'] > len(report['issues'])
    return report
