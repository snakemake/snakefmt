import sys
import tokenize

import black
import pytest

from snakefmt.config import read_black_config
from snakefmt.exceptions import UnsupportedSyntax
from snakefmt.formatter.black import format_python
from snakefmt.formatter.blocks import format_block
from snakefmt.formatter.indent import TAB
from snakefmt.formatter.segments import format_snakefile
from snakefmt.formatter.state import FormatState
from snakefmt.parser.blocks import PythonBlock
from snakefmt.parser.snakefile import ScopeBodyBlock, Snakefile
from snakefmt.parser.tokens import Source, TokenIterator, is_fstring_start

SOURCE = Source.from_text("")

if sys.version_info >= (3, 12):
    from snakefmt.parser.tokens import consume_fstring
py12_guard = pytest.mark.skipif(
    sys.version_info < (3, 12), reason="Requires Python 3.12 or higher"
)


def generate_tokens(input: str):
    return list(
        tokenize.generate_tokens(iter(input.splitlines(keepends=True)).__next__)
    )


class TestTokenIterator:

    @py12_guard
    def test_fstring1(self):
        input = 'f"hello world"'
        tokens = generate_tokens(input)
        token_iter = TokenIterator("", iter(tokens), SOURCE)
        # region test the classic useage of `consume_fstring`,
        #  togather with `is_fstring_start`
        for t in token_iter:
            if is_fstring_start(t):
                contents = consume_fstring(token_iter)
                break
        # endregion test
        assert t.type == tokenize.FSTRING_START
        assert [i.type for i in contents] == [
            tokenize.FSTRING_MIDDLE,
            tokenize.FSTRING_END,
        ]

    @py12_guard
    def test_fstring_with_bracket(self):
        input = 'a = f"hello {world}"'
        tokens = generate_tokens(input)
        token_iter = TokenIterator("", iter(tokens), SOURCE)
        for t in token_iter:
            if is_fstring_start(t):
                contents = consume_fstring(token_iter)
                assert t.type == tokenize.FSTRING_START
                assert [i.type for i in contents] == [
                    tokenize.FSTRING_MIDDLE,
                    tokenize.OP,
                    tokenize.NAME,
                    tokenize.OP,
                    tokenize.FSTRING_END,
                ]
                break

    def test_consum_all(self):
        input = "sth"
        tokens = generate_tokens(input)
        token_iter = TokenIterator("", iter(tokens), SOURCE)
        with pytest.raises(UnsupportedSyntax):
            for t in token_iter:
                pass
        assert t.type == tokenize.ENDMARKER

    example1 = (
        "def f():\n"  #
        "    return 1\n"
        "\n"
        "\n"
        "b = f'''\n"
        "{b =} f'''\n"
        "# comment\n"
        "with d: # comment\n"
        "   pass"
    )

    @py12_guard
    def test_next_new_line(self):
        tokens = generate_tokens(self.example1)
        token_iter = TokenIterator("", iter(tokens), SOURCE)
        # return: `def f():`
        head_empty_lines, indents, contents, token = token_iter.next_new_line()
        assert head_empty_lines == indents == []
        assert [i.string for i in contents] == ["def", "f", "(", ")", ":"]
        assert {token.line} == {t.line for t in contents}
        # return: `return 1` with indent
        head_empty_lines, indents, contents, token = token_iter.next_new_line()
        assert head_empty_lines == []
        assert [i.type for i in indents] == [tokenize.INDENT]
        assert [i.string for i in contents] == ["return", "1"]
        assert {token.line} == {t.line for t in contents}
        # return: the full `b = f'''\n...` f-string, with dedent and empty lines
        head_empty_lines, indents, contents, token = token_iter.next_new_line()
        assert [i.type for i in head_empty_lines] == [tokenize.NL, tokenize.NL]
        assert [i.type for i in indents] == [tokenize.DEDENT]
        assert [i.string for i in contents] == [
            *("b", "=", "f'''", "\n", "{", "b", "=", "}", " f", "'''")
        ]
        assert token.line == contents[-1].line
        # return: `with d:`, with empty lines and inline comment
        head_empty_lines, indents, contents, token = token_iter.next_new_line()
        assert [i.type for i in head_empty_lines] == [
            tokenize.COMMENT,
            tokenize.NL,
        ]
        assert indents == []
        assert [i.string for i in contents] == ["with", "d", ":", "# comment"]
        assert {token.line} == {t.line for t in contents}
        # return: `pass`, with indent but no `\n` at the end
        head_empty_lines, indents, contents, token = token_iter.next_new_line()
        assert head_empty_lines == []
        assert [i.type for i in indents] == [tokenize.INDENT]
        assert [i.string for i in contents] == ["pass"]
        assert {token.line} == {t.line for t in contents}
        assert token.string == "" and token.type == tokenize.NEWLINE
        # return: the ENDMARKER, with dedent and no content
        head_empty_lines, indents, contents, token = token_iter.next_new_line()
        assert head_empty_lines == contents == []
        assert [i.type for i in indents] == [tokenize.DEDENT]
        assert token.type == tokenize.ENDMARKER

    example2 = (
        "def components(self):\n"  #
        "    this_symbol: DocumentSymbol = DocumentSymbol(\n"
        "        name=self.name,\n"
        "        detail='\\n'.join(i.rstrip() for i in "
        "self.block_lines()).strip('\\n'),\n"
        "        symbol_kind=self._keyword(),\n"
        "        position_start=self.start_token.start,\n"
        "        position_end=self.head_tokens[-1].end,\n"
        "        block=self,\n"
        "    )\n"
        "    yield this_symbol\n"
    )

    def test_next_component(self):
        token_iter = TokenIterator("", iter(generate_tokens(self.example2)), SOURCE)

        def _check_single_component(*components: str):
            for string in components:
                contents = token_iter.next_component()
                assert [token.string for token in contents] == [string]

        _check_single_component("def", "components")
        contents = token_iter.next_component()
        assert [token.string for token in contents] == ["(", "self", ")"]
        assert [token.type for token in contents] == [
            tokenize.OP,
            tokenize.NAME,
            tokenize.OP,
        ]
        _check_single_component(
            *(":", "\n"),
            *("    ", "this_symbol", ":", "DocumentSymbol", "=", "DocumentSymbol"),
        )
        contents = token_iter.next_component()
        assert [token.string for token in contents] == [
            *("(", "\n"),
            *("name", "=", "self", ".", "name", ",", "\n"),
            *("detail", "=", "'\\n'", ".", "join", "("),
            *("i", ".", "rstrip", "(", ")"),
            *("for", "i", "in", "self", ".", "block_lines", "(", ")"),
            *(")", ".", "strip", "(", "'\\n'", ")", ",", "\n"),
            *("symbol_kind", "=", "self", ".", "_keyword", "(", ")", ",", "\n"),
            "position_start",
            *("=", "self", ".", "start_token", ".", "start", ",", "\n"),
            *("position_end", "=", "self", ".", "head_tokens", "["),
            *("-", "1", "]", ".", "end", ",", "\n"),
            *("block", "=", "self", ",", "\n"),
            ")",
        ]
        _check_single_component("\n", "yield", "this_symbol", "\n", "")
        contents = token_iter.next_component()
        assert [token.string for token in contents] == [""]
        assert contents[0].type == tokenize.ENDMARKER

    example3 = (
        "with a as b:\n"  #
        "    b\n"
        "    # 0\n"
        "    while c:\n"
        "        d\n"
        "        # 1\n"
        "           # 2\n"
        "\n"
        "      # 3\n"
        "         # 4\n"
        "       \n"
        "  # 5\n"
        "     # 6\n"
        "7# 7\n"
        "\n"
    )

    def test_next_block(self):
        tokens = generate_tokens(self.example3)
        assert [i for i, t in enumerate(tokens) if t.type == tokenize.INDENT] == [6, 15]
        # from the first line to the last content line
        lines, tail_noncoding = TokenIterator("", iter(tokens[3:]), SOURCE).next_block()
        contents = [t for line in lines for t in line.iter] + tail_noncoding
        assert contents[0].line == "with a as b:\n"
        assert contents[-1].type == tokenize.NL
        assert contents[-2].type == tokenize.NEWLINE
        assert contents[-2].line == "7# 7\n"
        # from the second line, to the last line before
        #  `  # 5\n`, whose indent out of the block
        lines, tail_noncoding = TokenIterator("", iter(tokens[6:]), SOURCE).next_block()
        contents = contents_ = [t for line in lines for t in line.iter] + tail_noncoding
        assert contents[0].line == "    b\n" and contents[0].type == tokenize.INDENT
        assert {t.type for t in contents[-2:]} == {tokenize.DEDENT}
        assert contents[:-2][-1].line == "       \n"
        # even skip the heading indent, block ends at the same line
        lines, tail_noncoding = TokenIterator("", iter(tokens[7:]), SOURCE).next_block()
        contents = [t for line in lines for t in line.iter] + tail_noncoding
        assert contents == contents_[1:]
        # so does the COMMENT line
        lines, tail_noncoding = TokenIterator("", iter(tokens[9:]), SOURCE).next_block()
        contents = [t for line in lines for t in line.iter] + tail_noncoding
        assert contents[0].line == "    # 0\n" and contents[0].type == tokenize.COMMENT
        assert contents == contents_[3:]
        # enter the third block: exit before `      # 3\n` with 1 DEDENT only
        lines, tail_noncoding = TokenIterator(
            "", iter(tokens[15:]), SOURCE
        ).next_block()
        contents = [t for line in lines for t in line.iter] + tail_noncoding
        assert contents[0].line == "        d\n"
        assert [t.type for t in contents[-4:]] == [
            *(tokenize.COMMENT, tokenize.NL, tokenize.NL, tokenize.DEDENT)
        ]
        assert contents[-4].line == contents[-3].line == "           # 2\n"
        assert contents[-2].line == "\n"


class TestBlock:
    example1 = (
        "def f():\n"  #
        "    return 1\n"
        "\n"
        "\n"
        "b = f'''\n"
        "{b =} f'''\n"
        "# comment\n"
        "with d: # comment\n"
        "   pass"
    )

    def test_parse_python_block(self):
        block = Snakefile.parse(self.example1)
        assert "".join(block.full_linestrs) == self.example1
        assert isinstance(block, Snakefile)
        assert not block.head_lines
        assert not block.tail_noncoding
        assert (
            {block.deindent_level}
            == {i.deindent_level for i in block.body_blocks}
            == {0}
        )
        assert ["".join(i.full_linestrs) for i in block.body_blocks] == [
            "def f():\n    return 1\n\n\n",
            "b = f'''\n{b =} f'''\n",
            "# comment\nwith d: # comment\n   pass",
            "",
        ]
        fun1 = block.body_blocks[0]
        assert isinstance(fun1, ScopeBodyBlock)
        assert [i.string for i in fun1.colon_line.body] == ["def", "f", "(", ")", ":"]
        assert not fun1.tail_noncoding
        assert ["".join(i.full_linestrs) for i in fun1.body_blocks] == [
            "    return 1\n\n\n"
        ]
        fun11 = fun1.body_blocks[0]
        assert isinstance(fun11, PythonBlock)
        assert [fun11.source.lines(line.iter) for line in fun11.head_lines] == [
            ["    return 1\n"]
        ]
        assert not fun11.body_blocks
        assert [tuple(i) for i in fun11.tail_noncoding] == [
            (tokenize.NL, "\n", (3, 0), (3, 1), "\n"),
            (tokenize.NL, "\n", (4, 0), (4, 1), "\n"),
            (tokenize.DEDENT, "", (5, 0), (5, 0), "b = f'''\n"),
        ]
        if3 = block.body_blocks[2]
        assert isinstance(if3, ScopeBodyBlock)
        assert [i.string for i in if3.colon_line.body] == [
            *("with", "d", ":", "# comment"),
        ]
        assert not if3.tail_noncoding
        assert ["".join(i.full_linestrs) for i in if3.body_blocks] == ["   pass"]
        if31 = if3.body_blocks[0]
        assert isinstance(if31, PythonBlock)
        assert [if31.source.lines(line.iter) for line in if31.head_lines] == [
            ["   pass"]
        ]
        assert not if31.body_blocks
        assert [tuple(i) for i in if31.tail_noncoding] == [
            (tokenize.DEDENT, "", (10, 0), (10, 0), "")
        ]

    example2 = (
        "rule A:\n"  # L1
        "    input:\n"
        "        a = '1'\n"
        "    output:\n"
        "        'b = 2'\n"
        "    run:\n"
        "        print(1)\n"
        "\n"
        "\n"
        "checkpoint:\n"
        "   name: 'check'\n"  # L11
        "   params:\n"
        "       c = '''\n"
        "       c = '''\n"
        "   conda: 'conda.yaml'\n"
        "   shell: 'touch d'\n"
        "\n"
        "\n"
        "onsuccess:\n"
        "   for i in range(10):\n"
        "       print(i)\n"  # L21
        "\n"
        "\n"
        "wildcard_constraints:\n"
        "   sth = r'a|b|c',\n"
        "   sth2 = r'a|b|c',\n"
        "   sth3 = r'a|b|c'\n"
        "\n"
        "\n"
        "Report:\n"
        "   'report'\n"  # L31
    )

    def test_parse_snakefile(self):
        block = Snakefile.parse(self.example2)
        assert "".join(block.full_linestrs) == self.example2
        assert isinstance(block, Snakefile)
        assert ["".join(i.full_linestrs) for i in block.body_blocks] == [
            "rule A:\n"
            "    input:\n"
            "        a = '1'\n"
            "    output:\n"
            "        'b = 2'\n"
            "    run:\n"
            "        print(1)\n\n\n",
            "checkpoint:\n"
            "   name: 'check'\n"
            "   params:\n"
            "       c = '''\n"
            "       c = '''\n"
            "   conda: 'conda.yaml'\n"
            "   shell: 'touch d'\n\n\n",
            "onsuccess:\n" "   for i in range(10):\n" "       print(i)\n\n\n",
            "wildcard_constraints:\n"
            "   sth = r'a|b|c',\n"
            "   sth2 = r'a|b|c',\n"
            "   sth3 = r'a|b|c'\n\n\n",
            "Report:\n" "   'report'\n",
            "",
        ]


mode = read_black_config(None)
state = FormatState()


class TestFormat:
    def test_format_colon(self):
        raw = "if 1:   #comment\n"
        fmted = format_python(raw, mode=mode, partial=":")
        assert fmted == "if 1:  # comment\n"

    def test_format_def(self):
        raw = f"{TAB}def s(a):\n" f"{TAB*2}if a:\n" f'{TAB * 3}return "Hello World"\n'
        fmted = format_python(raw, mode=mode, indent=1)
        assert fmted == raw

    def test_format_paren(self):
        raw = "   'b', a=1\n,"
        fmted = format_python(raw, mode=mode, indent=2, partial="(")
        assert fmted == (
            f'{TAB * 3}"b",\n'  #
            f"{TAB * 3}a=1,\n"
        )
        raw = "        'b =    2'\n\n,"
        fmted = format_python(raw, mode=mode, indent=1, partial="(")
        assert fmted == (f'{TAB * 2}"b =    2",\n')

    def test_format_reposity_def(self):
        key = "o" * 100
        raw = f"def {key}(): ...\n"
        assert format_python(raw, mode=mode) == raw

    @pytest.mark.parametrize("indent", [0, 1, 2])
    @pytest.mark.parametrize("raw", ["", "\n", "\n\n", "   \n", "\t\n"])
    def test_format_paren_blank_returns_empty(self, raw, indent):
        assert format_python(raw, mode=mode, indent=indent, partial="(") == ""

    @pytest.mark.parametrize(
        "raw,expected",
        [
            ("", ""),
            ("\n", "\n"),
            ("\n\n", "\n"),
            ("   \n", "\n"),
            ("   ", ""),
        ],
    )
    def test_format_blank_default(self, raw, expected):
        assert format_python(raw, mode=mode) == expected

    @pytest.mark.parametrize(
        "raw,expected",
        [
            ("", "\n"),
            ("\n", "\n"),
            ("\n\n", "\n"),
            ("   \n", "\n"),
        ],
    )
    def test_format_blank_hash(self, raw, expected):
        assert format_python(raw, mode=mode, partial="#") == expected


class TestBlockFormat:

    example1 = (
        "\n"
        "@decorator\n"
        "\n"
        "#def f(\n"
        "def f(\n"
        "    a, b:int\n"
        "):\n"  #
        "    return   1\n"
        "b = f'''\n"
        "{b =} f'''\n"
        "  # comment\n"
        "c = [i for j in k] if m else (\n"
        "   lambda: None\n"
        "   )\n"
    )

    def test_format_python_block(self):
        block = Snakefile.parse(self.example1)
        # fun11.formatted(mode, state)
        assert "".join(block.full_linestrs) == self.example1
        assert [list(i.full_linestrs) for i in block.body_blocks] == [
            [
                "\n",
                "@decorator\n",
                "\n",
                "#def f(\n",
                "def f(\n",
                "    a, b:int\n",
                "):\n",
                "    return   1\n",
            ],
            [
                "b = f'''\n{b =} f'''\n",
                "  # comment\n",
                "c = [i for j in k] if m else (\n",
                "   lambda: None\n",
                "   )\n",
            ],
        ]
        py2 = block.body_blocks[1]
        assert len(py2.head_lines) == 3
        assert isinstance(py2, PythonBlock)
        assert (
            format_block(py2, mode, FormatState()) == 'b = f"""\n'
            '{b =} f"""\n'
            "# comment\n"
            "c = [i for j in k] if m else (lambda: None)\n"
        )
        assert format_snakefile(block, mode, FormatState()) == black.format_str(
            self.example1, mode=mode
        )

    example2 = (
        "rule A:\n"  # L1
        "    input:  a = '1'\n"
        "    output:\n"
        "        'b =    2'\n"
        "    run:\n"
        "        print ( 1 \n      )\n"
        "\n"
        "\n"
        "checkpoint:\n"
        "   name:   'check'\n"  # L11
        "   params:\n"
        "       c = [i for \n"
        "       i in range(1) if 3],\n"
        "       conda = 'conda.yaml'\n"
        "   shell: 'touch d'\n"
        "\n"
        "\n"
        "onsuccess:\n"
        "   for i in range(10):\n"
        "       print(i)\n"  # L21
        "\n"
        "\n"
        "wildcard_constraints:\n"
        "   sth =    r'a|b|c',\n"
        "   sth2 = r'a|b|c',\n"
        "   sth3 = r'a|b|c'\n"
        "\n"
        "\n"
        "report:\n"
        "\n"
        "      'report'\n"  # L31
        "\n"
        "\n"
        "\n",
        "rule A:\n"
        "    input:\n"
        '        a="1",\n'
        "    output:\n"
        '        "b =    2",\n'
        "    run:\n"
        "        print(1)\n"
        "\n"
        "\n"
        "checkpoint:\n"
        "    name:\n"
        '        "check"\n'
        "    params:\n"
        "        c=[i for i in range(1) if 3],\n"
        '        conda="conda.yaml",\n'
        "    shell:\n"
        '        "touch d"\n'
        "\n"
        "\n"
        "onsuccess:\n"
        "    for i in range(10):\n"
        "        print(i)\n"
        "\n"
        "\n"
        "wildcard_constraints:\n"
        '    sth=r"a|b|c",\n'
        '    sth2=r"a|b|c",\n'
        '    sth3=r"a|b|c",\n'
        "\n"
        "\n"
        'report: "report"\n',
    )

    def test_format_snakefile(self):
        code, formatted = self.example2
        block = Snakefile.parse(code)
        assert format_snakefile(block, mode, FormatState()).replace("\n", "<\n") == (
            formatted
        ).replace("\n", "<\n")
