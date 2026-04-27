#!/usr/bin/env python3

import argparse
import json
import math
import os
import shutil
import sys
import tarfile
import urllib.request
from collections import Counter
from functools import lru_cache
from pathlib import Path

def gather_cuda_library_dirs():
    lib_dirs = []
    for search_root in sys.path:
        if not search_root:
            continue
        nvidia_root = Path(search_root) / "nvidia"
        if not nvidia_root.is_dir():
            continue
        for lib_dir in sorted(nvidia_root.glob("*/lib")):
            if lib_dir.is_dir():
                lib_dirs.append(str(lib_dir))
    return lib_dirs


def prepare_cuda_library_path():
    lib_dirs = gather_cuda_library_dirs()
    if not lib_dirs:
        return
    existing = os.environ.get("LD_LIBRARY_PATH", "")
    existing_parts = [part for part in existing.split(":") if part]
    ordered_parts = []
    for part in lib_dirs + existing_parts:
        if part not in ordered_parts:
            ordered_parts.append(part)
    desired = ":".join(ordered_parts)

    if os.environ.get("WAKE_WORD_CUDA_READY") == "1":
        os.environ["LD_LIBRARY_PATH"] = desired
        return

    if desired == existing:
        return

    env = os.environ.copy()
    env["LD_LIBRARY_PATH"] = desired
    env["WAKE_WORD_CUDA_READY"] = "1"
    os.execvpe(sys.executable, [sys.executable] + sys.argv, env)


if __name__ == "__main__":
    prepare_cuda_library_path()

import numpy as np
import tensorflow as tf
from scipy.io import wavfile
from tensorflow import keras
from tensorflow.keras import regularizers
from tensorflow.keras.layers import Conv2D, Dense, Dropout, Flatten, MaxPooling2D
from tensorflow.keras.models import Sequential
from tensorflow.python.ops import gen_audio_ops as audio_ops
from tqdm import tqdm

from wake_word_config import (
    DEFAULT_BACKGROUND_RANDOM_SECTIONS,
    DEFAULT_BATCH_SIZE,
    DEFAULT_EPOCHS,
    DEFAULT_FINETUNE_EPOCHS,
    DEFAULT_FIRMWARE_MODEL_CC,
    DEFAULT_POSITIVE_REPEAT,
    DEFAULT_SPEECH_DATA_DIR,
    DEFAULT_TARGET_KEYWORD,
    EXPECTED_SAMPLES,
    MINIMUM_VOICE_LENGTH,
    MODEL_DIR,
    NOISE_FLOOR,
    POOLING_SIZE,
    STEP_SIZE,
    TEST_SPLIT,
    TRAIN_SPLIT,
    VALIDATION_SPLIT,
    WINDOW_SIZE,
    WORDS,
)

DATASET_URL = "https://storage.googleapis.com/download.tensorflow.org/data/speech_commands_v0.02.tar.gz"
BACKGROUND_LABEL = WORDS.index("_background")
SPECTROGRAM_SHAPE = (99, 43, 1)
DEFAULT_REPRESENTATIVE_SAMPLES = 256

FIRMWARE_AUDIO_LENGTH = 16000
FIRMWARE_WINDOW_SIZE = 320
FIRMWARE_STEP_SIZE = 160
FIRMWARE_POOLING_SIZE = 6
FIRMWARE_FFT_SIZE = 512
FIRMWARE_ENERGY_SIZE = 257
FIRMWARE_POOLED_SIZE = 43
FIRMWARE_NUM_FRAMES = 99
FIRMWARE_EPSILON = 1e-6


def _firmware_hann_window(n=FIRMWARE_WINDOW_SIZE):
    i = np.arange(n, dtype=np.float32)
    return (0.5 - 0.5 * np.cos(2.0 * np.pi * (i + 0.5) / n)).astype(np.float32)


_FIRMWARE_WINDOW = _firmware_hann_window()


def _firmware_normalize_audio(audio_int16):
    audio = np.asarray(audio_int16, dtype=np.float32)
    mean = audio.mean()
    shifted = audio - mean
    abs_max = np.max(np.abs(shifted))
    if abs_max > 0.0:
        return (shifted / abs_max).astype(np.float32)
    return shifted.astype(np.float32)


def _firmware_pool_and_log(energy):
    pooled = np.zeros(FIRMWARE_POOLED_SIZE, dtype=np.float32)
    for out_idx, start in enumerate(range(0, FIRMWARE_ENERGY_SIZE, FIRMWARE_POOLING_SIZE)):
        end = min(start + FIRMWARE_POOLING_SIZE, FIRMWARE_ENERGY_SIZE)
        pooled[out_idx] = energy[start:end].sum() / FIRMWARE_POOLING_SIZE
    return np.log10(pooled + FIRMWARE_EPSILON).astype(np.float32)


def firmware_get_spectrogram(audio_int16):
    audio = _firmware_normalize_audio(audio_int16)
    assert audio.shape[0] == FIRMWARE_AUDIO_LENGTH

    spec = np.zeros((FIRMWARE_NUM_FRAMES, FIRMWARE_POOLED_SIZE), dtype=np.float32)
    for frame_idx, start in enumerate(range(0,
                                            FIRMWARE_AUDIO_LENGTH - FIRMWARE_WINDOW_SIZE + 1,
                                            FIRMWARE_STEP_SIZE)):
        window = audio[start:start + FIRMWARE_WINDOW_SIZE] * _FIRMWARE_WINDOW
        padded = np.zeros(FIRMWARE_FFT_SIZE, dtype=np.float32)
        padded[:FIRMWARE_WINDOW_SIZE] = window
        fft = np.fft.rfft(padded)
        energy = (fft.real * fft.real + fft.imag * fft.imag).astype(np.float32)
        spec[frame_idx] = _firmware_pool_and_log(energy)

    return spec[..., np.newaxis]


def parse_args():
    parser = argparse.ArgumentParser(description="Low-memory wake-word builder with optional GPU training")
    parser.add_argument("--keyword", default=DEFAULT_TARGET_KEYWORD, help="Target wake word from the speech commands dataset")
    parser.add_argument("--speech-data-dir", type=Path, default=DEFAULT_SPEECH_DATA_DIR, help="Directory containing the extracted speech commands dataset")
    parser.add_argument("--positive-repeat", type=int, default=DEFAULT_POSITIVE_REPEAT, help="How many augmented copies to create for the target keyword")
    parser.add_argument("--background-random-sections", type=int, default=DEFAULT_BACKGROUND_RANDOM_SECTIONS, help="Random 1s negative sections per background noise file")
    parser.add_argument("--batch-size", type=int, default=DEFAULT_BATCH_SIZE)
    parser.add_argument("--epochs", type=int, default=DEFAULT_EPOCHS)
    parser.add_argument("--finetune-epochs", type=int, default=DEFAULT_FINETUNE_EPOCHS)
    parser.add_argument("--learning-rate", type=float, default=1e-3)
    parser.add_argument("--dropout", type=float, default=0.2)
    parser.add_argument("--conv-filters", type=int, default=4)
    parser.add_argument("--dense-units", type=int, default=40)
    parser.add_argument("--decision-threshold", type=float, default=0.95)
    parser.add_argument("--early-stopping-patience", type=int, default=3)
    parser.add_argument("--reduce-lr-patience", type=int, default=2)
    parser.add_argument("--reduce-lr-factor", type=float, default=0.5)
    parser.add_argument("--min-delta", type=float, default=0.001)
    parser.add_argument("--seed", type=int, default=1337)
    parser.add_argument("--max-files-per-word", type=int, default=0, help="Optional cap per foreground word for faster experiments")
    parser.add_argument("--output-dir", type=Path, default=MODEL_DIR, help="Directory for manifests/model/tflite outputs")
    parser.add_argument("--firmware-model-cc", type=Path, default=DEFAULT_FIRMWARE_MODEL_CC, help="Path to firmware/lib/neural_network/src/model.cc")
    parser.add_argument("--skip-download", action="store_true", help="Fail instead of downloading the dataset when speech_data is missing")
    parser.add_argument("--prepare-only", action="store_true", help="Generate manifest files only, then stop before training")
    parser.add_argument("--train-only", action="store_true", help="Skip manifest generation and train/export from existing manifests")
    parser.add_argument("--export-only", action="store_true", help="Reuse an existing fully_trained.keras model and only export TFLite/model.cc")
    parser.add_argument("--force-cpu", action="store_true", help="Hide GPUs from TensorFlow and force CPU execution")
    parser.add_argument("--representative-samples", type=int, default=DEFAULT_REPRESENTATIVE_SAMPLES, help="How many samples to use for TFLite calibration")
    return parser.parse_args()


def ensure_keyword(keyword):
    if keyword not in WORDS or keyword.startswith("_"):
        foreground = ", ".join(word for word in WORDS if "_" not in word)
        raise ValueError(f"Keyword '{keyword}' must be one of: {foreground}")


def ensure_dataset(speech_data_dir: Path, skip_download: bool):
    if (speech_data_dir / "backward").exists():
        return
    if skip_download:
        raise FileNotFoundError(f"Missing speech commands dataset at {speech_data_dir}")

    speech_data_dir.mkdir(parents=True, exist_ok=True)
    archive_path = speech_data_dir.parent / "speech_commands_v0.02.tar.gz"
    print(f"Downloading speech commands dataset to {archive_path}")
    urllib.request.urlretrieve(DATASET_URL, archive_path)
    print(f"Extracting dataset into {speech_data_dir}")
    with tarfile.open(archive_path, "r:gz") as archive:
        archive.extractall(speech_data_dir)


def configure_runtime(force_cpu: bool):
    if force_cpu:
        tf.config.set_visible_devices([], "GPU")
        print("TensorFlow runtime: CPU only")
        return []

    gpus = tf.config.list_physical_devices("GPU")
    for gpu in gpus:
        try:
            tf.config.experimental.set_memory_growth(gpu, True)
        except RuntimeError:
            pass

    if gpus:
        print("TensorFlow visible GPUs:")
        for gpu in gpus:
            print(f"  - {gpu}")
    else:
        print("TensorFlow visible GPUs: none")
    return gpus


def manifest_path(output_dir: Path, split_name: str) -> Path:
    return output_dir / f"{split_name}_manifest.jsonl"


def summary_path(output_dir: Path) -> Path:
    return output_dir / "manifest_summary.json"


def metadata_path(output_dir: Path) -> Path:
    return output_dir / "wake_word_build_metadata.json"


@lru_cache(maxsize=2048)
def load_wav_cached(file_path: str):
    sample_rate, audio = wavfile.read(file_path)
    if sample_rate != EXPECTED_SAMPLES:
        raise ValueError(f"{file_path} has sample rate {sample_rate}, expected {EXPECTED_SAMPLES}")
    if audio.ndim > 1:
        audio = audio[:, 0]
    original_dtype = audio.dtype
    audio = audio.astype(np.float32)
    if np.issubdtype(original_dtype, np.integer):
        audio = audio / np.iinfo(original_dtype).max
    return np.reshape(audio, (-1,))


def normalize_audio(audio):
    audio = np.asarray(audio, dtype=np.float32)
    audio = audio - np.mean(audio)
    max_value = np.max(np.abs(audio))
    if max_value > 0:
        audio = audio / max_value
    return audio


def get_voice_position(audio):
    normalized = normalize_audio(audio)
    indices = np.flatnonzero(np.abs(normalized) > NOISE_FLOOR)
    if len(indices) == 0:
        return 0, 0
    return int(indices[0]), int(indices[-1]) + 1


def is_valid_file(file_path: Path):
    audio = load_wav_cached(str(file_path))
    if len(audio) != EXPECTED_SAMPLES:
        return False
    voice_start, voice_end = get_voice_position(audio)
    return (voice_end - voice_start) >= MINIMUM_VOICE_LENGTH


def get_spectrogram(audio):
    audio = np.asarray(audio).reshape(-1)
    if audio.shape[0] != EXPECTED_SAMPLES:
        raise ValueError(f"expected {EXPECTED_SAMPLES} samples, got {audio.shape[0]}")
    return firmware_get_spectrogram(audio)


def split_counts(total):
    train_size = int(TRAIN_SPLIT * total)
    validation_size = int(VALIDATION_SPLIT * total)
    test_size = max(total - train_size - validation_size, 0)
    return train_size, validation_size, test_size


def build_foreground_manifests(args):
    rng = np.random.default_rng(args.seed)
    manifests = {"train": [], "validate": [], "test": []}

    for word in tqdm([item for item in WORDS if "_" not in item], desc="Foreground words"):
        files = [path for path in sorted((args.speech_data_dir / word).glob("*.wav")) if is_valid_file(path)]
        if args.max_files_per_word and word != args.keyword:
            files = files[: args.max_files_per_word]
        rng.shuffle(files)

        train_size, validation_size, _ = split_counts(len(files))
        split_files = {
            "train": files[:train_size],
            "validate": files[train_size : train_size + validation_size],
            "test": files[train_size + validation_size :],
        }

        repeat = args.positive_repeat if word == args.keyword else 1
        label = WORDS.index(word)

        for split_name, paths in split_files.items():
            entries = manifests[split_name]
            for file_path in tqdm(paths, desc=f"manifest:{split_name}:{word}", leave=False):
                for _ in range(repeat):
                    entries.append(
                        {
                            "kind": "foreground",
                            "path": str(file_path),
                            "label": label,
                            "seed": int(rng.integers(0, 2**31 - 1)),
                        }
                    )
    return manifests


def build_background_manifests(args, manifests):
    rng = np.random.default_rng(args.seed + 1)
    background_files = sorted((args.speech_data_dir / "_background_noise_").glob("*.wav"))
    if not background_files:
        raise FileNotFoundError(f"No background noise wav files found in {args.speech_data_dir / '_background_noise_'}")

    background_entries = []
    for file_path in tqdm(background_files, desc="Background negatives"):
        clip = load_wav_cached(str(file_path))
        for start in range(0, len(clip) - EXPECTED_SAMPLES, 8000):
            background_entries.append(
                {
                    "kind": "background_fixed",
                    "path": str(file_path),
                    "label": BACKGROUND_LABEL,
                    "start": int(start),
                    "seed": int(rng.integers(0, 2**31 - 1)),
                }
            )
        for _ in range(args.background_random_sections):
            background_entries.append(
                {
                    "kind": "background_random",
                    "path": str(file_path),
                    "label": BACKGROUND_LABEL,
                    "start": -1,
                    "seed": int(rng.integers(0, 2**31 - 1)),
                }
            )

    rng.shuffle(background_entries)
    train_size, validation_size, _ = split_counts(len(background_entries))
    manifests["train"].extend(background_entries[:train_size])
    manifests["validate"].extend(background_entries[train_size : train_size + validation_size])
    manifests["test"].extend(background_entries[train_size + validation_size :])


def write_manifest(entries, path: Path):
    with path.open("w", encoding="utf-8") as handle:
        for entry in entries:
            handle.write(json.dumps(entry, ensure_ascii=True))
            handle.write("\n")


def read_manifest(path: Path):
    if not path.exists():
        raise FileNotFoundError(path)
    with path.open("r", encoding="utf-8") as handle:
        return [json.loads(line) for line in handle if line.strip()]


def manifest_summary(manifests):
    result = {}
    for split_name, entries in manifests.items():
        counts = Counter(entry["label"] for entry in entries)
        result[split_name] = {WORDS[index]: counts[index] for index in sorted(counts)}
    return result


def save_manifests(output_dir: Path, manifests):
    output_dir.mkdir(parents=True, exist_ok=True)
    for split_name, entries in manifests.items():
        write_manifest(entries, manifest_path(output_dir, split_name))
    summary = manifest_summary(manifests)
    summary_path(output_dir).write_text(json.dumps(summary, indent=2), encoding="utf-8")
    return summary


def load_manifests(output_dir: Path):
    manifests = {}
    for split_name in ("train", "validate", "test"):
        manifests[split_name] = read_manifest(manifest_path(output_dir, split_name))
    return manifests


class BackgroundClipCache(dict):
    def __init__(self, speech_data_dir: Path):
        super().__init__()
        background_files = sorted((speech_data_dir / "_background_noise_").glob("*.wav"))
        self.keys_list = [str(path) for path in background_files]
        for path in background_files:
            self[str(path)] = load_wav_cached(str(path))


def sample_background_clip(background_clips, file_path: str, rng, fixed_start: int):
    clip = background_clips[file_path]
    if fixed_start >= 0:
        section = clip[fixed_start : fixed_start + EXPECTED_SAMPLES]
    else:
        start = int(rng.integers(0, len(clip) - EXPECTED_SAMPLES + 1))
        section = clip[start : start + EXPECTED_SAMPLES]
    return normalize_audio(section)


def build_example(entry, background_clips):
    rng = np.random.default_rng(entry["seed"])

    if entry["kind"] == "foreground":
        audio = np.array(load_wav_cached(entry["path"]), copy=True)
        voice_start, voice_end = get_voice_position(audio)
        if voice_end > voice_start:
            end_gap = len(audio) - voice_end
            random_offset = int(rng.integers(0, voice_start + end_gap + 1))
            audio = np.roll(audio, -random_offset + end_gap)
        audio = normalize_audio(audio)
        background_path = background_clips.keys_list[int(rng.integers(0, len(background_clips.keys_list)))]
        background = sample_background_clip(background_clips, background_path, rng, -1)
        audio = audio + float(rng.uniform(0.0, 0.1)) * background
        label = entry["label"]
    else:
        audio = sample_background_clip(background_clips, entry["path"], rng, entry["start"])
        label = entry["label"]

    return get_spectrogram(audio), label


class WakeWordSequence(keras.utils.Sequence):
    def __init__(self, entries, keyword_index, batch_size, background_clips, shuffle, seed):
        super().__init__()
        self.entries = entries
        self.keyword_index = keyword_index
        self.batch_size = batch_size
        self.background_clips = background_clips
        self.shuffle = shuffle
        self.seed = seed
        self.epoch = 0
        self.indexes = np.arange(len(entries))
        if self.shuffle:
            self._shuffle()

    def __len__(self):
        return math.ceil(len(self.entries) / self.batch_size)

    def __getitem__(self, batch_index):
        start = batch_index * self.batch_size
        end = min(start + self.batch_size, len(self.indexes))
        batch_ids = self.indexes[start:end]
        x_batch = np.empty((len(batch_ids),) + SPECTROGRAM_SHAPE, dtype=np.float32)
        y_batch = np.empty((len(batch_ids),), dtype=np.float32)

        for position, entry_index in enumerate(batch_ids):
            entry = dict(self.entries[int(entry_index)])
            if self.shuffle:
                entry["seed"] = int(entry["seed"]) + self.epoch
            spectrogram, label = build_example(entry, self.background_clips)
            x_batch[position] = spectrogram
            y_batch[position] = 1.0 if label == self.keyword_index else 0.0
        return x_batch, y_batch

    def on_epoch_end(self):
        if self.shuffle:
            self.epoch += 1
            self._shuffle()

    def _shuffle(self):
        rng = np.random.default_rng(self.seed + self.epoch)
        rng.shuffle(self.indexes)


def create_model(args):
    model = Sequential(
        [
            keras.Input(shape=SPECTROGRAM_SHAPE),
            Conv2D(
                args.conv_filters,
                3,
                padding="same",
                activation="relu",
                kernel_regularizer=regularizers.l2(0.001),
                name="conv_layer1",
            ),
            MaxPooling2D(name="max_pooling1", pool_size=(2, 2)),
            Conv2D(
                args.conv_filters,
                3,
                padding="same",
                activation="relu",
                kernel_regularizer=regularizers.l2(0.001),
                name="conv_layer2",
            ),
            MaxPooling2D(name="max_pooling2", pool_size=(2, 2)),
            Flatten(),
            Dropout(args.dropout),
            Dense(
                args.dense_units,
                activation="relu",
                kernel_regularizer=regularizers.l2(0.001),
                name="hidden_layer1",
            ),
            Dense(
                1,
                activation="sigmoid",
                kernel_regularizer=regularizers.l2(0.001),
                name="output",
            ),
        ]
    )
    model.compile(
        optimizer=keras.optimizers.Adam(learning_rate=args.learning_rate),
        loss=tf.keras.losses.BinaryCrossentropy(),
        metrics=[
            keras.metrics.BinaryAccuracy(name="accuracy", threshold=0.5),
            keras.metrics.BinaryAccuracy(name="firmware_accuracy", threshold=args.decision_threshold),
            keras.metrics.Precision(name="firmware_precision", thresholds=args.decision_threshold),
            keras.metrics.Recall(name="firmware_recall", thresholds=args.decision_threshold),
        ],
    )
    return model


def evaluate_threshold_metrics(model, sequence, threshold):
    y_true_batches = []
    for batch_index in range(len(sequence)):
        _, y_batch = sequence[batch_index]
        y_true_batches.append(y_batch)
    y_true = np.concatenate(y_true_batches).astype(np.int32)
    y_score = model.predict(sequence, verbose=0).reshape(-1)
    y_pred = (y_score >= threshold).astype(np.int32)

    tp = int(np.sum((y_true == 1) & (y_pred == 1)))
    tn = int(np.sum((y_true == 0) & (y_pred == 0)))
    fp = int(np.sum((y_true == 0) & (y_pred == 1)))
    fn = int(np.sum((y_true == 1) & (y_pred == 0)))

    total = max(len(y_true), 1)
    precision = tp / max(tp + fp, 1)
    recall = tp / max(tp + fn, 1)
    accuracy = (tp + tn) / total
    return {
        "threshold": threshold,
        "accuracy": accuracy,
        "precision": precision,
        "recall": recall,
        "tp": tp,
        "tn": tn,
        "fp": fp,
        "fn": fn,
    }


def representative_dataset(manifests, background_clips, limit):
    train_entries = manifests["train"]
    step = max(len(train_entries) // max(limit, 1), 1)
    chosen_entries = train_entries[::step][:limit]

    def generator():
        for entry in chosen_entries:
            spectrogram, _ = build_example(entry, background_clips)
            yield [np.expand_dims(spectrogram, axis=0).astype(np.float32)]

    return generator


def write_c_array(model_bytes, output_path: Path):
    output_path.parent.mkdir(parents=True, exist_ok=True)
    with output_path.open("w", encoding="ascii") as handle:
        handle.write("extern const unsigned char converted_model_tflite[] = {\n")
        for index, value in enumerate(model_bytes):
            if index % 12 == 0:
                handle.write("  ")
            handle.write(f"0x{value:02x}, ")
            if index % 12 == 11:
                handle.write("\n")
        if len(model_bytes) % 12:
            handle.write("\n")
        handle.write("};\n")
        handle.write(f"extern const unsigned int converted_model_tflite_len = {len(model_bytes)};\n")


def export_model(args, model, manifests, background_clips, checkpoint_path, test_loss, test_accuracy):
    output_dir = args.output_dir
    final_model_path = output_dir / "fully_trained.keras"
    saved_model_dir = output_dir / "fully_trained_saved_model"
    tflite_path = output_dir / "converted_model.tflite"

    if saved_model_dir.exists():
        shutil.rmtree(saved_model_dir)
    model.save(final_model_path)
    tf.saved_model.save(model, saved_model_dir)

    @tf.function(input_signature=[tf.TensorSpec(shape=[1] + list(SPECTROGRAM_SHAPE), dtype=tf.float32)])
    def serving(x):
        return model(x, training=False)

    concrete = serving.get_concrete_function()
    converter = tf.lite.TFLiteConverter.from_concrete_functions([concrete])
    converter.optimizations = [tf.lite.Optimize.DEFAULT]
    converter.representative_dataset = representative_dataset(manifests, background_clips, args.representative_samples)
    converter.target_spec.supported_ops = [tf.lite.OpsSet.TFLITE_BUILTINS_INT8]
    tflite_model = converter.convert()
    tflite_path.write_bytes(tflite_model)
    write_c_array(tflite_model, args.firmware_model_cc)

    metadata = {
        "keyword": args.keyword,
        "positive_repeat": args.positive_repeat,
        "background_random_sections": args.background_random_sections,
        "batch_size": args.batch_size,
        "epochs": args.epochs,
        "finetune_epochs": args.finetune_epochs,
        "learning_rate": args.learning_rate,
        "dropout": args.dropout,
        "conv_filters": args.conv_filters,
        "dense_units": args.dense_units,
        "decision_threshold": args.decision_threshold,
        "early_stopping_patience": args.early_stopping_patience,
        "reduce_lr_patience": args.reduce_lr_patience,
        "reduce_lr_factor": args.reduce_lr_factor,
        "min_delta": args.min_delta,
        "checkpoint_path": str(checkpoint_path),
        "keras_model_path": str(final_model_path),
        "saved_model_dir": str(saved_model_dir),
        "tflite_path": str(tflite_path),
        "firmware_model_cc": str(args.firmware_model_cc),
        "history_path": str(args.output_dir / "training_history.json"),
        "manifest_paths": {split_name: str(manifest_path(output_dir, split_name)) for split_name in manifests},
        "test_loss": None if test_loss is None else float(test_loss),
        "test_accuracy": None if test_accuracy is None else float(test_accuracy),
        "visible_gpus": [device.name for device in tf.config.list_physical_devices("GPU")],
        "firmware_threshold_metrics": getattr(args, "_firmware_threshold_metrics", None),
    }
    metadata_path(output_dir).write_text(json.dumps(metadata, indent=2), encoding="utf-8")


def train_and_export(args):
    manifests = load_manifests(args.output_dir)
    background_clips = BackgroundClipCache(args.speech_data_dir)
    keyword_index = WORDS.index(args.keyword)

    train_sequence = WakeWordSequence(
        manifests["train"],
        keyword_index=keyword_index,
        batch_size=args.batch_size,
        background_clips=background_clips,
        shuffle=True,
        seed=args.seed,
    )
    validation_sequence = WakeWordSequence(
        manifests["validate"],
        keyword_index=keyword_index,
        batch_size=args.batch_size,
        background_clips=background_clips,
        shuffle=False,
        seed=args.seed + 1,
    )

    checkpoint_path = args.output_dir / "checkpoint.keras"
    csv_log_path = args.output_dir / "training_log.csv"
    history_json_path = args.output_dir / "training_history.json"
    model = create_model(args)
    callbacks = [
        keras.callbacks.ModelCheckpoint(
            filepath=checkpoint_path,
            monitor="val_firmware_accuracy",
            mode="max",
            save_best_only=True,
        ),
        keras.callbacks.EarlyStopping(
            monitor="val_firmware_accuracy",
            mode="max",
            patience=args.early_stopping_patience,
            min_delta=args.min_delta,
            restore_best_weights=False,
        ),
        keras.callbacks.ReduceLROnPlateau(
            monitor="val_loss",
            factor=args.reduce_lr_factor,
            patience=args.reduce_lr_patience,
            min_delta=args.min_delta,
            min_lr=1e-6,
            verbose=1,
        ),
        keras.callbacks.CSVLogger(csv_log_path, append=False),
    ]
    history = model.fit(
        train_sequence,
        epochs=args.epochs,
        validation_data=validation_sequence,
        callbacks=callbacks,
        verbose=2,
    )
    history_json_path.write_text(json.dumps(history.history, indent=2), encoding="utf-8")

    best_model = keras.models.load_model(checkpoint_path)
    test_sequence = WakeWordSequence(
        manifests["test"],
        keyword_index=keyword_index,
        batch_size=args.batch_size,
        background_clips=background_clips,
        shuffle=False,
        seed=args.seed + 2,
    )
    evaluation = best_model.evaluate(test_sequence, verbose=0, return_dict=True)
    test_loss = evaluation["loss"]
    test_accuracy = evaluation["accuracy"]
    print("Test metrics:")
    print(json.dumps(evaluation, indent=2))
    args._firmware_threshold_metrics = evaluate_threshold_metrics(best_model, test_sequence, args.decision_threshold)
    print("Firmware threshold metrics:")
    print(json.dumps(args._firmware_threshold_metrics, indent=2))

    combined_entries = manifests["train"] + manifests["validate"] + manifests["test"]
    finetune_sequence = WakeWordSequence(
        combined_entries,
        keyword_index=keyword_index,
        batch_size=args.batch_size,
        background_clips=background_clips,
        shuffle=True,
        seed=args.seed + 3,
    )
    best_model.fit(finetune_sequence, epochs=args.finetune_epochs, verbose=2)

    export_model(
        args=args,
        model=best_model,
        manifests=manifests,
        background_clips=background_clips,
        checkpoint_path=checkpoint_path,
        test_loss=test_loss,
        test_accuracy=test_accuracy,
    )


def export_existing_model(args):
    manifests = load_manifests(args.output_dir)
    background_clips = BackgroundClipCache(args.speech_data_dir)
    model_path = args.output_dir / "fully_trained.keras"
    if not model_path.exists():
        model_path = args.output_dir / "checkpoint.keras"
    model = keras.models.load_model(model_path)
    test_sequence = WakeWordSequence(
        manifests["test"],
        keyword_index=WORDS.index(args.keyword),
        batch_size=args.batch_size,
        background_clips=background_clips,
        shuffle=False,
        seed=args.seed + 2,
    )
    evaluation = model.evaluate(test_sequence, verbose=0, return_dict=True)
    args._firmware_threshold_metrics = evaluate_threshold_metrics(model, test_sequence, args.decision_threshold)
    export_model(
        args=args,
        model=model,
        manifests=manifests,
        background_clips=background_clips,
        checkpoint_path=args.output_dir / "checkpoint.keras",
        test_loss=evaluation.get("loss"),
        test_accuracy=evaluation.get("accuracy"),
    )


def prepare_manifests(args):
    manifests = build_foreground_manifests(args)
    build_background_manifests(args, manifests)
    summary = save_manifests(args.output_dir, manifests)
    for split_name, counts in summary.items():
        print(f"{split_name}:")
        print(json.dumps(counts, indent=2))


def main():
    args = parse_args()
    args.speech_data_dir = args.speech_data_dir.resolve()
    args.output_dir = args.output_dir.resolve()
    args.firmware_model_cc = args.firmware_model_cc.resolve()

    ensure_keyword(args.keyword)
    configure_runtime(args.force_cpu)

    if args.export_only:
        export_existing_model(args)
        return

    if args.train_only:
        train_and_export(args)
        return

    ensure_dataset(args.speech_data_dir, args.skip_download)
    prepare_manifests(args)

    if args.prepare_only:
        return

    train_and_export(args)


if __name__ == "__main__":
    main()
