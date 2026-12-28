"""Emu68 release and boot settings tables from reference/emu68_releases.yaml and emu68_profiles.yaml"""

import json
import re
from functools import cache
from typing import Annotated, Literal

from pydantic import AfterValidator, BaseModel, ConfigDict, Field, model_validator

from emu68hatcher.data.catalog import load_catalog_source
from emu68hatcher.data.data_manager import load_yaml_data

_KERNEL_KEYS = ("modern", "classic", "pistorm16")
_ASSET_KINDS = {"zip": "zips", "raw": "extras"}
_DIALECT = re.compile(r"^[a-z0-9][a-z0-9.-]*$")
_REPOSITORY = r"^[\w][\w.-]*/[\w][\w.-]*$"
_SETTING_ID = r"^[a-z][a-z0-9_]*$"
_INT32_MAX = 2147483647
_COMPONENT_KINDS = ("lha", "zip", "raw")
_COMPONENT_ROOTS = ("C/", "Libs/", "Devs/", "Utilities/")
_ASSETS_MAX = 8
_FILENAME = r"^[A-Za-z0-9][A-Za-z0-9._-]*$"


def _text(size: int):
    """a string the Manager copies into a buffer of size bytes: 1 to size - 1 UTF-8 bytes"""

    def check(value: str) -> str:
        if not 0 < len(value.encode("utf-8")) < size or "\0" in value:
            raise ValueError(f"must be 1 to {size - 1} bytes without NUL")
        return value

    return Annotated[str, AfterValidator(check)]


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


class Emu68Asset(BaseModel):
    model_config = ConfigDict(extra="forbid")

    role: str = Field(pattern=r"^[a-z][a-z0-9_]*$", max_length=31)
    kind: Literal["zip", "raw"]
    filename: str = Field(pattern=_FILENAME, max_length=63)
    url: str | None = Field(default=None, pattern=r"^https://github\.com/[^\s]+$")
    size: int | None = Field(default=None, gt=0, le=_INT32_MAX)
    sha256: str | None = Field(default=None, pattern=r"^[0-9a-f]{64}$")

    @model_validator(mode="after")
    def _zip_is_pinned(self):
        # the Manager verifies every zip it installs; a raw file may stay unpinned
        if self.kind == "zip" and not (self.url and self.size and self.sha256):
            raise ValueError(f"zip asset {self.filename} needs url, size and sha256")
        return self


class Emu68ComponentArchive(BaseModel):
    model_config = ConfigDict(extra="forbid")

    url: str
    filename: str = Field(min_length=1)
    kind: str
    size: int
    sha256: str
    md5: str


class Emu68ComponentFile(BaseModel):
    model_config = ConfigDict(extra="forbid")

    member: str = Field(min_length=1)
    to: str
    size: int
    sha256: str


class Emu68Component(BaseModel):
    """one entry of emu68_components.json; values are checked per build to name both in errors"""

    model_config = ConfigDict(extra="forbid")

    id: str
    # installed even when SYS: has none of its files yet
    always: bool = False
    upstream_version: str | None
    requires: list[str] = Field(max_length=8)
    archive: Emu68ComponentArchive
    files: list[Emu68ComponentFile] = Field(min_length=1)


class Emu68For(BaseModel):
    """the Pi models a variant boots on; Emu68 Manager warns on another one, never refuses"""

    model_config = ConfigDict(extra="forbid")

    pi: list[_text(8)] = Field(min_length=1, max_length=4)
    text: _text(128)


class Emu68BlockConfig(BaseModel):
    """config.txt lines a variant owns: text goes in, its marker blocks come out on removal"""

    model_config = ConfigDict(extra="forbid")

    kernel: _text(64)
    was: _text(32)
    blocks: list[tuple[_text(48), _text(48)]] = Field(min_length=1, max_length=2)
    text: _text(4097)
    remove_hint: _text(128)


class Emu68OwnConfig(BaseModel):
    """config.txt and cmdline.txt come unchanged from the variant's boot zip"""

    model_config = ConfigDict(extra="forbid")

    own: Literal[True]


class Emu68Commands(BaseModel):
    """Shell commands run after the variant is installed and before another family replaces it"""

    model_config = ConfigDict(extra="forbid")

    installed: list[_text(128)] = Field(min_length=1, max_length=8)
    removing: list[_text(128)] = Field(min_length=1, max_length=8)


class _VariantAsset(Emu68Asset):
    url: str = Field(pattern=r"^https://github\.com/[^\s]+$")
    size: int = Field(gt=0, le=_INT32_MAX)
    sha256: str = Field(pattern=r"^[0-9a-f]{64}$")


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
    channel: Literal["stable", "alpha", "beta", "fork"]
    # a fork release only: its family name, the Pi models it is for and its own config.txt
    name: _text(32) | None = None
    for_: Emu68For | None = Field(default=None, alias="for")
    config: Emu68OwnConfig | None = None
    compat: str | None = Field(default=None, min_length=1)
    dialect: str = Field(pattern=_DIALECT.pattern)
    sfs: bool  # mounts SFS partitions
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
        fork = (self.channel == "fork", self.name is not None, self.for_ is not None)
        if len({*fork, self.config is not None}) != 1:
            raise ValueError(f"{self.version}: fork, name, for and config go together")
        self.id = self.id or self.version
        self.compat = self.compat or self.version
        return self


class _TableVariant(BaseModel):
    """a fork of Emu68 built on a release; the export turns it into a complete build"""

    model_config = ConfigDict(extra="forbid")

    id: str = Field(pattern=_DIALECT.pattern)
    name: _text(32)
    version: str = Field(min_length=1, max_length=47)
    channel: Literal["fork"]
    base: str  # version of the release it is built on
    for_: Emu68For = Field(alias="for")
    config: Emu68BlockConfig | Emu68OwnConfig
    # after the base's assets; one with a base asset's role replaces that one
    assets: list[_VariantAsset] = Field(default_factory=list)
    # after the base's locked components, stated in full here
    components: list[Emu68Component] = Field(default_factory=list)
    commands: Emu68Commands | None = None


class _Emu68Table(BaseModel):
    """emu68_releases.yaml as written; url, size and sha256 may still be unpinned"""

    schema_version: Literal[1]
    repository: str
    releases: list[_TableRelease] = Field(min_length=1)
    # never part of the card build: download_table and kernel_table read releases only
    variants: list[_TableVariant] = Field(default_factory=list)

    @model_validator(mode="after")
    def _unique_versions(self):
        versions = [(release.name, release.version) for release in self.releases]
        if len(versions) != len(set(versions)):
            raise ValueError("duplicate release version")
        # the card build keys by compat; forks of one name share it across upstream bumps
        for release in self.releases:
            shared = [other for other in self.releases if other.compat == release.compat]
            if len(shared) > 1 and any(
                other.channel != "fork" or other.name != release.name for other in shared
            ):
                raise ValueError(f"compat {release.compat} is shared by more than one family")
        for release in self.releases:
            release.repository = release.repository or self.repository
        ids = [release.id for release in self.releases] + [v.id for v in self.variants]
        twice = sorted({i for i in ids if ids.count(i) > 1})
        if twice:
            raise ValueError(f"release or variant id {', '.join(twice)} is listed twice")
        bases = {release.version: release for release in self.releases if release.name is None}
        seen = set()
        for variant in self.variants:
            if (variant.name, variant.version) in seen:
                raise ValueError(f"variant {variant.name} {variant.version} is listed twice")
            seen.add((variant.name, variant.version))
            base = bases.get(variant.base)
            if base is None:
                raise ValueError(f"{variant.id}: base {variant.base} is not a release version")
            roles = [asset.role for asset in variant.assets]
            if len(roles) != len(set(roles)):
                raise ValueError(f"{variant.id}: an asset role is listed twice")
            kept = [asset for asset in base.assets if asset.role not in roles]
            if len(kept) + len(roles) > _ASSETS_MAX:
                raise ValueError(f"{variant.id}: more than {_ASSETS_MAX} assets with the base's")
            _check_components(variant.id, variant.components, base.components)
        return self


@cache
def load_emu68_releases() -> _Emu68Table:
    """validated emu68_releases.yaml; raises ValueError on a malformed table"""
    table = _Emu68Table.model_validate(load_yaml_data("emu68_releases"))
    profiles = {profile.id for profile in load_emu68_profiles().profiles}
    for release in table.releases:
        # a release with its own config.txt converts no settings, so needs no profile
        if release.config is None and release.dialect not in profiles:
            raise ValueError(f"{release.version}: dialect {release.dialect} is not a profile")
    return table


def _card_releases() -> dict[str, _TableRelease]:
    # of fork releases sharing a compat the last listed wins
    return {release.compat: release for release in load_emu68_releases().releases}


def card_release(compat: str) -> _TableRelease | None:
    """the release a card build for this compat value uses; config is set for an own config.txt"""
    return _card_releases().get(compat)


def download_table() -> dict[str, dict]:
    """compat -> {"tag", "zips": [asset], "extras"?: [...]}; url/size/sha256 may be None"""
    table = {}
    for compat, release in _card_releases().items():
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
        table[compat] = entry
    return table


def kernel_table() -> dict[str, dict[str, str]]:
    """compat -> {"modern", "classic", "pistorm16"} kernel file names"""
    return {
        compat: {key: release.kernels[key] for key in _KERNEL_KEYS}
        for compat, release in _card_releases().items()
    }


class Emu68Unsuited(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: str = Field(pattern=_SETTING_ID)
    name: str = Field(min_length=1)


def _pinned(size: int, sha256: str) -> bool:
    return 0 < size <= _INT32_MAX and re.fullmatch(r"[0-9a-f]{64}", sha256) is not None


def _check_components(
    build: str, components: list[Emu68Component], base: list[str] | tuple = ()
) -> None:
    """base: ids of the components a variant's own ones come after"""
    ids = [*base, *(component.id for component in components)]
    for component in components:
        where = f"{build}: component {component.id}"
        if not re.fullmatch(_SETTING_ID, component.id):
            raise ValueError(f"{where}: id is not a package name")
        if ids.count(component.id) > 1:
            raise ValueError(f"{where} is listed twice")
        missing = [r for r in component.requires if r not in ids]
        if missing:
            raise ValueError(f"{where} requires {', '.join(missing)}, not a component of the build")
        archive = component.archive
        if not re.fullmatch(r"https://\S+", archive.url):
            raise ValueError(f"{where}: archive url is not https")
        if len(archive.filename) > 63 or not re.fullmatch(_FILENAME, archive.filename):
            raise ValueError(f"{where}: archive filename {archive.filename} is not a plain name")
        if not re.fullmatch(r"[0-9a-f]{32}", archive.md5):
            raise ValueError(f"{where}: archive md5 is invalid")
        if archive.kind not in _COMPONENT_KINDS:
            raise ValueError(f"{where}: archive kind {archive.kind} is not lha, zip or raw")
        if not _pinned(archive.size, archive.sha256):
            raise ValueError(f"{where}: archive size or sha256 is invalid")
        for entry in component.files:
            to = entry.to
            if (
                not to.startswith(_COMPONENT_ROOTS)
                or ":" in to
                or "//" in to
                or "\\" in to
                or to.endswith("/")
                or ".." in to.split("/")
            ):
                raise ValueError(
                    f"{where}: {to} is not a plain path below C/, Libs/, Devs/ or Utilities/"
                )
            if not _pinned(entry.size, entry.sha256):
                raise ValueError(f"{where}: size or sha256 of {to} is invalid")


class Emu68Build(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: str = Field(pattern=_DIALECT.pattern)
    repository: str = Field(pattern=_REPOSITORY)
    version: str = Field(min_length=1)
    tag: str = Field(min_length=2)
    channel: Literal["stable", "alpha", "beta", "fork"]
    prerelease: bool
    compat: str = Field(min_length=1)
    profile: str = Field(pattern=_DIALECT.pattern)
    # absent: the build is taken not to mount SFS, so the Manager refuses it on an SFS card
    sfs: bool = False
    # a variant only: its family name, the Pi models it is for, its config.txt part and commands
    name: _text(32) | None = None
    for_: Emu68For | None = Field(default=None, alias="for")
    config: Emu68BlockConfig | Emu68OwnConfig | None = None
    commands: Emu68Commands | None = None
    assets: list[Emu68Asset] = Field(min_length=1)
    kernels: dict[str, str]
    # driver files Emu68 Manager installs with the build, and packages that do not fit it
    components: list[Emu68Component]
    unsuited: list[Emu68Unsuited]

    @model_validator(mode="after")
    def _consistent(self):
        variant = self.name is not None
        if not variant and self.tag != f"v{self.version}":
            raise ValueError(f"tag does not match {self.version}")
        if not variant and (self.channel == "fork" or self.for_ or self.config or self.commands):
            raise ValueError(f"{self.id}: fork, for, config and commands need a variant name")
        if len(self.assets) > _ASSETS_MAX:
            raise ValueError(f"{self.id}: more than {_ASSETS_MAX} assets")
        if self.prerelease != (self.channel != "stable"):
            raise ValueError(f"{self.id}: prerelease flag contradicts the channel")
        if set(self.kernels) != set(_KERNEL_KEYS):
            raise ValueError(f"{self.id} needs kernels {_KERNEL_KEYS}")
        _check_components(self.id, self.components)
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
            if not isinstance(build.config, Emu68OwnConfig) and build.profile not in profiles:
                raise ValueError(f"{build.id}: profile {build.profile} is not listed")
        return self


def _asset_payload(release: _TableRelease, asset: _TableAsset) -> dict:
    # any tag: 26.0 takes VideoCore.card from the 1.1.0-beta.1 release
    expected = (
        rf"https://github\.com/{re.escape(release.repository)}/releases/download/"
        rf"\w[\w.-]*/{re.escape(asset.filename)}"
    )
    if asset.url is not None and not re.fullmatch(expected, asset.url):
        raise ValueError(
            f"{release.version}: url for {asset.filename} is not the release asset url"
        )
    return asset.model_dump()


def builds_index_payload(revision: int, commit: str) -> dict:
    """the emu68-builds-v1 payload for both tables as they are, validated as the Manager reads it"""
    from emu68hatcher.data.emu68_components import LOCK_PATH  # that module imports this one

    profiles = load_emu68_profiles()
    table = load_emu68_releases()
    lock = json.loads(LOCK_PATH.read_text(encoding="utf-8"))
    locked = {component["id"] for components in lock.values() for component in components}
    packages = sorted(load_catalog_source().packages.values(), key=lambda p: p.name)

    def build(release: _TableRelease) -> dict:
        return {
            "id": release.id,
            "repository": release.repository,
            "version": release.version,
            "tag": release.tag,
            "channel": release.channel,
            "prerelease": release.channel != "stable",
            "compat": release.compat,
            "profile": release.dialect,
            "sfs": release.sfs,
            "name": release.name,
            "for": release.for_,
            "config": release.config,
            "assets": [_asset_payload(release, a) for a in release.assets],
            "kernels": dict(release.kernels),
            "components": lock.get(release.id, []),
            "unsuited": [
                {"id": package.name, "name": package.friendly_name}
                for package in packages
                if package.name not in locked and not package.matches_emu68(release.compat)
            ],
        }

    builds = [build(release) for release in table.releases]
    bases = {release.version: release for release in table.releases if release.name is None}
    for variant in table.variants:
        base = bases[variant.base]
        own = {asset.role for asset in variant.assets}
        builds.append(
            build(base)
            | {
                "id": variant.id,
                "name": variant.name,
                "version": variant.version,
                "channel": variant.channel,
                "prerelease": True,
                "for": variant.for_,
                "assets": [_asset_payload(base, a) for a in base.assets if a.role not in own]
                + [asset.model_dump() for asset in variant.assets],
                "config": variant.config,
                "components": lock.get(variant.id, []),
                "commands": variant.commands,
            }
        )
    payload = {
        "format": "emu68-builds-v1",
        "schema_version": 1,
        "revision": revision,
        "source_commit": commit,
        "settings": profiles.settings,
        "profiles": profiles.profiles,
        "builds": builds,
    }
    index = Emu68BuildIndex.model_validate(payload).model_dump(mode="json", by_alias=True)
    # the Manager refuses a null where it reads an object or a text, so absent keys stay absent
    for entry in index["builds"]:
        for key in ("name", "for", "config", "commands"):
            if entry[key] is None:
                del entry[key]
        for component in entry["components"]:
            if not component["always"]:
                del component["always"]
    return index
