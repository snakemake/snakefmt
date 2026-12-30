import tokenize
from tokenize import TokenInfo
from typing import Iterable

from snakefmt.exceptions import (
    ColonError,
    EmptyContextError,
    EndOfInput,
    InvalidParameter,
    InvalidParameterSyntax,
    NewlineError,
    NoParametersError,
    NotAnIdentifierError,
    SyntaxFormError,
    TooManyParameters,
    UnclosedArgument,
    UnsupportedSyntax,
)
from snakefmt.parser.blocks import ColonBlock, PythonBlock
from snakefmt.parser.tokens import (
    Source,
    TokenIterator,
    effective,
    is_op,
    line_nb,
    validate_parameters,
)


class SnakemakeBlock(ColonBlock):
    subautomata = {}
    deprecated = {}
    nameable = False
    """an optional identifier may precede the colon (`storage a:`, `input with:`)"""

    @property
    def start_token(self):
        token = super().start_token
        if token is None:
            raise RuntimeError("SnakemakeBlock should have a start_token")
        return token

    def validate_head(self, allow_suffix=False):
        """A keyword head is `<keyword> [<name>]:`, then a newline."""
        body = self.colon_line.body
        keyword = body[0].string
        for icolon, token in enumerate(body[1:], 1):
            if is_op(":", token):
                break
        else:
            ColonError(line_nb(body[-1]), body[-1].string, keyword)
        if icolon > 1:
            name = body[1]
            if self.nameable:
                if name.type != tokenize.NAME:
                    NotAnIdentifierError(line_nb(name), name.string, keyword)
                if icolon > 2:
                    name = body[2]
                else:
                    name = None
            if name is not None:
                if name.string == "with":
                    # a `with` suffix, accepted only where `nameable` marks it so
                    from snakefmt.parser.grammar import UseRule

                    if keyword in UseRule.withable:
                        allowed = "/".join(UseRule.withable)
                        raise InvalidParameterSyntax(
                            f"{line_nb(name)}Syntax 'keyword with:' not allowed for "
                            f"'{keyword}' "
                            f"(only for {allowed} in 'use rule ... with:')"
                        )
                    raise SyntaxFormError(
                        line_nb(name), keyword, f"{keyword} with: <params>"
                    )
                else:
                    ColonError(line_nb(name), name.string, keyword)
        if not allow_suffix:
            for i in range(icolon + 1, len(body)):
                token = body[i]
                if effective(token):
                    NewlineError(line_nb(token), body[0].string)

    def consume(self, tokens):
        """Consume tokens until the end of the block head line (the line with `:`)"""
        self.validate_head()
        super().consume(tokens)

    def head_source_linestrs(self):
        """Source lines of the logical head, excluding leading comments."""
        return self.source.lines(self.colon_line.body)

    def raw_source_linestrs(self):
        """Source lines of the block, excluding leading (head_noncoding) comments."""
        yield from self.head_source_linestrs()
        for block in self.body_blocks:
            yield from block.full_linestrs


class Argument:
    """A single parameter.

    `tokens` are the parameter's expression tokens, ending with a top-level
    comma when the source had one. `tail` holds the comment(s) and newline that
    trail it (e.g. `"a",  # comment`), so `tokens` stays a clean expression.
    """

    def __init__(self, tokens: list[TokenInfo], tail: list[TokenInfo] | None = None):
        self.tokens = tokens
        self.tail = tail if tail is not None else []
        self.is_keyword = self._is_keyword()

    def _is_keyword(self) -> bool:
        body = self.tokens
        if not body:
            return False
        first = body[0]
        for i, token in enumerate(body[1:], 1):
            if token.string.strip() and not token.string.startswith("#"):
                if is_op("=", token):
                    if first.type != tokenize.NAME:
                        key = tokenize.untokenize(
                            [(t.type, t.string) for t in body[:i]]
                        ).strip()
                        raise InvalidParameterSyntax(
                            f"{line_nb(first)}Invalid key {key}"
                        )
                    return True
                break
        if is_op("**", first):
            return True
        if is_op("=", first):
            raise InvalidParameterSyntax(
                f"{line_nb(first)}Operator = used with no preceding key"
            )
        return False

    @property
    def has_comma(self) -> bool:
        return bool(self.tokens) and is_op(",", self.tokens[-1])

    @classmethod
    def from_token(cls, tokeniter: TokenIterator):
        """Split parameter tokens into `Argument`s.

        Parameters are delimited by top-level commas. Each comma-delimited
        region is validated as one parameter by `_munch`; invalid regions are
        rejected. Comment-only lines belong to the previous argument, or to
        `head_noncoding` if none.
        """
        process = True
        while process:
            metaarg: list[list[TokenInfo]] = []
            try:
                while True:
                    component = tokeniter.next_component()
                    metaarg.append(component)
                    if len(component) == 1 and is_op(",", component[0]):
                        break
            except UnclosedArgument:
                raise
            except EndOfInput:
                process = False
            if metaarg:
                yield from cls._munch(metaarg, tokeniter.source)

    @classmethod
    def _munch(cls, region: list[list[TokenInfo]], source: Source):
        """Validate one comma-delimited region as a single ``Argument``.

        Line grouping is used to preserve implicit string concatenation,
        comments and operator continuations. If the whole region is not one
        valid argument, the region is rejected with ``InvalidParameterSyntax``;
        there is no shorter-prefix fallback.
        """
        current: list[TokenInfo] = []
        lines = [current]
        for component in region:
            if len(component) == 1:
                (token,) = component
                if not effective(token):
                    if token.type in (tokenize.NL, tokenize.NEWLINE):
                        if current:
                            current += component
                            current = []
                            lines.append(current)
                    # skip
                    continue
            current += component
        cand = [t for line in lines for t in line]
        if validate_parameters(source.span(cand)):
            if cand:
                yield cls(cand)
        else:
            flat = [token for line in lines for token in line if effective(token)]
            if not flat:
                raise InvalidParameterSyntax("Invalid parameter")
            first = flat[0]
            if is_op("=", first):
                raise InvalidParameterSyntax(
                    f"{line_nb(first)}Operator = used with no preceding key"
                )
            for i, token in enumerate(flat[1:], 1):
                if is_op("=", token):
                    if first.type != tokenize.NAME:
                        key = tokenize.untokenize(
                            [(t.type, t.string) for t in flat[:i]]
                        ).strip()
                        raise InvalidParameterSyntax(
                            f"{line_nb(first)}Invalid key {key}"
                        )
                    break
            raise InvalidParameterSyntax(
                f"{line_nb(first)}Invalid parameter {first.line.strip()}"
            )


class PythonArgumentsBlock(PythonBlock):
    """Manage a directive's indent block and the parent's post-colon content,
    turning both into individual `Argument` parameters.
    """

    def __init__(
        self,
        deindent_level,
        tokens,
        lines=None,
        post_colon: list[TokenInfo] | None = None,
    ):
        super().__init__(deindent_level, tokens, lines)
        self.post_colon = list(post_colon or [])
        tokeniter = TokenIterator("", iter(self.iter), self.source)
        self.params = list(Argument.from_token(tokeniter))

    @property
    def iter(self):
        """All parameter tokens: post-colon content and the indent body."""
        yield from self.post_colon
        for line in self.head_lines:
            yield from line.iter


class SnakemakeIdentifiersBlock(PythonArgumentsBlock):
    """Comma-separated bare rule names, used by `localrules`.

    Builds its `Argument` list directly instead of going through the Python
    parameter validator: rule names are NAME tokens even when they are Python
    keywords such as `class`.
    """

    def __init__(
        self,
        deindent_level,
        tokens,
        lines=None,
        post_colon: list[TokenInfo] | None = None,
    ):
        # Deliberately bypass PythonArgumentsBlock.__init__: names are not
        # Python expressions and must not be checked by `validate_parameters`.
        super(PythonBlock, self).__init__(deindent_level, tokens, lines)
        self.post_colon = list(post_colon or [])
        self.params = list(self.build_params(self.iter))

    def build_params(self, tokens: Iterable[TokenInfo]):
        current: list[TokenInfo] = []
        expect_name = True
        for token in tokens:
            if not effective(token):
                continue
            if expect_name:
                if token.type != tokenize.NAME:
                    self.invalid(token)
                current.append(token)
                expect_name = False
            else:
                if not is_op(",", token):
                    self.invalid(token)
                current.append(token)
                yield Argument(current)
                current = []
                expect_name = True
        if current:
            yield Argument(current)

    def invalid(self, token: TokenInfo):
        raise InvalidParameterSyntax(
            f"{line_nb(token)}Invalid parameter {token.line.strip()}"
        )


class SnakemakeIdentifiersOrderBlock(SnakemakeIdentifiersBlock):
    """An ordered `name > name > ...` sequence, used by `ruleorder`."""

    def build_params(self, tokens: Iterable[TokenInfo]):
        payload = [token for token in tokens if effective(token)]
        if not payload:
            return
        expect_name = True
        for token in payload:
            if expect_name:
                if token.type != tokenize.NAME:
                    self.invalid(token)
            elif not is_op(">", token):
                self.invalid(token)
            expect_name = not expect_name
        if expect_name:
            self.invalid(payload[-1])
        yield Argument(payload)


class SnakemakeArgumentsBlock(SnakemakeBlock):
    """Block of snakemake directives, such as `input:`, `output:`, etc.
    The content is one PythonArgument or multiple PythonArgument seperated by comma,
    """

    Argument = PythonArgumentsBlock

    @property
    def argument(self):
        if len(self.body_blocks) != 1:
            raise RuntimeError("Snakemake argument block should have one body")
        (block,) = self.body_blocks
        if not isinstance(block, self.Argument):
            raise RuntimeError("Unexpected block type in Snakemake argument body")
        return block

    def consume(self, tokens):
        """Split the parameter content into one `Argument` per parameter.

        The tokens after the colon (both inline and indented) are taken out of
        the head line and split into parameters, so each token appears exactly
        once. The original head line is kept as text for `fmt: off` verbatim
        output.
        """
        self.validate_head(allow_suffix=True)
        self.consume_body(tokens)

    def consume_body(self, tokens):
        colon = next(
            i for i, token in enumerate(self.colon_line.body) if is_op(":", token)
        )
        post_colon = self.colon_line.body[colon + 1 :]
        # comments right after the colon belong to the head line, not a parameter
        while post_colon and post_colon[0].type == tokenize.COMMENT:
            post_colon.pop(0)
        peeked: list[TokenInfo] = []
        for token in tokens:
            peeked.append(token)
            if token.type != tokenize.NL and token.type != tokenize.COMMENT:
                break
        tokens.denext(*reversed(peeked))
        if peeked[-1].type != tokenize.INDENT:
            lines, tail = [], []
        else:
            lines, tail = tokens.next_block()
        block = self.Argument(self.deindent_level + 1, tokens, lines, post_colon)
        block.extend_tail_noncoding(tail)
        self.body_blocks = [block]

    trailing_comma = True
    """whether the formatted list ends with a comma"""


class SnakemakeUnnamedArgumentsBlock(SnakemakeArgumentsBlock):

    def consume_body(self, tokens):
        super().consume_body(tokens)
        self.check_parameters()

    def check_parameters(self):
        if any(param.is_keyword for param in self.argument.params):
            token = self.start_token
            raise InvalidParameterSyntax(
                f"{line_nb(token)}{token.string} definition "
                f"does not accept key/value parameters"
            )


class SnakemakeUnnamedArgumentBlock(SnakemakeUnnamedArgumentsBlock):
    """Only one unnamed parameter; nothing splits it, so a string may be
    continued over several lines (`shell: "a"\n"b"`). No trailing comma.
    """

    trailing_comma = False

    def check_parameters(self):
        if not self.argument.params:
            token = self.start_token
            raise NoParametersError(f"{line_nb(token)}In {token.string} definition.")
        if len(self.argument.params) > 1:
            token = self.start_token
            raise TooManyParameters(
                f"{line_nb(token)}{token.string} definition expects a single parameter"
            )
        if self.argument.params[0].is_keyword:
            token = self.start_token
            raise InvalidParameter(
                f"{line_nb(token)}{token.string} definition requires a "
                f"positional (not key/value) parameter"
            )


class SnakemakeInlineArgumentBlock(SnakemakeUnnamedArgumentBlock):
    """Inform formatter to try to merge the inline argument into the head line.
    If the line is too long after merging, then keep them separate.
    """


class SnakemakeExecutableBlock(SnakemakeBlock):
    """Block of snakemake directives, such as `run:`, `onstart:`, etc.
    The content is pure python, and must start from the next line after the colon.
    """

    def consume_body(self, tokens):
        peeked: list[TokenInfo] = []
        for token in tokens:
            peeked.append(token)
            if token.type != tokenize.NL and token.type != tokenize.COMMENT:
                break
        tokens.denext(*reversed(peeked))
        if not peeked or peeked[-1].type != tokenize.INDENT:
            token = self.start_token
            raise UnsupportedSyntax(
                f"{line_nb(token)}{self.keyword} block has no indented suite"
            )
        lines, tail_noncoding = tokens.next_block()
        executable = PythonBlock(self.deindent_level + 1, tokens, lines)
        executable.extend_tail_noncoding(tail_noncoding)
        self.body_blocks.append(executable)


class SnakemakeDirectiveBlock(SnakemakeBlock):
    """Block of snakemake directives, such as `rule:`, `module:`, etc.
    The contents are other snakemake blocks.
    """

    nameable = True

    def consume_body(self, tokens):
        blocks = self.consume_subblocks(tokens, ender_subblock=True)
        keyword = self.colon_line.body[0].string
        no_content = True
        seen_docstring = False
        seen_directive = False
        for block in blocks:
            if isinstance(block, SnakemakeBlock):
                no_content = False
                seen_directive = True
                continue
            if not isinstance(block, PythonBlock):
                rep = block.start_token or self.start_token
                raise UnsupportedSyntax(
                    f"{line_nb(rep)}Unexpected content in "
                    f"{keyword} block: {rep.line}"
                )
            code = [
                token
                for line in block.head_lines
                for token in line.iter
                if effective(token)
            ]
            if not code:
                continue
            if all(token.type == tokenize.STRING for token in code):
                if seen_directive or seen_docstring:
                    rep = code[0]
                    raise SyntaxError(
                        f"{line_nb(rep)}Unexpected docstring in "
                        f"{keyword} definition"
                    )
                seen_docstring = True
                no_content = False
                continue
            rep = block.start_token
            if rep is not None:
                if rep.type == tokenize.NAME:
                    raise SyntaxError(
                        f"{line_nb(rep)}Unrecognised keyword "
                        f"{rep.string!r} in {keyword} definition"
                    )
            else:
                rep = self.start_token
            raise SyntaxError(
                f"{line_nb(rep)}Invalid python code in "
                f"{keyword} definition: {rep.line}"
            )
        if no_content:
            raise EmptyContextError(
                f"{line_nb(self.colon_line.body[0])}{keyword} has no "
                f"keywords attached to it."
            )
        self.body_blocks = blocks


class Use(SnakemakeDirectiveBlock):
    """
    use rule ','.join(.whitelist)[ from .module[ exclude .exclude]][ as .rename][ with:]
    """

    _EBNF = (
        '"use" "rule" (identifier | "*") '
        '"from" identifier '
        '["exclude" identifier {"," identifier}] '
        '["as" identifier] ["with" ":"]'
    )

    def validate_head(self, allow_suffix=False):
        body = self.colon_line.body
        line = self.source.span(body)
        line = line.replace("\\\r\n", " ").replace("\\\n", " ").split("#", 1)[0].strip()

        def fail():
            raise SyntaxFormError(line_nb(body[0]), line, self._EBNF)

        def is_glob(token: str):
            return (
                token
                and all(i.isidentifier() for i in token.split("*") if i)
                and "**" not in token
            )

        # commas may be surrounded by spaces; make them separate tokens
        tokens = line.replace(",", " , ").split()
        if tokens[:2] != ["use", "rule"]:
            fail()

        # reading a *required* token past the end is a syntax error, so those
        # reads are left unguarded and `IndexError` -> `fail()`. Optional
        # trailing parts (e.g. `from ...` alone) are guarded with `i < len`.
        try:
            whitelist = [tokens[2]]
            i = 3
            # the whitelist must be followed by a keyword, so running past the
            # end here is a syntax error (IndexError -> fail())
            while tokens[i] == ",":
                whitelist.append(tokens[i + 1])
                i += 2
            if whitelist != ["*"]:
                if "*" in whitelist:
                    raise InvalidParameterSyntax(
                        "'*' cannot be used with other rule names in the use directive"
                    )
                if not all(name.isidentifier() for name in whitelist):
                    fail()
            if tokens[i] not in ("from", "as", "with", "with:"):
                fail()

            # module: the source after `from`
            if tokens[i] == "from":
                i += 1
                module = tokens[i]
                if not module.isidentifier():
                    fail()
                i += 1
            else:
                module = None
        except IndexError:
            fail()

        # exclude: comma separated rule names after `exclude`
        token_length = len(tokens)
        exclude: list[str] = []
        rename = None
        try:
            # exclude: comma separated rule names after `exclude`
            if i < token_length and tokens[i] == "exclude":
                exclude.append(tokens[i + 1])
                i += 2
                while i < token_length and tokens[i] == ",":
                    exclude.append(tokens[i + 1])
                    i += 2
                if not all(name.isidentifier() for name in exclude):
                    fail()
            # modifier: the alias after `as`
            if i < token_length and tokens[i] == "as":
                rename = tokens[i + 1]
                if not is_glob(rename):
                    fail()
                i += 2
        except IndexError:
            fail()

        if "".join(tokens[i:]) not in ("", "with:"):
            fail()

        if module is None and rename is None:
            raise InvalidParameterSyntax(
                "use directive must specify a rule from a module or modify the rule"
            )

        self.whitelist = whitelist
        self.module = module
        self.exclude = exclude
        self.rename = rename
