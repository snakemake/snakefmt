import json
from unittest import mock

from snakefmt.cache import Cache, build_cache_key
from snakefmt.diff import ExitCode
from snakefmt.formatter import Formatter
from snakefmt.snakefmt import main


class TestCacheUnit:
    def test_roundtrip_and_invalidation(self, tmp_path):
        cache_file = tmp_path / "cache.json"
        target = tmp_path / "Snakefile"
        content = 'include: "a"\n'
        target.write_text(content)

        cache = Cache(cache_file=cache_file)
        assert not cache.is_unchanged(target, content)

        cache.update(target, content)
        cache.write()
        assert cache_file.exists()

        reloaded = Cache(cache_file=cache_file)
        assert reloaded.is_unchanged(target, content)
        assert not reloaded.is_unchanged(target, 'include: "b"\n')

    def test_corrupt_cache_file_is_ignored(self, tmp_path):
        cache_file = tmp_path / "cache.json"
        cache_file.write_text("{not valid json", encoding="utf-8")
        target = tmp_path / "Snakefile"
        target.write_text('include: "a"\n')

        cache = Cache(cache_file=cache_file)
        assert not cache.is_unchanged(target, 'include: "a"\n')

    def test_cache_key_changes_with_options(self):
        key_default = build_cache_key(
            line_length=None,
            sort_directives=True,
            directive_order=(),
            module_directive_order=(),
            format_shell=True,
        )
        key_longer = build_cache_key(
            line_length=100,
            sort_directives=True,
            directive_order=(),
            module_directive_order=(),
            format_shell=True,
        )
        assert key_default != key_longer


class TestCLICache:
    def test_second_run_skips_unmodified_files(self, cli_runner, tmp_path, monkeypatch):
        cache_dir = tmp_path / "cache"
        monkeypatch.setattr("snakefmt.cache.get_cache_dir", lambda: cache_dir)

        work_dir = tmp_path / "workflow"
        work_dir.mkdir()
        snakefile = work_dir / "Snakefile"
        snakefile.write_text('include:  "a"\n')

        with mock.patch.object(Formatter, "setup", wraps=Formatter.setup) as spy_setup:
            res1 = cli_runner.invoke(main, [str(work_dir)])
            assert res1.exit_code == 0
            assert spy_setup.call_count == 1
            assert snakefile.read_text() == 'include: "a"\n'

            cache_files = list(cache_dir.glob("cache.*.json"))
            assert len(cache_files) == 1
            cached = json.loads(cache_files[0].read_text(encoding="utf-8"))
            assert str(snakefile.resolve()) in cached

            # Second run should skip Formatter.setup completely
            res2 = cli_runner.invoke(main, [str(work_dir)])
            assert res2.exit_code == 0
            assert spy_setup.call_count == 1

            # Modifying the file invalidates the cached hash
            snakefile.write_text('include:  "b"\n')
            res3 = cli_runner.invoke(main, [str(work_dir)])
            assert res3.exit_code == 0
            assert spy_setup.call_count == 2
            assert snakefile.read_text() == 'include: "b"\n'

    def test_no_cache_flag_always_formats(self, cli_runner, tmp_path, monkeypatch):
        cache_dir = tmp_path / "cache"
        monkeypatch.setattr("snakefmt.cache.get_cache_dir", lambda: cache_dir)

        snakefile = tmp_path / "Snakefile"
        snakefile.write_text('include: "a"\n')

        with mock.patch.object(Formatter, "setup", wraps=Formatter.setup) as spy_setup:
            assert cli_runner.invoke(main, [str(snakefile)]).exit_code == 0
            assert spy_setup.call_count == 1

            res = cli_runner.invoke(main, ["--no-cache", str(snakefile)])
            assert res.exit_code == 0
            assert spy_setup.call_count == 2

    def test_cache_with_check_and_diff(self, cli_runner, tmp_path, monkeypatch):
        cache_dir = tmp_path / "cache"
        monkeypatch.setattr("snakefmt.cache.get_cache_dir", lambda: cache_dir)

        snakefile = tmp_path / "Snakefile"
        snakefile.write_text('include:  "a"\n')

        # Unformatted file under --check must NOT be cached as clean
        res_check_dirty = cli_runner.invoke(main, ["--check", str(snakefile)])
        assert ExitCode(res_check_dirty.exit_code) is ExitCode.WOULD_CHANGE

        res_check_dirty_again = cli_runner.invoke(main, ["--check", str(snakefile)])
        assert ExitCode(res_check_dirty_again.exit_code) is ExitCode.WOULD_CHANGE

        # Format the file; subsequent --check and --diff should skip formatting
        assert cli_runner.invoke(main, [str(snakefile)]).exit_code == 0

        with mock.patch.object(Formatter, "setup", wraps=Formatter.setup) as spy_setup:
            res_check_clean = cli_runner.invoke(main, ["--check", str(snakefile)])
            assert ExitCode(res_check_clean.exit_code) is ExitCode.NO_CHANGE
            assert spy_setup.call_count == 0

            res_diff_clean = cli_runner.invoke(main, ["--diff", str(snakefile)])
            assert res_diff_clean.exit_code == 0
            assert res_diff_clean.stdout == ""
            assert spy_setup.call_count == 0
