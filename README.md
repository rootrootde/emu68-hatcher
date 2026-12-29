# <img src="docs/assets/emu-icon.svg" width="96" height="96" alt="logo"> Emu68 Hatcher

Build ready-to-run SD cards with pre-configured Workbench installation for [PiStorm](https://github.com/captain-amygdala/pistorm)-accelerated Amigas. 

Runs on macOS, Linux and Windows.

<a href="docs/assets/screenshots/overview.png"><img src="docs/assets/screenshots/overview.png" alt="Emu68 Hatcher configuration overview (offscreen Qt)" width="900"></a>

**Features**

- Bootable Emu68 install for PiStorm32-lite, PiStorm and PiStorm16
- Workbench 3.1, 3.2, 3.2.2.1 and 3.2.3 from stock ADFs, or AmigaOS 3.9 from the CD **.iso** including BoingBag 1+2; ROMs and disks are recognised by content, not by file name
- Workbench languages, Standard or GlowIcons icon set, HDMI output mode, Workbench screen mode and Framethrower / C790 native-video capture
- [AGS import](https://rootrootde.github.io/emu68hatcher/ags/): copies the games, Work and Media partitions of an AGS image onto the card and starts AGS from Hatcher's own Workbench
- Customizable [package set](https://rootrootde.github.io/emu68hatcher/packages/), filtered for the chosen OS and Emu68 version: MUI, WHDLoad+WHDLoadWrapper, IBrowse, HippoPlayer, ViNCEd, font packs, ... plus your own package files
- RTG via Picasso96, with optional full **Picasso96.lha**; experimental [RGB2RTG](https://rootrootde.github.io/emu68hatcher/usage/#rgb2rtg) for the A1200 with PiStorm32-lite
- Roadshow, MiamiDX or lwip-amiga networking with WiFi and Ethernet drivers, plus a Network Settings window on the Amiga; full Roadshow archive supported
- USB (Poseidon or Neptune), NVMe and I2C real-time clock support
- Partition layout editor (PFS3, FFS and experimental SFS), optional per-partition "extra content" folder to pre-load Work / Data volumes (WHDLoad games, backups, ...)
- Build to an **.img** file (sparse by default), write it to an SD card after the build with optional verify, or write straight to the card
- Build configs as JSON (save / load)
- Update checks for the app and its signed package list

→ see [docs](https://rootrootde.github.io/emu68hatcher/) for more

## Quickstart

### 1. Download

From [releases](https://github.com/rootrootde/emu68-hatcher/releases):

- **macOS:** emu68hatcher-VERSION-macos-arm64.dmg (or -macos-x64.dmg on Intel)
- **Linux** (Debian / Ubuntu): emu68hatcher-VERSION-linux-x64.deb (or -arm64.deb)
- **Windows:** emu68hatcher-VERSION-windows-x64.exe (or -arm64.exe)

### 2. Install

- **macOS:** drag Emu68 Hatcher.app into /Applications
- **Linux:** sudo apt install ./emu68hatcher-\*-linux-\*.deb
- **Windows:** run the .exe installer

### 3. Launch

- **macOS:** open Emu68 Hatcher from /Applications. First run: grant Full Disk Access to **Emu68 Hatcher** so builds can write the card and read files on external drives - see the [installation guide](https://rootrootde.github.io/emu68hatcher/installation/#macos).
- **Linux:** emu68hatcher
- **Windows:** from the Start menu

## From source (any OS, Python 3.10+)

```bash
git clone https://github.com/rootrootde/emu68-hatcher.git
cd emu68-hatcher
python3 bootstrap.py            # windows: python bootstrap.py
emu68hatcher                    # windows: python -m emu68hatcher
```

For usage see → [docs](https://rootrootde.github.io/emu68hatcher/).

## Credits

Thanks to:

- [mja65](https://github.com/mja65)'s fantastic work on the [Emu68 Imager](https://github.com/mja65/Emu68-Imager-Software) project
- [Emu68](https://github.com/michalsc/Emu68) and [Emu68-tools](https://github.com/michalsc/Emu68-tools) by Michal Schulz (MPL-2.0) - m68k emulation and the on-Amiga companion tools (EmuControl, VideoCore.card, WiFiPi.device, ...)
- [hst-imager](https://github.com/henrikstengaard/hst-imager) and [hst-amiga](https://github.com/henrikstengaard/hst-amiga) by Henrik Stengaard (MIT) - disk image + RDB tooling
- [Emu68P96Settings](https://github.com/flype44/Emu68P96Settings) by flype44 - format reference for reading and generating Picasso96 settings

Bundled / downloaded at build time:

- [WHDLoad](http://whdload.de/)
- [Roadshow Demo](https://www.amigashop.org/product_info.php?cPath=2_34&products_id=200&language=de) bundled with permission from A. Magerl (APC&TCP)
- [MiamiDX 1.0c](https://aminet.net/package/comm/tcp/MiamiDx10cmain) downloaded from Aminet when selected
- [7-Zip](https://github.com/ip7z/7zip) (GNU LGPL) - downloaded at install time, License.txt copied alongside the binary
- [emu68-driver-stack](https://github.com/rondoval/emu68-driver-stack) by rondoval - lwip-amiga, genet, USB and NVMe drivers, downloaded at build time
- [Poseidon USB stack](https://wiki.icomp.de/wiki/RapidRoad) by Chris Hodges - downloaded from the iComp wiki at build time when USB support is selected
- [Neptune USB stack](https://github.com/rondoval/neptune-usb-stack) by rondoval (AROS Public License), a fork of Poseidon - downloaded at build time when selected
- Aminet packages (MUI, HippoPlayer, IBrowse, akDatatypes, Picasso96, ...) - downloaded from [aminet.net](https://aminet.net) at build time; each ships its own readme with license

## Code signing policy

Free code signing provided by [SignPath.io](https://about.signpath.io), certificate by [SignPath Foundation](https://signpath.org).

The Windows installers and the **Emu68 Hatcher.exe** inside them are not signed yet; signing through SignPath is being set up. Both are built by the release workflow of this repository, and each signing request is approved by hand.

- Authors and reviewers: [rootrootde](https://github.com/rootrootde)
- Approvers: [rootrootde](https://github.com/rootrootde)

Privacy: Emu68 Hatcher sends no personal data. At startup it fetches the update list from this GitHub repository. During a build it downloads the selected packages from their sources (Aminet, GitHub, the authors' websites), which see the usual request data such as your IP address. Nothing else is transferred.

## License

[LICENSE](./LICENSE)

Documentation is published by the **Deploy documentation** workflow in
[rootrootde.github.io](https://github.com/rootrootde/rootrootde.github.io/actions/workflows/pages.yml).
It builds the main branch of **emu68-hatcher** and keeps the existing **/emu68hatcher/** URLs.
