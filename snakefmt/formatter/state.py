import re
from typing import NamedTuple

from black.comments import FMT_OFF, FMT_SKIP, contains_fmt_directive

_FMT_DIRECTIVE_RE = re.compile(
    r"^# fmt: (off|on)(?:\[(\w+(?:,\s*\w+)*)\])?(?=$|\s{2}|\s#)"
)


class FormatState(NamedTuple):
    fmt_on: bool | None = True
    """False: explicitly disabled here. None: disabled by an enclosing scope."""
    sort_directives: bool | None = None
    skip_next: bool = False  # one-time directive for the next snakemake block
    format_shell: bool = False
    # custom directive order overriding the default `subautomata` order;
    # empty means "use the default order". Directives missing from the custom
    # list keep their default (subautomata) position, which puts actions last.
    rule_order: tuple[str, ...] = ()
    module_order: tuple[str, ...] = ()

    @property
    def not_format(self):
        return not self.fmt_on or self.skip_next

    def update(self, comment: str):
        """check single line comment line for pattern:
        ```
        # fmt: off
        # fmt: off[option1, option2, ...]
        # fmt: on
        # fmt: on[option1, option2, ...]
        ```

        Currently, options can be:
        - sort: whether to sort snakemake directives (e.g. input, output, params, etc.)
        - next: whether to apply the directive to the next snakemake block only.
            Blank lines before that block do not cancel it.
            Cannot be disabled by `# fmt: on[next]`
        - only the first directive will be applied

        If found `# fmt: on` and no `# fmt: off` before:
            if `fmt: off[sort]` is False:
                    sort_directives == True  -> enabled
                    sort_directives == False -> disabled in this indent before
                    sort_directives == None  -> haven't enabled originally
                turn it on
        """
        if match := _FMT_DIRECTIVE_RE.match(comment.rstrip()):
            directive, options = match.groups()
            # Parse options: "sort,next" -> ["sort", "next"] -> "sort"
            option = [opt.strip() for opt in (options or "").split(",")][0]
            if self.fmt_on is None:
                return self
            if self.fmt_on is False:
                if directive == "on" and not option:
                    return self._replace(fmt_on=True)
            elif directive == "on":
                if option == "sort":
                    return self._replace(sort_directives=True)
                if not option and self.sort_directives is False:
                    # A plain `# fmt: on` re-enables sorting disabled earlier;
                    # other options such as `on[next]` must not.
                    return self._replace(sort_directives=True)
            elif directive == "off":
                if option == "sort":
                    return self._replace(sort_directives=False)
                if option == "next":
                    return self._replace(skip_next=True)
                return self._replace(fmt_on=False)
        return self

    def consume_skip_next(self) -> "FormatState":
        """Returns new state with skip_next consumed (set to False)"""
        if self.skip_next:
            return self._replace(skip_next=False)
        return self

    @staticmethod
    def found_skip(comment: str):
        """Whether Black recognises `comment` as a `# fmt: skip` directive."""
        return contains_fmt_directive(comment.strip(), FMT_SKIP)

    @staticmethod
    def found_off(comment: str):
        """Whether Black recognises `comment` as a `# fmt: off` directive."""
        return contains_fmt_directive(comment.strip(), FMT_OFF)

    def reset(self) -> "FormatState":
        """Reset per-scope state before entering a nested block."""
        if not self.fmt_on:
            return self._replace(fmt_on=None)
        if self.sort_directives is False:
            return self._replace(sort_directives=None)
        return self
