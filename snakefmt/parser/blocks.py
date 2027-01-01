import tokenize
from abc import ABC, abstractmethod
from collections import OrderedDict
from tokenize import TokenInfo
from typing import Mapping, Optional, TypeVar

from snakefmt.exceptions import UnsupportedSyntax
from snakefmt.parser.tokens import (
    LogicalLine,
    TokenIterator,
    extract_line_indent,
    is_op,
    line_nb,
)


class Block(ABC):
    """
    A block can be:
        a continuous python code of lines with the same indentation level.
            Also include functions, classes and decoraters (`@` lines)
        a single block identifed by keywords in
                if/elif/else / for/while / try/except/finally / with
            and all the code under it, until the next block
              of the same or lower indent level.
        a snakemake keyword block (rule, module, config, etc.)
            and all the code under it, until the next block
              of the same or lower indent level.
            (snakemake keywords should NEVER in functions or classes)
        comments between blocks
            (exclude the comment right before the indenting keyword,
              which is considered part of the block)

    Starting of blocks (file or new indent):
        the space and comments until the first indenting keyword
          are considered a block of their own.

    All other spaces are considered part of the previous block's trailing empty lines.

    Comment belongness:
        Only comments with neither empty lines between/after the next block
          nor different indent levels are considered part of the same block.
        ```python
        sth # block 1
        # comment 1 -> block 1

        # comment 2 -> block 1

        # comment 3 -> block 2
        def func(): # block 2
            pass # block 2.1
            # comment 4 -> block 2.1
        # comment 5 -> block 2

        rule example: # block 3
            input: "data.txt" # block 3.1 and 3.1.1
            # comment 6 -> block 3.1
            output: # block 3.2
                "result.txt" # block 3.2.1
                # comment 7 -> block 3.2.1
            # comment 8 -> block 3.3
        ```

    Indent of comments:
        determined by the following real code line and previous indents.

        Durning parsing tokens, when a comment token is encountered,
        its effective indent level is not directly knowable.

        principles:
        ```python
        follow_indent = indent of the following real code line
        if EOF:
            follow_indent = 0
        rule 1 (always):
            indent of comments >= follow_indent
        rule 2 (if follow_indent < self.indents[-1]):
            indent of comments = epsilon + max(
                i for i in self.indents if i <= comment_indent
            )
        ```
    """

    __slots__ = (
        "deindent_level",
        "head_lines",
        "body_blocks",
        "tail_noncoding",
        "source",
    )
    subautomata: Mapping[str, "type[ColonBlock]"] = {}
    deprecated: Mapping[str, str] = {}

    def __init__(
        self,
        deindent_level: int,
        tokens: TokenIterator,
        lines: list[LogicalLine] | None = None,
    ):
        self.deindent_level = deindent_level
        self.head_lines = [] if lines is None else lines
        self.body_blocks: list[Block] = []
        self.tail_noncoding: list[TokenInfo] = []
        self.source = tokens.source
        self.consume(tokens)

    def extend_tail_noncoding(self, tokens: list[TokenInfo]):
        self.tail_noncoding.extend(tokens)

    @abstractmethod
    def consume(self, tokens: TokenIterator) -> None:
        """extract blocks, logical lines and comments from tokens.
        Should return when the block is ended by DEDENT or ENDMARKER,
        and push back them as well as the comments.
        """

    def recognize(self, token: TokenInfo):
        """Whether the block can be recognized by the first token of its head lines"""
        if token.type == tokenize.NAME:
            if token.string in self.subautomata:
                return self.subautomata[token.string]
            if token.string in self.deprecated:
                raise UnsupportedSyntax(
                    f"Keyword {token.string!r} is deprecated, "
                    f"{self.deprecated[token.string]!r}."
                )

    def consume_subblocks(self, tokens: TokenIterator, ender_subblock=False):
        """Split all lines of same indent into plain Python blocks and indent blocks,
        until the end of file or DEDENT out.

        - select subautomata to consume indent blocks
        - denext_by_indent when DEDENT out

        Used in Snakefile and SnakemakeDirectiveBlock, to consume their body blocks.
        """
        deindent_level = self.deindent_level + int(ender_subblock)
        blocks: list[Block] = []

        plain_python_lines: list[LogicalLine] = []
        tail_noncoding: list[TokenInfo] = []
        indent_str = "[TBD]"

        def append_sub(block_type: type[ColonBlock], header_lines: list[LogicalLine]):
            if plain_python_lines:
                blocks.append(
                    PythonBlock(deindent_level, tokens, list(plain_python_lines))
                )
                plain_python_lines.clear()
            blocks.append(block_type(deindent_level, tokens, header_lines))

        while True:
            line = tokens.next_new_line()
            if line.deindelta > 0 and indent_str != "[TBD]":
                tokens.denext(*reversed(list(line.iter)))
                if not plain_python_lines:
                    token = line.body[0] if line.body else line.end
                    raise UnsupportedSyntax(
                        f"{line_nb(token)}Unexpected indent without content"
                    )
                header_line = plain_python_lines.pop()
                append_sub(UnknownIndentBlock, [header_line])
                continue
            elif line.deindelta < 0:
                if indent_str == "[TBD]":
                    # The block has no body at all; let its owner report it
                    # (e.g. `rule a:` with no directive).
                    tokens.denext(*reversed(list(line.iter)))
                    break
                tail_noncoding = tokens.denext_by_indent(line, indent_str, 1)
                break
            elif line.end.type == tokenize.ENDMARKER:
                plain_python_lines.append(
                    LogicalLine(line.head_noncoding, [], [], line.end)
                )
                blocks.append(PythonBlock(deindent_level, tokens, plain_python_lines))
                plain_python_lines = []
                break
            else:
                if indent_str == "[TBD]":
                    if not line.body:
                        raise UnsupportedSyntax(
                            f"{line_nb(line.end)}Unexpected empty line "
                            "at the beginning of a block"
                        )
                    indent_str = extract_line_indent(line.body[0].line)
                if block := self.recognize(line.body[0]):
                    if block.soft and not line.endswith_colon:
                        plain_python_lines.append(line)
                    else:
                        append_sub(block, [line])
                elif line.body[0].string == "@":
                    headers: list[LogicalLine] = []
                    while line.body and line.body[0].string == "@":
                        headers.append(line)
                        line = tokens.next_new_line()
                        if line.body and line.deindents:
                            # Going on would end this scope too early and drop
                            # the code after the decorated block
                            raise UnsupportedSyntax(
                                f"{line_nb(line.body[0])}Unexpected indentation "
                                "change after a decorator"
                            )
                    block = None
                    if line.body and line.end.type != tokenize.ENDMARKER:
                        block = self.recognize(line.body[0])
                    if block is not None and block.allow_decorate:
                        headers.append(line)
                        append_sub(block, headers)
                    else:
                        # Only decorators on callable objects are valid.
                        # Snakemake block will be converted to callable infact,
                        # so let it go.
                        # Anything else, including if/else statements, is invalid;
                        # leave it to Black so it reports the proper error.
                        plain_python_lines.extend(headers)
                        tokens.denext(*reversed(list(line.iter)))
                else:
                    plain_python_lines.append(line)
        if plain_python_lines:
            blocks.append(PythonBlock(deindent_level, tokens, plain_python_lines))
        if tail_noncoding:
            if not blocks:
                raise UnsupportedSyntax(
                    f"{line_nb(tail_noncoding[0])}Unexpected trailing content"
                )
            blocks[-1].extend_tail_noncoding(tail_noncoding)
        return blocks

    @property
    def start_token(self) -> TokenInfo | None:
        for line in self.head_lines:
            if line.body:
                return line.body[0]
        for block in self.body_blocks:
            token = block.start_token
            if token:
                return token
        return None

    @property
    def indent_str(self) -> str:
        "tell the raw indent of the block"
        if self.start_token is None:
            raise RuntimeError("start_token should be set after consume()")
        return self.start_token.line[: self.start_token.start[1]]

    @property
    def head_linestrs(self):
        for line in self.head_lines:
            yield from self.source.lines(line.iter)

    @property
    def full_linestrs(self):
        """All source lines belonging to this block."""
        yield from self.head_linestrs
        for block in self.body_blocks:
            yield from block.full_linestrs
        yield from self.source.lines(self.tail_noncoding)


class PythonBlock(Block):
    """Hold `head_lines` and `tail_noncoding`, no `body_blocks`"""

    def consume(self, tokens):
        "Do nothing, win"


class ColonBlock(Block):
    """
    Hold `head_lines`, `body_blocks`, `tail_noncoding` for:
        "`subautomata` ...`:` [COMMENT]" <- headlines
            `line`                       <- body_blocks[0]
            [...]                        <- body_blocks[1:]
    or
        "`subautomata` ...`:` `inline`"  <- headlines
        body_blocks is empty
    """

    @classmethod
    def _keyword(cls):
        return cls.__name__.lower()

    @property
    def keyword(self) -> str:
        """Keyword identifying this block, e.g. ``rule`` or ``input``."""
        return self._keyword()

    allow_decorate = False
    soft = False
    """Python soft keywords are only blocks when their head line ends with `:`."""

    def split_colon_line(self):
        """Split the colon line into two parts:
        - lines before the colon
        - token iterator starting from the colon token (inclusive)
        """
        token_iter = TokenIterator(
            "", iter(self.colon_line.body + [self.colon_line.end]), self.source
        )
        last_line_tokens = []
        while True:
            component = token_iter.next_component()
            if len(component) == 1 and is_op(":", *component):
                break
            last_line_tokens.extend(component)
        (colon_token,) = component
        prior = self.source.lines(last_line_tokens)
        colon_prefix = colon_token.line[: colon_token.start[1]]
        if last_line_tokens and last_line_tokens[-1].end[0] == colon_token.start[0]:
            prior[-1] = colon_prefix
        else:
            prior.append(colon_prefix)
        token_iter.denext(colon_token)
        return prior, token_iter

    @property
    def colon_line(self):
        if not self.head_lines:
            raise RuntimeError("ColonBlock should have head lines")
        return self.head_lines[-1]

    def consume(self, tokens):
        """Consume tokens until the end of the block head line (the line with `:`)"""
        if self.colon_line.endswith_colon:
            self.consume_body(tokens)
        # else: single line indent such as `else: pass` or `except: pass`

    @abstractmethod
    def consume_body(self, tokens: TokenIterator) -> None:
        """Consume tokens until the end of the block body (the next DEDENT)
        The syntax will be validated by the subautomata, if any.
        """


def init_block_register():
    T = TypeVar("T", bound=ColonBlock)

    def register_block(name: Optional[str] = None):
        def decorator(type_: type[T]) -> type[T]:
            keyword = name or type_._keyword()
            namespace[keyword] = type_
            return type_

        return decorator

    namespace: OrderedDict[str, type[ColonBlock]] = OrderedDict()
    return namespace, register_block


class ColonPythonBlock(ColonBlock):
    """Refused to consume body blocks.
    Treat the body as plain Python code, until the next DEDENT"""

    def consume_body(self, tokens):
        lines, tail_noncoding = tokens.next_block()
        codes = PythonBlock(self.deindent_level + 1, tokens, lines)
        codes.extend_tail_noncoding(tail_noncoding)
        self.body_blocks.append(codes)


class UnknownIndentBlock(ColonPythonBlock):
    """Although I cannot imadge why an INDENT occurs
    without the control of known colon keywords,
    but just in case, I will treat the indented content as plain Python.
    """
