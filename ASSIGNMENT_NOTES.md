# Wake Word Assignment Notes

Selected wake word: `wow`

LED behavior:

* waiting for wake word: `OFF`
* wake word detected: `ON` immediately in `DetectWakeWordState`
* recording / uploading / intent handling: `ON`
* recognition finished or failed: `OFF` in `RecogniseCommandState::exitState()`

Model rebuild:

```bash
cd model
python build_wake_word_assets_streaming.py --keyword wow
```

Low-memory resumable flow:

```bash
cd model
python build_wake_word_assets_streaming.py --keyword wow --prepare-only
python build_wake_word_assets_streaming.py --keyword wow --train-only
```

GPU note:

* the streaming script uses GPU automatically when TensorFlow can see one on the host
* it enables GPU memory growth to avoid pre-allocating all VRAM
* use `--force-cpu` only for debugging or CPU-only runs

Firmware build:

```bash
cd firmware
pio run
```

PlatformIO output:

* firmware image: `.pio/build/esp-wrover-kit/firmware.bin`
