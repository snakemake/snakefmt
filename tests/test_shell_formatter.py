import pytest

from snakefmt.exceptions import InvalidShell
from snakefmt.shell_formatter import (
    _indent_outside_multiline_strings,
    format_python_string_literal,
    format_shell_code,
)

# Shell content that shfmt will reformat (not already at fixed-point).
# Input: un-indented if/then/fi without semicolon-compression.
# Output: shfmt normalises to `if ...; then` form with 4-space body indent.
_UNFORMATTED_CONTENT = "if [ -s /tmp/out ]\nthen\necho done\nfi"
_EXPECTED_CONTENT = "if [ -s /tmp/out ]; then\n    echo done\nfi\n"
_EXPECTED_LITERAL = f'"""\n{_EXPECTED_CONTENT}"""'


def test_format_python_string_literal():
    literal = 'f"""\n      echo {input}\n    ls -l\n    """'
    expected = 'f"""\n        echo {input}\n        ls -l\n        """'
    assert format_python_string_literal(literal, target_indent=2) == expected


@pytest.mark.parametrize(
    "literal,expected",
    [
        # 1. Trailing \n after closing quotes — the actual parser-output bug.
        (
            f'"""\n{_UNFORMATTED_CONTENT}\n"""\n',
            _EXPECTED_LITERAL,
        ),
        # 2. Multiple trailing newlines.
        (
            f'"""\n{_UNFORMATTED_CONTENT}\n"""\n\n',
            _EXPECTED_LITERAL,
        ),
        # 3. Trailing spaces / tabs after closing quotes.
        (
            f'"""\n{_UNFORMATTED_CONTENT}\n"""   \t',
            _EXPECTED_LITERAL,
        ),
        # 4. \r\n line endings inside — shfmt normalises to \n in output.
        (
            '"""\r\n' + _UNFORMATTED_CONTENT.replace("\n", "\r\n") + '\r\n"""',
            _EXPECTED_LITERAL,
        ),
        # 5. String prefix variants — prefix must be preserved, content formatted.
        (f'f"""\n{_UNFORMATTED_CONTENT}\n"""\n', f'f"""\n{_EXPECTED_CONTENT}"""'),
        (f'rb"""\n{_UNFORMATTED_CONTENT}\n"""\n', f'rb"""\n{_EXPECTED_CONTENT}"""'),
        (f'B"""\n{_UNFORMATTED_CONTENT}\n"""\n', f'B"""\n{_EXPECTED_CONTENT}"""'),
        (f'u"""\n{_UNFORMATTED_CONTENT}\n"""\n', f'u"""\n{_EXPECTED_CONTENT}"""'),
    ],
    ids=[
        "trailing_newline",
        "multiple_trailing_newlines",
        "trailing_spaces_tabs",
        "crlf_line_endings",
        "prefix_f",
        "prefix_rb",
        "prefix_B",
        "prefix_u",
    ],
)
def test_format_python_string_literal_trailing_whitespace_shapes(literal, expected):
    """format_python_string_literal must format content regardless of trailing
    whitespace after the closing quotes — the form produced by the parser."""
    assert format_python_string_literal(literal, target_indent=0) == expected


def test_format_shell_code_simple():
    unformatted = """
        echo "hello"
          ls -l
    """
    expected = """\
echo "hello"
ls -l
"""
    assert format_shell_code(unformatted) == expected


def test_format_shell_code_with_variables():
    unformatted = """
        echo {input.foo} > {output[0]}
        for f in {input}; do
            cat $f
        done
    """
    expected = """\
echo {input.foo} >{output[0]}
for f in {input}; do
    cat $f
done
"""
    assert format_shell_code(unformatted) == expected


def test_format_shell_code_escaped_braces():
    unformatted = """
        awk '{{print $1}}' {input}
    """
    expected = """\
awk '{{print $1}}' {input}
"""
    assert format_shell_code(unformatted) == expected


def test_format_shell_code_many_variables():
    # Tests that __SNAKEFMT_VAR_1__ doesn't accidentally replace __SNAKEFMT_VAR_10__
    placeholders = [f"{{var{i}}}" for i in range(15)]
    unformatted = "echo " + " ".join(placeholders) + "\n"
    expected = "echo " + " ".join(placeholders) + "\n"
    assert format_shell_code(unformatted) == expected


def test_format_shell_code_invalid_syntax():
    unformatted = """
        if [ -z "foo" ]; then
            echo "bar"
    """
    with pytest.raises(InvalidShell):
        format_shell_code(unformatted)


def test_format_shell_code_double_brace_param_expansion():
    # ${{VAR}} in Snakemake source → ${VAR} in shell → must round-trip verbatim.
    code = "echo ${{VAR}} ${{VAR:-default}}\n"
    assert format_shell_code(code) == code


def test_format_shell_code_double_brace_expansion():
    # {{a,b,c}} → {a,b,c} brace expansion in shell.
    code = "cp f{{1,2}}.txt output/\n"
    assert format_shell_code(code) == code


@pytest.mark.parametrize(
    "opening, closing",
    [
        ("'{{'", "'}}'"),
        ('"{{"', '"}}"'),
        ("'{{'", '"}}"'),
        ('"$(echo "{{")"', '"$(echo "}}")"'),
    ],
)
def test_format_shell_code_braces_in_separate_quotes(opening, closing):
    code = f"if [ -s x ]; then echo {opening}; fi; echo {closing}\n"
    expected = f"if [ -s x ]; then echo {opening}; fi\necho {closing}\n"
    assert format_shell_code(code) == expected


def test_format_shell_code_case_in_quoted_substitutions():
    code = (
        'echo "$(case x in x) echo "{{";; esac)"; '
        'echo "$(case x in x) echo "}}";; esac)"'
    )
    expected = (
        'echo "$(case x in x) echo "{{" ;; esac)"\n'
        'echo "$(case x in x) echo "}}" ;; esac)"\n'
    )
    assert format_shell_code(code) == expected


def test_format_shell_code_multiline_case_in_quoted_substitution():
    code = 'echo "$(case x in\n x) echo "{{";;\n (y|z) echo "}}";;\n esac)"'
    expected = """\
echo "$(case x in
    x) echo "{{" ;;
    y | z) echo "}}" ;;
esac)"
"""
    assert format_shell_code(code) == expected


@pytest.mark.parametrize(
    "command",
    [
        "\n    echo x\n",
        "echo $(echo x) case x in",
        "case x in x) case y in y) echo esac ;; esac ;; esac",
        "case case in x) echo x ;; case) echo x ;; esac",
        "case x in\nesac",
    ],
)
def test_format_shell_code_unquoted_brace_group_after_substitution(command):
    code = f'echo "$({command})"\n' + "{{ echo  hi; }}\n"
    assert format_shell_code(code) == code


@pytest.mark.parametrize("placeholder", ["{config[it's]}", "{config[\nit's]}"])
def test_format_shell_code_placeholder_apostrophe_before_group(placeholder):
    code = f"echo {placeholder}\n" + "{{ if true; then echo x; fi; }}\n"
    assert format_shell_code(code) == code


def test_format_shell_code_literal_backslash_before_quoted_braces():
    code = r'echo "\{{";echo middle;echo "\}}"'
    assert format_shell_code(code, raw=True) == code.replace(";", "\n") + "\n"


@pytest.mark.parametrize("raw", [True, False])
def test_format_shell_code_continued_case_argument_before_group(raw):
    code = (
        'echo "$(printf "%s" \\\n    case x in)"\n'
        + "{{ if true; then echo x; fi; }}\n"
    )
    assert format_shell_code(code, raw=raw) == code


def test_format_shell_code_comment_before_quoted_braces():
    code = '# comment \\\necho "{{";echo x;echo "}}"'
    assert format_shell_code(code, raw=True) == code.replace(";", "\n") + "\n"


def test_format_shell_code_braces_inside_backticks():
    code = 'echo `echo "{{"`;echo x;echo `echo "}}"`'
    assert format_shell_code(code) == 'echo $(echo "{{")\necho x\necho $(echo "}}")\n'


def test_format_shell_code_escaped_quotes_preserve_group_contents():
    code = r"echo \"{{a;    b}}\""
    assert format_shell_code(code) == code + "\n"
    assert format_shell_code(code, raw=True) == code + "\n"


def test_format_shell_code_case_after_escaped_continuation():
    group = "{{ if true; then echo x; fi; }}"
    code = 'echo "$(\\\\\n    case x in x) ' + group + ' ;; esac)"\n'
    assert group in format_shell_code(code)


def test_format_shell_code_quoted_brace_inside_group():
    code = "{{ echo '}}'; echo {input}; }}\n"
    assert format_shell_code(code) == code


def test_format_shell_code_brace_group_preserved():
    # Brace group {{ echo hi; echo bye; }} is masked verbatim — body not internally
    # reformatted (accepted trade-off: brace count must survive str.format()).
    code = "{{ echo hi; echo bye; }}\n"
    assert format_shell_code(code) == code


def test_format_shell_code_awk_double_braces():
    # awk '{{print $1}}' — already tested but confirm it still works after C1.
    code = "awk '{{print $1}}' {input}\n"
    assert format_shell_code(code) == code


def test_format_shell_code_awk_double_braces_with_inner_var():
    # {{...}} containing a single {var} must be preserved and not mangled by shfmt.
    code = "awk '{{print {params.a} }}'\n"
    assert format_shell_code(code) == code


def test_format_shell_code_unquoted_double_braces_with_inner_var():
    # Unquoted {{...}} containing a variable must be masked entirely by the double
    # brace pass so that shfmt doesn't reformat the inside as nested brace groups.
    code = "{{\n    echo {params.a}\n}}\n"
    assert format_shell_code(code) == code


def test_format_python_string_literal_fstring_formatted():
    # F-string shell blocks must be formatted, not skipped.
    # {{output}} is a Snakemake variable in f-string context (Python collapses
    # {{}} → {}, then Snakemake substitutes). It must round-trip verbatim.
    literal = 'f"""\necho {{output}}\nls -l\n"""'
    result = format_python_string_literal(literal, target_indent=0)
    assert "{{output}}" in result
    assert result.startswith('f"""')


def test_format_shell_code_heredoc_with_snakemake_escape_terminator():
    code = "python <<!EOF!\n" "\\nif True:\n" "    pass\n" "\n" "\\n!EOF!\n"
    assert format_shell_code(code) == code


def test_format_shell_code_heredoc_body_never_reformatted():
    code = "cat <<EOF\n" "if true\nthen\necho yes\nfi\n" "EOF\n"
    assert format_shell_code(code) == code


def test_format_shell_code_multiple_heredocs():
    code = "cat <<EOF\nbody1\nEOF\n" "cat <<END\nbody2\nEND\n"
    assert format_shell_code(code) == code


def test_format_shell_code_heredoc_surrounded_by_formatted_shell():
    unformatted = "if true\nthen\n" "cat <<EOF\nbody\nEOF\n" "fi\n"
    expected = "if true; then\n" "    cat <<EOF\nbody\nEOF\n" "fi\n"
    assert format_shell_code(unformatted) == expected


def test_format_shell_code_truly_unclosed_heredoc_raises():
    code = "cat <<EOF\nbody with no terminator anywhere\n"
    with pytest.raises(InvalidShell):
        format_shell_code(code)


def test_format_shell_code_heredoc_operator_without_delimiter_raises():
    with pytest.raises(InvalidShell, match="must be followed by a word"):
        format_shell_code("cat <<\n")


def test_format_shell_code_long_line_no_spurious_wrap():
    # shfmt with -i 4 -ci -bn is syntactic only — no length-based line wrapping.
    # Mask tokens (~50 chars each) must not cause spurious line breaks post-unmask.
    vars_str = " ".join(f"{{var{i}}}" for i in range(10))
    unformatted = f"echo {vars_str}\n"
    assert format_shell_code(unformatted) == unformatted


class TestIndentOutsideMultilineStrings:
    def test_plain_lines_indented(self):
        text = "echo hello\necho world\n"
        result = _indent_outside_multiline_strings(text, "    ")
        assert result == "    echo hello\n    echo world\n"

    def test_blank_lines_not_indented(self):
        text = "echo hi\n\necho bye\n"
        result = _indent_outside_multiline_strings(text, "    ")
        assert result == "    echo hi\n\n    echo bye\n"


class TestFormatPythonStringLiteralHeredocs:
    @pytest.mark.parametrize(
        "body, expected_body",
        [
            pytest.param(
                "cat <<EOF\nbody line\nEOF\n",
                "    cat <<EOF\nbody line\nEOF\n",
                id="body-and-terminator-not-indented",
            ),
            pytest.param(
                # <<-EOF: terminator may have leading tabs — still recognised.
                "cat <<-EOF\n\tbody line\n\tEOF\n",
                "    cat <<-EOF\n\tbody line\n\tEOF\n",
                id="dash-terminator-with-leading-tabs",
            ),
            pytest.param(
                # <<'EOF' suppresses substitution in the body; same terminator word.
                "cat <<'EOF'\nbody line\nEOF\n",
                "    cat <<'EOF'\nbody line\nEOF\n",
                id="quoted-terminator",
            ),
            pytest.param(
                "cat <<EOF\nbody\nEOF\necho done\n",
                "    cat <<EOF\nbody\nEOF\n    echo done\n",
                id="command-after-heredoc-indented",
            ),
            pytest.param(
                # Bash allows any quoting in the delimiter word; the terminator is
                # the word with the quoting removed.
                "cat <<'END SCRIPT'\npayload\nEND SCRIPT\necho done\n",
                "    cat <<'END SCRIPT'\npayload\nEND SCRIPT\n    echo done\n",
                id="quoted-terminator-with-space",
            ),
            pytest.param(
                "cat <<\\EOF\npayload\nEOF\necho done\n",
                "    cat <<\\EOF\npayload\nEOF\n    echo done\n",
                id="backslash-quoted-terminator",
            ),
            pytest.param(
                'cat <<E"OF"\npayload\nEOF\necho done\n',
                '    cat <<E"OF"\npayload\nEOF\n    echo done\n',
                id="partly-quoted-terminator",
            ),
            pytest.param(
                # <<< is a here-string, not a heredoc: the next line is ordinary code.
                'cat <<< "$x"\necho done\n',
                '    cat <<<"$x"\n    echo done\n',
                id="here-string-is-not-a-heredoc",
            ),
            pytest.param(
                "{{ cat <<EOF; }} >{output}\nbody line\nEOF\necho done\n",
                "    {{ cat <<EOF; }} >{output}\nbody line\nEOF\n    echo done\n",
                id="heredoc-started-inside-brace-group",
            ),
            pytest.param(
                # A `<<` with no terminator after it is not a heredoc; a real one
                # later on must still be found.
                "perl -e '{{ print 1<<2 }}'\ncat <<EOF\nbody line\nEOF\necho done\n",
                "    perl -e '{{ print 1<<2 }}'\n"
                "    cat <<EOF\nbody line\nEOF\n    echo done\n",
                id="heredoc-after-shift-operator",
            ),
            pytest.param(
                # `<<` inside a (multi-line) quoted string is not a heredoc, even
                # when a later line matches its "delimiter".
                "perl -e '{{\n    print 1<<2;\n}}'\ncat <<2\npayload\n2\necho done\n",
                "    perl -e '{{\n    print 1<<2;\n}}'\n"
                "    cat <<2\npayload\n2\n    echo done\n",
                id="shift-in-multiline-quote-then-heredoc",
            ),
            pytest.param(
                "# usage: cat <<EOF\necho done\n",
                "    # usage: cat <<EOF\n    echo done\n",
                id="heredoc-in-comment",
            ),
            pytest.param(
                # Only a line that is exactly `EOF` ends a <<EOF heredoc; `\tEOF`
                # (a tab once rendered) is body text.
                "cat <<EOF\n\\tEOF\npayload\nEOF\necho done\n",
                "    cat <<EOF\n\\tEOF\npayload\nEOF\n    echo done\n",
                id="escaped-tab-before-terminator-is-body",
            ),
            pytest.param(
                "cat <<-EOF\n\\tbody\n\\tEOF\necho done\n",
                "    cat <<-EOF\n\\tbody\n\\tEOF\n    echo done\n",
                id="dash-terminator-with-escaped-tab",
            ),
            pytest.param(
                # The text after a `\n` escape lands on its own line once rendered.
                "python <<!EOF!\n    \\nprint(1)\n    \\n!EOF!\necho done\n",
                "    python <<!EOF!\n    \\nprint(1)\n    \\n!EOF!\n    echo done\n",
                id="indented-escaped-newline-terminator",
            ),
            pytest.param(
                # An empty delimiter ends at the first empty line.
                "cat <<''\nfirst\n)\n\necho done\n",
                "    cat <<''\nfirst\n)\n\n    echo done\n",
                id="empty-delimiter",
            ),
            pytest.param(
                "cat <<A <<B\na body\nA\nb body\nB\necho done\n",
                "    cat <<A <<B\na body\nA\nb body\nB\n    echo done\n",
                id="two-heredocs-on-one-line",
            ),
            pytest.param(
                # The heredoc belongs to the command inside the backticks (which
                # shfmt rewrites to $(...)).
                'x=`cat <<EOF\nhi\nEOF\n`\necho "$x"\n',
                '    x=$(\n        cat <<EOF\nhi\nEOF\n    )\n    echo "$x"\n',
                id="heredoc-in-backticks",
            ),
            pytest.param(
                "cat <<$'EOF'\nhi\nEOF\necho done\n",
                "    cat <<$'EOF'\nhi\nEOF\n    echo done\n",
                id="ansi-c-quoted-terminator",
            ),
            pytest.param(
                # `\ #` is an escaped space then `#` inside the word: no comment.
                "echo a\\ #<<EOF\nhi\nEOF\necho done\n",
                "    echo a\\ # <<EOF\nhi\nEOF\n    echo done\n",
                id="hash-after-escaped-space-is-not-a-comment",
            ),
            pytest.param(
                # `\\n` renders as a literal backslash and `n`, not a newline.
                "cat <<EOF\na\\\\nEOF\nEOF\necho done\n",
                "    cat <<EOF\na\\\\nEOF\nEOF\n    echo done\n",
                id="escaped-backslash-n-is-body",
            ),
            pytest.param(
                # Snakemake strips the command, so blanks after the last line go.
                "cat <<EOF\nhi\nEOF  \n",
                "    cat <<EOF\nhi\nEOF  \n",
                id="trailing-blanks-on-last-terminator",
            ),
            pytest.param(
                # The body starts after the whole command line, continuation included.
                "cat <<EOF \\\n    | sort\nb\na\nEOF\necho done\n",
                "    cat <<EOF | sort\nb\na\nEOF\n    echo done\n",
                id="command-line-continued-after-heredoc-start",
            ),
            pytest.param(
                # A line continuation inside the operator: bash reads `cat <<EOF`.
                "cat <<\\\nEOF\nhi\nEOF\necho done\n",
                "    cat << \\\n        EOF\nhi\nEOF\n    echo done\n",
                id="line-continuation-before-delimiter",
            ),
            pytest.param(
                # `<<` in arithmetic is a shift, even when a later heredoc body has
                # a line matching its "delimiter".
                "echo $((1<<2))\ncat <<EOF\n1\n2\nEOF\necho done\n",
                "    echo $((1 << 2))\n    cat <<EOF\n1\n2\nEOF\n    echo done\n",
                id="shift-in-arithmetic-expansion",
            ),
            pytest.param(
                "((x = (1<<2) + 1))\ncat <<EOF\n2\nEOF\necho done\n",
                "    ((x = (1 << 2) + 1))\n    cat <<EOF\n2\nEOF\n    echo done\n",
                id="shift-in-arithmetic-command",
            ),
            pytest.param(
                "echo $((1 +\n2))\ncat <<EOF\nbody\nEOF\necho done\n",
                # shfmt adds a line continuation inside the arithmetic
                "    echo $((1 + \\\n    2))\n"
                "    cat <<EOF\nbody\nEOF\n    echo done\n",
                id="arithmetic-over-two-lines",
            ),
        ],
    )
    def test_heredoc_indentation(self, body, expected_body):
        literal = f'"""\n{body}"""'
        expected = f'"""\n{expected_body}    """'
        assert format_python_string_literal(literal, target_indent=1) == expected

    def test_heredoc_terminator_at_column_zero(self):
        # <<EOF: terminator must remain at column 0 after snakefmt indentation.
        # The user writes the heredoc with the terminator at col 0 in the source.
        literal = '"""\ncat <<EOF\nsome content\nEOF\n"""'
        result = format_python_string_literal(literal, target_indent=2)
        # Command is indented; body and terminator are NOT.
        assert "        cat <<EOF\n" in result
        assert "\nsome content\n" in result
        assert "\nEOF\n" in result
        # Terminator must not be preceded by spaces on its line.
        for line in result.splitlines():
            if line.strip() == "EOF":
                assert line == "EOF", f"Terminator line is indented: {line!r}"

    def test_heredoc_with_snakemake_variable_in_command(self):
        # Snakemake {output} in the command line of a heredoc — must survive.
        literal = '"""\ncat <<EOF >{output}\nsome content\nEOF\n"""'
        result = format_python_string_literal(literal, target_indent=2)
        assert "{output}" in result
        assert "EOF\n" in result

    def test_heredoc_with_custom_delimiter_and_newlines(self):
        # Simulates a Python multi-line string containing a heredoc
        literal = '"""\npython <<!EOF!\n\\nif True:\n\npass\n\n\\n\n!EOF!\n"""'
        expected = (
            '"""\n'
            "        python <<!EOF!\n"
            "\\nif True:\n\npass\n\n\\n\n!EOF!\n"
            '        """'
        )
        assert format_python_string_literal(literal, target_indent=2) == expected

    def test_raw_string_backslash_n_is_not_an_escape(self):
        # In r"""...""" a `\n` stays a backslash and an `n`, so `a\nEOF` is body.
        literal = 'r"""\ncat <<EOF\na\\nEOF\nEOF\necho done\n"""'
        expected = 'r"""\n    cat <<EOF\na\\nEOF\nEOF\n    echo done\n    """'
        assert format_python_string_literal(literal, target_indent=1) == expected

    def test_raw_string_comment_ending_in_backslash_does_not_continue(self):
        # Bash doesn't continue a comment onto the next line, so the heredoc on
        # that line is real. (In a non-raw string Python joins the lines itself.)
        literal = 'r"""\n# comment \\\ncat <<EOF\nbody\nEOF\necho done\n"""'
        expected = (
            'r"""\n    # comment \\\n    cat <<EOF\nbody\nEOF\n    echo done\n    """'
        )
        assert format_python_string_literal(literal, target_indent=1) == expected

    def test_command_after_escaped_terminator_still_indented(self):
        # `\n!EOF!` ends the heredoc once Python turns `\n` into a newline, so the
        # command after it is ordinary shell and must be indented.
        literal = '"""\npython <<!EOF!\n\\nprint(1)\n\\n!EOF!\necho after\n"""'
        expected = (
            '"""\n'
            "        python <<!EOF!\n"
            "\\nprint(1)\n"
            "\\n!EOF!\n"
            "        echo after\n"
            '        """'
        )
        assert format_python_string_literal(literal, target_indent=2) == expected


class TestFormatPythonStringLiteralMultilineStrings:
    def test_multiline_single_quoted_string_idempotent(self):
        # Multi-line single-quoted string inside the shell block (e.g. bash -c '...')
        literal = (
            '"""\n'
            "        squashfs-mount image.sqsh:/env -- bash -c '\n"
            "            source /env/bin/activate\n"
            "            echo hello\n"
            "            '\n"
            '        """'
        )

        # First run formats the outer code and should not mangle the
        # inner string's indent
        f1 = format_python_string_literal(literal, target_indent=2)
        # Second run should produce the exact same output (idempotency)
        f2 = format_python_string_literal(f1, target_indent=2)

        assert f1 == f2

    def test_multiline_double_quoted_string_idempotent(self):
        # Multi-line double-quoted string inside the shell block (e.g. echo "...")
        literal = (
            '"""\n        echo "line 1\n        line 2\n        line 3"\n        """'
        )

        f1 = format_python_string_literal(literal, target_indent=2)
        f2 = format_python_string_literal(f1, target_indent=2)

        assert f1 == f2

    def test_multiline_backtick_string_idempotent(self):
        # Multi-line backtick string inside the shell block
        literal = (
            '"""\n        echo `line 1\n        line 2\n        line 3`\n        """'
        )

        f1 = format_python_string_literal(literal, target_indent=2)
        f2 = format_python_string_literal(f1, target_indent=2)

        assert f1 == f2

    def test_double_quote_escaping(self):
        # \" inside double quotes
        literal = '"""\n        echo "line 1 \\" still inside \\" line 2"\n        """'
        f1 = format_python_string_literal(literal, target_indent=2)
        assert '\\" still inside \\"' in f1

    def test_general_escapes(self):
        # \ in normal code
        literal = '"""\n        echo \\$foo\n        """'
        f1 = format_python_string_literal(literal, target_indent=2)
        assert "echo \\$foo" in f1

    def test_comments_diverse_boundaries(self):
        # Comment at line start, comment after space
        literal = (
            '"""\n'
            "        # start comment\n"
            "        echo foo # inline comment\n"
            '        """'
        )
        f1 = format_python_string_literal(literal, target_indent=2)
        assert "        # start comment" in f1

    def test_non_triple_quoted_string_returned_unchanged(self):
        literal = '"echo hello"'
        assert format_python_string_literal(literal, target_indent=2) == literal

    def test_newline_prepending_branches(self):
        # 1. indented content is non-empty (does not start with newline)
        literal1 = '"""\nls\n"""'
        f1 = format_python_string_literal(literal1, target_indent=2)
        assert f1.startswith('"""\n        ls')

        # 2. indented content is empty
        literal2 = '"""\n"""'
        f2 = format_python_string_literal(literal2, target_indent=2)
        assert f2 == '"""\n        """'


def test_indent_outside_multiline_strings_direct_edge_cases():
    # 1. Backtick state transition
    text = "echo `line 1\nline 2\nline 3`\n"
    res = _indent_outside_multiline_strings(text, "    ")
    assert res == "    echo `line 1\nline 2\nline 3`\n"

    # 2. Escaped backtick inside backticks
    text = "echo `line 1 \\` line 2`\n"
    res = _indent_outside_multiline_strings(text, "    ")
    assert res == "    echo `line 1 \\` line 2`\n"

    # 3. Escaped double quote inside double quotes
    text = 'echo "line 1 \\" line 2"\n'
    res = _indent_outside_multiline_strings(text, "    ")
    assert res == '    echo "line 1 \\" line 2"\n'

    # 4. Escaped backslash in normal code
    text = "echo \\\\\n"
    res = _indent_outside_multiline_strings(text, "    ")
    assert res == "    echo \\\\\n"

    # 5. Comment boundaries after control characters and inside words (valid syntax)
    text = (
        "# start comment\n"
        "echo bar;# control ;\n"
        "echo bar&# control &\n"
        "echo bar |# control |\n"
        "cat\n"
        "(# control (\n"
        "echo inside\n"
        ")# control )\n"
        "echo foo#bar\n"
    )
    res = _indent_outside_multiline_strings(text, "    ")
    assert res == (
        "    # start comment\n"
        "    echo bar;# control ;\n"
        "    echo bar&# control &\n"
        "    echo bar |# control |\n"
        "    cat\n"
        "    (# control (\n"
        "    echo inside\n"
        "    )# control )\n"
        "    echo foo#bar\n"
    )


class TestFormatPythonStringLiteralBraceGroups:
    # Issue #337: a multi-line {{ ... }} brace group is masked as a single token, so
    # shfmt never sees its inner lines. They must come back exactly as written rather
    # than gaining the block's indentation on every run.

    @pytest.mark.parametrize(
        "literal",
        [
            pytest.param(
                '"""\n'
                "        {{\n"
                "            echo bar\n"
                "        }} >{output}\n"
                '        """',
                id="multiline",
            ),
            pytest.param(
                # shfmt indents the line the brace group starts on; its inner lines
                # are left as written.
                '"""\n'
                "        if [ -s {input} ]; then\n"
                "            {{\n"
                "                echo bar\n"
                "            }} >{output}\n"
                "        fi\n"
                '        """',
                id="multiline-nested-in-if",
            ),
            pytest.param(
                '"""\n'
                "        {{\n"
                "            echo {input}\n"
                "        }} >{output}\n"
                '        """',
                id="multiline-with-placeholder-inside",
            ),
            pytest.param(
                '"""\n'
                "        {{\n"
                '            echo "line 1\n'
                '        line 2"\n'
                "        }} >{output}\n"
                '        """',
                id="multiline-with-multiline-quote-inside",
            ),
            pytest.param(
                '"""\n        {{ echo bar; }} >{output}\n        """',
                id="single-line",
            ),
            pytest.param(
                # The common Snakemake idiom: {{ }} inside a quoted, multi-line awk
                # program.
                '"""\n'
                "        awk '{{\n"
                "            print $1\n"
                "        }}' {input} >{output}\n"
                '        """',
                id="multiline-awk-program",
            ),
        ],
    )
    def test_brace_group_unchanged(self, literal):
        assert format_python_string_literal(literal, target_indent=2) == literal

    def test_multiline_brace_group_inner_lines_do_not_follow_opening_line(self):
        # Accepted trade-off (brace group bodies are opaque to shfmt): when shfmt
        # moves the opening line, the inner lines stay where they were written.
        # A second run then leaves the output unchanged.
        literal = (
            '"""\n'
            "        if true; then\n"
            "        {{\n"
            "            echo bar\n"
            "        }}\n"
            "        fi\n"
            '        """'
        )
        expected = (
            '"""\n'
            "        if true; then\n"
            "            {{\n"
            "            echo bar\n"
            "        }}\n"
            "        fi\n"
            '        """'
        )
        once = format_python_string_literal(literal, target_indent=2)
        assert once == expected
        assert format_python_string_literal(once, target_indent=2) == expected

    def test_single_line_brace_group_still_indented(self):
        literal = '"""\n{{ echo bar; }} >{output}\n"""'
        expected = '"""\n        {{ echo bar; }} >{output}\n        """'
        assert format_python_string_literal(literal, target_indent=2) == expected

    def test_heredoc_lookalike_inside_braces_does_not_stop_indenting(self):
        # `<<` inside {{ }} is not a heredoc. The indenter only sees the mask token,
        # so the lines after it are still indented.
        literal = '"""\nperl -e \'{{ print 1<<2 }}\'\necho done\n"""'
        expected = (
            '"""\n'
            "        perl -e '{{ print 1<<2 }}'\n"
            "        echo done\n"
            '        """'
        )
        assert format_python_string_literal(literal, target_indent=2) == expected
