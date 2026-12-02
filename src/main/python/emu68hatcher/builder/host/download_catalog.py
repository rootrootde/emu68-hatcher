"""download catalog - builds DownloadItems from package defs, GitHub releases, and tools.yaml"""

import json
import urllib.request
from functools import cache

import yaml

from emu68hatcher import __version__
from emu68hatcher.builder.host.downloads import DownloadItem
from emu68hatcher.data.emu68_releases import download_table as emu68_download_table
from emu68hatcher.data.package_loader import get_package_by_name
from emu68hatcher.data.package_schema import SourceType
from emu68hatcher.data.package_urls import (
    aminet_url,
    github_api_url,
    github_release_asset_url,
    github_repo_valid,
)
from emu68hatcher.utils.logging import get_logger


def get_fs_handler_download(tool: str, extract_file: str) -> DownloadItem | None:
    """FS handler archive from tools.yaml, None if unresolvable"""
    from emu68hatcher.builder.host.tools import resolve_tool_download

    info = resolve_tool_download(tool)
    if not info or not info.get("url"):
        return None

    return DownloadItem(
        name=tool,
        url=info["url"],
        filename=info.get("filename") or f"{tool}.lha",
        expected_hash=info.get("hash") or None,
        extract=True,
        extract_file=extract_file,
    )


def _resolve_github_download(
    api_url: str, expected_filename: str, logger
) -> tuple[str | None, str]:
    """resolve GitHub release asset URL by exact filename; returns (url, failure reason)"""
    try:
        request = urllib.request.Request(
            api_url, headers={"User-Agent": f"Emu68 Hatcher/{__version__}"}
        )
        with urllib.request.urlopen(request, timeout=30.0) as response:
            release = json.loads(response.read().decode("utf-8"))
    except Exception as e:
        return None, f"GitHub release lookup failed ({api_url}): {e}"

    for asset in release.get("assets", []):
        if asset.get("name", "").lower() == expected_filename.lower():
            download_url = asset.get("browser_download_url")
            if download_url:
                logger.debug(f"Resolved GitHub asset: {asset['name']} -> {download_url}")
                return download_url, ""

    return None, f"GitHub release {api_url} has no asset named {expected_filename!r}"


_QueueResult = tuple[DownloadItem | None, str]


def _aminet_item(pkg, pkg_name, filename, expected_hash, logger) -> _QueueResult:
    aminet_path = pkg.download.path
    if not aminet_path:
        return None, "Aminet package has no download path in its YAML"
    url = aminet_url(aminet_path)
    logger.info(f"Queued Aminet download: {pkg_name} from {url}")
    item = DownloadItem(
        name=pkg_name,
        url=url,
        filename=filename,
        expected_hash=expected_hash or None,
        extract=True,
    )
    return item, ""


def _github_item(pkg, pkg_name, filename, expected_hash, logger) -> _QueueResult:
    repo = pkg.download.repo
    if not repo:
        return None, "GitHub package has no repo in its YAML"
    if not github_repo_valid(repo):
        return None, f"GitHub repo {repo!r} in its YAML is not in owner/name form"
    tag = pkg.download.tag
    if tag:
        download_url = github_release_asset_url(repo, tag, filename)
    else:
        download_url, reason = _resolve_github_download(github_api_url(repo), filename, logger)
        if not download_url:
            return None, reason
    logger.info(f"Queued GitHub download: {pkg_name} from {download_url}")
    item = DownloadItem(
        name=pkg_name,
        url=download_url,
        filename=filename,
        expected_hash=expected_hash or None,
        extract=True,
    )
    return item, ""


def _web_item(pkg, pkg_name, filename, expected_hash, logger) -> _QueueResult:
    url = pkg.download.url
    if not url:
        return None, "web package has no url in its YAML"
    logger.info(f"Queued web download: {pkg_name} from {url}")
    item = DownloadItem(
        name=pkg_name,
        url=url,
        filename=filename,
        expected_hash=expected_hash or None,
        extract=True,
    )
    return item, ""


_SOURCE_HANDLERS = {
    SourceType.AMINET: _aminet_item,
    SourceType.GITHUB: _github_item,
    SourceType.WEB: _web_item,
}


def download_filename(pkg) -> str:
    """local file name of a package download"""
    from pathlib import Path

    if pkg.download.filename:
        return pkg.download.filename
    if pkg.download.path:
        return Path(pkg.download.path).name
    if pkg.download.url:
        return pkg.download.url.split("/")[-1]
    return f"{pkg.name}.lha"


def package_download_item(pkg, logger, filename: str | None = None) -> _QueueResult:
    """DownloadItem for one remote package, or None and the reason"""
    handler = _SOURCE_HANDLERS.get(pkg.download.source)
    if handler is None:
        return None, f"unsupported download source {pkg.download.source!r}"
    return handler(pkg, pkg.name, filename or download_filename(pkg), pkg.download.hash, logger)


def get_package_downloads(
    package_names: list[str],
) -> tuple[list[DownloadItem], dict[str, str], dict[str, str]]:
    """DownloadItems, name -> reason for ones not queued, name -> package whose identical download it reuses"""
    import logging

    logger = logging.getLogger("emu68hatcher")

    items = []
    unqueued: dict[str, str] = {}
    queued: dict[tuple[str, str], str] = {}  # (filename, md5) -> package that owns the download
    shared: dict[str, str] = {}

    for pkg_name in package_names:
        pkg = get_package_by_name(pkg_name)

        if not pkg:
            logger.debug(f"Package not found: {pkg_name}")
            continue

        if not pkg.download:
            logger.debug(f"Package has no download info: {pkg_name}")
            continue

        if pkg.download.source == SourceType.LOCAL:
            logger.debug(f"Skipping local source for {pkg_name}")
            continue

        filename = download_filename(pkg)
        key = (filename.lower(), (pkg.download.hash or "").lower())
        if key in queued:
            shared[pkg_name] = queued[key]
            logger.debug(f"{pkg_name} reuses the {filename} download of {queued[key]}")
            continue
        queued[key] = pkg_name

        item, reason = package_download_item(pkg, logger, filename)
        if item:
            items.append(item)
        else:
            unqueued[pkg_name] = reason
            logger.warning(f"Cannot queue {pkg_name}: {reason}")

    logger.info(f"Total packages queued for download: {len(items)}")
    return items, unqueued, shared


@cache
def emu68_releases() -> dict[str, dict]:
    """per-version asset map: each asset is {role, filename, url, size, sha256}, pins may be None"""
    return emu68_download_table()


def get_emu68_boot_files(version: str) -> list[DownloadItem]:
    """DownloadItems for every Emu68 PiStorm boot variant of the given release"""
    from emu68hatcher.builder.errors import BuildError

    logger = get_logger()

    try:
        releases = emu68_releases()
    except (OSError, ValueError, yaml.YAMLError) as error:
        raise BuildError(f"emu68_releases.yaml is invalid: {error}") from error
    if version not in releases:
        raise BuildError(f"Unknown Emu68 version '{version}'. Known: {', '.join(releases)}")

    rel = releases[version]
    assets = [(entry, True) for entry in rel.get("zips", [])]
    assets += [(entry, False) for entry in rel.get("extras", [])]
    if not assets:
        raise BuildError(
            f"emu68_releases.yaml lists no assets for Emu68 {rel['tag']}. Add the release's "
            "boot zips with their GitHub url, size and sha256."
        )

    items = []
    missing = []
    for asset, extract in assets:
        asset_filename = asset["filename"]
        if not asset["url"]:
            missing.append(asset_filename)
            continue
        # version-prefix to avoid cache collisions between releases
        cached_name = f"emu68-{version}-{asset_filename}"
        items.append(
            DownloadItem(
                name=asset["role"],
                url=asset["url"],
                filename=cached_name,
                expected_sha256=asset["sha256"],
                expected_size=asset["size"],
                extract=extract,
            )
        )
        logger.debug(f"Found Emu68 {version} asset: {asset_filename}")

    if missing:
        raise BuildError(
            f"emu68_releases.yaml has no download url for Emu68 {rel['tag']} asset(s): "
            + ", ".join(missing)
            + ". Add the GitHub release url for each. Both PiStorm variants must be present,"
            " otherwise config.txt GPIO branches select a kernel that isn't on disk"
        )

    return items
