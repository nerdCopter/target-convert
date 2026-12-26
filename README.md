# EmuFlight target conversion script

* This BASH script is a Work-In-Progress.  It downloads and processes target definitions from [Betaflight/config](https://github.com/betaflight/config) in attempt to convert to EmuFlight targets.  Although functional, it does not account for every combination and still requires human modification to resultant files.

#### Prerequisites:
* `sudo apt install grep gawk sed coreutils findutils wget git`

#### Clone the repo:
* `git clone https://github.com/nerdCopter/target-convert.git`

#### Make the script executable:
* `cd target-convert`
* `chmod +x ./convert.sh`

#### Parameters:
* This BASH script expects one required parameter and one optional parameter:
  * [targetName] — the Betaflight config target name (e.g. `TUNERCF405`). No vendor prefix needed.
  * [destination-folder] — optional POSIX path; defaults to `./` if omitted.
  * `-f`/`--force` — optional; overwrite an existing `[destination-folder]/[targetName]`. Without it the script aborts when that folder exists, so a hand-tuned target is never replaced.

#### Python edition:
* `convert.py` is a second implementation (Python 3, standard library only) with the same parameters and the same output definitions. Both tools are maintained: a behavior change lands in both in the same PR.
* Run it with `python3 -I convert.py [-f|--force] <targetName> [destination-folder]`. It needs `git` and network access (or a local `betaflight/config` checkout named in `TARGET_CONVERT_CONFIG_DIR`).
* Check that both tools agree: `python3 -I tests/parity.py <path to betaflight/config checkout> [targetName ...]`. Whitespace runs outside double-quoted strings and character literals are ignored; any other difference is an error. `python3 -I tests/golden.py <path to betaflight/config checkout>` compares `convert.py` output with stored files for six boards.

#### Examples:
* `./convert.sh TUNERCF405`
* `./convert.sh MAMBAF405_2022B ./`
* `./convert.sh TUNERCF405 ./temp`
* `./convert.sh SPEEDYBEE_F745_AIO ../EmuFlight/src/main/target/`

#### Outputs:
* Creates a target-folder in the format `TARGETNAME` containing `target.h`; EmuFlight picks the MCU group and driver sources from `target.h`, so no `target.mk` is written. `TIMER_PIN_MAPPING`, the named pin macros and the `*_DMA_OPT` values are copied verbatim from the reference `config.h`; no `target.c` is written.
* This folder also contains a sub-folder named `resources` which holds the downloaded `config.h` and `open-items.txt` (the list of defines to complete or verify by hand).

#### How to compile:
* Copy or move the new target folder to your EmuFlight's `./src/main/target/` folder.
* Review and modify `target.h` as needed in a text-editor.
* Compile and test the new target:
  * `make TARGETNAME`, where TARGETNAME is the new target name (folder name) that was created.
    * examples: `make TUNERCF405`, `make SPEEDYBEE_F745_AIO`.

#### Pull-Requests to EmuFlight:
* When making Pull-Requests to EmuFlight, do not include the `resources` sub-folder folder nor its contents. PR's should only include `TARGETNAME/target.h`.
* Remove all unnecessary comments from the target files.
* Do not copy a conversion over an existing target folder.
* `BOARD_NAME`/`MANUFACTURER_ID` in `target.h` drive live EF behavior (top-priority board-identity source, and the `USBD_PRODUCT_STRING` fallback when not explicitly set). If you hand-edit `USBD_PRODUCT_STRING` or `TARGET_MANUFACTURER_IDENTIFIER` after conversion, update `BOARD_NAME`/`MANUFACTURER_ID` to match, or the two will silently diverge.

#### Updating this script:
* Be sure to keep your clone updated:
  * `git checkout master ; git pull`
