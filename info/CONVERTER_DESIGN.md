# Converter Design Notes

## Source of truth: betaflight/config

`betaflight/config` groups boards by manufacturer: `configs/<MANUFACTURER_ID>/<TARGETNAME>/config.h`. Board names are unique across the whole repo, so the converter still only needs the bare board name as input — it resolves `<MANUFACTURER_ID>` itself before downloading:

1. `wget`s the repo's git tree (`https://api.github.com/repos/betaflight/config/git/trees/master?recursive=1`)
2. `grep`s the tree listing for `configs/<MFR>/<TARGETNAME>/config.h` to recover `<MFR>`
3. Downloads `https://github.com/betaflight/config/raw/master/configs/<MFR>/<TARGETNAME>/config.h`

Only `wget`/`grep` are used for this — both are already hard dependencies of `convert.sh`; no `gh`/`curl`/`jq` requirement is introduced.

The tree query is an unauthenticated GitHub REST API call, capped at 60 req/hr per IP — this limits back-to-back batch conversions to roughly that many per hour.

The old `betaflight/unified-targets` repo (`.config` files, `VEND-TARGETNAME` format) is no longer used, and is unrelated to the manufacturer directory above — that vendor prefix is resolved automatically, not supplied by the caller.

## Two implementations

`convert.sh` (bash) and `convert.py` (Python 3, standard library only) are both maintained and must write the same definitions. `tests/parity.py` runs both on the same config and compares `target.h`, `resources/config.h` and `resources/open-items.txt`. It collapses whitespace runs outside double-quoted strings and character literals, compares `resources/config.h` byte for byte and `open-items.txt` as a sorted list, and compares blank lines and string contents exactly. Both tools must also give the same exit status and abort message. A behavior change lands in both tools in the same change.

`convert.py` keeps the bash semantics on purpose (substring matches, first-field extraction, the order of writes), so that the comparison is exact. Its gyro driver, flash chip, unsupported `USE_` and MCU lists are data tables at the top of the file.

For offline runs `convert.py` reads a local `betaflight/config` checkout named in `TARGET_CONVERT_CONFIG_DIR`; `tests/parity.py` gives `convert.sh` a stub `wget` that serves the same checkout.

## Input format

```
./convert.sh [-f|--force] <TARGETNAME> [outputFolder]
```

- `TARGETNAME` = bare board name; must be unique in `betaflight/config/configs/` (enforced repo-wide by upstream)
- `outputFolder` = optional, defaults to `./`
- An existing `outputFolder/TARGETNAME` aborts the run unless `--force` is given
- Previously required `VEND-TARGETNAME` format (e.g. `TURC-TUNERCF405`) — no longer needed, and not to be confused with the `<MANUFACTURER_ID>` directory betaflight/config now uses internally

## MCU family routing

EmuFlight reads the MCU group from `FC_TARGET_MCU` in `target.h` (`make/targets.mk`), so the converter copies that define and writes no `target.mk`.
`common_defaults_post.h` sets `TARGET_BOARD_IDENTIFIER` for the STM32 F405, F411, F446, F7X2, F745, H743, H723 and H725 groups, so the converter writes none for them.
The AT32F435 groups, H730 and H750 have no default. The converter writes `A435` (AT32F435G and M), `S730` and `S750`, the Betaflight generic IDs, and for AT32F435G and M also `FLASH_PAGE_SIZE` (2K and 4K sectors).
The H750 has 128 KB of internal flash. An open item says the firmware must run from external flash (`FC_VMA_ADDRESS`, `CONFIG_IN_EXTERNAL_FLASH`).
Reference configs name the F722 `STM32F722`; EmuFlight's group is `STM32F7X2`, so the converter rewrites that value.
The converter accepts STM32F405, F411, F446, F7X2, F745, H723, H725, H730, H743, H750 and AT32F435G/M configs and aborts on any other MCU.

## Timers (TIMER_PIN_MAPPING)

EmuFlight resolves timer and channel at run time from `TIMER_PIN_MAPPING`; the converter does no timer lookup. Betaflight `config.h` contains:
```c
#define TIMER_PIN_MAPPING \
    TIMER_PIN_MAP(0, PA9,  1, -1) \
    TIMER_PIN_MAP(1, PA8,  1,  0)
```

Format: `TIMER_PIN_MAP(index, PIN, occurrence, dmaopt)`. `occurrence` indexes all timer options of that pin on the MCU, not a channel number.

The converter copies into `target.h`:
1. The whole `TIMER_PIN_MAPPING` block, unchanged (`dmaopt` values including `-1`, row comments, continuation lines).
2. The named pin macros the reference defines: `MOTORn_PIN`, `SERVOn_PIN`, `RX_PWMn_PIN`, `RX_PPM_PIN`, `LED_STRIP_PIN`, `TRANSPONDER_PIN`, `CAMERA_CONTROL_PIN`, `GYRO_n_CLKIN_PIN` (a `TIMER_PIN_MAP` row may name it).
3. `TIMUPn_DMA_OPT`, `ADCn_DMA_OPT`, `SPIn_TX_DMA_OPT` and `SPIn_RX_DMA_OPT`.

It writes no `timerHardware[]`, `target.c`, `USED_TIMERS`, `USABLE_TIMER_CHANNEL_COUNT` or `TARGET_IO_PORTx`. EmuFlight master raises `#error` for a positive `USABLE_TIMER_CHANNEL_COUNT` and defaults every port mask to `0xffff`. The reference `dmaopt` values win, including any DMA stream collision they carry.

## SD card over SDIO

For an SDIO config the converter writes `USE_SDCARD_SDIO` and copies the reference `SDIO_CK_PIN`, `SDIO_CMD_PIN`, `SDIO_D0_PIN` to `SDIO_D3_PIN`, `SDIO_DEVICE`, `SDIO_USE_4BIT` and `SDIO_CLOCK_DIV` verbatim. EmuFlight reads them in `src/main/pg/sdio.c` and `src/main/drivers/sdio_h7xx.c`; without them the SDIO pins default to `NONE`.

## GYRO SPI naming

EmuFlight uses:
- `GYRO_1_SPI_BUS` / `GYRO_2_SPI_BUS` (not `_SPI_INSTANCE`)
- `SPIDEV_1` through `SPIDEV_4` (not `SPI1` through `SPI4`)

Betaflight config.h uses `GYRO_1_SPI_INSTANCE` and `SPI1`. The converter translates automatically via `sed`.

BMI160 (`USE_ACCGYRO_BMI160`): the converter writes `BMI160_CS_PIN`, `BMI160_SPI_BUS`, `BMI160_INT_EXTI` (from `GYRO_1_EXTI_PIN`), `USE_SPI_GYRO`, `USE_MPU_DATA_READY_SIGNAL` and the alignments. `BMI160_SPI_DIVISOR` is written as 16, the value of the EmuFlight BMI160 targets; the reference config has no such value, so verify it on the board.

## SPI pin naming

Betaflight config.h uses `SPIn_SDI_PIN` / `SPIn_SDO_PIN` (MISO/MOSI in newer naming).
EmuFlight uses the same `SPIn_SDI_PIN` / `SPIn_SDO_PIN` names; the converter copies them.

## Output files

| File | Description |
|------|-------------|
| `TARGETNAME/target.h` | All `#define` pin/feature definitions |
| `TARGETNAME/resources/config.h` | Downloaded Betaflight config (reference) |
| `TARGETNAME/resources/open-items.txt` | Defines to complete or verify by hand (written only when non-empty) |

## Known limitations / manual review required

- Dual-gyro targets: GYRO_1/GYRO_2 pin assignments may need validation; quad-gyro targets (e.g. STELLARH7DEV) require post-convert manual reduction to the one EmuFlight-supported gyro
- DMA options are copied from the reference; check each DMA stream for collisions after conversion
- SPI RX ExpressLRS: the converter renames the reset and busy pins to `RX_EXPRESSLRS_SPI_RESET_PIN` / `RX_EXPRESSLRS_SPI_BUSY_PIN`, copies `RX_EXPRESSLRS_TIMER_INSTANCE` and drops the bare `RX_SPI_CS/EXTI/BIND/LED` names. An open item reminds you to map one pin of the receiver timer so its clock is enabled.
- SPI RX FrSky and FlySky: partially automated, manual completion needed
- A forced run deletes a stale `target.mk` in the output folder.
- A pad shared by a chip select, interrupt, ADC, beeper, reset or busy define and another role is listed as an open item; verify it against the board before keeping it (the reference config can carry a wrong pin)
- VTX RTC6705: skipped entirely, add manually if needed
- GPS: skipped
- Some rare peripheral combinations not accounted for
- Read `resources/open-items.txt` for items needing manual attention; target files carry no `notice` comments
- `DEFAULT_FEATURES` is copied from the reference only; EmuFlight already adds OSD, telemetry and airmode

## EmuFlight master build compatibility

A build of converted boards on EmuFlight master fixed these rules. Both tools follow them.
- I2C pins are written as `I2Cn_SCL_PIN` and `I2Cn_SDA_PIN`, the names EmuFlight reads. `USE_I2C` is written only when the reference defines I2C pins.
- A value comes from the first active `#define` of its name. A different value on a later line becomes an open item.
- A pin, align or SPI instance define whose value is a name (`SPI1_NSS_PIN`, `PERIPH_12V_EN`) gets the reference's define of that name, up to three levels.
- `USE_SPI_DEVICE_n` and `USE_I2C_DEVICE_n` need an active `#define SPIn_` or `I2Cn_` in the reference; a name in a comment does not count.
- `USE_OCTOSPI` defines are commented out: EmuFlight has no generic OctoSPI support.
- Each SPI barometer driver gets its own `<driver>_CS_PIN` and `<driver>_SPI_INSTANCE`.
- Open items name gaps the reference leaves: `USE_DUAL_GYRO` without `GYRO_2_SPI_BUS`, `USE_RX_SPI` without `RX_SPI_CS_PIN`, `USE_MAG_SPI_AK8963` without `AK8963_CS_PIN` or `AK8963_SPI_INSTANCE`, an I2C name without I2C pins.
