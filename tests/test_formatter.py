"""Formatting tests

The tests implicitly assume that the input syntax is correct ie that no parsing-related
errors arise, as tested in test_parser.py.
"""

import textwrap
from collections.abc import Callable
from unittest import mock

import black
import black.parsing
import pytest

from snakefmt.exceptions import InvalidPython
from snakefmt.formatter.indent import TAB
from snakefmt.parser.grammar import global_snakemake_subautomata
from snakefmt.parser.snakemake_blocks import SnakemakeInlineArgumentBlock
from tests import setup_formatter

COMMENT_SPACING = "  "  # PEP8, minimum of two spaces for inline comments


def test_emptyInput_emptyOutput():
    formatter = setup_formatter("")

    actual = formatter.get_formatted()
    expected = ""

    assert actual == expected


class TestSimpleParamFormatting:
    def test_rule_head_backslash_continuation(self):
        snakecode = "rule \\\na:\n" f'{TAB}input: "a"\n'
        expected = "rule a:\n" f"{TAB}input:\n" f'{TAB * 2}"a",\n'
        assert setup_formatter(snakecode).get_formatted() == expected

    def test_simple_rule_one_input(self):
        stream = f'rule a:\n{TAB * 1}input: "foo.txt"'
        formatter = setup_formatter(stream)

        actual = formatter.get_formatted()
        expected = f'rule a:\n{TAB * 1}input:\n{TAB * 2}"foo.txt",\n'

        assert actual == expected

    def test_single_param_keyword_stays_on_same_line(self):
        """
        Keywords that expect a single parameter do not have newline + indent
        """
        formatter = setup_formatter(f'configfile: \n{TAB * 1}"foo.yaml"')

        actual = formatter.get_formatted()
        expected = 'configfile: "foo.yaml"\n'

        assert actual == expected

    example_shell_newline = (
        "rule a:\n"
        f'{TAB * 1}shell: "for i in $(seq 1 5);"\n'
        f'{TAB * 2}"do echo $i;"\n'
        f'{TAB * 2}"done"',
        "rule a:\n"
        f"{TAB * 1}shell:\n"
        f'{TAB * 2}"for i in $(seq 1 5);" "do echo $i;" "done"\n',
    )

    def test_shell_param_newline_indented(self):
        formatter = setup_formatter(self.example_shell_newline[0])
        assert formatter.get_formatted() == self.example_shell_newline[1]

    example_params_newline = (
        f"rule b: \n"
        f'{TAB * 1}input: "a", "b",\n'
        f'{TAB * 4}"c"\n'
        f'{TAB * 1}wrapper: "mywrapper"',
        f"rule b:\n"
        f"{TAB * 1}input:\n"
        f'{TAB * 2}"a",\n'
        f'{TAB * 2}"b",\n'
        f'{TAB * 2}"c",\n'
        f"{TAB * 1}wrapper:\n"
        f'{TAB * 2}"mywrapper"\n',
    )

    def test_single_param_keyword_in_rule_gets_newline_indented(self):
        formatter = setup_formatter(self.example_params_newline[0])
        assert formatter.get_formatted() == self.example_params_newline[1]

    example_input_threads_newline = (
        f"rule c: \n"
        f'{TAB * 1}input: "c"\n'
        f"{TAB * 1}threads:\n"
        f"{TAB * 2}20\n"
        f"{TAB * 1}default_target:\n"
        f"{TAB * 2}True\n",
        f"rule c:\n"
        f"{TAB * 1}input:\n"
        f'{TAB * 2}"c",\n'
        f"{TAB * 1}threads: 20\n"
        f"{TAB * 1}default_target: True\n",
    )

    def test_single_numeric_param_keyword_in_rule_stays_on_same_line(self):
        formatter = setup_formatter(self.example_input_threads_newline[0])
        assert formatter.get_formatted() == self.example_input_threads_newline[1]

    def test_long_comment_does_not_split_single_parameter_directive(self):
        comment = "# " + "x" * 100
        snakecode = f'configfile: "config.yaml"  {comment}\n'
        assert setup_formatter(snakecode).get_formatted() == snakecode

    def test_skip_magic_trailing_comma_applies_to_python_not_directives(self, tmp_path):
        config = tmp_path / "pyproject.toml"
        config.write_text("[tool.black]\nskip-magic-trailing-comma = true\n")
        snakecode = (
            "rule a:\n"
            '    input: "a", "b"\n'
            '    output: "c", "d"\n'
            '    message: "hi"\n'
            '    shell: "echo hi"\n'
        )
        expected = (
            "rule a:\n"
            f"{TAB}input:\n"
            f'{TAB * 2}"a",\n'
            f'{TAB * 2}"b",\n'
            f"{TAB}output:\n"
            f'{TAB * 2}"c",\n'
            f'{TAB * 2}"d",\n'
            f"{TAB}message:\n"
            f'{TAB * 2}"hi"\n'
            f"{TAB}shell:\n"
            f'{TAB * 2}"echo hi"\n'
        )
        assert (
            setup_formatter(snakecode, black_config_file=config).get_formatted()
            == expected
        )

    def test_skip_magic_trailing_comma_preserves_trailing_comment(self, tmp_path):
        config = tmp_path / "pyproject.toml"
        config.write_text("[tool.black]\nskip-magic-trailing-comma = true\n")
        snakecode = (
            "rule a:\n"
            "    params:\n"
            "        x=1,  # c\n"
            "        y=[1,2,]  # sth\n"
        )
        expected = (
            "rule a:\n"
            f"{TAB}params:\n"
            f"{TAB * 2}x=1,  # c\n"
            f"{TAB * 2}y=[1, 2],  # sth\n"
        )
        assert (
            setup_formatter(snakecode, black_config_file=config).get_formatted()
            == expected
        )

    def test_skip_magic_trailing_comma_keeps_nested_values_collapsed(self, tmp_path):
        config = tmp_path / "pyproject.toml"
        config.write_text("[tool.black]\nskip-magic-trailing-comma = true\n")
        snakecode = "rule a:\n    params: x=1, y=[1,2,]\n"
        expected = (
            "rule a:\n" f"{TAB}params:\n" f"{TAB * 2}x=1,\n" f"{TAB * 2}y=[1, 2],\n"
        )
        assert (
            setup_formatter(snakecode, black_config_file=config).get_formatted()
            == expected
        )

    def test_module_specific_keyword_formatting(self):
        formatter = setup_formatter(
            "module a: \n"
            f'{TAB * 1}snakefile: "other.smk"\n'
            f"{TAB * 1}config: config\n"
            f'{TAB * 1}prefix: "testmodule"\n'
            f'{TAB * 1}replace_prefix: {{"results/": "results/testmodule/"}}\n'
            f'{TAB * 1}meta_wrapper: "0.72.0/meta/bio/bwa_mapping"\n'
        )

        expected = (
            "module a:\n"
            f"{TAB * 1}snakefile:\n"
            f'{TAB * 2}"other.smk"\n'
            f"{TAB * 1}config:\n"
            f"{TAB * 2}config\n"
            f"{TAB * 1}prefix:\n"
            f'{TAB * 2}"testmodule"\n'
            f"{TAB * 1}replace_prefix:\n"
            f'{TAB * 2}{{"results/": "results/testmodule/"}}\n'
            f"{TAB * 1}meta_wrapper:\n"
            f'{TAB * 2}"0.72.0/meta/bio/bwa_mapping"\n'
        )

        assert formatter.get_formatted() == expected

    def test_adjacent_fstring_and_string_parameter(self):
        snakecode = 'rule a:\n    input: f"{x}" "y"\n'
        expected = 'rule a:\n    input:\n        f"{x}" "y",\n'
        assert setup_formatter(snakecode).get_formatted() == expected


class TestUseRuleFormatting:
    def test_use_rule_rule_like_indented(self):
        snakecode = (
            'include: "file.txt"\n\n\n'
            "use rule a from module with:\n"
            f"{TAB * 1}input:\n"
            f"{TAB * 2}b=2,\n"
        )
        formatter = setup_formatter(snakecode)
        assert formatter.get_formatted() == snakecode

    def test_use_rule_with_exclude(self):
        snakecode = """from snakemake.utils import min_version

min_version("6.0")


module other_workflow:
    snakefile:
        # here is a comment
        "other_workflow/Snakefile"


use rule * from other_workflow exclude ruleC as other_*
"""
        formatter = setup_formatter(snakecode)
        assert formatter.get_formatted() == snakecode

    def test_use_rule_with_multiple_excludes(self):
        snakecode = """from snakemake.utils import min_version

min_version("6.0")


module other_workflow:
    snakefile:
        # here is a comment
        "other_workflow/Snakefile"


use rule * from other_workflow exclude ruleC, foo as other_*
"""
        formatter = setup_formatter(snakecode)
        assert formatter.get_formatted() == snakecode

    def test_use_rule_no_with_two_line_indented(self):
        snakecode = 'include: "file.txt"\n\n\nuse rule * from module as module_*\n'
        formatter = setup_formatter(snakecode)
        assert formatter.get_formatted() == snakecode

    def test_use_rule_with_comment(self):
        snakecode = (
            "# Comment here\n\n\n"
            "use rule * from module as module_*  # Use these cool rules\n"
        )
        formatter = setup_formatter(snakecode)
        assert formatter.get_formatted() == snakecode

    def test_use_rule_newline_spacing(self):
        snakecode = (
            f"use rule * from module as module_*\n\n\nrule baz:\n{TAB * 1}threads: 4\n"
        )
        formatter = setup_formatter(snakecode)
        assert formatter.get_formatted() == snakecode

    def test_consecutive_use_rule_lines_get_no_blank_line(self):
        snakecode = "use rule * from m\nuse rule a from m\n"
        assert setup_formatter(snakecode).get_formatted() == snakecode

    def test_use_rule_backslash_continuation(self):
        snakecode = "use rule a from m \\\n    exclude b\n"
        expected = "use rule a from m exclude b\n"
        assert setup_formatter(snakecode).get_formatted() == expected

    def test_use_multiple_rules(self):
        snakecode = "use rule a, b from m\n"
        expected = "use rule a, b from m\n"
        assert setup_formatter(snakecode).get_formatted() == expected

    def test_use_unicode_names(self):
        for snakecode in (
            "use rule équipe from module\n",
            "use rule * from équipe\n",
            "use rule * from module exclude équipe\n",
        ):
            assert setup_formatter(snakecode).get_formatted() == snakecode

    def test_use_glob_aliases(self):
        for snakecode in (
            "use rule * from module as *_copy\n",
            "use rule * from module as copy_*\n",
            "use rule * from module as équipe_*\n",
        ):
            assert setup_formatter(snakecode).get_formatted() == snakecode

    def test_use_rule_skip_keeps_head_newline(self):
        snakecode = (
            "use rule a from m with:  # fmt: skip\n" f"{TAB}input:\n" f'{TAB * 2}"x"\n'
        )
        expected = (
            "use rule a from m with:  # fmt: skip\n" f"{TAB}input:\n" f'{TAB * 2}"x",\n'
        )
        assert setup_formatter(snakecode).get_formatted() == expected


class TestComplexParamFormatting:
    """
    Parameters are delimited with ','
    When ',' is present in other contexts, must be ignored
    """

    @pytest.mark.parametrize("sort_params", [False, True])
    @pytest.mark.parametrize(
        "value,expected",
        [
            ("f( x ) for x in y", [f"{TAB * 2}(f(x) for x in y),"]),
            (
                "f( x ) for x in y  # c",
                [f"{TAB * 2}(f(x) for x in y),  # c"],
            ),
            (
                "expand('{sample}.sorted.bam', sample=x) "
                "for x in config['samples'] if x != 'control'",
                [
                    f"{TAB * 2}(",
                    f'{TAB * 3}expand("{{sample}}.sorted.bam", sample=x)',
                    f'{TAB * 3}for x in config["samples"]',
                    f'{TAB * 3}if x != "control"',
                    f"{TAB * 2}),",
                ],
            ),
            ("(x for x in y)", [f"{TAB * 2}(x for x in y),"]),
        ],
        ids=["short", "comment", "long", "parenthesized"],
    )
    def test_bare_generator_is_parenthesized(self, value, expected, sort_params):
        """A generator needs parentheses before a comma can follow it."""
        snakecode = f'rule a:\n{TAB}input: {value}\n{TAB}output: "o"\n'
        lines = "\n".join(expected)
        expected = f'rule a:\n{TAB}input:\n{lines}\n{TAB}output:\n{TAB * 2}"o",\n'
        formatted = setup_formatter(snakecode, sort_params=sort_params).get_formatted()
        assert formatted == expected
        assert setup_formatter(formatted).get_formatted() == formatted

    @pytest.mark.parametrize(
        "params,expected",
        [
            (
                '"sth"\ni for i in j\n"sth2"',
                '"sth",\n(i for i in j),\n"sth2",',
            ),
            (
                '"sth"\ni for i in j  # c\n"sth2"',
                '"sth",\n(i for i in j),  # c\n"sth2",',
            ),
            (
                '(f(x)) for x in y\n"sth"',
                '((f(x)) for x in y),\n"sth",',
            ),
        ],
        ids=["middle", "comment", "partially-parenthesized"],
    )
    def test_bare_generator_among_missing_comma_parameters(self, params, expected):
        snakecode = "rule a:\n" f"{TAB}input:\n" + "".join(
            f"{TAB * 2}{line}\n" for line in params.splitlines()
        )
        formatted_params = "\n".join(
            f"{TAB * 2}{line}" for line in expected.splitlines()
        )
        expected_code = f"rule a:\n{TAB}input:\n{formatted_params}\n"
        formatted = setup_formatter(snakecode).get_formatted()
        assert formatted == expected_code
        assert setup_formatter(formatted).get_formatted() == formatted

    @pytest.mark.parametrize(
        "params,expected",
        [
            (
                'f(x) for x in y  # fmt: skip\n"b"',
                f"{TAB * 2}(\n{TAB * 3}f(x) for x in y  # fmt: skip\n"
                f'{TAB * 2}),\n{TAB * 2}"b",\n',
            ),
            (
                '"a"\nf(x) for x in y  # fmt: skip',
                f'{TAB * 2}"a",\n{TAB * 2}(\n{TAB * 3}'
                f"f(x) for x in y  # fmt: skip\n{TAB * 2}),\n",
            ),
            (
                "f(x) for x in y  # fmt: skip",
                f"{TAB * 2}f(x) for x in y  # fmt: skip\n",
            ),
        ],
        ids=["first", "last", "single"],
    )
    def test_bare_generator_with_fmt_skip(self, params, expected):
        snakecode = "rule a:\n" f"{TAB}input:\n" + "".join(
            f"{TAB * 2}{line}\n" for line in params.splitlines()
        )
        expected_code = f"rule a:\n{TAB}input:\n{expected}"
        formatted = setup_formatter(snakecode).get_formatted()
        assert formatted == expected_code
        assert setup_formatter(formatted).get_formatted() == formatted

    def test_bare_generator_with_skip_magic_trailing_comma(self, tmp_path):
        config = tmp_path / "pyproject.toml"
        config.write_text("[tool.black]\nskip-magic-trailing-comma = true\n")
        snakecode = 'rule a:\n    input:\n        "a"\n        i for i in j\n'
        expected = (
            "rule a:\n"
            f"{TAB}input:\n"
            f'{TAB * 2}"a",\n'
            f"{TAB * 2}(i for i in j),\n"
        )
        formatted = setup_formatter(snakecode, black_config_file=config).get_formatted()
        assert formatted == expected
        assert (
            setup_formatter(formatted, black_config_file=config).get_formatted()
            == formatted
        )

    @pytest.mark.parametrize(
        "value",
        ["f(x for x in y)", "[x for x in y]", "{x for x in y}", "lambda x: x"],
        ids=["call", "list-comprehension", "set-comprehension", "lambda"],
    )
    def test_non_generator_for_is_not_parenthesized(self, value):
        snakecode = f"rule a:\n{TAB}input: {value}\n"
        expected = f"rule a:\n{TAB}input:\n{TAB * 2}{value},\n"
        formatted = setup_formatter(snakecode).get_formatted()
        assert formatted == expected
        assert setup_formatter(formatted).get_formatted() == formatted

    def test_expand_as_param(self):
        formatter = setup_formatter(
            "rule a:\n"
            f"{TAB * 1}input: \n"
            f"{TAB * 2}"
            'expand("{f}/{p}", f = [1, 2], p = ["1", "2"])\n'
            f'{TAB * 1}output:"foo.txt","bar.txt"\n'
        )
        actual = formatter.get_formatted()

        expected = (
            "rule a:\n"
            f"{TAB * 1}input:\n"
            f"{TAB * 2}"
            'expand("{f}/{p}", f=[1, 2], p=["1", "2"]),\n'
            f"{TAB * 1}output:\n"
            f'{TAB * 2}"foo.txt",\n'
            f'{TAB * 2}"bar.txt",\n'
        )

        assert actual == expected

    def test_lambda_function_with_multiple_args_and_ifelse(self):
        snakecode = (
            f"rule a:\n"
            f"{TAB * 1}input:\n"
            f'{TAB * 2}"foo.txt",\n'
            f"{TAB * 1}resources:\n"
            f"{TAB * 2}time_min=lambda wildcards, attempt: (\n"
            f'{TAB * 3}60 * 23 if "cv" in wildcards.method else 60 * 10\n'
            f"{TAB * 2})\n"
            f"{TAB * 2}* attempt,\n"
        )
        formatter = setup_formatter(snakecode)
        actual = formatter.get_formatted()
        assert actual == snakecode

    def test_lambda_function_with_keyword_arg(self):
        snakecode = (
            f"rule a:\n"
            f"{TAB * 1}input:\n"
            f'{TAB * 2}"foo.txt",\n'
            f"{TAB * 1}resources:\n"
            f"{TAB * 2}mem_mb=lambda wildcards, attempt, mem=1000: attempt * mem,\n"
        )
        formatter = setup_formatter(snakecode)
        actual = formatter.get_formatted()
        assert actual == snakecode

    def test_lambda_function_with_input_keyword_and_nested_parentheses(self):
        """
        We need to ignore 'input:' as a recognised keyword and ',' inside brackets
        Ie, the lambda needs to be parsed as a parameter.
        """
        snakecode = (
            f"rule a:\n"
            f"{TAB * 1}input:\n"
            f'{TAB * 2}"foo.txt",\n'
            f"{TAB * 1}params:\n"
            f"{TAB * 2}"
            'obs=lambda w, input: ["{}={}".format(s, f) for s, f in zip(get(w), input.obs)],\n'  # noqa: E501  due to readability of test
            f"{TAB * 2}p2=2,\n"
        )
        formatter = setup_formatter(snakecode)

        actual = formatter.get_formatted()
        expected = snakecode
        assert actual == expected

    def test_arg_and_kwarg_unpacking(self):
        """issue 109"""
        snakecode = (
            f"rule r:\n"
            f"{TAB * 1}input:\n"
            f'{TAB * 2}*["a", "b", "c"],\n'
            f"{TAB * 2}*myfunc(a=1),\n"
            f'{TAB * 2}**{{"a": "b", "c": "d"}},\n'
            f"{TAB * 2}**myfunc(a=1, b=2),\n"
            f"{TAB * 2}**module.myfunc(a=1, b=2),\n"
        )
        formatter = setup_formatter(snakecode)
        actual = formatter.get_formatted()
        assert actual == snakecode

    def test_arg_very_looong(self):
        """issue 190"""
        snakecode = (
            "if 1:\n"
            "\n"
            " rule a:\n"
            "  input:\n"
            '   a="a",\n'
            "  run:\n"
            "   for i in range(3):\n"
            "    a = list(\n"
            '     "a",\n'
            '     "' + ("a" * 68) + '",\n'
            "    )\n"
            "    b = list(\n"
            "     ''.format(\n"
            '      "' + ("b" * 117) + '",\n'
            '      b="b"\n'
            "     )\n"
            "    )\n"
            "\n"
            " rule b:\n"
            "  shell:\n"
            '   "echo 1"\n'
            "\n"
        )
        expected = (
            f"if 1:\n"
            f"\n"
            f"{TAB * 1}rule a:\n"
            f"{TAB * 2}input:\n"
            f'{TAB * 3}a="a",\n'
            f"{TAB * 2}run:\n"
            f"{TAB * 3}for i in range(3):\n"
            f"{TAB * 4}a = list(\n"
            f'{TAB * 5}"a",\n'
            f'{TAB * 5}"' + ("a" * 68) + '",\n'
            f"{TAB * 4})\n"
            f"{TAB * 4}b = list(\n"
            f'{TAB * 5}"".format(\n'
            f'{TAB * 6}"' + ("b" * 117) + '",\n'
            f'{TAB * 6}b="b",\n'
            f"{TAB * 5})\n"
            f"{TAB * 4})\n"
            f"\n"
            f"{TAB * 1}rule b:\n"
            f"{TAB * 2}shell:\n"
            f'{TAB * 3}"echo 1"\n'
        )
        actual = setup_formatter(snakecode).get_formatted()
        assert actual == expected

    def test_param_inline_formatting_long(self):
        """issue 208"""
        snakecode = (
            f"rule call_variants:\n"
            f'{TAB * 1}output: "test"\n'
            f"{TAB * 1}threads: lambda wildcards, input: get_number_of_COBS_threads"
            "(wildcards, input, predefined_cobs_threads, streaming)\n"
            f"{TAB * 1}shell:\n"
            f'{TAB * 2}"""\n'
            f"{TAB * 2}touch {{output}}\n"
            f'{TAB * 2}"""\n'
        )
        expected = (
            f"rule call_variants:\n"
            f"{TAB * 1}output:\n"
            f'{TAB * 2}"test",\n'
            f"{TAB * 1}threads:\n"
            f"{TAB * 2}lambda wildcards, input: get_number_of_COBS_threads(\n"
            f"{TAB * 3}wildcards, input, predefined_cobs_threads, streaming\n"
            f"{TAB * 2})\n"
            f"{TAB * 1}shell:\n"
            f'{TAB * 2}"""\n'
            f"{TAB * 2}touch {{output}}\n"
            f'{TAB * 2}"""\n'
        )
        actual = setup_formatter(snakecode).get_formatted()
        assert actual == expected

    def test_param_comment_multiline(self):
        """issue 240 and 242"""
        snakecode = (
            f"rule call_variants:\n"
            f"{TAB * 1}input:\n"
            f"{TAB * 2}data=(\n"
            f"{TAB * 3}# a comment on the below\n"
            f'{TAB * 3}"input_1.txt"\n'
            f"{TAB * 3}if condition\n"
            f'{TAB * 3}else "input_2.txt"\n'
            f"{TAB * 2}),\n"
            f"{TAB * 1}threads:\n"
            f"{TAB * 2}max(\n"
            f"{TAB * 3}1,\n"
            f'{TAB * 3}int(config["params"]["call_variants"]["threads"])\n'
            f'{TAB * 3}- int(config["params"]["call_variants"]["compress-threads"]),\n'
            f"{TAB * 2})\n"
        )
        actual = setup_formatter(snakecode).get_formatted()
        assert actual == snakecode

    def test_long_comment_does_not_wrap_inline_value(self):
        """A comment must not force an otherwise fitting value onto new lines."""
        snakecode = (
            "rule a:\n"
            f"{TAB}threads: max(workflow.cores - 1, 1)  "
            "# use all available cores -1 (because of the pipe) for calling\n"
        )
        assert setup_formatter(snakecode).get_formatted() == snakecode

    def test_inline_comment_and_comment_below_value(self):
        for keyword, value in (("shell", '"echo hi"'), ("threads", "4")):
            snakecode = (
                "rule a:\n"
                f"{TAB}{keyword}:\n"
                f"{TAB * 2}{value}  # inline comment\n"
                f"{TAB * 2}# below comment\n"
            )
            assert setup_formatter(snakecode).get_formatted() == snakecode

    def test_missing_commas_are_filled(self):
        snakecode = "rule a:\n    params:\n        foo(1)\n        bar(2)\n"
        expected = f"rule a:\n{TAB}params:\n{TAB * 2}foo(1),\n{TAB * 2}bar(2),\n"
        assert setup_formatter(snakecode).get_formatted() == expected
        snakecode = 'rule a:\n    params:\n        a="file1"\n        b="file2"\n'
        expected = f'rule a:\n{TAB}params:\n{TAB * 2}a="file1",\n{TAB * 2}b="file2",\n'
        assert setup_formatter(snakecode).get_formatted() == expected
        snakecode = (
            "rule a:\n"
            "    params:\n"
            "        lambda a, b: a + b\n"
            "        foo(2)\n"
        )
        expected = (
            "rule a:\n"
            f"{TAB}params:\n"
            f"{TAB * 2}lambda a, b: a + b,\n"
            f"{TAB * 2}foo(2),\n"
        )
        assert setup_formatter(snakecode).get_formatted() == expected

    def test_missing_comma_between_inline_and_indented_parameters(self):
        snakecode = "rule a:\n    params: foo(1)\n        bar(2)\n"
        expected = f"rule a:\n{TAB}params:\n{TAB * 2}foo(1),\n{TAB * 2}bar(2),\n"
        assert setup_formatter(snakecode).get_formatted() == expected
        snakecode = 'rule a:\n    params: "foo"\n        "bar"\n'
        expected = f'rule a:\n{TAB}params:\n{TAB * 2}"foo" "bar",\n'
        assert setup_formatter(snakecode).get_formatted() == expected

    def test_inline_multiline_argument_source_reconstruction(self):
        snakecode = "rule a:\n    params: a(\n     \\\n    b)\n"
        assert setup_formatter(snakecode).get_formatted() == (
            "rule a:\n" f"{TAB}params:\n" f"{TAB * 2}a(b),\n"
        )

    def test_indented_multiline_argument_source_reconstruction(self):
        snakecode = (
            "rule a:\n" "    params:\n" "        a(\n" "         \\\n" "        b)\n"
        )
        assert setup_formatter(snakecode).get_formatted() == (
            "rule a:\n" f"{TAB}params:\n" f"{TAB * 2}a(b),\n"
        )

    def test_missing_continuation_row_keeps_parameter_boundaries(self):
        snakecode = (
            "rule a:\n"
            "    input:\n"
            '        named=("first" \\\n'
            "        \\\n"
            '        "second"), "third",\n'
        )
        expected = (
            "rule a:\n"
            f"{TAB}input:\n"
            f'{TAB * 2}"third",\n'
            f'{TAB * 2}named=("first" "second"),\n'
        )
        assert setup_formatter(snakecode, sort_params=True).get_formatted() == expected


class TestSimplePythonFormatting:
    def test_commented_snakemake_syntax_formatted_as_python_code(self):
        assert (
            setup_formatter("#configfile: 'foo.yaml'").get_formatted()
            == "# configfile: 'foo.yaml'\n"
        )

    def test_python_code_with_multi_indent_passes(self):
        python_code = f"if p:\n{TAB * 1}for elem in p:\n{TAB * 2}dothing(elem)\n"

        # test black formatting output (here, is identical)
        formatter = setup_formatter(python_code)
        actual = formatter.get_formatted()
        assert actual == python_code

    def test_python_code_with_rawString(self):
        python_code = (
            "def get_read_group(wildcards):\n"
            f'{TAB * 1}myvar = r"bytes"\n'
            f'{TAB * 1}return r"\t@RID"\n'
        )
        formatter = setup_formatter(python_code)
        assert formatter.get_formatted() == python_code

    def test_python_code_inside_run_keyword(self):
        snake_code = (
            "rule a:\n"
            f"{TAB * 1}run:\n"
            f"{TAB * 2}def s(a):\n"
            f"{TAB * 3}if a:\n"
            f'{TAB * 4}return "Hello World"\n'
        )
        formatter = setup_formatter(snake_code)
        assert formatter.get_formatted() == snake_code

    def test_line_wrapped_python_code_outside_rule(self):
        content = "list_of_lots_of_things = [1, 2, 3, 4, 5, 6]\ninclude: snakefile"
        line_length = 30
        formatter = setup_formatter(content, line_length=line_length)

        actual = formatter.get_formatted()
        expected = (
            "list_of_lots_of_things = [\n"
            f"{TAB}1,\n{TAB}2,\n{TAB}3,\n{TAB}4,\n{TAB}5,\n{TAB}6,\n"
            "]\n"
            "\n\ninclude: snakefile\n"
        )

        assert actual == expected

    def test_line_wrapped_python_code_inside_rule(self):
        content = (
            f"rule a:\n{TAB}input:\n{TAB * 2}list_of_lots_of_things = [1, 2, 3, 4, 5]"
        )
        line_length = 30
        formatter = setup_formatter(content, line_length=line_length)

        actual = formatter.get_formatted()
        expected = (
            "rule a:\n"
            f"{TAB * 1}input:\n"
            f"{TAB * 2}list_of_lots_of_things=[\n"
            f"{TAB * 3}1,\n{TAB * 3}2,\n{TAB * 3}3,\n{TAB * 3}4,\n{TAB * 3}5,\n"
            f"{TAB * 2}],\n"
        )

        assert actual == expected

    def test_decorator_is_handled_correctly(self):
        """https://github.com/snakemake/snakefmt/issues/144"""
        snakecode = (
            "# comment\n"
            "rule foo:\n"
            f"{TAB * 1}run:\n"
            f'{TAB * 2}print("")\n\n\n'
            "@contextlib.contextmanager\n"
            "def f(wildcards):\n"
            f"{TAB * 1}pass\n"
        )
        formatter = setup_formatter(snakecode)

        actual = formatter.get_formatted()
        assert actual == snakecode

    def test_fstrings(self):
        """This is relevant for python3.12"""
        snakecode = 'a = f"{1+2}" if 1 > 0 else f"{1-2}"\n'
        formatter = setup_formatter(snakecode)

        actual = formatter.get_formatted()
        assert actual == snakecode

    def test_fstring_repr_shorthand(self):
        """Issue 262. Make sure no spacing added between !r"""
        snakecode = (
            'if config.get("treefix_root", "").startswith(ROOT_FLAG):\n'
            f"{TAB * 1}print(\n"
            f"{TAB * 2}f\"Removing the flag {{ROOT_FLAT!r}} from config['treefix_root'] ; \"\n"  # noqa: E501
            f'{TAB * 2}f"consider updating the config param in the config file.",\n'
            f"{TAB * 2}file=sys.stderr,\n"
            f"{TAB * 1})\n"
        )
        formatter = setup_formatter(snakecode)

        actual = formatter.get_formatted()
        assert actual == snakecode


class TestComplexPythonFormatting:
    """
    Snakemake syntax can be nested inside python code

    As for black non-top level functions, 1 line spacing is used between
    code and keywords, and two between keyword and code.
    """

    def test_if_statement_with_snakecode_2comments_snakecode_inside(self):
        """https://github.com/snakemake/snakefmt/issues/159"""
        snakecode = (
            "if True:\n\n"
            f"{TAB * 1}ruleorder: a > b\n"
            f"{TAB * 1}# comment\n"
            f"{TAB * 1}# comment\n"
            f"{TAB * 1}ruleorder: c > d\n"
        )
        formatter = setup_formatter(snakecode)
        assert formatter.get_formatted() == snakecode

    def test_snakemake_code_inside_python_code(self):
        formatter = setup_formatter(
            "if condition:\n"
            f"{TAB * 1}rule a:\n"
            f'{TAB * 2}input: "a", "b"\n'
            "else:\n"
            f"{TAB * 1}rule b:\n"
            f'{TAB * 2}script: "c.py"'
        )
        expected = (
            "if condition:\n\n"
            f"{TAB * 1}rule a:\n"
            f"{TAB * 2}input:\n"
            f'{TAB * 3}"a",\n'
            f'{TAB * 3}"b",\n\n'
            "else:\n\n"
            f"{TAB * 1}rule b:\n"
            f"{TAB * 2}script:\n"
            f'{TAB * 3}"c.py"\n'
        )
        assert formatter.get_formatted() == expected

    def test_python_code_after_nested_snakecode_gets_formatted(self):
        snakecode = f'if condition:\n{TAB * 1}include: "a"\nb=2\n'
        formatter = setup_formatter(snakecode)
        expected = (
            "if condition:\n\n"
            f'{TAB * 1}include: "a"\n'
            "\n\nb = 2\n"  # python code gets formatted here
        )
        assert formatter.get_formatted() == expected

    def test_python_code_before_nested_snakecode_gets_formatted(self):
        snakecode = f'b=2\nif condition:\n{TAB * 1}include: "a"\n'
        formatter = setup_formatter(snakecode)
        expected = f'b = 2\nif condition:\n\n{TAB * 1}include: "a"\n'
        assert formatter.get_formatted() == expected

    def test_pythoncode_parser_based_formatting_before_snakecode(self):
        snakecode = (
            'if c["a"]is None:\n\n'  # space needed before '['
            f'{TAB * 1}include: "a"\n\n\n'
            'elif myobj.attr == "b":\n\n'
            f'{TAB * 1}include: "b"\n\n\n'
            'elif len(c["c"])==3:\n\n'  # spaces needed either side of '=='
            f'{TAB * 1}include: "c"\n'
        )

        formatter = setup_formatter(snakecode)
        expected = (
            'if c["a"] is None:\n\n'
            f'{TAB * 1}include: "a"\n\n'
            'elif myobj.attr == "b":\n\n'
            f'{TAB * 1}include: "b"\n\n'
            'elif len(c["c"]) == 3:\n\n'
            f'{TAB * 1}include: "c"\n'
        )
        assert formatter.get_formatted() == expected

    def test_nested_snakecode_python_else_does_not_fail(self):
        snakecode = (
            'if c["a"] is None:\n\n'
            f"{TAB * 1}rule a:\n"
            f'{TAB * 2}shell:""\n\n\n'
            "else:\n"  # All python from here
            f'{TAB * 1}var = "b"\n'
        )
        expected = (
            'if c["a"] is None:\n\n'
            f"{TAB * 1}rule a:\n"
            f"{TAB * 2}shell:\n"
            f'{TAB * 3}""\n\n'
            "else:\n"  # All python from here
            f'{TAB * 1}var = "b"\n'
        )
        formatter = setup_formatter(snakecode)
        assert formatter.get_formatted() == expected

    def test_multiple_rules_inside_python_code(self):
        formatter = setup_formatter(
            "if condition:\n"
            f"{TAB * 1}rule a:\n"
            f'{TAB * 2}wrapper: "a"\n'
            f"{TAB * 1}rule b:\n"
            f'{TAB * 2}script: "b"'
        )
        expected = (
            "if condition:\n\n"
            f"{TAB * 1}rule a:\n"
            f"{TAB * 2}wrapper:\n"
            f'{TAB * 3}"a"\n\n'
            f"{TAB * 1}rule b:\n"
            f"{TAB * 2}script:\n"
            f'{TAB * 3}"b"\n'
        )
        assert formatter.get_formatted() == expected

    def test_indented_consecutive_snakemake_directives(self):
        snakecode = (
            'if config["load"]:\n\n'
            f'{TAB * 1}include: "module_a.smk"\n'
            f'{TAB * 1}include: "module_b.smk"\n'
        )
        formatter = setup_formatter(snakecode)
        assert formatter.get_formatted() == snakecode

    def test_spaced_out_consecutive_dedented_directive_dedented_stays_collated(self):
        """https://github.com/snakemake/snakefmt/pull/172"""
        snakecode = (
            'if config["load"]:\n\n'
            f'{TAB * 1}include: "module_a.smk"\n\n'
            f"else:\n\n"
            f'{TAB * 1}include: "module_b.smk"\n\n\n'
            'include: "other.smk"\n'
            'include: "other2.smk"\n'
        )
        formatter = setup_formatter(snakecode)
        assert formatter.get_formatted() == snakecode

    def test_comment_support_after_python_code(self):
        snakecode = (
            'if config["a"]:\n\n'
            f'{TAB * 1}include: "module_a.smk"\n\n\n'
            f'# include: "module_b.smk"\n\n\n'
            f'if config["c"]:\n\n'
            f'{TAB * 1}include: "module_c.smk"\n'
        )
        formatter = setup_formatter(snakecode)
        assert formatter.get_formatted() == snakecode

    def test_nested_if_statements_with_comments_and_snakecode_inside(self):
        """https://github.com/snakemake/snakefmt/issues/126"""
        snakecode = (
            "# first standalone comment\n"
            "if True:\n"
            f"{TAB * 1}if True:\n\n"
            f"{TAB * 2}ruleorder: __a_ruleorder_and__  # inline comment\n"
            "\n"
            f"{TAB * 1}# second standalone comment\n"
            f'{TAB * 1}var = "anything really"\n\n'
            f"else:\n\n"
            f"{TAB * 1}# third standalone comment\n"
            f"{TAB * 1}ruleorder: some_other_order\n"
        )
        formatter = setup_formatter(snakecode)
        assert formatter.get_formatted() == snakecode

    def test_nested_if_statements_with_comments_and_snakecode_inside2(self):
        """https://github.com/snakemake/snakefmt/pull/136#issuecomment-1125130038"""
        snakecode = (
            "if True:\n\n"
            f"{TAB * 1}ruleorder: A > B\n"
            "\n"
            f"{TAB * 1}mylist = []  # inline comment\n"
            f'{TAB * 1}mystr = "a"  # inline comment\n'
        )
        formatter = setup_formatter(snakecode)
        assert formatter.get_formatted() == snakecode

    def test_nested_if_statements_with_comments_and_snakecode_inside3(self):
        """https://github.com/snakemake/snakefmt/pull/136#issuecomment-1132845522"""
        snakecode = (
            "if True:\n\n"
            f"{TAB * 1}rule with_run_directive:\n"
            f"{TAB * 2}output:\n"
            f'{TAB * 3}"test.txt",\n'
            f"{TAB * 2}run:\n"
            f"{TAB * 3}if True:\n"
            f'{TAB * 4}print("this line is in the error")\n'
            "\n"
            f'{TAB * 1}print("the indenting on this line matters")\n'
        )
        formatter = setup_formatter(snakecode)
        assert formatter.get_formatted() == snakecode

    def test_nested_if_statements_with_function_and_snakecode_inside(self):
        """https://github.com/snakemake/snakefmt/pull/136#issuecomment-1125130038"""
        snakecode = (
            "if True:\n\n"
            f"{TAB * 1}ruleorder: A > B\n\n"
            f"{TAB * 1}def myfunc():\n"
            f"{TAB * 2}pass\n"
            "\n"
            f"{TAB * 1}mylist = []\n"
        )
        formatter = setup_formatter(snakecode)
        assert formatter.get_formatted() == snakecode

    def test_nested_ifelse_statements(self):
        snakecode = (
            'if config["a"] is None:\n\n'
            f'{TAB * 1}include: "module_a_none.smk"\n\n'
            f"else:\n"
            f'{TAB * 1}if config["b"] is None:\n\n'
            f'{TAB * 2}include: "module_b.smk"\n\n'
            f"{TAB * 1}else:\n\n"
            f'{TAB * 2}include: "module_c.smk"\n'
        )
        formatter = setup_formatter(snakecode)
        assert formatter.get_formatted() == snakecode

    def test_nested_ifelse_statements_multiple_python_lines(self):
        snakecode = (
            'if config["a"] is None:\n'
            f"{TAB * 1}a = 1\n\n"
            f'{TAB * 1}include: "module_a_none.smk"\n\n'
            f"else:\n"
            f'{TAB * 1}if config["b"] is None:\n\n'
            f'{TAB * 2}include: "module_b.smk"\n\n'
            f"{TAB * 1}else:\n"
            f"{TAB * 2}b = 0\n\n"
            f'{TAB * 2}include: "module_c.smk"\n'
        )
        formatter = setup_formatter(snakecode)
        assert formatter.get_formatted() == snakecode

    def test_multiple_if_statements_with_snakecode(self):
        """https://github.com/snakemake/snakefmt/issues/239"""
        snakecode = (
            "if condition:\n"
            f'{TAB * 1}include: "my_rule.smk"\n'
            "else:\n"
            f'{TAB * 1}raise Exception("Condition not given")\n\n'
            "if other_condition:\n\n"
            f"{TAB * 1}rule other_rule:\n"
            f"{TAB * 2}input:\n"
            f'{TAB * 3}"somefile",\n'
        )
        expected = (
            "if condition:\n\n"
            f'{TAB * 1}include: "my_rule.smk"\n\n'
            "else:\n"
            f'{TAB * 1}raise Exception("Condition not given")\n\n'
            "if other_condition:\n\n"
            f"{TAB * 1}rule other_rule:\n"
            f"{TAB * 2}input:\n"
            f'{TAB * 3}"somefile",\n'
        )
        formatter = setup_formatter(snakecode)
        assert formatter.get_formatted() == expected

    def test_elif_with_snakecode(self):
        """https://github.com/snakemake/snakefmt/issues/239"""
        snakecode = (
            "if condition_1:\n\n"
            f'{TAB * 1}include: "rule_1.smk"\n\n'
            "elif condition_2:\n\n"
            f"{TAB * 1}pass\n\n"
            "else:\n\n"
            f'{TAB * 1}raise Exception("Invalid conditions")\n'
        )
        formatter = setup_formatter(snakecode)
        assert formatter.get_formatted() == snakecode


# (input, expected output) of a Snakemake keyword nested inside a Python block
NESTED_SNAKECODE = [
    pytest.param(
        f'if x:\n{TAB * 1}include: "a.smk"\n',
        f'if x:\n\n{TAB * 1}include: "a.smk"\n',
        id="include-singly-nested",
    ),
    pytest.param(
        f"if x:\n{TAB * 1}for r in y:\n\n{TAB * 2}include: r\n",
        f"if x:\n{TAB * 1}for r in y:\n\n{TAB * 2}include: r\n",
        id="include-doubly-nested",
    ),
    pytest.param(
        f'if x:\n{TAB * 1}configfile: "a.yaml"\n',
        f'if x:\n\n{TAB * 1}configfile: "a.yaml"\n',
        id="configfile-singly-nested",
    ),
    pytest.param(
        f"if x:\n{TAB * 1}for r in y:\n\n{TAB * 2}configfile: r\n",
        f"if x:\n{TAB * 1}for r in y:\n\n{TAB * 2}configfile: r\n",
        id="configfile-doubly-nested",
    ),
    pytest.param(
        f'if x:\n{TAB * 1}rule a:\n{TAB * 2}input:\n{TAB * 3}"a"\n',
        f'if x:\n\n{TAB * 1}rule a:\n{TAB * 2}input:\n{TAB * 3}"a",\n',
        id="named-rule-singly-nested",
    ),
    pytest.param(
        f"if x:\n{TAB * 1}for r in y:\n\n{TAB * 2}rule a:\n{TAB * 3}input:\n"
        f'{TAB * 4}"a"\n',
        f"if x:\n{TAB * 1}for r in y:\n\n{TAB * 2}rule a:\n{TAB * 3}input:\n"
        f'{TAB * 4}"a",\n',
        id="named-rule-doubly-nested",
    ),
    pytest.param(
        f'if x:\n{TAB * 1}rule:\n{TAB * 2}input:\n{TAB * 3}"a"\n',
        f'if x:\n\n{TAB * 1}rule:\n{TAB * 2}input:\n{TAB * 3}"a",\n',
        id="anonymous-rule-singly-nested",
    ),
    pytest.param(
        f"if x:\n{TAB * 1}for r in y:\n\n{TAB * 2}rule:\n{TAB * 3}input:\n"
        f'{TAB * 4}"a"\n',
        f"if x:\n{TAB * 1}for r in y:\n\n{TAB * 2}rule:\n{TAB * 3}input:\n"
        f'{TAB * 4}"a",\n',
        id="anonymous-rule-doubly-nested",
    ),
    pytest.param(
        f"if x:\n{TAB * 1}rule a:\n{TAB * 2}run:\n{TAB * 3}print(1)\n",
        f"if x:\n\n{TAB * 1}rule a:\n{TAB * 2}run:\n{TAB * 3}print(1)\n",
        id="rule-with-run-singly-nested",
    ),
    pytest.param(
        f"if x:\n{TAB * 1}for r in y:\n\n{TAB * 2}rule a:\n{TAB * 3}run:\n"
        f"{TAB * 4}print(1)\n",
        f"if x:\n{TAB * 1}for r in y:\n\n{TAB * 2}rule a:\n{TAB * 3}run:\n"
        f"{TAB * 4}print(1)\n",
        id="rule-with-run-doubly-nested",
    ),
]


class TestTopLevelKeywordsAfterNestedSnakecode:
    """https://github.com/snakemake/snakefmt/issues/319

    A Snakemake keyword nested inside a Python block must not change how a later
    top-level rule, or its `run:` directive, is parsed.
    """

    rule_with_run = f'rule clean:\n{TAB * 1}run:\n{TAB * 2}shell("echo hi")\n'

    @staticmethod
    def assert_formats_to(snakecode: str, expected: str) -> None:
        formatter = setup_formatter(snakecode)
        assert formatter.get_formatted() == expected
        reformatter = setup_formatter(expected)
        assert reformatter.get_formatted() == expected

    @pytest.mark.parametrize(
        ["rule_between", "formatted_rule_between"],
        [
            pytest.param("", "", id="directly"),
            pytest.param(
                f'rule other:\n{TAB * 1}input:\n{TAB * 2}"a"\n\n\n',
                f'rule other:\n{TAB * 1}input:\n{TAB * 2}"a",\n\n\n',
                id="after-plain-rule",
            ),
        ],
    )
    @pytest.mark.parametrize(["nested", "formatted_nested"], NESTED_SNAKECODE)
    def test_rule_with_run_after_nested_snakecode(
        self, nested, formatted_nested, rule_between, formatted_rule_between
    ):
        snakecode = (
            f"{nested}\n\n"
            f"{rule_between}"
            f"{self.rule_with_run}\n\n"
            f'rule after:\n{TAB * 1}input:\n{TAB * 2}"b"\n'
        )
        expected = (
            f"{formatted_nested}\n\n"
            f"{formatted_rule_between}"
            f"{self.rule_with_run}\n\n"
            f'rule after:\n{TAB * 1}input:\n{TAB * 2}"b",\n'
        )
        self.assert_formats_to(snakecode, expected)

    @pytest.mark.parametrize(
        ["top_level_keyword", "formatted_top_level_keyword"],
        [
            pytest.param(
                f'rule b:\n{TAB * 1}input: "b"\n',
                f'rule b:\n{TAB * 1}input:\n{TAB * 2}"b",\n',
                id="rule",
            ),
            pytest.param('include: "b"\n', 'include: "b"\n', id="include"),
        ],
    )
    def test_python_else_after_nested_keyword_then_top_level_keyword(
        self, top_level_keyword, formatted_top_level_keyword
    ):
        snakecode = (
            "if x:\n"
            f'{TAB * 1}include: "a"\n'
            "else:\n"
            f"{TAB * 1}y = 1\n"
            f"{top_level_keyword}"
        )
        expected = (
            "if x:\n\n"
            f'{TAB * 1}include: "a"\n\n'
            "else:\n"
            f"{TAB * 1}y = 1\n\n\n"
            f"{formatted_top_level_keyword}"
        )
        self.assert_formats_to(snakecode, expected)

    @pytest.mark.parametrize(["nested", "formatted_nested"], NESTED_SNAKECODE)
    def test_fmt_off_sort_in_top_level_rule_after_nested_snakecode(
        self, nested, formatted_nested
    ):
        rule = (
            "rule all:\n"
            f"{TAB}params: p=1\n"
            f"{TAB}threads: 4\n"
            f"{TAB}# fmt: off[sort]\n"
            f"{TAB}log: 'log.txt'\n"
            f"{TAB}output: 'out.txt'\n"
            f"{TAB}# fmt: on[sort]\n"
            f"{TAB}# Important input\n"
            f"{TAB}input: 'in.txt'\n"
            f"{TAB}name: 'myrule'\n"
        )
        formatted_rule = (
            "rule all:\n"
            f"{TAB}threads: 4\n"
            f"{TAB}params:\n"
            f"{TAB * 2}p=1,\n"
            f"{TAB}# fmt: off[sort]\n"
            f"{TAB}log:\n"
            f'{TAB * 2}"log.txt",\n'
            f"{TAB}output:\n"
            f'{TAB * 2}"out.txt",\n'
            f"{TAB}# fmt: on[sort]\n"
            f"{TAB}name:\n"
            f'{TAB * 2}"myrule"\n'
            f"{TAB}# Important input\n"
            f"{TAB}input:\n"
            f'{TAB * 2}"in.txt",\n'
        )
        expected = f"{formatted_nested}\n\n{formatted_rule}"
        formatter = setup_formatter(f"{nested}\n\n{rule}", sort_params=True)
        assert formatter.get_formatted() == expected
        assert setup_formatter(expected, sort_params=True).get_formatted() == expected


class TestStringFormatting:
    """Naming: tpq = triple quoted string"""

    def test_param_with_string_mixture_retabbed_and_string_normalised(self):
        snakecode = (
            "rule a:\n"
            f"{TAB * 1}message:\n"
            f'{TAB * 2}"""Hello"""\n'
            f"{TAB * 2}'''    a string'''\n"
            f'{TAB * 3}"World"\n'
            f'{TAB * 3}"""    Yes"""\n'
        )
        expected = (
            "rule a:\n"
            f"{TAB * 1}message:\n"
            f'{TAB * 2}"""Hello""" """    a string""" "World" """    Yes"""\n'
        )
        formatter = setup_formatter(snakecode)
        assert formatter.get_formatted() == expected

    def test_keyword_with_tpq_inside_expression_left_alone(self):
        snakecode = f'rule test:\n{TAB * 1}run:\n{TAB * 2}shell(f"""shell stuff""")\n'
        formatter = setup_formatter(snakecode)
        assert formatter.get_formatted() == snakecode

    def test_r_and_fstring_tpq_supported(self):
        """Deliberately tests for consecutive r/f strings and with
        single or double quotes"""
        for preceding in {"r", "f"}:
            snakecode = (
                "rule top:\n"
                f"{TAB * 1}shell:\n"
                f'{TAB * 2}{preceding}"""\n'
                f"{TAB * 2}Multi_line\n"
                f'{TAB * 2}"""\n'
                f'{TAB * 2}{preceding}"""\n'
                f"{TAB * 2}Other multi_line\n"
                f'{TAB * 2}"""\n'
            )
            assert setup_formatter(snakecode).get_formatted() == snakecode
            snakecode2 = snakecode.replace('"""', "'''")
            # Black normalizes triple quotes to """
            assert setup_formatter(snakecode2).get_formatted() == snakecode

    def test_tpq_alignment_and_keep_relative_indenting(self):
        snakecode = '''
rule a:
  shell:
    """Starts here
  Hello
    World
  \t\tTabbed
    """
'''
        formatter = setup_formatter(snakecode)

        # Tabs are string content: preserve them rather than expanding to spaces.
        expected = f'''rule a:
{TAB * 1}shell:
{TAB * 2}"""Starts here
{TAB * 0}  Hello
{TAB * 1}World
  \t\tTabbed
{TAB * 1}"""
'''
        assert formatter.get_formatted() == expected

    def test_tpq_alignment_and_keep_relative_indenting_for_r_string(self):
        snakecode = '''rule one:
    output:
        out_file="out.txt",
    shell:
        r"""
cat <<'EOF'> tmp.txt

touch {output}

EOF
bash tmp.txt
        """
'''
        formatter = setup_formatter(snakecode)

        assert formatter.get_formatted() == snakecode

    def test_tpq_alignment_and_keep_relative_indenting_for_multiline_string(self):
        snakecode = (
            "rule a:\n"
            f'{TAB * 1}shell: """\n'
            f'{TAB * 2}python -c "\n'
            f"{TAB * 0}if True:\n"
            f"{TAB * 1}print('Hello, world!')\n"
            f'{TAB * 2}"""'
        )
        formatter = setup_formatter(snakecode)
        expected = (
            "rule a:\n"
            f"{TAB * 1}shell:\n"
            f'{TAB * 2}"""\n'
            f'{TAB * 2}python -c "\n'
            f"{TAB * 0}if True:\n"
            f"{TAB * 1}print('Hello, world!')\n"
            f'{TAB * 2}"""\n'
        )

        assert formatter.get_formatted() == expected

    def test_single_quoted_multiline_string_proper_tabbing(self):
        snakecode = f"""
rule a:
{TAB * 1}shell:
{TAB * 2}"(kallisto quant \\
        --pseudobam \\
        input > output) \\
        2> log.stderr"
"""
        formatter = setup_formatter(snakecode)
        expected = f"""rule a:
{TAB * 1}shell:
{TAB * 2}"(kallisto quant \\
{TAB * 2}--pseudobam \\
{TAB * 2}input > output) \\
{TAB * 2}2> log.stderr"
"""
        assert formatter.get_formatted() == expected

    def test_docstrings_get_retabbed_for_snakecode_only(self):
        snakecode = '''def f():
  """Does not do
  much
"""
  pass


rule a:
  """The rule a
"""
  message:
    "a"
'''
        formatter = setup_formatter(snakecode)
        expected = f'''def f():
{TAB * 1}"""Does not do
{TAB * 1}much
{TAB * 1}"""
{TAB * 1}pass


rule a:
{TAB * 1}"""The rule a\"\"\"
{TAB * 1}message:
{TAB * 2}"a"
'''
        assert formatter.get_formatted() == expected

    def test_multiline_docstring_inside_rule_preserves_indentation(self):
        """https://github.com/snakemake/snakefmt/issues/303"""
        snakecode = (
            "rule test:\n"
            f'{TAB * 1}"""\n'
            f"{TAB * 1}Comment\n"
            f'{TAB * 1}"""\n'
            f"{TAB * 1}input:\n"
            f'{TAB * 2}"test.txt",\n'
        )
        formatter = setup_formatter(snakecode)
        assert formatter.get_formatted() == snakecode

    def test_multiline_docstring_inside_checkpoint_preserves_indentation(self):
        """https://github.com/snakemake/snakefmt/issues/303"""
        snakecode = (
            "checkpoint test:\n"
            f'{TAB * 1}"""\n'
            f"{TAB * 1}Checkpoint comment\n"
            f'{TAB * 1}"""\n'
            f"{TAB * 1}input:\n"
            f'{TAB * 2}"test.txt",\n'
        )
        formatter = setup_formatter(snakecode)
        assert formatter.get_formatted() == snakecode

    def test_single_line_docstring_inside_rule_remains_intact(self):
        """https://github.com/snakemake/snakefmt/issues/303"""
        snakecode = (
            "rule test:\n"
            f'{TAB * 1}"""Comment"""\n'
            f"{TAB * 1}input:\n"
            f'{TAB * 2}"test.txt",\n'
        )
        formatter = setup_formatter(snakecode)
        assert formatter.get_formatted() == snakecode

    def test_multiline_docstring_with_blank_line_inside_rule(self):
        """A blank line inside a docstring stays empty (no trailing whitespace)"""
        snakecode = (
            "rule test:\n"
            f'{TAB * 1}"""\n'
            f"{TAB * 1}First paragraph.\n"
            "\n"
            f"{TAB * 1}Second paragraph.\n"
            f'{TAB * 1}"""\n'
            f"{TAB * 1}input:\n"
            f'{TAB * 2}"test.txt",\n'
        )
        # The expected output equals the input: the blank line stays a bare "\n".
        formatter = setup_formatter(snakecode)
        assert formatter.get_formatted() == snakecode

    def test_multiline_docstring_preserves_relative_indentation(self):
        """Indented lines within a docstring keep their relative indentation"""
        snakecode = (
            "rule test:\n"
            f'{TAB * 1}"""\n'
            f"{TAB * 1}Summary line.\n"
            f"{TAB * 2}Indented detail.\n"
            f'{TAB * 1}"""\n'
            f"{TAB * 1}input:\n"
            f'{TAB * 2}"test.txt",\n'
        )
        formatter = setup_formatter(snakecode)
        assert formatter.get_formatted() == snakecode

    def test_docstring_followed_by_comment_has_no_blank_line(self):
        """Master inserted a blank line here only because Black treated the rule
        docstring as a module-level docstring. The block formatter does not
        reproduce that side effect."""
        snakecode = (
            "rule test:\n"
            f'{TAB * 1}"""\n'
            f"{TAB * 1}Comment\n"
            f'{TAB * 1}"""\n'
            f"{TAB * 1}# trailing comment\n"
            f"{TAB * 1}input:\n"
            f'{TAB * 2}"test.txt",\n'
        )
        assert setup_formatter(snakecode).get_formatted() == snakecode

    def test_multiline_docstring_with_same_line_comment_inside_rule(self):
        """Closing quote with same-line comment is formatted correctly"""
        snakecode = (
            "rule test:\n"
            f'{TAB * 1}"""\n'
            f"{TAB * 1}Comment\n"
            f'{TAB * 1}""" # comment\n'
            f"{TAB * 1}input:\n"
            f'{TAB * 2}"test.txt",\n'
        )
        expected = (
            "rule test:\n"
            f'{TAB * 1}"""\n'
            f"{TAB * 1}Comment\n"
            f'{TAB * 1}"""  # comment\n'
            f"{TAB * 1}input:\n"
            f'{TAB * 2}"test.txt",\n'
        )
        formatter = setup_formatter(snakecode)
        assert formatter.get_formatted() == expected

    def test_collapsing_docstring_inside_rule_keeps_black_normalisation(self):
        """Black still collapses a single-line docstring; indentation is preserved"""
        snakecode = (
            "rule a:\n"
            f'{TAB * 1}"""The rule a\n'
            f'{TAB * 1}"""\n'
            f"{TAB * 1}input:\n"
            f'{TAB * 2}"test.txt",\n'
        )
        expected = (
            "rule a:\n"
            f'{TAB * 1}"""The rule a"""\n'
            f"{TAB * 1}input:\n"
            f'{TAB * 2}"test.txt",\n'
        )
        formatter = setup_formatter(snakecode)
        assert formatter.get_formatted() == expected

    def test_multiline_docstring_inside_nested_rule_preserves_indentation(self):
        """A docstring in a rule nested under an if-block keeps its deeper indent"""
        snakecode = (
            "if True:\n"
            f"{TAB * 1}rule test:\n"
            f'{TAB * 2}"""\n'
            f"{TAB * 2}Nested comment\n"
            f'{TAB * 2}"""\n'
            f"{TAB * 2}input:\n"
            f'{TAB * 3}"test.txt",\n'
        )
        # snakefmt inserts a blank line after the `if True:` header.
        expected = (
            "if True:\n"
            "\n"
            f"{TAB * 1}rule test:\n"
            f'{TAB * 2}"""\n'
            f"{TAB * 2}Nested comment\n"
            f'{TAB * 2}"""\n'
            f"{TAB * 2}input:\n"
            f'{TAB * 3}"test.txt",\n'
        )
        formatter = setup_formatter(snakecode)
        assert formatter.get_formatted() == expected

    def test_shell_mixed_string_types(self):
        """https://github.com/snakemake/snakefmt/issues/129"""
        snakecode = (
            "rule:\n"
            f"{TAB * 1}shell:\n"
            f'{TAB * 2}("conditional prefix" if True else "") +\n'
            f'{TAB * 2}"""\\\n'
            f"{TAB * 2}cmd\n"
            f'{TAB * 2}"""\n'
        )
        expected = (
            "rule:\n"
            f"{TAB * 1}shell:\n"
            f'{TAB * 2}("conditional prefix" if True else "") + """\\\n'
            f"{TAB * 2}cmd\n"
            f'{TAB * 2}"""\n'
        )
        formatter = setup_formatter(snakecode)
        assert formatter.get_formatted() == expected

    def test_shell_interspersed_comments(self):
        """https://github.com/snakemake/snakefmt/issues/193"""
        snakecode = (
            "rule:\n"
            f"{TAB * 1}shell:\n"
            f"{TAB * 2}# Concatenate all the files together\n"
            f'{TAB * 2}"cat {{input:q}} 2> {{log.cat:q}} | "\n'
            f"{TAB * 2}# Coordinate sort everything\n"
            f'{TAB * 2}+"sortBed 2> {{log.sort:q}} | "\n'
            f"{TAB * 2}# Merge overlapping coordinates into individual expanded records\n"  # noqa: E501
            f'{TAB * 2}+"mergeBed 2> {{log.merge:q}} 1> {{output:q}}"\n'
        )
        expected = (
            "rule:\n"
            f"{TAB * 1}shell:\n"
            f"{TAB * 2}# Concatenate all the files together\n"
            f'{TAB * 2}"cat {{input:q}} 2> {{log.cat:q}} | "\n'
            f"{TAB * 2}# Coordinate sort everything\n"
            f'{TAB * 2}+ "sortBed 2> {{log.sort:q}} | "\n'
            f"{TAB * 2}# Merge overlapping coordinates into individual expanded records\n"  # noqa: E501
            f'{TAB * 2}+ "mergeBed 2> {{log.merge:q}} 1> {{output:q}}"\n'
        )
        formatter = setup_formatter(snakecode)
        assert formatter.get_formatted() == expected

    def test_tpq_inside_run_block(self):
        snakecode = """rule cutadapt:
    input:
        "a.txt",
    output:
        "b.txt",
    run:
        if True:
            shell(\"\"\"
            cutadapt \
                -m 30 \
                {input} \
                -o {output}
            \"\"\")
        else:
            shell(\"\"\"
            cutadapt \
                {input} \
                -o {output}
            \"\"\")
"""
        formatter = setup_formatter(snakecode)

        assert formatter.get_formatted() == snakecode

    def test_fstring_with_double_braces_in_input(self):
        """https://github.com/snakemake/snakefmt/issues/207"""
        snakecode = (
            "rule align:\n"
            f"{TAB * 1}input:\n"
            f'{TAB * 2}sequences="results/{{build_name}}/filtered.fasta",\n'
            f"{TAB * 1}params:\n"
            f"{TAB * 2}"
            + 'translation_template=lambda w: f"{w.build_name}/{{cds}}.fasta",\n'
        )
        formatter = setup_formatter(snakecode)
        assert formatter.get_formatted() == snakecode

    def test_fstring_with_double_braces_in_python_code(self):
        """https://github.com/snakemake/snakefmt/issues/215"""
        snakecode = (
            "def get_test_regions(wildcards):\n"
            f'{TAB * 1}benchmark = config["variant-calls"][wildcards.callset]["benchmark"]\n'  # noqa: E501
            f'{TAB * 1}return f"resources/regions/{{benchmark}}/test-regions.cov-{{{{cov}}}}.bed"\n'  # noqa: E501
        )
        formatter = setup_formatter(snakecode)
        assert formatter.get_formatted() == snakecode

    def test_fstring_spacing_of_consecutive_braces(self):
        """https://github.com/snakemake/snakefmt/issues/222"""
        snakecode = 'f"{var1}{var2}"\n'
        formatter = setup_formatter(snakecode)
        assert formatter.get_formatted() == snakecode

    def test_multiline_string_preserved(self):
        snakecode = (
            f'rule a:\n{TAB * 1}shell:\n{TAB * 2}"""\n{TAB * 2}cmd\n{TAB * 2}"""\n'
        )
        assert setup_formatter(snakecode).get_formatted() == snakecode

    @pytest.mark.parametrize(
        "first_line", ['"""My workflow."""', 'r"""My workflow."""', "-1"]
    )
    def test_first_token_of_file_is_not_indented(self, first_line):
        """https://github.com/snakemake/snakefmt/issues/352"""
        snakecode = f'{first_line}\n\n\nrule a:\n{TAB * 1}input:\n{TAB * 2}"a.txt",\n'
        formatter = setup_formatter(snakecode)
        assert formatter.get_formatted() == snakecode

    def test_line_continued_at_column_zero_keeps_its_space(self):
        snakecode = 'f"{a if b else\\\nc}"\n'
        formatter = setup_formatter(snakecode)
        assert formatter.get_formatted() == snakecode

    def test_fstring_with_equal_sign_inside_function_call(self):
        """https://github.com/snakemake/snakefmt/issues/220"""
        snakecode = 'test = f"job_properties: {json.dumps(job_properties, indent=4)}"\n'
        formatter = setup_formatter(snakecode)
        assert formatter.get_formatted() == snakecode

    def test_fstring_with_list_comprehension_inside_function_call(self):
        """https://github.com/snakemake/snakefmt/issues/227"""
        snakecode = (
            "rule subsample:\n"
            f"{TAB * 1}input:\n"
            f"{TAB * 2}f\"{{' '.join([i for i in range(10)])}}\",\n"
        )
        formatter = setup_formatter(snakecode)
        assert formatter.get_formatted() == snakecode

    @pytest.mark.parametrize(
        "character",
        ["\x0c", "\x0b", "\x1c", "\x1d", "\x1e", "\x85", "\u2028", "\u2029"],
    )
    def test_line_separator_inside_string_is_not_dropped(self, character):
        snakecode = (
            "rule a:\n"
            f"{TAB}shell:\n"
            f"{TAB * 2}'''\n"
            f"{TAB * 2}echo a{character}echo b\n"
            f"{TAB * 2}'''\n"
        )
        formatted = setup_formatter(snakecode).get_formatted()
        assert f"echo a{character}echo b" in formatted

    def test_hash_inside_string_does_not_split_expression(self):
        snakecode = 'rule a:\n    message: "Step #1: " + "go"\n'
        expected = f'rule a:\n{TAB}message:\n{TAB * 2}"Step #1: " + "go"\n'
        assert setup_formatter(snakecode).get_formatted() == expected


class TestReformatting_SMK_BREAK:
    """
    Cases where snakemake v5.13.0 raises errors, but snakefmt reformats
    such that snakemake then runs fine
    """

    def test_key_value_parameter_repositioning(self):
        """Key/val params can occur before positional params"""
        formatter = setup_formatter(
            f'rule a:\n{TAB * 1}input:\n{TAB * 2}a="b",\n{TAB * 2}"c"\n'
        )
        expected = f'rule a:\n{TAB * 1}input:\n{TAB * 2}"c",\n{TAB * 2}a="b",\n'
        assert formatter.get_formatted() == expected


class TestCommentTreatment:
    def test_comment_after_parameter_keyword_twonewlines(self):
        snakecode = 'include: "a"\n# A comment\n'
        formatter = setup_formatter(snakecode)
        expected = 'include: "a"\n\n\n# A comment\n'
        assert formatter.get_formatted() == expected

    def test_comment_after_keyword_kept(self):
        snakecode = f"rule a:  # A comment \n{TAB * 1}threads: 4\n"
        formatted = f"rule a:  # A comment\n{TAB * 1}threads: 4\n"
        formatter = setup_formatter(snakecode)
        assert formatter.get_formatted() == formatted

    def test_comments_after_parameters_kept(self):
        snakecode = (
            f"rule a:\n"
            f"{TAB * 1}input:\n"
            f'{TAB * 2}"myparam",  # a comment\n'
            f'{TAB * 2}b="param2",  # another comment\n'
        )
        formatter = setup_formatter(snakecode)
        assert formatter.get_formatted() == snakecode

    def test_comments_PEP8_spaced_and_aligned(self):
        snakecode = (
            f"rule a:\n"
            f"{TAB * 1}input:\n"
            f'{TAB * 2}"myparam",{COMMENT_SPACING * 2}# a comment\n'
            f"{TAB * 2}    # another comment\n"
        )
        expected = (
            f"rule a:\n"
            f"{TAB * 1}input:\n"
            f'{TAB * 2}"myparam",{COMMENT_SPACING}# a comment\n'
            f"{TAB * 2}# another comment\n"
        )

        formatter = setup_formatter(snakecode)
        assert formatter.get_formatted() == expected

    def test_comment_outside_keyword_context_stays_untouched(self):
        snakecode = f"rule a:\n{TAB * 1}run:\n{TAB * 2}f()\n\n\n# A comment\n"
        formatter = setup_formatter(snakecode)
        assert formatter.get_formatted() == snakecode

    def test_comment_below_paramkeyword_is_normalised(self):
        snakecode = (
            "rule all:\n"
            f"{TAB * 1}input:\n"
            f"{TAB * 2}# A list of inputs\n"
            f"{TAB * 2}elem1,  #The first elem\n"
            f"{TAB * 2}elem1,  #The second elem\n"
        )
        formatted = (
            "rule all:\n"
            f"{TAB * 1}input:\n"
            f"{TAB * 2}# A list of inputs\n"
            f"{TAB * 2}elem1,  # The first elem\n"
            f"{TAB * 2}elem1,  # The second elem\n"
        )
        formatter = setup_formatter(snakecode)
        assert formatter.get_formatted() == formatted

    @pytest.mark.xfail(
        reason="""This is non-trivial to implement, and black does no align the comments
        like this, but places them two spaces after each line. See #86."""
    )
    def test_aligned_comments_stay_untouched(self):
        snakecode = (
            "rule eval:                             # [hide]\n"
            f"{TAB * 1}output:                      # [hide]\n"
            f'{TAB * 2}directory("resources/eval"), # [hide]\n'
            f"{TAB * 1}wrapper:                     # [hide]\n"
            f'{TAB * 2}"master/bio/benchmark/eval"  # [hide]\n'
        )
        formatter = setup_formatter(snakecode)
        assert formatter.get_formatted() == snakecode

    def test_comments_above_parameter_keyword_stay_untouched(self):
        snakecode = (
            "rule all:\n"
            f"{TAB * 1}params:\n"
            f'{TAB * 2}extra="",  # optional\n'
            f"{TAB * 1}# comment1 above resources\n"
            f"{TAB * 1}# comment2 above resources\n"
            f"{TAB * 1}resources:\n"
            f"{TAB * 2}mem_mb=1024,\n"
        )
        formatter = setup_formatter(snakecode)
        assert formatter.get_formatted() == snakecode

    def test_inline_formatted_params_relocate_inline_comments(self):
        snakecode = (
            "include: # Include\n"
            f"{TAB * 1}file.txt\n\n\n"
            "rule all:\n"
            f"{TAB * 1}threads:  # Threads 1\n"
            f"{TAB * 2}8  # Threads 2\n"
        )
        expected = (
            "# Include\n"
            f"include: file.txt\n\n\n"
            "rule all:\n"
            f"{TAB * 1}# Threads 1\n"
            f"{TAB * 1}threads: 8  # Threads 2\n"
        )
        formatter = setup_formatter(snakecode)
        assert formatter.get_formatted() == expected

    def test_multiline_string_line_starting_with_hash_is_not_relocated(self):
        snakecode = (
            "rule all:\n" f"{TAB * 1}threads:  # note\n" f'{TAB * 2}"""a\n' '#b"""\n'
        )
        formatter = setup_formatter(snakecode)
        assert formatter.get_formatted() == snakecode

    def test_preceding_comments_in_inline_formatted_params_get_relocated(self):
        snakecode = (
            "rule all:\n"
            f"{TAB * 1}# Threads1\n"
            f"{TAB * 1}threads: # Threads2\n"
            f"{TAB * 2}# Threads3\n"
            f"{TAB * 2}8  # Threads 4\n"
        )
        expected = (
            "rule all:\n"
            f"{TAB * 1}# Threads1\n"
            f"{TAB * 1}# Threads2\n"
            f"{TAB * 1}# Threads3\n"
            f"{TAB * 1}threads: 8  # Threads 4\n"
        )
        formatter = setup_formatter(snakecode)
        assert formatter.get_formatted() == expected

    def test_inline_comments_are_normalised(self):
        snakecode = (
            "rule all:\n"
            f"{TAB * 1}input:\n"
            f"{TAB * 2}p=2,\n"
            f"{TAB * 2}#comment1\n"
            f"{TAB * 2}#comment2\n"
        )
        formatted = (
            "rule all:\n"
            f"{TAB * 1}input:\n"
            f"{TAB * 2}p=2,\n"
            f"{TAB * 2}# comment1\n"
            f"{TAB * 2}# comment2\n"
        )
        formatter = setup_formatter(snakecode)
        assert formatter.get_formatted() == formatted

    def test_snakecode_after_indented_comment_does_not_get_unindented(self):
        """https://github.com/snakemake/snakefmt/issues/159#issue-1441174995"""
        snakecode = (
            'if config.get("s3_dst"):\n\n'
            f'{TAB * 1}include: "workflow/rule1.smk"\n'
            f'{TAB * 1}include: "workflow/rule2.smk"\n'
            f"{TAB * 1}# a comment\n"
            f"{TAB * 1}# further comment\n"
            f'{TAB * 1}include: "workflow/rule3.smk"\n'
        )
        formatter = setup_formatter(snakecode)
        assert formatter.get_formatted() == snakecode

    def test_comments_after_params_maintain_indentation(self):
        """https://github.com/snakemake/snakefmt/issues/160"""
        snakecode = (
            "if True:\n\n"
            f'{TAB * 1}include: "workflow.smk"\n'
            "\n"
            f"{TAB * 1}# indented comment\n"
        )
        formatter = setup_formatter(snakecode)
        assert formatter.get_formatted() == snakecode

    def test_comment_in_run_block_at_start(self):
        """https://github.com/snakemake/snakefmt/issues/169#issuecomment-1361067856"""
        snakecode = (
            "rule foo:\n"
            f"{TAB * 1}input:\n"
            f"{TAB * 2}[],\n"
            f"{TAB * 1}run:\n"
            f"{TAB * 2}# some comment\n"
            f"{TAB * 2}y = 1\n"
            f"{TAB * 2}if True:\n"
            f"{TAB * 3}x = 3\n"
        )
        formatter = setup_formatter(snakecode)
        assert formatter.get_formatted() == snakecode

    def test_two_comments_in_rule_at_start(self):
        """https://github.com/snakemake/snakefmt/issues/169#issue-1505309440"""
        snakecode = (
            "if x:\n\n"
            f"{TAB * 1}rule a:\n"
            f"{TAB * 2}# test\n"
            f"{TAB * 2}# test\n"
            f"{TAB * 2}output:\n"
            f'{TAB * 3}touch("data/a.txt"),\n'
        )
        formatter = setup_formatter(snakecode)
        assert formatter.get_formatted() == snakecode

    def test_two_comments_in_global_context(self):
        """https://github.com/snakemake/snakefmt/issues/169#issuecomment-1365540999"""
        snakecode = (
            'configfile: "config.yaml"\n\n\n# AAA\n# BBB\n\nBATCH = "20220202"\n'
        )
        formatter = setup_formatter(snakecode)
        assert formatter.get_formatted() == snakecode

    def test_comment_documenting_onstart(self):
        """https://github.com/snakemake/snakefmt/issues/169#issuecomment-1404268174"""
        snakecode = (
            "onstart:\n"
            f"{TAB * 1}# comment\n"
            f"{TAB * 1}shell(\n"
            f"{TAB * 2}f\"./bin/notify-on-start {{config.get('build_name', 'unknown')}} {{SLACK_TS_FILE}}\"\n"  # noqa: E501  due to readability of test
            f"{TAB * 1})\n"
        )
        formatter = setup_formatter(snakecode)
        assert formatter.get_formatted() == snakecode

    def test_comment_normalisation_and_trailing_whitespace(self):
        snakecode = (
            "rule a:\n" '    input: "a",   #foo   \n' '    output: "b",  #bar\t\n'
        )
        expected = (
            "rule a:\n"
            f"{TAB}input:\n"
            f'{TAB * 2}"a",  # foo\n'
            f"{TAB}output:\n"
            f'{TAB * 2}"b",  # bar\n'
        )
        assert setup_formatter(snakecode).get_formatted() == expected

    @pytest.mark.parametrize("character", ["\x0c", "\x85"])
    def test_line_separator_in_comment_does_not_become_code(self, character):
        snakecode = (
            "rule a:\n"
            '    input: "a"\n'
            f'# x{character}os.remove("data")\n'
            "rule b:\n"
            '    input: "b"\n'
        )
        formatted = setup_formatter(snakecode).get_formatted()
        assert f'# x{character}os.remove("data")\n' in formatted
        assert '\n\nos.remove("data")\n' not in formatted


class TestNewlineSpacing:
    def test_parameter_keyword_spacing_above(self):
        formatter = setup_formatter('b = 2\nconfigfile: "config.yaml"')

        actual = formatter.get_formatted()
        expected = 'b = 2\n\n\nconfigfile: "config.yaml"\n'

        assert actual == expected

    def test_parameter_keyword_spacing_below(self):
        snakecode = 'configfile: "config.yaml"\nreport: "report.rst"\n'
        formatter = setup_formatter(snakecode)
        expected = 'configfile: "config.yaml"\n\n\nreport: "report.rst"\n'

        assert formatter.get_formatted() == expected

    def test_repeated_parameter_keyword_no_spacing(self):
        """
        For keywords that expect a single parameter in the global context,
        (eg: 'configfile', 'include'), if they occur consecutively, do not
        double-space them.
        """
        global_single_param_keywords = [
            keyval[0]
            for keyval in global_snakemake_subautomata.items()
            if issubclass(keyval[1], SnakemakeInlineArgumentBlock)
        ]
        snakecode = '{keyword_param}: "value1"\n{keyword_param}: "value2"\n'
        for keyword in global_single_param_keywords:
            replaced = snakecode.format(keyword_param=keyword)
            formatter = setup_formatter(replaced)
            assert formatter.get_formatted() == replaced

    def test_repeated_parameter_keyword_comment_in_between_no_spacing(self):
        snakecode = 'include: "a"\n# A comment\n # c2\ninclude: "b"\n'
        expected = 'include: "a"\n# A comment\n# c2\ninclude: "b"\n'
        assert setup_formatter(snakecode).get_formatted() == expected

    def test_repeated_parameter_keyword_spaced_comment_in_between_spacing(self):
        snakecode = 'include: "a"\n\n# A lone comment\n\ninclude: "b"\n'
        expected = 'include: "a"\n\n\n# A lone comment\n\n\ninclude: "b"\n'
        assert setup_formatter(snakecode).get_formatted() == expected

    def test_repeated_parameter_keyword_code_in_between_spacing(self):
        snakecode = 'include: "a"\n\n\nfoo = 2\n\n\ninclude: "b"\n'
        assert setup_formatter(snakecode).get_formatted() == snakecode

    def test_double_spacing_for_rules(self):
        formatter = setup_formatter(f"""above_rule = "2spaces"
rule a:
{TAB * 1}threads: 1



rule b:
{TAB * 1}threads: 2
below_rule = "2spaces"
""")

        expected = f"""above_rule = "2spaces"


rule a:
{TAB * 1}threads: 1


rule b:
{TAB * 1}threads: 2


below_rule = "2spaces"
"""
        actual = formatter.get_formatted()

        assert actual == expected

    def test_keyword_three_newlines_below_two_after_formatting(self):
        formatter = setup_formatter('include: "a"\n\n\n\nconfigfile: "b"\n')
        expected = 'include: "a"\n\n\nconfigfile: "b"\n'

        assert formatter.get_formatted() == expected

    def test_python_code_mixed_with_keywords_proper_spacing(self):
        snakecode = (
            "def p():\n"
            f"{TAB * 1}pass\n"
            f"include: a\n"
            f"def p2():\n"
            f"{TAB * 1}pass\n"
            f"def p3():\n"
            f"{TAB * 1}pass\n"
        )
        formatter = setup_formatter(snakecode)

        expected = (
            "def p():\n"
            f"{TAB * 1}pass\n\n\n"
            f"include: a\n\n\n"
            f"def p2():\n"
            f"{TAB * 1}pass\n\n\n"
            f"def p3():\n"
            f"{TAB * 1}pass\n"
        )

        assert formatter.get_formatted() == expected

    def test_initial_comment_does_not_trigger_spacing(self):
        snakecode = f"# load config\nrule all:\n{TAB * 1}input:\n{TAB * 2}files,\n"

        formatter = setup_formatter(snakecode)
        assert formatter.get_formatted() == snakecode

    def test_comment_sticks_to_rule(self):
        snakecode = (
            f"def p():\n{TAB * 1}pass\n#My rule a\nrule a:\n{TAB * 1}threads: 1\n"
        )
        formatter = setup_formatter(snakecode)
        expected = (
            f"def p():\n{TAB * 1}pass\n\n\n# My rule a\nrule a:\n{TAB * 1}threads: 1\n"
        )
        assert formatter.get_formatted() == expected

    def test_keyword_disjoint_comment_stays_keyword_disjoint(self):
        snakecode = f'def p():\n{TAB * 1}pass\n#A lone comment\n\ninclude: "a"\n'
        formatter = setup_formatter(snakecode)
        expected = (
            "def p():\n"
            f"{TAB * 1}pass\n\n\n"  # Newlined by black
            f"# A lone comment\n\n\n"  # Remains lone comment
            f'include: "a"\n'
        )
        assert formatter.get_formatted() == expected

    def test_buffer_with_lone_comment(self):
        snakecode = 'include: "a"\n# A comment\nreport: "b"\n'
        expected = 'include: "a"\n\n\n# A comment\nreport: "b"\n'
        assert setup_formatter(snakecode).get_formatted() == expected

    def test_comment_inside_python_code_sticks_to_rule(self):
        snakecode = f'if p:\n{TAB * 1}# A comment\n{TAB * 1}include: "a"\n'
        assert setup_formatter(snakecode).get_formatted() == snakecode

    def test_comment_below_keyword_gets_spaced(self):
        formatter = setup_formatter(f"""# Rules
rule all:
{TAB * 1}input: output_files
# Comment
""")

        actual = formatter.get_formatted()
        expected = f"""# Rules
rule all:
{TAB * 1}input:
{TAB * 2}output_files,


# Comment
"""
        assert actual == expected

    def test_spacing_in_python_code_after_keywrod_not_altered(self):
        """https://github.com/snakemake/snakefmt/issues/149"""
        snakecode = (
            "if not config:\n\n"
            f'{TAB * 1}configfile: "config.yaml"\n\n\n'
            'build_dir = "results"\n\n'
            'auspice_dir = "auspice"\n'
        )

        formatter = setup_formatter(snakecode)

        assert formatter.get_formatted() == snakecode

    def test_leading_blank_lines_are_stripped(self):
        snakecode = '\n\n\nrule a:\n    input: "a"\n'
        expected = 'rule a:\n    input:\n        "a",\n'
        assert setup_formatter(snakecode).get_formatted() == expected

    def test_no_blank_line_after_if_before_comment(self):
        snakecode = "if p:\n" "    # comment\n" "    rule a:\n" '        input: "a"\n'
        expected = (
            "if p:\n"
            f"{TAB}# comment\n"
            f"{TAB}rule a:\n"
            f"{TAB * 2}input:\n"
            f'{TAB * 3}"a",\n'
        )
        assert setup_formatter(snakecode).get_formatted() == expected

    def test_crlf_input_stays_crlf(self):
        snakecode = 'rule a:\r\n    input: "a"\r\n'
        expected = 'rule a:\r\n    input:\r\n        "a",\r\n'
        assert setup_formatter(snakecode).get_formatted() == expected


class TestLineWrapping:
    def test_long_line_within_rule_indentation_taken_into_account(self):
        snakecode = (
            f"rule coverage_report:\n"
            f"{TAB * 1}input:\n"
            f"{TAB * 2}lineage=expand(\n"
            f'{TAB * 3}str(report_dir / "lineage_assignment" / "{{sample}}.lineage.csv"), sample=samples\n'  # noqa: E501  due to readability of test
            f"{TAB * 2}),\n"
            f"{TAB * 2}subsample_logs=list(subsample_logfiles),"
        )
        line_length = 88
        formatter = setup_formatter(snakecode, line_length)
        actual = formatter.get_formatted()
        expected = (
            f"rule coverage_report:\n"
            f"{TAB * 1}input:\n"
            f"{TAB * 2}lineage=expand(\n"
            f'{TAB * 3}str(report_dir / "lineage_assignment" / "{{sample}}.lineage.csv"),\n'  # noqa: E501  due to readability of test
            f"{TAB * 3}sample=samples,\n"
            f"{TAB * 2}),\n"
            f"{TAB * 2}subsample_logs=list(subsample_logfiles),\n"
        )

        assert actual == expected

    def test_multiline_parameter_list_gets_wrapped(self):
        """issue 111"""
        snakecode = (
            f"rule r:\n"
            f"{TAB * 1}input:\n"
            f"{TAB * 2}expand(\n"
            f'{TAB * 3}os.path.join("dir1"),\n'
            f"{TAB * 2})+\n"
            f"{TAB * 2}[\n"
            f'{TAB * 2}"dirname",\n'
            f"{TAB * 2}],\n"
        )
        expected = (
            f"rule r:\n"
            f"{TAB * 1}input:\n"
            f"{TAB * 2}expand(\n"
            f'{TAB * 3}os.path.join("dir1"),\n'
            f"{TAB * 2})\n"
            f"{TAB * 2}+ [\n"
            f'{TAB * 3}"dirname",\n'
            f"{TAB * 2}],\n"
        )
        formatter = setup_formatter(snakecode)
        assert formatter.get_formatted() == expected

    def test_indenting_long_param_lines(self):
        """https://github.com/snakemake/snakefmt/issues/124"""
        snakecode = (
            "rule a:\n"
            f"{TAB * 1}output:\n"
            f'{TAB * 2}"foo",\n'
            f"{TAB * 1}params:\n"
            f"{TAB * 2}datasources=(\n"
            f'{TAB * 3}"-s {{}}".format(" ".join(config["annotations"]["dgidb"]["datasources"]))\n'  # noqa: E501
            f'{TAB * 3}if config["annotations"]["dgidb"].get("datasources", "")\n'
            f'{TAB * 3}else ""\n'
            f"{TAB * 2}),\n"
        )
        formatter = setup_formatter(snakecode)

        assert formatter.get_formatted() == snakecode

    def test_indented_block_with_functions_and_rule(self):
        """https://github.com/snakemake/snakefmt/issues/124#issuecomment-986845398"""
        snakecode = (
            "if True:\n\n"
            f"{TAB * 1}def func1():\n"
            f'''{TAB * 2}"""docstring"""\n'''
            f"{TAB * 2}pass\n\n"
            f"{TAB * 1}rule foo:\n"
            f"{TAB * 2}shell:\n"
            f'{TAB * 3}"echo bar"\n\n'
            f"{TAB * 1}def func2():\n"
            f'''{TAB * 2}"""this function should stay indented"""\n'''
            f"{TAB * 2}pass\n"
        )
        formatter = setup_formatter(snakecode)

        assert formatter.get_formatted() == snakecode

    def test_wrap_line_in_run_directive(self):
        """https://github.com/snakemake/snakefmt/issues/171"""
        snakecode = (
            "rule a:\n"
            f"{TAB * 1}run:\n"
            f"{TAB * 2}if x:\n"
            f"{TAB * 3}for x in xs:\n"
            f"{TAB * 4}if True:\n"
            f'{TAB * 5}record_type, name, sequence, *__ = line.strip("\\n").split(\n'
            f'{TAB * 6}"\\t", maxsplit=3\n'
            f"{TAB * 5})\n"
            f"{TAB * 5}new_line = (\n"
            f'{TAB * 6}"\\t".join([record_type, name, "*", f"LN:i:{{len(sequence)}}"])\n'  # noqa: E501
            f'{TAB * 6}+ "\\n"\n'
            f"{TAB * 5})\n"
        )

        formatter = setup_formatter(snakecode)
        assert formatter.get_formatted() == snakecode

    def test_shell_indention_long_line(self):
        """https://github.com/snakemake/snakefmt/issues/186
        # test this rule:
        rule test1:
            input:
                "...",
            output:
                "...",
            shell:
                myfunc(
                    "param1",
                    [
                        "item1",
                        (
                            f"very_long_item2_{{very_long_function(other_param)}}"
                            if some_very_long_condition
                            else "",
                        )
                    ],
                )

        """
        snakecode = (
            "rule test1:\n"
            f"{TAB * 1}input:\n"
            f'{TAB * 2}"...",\n'
            f"{TAB * 1}output:\n"
            f'{TAB * 2}"...",\n'
            f"{TAB * 1}shell:\n"
            f"{TAB * 2}myfunc(\n"
            f'{TAB * 3}"param1",\n'
            f"{TAB * 3}[\n"
            f'{TAB * 4}"item1",\n'
            f"{TAB * 4}(\n"
            f'{TAB * 5}f"very_long_item2_{{very_long_function(other_param)}}"\n'
            f"{TAB * 5}if some_very_long_condition\n"
            f'{TAB * 5}else ""\n'
            f"{TAB * 4}),\n"
            f"{TAB * 3}],\n"
            f"{TAB * 2})\n"
        )
        formatter = setup_formatter(snakecode)

        assert formatter.get_formatted() == snakecode


class TestStorage:
    def test_storage(self):
        code = textwrap.dedent("""
            storage http_local:
                provider="http",
                keep_local=True,
            """)
        formatter = setup_formatter(code)

        assert formatter.get_formatted() == code.lstrip()


class TestRunBlockFormatting:
    def test_issue_267_comment_indentation_in_run_block(self):
        """https://github.com/snakemake/snakefmt/issues/267"""
        snakecode = (
            "rule fmt_bug_repro:\n"
            f"{TAB * 1}run:\n"
            f'{TAB * 2}if "something nested":\n'
            f"{TAB * 3}pass\n"
            f"{TAB * 2}# Comment gets indented\n"
        )
        formatter = setup_formatter(snakecode)
        assert formatter.get_formatted() == snakecode

    def test_double_block_comment(self):
        """https://github.com/snakemake/snakefmt/issues/196"""
        snakecode = (
            "rule:\n"
            f"{TAB * 1}run:\n"
            f"{TAB * 2}# one comment\n"
            f"{TAB * 2}# second comment\n"
            f"{TAB * 2}distances_chains = []\n"
        )
        formatter = setup_formatter(snakecode)
        assert formatter.get_formatted() == snakecode

    def test_double_block_comment_mid_run(self):
        """https://github.com/snakemake/snakefmt/issues/196"""
        snakecode = (
            "rule:\n"
            f"{TAB * 1}run:\n"
            f"{TAB * 2}x = 1\n"
            f"{TAB * 2}# one comment\n"
            f"{TAB * 2}# second comment\n"
            f"{TAB * 2}y = 2\n"
        )
        formatter = setup_formatter(snakecode)
        assert formatter.get_formatted() == snakecode

    def test_tab_indented(self):
        for snakecode, expected in (
            (
                "rule a:\n\trun:\n\t print(1)\n",
                f"rule a:\n{TAB}run:\n{TAB * 2}print(1)\n",
            ),
            ("onstart:\n\tprint(1)\n", f"onstart:\n{TAB}print(1)\n"),
            (
                "rule a:\n run:\n \tif x:\n \t\tprint(1)\n",
                f"rule a:\n{TAB}run:\n{TAB * 2}if x:\n{TAB * 3}print(1)\n",
            ),
        ):
            assert setup_formatter(snakecode).get_formatted() == expected

    def test_invalid_run(self):
        snakecode = "rule a:\n  run: print(1)"
        with pytest.raises(SyntaxError) as excinfo:
            setup_formatter(snakecode).get_formatted()
        assert "Newline expected after keyword 'run'" in str(excinfo.value)

    def test_fstring_parenthesised_field_is_not_shell_syntax(self):
        snakecode = 'rule a:\n    shell:\n        f"""\necho {(1 + 2)}\n"""\n'
        expected = (
            "rule a:\n"
            f"{TAB}shell:\n"
            f'{TAB * 2}f"""\n'
            f"{TAB * 2}echo {{(1 + 2)}}\n"
            f'{TAB * 2}"""\n'
        )
        assert setup_formatter(snakecode, format_shell=True).get_formatted() == expected

    def test_fstring_expression_spacing_is_preserved(self):
        snakecode = (
            "rule a:\n"
            f"{TAB}shell:\n"
            '        f"""\n'
            "        echo {1 + 2}\n"
            '        """\n'
        )
        assert (
            setup_formatter(snakecode, format_shell=True).get_formatted() == snakecode
        )

    def test_fstring_shell_block_is_formatted(self):
        snakecode = (
            "rule a:\n" " shell:\n" '  f"""\n' "  echo   {x}   |   cat\n" '  """\n'
        )
        expected = (
            "rule a:\n"
            f"{TAB}shell:\n"
            f'{TAB * 2}f"""\n'
            f"{TAB * 2}echo {{x}} | cat\n"
            f'{TAB * 2}"""\n'
        )
        assert setup_formatter(snakecode, format_shell=True).get_formatted() == expected

    @pytest.mark.parametrize("body", ["...", "pass"])
    def test_ellipsis_and_pass_run_bodies_are_preserved(self, body):
        snakecode = f"rule a:\n{TAB}run:\n{TAB * 2}{body}\n"
        assert setup_formatter(snakecode).get_formatted() == snakecode


class TestSortFormatting:
    """Sorting tests; standalone `# fmt: skip` layout follows Black 26.12.0.

    If a Black upgrade changes that layout, update the affected expected
    strings while keeping the preservation/idempotence checks.
    """

    sort_simple = (
        "rule a:\n"
        f"{TAB * 1}# annots\n"
        f"{TAB * 1}threads: 1\n"
        f'{TAB * 1}log: "b",\n'
        f'{TAB * 1}output: "a", "fsdfdsdfd", "ccc"\n'
        f"{TAB * 1}run:\n"
        f'{TAB * 2}print("hello world")\n',
        "rule a:\n"
        f"{TAB * 1}output:\n"
        f'{TAB * 2}"a",\n'
        f'{TAB * 2}"fsdfdsdfd",\n'
        f'{TAB * 2}"ccc",\n'
        f"{TAB * 1}log:\n"
        f'{TAB * 2}"b",\n'
        f"{TAB * 1}# annots\n"
        f"{TAB * 1}threads: 1\n"
        f"{TAB * 1}run:\n"
        f'{TAB * 2}print("hello world")\n',
    )

    def test_sorting_of_params(self):
        snakecode = self.sort_simple[0] + (
            "if 2:\n"
            f"{TAB * 1}rule b:\n"
            f'{TAB * 2}output: "b",\n'
            f'{TAB * 2}input: "a", "fsdfdsdfd", "ccc"\n'
            f"{TAB * 2}threads:\n"
            f"{TAB * 3}1\n"
            f'{TAB * 2}shell: "?"\n'
            f"{TAB * 1}module a:\n"
            f"{TAB * 2}config:\n"
            f'{TAB * 3}"{{a=1}}"\n'
            f'{TAB * 2}snakefile: "Snakefile"\n'
            "onerror:\n"
            f'{TAB * 1}print("error")\n'
        )
        formatter = setup_formatter(snakecode, sort_params=True)
        expected = self.sort_simple[1] + (
            f"\n\n"
            "if 2:\n"
            "\n"
            f"{TAB * 1}rule b:\n"
            f"{TAB * 2}input:\n"
            f'{TAB * 3}"a",\n'
            f'{TAB * 3}"fsdfdsdfd",\n'
            f'{TAB * 3}"ccc",\n'
            f"{TAB * 2}output:\n"
            f'{TAB * 3}"b",\n'
            f"{TAB * 2}threads: 1\n"
            f"{TAB * 2}shell:\n"
            f'{TAB * 3}"?"\n\n'
            f"{TAB * 1}module a:\n"
            f"{TAB * 2}snakefile:\n"
            f'{TAB * 3}"Snakefile"\n'
            f"{TAB * 2}config:\n"
            f'{TAB * 3}"{{a=1}}"\n\n\n'
            "onerror:\n"
            '    print("error")\n'
        )
        assert formatter.get_formatted() == expected

    sorting_comprehensive = (
        "rule all:\n"
        f"{TAB}params: p=1\n"
        f"{TAB}resources: mem_mb=100\n"
        f"{TAB}threads: 4\n"
        f"{TAB}conda: 'env.yaml'\n"
        f"{TAB}message: 'finishing'\n"
        f"{TAB}log: 'log.txt'\n"
        f"{TAB}output: 'out.txt'\n"
        f"{TAB}# Important input\n"
        f"{TAB}input: 'in.txt'\n"
        f"{TAB}name: 'myrule'\n"
        f"{TAB}shell: 'echo done'\n",
        "rule all:\n"
        f"{TAB}name:\n"
        f'{TAB * 2}"myrule"\n'
        f"{TAB}# Important input\n"
        f"{TAB}input:\n"
        f'{TAB * 2}"in.txt",\n'
        f"{TAB}output:\n"
        f'{TAB * 2}"out.txt",\n'
        f"{TAB}log:\n"
        f'{TAB * 2}"log.txt",\n'
        f"{TAB}conda:\n"
        f'{TAB * 2}"env.yaml"\n'
        f"{TAB}threads: 4\n"
        f"{TAB}resources:\n"
        f"{TAB * 2}mem_mb=100,\n"
        f"{TAB}params:\n"
        f"{TAB * 2}p=1,\n"
        f"{TAB}message:\n"
        f'{TAB * 2}"finishing"\n'
        f"{TAB}shell:\n"
        f'{TAB * 2}"echo done"\n',
    )

    def test_sorting_comprehensive(self):
        formatter = setup_formatter(self.sorting_comprehensive[0], sort_params=True)
        assert formatter.get_formatted() == self.sorting_comprehensive[1]

    sort_with_comments = (
        "rule complex:\n"
        f"{TAB}# Action comment\n"
        f"{TAB}shell: 'do something'\n"
        f"{TAB}# Resource comment\n"
        f"{TAB}resources: res=1\n"
        f"{TAB}# Input comment\n"
        f"{TAB}input: 'i'\n",
        "rule complex:\n"
        f"{TAB}# Input comment\n"
        f"{TAB}input:\n"
        f'{TAB * 2}"i",\n'
        f"{TAB}# Resource comment\n"
        f"{TAB}resources:\n"
        f"{TAB * 2}res=1,\n"
        f"{TAB}# Action comment\n"
        f"{TAB}shell:\n"
        f'{TAB * 2}"do something"\n',
    )

    def test_sorting_with_comments_preservation(self):
        """Comments stay with their keywords"""
        formatter = setup_formatter(self.sort_with_comments[0], sort_params=True)
        assert formatter.get_formatted() == self.sort_with_comments[1]

    sort_inline_comments = (
        "rule inline_comments:\n"
        f"{TAB}shell: 'echo'\n"
        f"{TAB}params:\n"
        f"{TAB * 2}p=1,  # parameter comment\n"
        f"{TAB}input: 'i'\n",
        "rule inline_comments:\n"
        f"{TAB}input:\n"
        f'{TAB * 2}"i",\n'
        f"{TAB}params:\n"
        f"{TAB * 2}p=1,  # parameter comment\n"
        f"{TAB}shell:\n"
        f'{TAB * 2}"echo"\n',
    )

    def test_sorting_with_inline_parameter_comments(self):
        formatter = setup_formatter(self.sort_inline_comments[0], sort_params=True)
        assert formatter.get_formatted() == self.sort_inline_comments[1]

    def test_sorting_keeps_inline_comments_with_parameters(self):
        snakecode = (
            "rule a:\n"
            f"{TAB}input:\n"
            f"{TAB * 2}p=1,  # p inline\n"
            f"{TAB * 2}# introduces a\n"
            f'{TAB * 2}"a",  # a inline\n'
            f"{TAB * 2}q=2,\n"
        )
        expected = (
            "rule a:\n"
            f"{TAB}input:\n"
            f"{TAB * 2}# introduces a\n"
            f'{TAB * 2}"a",  # a inline\n'
            f"{TAB * 2}p=1,  # p inline\n"
            f"{TAB * 2}q=2,\n"
        )
        assert setup_formatter(snakecode, sort_params=True).get_formatted() == expected

    def test_sorting_inline_header_with_comment(self):
        snakecode = "rule a:\n" f'{TAB}input: p=1, "a"  # comment\n'
        expected = (
            "rule a:\n"
            f"{TAB}input:\n"
            f'{TAB * 2}"a",  # comment\n'
            f"{TAB * 2}p=1,\n"
        )
        assert setup_formatter(snakecode, sort_params=True).get_formatted() == expected

    def test_many_standalone_fmt_skip_comments_are_restored(self):
        items = "".join(f'{TAB * 2}# fmt: skip\n{TAB * 2}"p{i}",\n' for i in range(11))
        snakecode = f"rule a:\n{TAB}input:\n" + items
        assert setup_formatter(snakecode).get_formatted() == snakecode

    @pytest.mark.parametrize(
        "snakecode,expected",
        [
            (
                f"rule a:\n"
                f"{TAB}params:\n"
                f"{TAB * 2}p=1, q=2,  # fmt: skip\n"
                f"{TAB}shell:\n"
                f'{TAB * 2}"echo {{params.q}}"\n',
                None,
            ),
            (
                f"rule a:\n"
                f"{TAB}resources:\n"
                f"{TAB * 2}mem_mb=100, runtime=5,  # fmt: skip\n",
                None,
            ),
            (
                f"rule a:\n"
                f"{TAB}input:\n"
                f"{TAB * 2}# fmt: off\n"
                f'{TAB * 2}"a", "b",\n'
                f"{TAB * 2}# fmt: on\n",
                None,
            ),
            (
                f"rule a:\n"
                f"{TAB}input:\n"
                f'{TAB * 2}"a",\n'
                f'{TAB * 2}"b",  # fmt: skip\n',
                None,
            ),
            (
                f"rule a:\n"
                f"{TAB}input:\n"
                f'{TAB * 2}"x",\n'
                f'{TAB * 2}"y",\n'
                f"{TAB * 2}# fmt: skip\n",
                f"rule a:\n"
                f"{TAB}input:\n"
                f'{TAB * 2}"x",\n'
                f'{TAB * 2}"y",\n'
                f"{TAB * 2}# fmt: skip\n",
            ),
            (
                f"rule a:\n"
                f"{TAB}input:\n"
                f'{TAB * 2}"x",\n'
                f"{TAB * 2}# fmt: skip\n"
                f'{TAB * 2}"y"\n',
                f"rule a:\n"
                f"{TAB}input:\n"
                f'{TAB * 2}"x",\n'
                f"{TAB * 2}# fmt: skip\n"
                f'{TAB * 2}"y"\n',
            ),
            (
                f"rule a:\n"
                f"{TAB}input:\n"
                f"{TAB * 2}k=1,\n"
                f'{TAB * 2}"a", "b"  # fmt: skip\n',
                f"rule a:\n"
                f"{TAB}input:\n"
                f'{TAB * 2}"a", "b"  # fmt: skip\n'
                f"{TAB * 2},\n"
                f"{TAB * 2}k=1,\n",
            ),
        ],
    )
    def test_parameter_layout_is_stable_on_reformat(self, snakecode, expected):
        formatted = setup_formatter(snakecode, sort_params=True).get_formatted()
        if expected is None:
            assert formatted == snakecode
        else:
            assert (
                formatted
                == expected
                == setup_formatter(formatted, sort_params=True).get_formatted()
            )

    @pytest.mark.parametrize(
        "snakecode",
        [
            (
                f"rule a:\n"
                f"{TAB}input:\n"
                f"{TAB * 2}# fmt: off\n"
                f'{TAB * 2}"a",\n'
                f'{TAB * 2}"b"\n'
                f"{TAB * 2}# fmt: on\n"
                f"{TAB}output:\n"
                f'{TAB * 2}"o",\n'
            ),
            (
                f"rule a:\n"
                f"{TAB}input:\n"
                f"{TAB * 2}k=1,\n"
                f"{TAB * 2}# fmt: off\n"
                f'{TAB * 2}"a", "b"\n'
                f"{TAB * 2}# fmt: on\n"
            ),
            (
                f"rule a:\n"
                f"{TAB}input:\n"
                f"{TAB * 2}# xxx # fmt: off # yyy\n"
                f'{TAB * 2}"a", "b"\n'
                f"{TAB * 2}# xxx # fmt: on # yyy\n"
            ),
        ],
    )
    def test_fmt_off_region_without_trailing_comma_is_stable(self, snakecode):
        assert setup_formatter(snakecode, sort_params=True).get_formatted() == snakecode

    @pytest.mark.parametrize(
        "snakecode,expected",
        [
            (
                f"use rule a from m with:\n"
                f"{TAB}params with:\n"
                f"{TAB * 2}# fmt: skip\n"
                f"{TAB * 2}a = [1,2,3]\n",
                None,
            ),
            (
                f"use rule a from m with:\n"
                f"{TAB}params with:\n"
                f"{TAB * 2}# fmt: skip\n"
                f"{TAB * 2}a = [1,2,3],\n",
                f"use rule a from m with:\n"
                f"{TAB}params with:\n"
                f"{TAB * 2}# fmt: skip\n"
                f"{TAB * 2}a=[1, 2, 3],\n",
            ),
            (
                f"rule a:\n"
                f"{TAB}params:\n"
                f"{TAB * 2}# fmt: skip\n"
                f"{TAB * 2}a = [1,2,3],\n"
                f"{TAB * 2}b = [4,5,6]\n",
                f"rule a:\n"
                f"{TAB}params:\n"
                f"{TAB * 2}# fmt: skip\n"
                f"{TAB * 2}a=[1, 2, 3],\n"
                f"{TAB * 2}b=[4, 5, 6],\n",
            ),
        ],
    )
    def test_leading_fmt_skip_follows_black(self, snakecode, expected):
        formatted = setup_formatter(snakecode, sort_params=True).get_formatted()
        if expected is None:
            assert formatted == snakecode
        else:
            assert (
                formatted
                == expected
                == setup_formatter(formatted, sort_params=True).get_formatted()
            )

    def test_fmt_skip_after_inline_parameter_stays_between_parameters(self):
        snakecode = (
            f"rule a:\n"
            f"{TAB}input: a = [1,2,3],\n"
            f"{TAB * 2}# fmt: skip\n"
            f"{TAB * 2}b = [4,5,6],\n"
        )
        expected = (
            f"rule a:\n"
            f"{TAB}input:\n"
            f"{TAB * 2}a = [1,2,3],\n"
            f"{TAB * 2}# fmt: skip\n"
            f"{TAB * 2}b=[4, 5, 6],\n"
        )
        formatted = setup_formatter(snakecode, sort_params=True).get_formatted()
        assert (
            formatted
            == expected
            == setup_formatter(formatted, sort_params=True).get_formatted()
        )

    def test_trailing_fmt_skip_preserves_previous_parameter(self):
        snakecode = (
            f"rule a:\n"
            f"{TAB}params:\n"
            f"{TAB * 2}a = [1,2,3]\n"
            f"{TAB * 2}# fmt: skip\n"
        )
        expected = (
            f"rule a:\n"
            f"{TAB}params:\n"
            f"{TAB * 2}a = [1,2,3]\n"
            f"{TAB * 2}# fmt: skip\n"
        )
        formatted = setup_formatter(snakecode, sort_params=True).get_formatted()
        assert (
            formatted
            == expected
            == setup_formatter(formatted, sort_params=True).get_formatted()
        )

    @pytest.mark.parametrize(
        "snakecode",
        [
            f"rule a:\n{TAB}params:\n{TAB * 2}p=1, q=2,  #fmt:skip\n",
            f"rule a:\n{TAB}params:\n{TAB * 2}p=1, q=2,  # xxx # fmt: skip # yyy\n",
        ],
    )
    def test_fmt_skip_directive_variants_are_preserved(self, snakecode):
        assert setup_formatter(snakecode, sort_params=True).get_formatted() == snakecode

    def test_fmt_skip_inside_fmt_off_is_not_moved(self):
        snakecode = (
            f"rule a:\n"
            f"{TAB}params:\n"
            f"{TAB * 2}# fmt: off\n"
            f"{TAB * 2}a = [1,2,3]\n"
            f"{TAB * 2}# fmt: skip\n"
            f"{TAB * 2}# fmt: on\n"
        )
        expected = (
            f"rule a:\n"
            f"{TAB}params:\n"
            f"{TAB * 2}# fmt: off\n"
            f"{TAB * 2}a = [1,2,3]\n"
            f"{TAB * 2}# fmt: skip\n"
            f"{TAB * 2}# fmt: on\n"
        )
        formatted = setup_formatter(snakecode, sort_params=True).get_formatted()
        assert (
            formatted
            == expected
            == setup_formatter(formatted, sort_params=True).get_formatted()
        )

    def test_fmt_skip_in_multiline_string_keeps_value(self):
        snakecode = (
            f"rule a:\n"
            f"{TAB}params:\n"
            f'{TAB * 2}text="""first\n'
            "# fmt: skip  \n"
            'last""",\n'
        )
        assert setup_formatter(snakecode, sort_params=True).get_formatted() == snakecode

    def test_trailing_comment_ending_with_comma_is_not_a_comma(self):
        snakecode = (
            f"rule a:\n"
            f"{TAB}input:\n"
            f"{TAB * 2}k=1,\n"
            f'{TAB * 2}"a"  # comment,\n'
        )
        expected = (
            f"rule a:\n"
            f"{TAB}input:\n"
            f'{TAB * 2}"a",  # comment,\n'
            f"{TAB * 2}k=1,\n"
        )
        formatted = setup_formatter(snakecode, sort_params=True).get_formatted()
        assert (
            formatted
            == expected
            == setup_formatter(formatted, sort_params=True).get_formatted()
        )

    sort_module = (
        "module other:\n"
        f"{TAB}meta_wrapper: 'wrapper'\n"
        f"{TAB}replace_prefix: 'rp'\n"
        f"{TAB}prefix: 'p'\n"
        f"{TAB}skip_validation: True\n"
        f"{TAB}config: 'c'\n"
        f"{TAB}snakefile: 's'\n"
        f"{TAB}pathvars: ['pv']\n"
        f"{TAB}name: 'n'\n",
        "module other:\n"
        f'{TAB}name: "n"\n'
        f"{TAB}pathvars:\n"
        f'{TAB * 2}["pv"],\n'
        f"{TAB}snakefile:\n"
        f'{TAB * 2}"s"\n'
        f"{TAB}config:\n"
        f'{TAB * 2}"c"\n'
        f"{TAB}skip_validation:\n"
        f"{TAB * 2}True\n"
        f"{TAB}prefix:\n"
        f'{TAB * 2}"p"\n'
        f"{TAB}replace_prefix:\n"
        f'{TAB * 2}"rp"\n'
        f"{TAB}meta_wrapper:\n"
        f'{TAB * 2}"wrapper"\n',
    )

    def test_duplicate_directives_are_preserved(self):
        snakecode = (
            "rule a:\n" '    input: "a"\n' '    input: "b"\n' '    output: "c"\n'
        )
        expected = (
            "rule a:\n"
            f"{TAB}input:\n"
            f'{TAB * 2}"a",\n'
            f"{TAB}input:\n"
            f'{TAB * 2}"b",\n'
            f"{TAB}output:\n"
            f'{TAB * 2}"c",\n'
        )
        assert setup_formatter(snakecode, sort_params=True).get_formatted() == expected
        assert setup_formatter(snakecode, sort_params=False).get_formatted() == expected

    def test_sorting_module(self):
        formatter = setup_formatter(self.sort_module[0], sort_params=True)
        assert formatter.get_formatted() == self.sort_module[1]

    def test_sorting_checkpoint(self):
        snakecode = (
            "checkpoint map_reads:\n"
            f"{TAB}shell: 'echo'\n"
            f"{TAB}input: 'in.txt'\n"
            f"{TAB}output: 'out.txt'\n"
        )
        formatter = setup_formatter(snakecode, sort_params=True)
        expected = (
            "checkpoint map_reads:\n"
            f"{TAB}input:\n"
            f'{TAB * 2}"in.txt",\n'
            f"{TAB}output:\n"
            f'{TAB * 2}"out.txt",\n'
            f"{TAB}shell:\n"
            f'{TAB * 2}"echo"\n'
        )
        assert formatter.get_formatted() == expected


class TestUseParameterWith:
    def test_use_parameter_with(self):
        snakecode = (
            "use rule a as a1 with:\n"
            f"{TAB * 1}input with:\n"
            f'{TAB * 2}a="a.txt",\n'
            f'{TAB * 2}b="b.txt",\n'
        )
        formatter = setup_formatter(snakecode)
        assert formatter.get_formatted() == snakecode

    def test_use_parameters_with(self):
        snakecode = (
            "use rule a as a1 with:\n"
            f"{TAB * 1}input with:\n"
            f'{TAB * 2}a="a.txt",\n'
            f'{TAB * 2}b="b.txt",\n'
            f"{TAB * 1}output with:\n"
            f'{TAB * 2}c="c.txt",\n'
            f"{TAB * 1}params with:\n"
            f'{TAB * 2}d="d.txt",\n'
        )
        formatter = setup_formatter(snakecode)
        assert formatter.get_formatted() == snakecode
        snakecode += (
            f"{TAB * 1}resources with:\n"
            f'{TAB * 2}memory="5g",\n'
            f"{TAB * 1}log with:\n"
            f'{TAB * 2}f="f.txt",\n'
            f"{TAB * 1}wildcard_constraints with:\n"
            f'{TAB * 2}g="g|h",\n'
            f"{TAB * 1}pathvars with:\n"
            f'{TAB * 2}i="i",\n'
        )
        formatter = setup_formatter(snakecode)
        assert formatter.get_formatted() == snakecode


def test_invalid_python_error_line_number():
    snakecode = (
        "rule a:\n"
        f"{TAB * 1}run:\n"
        f"{TAB * 2}a = \n"
        f"{TAB * 2}b = 2\n"
        "rule b:\n"
        f"{TAB * 1}input: x\n"
    )
    with pytest.raises(InvalidPython) as excinfo:
        setup_formatter(snakecode).get_formatted()
    msg = str(excinfo.value)
    assert "Black error:" in msg
    assert ": 3:" in msg


def test_invalid_python_error_eof():
    snakecode = f"rule a:\n{TAB * 1}run:\n{TAB * 2}a = \n"
    with pytest.raises(InvalidPython) as excinfo:
        setup_formatter(snakecode).get_formatted()
    msg = str(excinfo.value)
    assert "Black error:" in msg
    assert ": 3:" in msg
    assert "Note reported line number may be an approximation" in msg


def black_format_str_failing_on(snippet: str, message: str) -> Callable[..., str]:
    """Stub for black.format_str that raises `message` (the exact text Black 26.10
    gives) when asked to format `snippet`, and formats everything else for real."""
    real_format_str = black.format_str

    def side_effect(src, *args, **kwargs):
        if snippet in src:
            raise black.parsing.InvalidInput(message)
        return real_format_str(src, *args, **kwargs)

    return side_effect


def test_invalid_python_error_line_number_black_26_10_format():
    """Black 26.10 lowercased 'cannot parse' and moved the source line and a caret
    onto lines of their own; the line number must still be the Snakefile's."""
    snakecode = (
        "rule a:\n"
        f"{TAB * 1}run:\n"
        f"{TAB * 2}a = \n"
        f"{TAB * 2}b = 2\n"
        "rule b:\n"
        f"{TAB * 1}input: x\n"
    )
    side_effect = black_format_str_failing_on(
        "a = \n        b = 2\n",
        "cannot parse for target version Python 3.13: 2:8\n"
        "        a = \n"
        "           ^\n"
        "ParseError: bad input",
    )
    with mock.patch("black.format_str", spec=True, side_effect=side_effect):
        with pytest.raises(InvalidPython) as excinfo:
            setup_formatter(snakecode).get_formatted()
    msg = str(excinfo.value)
    assert "cannot parse for target version Python 3.13: 3:8\n" in msg
    assert "           ^\nParseError: bad input" in msg
    assert "could not determine the true line number" not in msg


def test_invalid_python_error_eof_black_26_10_format():
    snakecode = f"rule a:\n{TAB * 1}run:\n{TAB * 2}a = \n"
    side_effect = black_format_str_failing_on(
        "a = \n",
        "cannot parse for target version Python 3.13: 1:4\n"
        "    a = \n"
        "       ^\n"
        "ParseError: bad input",
    )
    with mock.patch("black.format_str", spec=True, side_effect=side_effect):
        with pytest.raises(InvalidPython) as excinfo:
            setup_formatter(snakecode).get_formatted()
    msg = str(excinfo.value)
    assert "cannot parse for target version Python 3.13: 3:4\n" in msg
    assert "       ^\nParseError: bad input" in msg
    assert "Note reported line number may be an approximation" in msg


def test_black_internal_error_is_not_reported_as_a_snakefile_line():
    """When Black fails to parse its *own* output, the line number points into
    Black's output, so it must not be mapped onto a Snakefile line."""
    snakecode = (
        "rule a:\n"
        f"{TAB * 1}run:\n"
        f"{TAB * 2}a = 1\n"
        f"{TAB * 2}b = 2\n"
        "rule b:\n"
        f'{TAB * 1}input: "x"\n'
    )
    side_effect = black_format_str_failing_on(
        "a = 1\n        b = 2\n",
        "INTERNAL ERROR: Black 26.10.1 on Python (CPython) 3.13.2 produced invalid"
        " code:\n"
        "cannot parse for target version Python 3.13: 2:8\n"
        "        a = 1\n"
        "           ^\n"
        "ParseError: bad input\n"
        "Please report a bug on https://github.com/psf/black/issues.  "
        "This invalid output might be helpful: /tmp/blk_x.log",
    )
    with mock.patch("black.format_str", spec=True, side_effect=side_effect):
        with pytest.raises(InvalidPython) as excinfo:
            setup_formatter(snakecode).get_formatted()
    msg = str(excinfo.value)
    assert "INTERNAL ERROR: Black 26.10.1" in msg
    assert "cannot parse for target version Python 3.13: 2:8\n" in msg
    assert "could not determine the true line number" in msg


def test_invalid_python_error_without_source_mapping():
    """A Black line number stays as-is when no source line mapping is available."""

    def side_effect(*args, **kwargs):
        raise black.parsing.InvalidInput("Cannot parse: 1:1: error")

    from snakefmt.config import Mode
    from snakefmt.formatter.black import format_python

    with mock.patch("black.format_str", side_effect=side_effect):
        with pytest.raises(InvalidPython) as excinfo:
            format_python("a = 1", Mode())
    msg = str(excinfo.value)
    assert ": 1:" in msg


@mock.patch("black.format_str", spec=True)
def test_invalid_python_error_no_match(mock_format):
    def side_effect(*args, **kwargs):
        raise black.parsing.InvalidInput("Custom black error without line number")

    mock_format.side_effect = side_effect
    snakecode = f"rule a:\n{TAB * 1}run:\n{TAB * 2}a = 1\n"
    with pytest.raises(InvalidPython) as excinfo:
        setup_formatter(snakecode).get_formatted()
    msg = str(excinfo.value)
    assert "Custom black error without line number" in msg


def test_invalid_python_error_line_number_after_a_rule():
    snakecode = "rule a:\n" + "".join(f'    input: "f{i}"\n' for i in range(20))
    snakecode += "\n\n\n\nx = )\n"
    with pytest.raises(InvalidPython) as excinfo:
        setup_formatter(snakecode).get_formatted()
    assert ": 26:" in str(excinfo.value)


@pytest.mark.parametrize(
    "snakecode,line",
    [
        ("rule a:\n    run:\n        x = 1\n        y = 2\n        z =\n", 5),
        ("rule a:\n    run:\n        # c\n\n        x = 1\n\n        z =\n", 7),
        ('rule a:\n    run:\n        x = """\n\n"""\n        z =\n        y = 1\n', 6),
        ("onstart:\n    x = 1\n    y = 2\n    z =\n    a = 1\n", 4),
        ("if x:\n    onerror:\n        if y:\n            y = 2\n            z =\n", 5),
    ],
    ids=["run", "comment and blanks", "multiline string", "onstart", "nested"],
)
def test_invalid_python_error_reports_the_failing_line(snakecode, line):
    with pytest.raises(InvalidPython, match=rf"Python 3\.\d+: {line}:"):
        setup_formatter(snakecode).get_formatted()


def test_single_value_parameter_with_comment():
    """A trailing comment on a single-value directive is not part of the value.

    Black can collapse the parameter wrapper back onto one line; the comment
    must still be emitted intact rather than being sliced off with the wrapper.
    """
    snakecode = 'rule a:\n    message: "a"  # comment\n'
    expected = 'rule a:\n    message:\n        "a"  # comment\n'
    assert setup_formatter(snakecode).get_formatted() == expected


def test_single_value_comment_before_next_rule_has_no_trailing_spaces():
    snakecode = (
        "rule a:\n"
        f"{TAB}shell:\n"
        f'{TAB * 2}"b"  # note\n'
        "\n\n"
        "rule b:\n"
        f"{TAB}input:\n"
        f'{TAB * 2}"a",\n'
    )
    formatted = setup_formatter(snakecode).get_formatted()
    assert formatted == snakecode == setup_formatter(formatted).get_formatted()
    assert all(line == line.rstrip() for line in formatted.splitlines())


@pytest.mark.parametrize(
    "snakecode,expected",
    [
        (
            "rule a:\n" f"{TAB}priority:\n" f"{TAB * 2}# fmt: skip\n" f"{TAB * 2}2*3\n",
            "rule a:\n" f"{TAB}priority:\n" f"{TAB * 2}# fmt: skip\n" f"{TAB * 2}2*3\n",
        ),
        (
            "rule a:\n" f"{TAB}threads:\n" f"{TAB * 2}# fmt: skip\n" f"{TAB * 2}1+2\n",
            "rule a:\n" f"{TAB}threads:\n" f"{TAB * 2}# fmt: skip\n" f"{TAB * 2}1+2\n",
        ),
    ],
)
def test_fmt_skip_before_single_value_is_idempotent(snakecode, expected):
    formatted = setup_formatter(snakecode).get_formatted()
    assert formatted == expected == setup_formatter(formatted).get_formatted()


@pytest.mark.parametrize(
    "snakecode",
    [
        "rule a:\n"
        f"{TAB}params:\n"
        f"{TAB * 2}a=1,\n"
        f"{TAB * 2}b=2,  # fmt: skip\n"
        "\n\n"
        "rule b:\n"
        f"{TAB}input:\n"
        f'{TAB * 2}"a",\n',
        "rule a:\n"
        f"{TAB}input:\n"
        f"{TAB * 2}# fmt: off\n"
        f'{TAB * 2}"a",\n'
        f"{TAB * 2}# fmt: on\n"
        "\n\n"
        "rule b:\n"
        f"{TAB}input:\n"
        f'{TAB * 2}"b",\n',
        "rule a:\n"
        f"{TAB}params:\n"
        f"{TAB * 2}# fmt: off\n"
        f"{TAB * 2}a = [1,2,3],\n"
        f"{TAB * 2}# fmt: skip\n"
        f"{TAB * 2}# fmt: on\n",
        "rule a:\n"
        f"{TAB}shell:\n"
        f"{TAB * 2}# fmt: off\n"
        f'{TAB * 2}"b"  # note\n'
        f"{TAB * 2}# fmt: on\n"
        "\n\n"
        "rule b:\n"
        f"{TAB}input:\n"
        f'{TAB * 2}"a",\n',
    ],
)
def test_fmt_skip_and_off_formatting_is_idempotent(snakecode):
    formatted = setup_formatter(snakecode, sort_params=True).get_formatted()
    assert formatted == setup_formatter(formatted, sort_params=True).get_formatted()
    assert all(line == line.rstrip() for line in formatted.splitlines())


class TestBlackFmtSkipBlankLineWorkaround:
    """Regression tests for psf/black#5808 in Black 26.12.0.

    Once Black is updated with the upstream fix, remove this class together
    with `_drop_blank_lines_added_after_skip` in `formatter/black.py`.
    """

    @pytest.mark.parametrize(
        "params",
        [
            ["a=1,  # fmt: skip", "# note", "b=2,  # fmt: skip"],
            ['"a",  # fmt: skip', 'f"b",', '"c",  # fmt: skip'],
            ["a=1,  # fmt: skip", "", "# note", "b=2,  # fmt: skip"],
            [
                "# fmt: off",
                "z = 1,",
                "# fmt: on",
                "a=1,  # fmt: skip",
                "# note",
                "b=2,  # fmt: skip",
            ],
        ],
        ids=["comment", "fstring", "blank-line", "fmt-off"],
    )
    def test_parameter_list(self, params):
        lines = "".join(f"{TAB * 2}{line}\n" if line else "\n" for line in params)
        snakecode = f"rule a:\n{TAB}params:\n{lines}"
        assert setup_formatter(snakecode).get_formatted() == snakecode

    def test_skip_magic_trailing_comma(self, tmp_path):
        config = tmp_path / "pyproject.toml"
        config.write_text("[tool.black]\nskip-magic-trailing-comma = true\n")
        snakecode = (
            "rule a:\n"
            f"{TAB}params:\n"
            f"{TAB * 2}a=1,  # fmt: skip\n"
            f"{TAB * 2}# note\n"
            f"{TAB * 2}b=2,  # fmt: skip\n"
        )
        formatted = setup_formatter(snakecode, black_config_file=config).get_formatted()
        assert formatted == snakecode
        assert (
            setup_formatter(formatted, black_config_file=config).get_formatted()
            == formatted
        )

    @pytest.mark.parametrize(
        "snakecode",
        [
            (
                "rule a:\n"
                f"{TAB}run:\n"
                f"{TAB * 2}x = [\n"
                f'{TAB * 3}"a",  # fmt: skip\n'
                f'{TAB * 3}f"b",\n'
                f'{TAB * 3}"c",  # fmt: skip\n'
                f"{TAB * 2}]\n"
            ),
            "x = [\n    a,  # fmt: skip\n    # note\n    b,  # fmt: skip\n]\n",
        ],
        ids=["run-block", "top-level"],
    )
    def test_python(self, snakecode):
        assert setup_formatter(snakecode).get_formatted() == snakecode

    @pytest.mark.parametrize(
        "snakecode,expected",
        [
            (
                f"x = 1  # fmt: skip\n\ndef f():\n{TAB}pass\n",
                f"x = 1  # fmt: skip\n\n\ndef f():\n{TAB}pass\n",
            ),
            (
                f"def f():\n{TAB}return  1  # fmt: skip\ndef g():\n{TAB}pass\n",
                f"def f():\n{TAB}return  1  # fmt: skip\n\n\ndef g():\n{TAB}pass\n",
            ),
            (
                f"rule a:\n{TAB}run:\n"
                f"{TAB * 2}def f():\n{TAB * 3}return  1  # fmt: skip\n"
                f"{TAB * 2}f()\n",
                f"rule a:\n{TAB}run:\n"
                f"{TAB * 2}def f():\n{TAB * 3}return  1  # fmt: skip\n\n"
                f"{TAB * 2}f()\n",
            ),
        ],
        ids=["before-def", "between-defs", "run-block"],
    )
    def test_blank_lines_outside_brackets_are_kept(self, snakecode, expected):
        assert setup_formatter(snakecode).get_formatted() == expected

    def test_black_version(self):
        assert (
            black.__version__ == "26.12.0"  # type: ignore
        ), "Black version changed: revisit psf/black#5808 workaround"


def test_inline_fmt_off_after_value_has_no_effect():
    snakecode = f"rule a:\n{TAB}threads: 4  # fmt: off\n"
    assert setup_formatter(snakecode).get_formatted() == snakecode


def test_mask_string_collision():
    snakecode = (
        "rule a:\n"
        f"{TAB * 1}shell:\n"
        f'{TAB * 2}"`~!@#$%^&*|?" + """\n'
        f"{TAB * 2}multiline\n"
        f'{TAB * 2}"""\n'
    )
    formatter = setup_formatter(snakecode)
    result = formatter.get_formatted()
    assert "`~!@#$%^&*|?" in result
    assert '"""' in result
    assert "multiline" in result


class TestFmtOffOn:
    """Tests for # fmt: off / # fmt: on directives."""

    def test_fmt_off_at_start(self):
        for code, formatted in (
            TestSimpleParamFormatting.example_shell_newline,
            TestSimpleParamFormatting.example_params_newline,
            TestSimpleParamFormatting.example_input_threads_newline,
        ):
            expected = "# fmt: off\n" + code
            assert setup_formatter(expected).get_formatted() == expected

    def test_fmt_off_at_middle(self):
        for code, formatted in (
            TestSimpleParamFormatting.example_shell_newline,
            TestSimpleParamFormatting.example_params_newline,
            TestSimpleParamFormatting.example_input_threads_newline,
        ):
            # baseline
            code1 = code + "\n\n\n# fmtoff\n" + code
            expected = formatted.strip() + "\n\n\n# fmtoff\n" + formatted
            assert setup_formatter(code1).get_formatted() == expected

            # before `# fmt: off`, new lines are added as usual
            code1 = code + "\n\n\n# fmt: off\n" + code
            expected = formatted.strip() + "\n\n\n# fmt: off\n" + code
            assert setup_formatter(code1).get_formatted() == expected

    def test_fmt_off_on(self):
        for code, formatted in (
            TestSimpleParamFormatting.example_shell_newline,
            TestSimpleParamFormatting.example_params_newline,
            TestSimpleParamFormatting.example_input_threads_newline,
        ):
            # baseline
            code1 = "\n# fmton\n" + code
            expected = "# fmton\n" + formatted
            assert setup_formatter(code1).get_formatted() == expected

            # before `# fmt: on`, empty lines are removed as usual
            code1 = "\n\n# fmt: on\n" + code
            expected = "# fmt: on\n" + formatted
            assert setup_formatter(code1).get_formatted() == expected

            # also assert in `test_fmt_off_sort`
            code1 = code + "\n\n# fmt: on\n" + code
            expected = formatted + "\n\n# fmt: on\n" + formatted
            assert setup_formatter(code1).get_formatted() == expected

            # fmt on can enable formatting after fmt off
            code1 = "\n# fmt: off\n" + code + "\n# fmt: on\n" + code
            # Black separates the top-level `# fmt: on` and block by two blank
            # lines when the source has a separator there.
            separator = "\n\n" if code.endswith("\n") else "\n"
            expected = "# fmt: off\n" + code + separator + "# fmt: on\n" + formatted
            assert setup_formatter(code1).get_formatted() == expected

    def test_fmt_skip_preserves_multiline_rule_head(self):
        snakecode = 'rule \\\na:  # fmt: skip\n    input: "a"\n'
        expected = "rule \\\n" "a:  # fmt: skip\n" f"{TAB}input:\n" f'{TAB * 2}"a",\n'
        assert setup_formatter(snakecode).get_formatted() == expected

    def test_fmt_skip_preserves_parenthesized_directive_head(self):
        snakecode = (
            "rule a:\n"
            f"{TAB}input: (\n"
            f'{TAB * 2}"a",\n'
            f'{TAB * 2}"b",\n'
            f"{TAB})  # fmt: skip\n"
        )
        assert setup_formatter(snakecode).get_formatted() == snakecode

    def test_fmt_skip_emits_indented_body_once(self):
        snakecode = "rule a:\n" f'{TAB}input: "a",  # fmt: skip\n' f'{TAB * 2}"b"\n'
        assert setup_formatter(snakecode).get_formatted() == snakecode

    def test_fmt_skip_preserves_multiline_directive_head(self):
        snakecode = "rule a:\n" f"{TAB}input: \\\n" f'{TAB * 2}"a"  # fmt: skip\n'
        assert setup_formatter(snakecode).get_formatted() == snakecode

    def test_fmt_skip_preserves_row_without_token(self):
        snakecode = (
            "rule a:\n" f"{TAB}params: a(\n" "     \\\n" f"{TAB}b)  # fmt: skip\n"
        )
        assert setup_formatter(snakecode).get_formatted() == snakecode

    def test_fmt_skip_preserves_indented_row_without_token(self):
        snakecode = (
            "rule a:\n"
            f"{TAB}params:  # fmt: skip\n"
            f"{TAB * 2}a(\n"
            "         \\\n"
            f"{TAB * 2}b)\n"
        )
        assert setup_formatter(snakecode).get_formatted() == snakecode

    def test_fmt_skip_preserves_single_inline_value(self):
        snakecode = "rule a:\n" f"{TAB}threads:\n" f"{TAB * 2}1+2  # fmt: skip\n"
        assert setup_formatter(snakecode).get_formatted() == snakecode

    def test_fmt_skip_preserves_multiline_argument_shared_row(self):
        snakecode = (
            "rule a:\n"
            f"{TAB}params:\n"
            f"{TAB * 2}[\n"
            f'{TAB * 3}"a"\n'
            f'{TAB * 2}], "b"  # fmt: skip\n'
        )
        assert setup_formatter(snakecode).get_formatted() == snakecode

    def test_fmt_off_preserves_row_without_token(self):
        snakecode = (
            "# fmt: off\n"
            "rule a:\n"
            f"{TAB}params: a(\n"
            "     \\\n"
            f"{TAB}b)\n"
            "# fmt: on\n"
        )
        assert setup_formatter(snakecode).get_formatted() == snakecode

    def test_fmt_off_not_on(self):
        """`
        - `# fmt: on` at a deeper indentation level than `# fmt: off` has no effect
        - `# fmt: off` keeps the rest of the code unformatted until a same-indent
            `# fmt: on` found
        """
        for code, formatted in (
            TestSimpleParamFormatting.example_shell_newline,
            TestSimpleParamFormatting.example_params_newline,
            TestSimpleParamFormatting.example_input_threads_newline,
        ):
            expected = (
                "# fmt: off\n"
                + code
                + "\nif 1:\n    a=1\n    # fmt: on\n    b=2\n"
                + code
            )
            assert setup_formatter(expected).get_formatted() == expected

    def test_nested_fmt_on_does_not_override_enclosing_off(self):
        snakecode = (
            "# fmt: off\n"
            "if True:\n"
            "    # fmt: on\n"
            "    rule a:\n"
            '        input: "a"\n'
            "rule b:\n"
            '    input: "b"\n'
        )
        assert setup_formatter(snakecode).get_formatted() == snakecode

    def test_fmt_off_on_in_run(self):
        """# fmt: off inside Python code is handled by Black."""
        code = (
            "# ?\n"
            "x = [1,2,3]\n"
            "# fmt: off\n"
            "y = [  1,   2]\n"
            "s = f'''\n"
            " {y} \n"
            " '''\n"
            "# fmt: on\n"
            "z = [4,5,6]\n"
        )
        expected = (
            "# ?\n"
            "x = [1, 2, 3]\n"
            "# fmt: off\n"
            "y = [  1,   2]\n"
            "s = f'''\n"
            " {y} \n"
            " '''\n"
            "# fmt: on\n"
            "z = [4, 5, 6]\n"
        )
        assert setup_formatter(code).get_formatted() == expected

        """Case 2:
        A run body using two-space indentation is normalised to four spaces.

        The `# fmt: off` region and the f-string contents must stay verbatim,
        while the surrounding Python is still formatted by Black.
        """
        bad_indent = "  "
        snakecode = "rule:\n run:\n" + (
            "".join(f"{bad_indent}{i}\n" for i in code.splitlines())
        )
        snakexpected = f"rule:\n{TAB * 1}run:\n" + (
            f"{TAB * 2}# ?\n"
            f"{TAB * 2}x = [1, 2, 3]\n"
            f"{TAB * 2}# fmt: off\n"
            f"{TAB * 2}y = [  1,   2]\n"
            f"{TAB * 2}s = f'''\n"
            f"{bad_indent} {{y}} \n"
            f"{bad_indent} '''\n"
            f"{TAB * 2}# fmt: on\n"
            f"{TAB * 2}z = [4, 5, 6]\n"
        )
        assert setup_formatter(snakecode).get_formatted() == snakexpected

    def test_fmt_off_on_in_run_complex(self):
        code, formatted = TestSimpleParamFormatting.example_shell_newline
        formatter = setup_formatter(
            f"rule:\n"
            f"{TAB * 1}run:\n"
            f"{TAB * 2}# fmt: off\n"
            f"{TAB * 2}x = [ 1,2,3]\n"
            f"{TAB * 2}# fmt: on\n\n"
            f"sth=1\n"
            f"{code}"
        )
        expected = (
            "rule:\n"
            f"{TAB * 1}run:\n"
            f"{TAB * 2}# fmt: off\n"
            f"{TAB * 2}x = [ 1,2,3]\n"
            f"{TAB * 2}# fmt: on\n\n\n"
            f"sth = 1\n\n\n"
            f"{formatted}"
        )
        assert formatter.get_formatted() == expected
        formatter = setup_formatter(
            f"rule:\n"
            f"{TAB * 1}run:\n"
            f"{TAB * 2}# fmt: off\n"
            f"{TAB * 2}x = [ 1,2,3]\n\n"
            f"sth=1\n"
            f"{code}"
        )
        expected = (
            "rule:\n"
            f"{TAB * 1}run:\n"
            f"{TAB * 2}# fmt: off\n"
            f"{TAB * 2}x = [ 1,2,3]\n\n\n"
            f"sth = 1\n\n\n"
            f"{formatted}"
        )
        assert formatter.get_formatted() == expected

    def test_fmt_off_on_in_rule(self):
        code, formatted = TestSimpleParamFormatting.example_shell_newline
        formatter = setup_formatter(
            f"rule:\n"
            f"{TAB * 1}# fmt: off\n"
            f"{TAB * 1}run:\n"
            f"{TAB * 2}x = [ 1,2,3]\n"
            f"sth=1\n"
            f"{code}"
        )
        expected = (
            "rule:\n"
            f"{TAB * 1}# fmt: off\n"
            f"{TAB * 1}run:\n"
            f"{TAB * 2}x = [ 1,2,3]\n\n\n"
            f"sth = 1\n\n\n"
            f"{formatted}"
        )
        assert formatter.get_formatted() == expected
        formatter = setup_formatter(
            f"rule:\n"
            f"{TAB * 1}message: 'finishing'\n"
            f"{TAB * 1}# Important input\n"
            f"{TAB * 1}input: 'in.txt'\n"
            f"{TAB * 1}# fmt: off\n"
            f"{TAB * 1}log: 'log.txt'\n"
            f"{TAB * 1}name: 'myrule'\n"
            f"{TAB * 1}# fmt: on\n"
            f"{TAB * 1}output: 'out.txt'\n"
            f"{TAB * 1}run:\n"
            f"{TAB * 2}# fmt: off\n"
            f"{TAB * 2}x = [ 1,2,3]\n\n"
            f"sth=1\n"
            f"{code}"
        )
        expected = (
            "rule:\n"
            f"{TAB}message:\n"
            f'{TAB * 2}"finishing"\n'
            f"{TAB}# Important input\n"
            f"{TAB}input:\n"
            f'{TAB * 2}"in.txt",\n'
            f"{TAB}# fmt: off\n"
            f"{TAB}log: 'log.txt'\n"
            f"{TAB}name: 'myrule'\n"
            f"{TAB}# fmt: on\n"
            f"{TAB}output:\n"
            f'{TAB * 2}"out.txt",\n'
            f"{TAB}run:\n"
            f"{TAB * 2}# fmt: off\n"
            f"{TAB * 2}x = [ 1,2,3]\n\n\n"
            f"sth = 1\n\n\n"
            f"{formatted}"
        )
        assert formatter.get_formatted() == expected

    def test_fmt_off_on_in_other(self):
        formatter = setup_formatter(
            "module a: \n"
            f'{TAB * 1}snakefile: "other.smk"\n'
            f"{TAB * 1}# fmt: off\n"
            f"{TAB * 1}config: config\n"
            f'{TAB * 1}prefix: "testmodule"\n'
            f"{TAB * 1}# fmt: on\n"
            f'{TAB * 1}replace_prefix: {{"results/": "results/testmodule/"}}\n'
            f'{TAB * 1}meta_wrapper: "0.72.0/meta/bio/bwa_mapping"\n'
        )
        expected = (
            "module a:\n"
            f"{TAB * 1}snakefile:\n"
            f'{TAB * 2}"other.smk"\n'
            f"{TAB * 1}# fmt: off\n"
            f"{TAB * 1}config: config\n"
            f'{TAB * 1}prefix: "testmodule"\n'
            f"{TAB * 1}# fmt: on\n"
            f"{TAB * 1}replace_prefix:\n"
            f'{TAB * 2}{{"results/": "results/testmodule/"}}\n'
            f"{TAB * 1}meta_wrapper:\n"
            f'{TAB * 2}"0.72.0/meta/bio/bwa_mapping"\n'
        )
        assert formatter.get_formatted() == expected

    def test_fmt_off_lagging_comments(self):
        expected = f"if 1:\n{TAB * 1}lagging_comments\n\n{TAB * 1}# fmtany\n"
        assert setup_formatter(expected).get_formatted() == expected
        expected = (
            "if 1:\n"
            f"{TAB * 1}lagging_comments\n"
            "\n"
            f"{TAB * 1}# fmt: off\n"
            f"{TAB * 1}rule a:\n"
            f'{TAB * 2}input: "sth"\n'
            f'{TAB * 2}name: "sth"\n'
            f"{TAB * 1}# fmt: on\n"
        )
        assert setup_formatter(expected).get_formatted() == expected
        expected = (
            "if 1:\n"
            f"{TAB * 1}# lagging_comments\n"
            f"{TAB * 1}# fmt: off\n"
            f"{TAB * 1}rule a:\n"
            f'{TAB * 2}input: "sth"\n'
            f'{TAB * 2}name: "sth"\n'
            f"{TAB * 1}# fmt: on\n"
        )
        assert setup_formatter(expected).get_formatted() == expected

    def test_fmt_skip_in_python(self):
        formatter = setup_formatter(
            "if 1:\n"
            f"{TAB}x = [ 1,2,3] # fmt: skip\n"
            f"{TAB}sth=1 # comment no skip\n"
            f"{TAB}y = [4,5,6]"
        )
        expected = (
            "if 1:\n"
            f"{TAB}x = [ 1,2,3] # fmt: skip\n"
            f"{TAB}sth = 1  # comment no skip\n"
            f"{TAB}y = [4, 5, 6]\n"
        )
        assert formatter.get_formatted() == expected

    def test_fmt_skip_in_directive(self):
        formatter = setup_formatter(
            "rule a:\n"
            " params:\n"
            "  x = [ 1,2,3] # fmt: skip\n"
            " input: a= 'sth'   # fmt: skip\n"
        )
        expected = (
            "rule a:\n"
            f"{TAB}params:\n"
            f"{TAB * 2}x = [ 1,2,3] # fmt: skip\n"
            f"{TAB}input: a= 'sth'   # fmt: skip\n"
        )
        assert formatter.get_formatted() == expected

    def test_fmt_off_preserves_multiline_directive_header(self):
        snakecode = (
            "rule a:\n"
            "    # fmt: off\n"
            "    input: (\n"
            '        "a",\n'
            '        "b",\n'
            "    )\n"
            "    # fmt: on\n"
            '    output: "c"\n'
        )
        expected = (
            "rule a:\n"
            "    # fmt: off\n"
            "    input: (\n"
            '        "a",\n'
            '        "b",\n'
            "    )\n"
            "    # fmt: on\n"
            f"{TAB}output:\n"
            f'{TAB * 2}"c",\n'
        )
        assert setup_formatter(snakecode).get_formatted() == expected

    def test_fmt_on_inside_rule_takes_effect(self):
        snakecode = (
            "rule a:\n"
            "    # fmt: off\n"
            '    input: "a"\n'
            "    # fmt: on\n"
            '    output: "b"\n'
        )
        expected = (
            "rule a:\n"
            f"{TAB}# fmt: off\n"
            f'{TAB}input: "a"\n'
            f"{TAB}# fmt: on\n"
            f"{TAB}output:\n"
            f'{TAB * 2}"b",\n'
        )
        assert setup_formatter(snakecode).get_formatted() == expected

    def test_fmt_off_comments_follow_directive_indent(self):
        expected = (
            "if x:\n"
            "\n"
            f"{TAB}rule a:\n"
            f"{TAB * 2}# fmt: off\n"
            f"{TAB * 2}  # comment\n"
            f'{TAB * 2}output: "a"\n'
        )
        for indent in ("  ", "\t"):
            snakecode = (
                "if x:\n"
                f"{indent}rule a:\n"
                f"{indent * 2}# fmt: off\n"
                f"{indent * 2}  # comment\n"
                f'{indent * 2}output: "a"\n'
            )
            formatted = setup_formatter(snakecode).get_formatted()
            assert formatted == expected
            assert setup_formatter(expected).get_formatted() == expected


class TestUnformattedDirectiveBlankLines:
    @pytest.mark.parametrize(
        "following", ['rule b:\n    input:\n        "x",\n', 'include: "x"\n']
    )
    @pytest.mark.parametrize("body", ['input:   "a"', "run:\n            x=1"])
    def test_fmt_off_in_if_before_snakemake_block(self, body, following):
        """The blank lines must not grow on every run."""
        snakecode = (
            f"if x:\n    # fmt: off\n    rule a:\n        {body}\n\n\n{following}"
        )
        assert setup_formatter(snakecode).get_formatted() == snakecode

    @pytest.mark.parametrize(
        "inner",
        [
            'def f():\n        rule a:\n            input:   "a"',
            'if y:\n        rule a:\n            input:   "a"',
        ],
    )
    def test_fmt_off_in_nested_block_before_snakemake_block(self, inner):
        """The blank lines must not grow through nested disabled scopes."""
        snakecode = (
            f"if x:\n    # fmt: off\n    {inner}\n\n\n"
            'rule b:\n    input:\n        "x",\n'
        )
        assert setup_formatter(snakecode).get_formatted() == snakecode

    @pytest.mark.parametrize(
        "snakecode,expected",
        [
            (
                "rule a:\n"
                "    # fmt: off\n"
                "    shell:\n"
                '        "x"\n'
                "\n\n"
                "y = 2\n",
                None,
            ),
            (
                "rule a:\n"
                "    # fmt: off\n"
                "    shell:\n"
                '        "x"\n'
                "\n\n"
                'rule b:\n    shell: "true"\n',
                "rule a:\n"
                f"{TAB}# fmt: off\n"
                f"{TAB}shell:\n"
                f'{TAB * 2}"x"\n'
                "\n\n"
                "rule b:\n"
                f"{TAB}shell:\n"
                f'{TAB * 2}"true"\n',
            ),
            (
                "rule a:\n"
                "    # fmt: off[next]\n"
                "    run:\n"
                "        x = 1\n"
                "\n\n"
                'rule b:\n    shell: "true"\n',
                "rule a:\n"
                "    # fmt: off[next]\n"
                "    run:\n"
                "        x = 1\n"
                "\n\n"
                "rule b:\n"
                f"{TAB}shell:\n"
                f'{TAB * 2}"true"\n',
            ),
            (
                "rule a:\n"
                "    input:  # fmt: skip\n"
                '        "x"\n'
                "\n\n"
                'rule b:\n    shell: "true"\n',
                "rule a:\n"
                "    input:  # fmt: skip\n"
                '        "x"\n'
                "\n\n"
                "rule b:\n"
                f"{TAB}shell:\n"
                f'{TAB * 2}"true"\n',
            ),
            (
                "rule a:\n"
                "    input:  # fmt: skip\n"
                '        "x"\n'
                "\n\n"
                "y = 2\n",
                None,
            ),
        ],
    )
    def test_separator_does_not_grow_on_reformat(self, snakecode, expected):
        formatted = setup_formatter(snakecode).get_formatted()
        if expected is None:
            assert formatted == snakecode
        else:
            assert formatted == expected == setup_formatter(formatted).get_formatted()

    def test_fmt_off_at_eof_strips_trailing_blank_lines(self):
        snakecode = (
            "rule a:\n" "    # fmt: off\n" "    shell:\n" '        "x"\n' "\n\n\n"
        )
        expected = "rule a:\n" "    # fmt: off\n" "    shell:\n" '        "x"\n'
        formatted = setup_formatter(snakecode).get_formatted()
        assert formatted == expected == setup_formatter(formatted).get_formatted()

    def test_fmt_off_preserves_multiline_directive_header(self):
        snakecode = (
            "rule a:\n"
            "    # fmt: off\n"
            "    input: (\n"
            '        "a",\n'
            '        "b",\n'
            "    )\n"
            "    # fmt: on\n"
            '    output: "c"\n'
        )
        expected = (
            "rule a:\n"
            "    # fmt: off\n"
            "    input: (\n"
            '        "a",\n'
            '        "b",\n'
            "    )\n"
            "    # fmt: on\n"
            f"{TAB}output:\n"
            f'{TAB * 2}"c",\n'
        )
        assert setup_formatter(snakecode).get_formatted() == expected

    def test_fmt_on_inside_rule_takes_effect(self):
        snakecode = (
            "rule a:\n"
            "    # fmt: off\n"
            '    input: "a"\n'
            "    # fmt: on\n"
            '    output: "b"\n'
        )
        expected = (
            "rule a:\n"
            f"{TAB}# fmt: off\n"
            f'{TAB}input: "a"\n'
            f"{TAB}# fmt: on\n"
            f"{TAB}output:\n"
            f'{TAB * 2}"b",\n'
        )
        assert setup_formatter(snakecode).get_formatted() == expected


class TestFmtOffSort:
    def test_fmt_off_sort(self):
        for code, formatted in (
            TestSortFormatting.sorting_comprehensive,
            TestSortFormatting.sort_with_comments,
            TestSortFormatting.sort_inline_comments,
            TestSortFormatting.sort_module,
        ):
            # baseline: `# fmt: on` without a preceding `# fmt: off*` is a no-op
            # and act as a normal comment
            code1 = code + "\n\n# fmt: on\n" + code
            expected = formatted + "\n\n# fmt: on\n" + formatted
            assert setup_formatter(code1, sort_params=True).get_formatted() == expected
            assert (
                setup_formatter(expected, sort_params=True).get_formatted() == expected
            )

            # `# fmt: off[sort]` disables sorting for the rest of the rule
            formatted_code = setup_formatter(code).get_formatted()
            code1 = "# fmt: off[sort]\n" + code
            expected = "# fmt: off[sort]\n" + formatted_code
            assert setup_formatter(code1, sort_params=True).get_formatted() == expected
            assert (
                setup_formatter(expected, sort_params=True).get_formatted() == expected
            )

            # `# fmt: off[sort]` disables sorting for the second rule
            code2 = code1 + "\n\n# nothing\n" + code
            expected2 = expected + "\n\n# nothing\n" + formatted_code
            assert setup_formatter(code2, sort_params=True).get_formatted() == expected2

            # `# fmt: on[sort]` re-enables sorting after `# fmt: off[sort]`
            code2 = code1 + "\n\n# fmt: on[sort]\n" + code
            expected2 = expected + "\n\n# fmt: on[sort]\n" + formatted
            assert setup_formatter(code2, sort_params=True).get_formatted() == expected2
            assert (
                setup_formatter(expected2, sort_params=True).get_formatted()
                == expected2
            )

            # plain `# fmt: on` also re-enables sorting after `# fmt: off[sort]`
            code2 = code1 + "\n\n# fmt: on\n" + code
            expected2 = expected + "\n\n# fmt: on\n" + formatted
            assert setup_formatter(code2, sort_params=True).get_formatted() == expected2
            assert (
                setup_formatter(expected2, sort_params=True).get_formatted()
                == expected2
            )

    def test_fmt_on_next_does_not_enable_sorting(self):
        snakecode = (
            "# fmt: off[sort]\n"
            "# fmt: on[next]\n"
            "rule a:\n"
            '    output: "o"\n'
            '    input: "i"\n'
        )
        expected = (
            "# fmt: off[sort]\n"
            "# fmt: on[next]\n"
            "rule a:\n"
            f"{TAB}output:\n"
            f'{TAB * 2}"o",\n'
            f"{TAB}input:\n"
            f'{TAB * 2}"i",\n'
        )
        assert setup_formatter(snakecode, sort_params=True).get_formatted() == expected

    def test_fmt_on_inside_rule_does_not_enable_outer_sort_off(self):
        snakecode = (
            "# fmt: off[sort]\n"
            "rule a:\n"
            "    # fmt: on\n"
            '    output: "o"\n'
            '    input: "i"\n'
        )
        expected = (
            "# fmt: off[sort]\n"
            "rule a:\n"
            f"{TAB}# fmt: on\n"
            f"{TAB}output:\n"
            f'{TAB * 2}"o",\n'
            f"{TAB}input:\n"
            f'{TAB * 2}"i",\n'
        )
        assert setup_formatter(snakecode, sort_params=True).get_formatted() == expected

    def test_fmt_off_sort_dedent(self):
        """A deeper `# fmt: on` has no effect on sorting, while a deeper
        `# fmt: on[sort]` re-enables sorting for that nested block only.
        """
        code1, formatted0 = TestSortFormatting.sorting_comprehensive
        formatted1 = setup_formatter(code1).get_formatted()
        code2, formatted2 = TestSortFormatting.sort_with_comments
        formatted2 = setup_formatter(code2).get_formatted()
        code = (
            "# fmt: off[sort]\n"
            "if 1:\n"
            " # fmt: on\n"
            + "".join("  " + i for i in code1.splitlines(keepends=True)).rstrip()
            + "\n"
            + code2.rstrip()
        )
        expected = (
            "# fmt: off[sort]\n"
            "if 1:\n"
            f"{TAB}# fmt: on\n"
            + "".join(TAB + i for i in formatted1.splitlines(keepends=True)).rstrip()
            + "\n"
            "\n\n" + formatted2
        )
        assert setup_formatter(code, sort_params=True).get_formatted() == expected
        assert setup_formatter(expected, sort_params=True).get_formatted() == expected
        code = (
            "# fmt: off[sort]\n"
            "if 1:\n"
            " # fmt: on[sort]\n"
            + "".join("  " + i for i in code1.splitlines(keepends=True)).rstrip()
            + "\n"
            + code2.rstrip()
        )
        expected = (
            "# fmt: off[sort]\n"
            "if 1:\n"
            f"{TAB}# fmt: on[sort]\n"
            + "".join(TAB + i for i in formatted0.splitlines(keepends=True)).rstrip()
            + "\n"
            "\n\n" + formatted2
        )
        assert setup_formatter(code, sort_params=True).get_formatted() == expected
        assert setup_formatter(expected, sort_params=True).get_formatted() == expected

    def test_fmt_off_sort_on_noeffect(self):
        code1, formatted1 = TestSortFormatting.sorting_comprehensive
        code2, formatted2 = TestSortFormatting.sort_with_comments
        formatted2 = setup_formatter(code2).get_formatted()
        code3, formatted3 = TestSortFormatting.sort_inline_comments
        code = (
            code1.rstrip() + "\n"
            "\n"
            "if 1:\n"
            " # fmt: off[sort]\n"
            + "".join("  " + i for i in code2.splitlines(keepends=True)).rstrip()
            + "\n"
            "\n\n" + code3
        )
        expected = (
            formatted1 + "\n\n"
            "if 1:\n"
            f"{TAB}# fmt: off[sort]\n"
            + "".join(TAB + i for i in formatted2.splitlines(keepends=True))
            + "\n\n"
            + formatted3
        )
        assert setup_formatter(code, sort_params=True).get_formatted() == expected
        assert setup_formatter(expected, sort_params=True).get_formatted() == expected

    def test_fmt_off_sort_nothing(self):
        code1, formatted1 = TestSortFormatting.sorting_comprehensive
        code3, formatted3 = TestSortFormatting.sort_inline_comments
        code = code1.rstrip() + "\n\nif 1:\n pass\n\n\n" + code3
        expected = formatted1 + f"\n\nif 1:\n{TAB}pass\n\n\n" + formatted3
        assert setup_formatter(code, sort_params=True).get_formatted() == expected
        assert setup_formatter(expected, sort_params=True).get_formatted() == expected

    def test_fmt_off_sort_between_directive(self):
        """
        if you turn off sorting around one directive half way through the rule,
        you would sort the half above it and the half below it,
        the directive(s) that is surrounded by `# fmt: off` remain
        at the same index within the rule.
        """
        code = (
            "rule all:\n"
            f"{TAB}params: p=1\n"
            f"{TAB}resources: mem_mb=100\n"
            f"{TAB}threads: 4\n"
            f"{TAB}conda: 'env.yaml'\n"
            f"{TAB}message: 'finishing'\n"
            f"{TAB}# fmt: off[sort]\n"
            f"{TAB}log: 'log.txt'\n"
            f"{TAB}output: 'out.txt'\n"
            f"{TAB}# before fmt\n"
            f"{TAB}# fmt: on[sort]\n"
            f"{TAB}# Important input\n"
            f"{TAB}input: 'in.txt'\n"
            f"{TAB}name: 'myrule'\n"
            f"{TAB}shell: 'echo done'\n"
        )
        expected = (
            "rule all:\n"
            f"{TAB}conda:\n"
            f'{TAB * 2}"env.yaml"\n'
            f"{TAB}threads: 4\n"
            f"{TAB}resources:\n"
            f"{TAB * 2}mem_mb=100,\n"
            f"{TAB}params:\n"
            f"{TAB * 2}p=1,\n"
            f"{TAB}message:\n"
            f'{TAB * 2}"finishing"\n'
            f"{TAB}# fmt: off[sort]\n"
            f"{TAB}log:\n"
            f'{TAB * 2}"log.txt",\n'
            f"{TAB}output:\n"
            f'{TAB * 2}"out.txt",\n'
            f"{TAB}# before fmt\n"
            f"{TAB}# fmt: on[sort]\n"
            f"{TAB}name:\n"
            f'{TAB * 2}"myrule"\n'
            f"{TAB}# Important input\n"
            f"{TAB}input:\n"
            f'{TAB * 2}"in.txt",\n'
            f"{TAB}shell:\n"
            f'{TAB * 2}"echo done"\n'
        )
        assert setup_formatter(code, sort_params=True).get_formatted() == expected
        assert setup_formatter(expected, sort_params=True).get_formatted() == expected

    def test_fmt_off_sort_between_directive2(self):
        """
        In this case, the `# fmt: on` is directly parsed from `Parser.process_keyword`
        """
        code = (
            "rule all:\n"
            " params: p=1\n"
            " resources: mem_mb=100\n"
            " threads: 4\n"
            " conda: 'env.yaml'\n"
            " message: 'finishing'\n"
            " # fmt: off[sort]\n"
            " log: 'log.txt'\n"
            " output: 'out.txt'\n"
            " # fmt: on[sort]\n"
            " # Important input\n"
            " input: 'in.txt'\n"
            " name: 'myrule'\n"
            " shell: 'echo done'\n"
        )
        expected = (
            "rule all:\n"
            f"{TAB}conda:\n"
            f'{TAB * 2}"env.yaml"\n'
            f"{TAB}threads: 4\n"
            f"{TAB}resources:\n"
            f"{TAB * 2}mem_mb=100,\n"
            f"{TAB}params:\n"
            f"{TAB * 2}p=1,\n"
            f"{TAB}message:\n"
            f'{TAB * 2}"finishing"\n'
            f"{TAB}# fmt: off[sort]\n"
            f"{TAB}log:\n"
            f'{TAB * 2}"log.txt",\n'
            f"{TAB}output:\n"
            f'{TAB * 2}"out.txt",\n'
            f"{TAB}# fmt: on[sort]\n"
            f"{TAB}name:\n"
            f'{TAB * 2}"myrule"\n'
            f"{TAB}# Important input\n"
            f"{TAB}input:\n"
            f'{TAB * 2}"in.txt",\n'
            f"{TAB}shell:\n"
            f'{TAB * 2}"echo done"\n'
        )
        assert setup_formatter(code, sort_params=True).get_formatted() == expected
        assert setup_formatter(expected, sort_params=True).get_formatted() == expected

    def test_fmt_off_sort_between_directive_empty(self):
        code = (
            "rule all:\n"
            f"{TAB}params: p=1\n"
            f"{TAB}resources: mem_mb=100\n"
            f"{TAB}threads: 4\n"
            f"{TAB}conda: 'env.yaml'\n"
            f"{TAB}message: 'finishing'\n"
            f"{TAB}# fmt: off[sort]\n"
            f"{TAB}# fmt: on\n"
            f"{TAB}# Important input\n"
            f"{TAB}input: 'in.txt'\n"
            f"{TAB}name: 'myrule'\n"
            f"{TAB}shell: 'echo done'\n"
        )
        expected = (
            "rule all:\n"
            f"{TAB}conda:\n"
            f'{TAB * 2}"env.yaml"\n'
            f"{TAB}threads: 4\n"
            f"{TAB}resources:\n"
            f"{TAB * 2}mem_mb=100,\n"
            f"{TAB}params:\n"
            f"{TAB * 2}p=1,\n"
            f"{TAB}message:\n"
            f'{TAB * 2}"finishing"\n'
            f"{TAB}# fmt: off[sort]\n"
            f"{TAB}# fmt: on\n"
            f"{TAB}name:\n"
            f'{TAB * 2}"myrule"\n'
            f"{TAB}# Important input\n"
            f"{TAB}input:\n"
            f'{TAB * 2}"in.txt",\n'
            f"{TAB}shell:\n"
            f'{TAB * 2}"echo done"\n'
        )
        assert setup_formatter(code, sort_params=True).get_formatted() == expected
        assert setup_formatter(expected, sort_params=True).get_formatted() == expected

    def test_fmt_on_sort_directly_followed_by_directive(self):
        """
        No blank line is added after `# fmt: on[sort]`,
        and formatting the output again leaves it unchanged (issue #321).
        """
        code = (
            "rule all:\n"
            f"{TAB}params: p=1\n"
            f"{TAB}threads: 4\n"
            f"{TAB}# fmt: off[sort]\n"
            f"{TAB}log: 'log.txt'\n"
            f"{TAB}output: 'out.txt'\n"
            f"{TAB}# fmt: on[sort]\n"
            f"{TAB}input: 'in.txt'\n"
            f"{TAB}name: 'myrule'\n"
            f"{TAB}run:\n"
            f"{TAB * 2}x = 1\n"
        )
        expected = (
            "rule all:\n"
            f"{TAB}threads: 4\n"
            f"{TAB}params:\n"
            f"{TAB * 2}p=1,\n"
            f"{TAB}# fmt: off[sort]\n"
            f"{TAB}log:\n"
            f'{TAB * 2}"log.txt",\n'
            f"{TAB}output:\n"
            f'{TAB * 2}"out.txt",\n'
            f"{TAB}# fmt: on[sort]\n"
            f"{TAB}name:\n"
            f'{TAB * 2}"myrule"\n'
            f"{TAB}input:\n"
            f'{TAB * 2}"in.txt",\n'
            f"{TAB}run:\n"
            f"{TAB * 2}x = 1\n"
        )
        assert setup_formatter(code, sort_params=True).get_formatted() == expected
        assert setup_formatter(expected, sort_params=True).get_formatted() == expected

    @pytest.mark.parametrize(
        "region_end, expected_region_end",
        [
            # blank lines after `# fmt: on[sort]`, as left behind by issue #321
            (
                f"{TAB}# fmt: on[sort]\n\n\n",
                f"{TAB}# fmt: on[sort]\n",
            ),
            # a comment before `# fmt: on[sort]` makes the parser reach it from
            # Python code rather than from the previous directive
            (
                f"{TAB}# before fmt\n{TAB}# fmt: on[sort]\n",
                f"{TAB}# before fmt\n{TAB}# fmt: on[sort]\n",
            ),
            (
                f"{TAB}# before fmt\n{TAB}# fmt: on[sort]\n\n\n",
                f"{TAB}# before fmt\n{TAB}# fmt: on[sort]\n",
            ),
        ],
        ids=["blank_lines_after", "comment_before", "comment_before_blank_lines_after"],
    )
    def test_fmt_on_sort_no_blank_line_before_next_directive(
        self, region_end, expected_region_end
    ):
        code = (
            "rule all:\n"
            f"{TAB}# fmt: off[sort]\n"
            f"{TAB}output: 'out.txt'\n" + region_end + f"{TAB}input: 'in.txt'\n"
            f"{TAB}name: 'myrule'\n"
        )
        expected = (
            "rule all:\n"
            f"{TAB}# fmt: off[sort]\n"
            f"{TAB}output:\n"
            f'{TAB * 2}"out.txt",\n' + expected_region_end + f"{TAB}name:\n"
            f'{TAB * 2}"myrule"\n'
            f"{TAB}input:\n"
            f'{TAB * 2}"in.txt",\n'
        )
        assert setup_formatter(code, sort_params=True).get_formatted() == expected
        assert setup_formatter(expected, sort_params=True).get_formatted() == expected

    def test_fmt_on_sort_ends_rule(self):
        """Blank lines after a rule-ending `# fmt: on[sort]` don't accumulate"""
        code = (
            "rule a:\n"
            f"{TAB}# fmt: off[sort]\n"
            f"{TAB}output: 'out.txt'\n"
            f"{TAB}input: 'in.txt'\n"
            f"{TAB}# fmt: on[sort]\n"
            "\n"
            "\n"
            "rule b:\n"
            f"{TAB}output: 'o'\n"
            f"{TAB}input: 'i'\n"
        )
        expected = (
            "rule a:\n"
            f"{TAB}# fmt: off[sort]\n"
            f"{TAB}output:\n"
            f'{TAB * 2}"out.txt",\n'
            f"{TAB}input:\n"
            f'{TAB * 2}"in.txt",\n'
            f"{TAB}# fmt: on[sort]\n"
            "\n"
            "\n"
            "rule b:\n"
            f"{TAB}input:\n"
            f'{TAB * 2}"i",\n'
            f"{TAB}output:\n"
            f'{TAB * 2}"o",\n'
        )
        assert setup_formatter(code, sort_params=True).get_formatted() == expected
        assert setup_formatter(expected, sort_params=True).get_formatted() == expected

    def test_fmt_on_sort_inside_rule_takes_effect(self):
        snakecode = (
            "rule a:\n"
            "    # fmt: off[sort]\n"
            '    output: "b"\n'
            "    # fmt: on[sort]\n"
            "    threads: 2\n"
            '    input: "a"\n'
        )
        expected = (
            "rule a:\n"
            f"{TAB}# fmt: off[sort]\n"
            f"{TAB}output:\n"
            f'{TAB * 2}"b",\n'
            f"{TAB}# fmt: on[sort]\n"
            f"{TAB}input:\n"
            f'{TAB * 2}"a",\n'
            f"{TAB}threads: 2\n"
        )
        assert setup_formatter(snakecode, sort_params=True).get_formatted() == expected


class TestFmtOffNext:
    def test_fmt_off_next(self):
        for code, formatted in (
            TestSimpleParamFormatting.example_shell_newline,
            TestSimpleParamFormatting.example_params_newline,
            TestSimpleParamFormatting.example_input_threads_newline,
        ):
            code1 = "\n\n# fmt: off[next]\n" + code + "\n" + code
            expected = "# fmt: off[next]\n" + code.strip("\n") + "\n\n\n" + formatted
            assert setup_formatter(code1).get_formatted() == expected
            code1 = code.rstrip() + "\n\n# fmtnext\n" + "\n\n\n" + code
            expected = (
                formatted.rstrip() + "\n\n\n" + "# fmtnext\n" + "\n\n" + formatted
            )
            assert setup_formatter(code1).get_formatted() == expected
            code1 = code.rstrip() + "\n\n# fmt: off[next]\n" + code + "\n\n\n" + code
            expected = (
                formatted.rstrip()
                + "\n\n\n"
                + "# fmt: off[next]\n"
                + code.strip("\n")
                + "\n\n\n"
                + formatted
            )
            assert setup_formatter(code1).get_formatted() == expected
            code1 = code + "\n# fmt: off[next]\n" + code
            expected = formatted + "\n\n# fmt: off[next]\n" + code
            assert setup_formatter(code1).get_formatted() == expected
            code1 = code + "\n# fmt: off[next]\n" + code + "\n\n"
            expected = formatted + "\n\n# fmt: off[next]\n" + code.rstrip("\n") + "\n"
            assert setup_formatter(code1).get_formatted() == expected

    def test_rule_if_rule(self):
        code1, format1 = TestSimpleParamFormatting.example_shell_newline
        code2, format2 = TestSimpleParamFormatting.example_params_newline
        code3, format3 = TestSimpleParamFormatting.example_input_threads_newline
        formatter = setup_formatter(
            code1 + "\n"
            "if 1:\n" + "".join(" " + i for i in code2.splitlines(keepends=True)) + "\n"
            f"{code3}"
        )
        expected = (
            format1
            + "\n\n"
            + "if 1:\n\n"
            + "".join(f"{TAB * 1}" + i for i in format2.splitlines(keepends=True))
            + "\n\n"
            + format3
        )
        assert formatter.get_formatted() == expected

    def test_rule_if2_rule(self):
        code1, format1 = TestSimpleParamFormatting.example_shell_newline
        code2, format2 = TestSimpleParamFormatting.example_params_newline
        code3, format3 = TestSimpleParamFormatting.example_input_threads_newline
        formatter = setup_formatter(
            code1 + "\n"
            "if 1:\n"
            " if 2:\n"
            + "".join("  " + i for i in code2.splitlines(keepends=True))
            + "\n"
            + "".join(" " + i for i in code2.splitlines(keepends=True))
            + "\n"
            f"{code3}"
        )
        expected = (
            format1
            + "\n\n"
            + "if 1:\n"
            + f"{TAB * 1}if 2:\n\n"
            + "".join(f"{TAB * 2}" + i for i in format2.splitlines(keepends=True))
            + "\n"
            + "".join(f"{TAB * 1}" + i for i in format2.splitlines(keepends=True))
            + "\n\n"
            + format3
        )
        assert formatter.get_formatted() == expected
        formatter = setup_formatter(
            code1 + "\n"
            "if 1:\n"
            " if 2:\n"
            + "".join("  " + i for i in code2.splitlines(keepends=True)).rstrip("\n")
            + "\n"
            " # fmt: off[next]\n"
            + "".join(" " + i for i in code2.splitlines(keepends=True))
            + "\n"
            + code3
        )
        expected = (
            format1
            + "\n\n"
            + "if 1:\n"
            + f"{TAB * 1}if 2:\n\n"
            + "".join(
                f"{TAB * 2}" + i for i in format2.splitlines(keepends=True)
            ).rstrip("\n")
            + "\n"
            + "\n"
            f"{TAB * 1}# fmt: off[next]\n"
            + "".join(f"{TAB * 1}" + i for i in code2.splitlines(keepends=True))
            + "\n"
            + "\n\n"
            + format3
        )
        assert formatter.get_formatted() == expected
        formatter = setup_formatter(
            code1 + "\n"
            "if 1:\n"
            " if 2:\n"
            "  sth\n"
            + "\n"
            + "".join(" " + i for i in code2.splitlines(keepends=True)).rstrip("\n")
            + "\n"
            f"{code3}"
        )
        expected = (
            format1 + "\n\n"
            "if 1:\n"
            f"{TAB * 1}if 2:\n"
            f"{TAB * 2}sth\n"
            + "\n"
            + "".join(f"{TAB * 1}" + i for i in format2.splitlines(keepends=True))
            + "\n\n"
            + format3
        )
        assert formatter.get_formatted() == expected
        formatter = setup_formatter(
            code1 + "\n"
            "if 1:\n"
            " if 2:\n"
            "  # fmt: off[next]\n"
            + "".join("  " + i for i in code2.splitlines(keepends=True))
            + "\n"
            + "".join(" " + i for i in code2.splitlines(keepends=True)).rstrip("\n")
            + "\n"
            f"{code3}"
        )
        expected = (
            format1 + "\n\n"
            "if 1:\n"
            f"{TAB * 1}if 2:\n"
            f"{TAB * 2}# fmt: off[next]\n"
            + "".join(f"{TAB * 2}" + i for i in code2.splitlines(keepends=True)).rstrip(
                "\n"
            )
            + "\n\n"
            + "".join(f"{TAB * 1}" + i for i in format2.splitlines(keepends=True))
            + "\n\n"
            + format3
        )
        assert formatter.get_formatted() == expected

    def test_fmt_off_next_in_if(self):
        code1, format1 = TestSimpleParamFormatting.example_shell_newline
        code2, format2 = TestSimpleParamFormatting.example_params_newline
        code3, format3 = TestSimpleParamFormatting.example_input_threads_newline
        formatter = setup_formatter(
            code1 + "\n# fmt: \n"
            "if 1:\n"
            + "".join(" " + i for i in code2.splitlines(keepends=True))
            + f"\n"
            f"{code3}"
        )
        expected = (
            format1
            + "\n\n# fmt:\n"
            + "if 1:\n\n"
            + "".join(f"{TAB * 1}" + i for i in format2.splitlines(keepends=True))
            + "\n"
            + "\n"
            + format3
        )
        assert formatter.get_formatted() == expected
        # `# fmt: off[next]` only targets Snakemake keyword blocks. A Python
        # colon block (`if`) is not a target, so the nested rule is formatted.
        formatter = setup_formatter(
            code1.rstrip("\n") + "\n# fmt: off[next]\n"
            "if 1:\n"
            + "".join(" " + i for i in code2.splitlines(keepends=True))
            + "\n"
            + code3
        )
        expected = (
            format1 + "\n\n# fmt: off[next]\n"
            "if 1:\n\n"
            + "".join(f"{TAB * 1}" + i for i in format2.splitlines(keepends=True))
            + "\n\n"
            + format3
        )
        assert formatter.get_formatted() == expected

    def test_fmt_off_next_in_2if(self):
        code1, format1 = TestSimpleParamFormatting.example_shell_newline
        code2, format2 = TestSimpleParamFormatting.example_params_newline
        code3, format3 = TestSimpleParamFormatting.example_input_threads_newline
        formatter = setup_formatter(
            code1.rstrip("\n") + "\n"
            "if 1:\n"
            " \n# fmt:\n"
            + "".join(" " + i for i in code2.splitlines(keepends=True))
            + "\n"
            + "".join(" " + i for i in code3.splitlines(keepends=True))
        )
        expected = (
            format1.rstrip("\n") + "\n"
            "\n\n"
            "if 1:\n\n"
            f"{TAB * 1}# fmt:\n"
            + "".join(f"{TAB * 1}" + i for i in format2.splitlines(keepends=True))
            + "\n"
            + "".join(f"{TAB * 1}" + i for i in format3.splitlines(keepends=True))
        )
        assert formatter.get_formatted() == expected
        formatter = setup_formatter(
            code1.rstrip("\n") + "\n"
            "if 1:\n"
            "\n # fmt: off[next]\n"
            + "".join(" " + i for i in code2.splitlines(keepends=True))
            + "\n"
            + "".join(" " + i for i in code3.splitlines(keepends=True))
        )
        expected = (
            format1.rstrip("\n") + "\n"
            "\n\n"
            "if 1:\n"
            "\n"
            f"{TAB * 1}# fmt: off[next]\n"
            + "".join(f"{TAB * 1}" + i for i in code2.splitlines(keepends=True)).strip(
                "\n"
            )
            + "\n\n"
            + "".join(f"{TAB * 1}" + i for i in format3.splitlines(keepends=True))
        )
        assert formatter.get_formatted() == expected

    def test_fmt_off_2(self):
        formatter = setup_formatter(
            "if 1:\n"
            " rule a:\n"
            '  input: "foo"\n'
            " # fmt: off[next]\n"
            " rule b:\n"
            '  input: "bar"\n'
            "\n"
            " # fmt: off[next]\n"
            " rule c:\n"
            '  input: "baz"\n'
            "rule d:\n"
            ' input: "qux"\n'
        )
        assert formatter.get_formatted() == (
            f"if 1:\n"
            f"\n"
            f"{TAB}rule a:\n"
            f"{TAB * 2}input:\n"
            f'{TAB * 3}"foo",\n'
            "\n"
            f"{TAB}# fmt: off[next]\n"
            f"{TAB}rule b:\n"
            f'{TAB} input: "bar"\n'
            "\n"
            f"{TAB}# fmt: off[next]\n"
            f"{TAB}rule c:\n"
            f'{TAB} input: "baz"\n'
            f"\n"
            f"\n"
            f"rule d:\n"
            f"{TAB}input:\n"
            f'{TAB * 2}"qux",\n'
        )

    def test_fmt_off_next_applies_to_one_directive_only(self):
        snakecode = (
            "rule a:\n"
            f"{TAB}# fmt: off[next]\n"
            f'{TAB}input: "a",  "b"\n'
            f'{TAB}output: "c",  "d"\n'
        )
        expected = (
            "rule a:\n"
            f"{TAB}# fmt: off[next]\n"
            f'{TAB}input: "a",  "b"\n'
            f"{TAB}output:\n"
            f'{TAB * 2}"c",\n'
            f'{TAB * 2}"d",\n'
        )
        assert setup_formatter(snakecode).get_formatted() == expected


class TestShellBlockFormatting:
    """End-to-end tests for shell block formatting via shfmt.

    The unformatted input uses an if/then/fi block that shfmt normalises to
    `if ...; then` form — a visible, deterministic transformation we can assert on.
    """

    _UNFORMATTED = (
        "rule align:\n"
        f"{TAB}shell:\n"
        f'{TAB * 2}"""\n'
        f"{TAB * 2}if [ -s /tmp/out ]\n"
        f"{TAB * 2}then\n"
        f"{TAB * 2}echo done\n"
        f"{TAB * 2}fi\n"
        f'{TAB * 2}"""\n'
    )
    _FORMATTED = (
        "rule align:\n"
        f"{TAB}shell:\n"
        f'{TAB * 2}"""\n'
        f"{TAB * 2}if [ -s /tmp/out ]; then\n"
        f"{TAB * 3}echo done\n"
        f"{TAB * 2}fi\n"
        f'{TAB * 2}"""\n'
    )

    def test_default_on_formats_shell(self):
        """Shell formatting is enabled by default and reformats shell content."""
        assert (
            setup_formatter(self._UNFORMATTED, format_shell=True).get_formatted()
            == self._FORMATTED
        )

    def test_format_shell_false_preserves_shell(self):
        """Setting format_shell=False leaves the shell body untouched."""
        assert (
            setup_formatter(self._UNFORMATTED, format_shell=False).get_formatted()
            == self._UNFORMATTED
        )

    def test_fmt_skip_on_shell_head_preserves_body(self):
        snakecode = (
            "rule a:\n"
            "    shell:  # fmt: skip\n"
            '        """\n'
            "  echo   hi\n"
            '"""\n'
        )
        assert (
            setup_formatter(snakecode, format_shell=True).get_formatted() == snakecode
        )

    @pytest.mark.parametrize(
        "marker",
        ['"""  # fmt: skip\n', '"""\n        # fmt: skip\n'],
    )
    def test_fmt_skip_in_shell_body_preserves_body(self, marker):
        snakecode = (
            "rule a:\n"
            f"{TAB}shell:\n"
            f'{TAB * 2}"""\n'
            f"{TAB * 2}if true\n"
            f"{TAB * 2}then echo hi\n"
            f"{TAB * 2}fi\n"
            f"{TAB * 2}{marker}"
        )
        assert (
            setup_formatter(snakecode, format_shell=True).get_formatted() == snakecode
        )

    @pytest.mark.parametrize("format_shell", [False, True])
    def test_concatenated_shell_literals_with_comments_and_skip(self, format_shell):
        """Inline and standalone skip markers stay on their marked lines."""
        origin = (
            "rule a:\n"
            f'{TAB}shell: "echo  one"  # 1\n'
            f'{TAB * 2}"echo  two"  # 2\n'
            f'{TAB * 2}"echo  three"  # 3\n'
        )
        basic = (
            "rule a:\n"
            f"{TAB}shell:\n"
            f'{TAB * 2}"echo  one"  # 1\n'
            f'{TAB * 2}"echo  two"  # 2\n'
            f'{TAB * 2}"echo  three"  # 3\n'
        )
        header_skip = origin.replace("# 1", "# fmt: skip", 1)
        assert (
            header_skip
            == setup_formatter(header_skip, format_shell=format_shell).get_formatted()
        )
        for replacement in ("# 2", "# 3"):
            snakecode = origin.replace(replacement, "# fmt: skip", 1)
            expected = basic.replace(replacement, "# fmt: skip", 1)
            formatted = setup_formatter(
                snakecode, format_shell=format_shell
            ).get_formatted()
            assert (
                formatted
                == expected
                == setup_formatter(expected, format_shell=format_shell).get_formatted()
            )
        standalone = f"\n{TAB * 2}# fmt: skip"
        for replacement in ("  # 1", "  # 2", "  # 3"):
            snakecode = origin.replace(replacement, standalone, 1)
            expected = basic.replace(replacement, standalone, 1)
            formatted = setup_formatter(
                snakecode, format_shell=format_shell
            ).get_formatted()
            assert (
                formatted
                == expected
                == setup_formatter(expected, format_shell=format_shell).get_formatted()
            )

    def test_fmt_off_opts_out_of_shell_formatting(self):
        """A # fmt: off / # fmt: on region prevents shell formatting."""
        code = (
            "# fmt: off\n"
            "rule align:\n"
            f"{TAB}shell:\n"
            f'{TAB * 2}"""\n'
            f"{TAB * 2}if [ -s /tmp/out ]\n"
            f"{TAB * 2}then\n"
            f"{TAB * 2}echo done\n"
            f"{TAB * 2}fi\n"
            f'{TAB * 2}"""\n'
            "# fmt: on\n"
        )
        assert setup_formatter(code, format_shell=True).get_formatted() == code

    def test_fmt_off_in_shell_parameter_body_opts_out_of_shell_formatting(self):
        code = (
            "rule align:\n"
            f"{TAB}shell:\n"
            f"{TAB * 2}# fmt: off\n"
            f'{TAB * 2}"""\n'
            f"{TAB * 2}if [ -s /tmp/out ]\n"
            f"{TAB * 2}then\n"
            f"{TAB * 2}echo done\n"
            f"{TAB * 2}fi\n"
            f'{TAB * 2}"""\n'
            f"{TAB * 2}# fmt: on\n"
        )
        assert setup_formatter(code, format_shell=True).get_formatted() == code

    def test_snakemake_placeholders_preserved_end_to_end(self):
        """{var}, {var.attr}, and {{escaped}} placeholders survive the full
        parse -> mask -> shfmt -> unmask -> render pipeline."""
        unformatted = (
            "rule align:\n"
            f"{TAB}input:\n"
            f'{TAB * 2}"reads.fq",\n'
            f"{TAB}output:\n"
            f'{TAB * 2}"aligned.bam",\n'
            f"{TAB}shell:\n"
            f'{TAB * 2}"""\n'
            f"{TAB * 2}awk '{{{{print $1}}}}' {{input}} > {{output}}\n"
            f"{TAB * 2}if [ -s {{output}} ]\n"
            f"{TAB * 2}then\n"
            f"{TAB * 2}echo done\n"
            f"{TAB * 2}fi\n"
            f'{TAB * 2}"""\n'
        )
        expected = (
            "rule align:\n"
            f"{TAB}input:\n"
            f'{TAB * 2}"reads.fq",\n'
            f"{TAB}output:\n"
            f'{TAB * 2}"aligned.bam",\n'
            f"{TAB}shell:\n"
            f'{TAB * 2}"""\n'
            f"{TAB * 2}awk '{{{{print $1}}}}' {{input}} >{{output}}\n"
            f"{TAB * 2}if [ -s {{output}} ]; then\n"
            f"{TAB * 3}echo done\n"
            f"{TAB * 2}fi\n"
            f'{TAB * 2}"""\n'
        )
        assert (
            setup_formatter(unformatted, format_shell=True).get_formatted() == expected
        )

    def test_heredoc_terminator_at_column_zero(self):
        """<<EOF terminator must stay at column 0 after snakefmt re-indents content."""
        unformatted = (
            "rule a:\n"
            f"{TAB}shell:\n"
            f'{TAB * 2}"""\n'
            f"{TAB * 2}if true\n"
            f"{TAB * 2}then\n"
            f"{TAB * 2}cat <<EOF >/dev/null\n"
            f"line1\n"
            f"EOF\n"
            f"{TAB * 2}fi\n"
            f'{TAB * 2}"""\n'
        )
        expected = (
            "rule a:\n"
            f"{TAB}shell:\n"
            f'{TAB * 2}"""\n'
            f"{TAB * 2}if true; then\n"
            f"{TAB * 3}cat <<EOF >/dev/null\n"
            f"line1\n"
            f"EOF\n"
            f"{TAB * 2}fi\n"
            f'{TAB * 2}"""\n'
        )
        assert (
            setup_formatter(unformatted, format_shell=True).get_formatted() == expected
        )

    def test_comments_around_literal_are_preserved(self):
        """Comment lines before and after the shell literal are kept while the
        literal itself is still formatted."""
        unformatted = (
            "rule a:\n"
            f"{TAB}shell:\n"
            f"{TAB * 2}# prepare output\n"
            f'{TAB * 2}"""\n'
            f"{TAB * 2}if [ -s /tmp/out ]\n"
            f"{TAB * 2}then\n"
            f"{TAB * 2}echo done\n"
            f"{TAB * 2}fi\n"
            f'{TAB * 2}""",\n'
            f"{TAB * 2}# all done\n"
        )
        expected = (
            "rule a:\n"
            f"{TAB}shell:\n"
            f"{TAB * 2}# prepare output\n"
            f'{TAB * 2}"""\n'
            f"{TAB * 2}if [ -s /tmp/out ]; then\n"
            f"{TAB * 3}echo done\n"
            f"{TAB * 2}fi\n"
            f'{TAB * 2}"""\n'
            f"{TAB * 2}# all done\n"
        )
        assert (
            setup_formatter(unformatted, format_shell=True).get_formatted() == expected
        )

    def test_heredoc_with_snakemake_variable(self):
        """Snakemake {output} in a heredoc command line survives the full pipeline.

        shfmt reformats the command line (strips the space before the redirect),
        but leaves the heredoc body and terminator untouched.
        """
        unformatted = (
            "rule a:\n"
            f"{TAB}shell:\n"
            f'{TAB * 2}"""\n'
            f"{TAB * 2}if true\n"
            f"{TAB * 2}then\n"
            f"{TAB * 2}cat <<EOF > {{output}}\n"  # space before {output}
            f"content\n"
            f"EOF\n"
            f"{TAB * 2}fi\n"
            f'{TAB * 2}"""\n'
        )
        expected = (
            "rule a:\n"
            f"{TAB}shell:\n"
            f'{TAB * 2}"""\n'
            f"{TAB * 2}if true; then\n"
            f"{TAB * 3}cat <<EOF >{{output}}\n"  # space removed by shfmt
            f"content\n"
            f"EOF\n"
            f"{TAB * 2}fi\n"
            f'{TAB * 2}"""\n'
        )
        assert (
            setup_formatter(unformatted, format_shell=True).get_formatted() == expected
        )

    @pytest.mark.parametrize(
        "snakefile",
        [
            pytest.param(
                "rule foo:\n"
                "    output:\n"
                '        "out.txt",\n'
                "    shell:\n"
                '        """\n'
                "        {{\n"
                "            echo bar\n"
                "        }} >{output}\n"
                '        """\n',
                id="rule",
            ),
            pytest.param(
                # A rule inside a Python `if:` block indents the shell content one
                # level deeper.
                'if config.get("x"):\n'
                "\n"
                "    rule foo:\n"
                "        output:\n"
                '            "out.txt",\n'
                "        shell:\n"
                '            """\n'
                "            {{\n"
                "                echo bar\n"
                "            }} >{output}\n"
                '            """\n',
                id="rule-in-python-if",
            ),
        ],
    )
    def test_multiline_brace_group_is_left_unchanged(self, snakefile):
        """Issue #337: lines inside a multi-line {{ ... }} brace group gained 8 spaces
        of indentation on every run. Plain strings, not f-strings, so the braces read
        as they appear in the Snakefile."""
        assert (
            setup_formatter(snakefile, format_shell=True).get_formatted() == snakefile
        )


class TestNewSyntaxFormatting:
    @pytest.mark.parametrize("keyword", ["rule", "checkpoint", "module"])
    def test_block_named_lambda(self, keyword):
        """Snakemake accepts Python keywords as names."""
        directive = "snakefile" if keyword == "module" else "message"
        snakecode = f'{keyword} lambda:\n{TAB}{directive}:\n{TAB * 2}"x"\n'
        assert setup_formatter(snakecode).get_formatted() == snakecode

    def test_match_case(self):
        snakecode = "match x:\n" f"{TAB}case 1:\n" f"{TAB * 2}pass\n"
        assert setup_formatter(snakecode).get_formatted() == snakecode

    def test_match_case_with_rule(self):
        snakecode = (
            "match x:\n"
            f"{TAB}case 1:\n"
            f"{TAB * 2}rule a:\n"
            f'{TAB * 3}input: "a"\n'
        )
        expected = (
            "match x:\n"
            f"{TAB}case 1:\n"
            "\n"
            f"{TAB * 2}rule a:\n"
            f"{TAB * 3}input:\n"
            f'{TAB * 4}"a",\n'
        )
        assert setup_formatter(snakecode).get_formatted() == expected

    def test_rule_inside_class(self):
        snakecode = "class A:\n" f"{TAB}rule a:\n" f'{TAB * 2}input: "a"\n'
        expected = (
            "class A:\n" "\n" f"{TAB}rule a:\n" f"{TAB * 2}input:\n" f'{TAB * 3}"a",\n'
        )
        assert setup_formatter(snakecode).get_formatted() == expected

    def test_rule_inside_try(self):
        snakecode = (
            "try:\n"
            f"{TAB}rule a:\n"
            f'{TAB * 2}input: "a"\n'
            "except Exception:\n"
            f"{TAB}rule b:\n"
            f'{TAB * 2}input: "b"\n'
        )
        expected = (
            "try:\n"
            "\n"
            f"{TAB}rule a:\n"
            f"{TAB * 2}input:\n"
            f'{TAB * 3}"a",\n'
            "\n"
            "except Exception:\n"
            "\n"
            f"{TAB}rule b:\n"
            f"{TAB * 2}input:\n"
            f'{TAB * 3}"b",\n'
        )
        assert setup_formatter(snakecode).get_formatted() == expected

    def test_docstring_only_rule(self):
        snakecode = f'rule a:\n{TAB}"doc"\n'
        assert setup_formatter(snakecode).get_formatted() == snakecode


class TestSoftwareDirective:
    """https://github.com/snakemake/snakefmt/issues/345"""

    @pytest.mark.parametrize(
        "head", ["rule a:", "checkpoint a:", "use rule a as b with:"]
    )
    @pytest.mark.parametrize(
        "value,expected",
        [
            ("conda( envfile='env.yaml' )", ['conda(envfile="env.yaml")']),
            (
                "conda('env.yaml',within=container('docker://debian'))",
                ['conda("env.yaml", within=container("docker://debian"))'],
            ),
            (
                "envmodules('bio/bwa') or conda(envfile='env.yaml')",
                ['envmodules("bio/bwa") or conda(envfile="env.yaml")'],
            ),
            (
                "conda(envfile='envs/a-long-environment-name.yaml', "
                "within=container('docker://quay.io/some/image'))",
                [
                    "conda(",
                    f'{TAB}envfile="envs/a-long-environment-name.yaml",',
                    f'{TAB}within=container("docker://quay.io/some/image"),',
                    ")",
                ],
            ),
        ],
        ids=["call", "within", "fallback", "long"],
    )
    def test_value_goes_on_its_own_line(self, head, value, expected):
        snakecode = f"{head}\n{TAB}software: {value}\n"
        formatted = setup_formatter(snakecode).get_formatted()
        lines = "".join(f"{TAB * 2}{line}\n" for line in expected)
        assert formatted == f"{head}\n{TAB}software:\n{lines}"
        assert setup_formatter(formatted).get_formatted() == formatted

    def test_sorted_after_envmodules(self):
        snakecode = (
            "rule a:\n"
            f"{TAB}threads: 4\n"
            f"{TAB}software:\n"
            f'{TAB * 2}conda("env.yaml")\n'
            f"{TAB}envmodules:\n"
            f'{TAB * 2}"bio/bwa",\n'
        )
        expected = (
            "rule a:\n"
            f"{TAB}envmodules:\n"
            f'{TAB * 2}"bio/bwa",\n'
            f"{TAB}software:\n"
            f'{TAB * 2}conda("env.yaml")\n'
            f"{TAB}threads: 4\n"
        )
        formatted = setup_formatter(snakecode, sort_params=True).get_formatted()
        assert formatted == expected
