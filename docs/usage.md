# Usage

## Choose a work area

The sidebar has six areas; visit them in any order. **Load Configuration…** and
**Save Configuration…** are in the File menu. Settings are not saved
automatically. A saved configuration holds the WiFi name and password in plain
text.

### Overview

**Updates and tools** shows the application version, the package list and the
host tools (hst-imager, 7-Zip) with their install state. **Check now** repeats
the update check, **Download Missing Tools…** fetches what is not installed yet,
and **Reset App Data…** deletes downloaded tools and cached files.

**Build checks** lists what still blocks a build. Click a check to open its
setting.

[![Configuration overview](assets/screenshots/overview.png)](assets/screenshots/overview.png){ target="_blank" }

### System

**Hardware & Emu68:** select the Emu68 release and hardware settings. Boot,
storage, CPU, compatibility and manual overrides are under **Show advanced
settings**. Emu68 26.0 is preselected; 1.0.7 and 1.1.0-beta.1 can still be
selected. Release 26.0 has no **Fast page zero** and **Limit ARM RAM to 2 GB**
options and does not read **cmdline.txt**, so these fields are hidden for it.

[![Hardware & Emu68](assets/screenshots/system-hardware.png)](assets/screenshots/system-hardware.png){ target="_blank" }

**Raspberry Pi 5 and CM5 (experimental):** the release **PiStorm5** builds a
card for a PiStorm32-lite with a Raspberry Pi 5 or CM5 from the official Emu68
26.0 archive, with the AmigaOS drivers from the PiStorm5 beta package
1.0.1-beta. The card boots only on a Pi 5 or CM5, and the bootloader EEPROM must
be from 2025-01 or newer. The build starts from the **config.txt** of the
official archive and writes these settings into it:
**CM4/CM5 antenna**, **PCIe slot**, **PCIe speed**, **HDMI signal**, **Boot
delay**, **Total RAM**, **CPU tuning** with **ARM frequency**, **GPU
frequency** and **Voltage offset**, the extra **config.txt** lines under
**Manual overrides**, and the HDMI mode under **Display**. With **Automatic**
the monitor decides, and a monitor that does not report itself at power-on then
stays dark. Without **GPU frequency** the 3D clock ran at 1150 MHz on a CM5, so
a lower value slows it down. The archive has no **cmdline.txt**, so none is
written. The other Emu68 options (storage timing, the Emu68 compatibility
switches, the bus test) are not offered for this release.
Limits for now:

- WiFi starts at boot from **S:wpa_supplicant.conf**, which the build writes
  when a network name is set under **Network**. Like Ethernet it stays off
  until **Connect at boot** is switched on in the Network Settings window on
  the Amiga; with lwip-amiga, which holds one interface at a time, it must
  also be set to WiFi. The window cannot switch WiFi on or off yet.
- No USB stack is set up. The USB drivers are on the card.
- No MiamiDX.

**AmigaOS & files:** choose the Workbench version, add the folders that contain
your ROMs and installation media, and select languages. Files are recognised by
content, not by name; **Show details…** lists what was found. AmigaOS 3.9 uses
the CD **.iso** and a Kickstart 3.1 ROM. Do not mount the ISO.

[![AmigaOS & files](assets/screenshots/system-amiga.png)](assets/screenshots/system-amiga.png){ target="_blank" }

**Network:** choose Roadshow, MiamiDX, lwip-amiga or None. The full
Roadshow archive and the MiamiDX registration keys go here, as do DHCP or
static addresses, routing, DNS and WiFi. lwip-amiga is the fast stack from the
Emu68 driver stack: it needs AmigaOS 3.2 and Emu68 26.0, 1.1.0-beta.1 or
PiStorm5, uses the netdev genet driver and brings up one interface at a time.
No stack connects at boot by default; the Network Settings window on the Amiga
connects and can turn on connect at boot (full Roadshow and lwip-amiga; lwip
takes WiFi when a network name is set here, else Ethernet).

[![Network](assets/screenshots/system-network.png)](assets/screenshots/system-network.png){ target="_blank" }

### Appearance

Choose the HDMI output mode and the Workbench screen mode. **Force HDMI output
without EDID**, on by default, keeps the HDMI output on when no monitor is
detected at boot. Native Amiga mode leaves the Workbench screen mode to the
ScreenMode window on first boot. Native-video capture (Framethrower or C790)
needs a VideoCore Workbench mode; C790 also needs Emu68 26.0 or 1.1.0-beta.1.
Use **Browse…** to supply your full **Picasso96.lha** instead of the free
Aminet version.

Available icon sets follow the selected OS version and detected media. GlowIcons
needs its matching ADF.

[![Display settings](assets/screenshots/appearance.png)](assets/screenshots/appearance.png){ target="_blank" }

### Software

Select applications, bundles and hardware drivers. The list is filtered for the
chosen Workbench and Emu68 versions, and **Required packages** shows what gets
added automatically and why. **Select All**, **Select None** and **Defaults**
change the optional packages only. See [Packages](packages.md) for the catalog.

Ethernet, WiFi, USB, NVMe, I2C clock support and diagnostic tools are separate
packages; a network stack brings the Ethernet and WiFi drivers with it. USB and
NVMe are offered only for Emu68 versions that support them.

**Hatcher Prefs** in the **System Tools** group is Hatcher's own network window for
the Amiga: connect, disconnect, check the connection, WiFi name and password,
addresses and DNS. Every network stack installs it. Open it from **Network →
Network Settings** or the **Network Settings** icon in **SYS:Utilities**. Save keeps
the replaced files under **SYS:Emu68-Hatcher/Backup/Network/**.

**Hatcher Updater**, also in **System Tools**, installs and updates programs on
the Amiga from the same signed package list the desktop app uses. Open it from
**System → Hatcher Updater**. **Update list** downloads the current list, **Install**
adds a package or updates an installed one, **Update all** updates every installed
package, itself included, and **Undo last change** takes the last change back. A
file you changed yourself is kept as it is. System parts such as drivers and the
network stack can be updated but not removed. Packages the card got from your own
package files are not updated from the list.

The **Fonts** group has four optional packs: Workbench (Apparent, Dina,
Terminus), MagicWB (XEN, XHelvetica, XCourier), Retro, and Scalable (Bitstream
Vera, DejaVu, Roboto). Installing a pack does not change the active font.
MagicWB is shareware and requires registration after its evaluation period.

[![Software selection](assets/screenshots/software.png)](assets/screenshots/software.png){ target="_blank" }

### Storage

Choose an output mode:

- **Image:** write an **.img** file, with optional sparse allocation.
- **Image + SD card:** keep the image and then write it to the selected card.
- **Direct to SD card:** skip the image file; large builds can be slower.

For image + card, **Verify after writing** reads the card back and compares it
with the image.

!!! danger "Double-check the target!"
    **Picking the wrong disk will wipe it.** Check the selected device before
    confirming a build.

A selected card sets the capacity; for an image file, pick a card size. If the
partitions no longer fit, the shortfall is shown and nothing is shrunk.

- **AGS import:** tick **Import AGS** and choose the source image. Games, the
  Work partition and Media are separate choices. See [AGS import](ags.md).
- **Partition layout:** edit capacity, device and volume names, boot flags,
  filesystems and sizes, or add and remove partitions. Imported partitions are
  fixed; change them in **AGS import** above.
- **Filesystem:** PFS3 is the default and allows partitions up to 101 GB; FFS
  allows 4 GB. **SFS (experimental)** is Smart File System 1.279, downloaded
  from Aminet during the build. It needs Emu68 26.0, 1.1.0-beta.1 or PiStorm5;
  1.0.7 hangs at boot, so Hatcher refuses that combination. A single file
  must stay below 4 GB and a partition can be at most 127 GB. Writing SFS from
  the host is new in hst-imager and has been tested in an emulator, not yet
  widely on real hardware. AGS partitions always use PFS3.
- **Extra files:** choose a partition and a folder to copy into it. The size
  of the folder and the usable capacity are shown together. Extra files are
  copied last and overwrite generated files with the same name.

The default is a 64 GB card with **EMU68BOOT**, a Workbench partition and the
rest unallocated. Unallocated capacity is not free space inside a filesystem.

[![Shared storage target and partition plan](assets/screenshots/storage.png)](assets/screenshots/storage.png){ target="_blank" }

### Review & build

Review lists the open checks and a summary of the configuration. **Preview boot
files…** shows the config.txt and cmdline.txt the build will write.

The build button is available once the checks pass; SD-card modes warn before
erasing the target. The progress dialog can cancel the build and records
**buildlog.txt**. The first build downloads packages; later builds reuse them.

[![Review checks and build controls](assets/screenshots/review.png)](assets/screenshots/review.png){ target="_blank" }

Writing to a card asks for admin access during the build. On macOS, Emu68 Hatcher
also needs Full Disk Access; see [Installation](installation.md#macos).

## Own packages

Package files you put into **packages** inside the Hatcher data folder join the
catalog on that machine: **Library/Application Support/Emu68 Hatcher** on macOS,
**LOCALAPPDATA\Emu68 Hatcher** on Windows, **.local/share/emu68hatcher** on Linux, or
**hatcher_data** in a source checkout. They use the same YAML form as the
bundled packages, show up in the Software work area and survive catalog
updates. A file that does not load is reported in the log and skipped.

## RGB2RTG

RGB2RTG v0.95 is an optional experimental installation for an A1200 with
PiStorm32-lite and a Raspberry Pi 4 or CM4. Pi 3 is not tested. Enable it in
**System → Hardware & Emu68** and browse to your local
**RGB2RTG_A1200_v0.95.7z** release from
[the author](https://astair86.itch.io/rgb2rtg-amiga1200). The archive is not
included or downloaded automatically.

Choose PAL (1080p50) or NTSC (1080p60); this sets the HDMI mode while RGB2RTG is
enabled. Use a VideoCore Workbench screen mode and leave native-video capture
off. Enabling RGB2RTG switches the build to Emu68 1.1.0-beta.1.

The desktop menu is **System → RGB2RTG**, with **Init...**, **Settings...**,
**Sound...**, **Controllers...**, **Play...** and **About...**. New installations start with the picture off: the
RTG desktop shows, but native Amiga screens stay black on HDMI. Turn the picture
on through **Init...** or with **C:rgb2rtg ON**; the choice is saved for later
boots. The sound monitor from **Sound...** is also
**SYS:Utilities/RGB2RTG-SoundMonitor**, the controller window
**SYS:Utilities/RGB2RTG-Controller**. The upstream installer's optional
RGB2RTG-Native launcher and the fast PiStorm32 firmware are not installed.

Power cycle the Amiga after installation and after changing the video standard
or HDMI rate.

With the AHI package installed, the RGB2RTG HDMI driver for AHI is placed in
**DEVS:AHI**. Switch AHI programs to it under **Sound...** (HiFi) or with
**C:rgb2rtg AHI=ON**. A game's own picture settings (**Settings for**) need
WHDLoad's **S:WHDLoad-Startup**, which Hatcher does not create.

The WHDLoad wrapper disturbs the RGB2RTG picture, so RGB2RTG builds start with
the plain WHDLoad in **C:**. **Apps → Games → WHDLoad wrapper on/off** swaps the two at
any time; the same switch is **Execute S:WHDLoadWrapper-Switch** in a Shell.

To return to the standard kernel and driver, run this from an Amiga Shell and
power cycle afterwards:

```text
Execute SYS:Emu68-Hatcher/RGB2RTG/Recover
```

If recovery reports a failure, follow the restore step it names before power
cycling. Extra files that replace the kernel, driver, monitor icon or startup
files can break RGB2RTG and its recovery.
