import tokenize
from dataclasses import replace
from functools import singledispatch
from typing import Iterable

from snakefmt.config import Mode
from snakefmt.exceptions import UnsupportedSyntax
from snakefmt.formatter import black
from snakefmt.formatter.indent import TAB, deindent_lines
from snakefmt.formatter.shell import format_python_string_literal
from snakefmt.formatter.state import FormatState
from snakefmt.logging import Warnings
from snakefmt.parser.blocks import Block, PythonBlock
from snakefmt.parser.grammar import Module, Rule, UseRule
from snakefmt.parser.snakemake_blocks import (
    Argument,
    PythonArgumentsBlock,
    SnakemakeArgumentsBlock,
    SnakemakeBlock,
    SnakemakeDirectiveBlock,
    SnakemakeExecutableBlock,
    SnakemakeIdentifiersBlock,
    SnakemakeInlineArgumentBlock,
)
from snakefmt.parser.tokens import (
    TokenIterator,
    effective,
    is_fstring_start,
    is_op,
    line_nb,
    splitlines,
    tokenize_text,
)


@singledispatch
def format_block(block: Block, mode: Mode, state: FormatState) -> str:
    """Format a whole block to source text (was `Block.formatted`)."""
    raise NotImplementedError(f"No formatter for {type(block).__name__}")


def _strip_trailing_blank_lines(lines: Iterable[str]):
    """Drop trailing blank lines that belong to the separator before the next block."""
    result = list(lines)
    while result and not result[-1].strip():
        result.pop()
    return result


def _deindent_lines(block: Block):
    """Use four-space indentation throughout.

    Black rejects a mix of the synthetic prefix's spaces and tabs from the source.
    Trailing blank lines belong to the separator before the next block; leave
    them to the outer formatter so repeated runs do not accumulate them.
    """
    lines = _strip_trailing_blank_lines(block.full_linestrs)
    if block.start_token is None:
        return "".join(lines)
    return "".join(deindent_lines(block.indent_str, block.deindent_level, lines))


@format_block.register
def _(block: PythonBlock, mode: Mode, state: FormatState) -> str:
    raw = _deindent_lines(block)
    if not raw.strip():
        return ""
    return black.format_python(
        raw, mode, block.deindent_level, start_token=block.start_token
    )


@format_block.register
def _(block: SnakemakeBlock, mode: Mode, state: FormatState) -> str:
    formatted_prior = format_head(block, mode)
    formatted_body = format_body(block, mode, state)
    return "".join([*formatted_prior, formatted_body])


def _found_skip(tokens: Iterable[tokenize.TokenInfo]):
    return any(
        token.type == tokenize.COMMENT and FormatState.found_skip(token.string)
        for token in tokens
    )


def _found_inline_skip(tokens: Iterable[tokenize.TokenInfo]):
    return any(
        token.type == tokenize.COMMENT
        and FormatState.found_skip(token.string)
        and token.line[: token.start[1]].strip()
        for token in tokens
    )


@singledispatch
def format_head(block: SnakemakeBlock, mode: Mode) -> tuple[str, str]:
    """Format the head line, up to and including the colon.

    Parameters (inline included) live in `body_blocks`, so no post-colon
    tokens are returned; a trailing comment on the colon line is kept here.
    """
    indent = TAB * block.deindent_level
    if _found_skip(block.colon_line.body):
        raw_head = "".join(block.head_source_linestrs())
        return indent + raw_head.lstrip(), ""
    prior_colon, post_colon = block.split_colon_line()
    head = "".join(prior_colon).replace("\\\n", "")
    if "\n" in head:
        raise UnsupportedSyntax("Snakemake keywords should be in one line")
    components = head.strip().split()
    formatted_head = indent + " ".join(components) + ":"
    head_comment = "\n"
    if block.colon_line.endswith_colon:
        # only a single line comment or empty is possible here, add directly
        next(post_colon)
        post = block.source.span(post_colon.rest)
        if post:
            head_comment = black.format_python(post, mode, partial="#")
    return formatted_head, head_comment


@singledispatch
def format_body(block: SnakemakeBlock, mode: Mode, state: FormatState) -> str:
    """SnakemakeBlock specific, format components after colon
    including those after the colon in the head line and in the indent body blocks.
    """
    raise NotImplementedError(f"No body formatter for {type(block).__name__}")


def _format_arguments_body(
    block: SnakemakeArgumentsBlock, mode: Mode, state: FormatState
) -> str:
    """Format the parameters, positional before keyword, one per line."""
    if _found_skip(block.colon_line.body):
        return _deindent_lines(block.argument)
    if any(i.string.strip() for i in block.argument.tail_noncoding):
        Warnings.block_comment_below(block.keyword, block.colon_line.body[0].start[0])
    formatted = format_post_colon(
        block.argument, mode, block.deindent_level, block.trailing_comma
    )
    return _drop_trailing_lone_comma(formatted)


def _drop_trailing_lone_comma(formatted: str) -> str:
    """Drop a redundant trailing comma that Black left on its own line.

    When a parameter line has `# fmt: skip`, Black must not touch that line, so
    a missing trailing comma is placed on the next line. If it is the last
    parameter, that comma is optional and only looks like a stray line.
    """
    comma = formatted.rfind(",")
    if comma > 0:
        newline = formatted.rfind("\n", 0, comma)
        if newline >= 0 and formatted[newline:].strip() == ",":
            return formatted[: newline + 1]
    return formatted


format_body.register(_format_arguments_body)


@format_block.register
def _(block: SnakemakeInlineArgumentBlock, mode: Mode, state: FormatState) -> str:
    """Keep a single-parameter directive on one line when possible.

    - comment between keyword and parameter is moved above:
        ```
        threads:  # moved above
            4
        ```
        becomes
        ```
        # moved above
        threads: 4
        ```

    - comment after the parameter kept no matter the length:
        ```
        threads:
            4  # a very loooooooooooooooooog comment
        ```
        becomes
        ```
        threads: 4  # a very loooooooooooooooooog comment
        ```

    - If the value cannot fit on one line, it stays on its own indented lines:
        ```
        threads:
            lambda wildcards: a_very_long_expression_(
                wildcards, _that_will_not_fit_on_one_line
            )
        ```
    """

    head_code, head_comment = format_head(block, mode)
    formatted_body = format_body(block, mode, state)
    argument_tokens = [*block.argument.iter, *block.argument.tail_noncoding]
    if _found_inline_skip(argument_tokens) or _has_fmt_stop(argument_tokens) == "off":
        # Avoid collapsing or relocating a skipped body line into the head line.
        return head_code + head_comment + formatted_body
    relocated: list[str] = []
    if not head_comment:  # FormatState.found_skip
        return head_code + head_comment + formatted_body
    if head_comment.strip():
        relocated.append(head_comment.strip())
    value_line = ""
    for line in splitlines(formatted_body):
        line = line.strip()
        if not value_line and line.startswith("#"):
            relocated.append(line)
        else:
            if value_line:
                return head_code + head_comment + formatted_body
            value_line = line
    if relocated:
        Warnings.comment_relocation(block.keyword, block.colon_line.body[0].start[0])
    indent = TAB * block.deindent_level
    comments = "".join(f"{indent}{comment}\n" for comment in relocated)
    return f"{comments}{head_code} {value_line}\n"


@format_body.register
def _(block: SnakemakeExecutableBlock, mode: Mode, state: FormatState) -> str:
    if len(block.body_blocks) != 1 or not isinstance(block.body_blocks[0], PythonBlock):
        token = block.start_token
        raise UnsupportedSyntax(
            f"{line_nb(token)}Unexpected body block type in "
            f"{block.keyword} definition"
        )
    return format_block(block.body_blocks[0], mode, state)


@format_body.register
def _(block: SnakemakeDirectiveBlock, mode: Mode, state: FormatState) -> str:
    """Sort directives in the order of subautomata,
    and format them together with the head line.
    """
    formatted: list[str] = []
    directives: dict[str, list[str]] = {}
    seen_keywords: set[str] = set()
    tail_noncoding: list[str] = []
    indent = TAB * (block.deindent_level + 1)
    order = state.module_order if isinstance(block, Module) else state.rule_order
    if state.sort_directives is False:
        # Sorting disabled by an enclosing scope must not be re-enabled
        # by a plain `# fmt: on` inside this body.
        state = state._replace(sort_directives=None)
    for index, sub in enumerate(block.body_blocks):
        # `# fmt: off[next]` only applies to the directive that follows it; a
        # pending directive from the previous iteration must not leak further.
        state = state.consume_skip_next()
        if tail_noncoding:
            raise UnsupportedSyntax("Unexpected comments before a directive body")
        if isinstance(sub, PythonBlock):
            formatted.append(format_block(sub, mode, state))
            for line in sub.head_linestrs:
                state = state.update(line.lstrip())
            continue
        if not isinstance(sub, SnakemakeBlock):
            token = sub.start_token or block.start_token
            raise UnsupportedSyntax(
                f"{line_nb(token)}Unexpected block type in " "snakemake keyword block"
            )
        keyword = sub.start_token.string
        if keyword in seen_keywords:
            Warnings.duplicate_directive(keyword, sub.colon_line.body[0].start[0])
        else:
            seen_keywords.add(keyword)
        noncoding = sub.source.lines(sub.colon_line.head_noncoding)
        directive = ""
        for line in noncoding:  # here noncoding is already formated
            linelstrip = line.lstrip()
            last_sort_off = state.sort_directives
            if linelstrip:
                # only non-empty lines are formattable
                if state.found_skip(linelstrip) or state.not_format:
                    directive += deindent_lines(
                        sub.indent_str, block.deindent_level + 1, [line]
                    )[0]
                else:
                    directive += indent + black.format_python(linelstrip, mode, 0)
                state = state.update(linelstrip)
            if state.not_format:
                if directives:
                    formatted.extend(
                        sort_directives(directives, order, block.subautomata)
                    )
                if directive:
                    formatted.append(directive)
                    directive = ""
                if not linelstrip:
                    formatted.extend(
                        deindent_lines(sub.indent_str, block.deindent_level + 1, [line])
                    )
            elif not state.sort_directives:
                if directives:
                    formatted.extend(
                        sort_directives(directives, order, block.subautomata)
                    )
                if directive:
                    formatted.append(directive)
                    directive = ""
            elif not last_sort_off:
                # state.sort_directives switched on, this comment is
                #  actually `# fmt: on[sort]` directive,
                # so split from next directive
                formatted.append(directive)
                directive = ""
        if state.not_format:
            formatted.extend(
                deindent_lines(
                    sub.indent_str,
                    block.deindent_level + 1,
                    _strip_trailing_blank_lines(sub.raw_source_linestrs()),
                )
            )
        else:
            directive += format_block(sub, mode, state)
            if state.sort_directives:
                directives.setdefault(keyword, []).append(directive)
            else:
                if directives:
                    raise UnsupportedSyntax(
                        "Directives were already flushed once fmt: off[sort]"
                    )
                formatted.append(directive)
        if sub.tail_noncoding:
            tail_noncoding = sub.source.lines(sub.tail_noncoding)
        # no `\n` between
    if directives:
        formatted.extend(sort_directives(directives, order, block.subautomata))
    if tail_noncoding:
        tail_noncoding = [i.lstrip().rstrip("\n") for i in tail_noncoding]
        formatted.extend(f"{indent}{i}\n" for i in tail_noncoding if i)
    return "".join(formatted)


def sort_directives(
    directives: dict[str, list[str]],
    order: Iterable[str] = (),
    default: Iterable[str] = (),
) -> Iterable[str]:
    """Yield the directives sorted by `order`. Clears `directives`."""
    for keyword in order:
        if keyword in directives:
            yield from directives.pop(keyword)
    if directives:
        for keyword in default:
            if keyword in directives:
                yield from directives.pop(keyword)
    if directives:
        raise UnsupportedSyntax(f"Unknown directives: {', '.join(directives)}")


@format_head.register
def _(block: UseRule, mode: Mode):
    """Allow:
    use rule * from other_workflow exclude ruleC as other_*
    use rule * from other_workflow exclude ruleC
    use rule * from other_workflow as other_*
    use rule * from other_workflow
    use rule a, b from other_workflow

    Comma-separated rule names and excludes are always rendered as `a, b`.
    """
    indent = TAB * block.deindent_level
    if _found_skip(block.colon_line.body):
        raw_head = "".join(block.head_source_linestrs())
        return indent + raw_head.lstrip(), ""
    head = indent + "use rule " + ", ".join(block.whitelist)
    if block.module:
        head += " from " + block.module
        if block.exclude:
            head += " exclude " + ", ".join(block.exclude)
    if block.rename:
        head += " as " + block.rename
    if block.body_blocks:
        head += " with:"
    source_line = block.source.span(block.colon_line.body)
    comment_index = source_line.find("#")
    if comment_index >= 0:
        head_comment = black.format_python(
            source_line[comment_index:], mode, partial="#"
        )
    else:
        head_comment = "\n"
    return head, head_comment


@format_body.register
def _(block: Rule.Shell, mode: Mode, state: FormatState) -> str:
    """Format the body, then (if enabled) reformat its lone string
    literal as shell code with `shfmt`.

    Going through the normal body formatting first keeps surrounding
    comments/blank lines and the trailing-comma handling; only the
    literal itself is then swapped for its `shfmt`'ed form.
    """
    if _found_skip(block.colon_line.body):
        return _deindent_lines(block.argument)
    formatted = _format_arguments_body(block, mode, state)
    argument_tokens = [*block.argument.iter, *block.argument.tail_noncoding]
    if (
        not state.format_shell
        or _found_skip(argument_tokens)
        or _has_fmt_stop(argument_tokens) == "off"
    ):
        return formatted
    tokens = TokenIterator.from_text("", formatted)
    while True:
        try:
            component = tokens.next_component()
        except UnsupportedSyntax:
            return formatted
        if not (
            len(component) == 1
            and component[0].type == tokenize.STRING
            or is_fstring_start(component[0])
        ):
            if any(effective(token) for token in component):
                return formatted
            # Comment, newline, indent or other non-coding token.
            continue
        if any(effective(token) for token in tokens.rest):
            return formatted

        start = _token_offset(formatted, component[0].start)
        end = _token_offset(formatted, component[-1].end)
        shell_formatted = format_python_string_literal(
            formatted[start:end], block.deindent_level + 1
        )
        return formatted[:start] + shell_formatted + formatted[end:]


def _token_offset(text: str, position: tuple[int, int]) -> int:
    """Character offset of a tokenize ``(line, column)`` position in ``text``."""
    line, column = position
    offset = 0
    for _ in range(line - 1):
        offset = text.find("\n", offset) + 1
    return offset + column


def _mask_identifiers(text: str):
    """Replace every NAME token with same-length underscores.

    `ruleorder` and `localrules` accept names that are Python keywords, which
    Black cannot parse. Equal-length placeholders keep the source columns (and
    therefore Black's line-breaking decisions) unchanged.

    Returns the masked text and the original names in source order.
    """
    names: list[str] = []
    for token in tokenize_text(text):
        if token.type == tokenize.NAME:
            offset = _token_offset(text, token.start)
            text = (
                text[:offset]
                + "_" * len(token.string)
                + text[offset + len(token.string) :]
            )
            names.append(token.string)
    return text, names


def _restore_identifiers(text: str, names: list[str]):
    """Restore names masked by `_mask_identifiers`, in source order."""
    tokens = [token for token in tokenize_text(text) if token.type == tokenize.NAME]
    if len(tokens) != len(names):
        raise RuntimeError(
            "Identifier masking changed the number of NAME tokens: "
            f"{len(names)} -> {len(tokens)}"
        )
    if any(len(token.string) != len(name) for token, name in zip(tokens, names)):
        raise RuntimeError("Identifier masking changed a NAME token length")
    for token, name in zip(tokens, names):
        offset = _token_offset(text, token.start)
        text = text[:offset] + name + text[offset + len(token.string) :]
    return text


def _check_trailing_comma(text: str) -> bool:
    """Whether the last effective token of the text is a comma."""
    tokens = list(tokenize_text(text))
    last = next(token for token in reversed(tokens) if effective(token))
    return is_op(",", last)


def _format_parameters_with_fmt_off(
    block: PythonArgumentsBlock, deindent_level: int, first: tokenize.TokenInfo
):
    param_indent = TAB * (deindent_level + 1)
    lines = block.source.lines([*block.iter, *block.tail_noncoding])
    if block.post_colon and lines:
        lines[0] = lines[0][first.start[1] :]
    if block.start_token is not None:
        old_indent = block.indent_str
        if old_indent and old_indent != param_indent:
            lines = deindent_lines(old_indent, deindent_level + 1, lines)
    if lines and not lines[0].startswith(param_indent):
        lines[0] = param_indent + lines[0].lstrip(" \t")
    return "".join(lines).rstrip("\n")


def format_post_colon(
    block: PythonArgumentsBlock, mode: Mode, deindent_level: int, trailing_comma=True
) -> str:
    """If there is indent after the colon line,
    even if expressions exist in that line,
    indent body should be formatted as part of the cotent:
        input: balabal,  # <- expression after the colon
            balabal2     # <- indent body, should format as part of the content
    to:
        input:
            balabal,
            balabal2,

    Morover, the original snakefmt allow sort positional arguments
      before keyword arguments. Here need check, too

    Input:
        body_blocks: indent body blocks,
                e.g. the block of `balabal2` in the above example
    """
    first = next(block.iter, None)
    if first is None:
        return ""
    lines: dict[int, str] = {}
    for token in block.post_colon:
        for row, text in zip(
            range(token.start[0], token.end[0] + 1), splitlines(token.line)
        ):
            lines.setdefault(row, text)
    for line in block.head_lines:
        for token in line.iter:
            for row, text in zip(
                range(token.start[0], token.end[0] + 1), splitlines(token.line)
            ):
                lines.setdefault(row, text)

    def source(start: tuple[int, int], end: tuple[int, int]) -> str:
        """The block source text between two (line, col) positions, half-open."""
        if start[0] == end[0]:
            return lines.get(start[0], "\n")[start[1] : end[1]]
        text = lines.get(start[0], "\n")[start[1] :]
        for row in range(start[0] + 1, end[0]):
            text += lines.get(row, "\n")
        text += lines.get(end[0], "\n")[: end[1]]
        return text

    # Collect, in source order, everything between the previous parameter's
    # end and this one's end (so nothing in between is lost).
    start = first.start
    last = block.head_lines[-1].end if block.head_lines else block.post_colon[-1]
    params = [param for param in block.params if param.tokens]
    # The comment after the last parameter, only when not trailing_comma
    trailing_comment = ""
    parts: list[str] = []
    tail_noncoding = "".join(block.source.lines(block.tail_noncoding))
    tokens = [*block.iter, *block.tail_noncoding]
    fmt_stop = _has_fmt_stop(tokens)
    if fmt_stop:
        parts.append(_format_parameters_with_fmt_off(block, deindent_level, first))
        start = last.end
        tail_noncoding = ""
    elif trailing_comma or len(params) > 1:
        param_indent = TAB * (deindent_level + 1)
        skipped_rows = {
            token.start[0]
            for token in tokens
            if token.type == tokenize.COMMENT and FormatState.found_skip(token.string)
        }
        last_row = -1
        slices: list[tuple[Argument, str, str, bool]] = []
        for param, next_param in zip(params, [*params[1:], None]):
            end = param.tokens[-1].end
            body = source(start, end)
            # Same-line trailing comments belong to this parameter, while
            # standalone comments belong to the parameter that follows them.
            if next_param is None:
                boundary = last.end
            elif next_param.tokens[0].start[0] > end[0]:
                boundary = (end[0] + 1, 0)
            else:
                boundary = end
            tail = source(end, boundary)
            row = param.tokens[0].start[0]
            if slices and row in skipped_rows and last_row == row:
                slices[-1] = slices[-1][0], slices[-1][1] + body, tail, param.has_comma
            else:
                if body and not body.startswith(("\n", "\r")):
                    body = param_indent + body.lstrip(" \t")
                slices.append((param, body, tail, param.has_comma))
            last_row = end[0]
            start = boundary
        # positional (unnamed) before keyword
        slices.sort(key=lambda param_slice: param_slice[0].is_keyword)
        for _, body, tail, has_comma in slices:
            text = body + tail
            if not has_comma:
                if not text.endswith("\n"):
                    text += "\n"
                text += f"{param_indent},\n"
            if not text.endswith("\n"):
                text += "\n"
            parts.append(text)
        if slices and not has_comma and FormatState.found_skip(tail):
            parts[-1] = parts[-1].removesuffix(",\n")
    else:
        if _found_inline_skip(tokens):
            # The only param is fmt skipped, so short circuit and keep it as-is.
            return _format_parameters_with_fmt_off(block, deindent_level, first) + "\n"
        param_str = ""
        if params:
            value_end = params[0].tokens[-1].end
            param_str = source(start, value_end)
            start = value_end
            for candidate in block.iter:
                if (
                    candidate.start[0] == value_end[0]
                    and candidate.type == tokenize.COMMENT
                ):
                    # start is from param in block.params
                    # which is either NL or effective (Argument._munch)
                    # if is NL, cut, else must before the comment.
                    cut = candidate.start[1] - start[1]
                    if cut < 0:
                        param_str = param_str[:cut]
                    start = candidate.end
                    trailing_comment = candidate.string
                    break
        parts.append(param_str.rstrip(","))
    parts.append(source(start, last.end))
    defer_tail = bool(trailing_comment and tail_noncoding.strip())
    formatable = "".join(parts) + ("" if defer_tail else tail_noncoding)
    if isinstance(block, SnakemakeIdentifiersBlock):
        formatable, masked_names = _mask_identifiers(formatable)
    else:
        masked_names = None
    if not mode.magic_trailing_comma:
        # Let Black remove nested trailing commas with the user's mode, then
        # add the outer trailing comma back so the parameter list still splits.
        normalized = black.format_python(formatable, mode, 0, partial="(")
        if trailing_comma and not _check_trailing_comma(normalized):
            normalized += "\n,"
        formatable = normalized + "\n"
    # Directives always keep one parameter per line, even when the user enables
    # Black's skip-magic-trailing-comma option.
    parameter_mode = replace(mode, magic_trailing_comma=True)
    formatted = black.format_python(
        formatable,
        parameter_mode,
        deindent_level,
        partial="(",
        start_token=first,
    )
    if masked_names is not None:
        formatted = _restore_identifiers(formatted, masked_names)
    if trailing_comment:
        formatted = formatted.rstrip("\n") + "  " + trailing_comment + "\n"
    if defer_tail:
        formatted += black.format_python(
            tail_noncoding, parameter_mode, deindent_level, partial="("
        )
    return formatted


def _has_fmt_stop(tokens: Iterable[tokenize.TokenInfo]):
    seen_effective = False
    fmt_stop = None
    for token in tokens:
        if effective(token):
            seen_effective = True
        elif token.type == tokenize.COMMENT:
            if token.line[: token.start[1]].strip():
                continue  # inline
            if FormatState.found_off(token.string):
                return "off"
            if FormatState.found_skip(token.string):
                if not seen_effective:
                    # no previous param to attach to
                    return "off"
                fmt_stop = "skip"
    return fmt_stop
