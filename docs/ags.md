# AGS import

**Storage → AGS import** copies the game partitions of a local AGS image onto the new card. The source Workbench, its boot scripts and the FAT partition are not imported; Hatcher's own Workbench starts AGS instead.

## Import

Tick **Import AGS** and choose the AGS **.img** or **.hdf**. Hatcher checks the source right away and shows the size of each content group; **Refresh** repeats the check. Supported are the v30 and v31 beta (160726) images and the Classic ECS v2.7a image. The source has to be a local file with a direct RDB (16 heads, 63 sectors, 512-byte blocks), and it cannot be the output image or sit on the SD card being written.

| Selection | v30 and v31 beta | Classic ECS v2.7a | Default |
| --- | --- | --- | --- |
| WHDLoad & AGS | WHDLoad, including AGS2, games, demos and magazines | AGS_Drive, same content | Required |
| Extra games and Premium | Games | not in this image | On |
| Work | Work (complete partition) | Work, including the extra games and ST-00 | On |
| Media | Media | not in this image | Off |

The ECS image keeps its extra games and ST-00 on Work, so the two choices it does not have are greyed out once the image is recognised. Without Work the Extra Games list in AGS does nothing.

Each selected volume becomes a partition in **Partition layout** with its original name, the exact source size and no boot flag. Those rows are marked **AGS · fixed**: size, volume, filesystem and boot status are locked, and they take no extra files. Change what is imported in **AGS import**, not in the table. If the selection does not fit, the shortfall is shown; deselect content or raise the capacity. Disabling the import removes the partitions again.

Configurations saved before 1.3.0 are loaded with the import pending; check **AGS import** for conflicts before building. A manual **Work** volume clashes with an imported one and has to be renamed or removed.

## On the Amiga

Start AGS through **WHDLoad:AGS** (**AGS_Drive:AGS** with the ECS image), or from **Apps → Games** in the menu when ToolsDaemon is installed; the menu also starts iGame, which the ECS image does not have. **S:User-Startup** sets the assigns AGS needs (**AGS:**, **Scripts:**, **AGSOS:**, **WHD_Games:**, **WHD_Demos:**, plus **Emulators:**, **Premium:** and **ST-00:** for the optional volumes), so no script depends on fixed device numbers. With the ECS image the assigns are **AGS:**, **Scripts:**, **Admin:** and **WHDSaves:**, plus **Games:** and **ST-00:** when Work is imported, and **AGS_Drive:System** is added to **C:**, **Libs:**, **Devs:**, **L:** and **Fonts:**.

AGS runs in its portable mode and hides its boot and disk options. On a PiStorm it never runs the emulator commands; in an emulator it defaults the hardware setting to Amiberry. Nothing is written to **ENVARC:**, so a card tested in an emulator still boots as real hardware. The ECS image has no portable mode: its Boot Options stay in the list and do nothing on this card, and AGS always runs as real hardware.

Games start through the WHDLoad in **C:**, with or without the WHDLoad wrapper; the copies AGS brings along are removed. **S:WHDLoad.prefs** and **S:WHDLoad-Startup** stay as they are, except that the Quit Key entries of the ECS image replace **S:WHDLoad.prefs** with the AGS copy when picked.

With a VideoCore Workbench mode, AGS and its themes are set to VideoCore 640x256 in 256 colours, and the Themes list in AGS gets the entry **Use Native Screen**. It sets AGS and every theme back to the native PAL mode and is then replaced by **Use RTG Screen** for the way back. From a shell the same is done by **Execute AGS:Scripts/Themes_RTGtoAGA** and **Themes_AGAtoRTG**; restart AGS afterwards. A card built with a native Workbench mode gets the two scripts but no entries in the list. WHDLoad games keep their own screen modes. On an A600 this means AGS is on HDMI and the games are on the native output until the screen is switched.

Work applications are copied but not started automatically. **Emulators1:** and **Emulators2:** are not assigned. Missing emulator data, icons, slaves or Premium content are source issues, not import errors. In the ECS image three list entries need **PPShow** or **RNOPDF** from its own Workbench partition, which is not imported.
