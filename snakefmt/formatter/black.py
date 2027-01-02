import re
import tokenize
from tokenize import TokenInfo
from typing import Literal, Sequence

import black.parsing

from snakefmt.config import Mode
from snakefmt.exceptions import InvalidPython
from snakefmt.formatter.indent import TAB
from snakefmt.formatter.state import FormatState
from snakefmt.parser.tokens import extract_line_indent, splitlines, tokenize_text


def _contains_comment(text: str) -> bool:
    """Whether ``text`` contains a comment token (not merely a ``#`` in a string)."""
    try:
        tokens = tokenize_text(text)
        return any(token.type == tokenize.COMMENT for token in tokens)
    except (tokenize.TokenError, IndentationError):
        return False


def _blank_rows_after_skip(text: str) -> list[list[int]]:
    """The rows of the blank lines in brackets that follow each `# fmt: skip`."""
    found: list[list[int]] = []
    after_skip = False
    depth = -1  # do not count the brackets added below
    # The added brackets keep the tokenizer from checking the indentation
    for token in tokenize_text(f"(\n{text}\n)"):
        if token.type == tokenize.COMMENT:
            after_skip = FormatState.found_skip(token.string)
            if after_skip:
                found.append([])
        elif token.type != tokenize.NL:
            after_skip = False
            if token.type == tokenize.OP:
                depth += (token.string in "([{") - (token.string in ")]}")
        elif after_skip and depth > 0 and not token.line.strip():
            found[-1].append(token.start[0] - 1)
    return found


def _drop_blank_lines_added_after_skip(before: str, after: str) -> str:
    """Black 26.12.0 adds two blank lines after some `# fmt: skip` lines in
    brackets on every run (https://github.com/psf/black/pull/5808).
    """
    if "skip" not in after:
        return after
    added = {
        row
        for old, new in zip(
            _blank_rows_after_skip(before), _blank_rows_after_skip(after)
        )
        for row in new[len(old) :]
    }
    lines = splitlines(after)
    return "".join(line for row, line in enumerate(lines, 1) if row not in added)


def format_python(
    raw: str,
    mode: Mode,
    indent=0,
    partial: Literal["", ":", "(", "#"] = "",
    start_token: TokenInfo | None = None,
    line_map: Sequence[int | None] | None = None,
) -> str:
    """Format a string using Black formatter.

    if indent:
        prefix = make series of `{' ' * i}if 1:\n` to increase indent level
        format(prefix + string)
        remove first `indent` lines
    if partial == ":":
        safe_indent = longest(prefix spacing)
        format(string + f"\n{safe_indent} pass")
        remove the last line
    if partial == "(":
        format("f(" + string + ")")
        if string.startswith("f(\n"):
            remove the first line and the last line
        else:
            remove first three characters and the last character
    """
    prefix = ""
    for i in range(indent):
        # The comment prevents Black from collapsing a one-statement body
        # (notably `...`) onto the synthetic `def` line.
        prefix += " " * i + "def a():  #\n"
    if partial == ":":
        # for block such as if/else/...
        safe_indent = max(extract_line_indent(line) for line in splitlines(raw))
        string = raw + f"{safe_indent} pass"
    elif partial == "(":
        # Tb() effects equals to a entire new indent
        string = " " * indent + "Tb(\n" + raw + "\n)"
    elif partial == "#":
        string = "if 1:" + "".join(raw).rstrip("\n") + "\n   ..."
    else:
        string = raw
    source = prefix + string
    try:
        fmted = black.format_str(source, mode=mode)
    except black.parsing.InvalidInput as e:
        err_msg = str(e)
        # Not clear whether all Black errors start with 'Cannot parse' - it seems to
        # in the tests I ran. Black >= 26.10 writes it in lowercase and puts the
        # offending source line and a caret on the lines after the line number.
        # Anchored to the start: Black's "INTERNAL ERROR: ... produced invalid
        # code" also contains "cannot parse", but its line number points into
        # Black's own output, not into the code we gave it.
        match = re.match(
            r"(cannot parse.*?:\s*)(?P<line>\d+)(.*)",
            str(e),
            flags=re.IGNORECASE | re.DOTALL,
        )
        mapped = None
        if match:
            # `line_map` starts after the `def a():` lines added for the indent
            line = int(match.group("line")) - indent
            if line_map is not None:
                if 0 < line <= len(line_map):
                    mapped = line_map[line - 1]
                elif line == len(line_map) + 1:
                    # Black reports EOF one line past the last line.
                    for index in range(len(line_map) - 1, -1, -1):
                        line_index = line_map[index]
                        if line_index is not None:
                            mapped = line_index + (line - index - 1)
                            break
            if mapped is None and start_token is not None:
                mapped = start_token.start[0]
            if mapped is not None:
                err_msg = match.group(1) + str(mapped) + match.group(3)
        if mapped is not None:
            err_msg += "\n\n(Note reported line number may be an approximation)"
        else:
            err_msg += (
                "\n\n(Note reported line number may be an approximation, as"
                " snakefmt could not determine the true line number)"
            )
        err_msg = f"Black error:\n```\n{str(err_msg)}\n```\n"
        raise InvalidPython(err_msg) from None
    fmted = _drop_blank_lines_added_after_skip(source, fmted)
    if indent:
        fix = fmted.split("\n", indent)[-1]
    else:
        fix = fmted
    if partial == ":":
        fix = fix.rstrip().rsplit("\n", 1)[0] + "\n"
    elif partial == "(":
        fix = fix.strip()
        if fix.startswith("Tb(\n"):
            fix = fix.split("\n", 1)[1].rsplit("\n", 1)[0] + "\n"
        elif not _contains_comment(fix):  # safe to unpack function
            if fix == "Tb()":
                fix = ""
            else:
                fix = TAB * (indent + 1) + fix[3:-1] + "\n"
        else:
            fix = (
                format_python(raw + "\n#", mode, indent, partial).rsplit("\n", 2)[0]
                + "\n"
            )
    elif partial == "#":
        fake_fmt = fix.strip()
        fix = fake_fmt.split(":", 1)[1].rsplit("\n", 1)[0] + "\n"
    return fix
