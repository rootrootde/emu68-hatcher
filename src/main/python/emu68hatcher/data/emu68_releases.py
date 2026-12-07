"""Emu68 release and boot settings tables from reference/emu68_releases.yaml and emu68_profiles.yaml"""

import re
from functools import cache
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

from emu68hatcher.data.data_manager import load_yaml_data

_KERNEL_KEYS = ("modern", "classic", "pistorm16")
_ASSET_KINDS = {"zip": "zips", "raw": "extras"}
_DIALECT = re.compile(r"^[a-z0-9][a-z0-9.-]*$")
_REPOSITORY = r"^[\w][\w.-]*/[\w][\w.-]*$"
_SETTING_ID = r"^[a-z][a-z0-9_]*$"
_INT32_MAX = 2147483647


class Emu68Setting(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: str = Field(pattern=_SETTING_ID)
    group: str = Field(pattern=_SETTING_ID)
    type: Literal["bool", "enum", "int"]
    values: list[Annotated[str, Field(pattern=r"^[a-z0-9]+$")]] | None = Field(
        default=None, min_length=2
    )
    min: int | None = None
    max: int | None = None
    label: str = Field(min_length=1, max_length=40)
    help: str | None = Field(default=None, min_length=1)

    @model_validator(mode="after")
    def _typed(self):
        if (self.type == "enum") != (self.values is not None):
            raise ValueError(f"{self.id}: values belong to enum settings only")
        if self.values is not None and len(set(self.values)) != len(self.values):
            raise ValueError(f"{self.id}: duplicate enum value")
        if (self.type == "int") != (self.min is not None and self.max is not None):
            raise ValueError(f"{self.id}: int settings need min and max, others neither")
        if self.min is not None and self.max is not None and self.min > self.max:
            raise ValueError(f"{self.id}: min is above max")
        return self


class Emu68MapEntry(BaseModel):
    model_config = ConfigDict(extra="forbid")

    s: str = Field(pattern=_SETTING_ID)
    place: Literal["cmdline", "config", "overlay"] = Field(alias="in")
    key: str | None = Field(default=None, pattern=r"^[A-Za-z0-9_.]+$")
    overlay: str | None = Field(default=None, pattern=r"^[a-z0-9_-]+$")
    sections: list[Annotated[str, Field(pattern=r"^[a-z0-9]+$")]] | None = Field(
        default=None, min_length=1
    )
    values: dict[str, str | None] | None = None
    scale: int | None = Field(default=None, ge=2)

    @model_validator(mode="after")
    def _placed(self):
        if (self.place == "overlay") != (self.overlay is not None):
            raise ValueError(f"{self.s}: overlay names the dtoverlay of an overlay entry only")
        if self.place == "cmdline" and self.sections is not None:
            raise ValueError(f"{self.s}: cmdline.txt has no sections")
        return self


class Emu68Profile(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: str = Field(pattern=_DIALECT.pattern)
    map: list[Emu68MapEntry] = Field(min_length=1)
    ensure: dict[str, bool | int | str] = Field(default_factory=dict)


def _fits(setting: Emu68Setting, value) -> bool:
    if setting.type == "bool":
        return isinstance(value, bool)
    if setting.type == "enum":
        return value in setting.values
    return type(value) is int and setting.min <= value <= setting.max


def _check_profiles(settings: list[Emu68Setting], profiles: list[Emu68Profile]) -> None:
    known = {setting.id: setting for setting in settings}
    if len(known) != len(settings):
        raise ValueError("duplicate setting id")
    if len({profile.id for profile in profiles}) != len(profiles):
        raise ValueError("duplicate profile id")
    for profile in profiles:
        named = [entry.s for entry in profile.map]
        if len(named) != len(set(named)):
            raise ValueError(f"{profile.id}: a setting is mapped twice")
        for entry in profile.map:
            setting = known.get(entry.s)
            if setting is None:
                raise ValueError(f"{profile.id}: unknown setting {entry.s}")
            if entry.values is not None and (
                setting.type != "enum" or set(entry.values) != set(setting.values)
            ):
                raise ValueError(f"{profile.id}: {entry.s} values must list every enum value")
            if entry.scale is not None and setting.type != "int":
                raise ValueError(f"{profile.id}: {entry.s} scale is for int settings only")
            # a keyless entry is a bare enum token or, for a bool, the overlay line itself
            if entry.key is None and not (
                entry.values is not None or (setting.type == "bool" and entry.place == "overlay")
            ):
                raise ValueError(f"{profile.id}: {entry.s} needs a key")
        for name, value in profile.ensure.items():
            if name not in named or not _fits(known[name], value):
                raise ValueError(f"{profile.id}: ensure {name} is not a mapped setting value")


class _ProfileTable(BaseModel):
    model_config = ConfigDict(extra="forbid")

    settings: list[Emu68Setting] = Field(min_length=1)
    profiles: list[Emu68Profile] = Field(min_length=1)

    @model_validator(mode="after")
    def _consistent(self):
        _check_profiles(self.settings, self.profiles)
        return self


@cache
def load_emu68_profiles() -> _ProfileTable:
    """validated emu68_profiles.yaml; raises ValueError on a malformed table"""
    return _ProfileTable.model_validate(load_yaml_data("emu68_profiles"))


class _TableAsset(BaseModel):
    role: str = Field(min_length=1)
    kind: Literal["zip", "raw"]
    filename: str
    url: str | None = None
    size: int | None = None
    sha256: str | None = None


class _TableRelease(BaseModel):
    id: str | None = Field(default=None, pattern=_DIALECT.pattern)
    repository: str | None = Field(default=None, pattern=_REPOSITORY)
    version: str
    tag: str
    channel: Literal["stable", "alpha", "beta"]
    compat: str | None = Field(default=None, min_length=1)
    dialect: str = Field(pattern=_DIALECT.pattern)
    assets: list[_TableAsset]
    kernels: dict[str, str]
    # driver packages Emu68 Manager installs with this build, locked in emu68_components.json
    components: list[Annotated[str, Field(pattern=_SETTING_ID)]] = Field(default_factory=list)

    @model_validator(mode="after")
    def _consistent(self):
        if self.tag != f"v{self.version}":
            raise ValueError(f"tag does not match {self.version}")
        if set(self.kernels) != set(_KERNEL_KEYS):
            raise ValueError(f"{self.version} needs kernels {_KERNEL_KEYS}")
        if len(set(self.components)) != len(self.components):
            raise ValueError(f"{self.version}: duplicate component")
        self.id = self.id or self.version
        self.compat = self.compat or self.version
        return self


class _Emu68Table(BaseModel):
    """emu68_releases.yaml as written; url, size and sha256 may still be unpinned"""

    schema_version: Literal[1]
    repository: str
    releases: list[_TableRelease] = Field(min_length=1)

    @model_validator(mode="after")
    def _unique_versions(self):
        # download_table and kernel_table key by version, so a fork needs its own version too
        versions = [release.version for release in self.releases]
        if len(versions) != len(set(versions)):
            raise ValueError("duplicate release version")
        for release in self.releases:
            release.repository = release.repository or self.repository
        if len({release.id for release in self.releases}) != len(self.releases):
            raise ValueError("duplicate release id")
        return self


@cache
def load_emu68_releases() -> _Emu68Table:
    """validated emu68_releases.yaml; raises ValueError on a malformed table"""
    table = _Emu68Table.model_validate(load_yaml_data("emu68_releases"))
    profiles = {profile.id for profile in load_emu68_profiles().profiles}
    for release in table.releases:
        if release.dialect not in profiles:
            raise ValueError(f"{release.version}: dialect {release.dialect} is not a profile")
    return table


def download_table() -> dict[str, dict]:
    """version -> {"tag", "zips": [asset], "extras"?: [...]}; url/size/sha256 may be None"""
    table = {}
    for release in load_emu68_releases().releases:
        entry: dict = {"tag": release.tag}
        for asset in release.assets:
            entry.setdefault(_ASSET_KINDS[asset.kind], []).append(
                {
                    "role": asset.role,
                    "filename": asset.filename,
                    "url": asset.url,
                    "size": asset.size,
                    "sha256": asset.sha256,
                }
            )
        table[release.version] = entry
    return table


def kernel_table() -> dict[str, dict[str, str]]:
    """version -> {"modern", "classic", "pistorm16"} kernel file names"""
    return {
        release.version: {key: release.kernels[key] for key in _KERNEL_KEYS}
        for release in load_emu68_releases().releases
    }


class Emu68Asset(BaseModel):
    model_config = ConfigDict(extra="forbid")

    role: str = Field(pattern=r"^[a-z][a-z0-9_]*$")
    kind: Literal["zip", "raw"]
    filename: str = Field(pattern=r"^[A-Za-z0-9][A-Za-z0-9._-]*$")
    url: str | None = Field(default=None, pattern=r"^https://github\.com/[^\s]+$")
    size: int | None = Field(default=None, gt=0, le=_INT32_MAX)
    sha256: str | None = Field(default=None, pattern=r"^[0-9a-f]{64}$")

    @model_validator(mode="after")
    def _zip_is_pinned(self):
        # the Manager verifies every zip it installs; a raw file may stay unpinned
        if self.kind == "zip" and not (self.url and self.size and self.sha256):
            raise ValueError(f"zip asset {self.filename} needs url, size and sha256")
        return self


class Emu68Release(BaseModel):
    model_config = ConfigDict(extra="forbid")

    version: str = Field(min_length=1)
    tag: str = Field(min_length=2)
    channel: Literal["stable", "alpha", "beta"]
    prerelease: bool
    dialect: str = Field(pattern=_DIALECT.pattern)
    assets: list[Emu68Asset] = Field(min_length=1)
    kernels: dict[str, str]

    @model_validator(mode="after")
    def _consistent(self):
        if self.tag != f"v{self.version}":
            raise ValueError(f"tag does not match {self.version}")
        if self.prerelease != (self.channel != "stable"):
            raise ValueError(f"{self.version}: prerelease flag contradicts the channel")
        if set(self.kernels) != set(_KERNEL_KEYS):
            raise ValueError(f"{self.version} needs kernels {_KERNEL_KEYS}")
        return self


class Emu68ReleaseIndex(BaseModel):
    """the emu68-releases-v1 payload; no longer published, the Manager tests still read it"""

    model_config = ConfigDict(extra="forbid")

    format: Literal["emu68-releases-v1"]
    schema_version: Literal[1]
    revision: int = Field(ge=1, le=_INT32_MAX)
    source_commit: str = Field(pattern=r"^[0-9a-f]{40}$")
    repository: str = Field(pattern=r"^[\w][\w.-]*/[\w][\w.-]*$")
    releases: list[Emu68Release] = Field(min_length=1)

    @model_validator(mode="after")
    def _unique_versions(self):
        versions = [release.version for release in self.releases]
        if len(versions) != len(set(versions)):
            raise ValueError("duplicate release version")
        return self


class Emu68Build(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: str = Field(pattern=_DIALECT.pattern)
    repository: str = Field(pattern=_REPOSITORY)
    version: str = Field(min_length=1)
    tag: str = Field(min_length=2)
    channel: Literal["stable", "alpha", "beta"]
    prerelease: bool
    compat: str = Field(min_length=1)
    profile: str = Field(pattern=_DIALECT.pattern)
    assets: list[Emu68Asset] = Field(min_length=1)
    kernels: dict[str, str]

    @model_validator(mode="after")
    def _consistent(self):
        if self.tag != f"v{self.version}":
            raise ValueError(f"tag does not match {self.version}")
        if self.prerelease != (self.channel != "stable"):
            raise ValueError(f"{self.id}: prerelease flag contradicts the channel")
        if set(self.kernels) != set(_KERNEL_KEYS):
            raise ValueError(f"{self.id} needs kernels {_KERNEL_KEYS}")
        return self


class Emu68BuildIndex(BaseModel):
    """the emu68-builds-v1 payload: settings, profiles and the builds Emu68 Manager installs"""

    model_config = ConfigDict(extra="forbid")

    format: Literal["emu68-builds-v1"]
    schema_version: Literal[1]
    revision: int = Field(ge=1, le=_INT32_MAX)
    source_commit: str = Field(pattern=r"^[0-9a-f]{40}$")
    settings: list[Emu68Setting] = Field(min_length=1)
    profiles: list[Emu68Profile] = Field(min_length=1)
    builds: list[Emu68Build] = Field(min_length=1)

    @model_validator(mode="after")
    def _consistent(self):
        _check_profiles(self.settings, self.profiles)
        if len({build.id for build in self.builds}) != len(self.builds):
            raise ValueError("duplicate build id")
        profiles = {profile.id for profile in self.profiles}
        for build in self.builds:
            if build.profile not in profiles:
                raise ValueError(f"{build.id}: profile {build.profile} is not listed")
        return self


def _asset_payload(release: _TableRelease, asset: _TableAsset) -> dict:
    expected = (
        f"https://github.com/{release.repository}/releases/download/{release.tag}/{asset.filename}"
    )
    if asset.url is not None and asset.url != expected:
        raise ValueError(
            f"{release.version}: url for {asset.filename} is not the release asset url"
        )
    return asset.model_dump()


def release_index_payload(revision: int, commit: str) -> dict:
    """the emu68-releases-v1 payload for the table as it is, validated as the Manager reads it"""
    table = load_emu68_releases()
    payload = {
        "format": "emu68-releases-v1",
        "schema_version": 1,
        "revision": revision,
        "source_commit": commit,
        "repository": table.repository,
        "releases": [
            {
                "version": release.version,
                "tag": release.tag,
                "channel": release.channel,
                "prerelease": release.channel != "stable",
                "dialect": release.dialect,
                "assets": [_asset_payload(release, a) for a in release.assets],
                "kernels": dict(release.kernels),
            }
            for release in table.releases
        ],
    }
    return Emu68ReleaseIndex.model_validate(payload).model_dump(mode="json")


def builds_index_payload(revision: int, commit: str) -> dict:
    """the emu68-builds-v1 payload for both tables as they are, validated as the Manager reads it"""
    profiles = load_emu68_profiles()
    payload = {
        "format": "emu68-builds-v1",
        "schema_version": 1,
        "revision": revision,
        "source_commit": commit,
        "settings": profiles.settings,
        "profiles": profiles.profiles,
        "builds": [
            {
                "id": release.id,
                "repository": release.repository,
                "version": release.version,
                "tag": release.tag,
                "channel": release.channel,
                "prerelease": release.channel != "stable",
                "compat": release.compat,
                "profile": release.dialect,
                "assets": [_asset_payload(release, a) for a in release.assets],
                "kernels": dict(release.kernels),
            }
            for release in load_emu68_releases().releases
        ],
    }
    return Emu68BuildIndex.model_validate(payload).model_dump(mode="json", by_alias=True)
