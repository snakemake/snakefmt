import re
import subprocess
import uuid
from typing import NamedTuple

from snakefmt.exceptions import InvalidShell

TAB = "    "

# Matches `{{...}}` escaped brace pairs — these encode literal shell `{...}` after
# Snakemake's str.format() render. Masked FIRST so the single-brace pattern doesn't
# partially match their inner content. Pattern: any content without nested braces.
_DOUBLE_BRACE_PATTERN = re.compile(r"\{\{.*?\}\}", flags=re.DOTALL)

# Matches single `{var}` Snakemake placeholders. The leading character class avoids
# matching shell function bodies like `foo() { echo bar }`. The negative
# lookahead/lookbehind guards against `{{...}}` which was already masked above.
# Intentionally permissive beyond the first character: captures {input[0]},
# {threads:02d}, {wildcards.sample}, etc.
_SINGLE_BRACE_PATTERN = re.compile(r"(?<!\{)\{([a-zA-Z0-9_][^{}]*)\}(?!\})")


def _mask_braces(code: str) -> tuple[str, tuple[str, ...], tuple[str, ...]]:
    """Replace `{{...}}` escaped brace pairs (whether or not they contain a
    variable) and single `{var}` Snakemake placeholders with opaque tokens.

    Masks in two passes: `{{...}}` first, then single `{var}` placeholders. This
    ordering prevents the single-brace pattern from matching inside double-brace
    content and ensures both forms survive shfmt unchanged.

    Uses a per-call UUID nonce in each token to eliminate any risk of collision
    with literal text that happens to look like a mask token.

    Returns (masked_code, tokens, originals) — tokens[i] is the exact string
    inserted for originals[i], so _unmask_braces can replace by value
    rather than by reconstructing the template.
    """
    nonce = uuid.uuid4().hex
    tokens: list[str] = []
    originals: list[str] = []

    def replace(match: re.Match[str]) -> str:
        token = f"__SNAKEFMT_{nonce}_{len(tokens)}__"
        tokens.append(token)
        originals.append(match.group(0))
        return token

    code = _DOUBLE_BRACE_PATTERN.sub(replace, code)
    code = _SINGLE_BRACE_PATTERN.sub(replace, code)
    return code, tuple(tokens), tuple(originals)


def _string_prefix(code: str, quote_pos: int) -> str:
    """Return the lowercase Python string prefix immediately before `quote_pos`."""
    start = quote_pos
    while start > 0 and code[start - 1].isalpha():
        start -= 1
    if start > 0 and (code[start - 1].isdigit() or code[start - 1] == "_"):
        return ""
    return code[start:quote_pos].lower()


def _scan_python_string(code: str, quote_pos: int) -> int:
    """Scan a Python string literal starting at `quote_pos`, returning the index
    immediately after its closing quote (or `len(code)` if unclosed)."""
    quote_char = code[quote_pos]
    quote = quote_char * 3 if code.startswith(quote_char * 3, quote_pos) else quote_char
    prefix = _string_prefix(code, quote_pos)
    is_fstring = prefix in ("f", "rf", "fr")
    is_raw = "r" in prefix
    n = len(code)
    i = quote_pos + len(quote)
    while i < n:
        ch = code[i]
        if ch == "\\":
            if is_fstring:
                if i + 1 < n and code[i + 1] in ("\\", quote_char):
                    i += 2
                    continue
                if not is_raw and code.startswith("\\N{", i):
                    end = code.find("}", i + 3)
                    if end != -1:
                        i = end + 1
                        continue
                i += 1
                continue
            i += 2
            continue
        if code.startswith(quote, i):
            return i + len(quote)
        if is_fstring:
            if code.startswith("{{", i) or code.startswith("}}", i):
                i += 2
                continue
            if ch == "{":
                end = _scan_fstring_field(code, i)
                if end is None:
                    return n
                i = end
                continue
        i += 1
    return n


def _scan_fstring_field(code: str, start: int) -> int | None:
    """Scan a Python f-string replacement field starting at `code[start] == '{'`.

    Returns the index immediately after the matching closing `}`, or `None` if
    the field is unclosed. Handles nested braces/parens/brackets, Python string
    literals (including nested f-strings), comments in multiline expressions,
    and format specifiers (where quotes and `#` are literal characters).
    """
    n = len(code)
    i = start + 1
    brace_depth = 1
    paren_depth = 0
    bracket_depth = 0
    in_format_spec = False

    while i < n:
        ch = code[i]
        if in_format_spec:
            if ch == "{":
                end = _scan_fstring_field(code, i)
                if end is None:
                    return None
                i = end
                continue
            if ch == "}":
                return i + 1
            i += 1
            continue

        if ch in ("'", '"'):
            i = _scan_python_string(code, i)
            continue
        if ch == "#":
            newline = code.find("\n", i)
            if newline == -1:
                return None
            i = newline + 1
            continue
        if ch == "(":
            paren_depth += 1
        elif ch == ")":
            paren_depth = max(0, paren_depth - 1)
        elif ch == "[":
            bracket_depth += 1
        elif ch == "]":
            bracket_depth = max(0, bracket_depth - 1)
        elif ch == "{":
            brace_depth += 1
        elif ch == "}":
            brace_depth -= 1
            if brace_depth == 0:
                return i + 1
        elif ch == ":" and brace_depth == 1 and paren_depth == 0 and bracket_depth == 0:
            in_format_spec = True
        i += 1

    return None


def _mask_fstring_fields(
    code: str, raw: bool = False
) -> tuple[str, tuple[str, ...], tuple[str, ...]]:
    """Replace Python f-string replacement fields `{...}` with opaque tokens.

    Escaped literal braces `{{` and `}}` are left intact so downstream double-brace
    and heredoc masking continue to see them. Identical fields reuse the same token
    within a call so matching heredoc delimiters like `<<{delim}` still pair up.
    """
    nonce = uuid.uuid4().hex
    out: list[str] = []
    tokens: list[str] = []
    originals: list[str] = []
    seen: dict[str, str] = {}
    n = len(code)
    i = 0

    while i < n:
        ch = code[i]
        if not raw and ch == "\\":
            if i + 1 < n and code[i + 1] == "\\":
                out.append(code[i : i + 2])
                i += 2
                continue
            if code.startswith("\\N{", i):
                end = code.find("}", i + 3)
                if end != -1:
                    out.append(code[i : end + 1])
                    i = end + 1
                    continue
        if code.startswith("{{", i) or code.startswith("}}", i):
            out.append(code[i : i + 2])
            i += 2
            continue
        if ch == "{":
            end = _scan_fstring_field(code, i)
            if end is None:
                out.append(code[i:])
                break
            original = code[i:end]
            token = seen.get(original)
            if token is None:
                token = f"__SNAKEFMT_FSTR_{nonce}_{len(tokens)}__"
                seen[original] = token
                tokens.append(token)
                originals.append(original)
            out.append(token)
            i = end
            continue
        out.append(ch)
        i += 1

    return "".join(out), tuple(tokens), tuple(originals)


def _unmask_braces(
    code: str, tokens: tuple[str, ...], originals: tuple[str, ...]
) -> str:
    """Reverse of `_mask_braces`. Replaces each token by its stored
    string value rather than re-constructing from a template."""
    for token, original in zip(reversed(tokens), reversed(originals)):
        code = code.replace(token, original)
    return code


def _invoke_shfmt(code: str) -> str:
    """Run the bundled shfmt binary against `code`. Seam for future swaps —
    see docs/adr/0001-shell-formatter-distribution.md."""
    try:
        process = subprocess.run(
            ["shfmt", "-i", "4", "-ci", "-bn"],
            input=code,
            text=True,
            capture_output=True,
            check=True,
        )
    except subprocess.CalledProcessError as e:
        raise InvalidShell(f"Invalid shell code. shfmt error: {e.stderr}") from e
    return process.stdout


def _arithmetic_end(line: str, i: int) -> int:
    """Index of the `)` that closes an arithmetic `((` whose content starts at
    `line[i]`, or the last index of `line` if it doesn't close on this line."""
    depth = 2
    for j in range(i, len(line)):
        if line[j] == "(":
            depth += 1
        elif line[j] == ")":
            depth -= 1
            if depth == 0:
                return j
    return len(line) - 1


class _LineScan(NamedTuple):
    state: str | None  # Quote state at the end of the line
    heredoc_starts: list[int]  # Positions of `<<` outside quotes and comments
    ends_in_comment: bool


def _scan_shell_line(line: str, state: str | None) -> _LineScan:
    """Track shell quoting through one line, starting in quote `state` (None, "'",
    '"' or '`').

    A `<<` (but not `<<<`) counts as a heredoc start outside quotes and comments,
    and also inside a backtick command substitution: the heredoc belongs to the
    command inside it.
    """
    heredoc_starts: list[int] = []
    word_start = True  # Whether a `#` here would start a comment
    i = 0
    n = len(line)
    while i < n:
        char = line[i]
        if state == "'":
            if char == "'":
                state = None
        elif state == '"':
            if char == "\\":
                i += 1  # Skip escaped character inside double quotes
            elif char == '"':
                state = None
        else:  # Outside quotes, or inside a `...` command substitution
            if char == "\\":
                i += 1  # Skip escaped character
            elif char == "#" and word_start and state is None:
                return _LineScan(state, heredoc_starts, ends_in_comment=True)
            elif char == "`":
                state = None if state == "`" else "`"
            elif char in "'\"" and state is None:
                state = char
            elif line.startswith("$((", i) or (line.startswith("((", i) and word_start):
                # Arithmetic, where `<<` is a shift: skip to the closing `))`
                i = _arithmetic_end(line, line.index("((", i) + 2)
            elif line.startswith("<<<", i):
                i += 2  # Here-string, not a heredoc
            elif line.startswith("<<", i):
                heredoc_starts.append(i)
                i += 1
            # Comments can only start at the beginning of a word
            word_start = char.isspace() or char in ";|&()"
        i += 1
    return _LineScan(state, heredoc_starts, ends_in_comment=False)


# `<<` or `<<-`, then the delimiter word. Bash allows any quoting in the word:
# 'END SCRIPT', "EOF", \EOF, E"OF", $'EOF'.
_HEREDOC_START = re.compile(r"<<(-?)\s*((?:'[^']*'|\"[^\"]*\"|\\.|[^\s<>|;&()'\"\\])+)")
_WORD_QUOTING = re.compile(r"\$?'([^']*)'|\$?\"([^\"]*)\"|\\(.)")
# A `\n` escape that is not itself escaped (`\\n` renders as a literal `\n`)
_NEWLINE_ESCAPE = re.compile(r"(?<!\\)(?:\\\\)*\\n")
_HEREDOC_TOKEN_FMT = "__SNAKEFMT_HEREDOC_{nonce}_{idx}__"


def _heredoc_terminator(word: str) -> str:
    """The line that ends a heredoc: its delimiter word with the quoting removed."""
    return _WORD_QUOTING.sub(lambda m: "".join(g or "" for g in m.groups()), word)


def _ends_heredoc(line: str, delim: str, strip_tabs: bool, raw: bool) -> bool:
    """Whether bash reads `line` as the heredoc terminator once Python renders the
    string's escapes (none, for a `raw` string).

    A `\\n` escape starts a new line when rendered, so only the text after the last
    one counts. It must be exactly `delim`, after stripping leading tabs (or `\\t`
    escapes) for `<<-`.
    """
    last_line = line.rstrip("\n")
    if not raw:
        escapes = list(_NEWLINE_ESCAPE.finditer(last_line))
        if escapes:
            last_line = last_line[escapes[-1].end() :]
    if strip_tabs:
        last_line = re.sub(r"^\t+" if raw else r"^(?:\t|\\t)+", "", last_line)
    return last_line == delim


def _continues(line: str, scan: _LineScan, raw: bool) -> bool:
    """Whether the next line joins onto `line` (`scan` is its `_scan_shell_line`).

    In a non-`raw` string Python joins the lines itself on an odd trailing
    backslash, and renders `\\\\` as `\\`. Bash then joins them on an unpaired
    backslash before the newline, except inside single quotes or a comment.
    """
    text = line.rstrip("\n")
    n = len(text) - len(text.rstrip("\\"))
    if not raw and n % 2 == 1:
        return True
    rendered = n if raw else n // 2
    return rendered % 2 == 1 and scan.state != "'" and not scan.ends_in_comment


def _mask_heredocs(
    code: str, raw: bool = False
) -> tuple[str, tuple[tuple[str, str], ...]]:
    """Replace each heredoc body+terminator with a placeholder so shfmt can parse
    around it and nothing re-indents it.

    Heredocs are found as bash finds them: `<<` outside quotes and comments, ending
    at the line `_ends_heredoc` accepts. Their bodies start after the command line,
    which may continue over several lines, and several heredocs started on one
    command line have their bodies one after another. A `<<` with no terminator
    after it is not a heredoc (e.g. a `1<<2` shift); a truly unclosed heredoc is
    left for shfmt to reject. Snakemake strips the whole command, so the last
    non-blank line may end in blanks.

    Returns (masked_code, blocks) where blocks[i] is (token, original_block_text).
    """
    nonce = uuid.uuid4().hex
    out_lines: list[str] = []
    blocks: list[tuple[str, str]] = []
    lines = code.splitlines(keepends=True)
    last_nonblank = max((j for j, ln in enumerate(lines) if ln.strip()), default=-1)
    state: str | None = None

    def ends(j: int, delim: str, strip_tabs: bool) -> bool:
        line = lines[j].rstrip() if j == last_nonblank else lines[j]
        return _ends_heredoc(line, delim, strip_tabs, raw)

    i = 0
    while i < len(lines):
        start_state = state
        physical: list[str] = []
        while True:  # Read one command line
            line = lines[i]
            out_lines.append(line)
            physical.append(line)
            i += 1
            scan = _scan_shell_line(line, state)
            state = scan.state
            if i == len(lines) or not _continues(line, scan, raw):
                break
        # The command line as bash reads it, with each continuation removed
        command = "".join(ln.rstrip("\n")[:-1] for ln in physical[:-1]) + physical[-1]

        for pos in _scan_shell_line(command, start_state).heredoc_starts:
            m = _HEREDOC_START.match(command, pos)
            if not m:
                continue
            strip_tabs = m.group(1) == "-"
            delim = _heredoc_terminator(m.group(2))
            end = next(
                (j for j in range(i, len(lines)) if ends(j, delim, strip_tabs)),
                None,
            )
            if end is None:
                continue

            token = _HEREDOC_TOKEN_FMT.format(nonce=nonce, idx=len(blocks))
            blocks.append((token, "".join(lines[i : end + 1])))
            out_lines.append(token + "\n")
            out_lines.append(delim + "\n")
            i = end + 1

    return "".join(out_lines), tuple(blocks)


def _unmask_heredocs(code: str, blocks: tuple[tuple[str, str], ...]) -> str:
    """Restore heredoc bodies + terminators masked by _mask_heredocs.

    Each token line and the delimiter line after it are replaced, indentation
    included, so the original body and terminator come back verbatim even after
    the block indent has been added.
    """
    for token, original in blocks:
        marker = re.compile(r"[ \t]*" + re.escape(token) + r"[^\n]*\n[^\n]*\n")
        code = marker.sub(lambda _m: original, code, count=1)
    return code


def format_shell_code(
    code: str, indent: str = "", raw: bool = False, fstring: bool = False
) -> str:
    """Format shell code using shfmt and indent each line by `indent`. `raw` says
    the code is the content of a raw Python string, where `\\n` is not an escape.
    `fstring` says the code comes from a Python f-string, so arbitrary Python
    replacement fields `{...}` are masked before heredoc/brace scanning.

    Heredoc bodies, `{{...}}` escaped brace pairs and Snakemake `{var}`
    placeholders are masked as one-line tokens until after indenting, so they come
    back verbatim: shfmt never reformats them and the indent is never added inside
    them (issue #337). Heredocs are masked first so a brace token can't hide a
    heredoc start, and are restored last because a brace group may contain one.
    """
    fstring_tokens: tuple[str, ...] = ()
    fstring_originals: tuple[str, ...] = ()
    if fstring:
        code, fstring_tokens, fstring_originals = _mask_fstring_fields(code, raw)
    masked, heredoc_blocks = _mask_heredocs(code, raw)
    masked, brace_tokens, brace_originals = _mask_braces(masked)
    formatted = _invoke_shfmt(masked)
    formatted = _indent_outside_multiline_strings(formatted, indent)
    formatted = _unmask_braces(formatted, brace_tokens, brace_originals)
    formatted = _unmask_heredocs(formatted, heredoc_blocks)
    if fstring_tokens:
        formatted = _unmask_braces(formatted, fstring_tokens, fstring_originals)
    return formatted


# Matches any Python triple-quoted string literal, with or without a prefix (f, r, b,
# etc.). Uses `"{3}|'{3}` so the closing backreference \2 matches the same quote style
# without needing backslash escapes that confuse formatters inside raw strings.
_TRIPLE_QUOTE_RE = re.compile(r"""^([a-zA-Z]*)("{3}|'{3})([\s\S]*?)(\2)$""")


def _indent_outside_multiline_strings(text: str, indent: str) -> str:
    """Indent each non-blank line by `indent`, skipping lines that start inside a
    multi-line shell string literal (single/double quotes or backticks).

    shfmt does not re-indent multiline string literal bodies. This function mirrors
    that — it adds the target indent to outer command lines but leaves multiline
    string content untouched. Heredoc bodies need no handling here: they are still
    masked as one-line tokens when this runs.
    """
    out_lines: list[str] = []
    state: str | None = None

    for line in text.splitlines(keepends=True):
        # Do not indent lines starting inside a multiline string.
        should_indent = state is None
        state = _scan_shell_line(line, state).state

        if should_indent and line.strip():
            out_lines.append(indent + line)
        else:
            out_lines.append(line)

    return "".join(out_lines)


def format_python_string_literal(literal: str, target_indent: int = 0) -> str:
    """Extracts shell code from a Python string literal, formats it, and re-wraps it.

    Only multiline triple-quoted strings are formatted. Single-line strings and any
    form that doesn't match a simple triple-quote pattern are returned unchanged.
    The literal is expected to arrive from `str(parameter)` — the caller guarantees
    no leading whitespace beyond what the parser appends (handled by `rstrip` below).
    """
    # Strip trailing whitespace: the parser appends a NEWLINE token after the
    # closing triple-quote, so the literal arrives as '"""..."""\n'. The caller
    # already rstrips the result, so this is safe.
    # rstrip only for matching/processing; non-matching literals are returned verbatim.
    original = literal
    match = _TRIPLE_QUOTE_RE.fullmatch(literal.rstrip())

    if not match:
        return original  # not a triple-quoted string literal; return unchanged

    prefix = match.group(1)
    quote = match.group(2)
    content = match.group(3)

    used_indent = TAB * target_indent
    prefix_lower = prefix.lower()
    indented_content = format_shell_code(
        content,
        used_indent,
        raw="r" in prefix_lower,
        fstring="f" in prefix_lower,
    )

    # Ensure it ends with a single newline before the closing quotes
    indented_content = indented_content.rstrip("\n") + "\n"

    # Prepend a newline if the first line is indented so it drops below opening quote
    if indented_content and not indented_content.startswith("\n"):
        indented_content = "\n" + indented_content

    # Indent the closing quote
    closing_quote = f"{used_indent}{quote}"

    return f"{prefix}{quote}{indented_content}{closing_quote}"
