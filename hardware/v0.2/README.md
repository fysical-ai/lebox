# LeBox v0.2 hardware

The print files for LeBox v0.2, the design that was built and that all results so far were run on.

![CAD render of the assembled LeBox v0.2 in the print colours](LeBox_assembled.png)

## What is here

| Path | What |
|---|---|
| [`print/`](print/) | 26 STL files (33 parts), each already turned the way it should print |
| [`print/print_list.csv`](print/print_list.csv) | the table below as a CSV: quantity, colour, orientation, supports, size, volume |
| [`LICENSE-BusyBox-MIT.txt`](LICENSE-BusyBox-MIT.txt) | licence text of Microsoft BusyBox, which the frame and tiles derive from |

Not here yet: the STEP files and the CAD scripts, a list of the bought parts (servos, adapter board, screws), assembly instructions, and the XY-R stage, which is designed and not yet built.

## Status

- One box has been printed from exactly these files (by a print service, 0.2 mm layers), assembled and run. See [the first-box results](../../docs/results/2026-11-29-first-box.md).
- Known fault: the plunger rod sticks when it is pushed or pulled off-axis. It slides on stacked print layers and on sharp printed edges at both ends of its bore. Sanding the rod smooth helps and does not cure it. A fix is planned for v0.3; these files do not have it.
- The fits (0.15 mm per side on sliding parts) were set from one test print on one machine. Another printer may need them adjusted.

## Printing

- Each file name ends with the quantity and the colour: `name__4x__grey.stl` means print four, in grey.
- Keep the orientation as supplied: the face on the bed is at the bottom of the file.
- Do not scale the parts.
- Supports only where the table says so.
- Parts marked "functional" carry load (gears, levers, feet): give them more walls or infill than a display part.
- The four tiles have markings cut 0.6 mm deep into the face that lies on the bed, so a clean first layer matters on those.
- The colours are a suggestion, apart from what the task wording relies on: the standard instructions speak of the blue valve, the red plunger and the white slider. Parts marked hidden can be any colour.

In all: 1859 cm3 of solid volume. Largest part: 200 x 53 x 75 mm.

### By colour

| Colour | Files | Parts | Volume (cm3) |
|---|---|---|---|
| grey | 16 | 20 | 1658 |
| dark-grey | 2 | 5 | 135 |
| black | 2 | 2 | 20 |
| blue | 1 | 1 | 10 |
| red | 2 | 2 | 13 |
| white | 2 | 2 | 6 |
| yellow | 1 | 1 | 18 |
| total | 26 | 33 | 1859 |

### All files

| File | Qty | Colour | Seen | Orientation as supplied | Supports | Size (mm) | Volume each (cm3) | Note |
|---|---|---|---|---|---|---|---|---|
| [`switch_tile__1x__grey.stl`](print/switch_tile__1x__grey.stl) | 1 | grey | seen | faceplate down | none expected | 111 x 111 x 71 | 141.6 |  |
| [`dial_tile__1x__grey.stl`](print/dial_tile__1x__grey.stl) | 1 | grey | seen | faceplate down | none expected | 111 x 111 x 71 | 147.0 |  |
| [`plunger_tile__1x__grey.stl`](print/plunger_tile__1x__grey.stl) | 1 | grey | seen | faceplate down | none expected | 111 x 111 x 71 | 152.0 |  |
| [`slider_tile__1x__grey.stl`](print/slider_tile__1x__grey.stl) | 1 | grey | seen | faceplate down | none expected | 111 x 111 x 71 | 148.1 |  |
| [`frame_rear_rail_lebox__1x__grey.stl`](print/frame_rear_rail_lebox__1x__grey.stl) | 1 | grey | seen | top edge down | where the slicer needs them (as for the BusyBox original) | 200 x 16 x 75 | 152.1 |  |
| [`frame_front_rail_lebox__1x__grey.stl`](print/frame_front_rail_lebox__1x__grey.stl) | 1 | grey | seen | top edge down | where the slicer needs them (as for the BusyBox original) | 200 x 16 x 75 | 155.1 |  |
| [`frame_side_lebox__2x__grey.stl`](print/frame_side_lebox__2x__grey.stl) | 2 | grey | seen | top edge down | where the slicer needs them (as for the BusyBox original) | 200 x 53 x 75 | 225.4 | left and right side are the same part |
| [`frame_base_tray_busybox__4x__grey.stl`](print/frame_base_tray_busybox__4x__grey.stl) | 4 | grey | seen | floor on the bed, as supplied | none | 100 x 100 x 14 | 52.4 | Microsoft BusyBox Box_Bottom, unchanged |
| [`plunger_collar__1x__grey.stl`](print/plunger_collar__1x__grey.stl) | 1 | grey | seen | top face down, spigot up | none | 30 x 30 x 5 | 1.5 |  |
| [`switch_servo_cassette__1x__grey.stl`](print/switch_servo_cassette__1x__grey.stl) | 1 | grey | hidden | drive-side open end on the bed | none expected (the screw strip bridges 25 mm at the top) | 60 x 54 x 32 | 20.0 |  |
| [`dial_servo_cup__1x__grey.stl`](print/dial_servo_cup__1x__grey.stl) | 1 | grey | hidden | mouth (flange) on the bed | none expected (rear plate bridges 25 mm) | 57 x 51 x 31 | 17.6 |  |
| [`plunger_servo_cassette__1x__grey.stl`](print/plunger_servo_cassette__1x__grey.stl) | 1 | grey | hidden | rear plate on the bed | none expected | 60 x 37 x 55 | 25.7 |  |
| [`slider_servo_cassette__1x__grey.stl`](print/slider_servo_cassette__1x__grey.stl) | 1 | grey | hidden | rear plate on the bed | none expected | 55 x 54 x 33 | 21.6 |  |
| [`slider_sector_gear__1x__grey.stl`](print/slider_sector_gear__1x__grey.stl) | 1 | grey | hidden | flat, screw pocket up | none | 50 x 50 x 7 | 8.3 | functional part: extra walls / infill |
| [`plunger_sector_gear__1x__grey.stl`](print/plunger_sector_gear__1x__grey.stl) | 1 | grey | hidden | flat, screw pocket up | none | 49 x 30 x 6 | 4.8 | functional part: extra walls / infill |
| [`dial_hub__1x__grey.stl`](print/dial_hub__1x__grey.stl) | 1 | grey | hidden | top face down | none (3 mm floor bridges 20 mm) | 35 x 24 x 10 | 2.3 | functional part: extra walls / infill |
| [`mount_foot__4x__dark-grey.stl`](print/mount_foot__4x__dark-grey.stl) | 4 | dark-grey | seen | plate on the bed | yes, two small ones under the pegs | 90 x 41 x 18 | 19.8 | functional part: extra walls / infill |
| [`mount_tie_bar__1x__dark-grey.stl`](print/mount_tie_bar__1x__dark-grey.stl) | 1 | dark-grey | seen | flat, pegs and ribs up | none | 132 x 112 x 20 | 56.0 | functional part: extra walls / infill |
| [`switch_handle__1x__black.stl`](print/switch_handle__1x__black.stl) | 1 | black | seen | lying on its side | yes, under the arms and crossbar (5.4 mm) | 85 x 46 x 23 | 13.5 | functional part: extra walls / infill |
| [`plunger_knob_neck__1x__black.stl`](print/plunger_knob_neck__1x__black.stl) | 1 | black | seen | flange down | none expected (the top flare overhangs 53 degrees) | 30 x 30 x 24 | 6.6 | functional part: extra walls / infill |
| [`dial_valve_handle__1x__blue.stl`](print/dial_valve_handle__1x__blue.stl) | 1 | blue | seen | top face down | yes, under the round boss | 50 x 30 x 25 | 9.5 | functional part: extra walls / infill |
| [`plunger_knob_head__1x__red.stl`](print/plunger_knob_head__1x__red.stl) | 1 | red | seen | dome up, standing on its stem | yes, under the head (16 mm) | 41 x 41 x 28 | 12.2 | functional part: extra walls / infill |
| [`plunger_knob_plug__1x__red.stl`](print/plunger_knob_plug__1x__red.stl) | 1 | red | seen | upright | none | 6 x 6 x 23 | 0.7 |  |
| [`slider_cap__1x__white.stl`](print/slider_cap__1x__white.stl) | 1 | white | seen | as it sits on the tile, skirt down | none (the stem pocket bridges 4 mm) | 20 x 16 x 16 | 2.7 |  |
| [`slider_carriage__1x__white.stl`](print/slider_carriage__1x__white.stl) | 1 | white | mostly hidden | lying on a long side, rack teeth upright | yes, a 2 mm pad under the stem | 56 x 23 x 8 | 3.2 | functional part: extra walls / infill |
| [`plunger_rod__1x__yellow.stl`](print/plunger_rod__1x__yellow.stl) | 1 | yellow | top 20 mm seen | lying on its side, rack teeth upright | yes, under the round along its length | 67 x 20 x 20 | 17.9 | functional part: extra walls / infill |

## Licence

MIT, as the rest of this repository. The base tray is Microsoft BusyBox's `Box_Bottom`, unchanged; the frame parts and tiles are derived from BusyBox (MIT, text in [`LICENSE-BusyBox-MIT.txt`](LICENSE-BusyBox-MIT.txt)).
