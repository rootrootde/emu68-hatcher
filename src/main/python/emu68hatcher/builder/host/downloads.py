"""download manager - pulls all required files (startup files, Aminet + GitHub packages) before build"""

import re
import shutil
import time
import urllib.error
import urllib.request
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

from emu68hatcher import __version__
from emu68hatcher.builder.host.archive import ARCHIVE_EXTENSIONS, extract_archive
from emu68hatcher.utils.hashing import calculate_hash, calculate_sha256
from emu68hatcher.utils.logging import get_logger
from emu68hatcher.utils.paths import get_cache_dir, get_downloads_dir

# exact copies of pinned package archives, asked first; upstream replaces and drops files
ARCHIVE_MIRROR_REPO = "rootrootde/emu68-hatcher-archives"
ARCHIVE_MIRROR_TAG = "archives"


def archive_asset_name(md5: str, filename: str) -> str:
    """asset name of a pinned archive in the mirror release"""
    return f"{md5.lower()}-{filename}"


def archive_mirror_url(md5: str, filename: str) -> str:
    return (
        f"https://github.com/{ARCHIVE_MIRROR_REPO}/releases/download/"
        f"{ARCHIVE_MIRROR_TAG}/{archive_asset_name(md5, filename)}"
    )


@dataclass
class DownloadItem:
    """item to download"""

    name: str
    url: str
    filename: str
    expected_hash: str | None = None  # md5
    expected_sha256: str | None = None
    expected_size: int | None = None
    extract: bool = True
    extract_file: str | None = None  # specific file to extract

    @property
    def pinned(self) -> bool:
        """True when a hash or size is pinned, so the cache needs no origin sidecar"""
        return bool(self.expected_hash or self.expected_sha256 or self.expected_size)


@dataclass
class DownloadResult:
    """result of a download"""

    name: str
    success: bool
    path: Path | None = None
    extracted_path: Path | None = None
    error: str | None = None
    # file that failed its md5 pin, kept so the user can still choose to install it
    unverified_path: Path | None = None


DownloadProgressCallback = Callable[[str, int, int], None]  # (name, current, total)


class DownloadManager:
    """manages downloads (caching, retry, mirrors)"""

    # https first, fallback to http
    AMINET_MIRRORS = [
        "https://aminet.net",
        "http://de.aminet.net",
        "http://us.aminet.net",
    ]

    def __init__(
        self,
        work_dir: Path | None = None,
        max_retries: int = 3,
        timeout: float = 60.0,
        cancel_callback: Callable[[], bool] | None = None,
    ):
        self.cache_dir = get_cache_dir() / "downloads"
        self.work_dir = work_dir or get_downloads_dir()
        self.max_retries = max_retries
        self.timeout = timeout
        self.logger = get_logger()
        # returns True if cancelled
        self._cancel_cb = cancel_callback
        # latest failure reason -> DownloadResult.error
        self._last_error: str | None = None
        # set after a failure other than a missing copy; the rest of the run skips the mirror
        self._mirror_down = False

        self.cache_dir.mkdir(parents=True, exist_ok=True)
        self.work_dir.mkdir(parents=True, exist_ok=True)

    def _cancelled(self) -> bool:
        return bool(self._cancel_cb and self._cancel_cb())

    def _sleep_cancellable(self, seconds: float) -> bool:
        """sleep for given seconds and break early on cancel"""
        step = 0.25
        slept = 0.0
        while slept < seconds:
            if self._cancelled():
                return False
            time.sleep(step)
            slept += step
        return True

    def _get_cached_path(self, filename: str, pkg_name: str | None = None) -> Path:
        """get path in cache for a file; namespaced by package name to avoid filename collisions"""
        if pkg_name:
            return self.cache_dir / pkg_name / filename
        return self.cache_dir / filename

    @staticmethod
    def _origin_path(cached: Path) -> Path:
        return cached.with_suffix(cached.suffix + ".url")

    def _discard_cache_entry(self, cached: Path) -> None:
        cached.unlink(missing_ok=True)
        self._origin_path(cached).unlink(missing_ok=True)

    @staticmethod
    def _verify(path: Path, item: DownloadItem) -> str | None:
        """check size, sha256 and md5 pins of a file; returns the first mismatch or None"""
        try:
            size = path.stat().st_size
        except OSError:
            size = -1
        if item.expected_size and size != item.expected_size:
            return f"Size mismatch: got {size} bytes, expected {item.expected_size}"
        for expected, calculate in (
            (item.expected_sha256, calculate_sha256),
            (item.expected_hash, calculate_hash),
        ):
            if not expected:
                continue
            try:
                got = calculate(path)
            except Exception:
                got = "(unreadable)"
            if got.lower() != expected.lower():
                return f"Hash mismatch: got {got} ({size} bytes), expected {expected}"
        return None

    def _is_cached(self, item: DownloadItem) -> bool:
        """check a cached file's pins or source URL"""
        cached = self._get_cached_path(item.filename, item.name)
        if not cached.exists():
            return False
        if item.pinned:
            return self._verify(cached, item) is None
        origin = self._origin_path(cached)
        try:
            matches = bool(item.url) and origin.read_text(encoding="utf-8").strip() == item.url
        except OSError:
            matches = False
        if not matches:
            self._discard_cache_entry(cached)
        return matches

    def _write_cache_origin(self, cached: Path, source_url: str) -> None:
        origin = self._origin_path(cached)
        tmp = origin.with_suffix(origin.suffix + ".tmp")
        tmp.write_text(source_url + "\n", encoding="utf-8", newline="\n")
        tmp.replace(origin)

    def _download_file(
        self,
        url: str,
        dest: Path,
        file_progress: Callable[[str, int, int], None] | None = None,
        name: str = "",
        archived: bool = False,
    ) -> bool:
        """download with retries, writes to .tmp file and only renames on success"""
        tmp = dest.with_suffix(dest.suffix + ".tmp")
        # the archive mirror gets one try and no warning for a pin it does not hold
        tries = 1 if archived else self.max_retries
        for attempt in range(tries):
            try:
                request = urllib.request.Request(
                    url, headers={"User-Agent": f"Emu68 Hatcher/{__version__}"}
                )
                with urllib.request.urlopen(request, timeout=self.timeout) as response:
                    dest.parent.mkdir(parents=True, exist_ok=True)
                    total = int(response.headers.get("Content-Length", 0))
                    downloaded = 0
                    chunk_size = 8192
                    with open(tmp, "wb") as f:
                        while True:
                            if self._cancelled():
                                self._last_error = "download cancelled"
                                tmp.unlink(missing_ok=True)
                                return False
                            chunk = response.read(chunk_size)
                            if not chunk:
                                break
                            f.write(chunk)
                            downloaded += len(chunk)
                            if file_progress:
                                file_progress(name, downloaded, total)
                    if total and downloaded != total:
                        raise OSError(
                            f"incomplete response: received {downloaded} of {total} bytes"
                        )
                    tmp.replace(dest)
                    return True
            except urllib.error.HTTPError as e:
                self._last_error = f"HTTP {e.code} {e.reason}"
                tmp.unlink(missing_ok=True)
                if archived and e.code == 404:
                    return False
                self.logger.warning(f"Download failed for {url}: {self._last_error}")
                if e.code == 404:
                    return False
                # 5xx / 429 / etc. - keep retrying
            except Exception as e:
                self._last_error = str(e) or type(e).__name__
                self.logger.warning(
                    f"Download attempt {attempt + 1} failed for {url}: {self._last_error}"
                )
                tmp.unlink(missing_ok=True)
            if attempt < tries - 1:
                if not self._sleep_cancellable(2**attempt):
                    return False  # cancelled
        return False

    def _try_mirrors(
        self,
        path: str,
        dest: Path,
        mirrors: list[str],
        item: DownloadItem,
        file_progress: Callable[[str, int, int], None] | None = None,
    ) -> bool:
        """try mirrors in order and keep the most useful failure reason"""
        name = item.name
        has_hash = bool(item.expected_hash or item.expected_sha256)
        hash_error = None
        last_error = None
        for mirror in mirrors:
            if self._cancelled():
                return False
            # without an expected hash, http:// mirrors can serve tampered bytes undetectably; refuse them
            if not has_hash and mirror.startswith("http://"):
                self.logger.warning(
                    f"skipping {mirror} for {name}: no hash configured, refusing http mirror"
                )
                continue
            url = f"{mirror.rstrip('/')}/{path.lstrip('/')}"
            self.logger.info(f"Trying mirror: {url}")
            if not self._download_file(url, dest, file_progress=file_progress, name=name):
                last_error = self._last_error
                continue
            mismatch = self._verify(dest, item)
            if mismatch:
                hash_error = mismatch
                self.logger.warning(f"{mismatch} from {mirror} for {name}; trying next mirror")
                continue
            return True
        self._last_error = hash_error or last_error
        # a mismatched copy stays at dest for download() to verify and set aside
        return bool(hash_error) and dest.exists()

    def download(
        self,
        item: DownloadItem,
        file_progress: Callable[[str, int, int], None] | None = None,
    ) -> DownloadResult:
        """download a single item"""
        result = DownloadResult(name=item.name, success=False)

        # check cache first; namespace by package name so two pkgs with the same filename never collide
        cached = self._get_cached_path(item.filename, item.name)
        if self._is_cached(item):
            self.logger.info(f"Using cached: {item.name}")
        else:
            # download
            self.logger.info(f"Downloading: {item.name}")

            # parse hostname properly to block lookalikes like notaminet.net.example.com
            from urllib.parse import urlparse

            parsed = urlparse(item.url)
            host = parsed.hostname or ""
            # the archive mirror first: it holds the pinned bytes, upstream may have replaced them
            if self._download_archived(item, cached, file_progress):
                success = True
            elif host == "aminet.net" or host.endswith(".aminet.net"):
                success = self._try_mirrors(
                    parsed.path,
                    cached,
                    self.AMINET_MIRRORS,
                    item,
                    file_progress=file_progress,
                )
            else:
                success = self._download_file(
                    item.url,
                    cached,
                    file_progress=file_progress,
                    name=item.name,
                )

            # got-hash + size tell 'mirror returned an html error page' from 'upstream changed'
            failure = None if success else self._last_error or "download failed"
            mismatch = self._verify(cached, item) if success else None

            if failure:
                self._origin_path(cached).unlink(missing_ok=True)
                result.error = f"{failure} ({item.url})"
                return result

            if mismatch:
                result.error = mismatch
                result.unverified_path = self._set_aside(cached, item)
                self._discard_cache_entry(cached)
                return result

            if item.pinned:
                self._origin_path(cached).unlink(missing_ok=True)
            else:
                try:
                    self._write_cache_origin(cached, item.url)
                except OSError as e:
                    self._discard_cache_entry(cached)
                    result.error = f"Could not record cache origin: {e}"
                    return result

        result.success = True
        result.path = cached
        self.extract(item, result)
        return result

    def _download_archived(
        self,
        item: DownloadItem,
        cached: Path,
        file_progress: Callable[[str, int, int], None] | None,
    ) -> bool:
        """fetch the pinned copy from the archive mirror; False when it has none"""
        if not item.expected_hash or self._mirror_down or self._cancelled():
            return False
        previous_error = self._last_error
        url = archive_mirror_url(item.expected_hash, item.filename)
        # the mirror keeps only such names; a package pinned on the mirror has it as its own url
        if url == item.url or not re.fullmatch(r"[A-Za-z0-9._-]+", item.filename):
            return False
        self.logger.debug(f"Trying archived copy for {item.name}: {url}")
        if self._download_file(
            url, cached, file_progress=file_progress, name=item.name, archived=True
        ):
            if self._verify(cached, item) is None:
                self.logger.info(f"Using archived copy of {item.name}")
                return True
            self._discard_cache_entry(cached)
        elif not self._cancelled() and not (self._last_error or "").startswith("HTTP 404"):
            self._mirror_down = True
            self.logger.warning(
                "Archive mirror not reachable, using the packages' own download sites"
            )
        self._last_error = previous_error
        return False

    def _set_aside(self, cached: Path, item: DownloadItem) -> Path | None:
        """move a file that failed its pin out of the cache, into the build's work dir"""
        dest = self.work_dir / "unverified" / item.name / item.filename
        try:
            dest.parent.mkdir(parents=True, exist_ok=True)
            shutil.move(cached, dest)
        except OSError:
            return None
        return dest

    def extract(self, item: DownloadItem, result: DownloadResult) -> None:
        """extract result.path into the work dir; clears result.success on failure"""
        source = result.path
        if not (item.extract and source and source.suffix.lower() in ARCHIVE_EXTENSIONS):
            return
        extract_dir = self.work_dir / "extracted" / item.name
        if extract_dir.exists():
            shutil.rmtree(extract_dir)

        extract_result = extract_archive(source, extract_dir)
        if not extract_result.success:
            result.error = f"Extraction failed: {extract_result.error}"
            result.success = False
            return
        result.extracted_path = extract_dir

        # locate requested file by case-insensitive path suffix, with symlink-escape check
        if item.extract_file:
            target = item.extract_file.lower()
            extract_root = extract_dir.resolve()
            for f in extract_dir.rglob("*"):
                rel = f.relative_to(extract_dir).as_posix().lower()
                if not (f.is_file() and (rel == target or rel.endswith("/" + target))):
                    continue
                if not f.resolve().is_relative_to(extract_root):
                    continue
                result.extracted_path = f
                break

    def download_all(
        self,
        items: list[DownloadItem],
        progress_callback: DownloadProgressCallback | None = None,
        file_progress: Callable[[str, int, int], None] | None = None,
        stop_on: frozenset[str] = frozenset(),
    ) -> dict[str, DownloadResult]:
        """download all items (cancel between items); stops after a failed item named in stop_on"""
        results: dict[str, DownloadResult] = {}
        total = len(items)
        for i, item in enumerate(items):
            if self._cancelled():
                break
            if progress_callback:
                progress_callback(item.name, i, total)
            results[item.name] = self.download(item, file_progress=file_progress)
            if not results[item.name].success and item.name.lower() in stop_on:
                break

        if progress_callback:
            progress_callback("Done", total, total)

        return results
