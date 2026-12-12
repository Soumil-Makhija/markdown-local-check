# Markdown Local Check

Find broken local file links and Markdown heading anchors before publishing documentation. This dependency-free Python CLI reads files without changing them or making network requests.

Requires Python 3.11 or newer.

```sh
python -m pip install .
markdown-local-check README.md docs/
```

Run directly from a checkout without installation:

```sh
PYTHONPATH=src python -m markdown_local_check examples/valid.md
```

## Usage

```sh
# Recursively check Markdown files in the current directory.
markdown-local-check

# Use a documentation root and produce a machine-readable report.
markdown-local-check --root docs --format json docs/

# Keep at most ten diagnostics while still counting every issue.
markdown-local-check --max-issues 10 README.md

markdown-local-check --version
```

The default root is the current working directory. Relative links resolve from their source file; links beginning with `/` resolve under `--root`. Sources and resolved targets must remain within that root, including after following symlinks. Directory discovery skips symlink directories and `.git`, `.venv`, `venv`, `node_modules`, `__pycache__`, `build`, and `dist`.

## What it checks

- Inline links and images, including percent-encoded paths, angle-bracket destinations, optional titles, and balanced parentheses in destinations.
- Full reference links such as `[guide][manual]` and collapsed references such as `[manual][]`, with single-line definitions.
- Target existence and heading fragments in `.md` and `.markdown` files.
- ATX and Setext headings, with lowercase heading slugs, punctuation removal, whitespace-to-hyphen conversion, and duplicate suffixes such as `-1`.

Fenced code blocks, inline code, and HTML comments are ignored. URLs with a scheme, including `https:` and `mailto:`, and protocol-relative URLs are counted as skipped. Query strings do not affect local path checks. Fragments on images and non-Markdown targets are not validated.

### Changes in 0.1.1

Fixed false clean reports when a comment contains a code fence or a code span contains `<!--`. Markers inside ignored content no longer hide real links or headings after it. Diagnostics retain their original source line numbers.

## Reports and exit codes

Text output identifies the source path, line, target, and issue code, followed by a summary. JSON output contains the same diagnostics and counts:

```json
{
  "status": "ok",
  "files_checked": 1,
  "links_checked": 5,
  "links_skipped": 1,
  "issue_count": 0,
  "issues": [],
  "truncated": false
}
```

| Exit | Meaning |
| --- | --- |
| `0` | All checked local links passed. |
| `1` | Broken links, missing headings, undefined explicit references, or links escaping the root. |
| `2` | Input, discovery, or file-reading error. |

Operational errors take precedence over broken links. `--max-issues` defaults to 100 and limits retained diagnostics, not the total issue count or exit status. A value of zero returns counts without individual diagnostics.

## Try it and run tests

```sh
markdown-local-check examples/valid.md
markdown-local-check --format json examples/broken.md
python -m unittest discover -s tests -v
```

The valid example exits `0`; the deliberately broken example exits `1`. Install the package before running tests, or set `PYTHONPATH=src` when testing directly from the checkout.

## Limits

This is a focused Markdown subset checker, not a complete CommonMark parser or a renderer. Shortcut reference links, raw HTML links or custom anchors, indented code blocks, MDX, and renderer-specific syntax are unsupported. Backticks inside link destinations are unsupported and may cause links to be skipped by inline-code masking. Heading slugs are an approximation and may differ from a particular hosting platform. Markdown documents must be UTF-8 (an initial BOM is accepted) and no larger than 2 MiB. The diagnostic cap does not limit the number of files discovered or links scanned.

External URLs are never fetched. An `ok` report means the supported local checks passed; it does not establish that every link a renderer could recognize is valid.

[MIT license](LICENSE).
