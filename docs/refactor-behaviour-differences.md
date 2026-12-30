Refactor behaviour differences
===

## Differences on tests of main Snakemake repository

Comparison of `refactor-parser` against `master` on 437 `Snakefile` / `*.smk` files from the snakemake repository at tag `v9.8.0` (`7f2606e45`), with `sort_directives=True` and `format_shell=True`:

- both succeed: 423
- identical output: 372
- different output: 51
- only master succeeds: 0
- only refactor succeeds: 6
- both fail: 8

The remaining differences come from the new block/tokenizer architecture.

### Blank-only differences (39)

- Leading blank lines are stripped: 32 files.
- Blank lines inside `run:` bodies are preserved: 6 files.
- No blank line between consecutive `use rule` lines: 1 file.

### Comment-only differences (2)

- Comment spacing is normalised, e.g. `#foo` to `# foo`.

### Correctness (1)
- `tests/test_immediate_submit/Snakefile`: both `params:` blocks are kept and a warning is emitted about the duplicate; `master` silently drops one, which breaks `{params.watch}`.

### Other differences (9)

- `tests/test_access_patterns/Snakefile`: long list parameter with a trailing comment is wrapped the way Black wraps it.
- `tests/test_delete_output/Snakefile`, `tests/test_issue1092/Snakefile`: comments before `run:` stay attached to `run:`.
- `tests/test01/Snakefile`, `tests/test_singularity_conda/Snakefile`: inline comment stays on the actual commented part of an implicit string concatenation.
- `examples/c/src/Snakefile`: a leading rule docstring is emitted before the directives.
- `tests/test_github_issue806/Snakefile`: a lambda fits on one line where master split it.
- `tests/test_local_and_retrieve/keep_local.smk` and `retrieve.smk`: an 89-column `storage.http("…")` line is now wrapped.

## Breaking API changes

This refactor removes or moves several importable symbols:

- `snakefmt.parser.parser.Snakefile` and the old `Formatter(snakefile, ...)` entry point. Use `Formatter.setup(source).get_formatted()` instead.
- `snakefmt.shell_formatter`. Use `snakefmt.formatter.shell`.
- `snakefmt.formatter.TAB`. Use `snakefmt.formatter.indent.TAB`.
- `InvalidParameterSyntax` and `UnsupportedSyntax` now subclass `SyntaxError`. Code catching the old plain exceptions should catch `SyntaxError` instead.

The Vim plugin has been updated to the new formatter API. Other editor integrations that imported `snakefmt.parser.parser` or used the old `Formatter(snakefile, ...)` constructor need the same migration.

## Intentional simplification

Python formatting is delegated to Black; snakefmt only handles Snakemake-specific rules. Black side effects produced by the old formatter are not preserved.

- No blank line is inserted between a rule docstring and a following comment.
- Blank lines after `if ...:` follow the source, matching Black, instead of master's fixed add/remove rules.
- A `def` or `rule` block may be followed by a new blank line before `# fmt: off[next]`; the directive only affects the next block, and one before a Python `if` no longer skips it.
- A deeper `# fmt: on[sort]` now takes effect.
- Leading blank lines are stripped. Covered by `TestStorage::test_storage` and `test_single_quoted_multiline_string_proper_tabbing`.
- Parameter lists containing `# fmt: off` or a standalone `# fmt: skip` line go directly to Black after indent normalization: snakefmt cannot confidently sort keyword parameters before positional for them. Standalone `# fmt: skip` follows Black: it stays on its own line, and the parameter line above it is left as written.

## Newly accepted syntax

The block parser now accepts and formats:

- `match` / `case` blocks;
- Snakemake directives inside `class` / `try` bodies;
- docstring-only rules.

Covered by `TestNewSyntaxFormatting`.

## String content

- Tabs inside a triple-quoted `shell:` string are preserved verbatim.
  `master` expanded them to spaces, which changes the string contents and can break `<<-` heredocs. Covered by
  `test_tpq_alignment_and_keep_relative_indenting`.
- F-string fields keep their original spacing, so `f"{x = }"` stays unchanged. On Python 3.12+, `master` turns it into `f"{x=}"`, changing the string's value (#349).

## Error precedence

The whole Snakefile is parsed before formatting starts. A parse error later in the file can therefore be reported before a Black error earlier in it. This changes which error users see. `test_invalid_python_error_line_number` now uses `input: x` instead of `pass` so that it still exercises Black line-number mapping rather than the new parser error.

## `use rule` comma formatting

- `use rule a, b from m` is newly accepted by the refactor. `master` rejects this multi-rule form. Its rule names are also rendered as `a, b`.
Refactor behaviour differences
===

Comparison of `refactor-parser` against `master` on 549 `Snakefile` / `*.smk` files from the snakemake repository (1c67a66cb), with `sort_directives=True` and `format_shell=True`:

- both succeed: 529
- identical output: 476
- different output: 53
- only master succeeds: 0
- only refactor succeeds: 7
- both fail: 13

The remaining differences come from the new block/tokenizer architecture.

## Blank-only differences (44)

- Leading blank lines are stripped: 34 files.
- Blank lines inside `run:` bodies are preserved: 7 files.
- No blank line between consecutive `use rule` lines: 3 files.

## Comment-only differences (2)

- Comment spacing is normalised, e.g. `#foo` to `# foo`.

## Other differences (7)

- `tests/test_access_patterns/Snakefile`: long list parameter with a trailing
  comment is wrapped the way Black wraps it.
- `candidate_calling.smk`: multiline conditional parameter is parenthesised and
  gets a trailing comma; trailing comment whitespace is removed.
- `tests/test_delete_output/Snakefile`, `tests/test_issue1092/Snakefile`:
  comments before `run:` stay attached to `run:`.
- `tests/test01/Snakefile`: inline comment stays on the actual commented part of
  an implicit string concatenation.
- `examples/c/src/Snakefile`: a leading rule docstring is emitted before the
  directives.
- `tests/test_github_issue806/Snakefile`: a lambda fits on one line where master
  split it.

## Breaking API changes

This refactor removes or moves several importable symbols:

- `snakefmt.parser.parser.Snakefile` and the old
  `Formatter(snakefile, ...)` entry point. Use
  `Formatter.setup(source).get_formatted()` instead.
- `snakefmt.shell_formatter`. Use `snakefmt.formatter.shell`.
- `snakefmt.formatter.TAB`. Use `snakefmt.formatter.indent.TAB`.
- `InvalidParameterSyntax` and `UnsupportedSyntax` now subclass `SyntaxError`.
  Code catching the old plain exceptions should catch `SyntaxError` instead.

The Vim plugin has been updated to the new formatter API. Other editor
integrations that imported `snakefmt.parser.parser` or used the old
`Formatter(snakefile, ...)` constructor need the same migration.

## Intentional simplification

Python formatting is delegated to Black; snakefmt only handles Snakemake-specific
rules. Black side effects produced by the old formatter are not preserved.

- No blank line is inserted between a rule docstring and a following comment.
- Blank lines after `if ...:` follow the source, matching Black, instead of
  master's fixed add/remove rules.
- A `def` or `rule` block may be followed by a new blank line before
  `# fmt: off[next]`; the directive only affects the next block, and one before
  a Python `if` no longer skips it.
- A deeper `# fmt: on[sort]` now takes effect.
- Leading blank lines are stripped. Covered by `TestStorage::test_storage` and
  `test_single_quoted_multiline_string_proper_tabbing`.

## Newly accepted syntax

The block parser now accepts and formats:

- `match` / `case` blocks;
- Snakemake directives inside `class` / `try` bodies;
- docstring-only rules.

Covered by `TestNewSyntaxFormatting`.

## String content

- Tabs inside a triple-quoted `shell:` string are preserved verbatim.
  `master` expanded them to spaces, which changes the string contents and can
  break `<<-` heredocs. Covered by
  `test_tpq_alignment_and_keep_relative_indenting`.

## Error precedence

The whole Snakefile is parsed before formatting starts. A parse error later in
the file can therefore be reported before a Black error earlier in it. This
changes which error users see. `test_invalid_python_error_line_number` now uses
`input: x` instead of `pass` so that it still exercises Black line-number
mapping rather than the new parser error.

## `use rule` comma formatting

- `use rule a, b from m` is newly accepted by the refactor. `master` rejects this multi-rule form. Its rule names are also rendered as `a, b`.
