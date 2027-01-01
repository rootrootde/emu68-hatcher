# Package catalog updates

Package YAML files in **data/packages/** and the reference files **bundles.yaml**
and **adf_rules.yaml** are the maintained catalog. The generator exports all
packages, including local files and shared archive consumers, with their complete
metadata, dependencies, install rules, relocations, menus and Amiga scripts.
Change a download hash and any affected installation paths together.

## Client formats

| Endpoint on the updates branch | Clients | Contents |
| --- | --- | --- |
| manifest.json | 1.0 clients | Their frozen download overrides and the current app release metadata |
| manifest-v2.json | Clients from 1.1.0 | One complete catalog for the latest released version and the current app release metadata |

Both files use the existing Ed25519 signature envelope and the **updates-2026** key
identifier. The private key stays in the **UPDATE_MANIFEST_PRIVATE_KEY** repository
secret. Neither file is edited by hand.

The overrides in **manifest.json** are copied from the previous publication as they
are. They are not maintained any more; 1.0 clients only get the release block.

## One catalog per app version

Only the latest released Hatcher version gets package updates. The manifest carries
one catalog, stamped with the version of the checkout it was generated from, and a
client activates a catalog only when that stamp equals its own version. Older
clients keep their last activated list, or their bundled YAML, and still read the
release block, which is how they learn about the new version.

The stamp is the catalog's minimum version; its maximum stays empty. The catalog
schema number is derived from the same version, so clients before 1.3.0, which pick a
catalog by version range and parse every schema number they know, keep a newer
catalog opaque instead of failing on package fields they do not know.

The generator refuses a checkout whose version is not the latest published GitHub
release. Publication therefore happens in two ways: automatically from the release
tag when a release is published, and on demand from that release's branch, named
after the version, for example **1.2.0**, for package fixes between releases. A
checkout of main during development cannot publish.

Host tools, themes, local archives, templates, media detection and Python code ship
with the application. New local assets, new rule types and new engine behavior need
an app release. Changing a field in a manifest cannot add those capabilities.

## Activation and builds

A client uses bundled YAML offline, then its last valid signed cache whose catalog
is stamped with its own version. A complete catalog replaces the previous catalog;
omitted packages are removed. Invalid signatures, unknown fields, unsafe paths,
broken references, missing local resources and incompatible engine requirements
prevent activation. A catalog for another version leaves the prior catalog active
while still allowing the app release notification.

The cache files are **manifest-v2.json** and **manifest-v2-meta.json** under the runtime
updates cache. Schema 1 caches are ignored. **HATCHER_UPDATE_MANIFEST_URL** overrides
the schema 2 endpoint only. Conditional request headers are tied to the cached
bytes and URL. An invalid or incompatible response does not replace the good cache.

**BuildWorkflow.catalog** is an immutable snapshot, captured when the workflow is
created. A context local to the build exposes that snapshot to all package, bundle,
resolver and ADF lookups through finalization. New worker threads needing catalog
access must explicitly enter **use_catalog(workflow.catalog)**; contexts are not
inherited by ordinary Python threads. Catalog models returned by loaders are copies.
The log records the catalog id, revision and source commit.

The GUI defers catalog activation until a running build finishes. It keeps existing
software choices by package id, applies defaults for new entries, recalculates
dependencies and reports removed selections. Loading a saved configuration also
reports unknown selected package ids.

## Generate and publish

The **Publish update manifest** workflow reads the selected commit, the latest
published release and both prior signed manifests. It generates and signs both
endpoints, validates their content, then publishes them in one normal commit on
**updates**. It fetches that branch afterward and checks the signatures, source
commit and complete catalog against the checkout. No application release is needed
for a compatible package update.

For local verification, use temporary release metadata and installer artifacts:

```bash
.venv/bin/python scripts/build-update-manifest.py /tmp/payload-v2.json \
  --legacy-output /tmp/payload-v1.json \
  --release-json /tmp/release.json --asset-dir /tmp/release-assets \
  --previous-v1 /tmp/previous-v1.json --previous-v2 /tmp/previous-v2.json
```

Omit the previous-file arguments only for the initial publication. Previous files
must be signed with the trusted key. Explicit **--revision** values must exceed both
published revisions; otherwise the generator uses the greater of the current Unix
time and the previous revisions plus one. The catalog revision counts the
publications for one version. Identical sources, artifacts, previous publications
and explicit revision produce identical payloads. Sign with
**scripts/sign-update-manifest.py** and verify using **scripts/verify-update-publication.py**.

The client limit remains 2 MiB per signed manifest. The generator checks the encoded
size before signing, reserving room for the envelope; the signer checks it again.

To revert a broken catalog, restore its good YAML content and publish with a higher
revision. Do not reduce publication or catalog revisions. A failed download or
validation leaves the last compatible cache available.

## Amiga tools

Hatcher Updater on the Amiga reads **manifest-v2.json** and installs and updates
packages from its catalog. The build receipts in
**Emu68-Hatcher/Packages/build-receipts.json** tell it what the card build installed:
each package's files and MD5 **hash**, and **local** for packages from the user's own
package files, which it does not update. The publish workflow also writes
**emu68-builds-v1.json** next to the manifests with the same revision: the signed
export of the releases in **data/reference/emu68_releases.yaml** and the boot
settings of **data/reference/emu68_profiles.yaml**, which Emu68 Manager reads. It
removes the older **emu68-releases-v1.json** from the updates branch.
**scripts/export-emu68-releases.py --format builds** writes the same payload unsigned.

Add a release to **emu68_releases.yaml** only after the Emu68 driver packages name it
in **emu68_versions**. Emu68 Manager can switch a card to any release in that list,
and on a release the driver packages do not name, Hatcher Updater refuses every
update on that card.

The **components** list of each release names the driver packages Emu68 Manager will
install with it. **data/reference/emu68_components.json** locks their archive urls,
MD5 pins, archive member names, target paths and sha256 hashes. A change to one of
those packages or to the archive it installs from (**emu68_driver_stack**,
**emu68_tools**, **emu68_tools_26**, **genet_device_legacy**: a new **hash**, **tag** or **filename**) needs
**scripts/lock-emu68-components.py** run and the lock committed with it; otherwise
**export-emu68-releases.py** stops, and **--check** names the stale package.

Each build in **emu68-builds-v1.json** carries its locked **components** as they are in
the lock, and **unsuited**: id and name of every package whose **emu68_versions**
leaves the build's **compat** version out, component packages excepted. **sfs** is
true when the build mounts SFS partitions; Emu68 Manager refuses a build without it on
a card with SFS partitions, since older Emu68 hang there after the splash screen.

A release with **channel** **fork**, such as PiStorm5, is a complete build from its own
**repository** that the card build can use as well. It carries **name**, **for** and
**config** with **own: true** (the same keys as for variants below), so config.txt and
cmdline.txt come unchanged from its boot zip and its **dialect** needs no profile. Its
locked components get **always**. **compat** is the value the card build and the
**emu68_versions** of the packages match on; releases may share one only as forks of one
**name**, and the card build takes the last one listed. An older fork entry stays in the
list after an upstream bump, since cards report their build by **id**.

The **variants** list of **emu68_releases.yaml** holds forks of Emu68 that only Emu68
Manager installs, such as RGB2RTG; the card build never reads it. A variant names the
release it is built on in **base**, and the export turns it into a complete build: tag,
kernels, profile, **sfs**, **compat** and **unsuited** of the base, the base's assets
and locked components, then the variant's own. Its keys:

- **id** is unique across releases and variants; **name** is the build family, and
  **name** with **version** is unique among variants. **channel** is **fork**.
- **for** lists the Pi models the variant boots on and the text Emu68 Manager shows
  for them; it warns on another model and installs anyway.
- **config** is either the config.txt part the variant owns (**kernel**, the **was**
  prefix of the kernel lines it replaces, the begin and end markers in **blocks**, the
  **text** to insert and a **remove_hint** for a card that has the variant but no record
  of it) or **own: true** for a config.txt and cmdline.txt taken from its boot zip.
- **assets** come after the base's; one with the role of a base asset replaces it.
- **components** are stated in full, archive and file hashes included, since their
  archive is not a package. They may also write below **Utilities/**, and **always**
  installs one even when SYS: has none of its files. The lock gets an entry per variant
  id with the base's components followed by these, and **--check** compares them in full.
- **commands** lists the Shell commands Emu68 Manager runs after installing the variant
  (**installed**) and before a build of another family replaces it (**removing**).

Variant files live on the archive mirror as **\<md5\>-\<filename\>**. The RGB2RTG
files are packed from the upstream 7z with the pack script kept next to the mirror files:

```
mkdir extract && bsdtar -xf RGB2RTG_A1200_v<version>.7z -C extract
python3 -I pack.py extract <version> <output dir>
```

Hatcher Prefs, Hatcher Updater and Emu68 Manager are packages like any other, pinned
by MD5 to an archive on the archive mirror. A new build reaches cards and running
Amigas like this:

1. Commit the change in the tool's repo (**hatcher-prefs**, **hatcher-updater** or
   **emu68-manager**).
2. Run **scripts/sync-native-tools.py --build**, followed by repo names such as
   **emu68-manager** to pin only those tools. It builds the committed tree in a
   clean export, writes **.build/\<md5\>-\<name\>.lha** in the tool's repo
   (**amiga/.build/** for emu68-manager), copies it
   into the download cache, and updates the package YAML and
   **data/local_packages/native-tools.json**. A tool whose commit is already pinned
   keeps its archive from **.build/**, because lha builds are not reproducible.
3. Upload the archive with the **gh release upload** command the script prints.
   Until then a card build without that file in its download cache cannot download
   the package.
4. Commit the YAML and **native-tools.json**, then publish the list as described
   above. Amigas get the new build through **Update list** and **Update all**.

## Package checks

**scripts/check-package-downloads.py** reads the checkout catalog directly, without
runtime manifests or download overrides. The daily workflow runs it on the branch of
the latest published release. It downloads remote packages, compares MD5
checksums and checks pinned GitHub tags for newer releases. The daily workflow updates
its tracking issue and closes it when all checks pass.

A fixed URL can reveal changed bytes or a broken link, but not a new release at a
different URL. Set **download.check_latest_release** to false for intentionally
pinned GitHub packages. Passing checksum checks does not verify install paths:
inspect changed archives, nested files and all consumers of a shared archive.

Documentation generation uses the same source loader. **docs/packages.md** remains
generated and ignored. Complete image builds and Amiga boot checks remain manual
acceptance steps; model checks and offscreen GUI checks do not replace them.
