import hashlib
import json
import os
import tempfile
from pathlib import Path
from typing import Dict, Optional, Tuple

from snakefmt import __version__
from snakefmt.logging import LogConfig

try:
    from platformdirs import user_cache_dir
except ImportError:  # pragma: no cover
    user_cache_dir = None  # type: ignore[assignment]


def get_cache_dir() -> Path:
    """Return the platform-compliant cache directory for snakefmt."""
    if user_cache_dir is not None:
        return Path(user_cache_dir("snakefmt"))
    return Path.home() / ".cache" / "snakefmt"


def build_cache_key(
    *,
    line_length: Optional[int],
    sort_directives: bool,
    directive_order: Tuple[str, ...],
    module_directive_order: Tuple[str, ...],
    format_shell: bool,
    config_path: Optional[Path] = None,
) -> str:
    """Build a short deterministic hash of version and effective formatting options."""
    config_digest = ""
    if config_path is not None:
        try:
            config_digest = hashlib.sha256(config_path.read_bytes()).hexdigest()
        except OSError:
            config_digest = str(config_path)

    payload = json.dumps(
        {
            "version": __version__,
            "line_length": line_length,
            "sort_directives": sort_directives,
            "directive_order": list(directive_order),
            "module_directive_order": list(module_directive_order),
            "format_shell": format_shell,
            "config": config_digest,
        },
        sort_keys=True,
    )
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()[:16]


class Cache:
    """Persistent file-content hash cache for skipping unmodified Snakefiles."""

    def __init__(
        self,
        cache_file: Optional[Path] = None,
        *,
        cache_key: Optional[str] = None,
    ) -> None:
        if cache_file is not None:
            self.cache_file = cache_file
        else:
            filename = f"cache.{cache_key}.json" if cache_key else "cache.json"
            self.cache_file = get_cache_dir() / filename
        self._entries: Dict[str, str] = self._read()
        self._dirty = False

    @staticmethod
    def hash_content(content: str) -> str:
        """Compute the SHA-256 hex digest of file content."""
        return hashlib.sha256(content.encode("utf-8")).hexdigest()

    @staticmethod
    def _normalize_path(path: Path) -> str:
        return str(path.resolve())

    def _read(self) -> Dict[str, str]:
        if not self.cache_file.exists():
            return {}
        try:
            raw = json.loads(self.cache_file.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return {}
        if not isinstance(raw, dict):
            return {}
        return {
            str(k): str(v)
            for k, v in raw.items()
            if isinstance(k, str) and isinstance(v, str)
        }

    def is_unchanged(self, path: Path, content: str) -> bool:
        """Return True when ``path`` is cached with the same content hash."""
        key = self._normalize_path(path)
        return self._entries.get(key) == self.hash_content(content)

    def update(self, path: Path, content: str) -> None:
        """Record ``path`` as formatted with the hash of ``content``."""
        key = self._normalize_path(path)
        digest = self.hash_content(content)
        if self._entries.get(key) != digest:
            self._entries[key] = digest
            self._dirty = True

    def write(self) -> None:
        """Persist updated cache entries to disk atomically."""
        if not self._dirty:
            return
        logger = LogConfig.get_logger()
        tmp_path: Optional[Path] = None
        try:
            self.cache_file.parent.mkdir(parents=True, exist_ok=True)
            with tempfile.NamedTemporaryFile(
                mode="w",
                encoding="utf-8",
                dir=str(self.cache_file.parent),
                prefix="snakefmt-cache-",
                suffix=".tmp",
                delete=False,
            ) as tmp_file:
                json.dump(self._entries, tmp_file, indent=2, sort_keys=True)
                tmp_path = Path(tmp_file.name)
            os.replace(tmp_path, self.cache_file)
            self._dirty = False
        except OSError as exc:
            logger.debug(f"Could not write cache file {self.cache_file}: {exc}")
            if tmp_path is not None and tmp_path.exists():
                try:
                    tmp_path.unlink()
                except OSError:
                    pass
