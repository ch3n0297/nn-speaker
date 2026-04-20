# Repository Guidelines

## Project Structure & Module Organization

This repository has two main work areas:

* `firmware/`: PlatformIO ESP32 project. Main application code is in `firmware/src/`, third-party and local libraries live in `firmware/lib/`, and generated binaries land in `firmware/.pio/`.
* `model/`: wake-word training and export pipeline. Use `build_wake_word_assets_streaming.py` for the low-memory training flow; datasets, manifests, and trained artifacts live under `model/` and `model/run_wow_full_gpu/`.

Reference notes are kept in `ASSIGNMENT_NOTES.md` and `IMPLEMENTATION_REPORT.md`.

## Current Assignment Status

Assignment progress in this branch:

* wake word changed to `wow`
* LED state machine updated to match the assignment requirements
* low-memory GPU-capable training pipeline added in `model/build_wake_word_assets_streaming.py`
* trained model exported to `firmware/lib/neural_network/src/model.cc`
* `firmware.bin` builds successfully with PlatformIO

Current hardware status:

* firmware upload works
* runtime serial output is inconsistent/noisy depending on the `3-pin` programming connection
* wake-word loop is running, but live detection on the target board still needs microphone-path debugging

## Build, Test, and Development Commands

Use the project venv for Python and PlatformIO commands.

```bash
. .venv/bin/activate
python model/build_wake_word_assets_streaming.py --keyword wow --prepare-only
python model/build_wake_word_assets_streaming.py --keyword wow --train-only
PLATFORMIO_CORE_DIR=.platformio .venv/bin/pio run
PLATFORMIO_CORE_DIR=.platformio .venv/bin/pio run -t upload --upload-port /dev/ttyUSB0
python3 -m py_compile model/build_wake_word_assets_streaming.py
```

`--prepare-only` builds manifests, `--train-only` runs training/export, and `pio run` builds `firmware.bin`.

## Coding Style & Naming Conventions

* C++: 4-space indentation, braces on the next line, PascalCase class names, matching `.h/.cpp` filenames, and `m_` member prefixes.
* Python: 4-space indentation, snake_case for functions/files, constants in ALL_CAPS.
* Keep comments short and only where behavior is non-obvious.
* Prefer ASCII unless the file already uses Unicode.

## Testing Guidelines

There is no large automated test suite. Validate changes with:

* `pio run` for firmware build health
* `py_compile` for Python syntax
* on-device checks: serial logs, LED behavior, wake-word trigger, and upload/reboot flow

When touching wake-word logic, verify both score logging and real-device trigger behavior. Prefer the streaming training pipeline; the older all-in-memory approach can exhaust RAM and swap on 16 GB-class machines.

## Known Issues & Debug Notes

Known issues from this session:

* full in-memory dataset generation caused OOM and desktop freezes; use the streaming pipeline only
* TensorFlow GPU detection required CUDA/cuDNN packages in `.venv` plus NVIDIA library-path setup
* larger models can overflow ESP32 DRAM unless the exported weight array is `extern const`
* some TFLite exports introduced unsupported ops such as `SHAPE`; fixed-shape concrete-function export is required
* runtime logs on `/dev/ttyUSB0` can alternate between valid text and garbage depending on wiring state
* current board behavior suggests the model loop runs, but microphone input may still be misconfigured, too quiet, or routed incorrectly

## Commit & Pull Request Guidelines

Existing history uses short imperative summaries such as `support light control`, `port to Night Light board`, and occasional `fix:` prefixes. Follow that pattern:

* keep commits focused
* use present-tense, imperative subjects
* mention hardware/model impact in the body when relevant

PRs should include:

* selected wake word
* firmware/LED behavior changes
* training configuration and results
* build and hardware validation notes

## Hardware & Config Notes

Do not commit secrets or personal Wi-Fi credentials. Review `firmware/src/config.h` before flashing.

This board is not a typical auto-reset dev kit:

* flashing may require a temporary `3-pin` programming connection
* after upload, remove the `3-pin` header and power-cycle before runtime testing
* serial output can be noisy or unreadable while the `3-pin` header is attached

## Collaboration Workflow & Session Lessons

When collaborating with the user on hardware:

* pause after `pio run -t upload` and explicitly wait for the user to unplug the `3-pin` header and re-power the board
* do not assume BOOT/EN buttons exist or are easy to access; ask before relying on manual bootloader steps
* confirm each physical step with short checkpoints such as `可以燒錄` or `已重新上電`

Serial monitoring lessons from this repository:

* readable logs appeared only after the board was re-powered in normal runtime mode
* repeated gibberish on `/dev/ttyUSB0` usually meant the board was still in a programming-related state or the wiring path was wrong
* if logs are unreliable, switch to hardware-visible diagnostics such as LED changes or minimal runtime markers instead of verbose serial spam
* when resuming work, start by asking whether the board is in `flash mode` or `runtime mode`
* after each successful upload, stop and wait; do not continue debugging until the user confirms the `3-pin` header has been removed and the board has been re-powered
* if wake scores stay flat, debug the microphone/audio path before retraining again
