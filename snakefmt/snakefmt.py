import logging
import re
import sys
from pathlib import Path
from typing import Iterator, List, Optional, Pattern, Set, Tuple, Union

import click
from black.files import get_gitignore
from pathspec import PathSpec

from snakefmt import DEFAULT_LINE_LENGTH, __version__
from snakefmt.cache import Cache, build_cache_key
from snakefmt.config import inject_snakefmt_config
from snakefmt.diff import Diff, ExitCode
from snakefmt.directive_order import (
    MODULE_ORDER,
    RULE_ORDER,
    DirectiveOrderType,
    format_effective_orders,
)
from snakefmt.formatter import Formatter
from snakefmt.logging import LogConfig

sys.tracebacklimit = 0  # Disable exceptions tracebacks

PathLike = Union[Path, str]
DEFAULT_EXCLUDES = (
    r"(\.snakemake/|\.eggs/|\.git/|\.hg/|\.mypy_cache/|\.nox/|\.tox/|\.venv/|\.svn/|"
    r"_build/|buck-out/|/build/|/dist/|\.template/)"
)
DEFAULT_INCLUDES = r"(\.smk$|^Snakefile)"


class InvalidRegularExpression(Exception):
    pass


def construct_regex(regex: str) -> Pattern[str]:
    return (
        re.compile(regex, re.VERBOSE | re.MULTILINE)
        if "\n" in regex
        else re.compile(regex)
    )


def get_snakefiles_in_dir(
    path: Path, include: Pattern[str], exclude: Pattern[str], gitignore: PathSpec
) -> Iterator[Path]:
    """Generate all files under `path` whose paths are not excluded by the
    `exclude` regex, but are included by the `include` regex.
    Adapted from
    https://github.com/psf/black/blob/ce14fa8b497bae2b50ec48b3bd7022573a59cdb1/black.py#L3519-L3573
    """
    logger = LogConfig.get_logger()
    for child in path.iterdir():
        # First ignore files matching .gitignore
        if gitignore.match_file(child.as_posix()):
            logger.debug(f"Ignoring: {child} matches .gitignore file content")
            continue

        # Then ignore with `exclude` option.
        normalized_path = str(child.resolve().as_posix())
        exclude_match = exclude.search(normalized_path)
        if exclude_match and exclude_match.group(0):
            logger.debug(f"Excluded: {child} matched the --exclude regular expression")
            continue

        if child.is_dir():
            yield from get_snakefiles_in_dir(child, include, exclude, gitignore)

        elif child.is_file():
            include_match = include.search(child.name)
            if include_match:
                logger.debug(
                    f"Included: {child} matched the --include regular expression"
                )
                yield child
            else:
                logger.debug(
                    f"Ignoring: {child} did not match the --include regular expression"
                )


@click.command()
@click.option(
    "-l",
    "--line-length",
    default=None,
    type=int,
    help=f"Lines longer than INT will be wrapped. [default: {DEFAULT_LINE_LENGTH}]",
    metavar="INT",
)
@click.option(
    "--sort/--no-sort",
    "-s/-S",
    "sort_directives",
    default=True,
    help="Sort directives in rules and modules.",
    show_default=True,
)
@click.option(
    "-o",
    RULE_ORDER.flag,
    RULE_ORDER.config_key,
    type=DirectiveOrderType(RULE_ORDER),
    default=None,
    metavar="NAMES",
    help=(
        "Comma-separated order of all the directives of rules, checkpoints and "
        "`use rule` blocks. Action directives (run, shell, script, ...) are not "
        "listed as they always come last. In the config file this is an array of "
        "strings. Use --print-directive-order to see the default order."
    ),
)
@click.option(
    "-m",
    MODULE_ORDER.flag,
    MODULE_ORDER.config_key,
    type=DirectiveOrderType(MODULE_ORDER),
    default=None,
    metavar="NAMES",
    help=(
        "Comma-separated order of all the directives of modules. In the config file "
        "this is an array of strings."
    ),
)
@click.option(
    "-p",
    "--print-directive-order",
    "print_directive_order",
    is_flag=True,
    help=(
        "Print the directive orders in effect, as lines for the config file and as "
        "command line options, then exit."
    ),
)
@click.option(
    "--format-shell/--no-format-shell",
    "-f/-F",
    "format_shell",
    default=True,
    help="Format shell directives using shfmt.",
    show_default=True,
)
@click.option(
    "--check",
    is_flag=True,
    help=(
        f"Don't write the files back, just return the status. Return code "
        f"{ExitCode.NO_CHANGE.value} means nothing would change. Return code "
        f"{ExitCode.WOULD_CHANGE.value} means some files would be reformatted. "
        f"Return code {ExitCode.ERROR.value} means there was an error."
    ),
)
@click.option(
    "-d",
    "--diff",
    is_flag=True,
    help="Don't write the files back, just output a diff for each file to stdout.",
)
@click.option(
    "--compact-diff",
    is_flag=True,
    help=(
        "Same as --diff but only shows lines that would change plus a few lines of "
        "context."
    ),
)
@click.option(
    "--include",
    type=str,
    metavar="PATTERN",
    default=DEFAULT_INCLUDES,
    help=(
        "A regular expression that matches files and directories that should be "
        "included on recursive searches.  An empty value means all files are "
        "included regardless of the name.  Use forward slashes for directories on "
        "all platforms (Windows, too).  Exclusions are calculated first, "
        "inclusions later."
    ),
    show_default=True,
)
@click.option(
    "--exclude",
    type=str,
    metavar="PATTERN",
    default=DEFAULT_EXCLUDES,
    help=(
        "A regular expression that matches files and directories that should be "
        "excluded on recursive searches.  An empty value means no paths are "
        "excluded. Use forward slashes for directories on all platforms (Windows, "
        "too). Exclusions are calculated first, inclusions later."
    ),
    show_default=True,
)
@click.argument(
    "src",
    nargs=-1,
    type=click.Path(
        exists=True, file_okay=True, dir_okay=True, readable=True, allow_dash=True
    ),
    is_eager=True,
)
@click.option(
    "-c",
    "--config",
    type=click.Path(
        exists=False, file_okay=True, dir_okay=False, readable=True, allow_dash=False
    ),
    metavar="PATH",
    is_eager=True,
    callback=inject_snakefmt_config,
    help=(
        "Read configuration from PATH. By default, will try to read from "
        "`./pyproject.toml`"
    ),
)
@click.option(
    "--no-cache",
    is_flag=True,
    default=False,
    help="Disable caching of unmodified files; format all target files.",
)
@click.help_option("--help", "-h")
@click.version_option(__version__, "--version", "-V")
@click.option("-v", "--verbose", help="Turns on debug-level logger.", is_flag=True)
@click.pass_context
def main(
    ctx: click.Context,
    line_length: int,
    sort_directives: bool,
    directive_order: Optional[Tuple[str, ...]],
    module_directive_order: Optional[Tuple[str, ...]],
    print_directive_order: bool,
    format_shell: bool,
    check: bool,
    diff: bool,
    compact_diff: bool,
    include: str,
    exclude: str,
    src: List[PathLike],
    config: Optional[PathLike],
    no_cache: bool,
    verbose: bool,
):
    """The uncompromising Snakemake code formatter.

    SRC specifies directories and files to format. Directories will be searched for
    file names that conform to the include/exclude patterns provided.

    Files are modified in-place by default; use diff, check, or
     `snakefmt - < Snakefile` to avoid this.
    """
    log_level = logging.DEBUG if verbose else logging.INFO
    LogConfig.init(log_level)
    logger = LogConfig.get_logger()

    if print_directive_order:
        if not sort_directives:
            logger.warning(
                "Sorting is disabled (--no-sort), so the printed directive order "
                "is not applied."
            )
        click.echo(format_effective_orders(directive_order, module_directive_order))
        ctx.exit(0)

    if (directive_order or module_directive_order) and not sort_directives:
        logger.warning(
            "A directive order was given but sorting is disabled (--no-sort), "
            "so the directive order is ignored."
        )
        directive_order = module_directive_order = None

    if not src:
        click.echo(
            "No path provided. Nothing to do 😴. Call with -h for help.", err=True
        )
        ctx.exit(0)

    if "-" in src and len(src) > 1:
        raise click.BadArgumentUsage("Cannot mix stdin (-) with other files")

    if diff and compact_diff:
        logger.warning(
            "Both --diff and --compact-diff given. Returning compact diff..."
        )

    try:
        include_regex = construct_regex(include)
    except re.error:
        raise InvalidRegularExpression(
            f"Invalid regular expression for --include given: {include!r}"
        )

    try:
        exclude_regex = construct_regex(exclude)
    except re.error:
        raise InvalidRegularExpression(
            f"Invalid regular expression for --exclude given: {exclude!r}"
        )

    files_to_format: Set[Path] = set()
    gitignore = get_gitignore(Path())
    for path in src:
        path = Path(path)
        if path.name == "-" or path.is_file():
            # if a file was explicitly given, we don't care about its extension
            files_to_format.add(path)
        elif path.is_dir():
            files_to_format.update(
                get_snakefiles_in_dir(path, include_regex, exclude_regex, gitignore)
            )
        else:
            logger.warning(f"ignoring invalid path: {path}")

    cache: Optional[Cache] = None
    if not no_cache:
        cache_key = build_cache_key(
            line_length=line_length,
            sort_directives=sort_directives,
            directive_order=directive_order or (),
            module_directive_order=module_directive_order or (),
            format_shell=format_shell,
            config_path=Path(config) if config is not None else None,
        )
        cache = Cache(cache_key=cache_key)

    differ = Diff(compact=compact_diff)
    files_changed, files_unchanged = 0, 0
    files_with_errors = 0
    for path in files_to_format:
        path_is_stdin = path.name == "-"
        if path_is_stdin:
            logger.debug("Formatting from stdin")
            original_content = sys.stdin.read()
        else:
            logger.debug("")
            original_content = path.read_text()
            if cache is not None and cache.is_unchanged(path, original_content):
                logger.debug(f"Skipping unmodified cached file: {path}")
                if check:
                    files_unchanged += 1
                continue
            LogConfig.switch(str(path))

        try:
            formatter = Formatter.setup(
                original_content,
                line_length=line_length,
                sort_directives=sort_directives,
                directive_order=directive_order or (),
                module_directive_order=module_directive_order or (),
                black_config_file=config,
                format_shell=format_shell,
            )
            formatted_content = formatter.get_formatted()
        except Exception as error:
            if check:
                logger.error(f"{error.__class__.__name__}: {error}")
                files_with_errors += 1
                LogConfig.switch()
                continue
            else:
                raise error

        is_changed = differ.is_changed(original_content, formatted_content)
        if check:
            if is_changed:
                logger.debug("Formatted content is different from original")
                files_changed += 1
            else:
                files_unchanged += 1
                if cache is not None and not path_is_stdin:
                    cache.update(path, original_content)

        LogConfig.switch()
        if diff or compact_diff:
            filename = "stdin" if path_is_stdin else str(path)
            if is_changed:
                difference = differ.compare(original_content, formatted_content)
                click.echo(f"{'=' * 5}> Diff for {filename} <{'=' * 5}\n")
                click.echo(difference)
            elif cache is not None and not path_is_stdin:
                cache.update(path, original_content)
        elif not any([check, diff, compact_diff]):
            if path_is_stdin:
                sys.stdout.write(formatted_content)
            else:
                if is_changed:
                    logger.info(f"Writing formatted content to {path}")
                    with path.open("w") as out_handle:
                        out_handle.write(formatted_content)
                if cache is not None:
                    cache.update(
                        path, formatted_content if is_changed else original_content
                    )

    if cache is not None:
        cache.write()

    if check:
        exit_value = ExitCode.NO_CHANGE.value
        if files_unchanged == len(files_to_format):
            logger.info(
                f"All {len(files_to_format)} file(s) would be left unchanged 🎉"
            )
            ctx.exit(exit_value)
        elif files_with_errors > 0:
            exit_value = ExitCode.ERROR.value
        elif files_changed > 0:
            exit_value = ExitCode.WOULD_CHANGE.value

        if files_with_errors > 0:
            logger.info(f"{files_with_errors} file(s) raised parsing errors 🤕")
        if files_changed > 0:
            logger.info(f"{files_changed} file(s) would be changed 😬")
        if files_unchanged > 0:
            logger.info(f"{files_unchanged} file(s) would be left unchanged 🎉")
        ctx.exit(exit_value)

    logger.info("All done 🎉")


if __name__ == "__main__":
    main()
