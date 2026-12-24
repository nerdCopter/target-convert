# AGENTS.md

## Project
`target-convert` converts Betaflight `config.h` board definitions into EmuFlight target files (`target.h`); timers, named pins and DMA options are copied verbatim from the reference config. See technical details below.

## Scope
Changes are limited to `convert.sh`, `convert.py`, `tests/` and the docs. Maintain `convert.sh` and `convert.py` together: a behavior change lands in both, and `tests/parity.py` must report no difference. Do not modify EmuFlight source directly.

## Technical Reference
@info/CONVERTER_DESIGN.md

## Testing
Run all five reference targets and ELRS board BETAFPVF4SX1280 (without `--force`, an existing target folder aborts the run) and verify output — no aborts, `TIMER_PIN_MAPPING` identical to the reference block, no `timerHardware`/`USED_TIMERS`/`TARGET_IO_PORT`/`notice` in the output:
```
./convert.sh --force FOXEERF722V4 ./test
./convert.sh --force TUNERCF405 ./test
./convert.sh --force TMOTORF7 ./test
./convert.sh --force PYRODRONEF7 ./test
./convert.sh --force SKYSTARSF405AIO ./test
./convert.sh --force BETAFPVF4SX1280 ./test
```

Then copy one output into an EmuFlight worktree and build it (`make <TARGET>`); a header that converts cleanly but does not build is a converter bug.
No output may contain `MISO`, `MOSI`, `BINDPLUG_PIN` or `target.mk`. `TARGET_BOARD_IDENTIFIER` appears only for the AT32F435, H730 and H750 groups.

Parity of the two tools (needs a local `betaflight/config` checkout; runs offline):
```
python3 -I tests/parity.py <path to betaflight/config checkout>
```
Golden files for `convert.py` (skipped when the checkout is another revision): `python3 -I tests/golden.py <path to betaflight/config checkout>`.
