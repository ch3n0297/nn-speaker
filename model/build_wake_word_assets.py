#!/usr/bin/env python3

from pathlib import Path
import runpy

if __name__ == "__main__":
    runpy.run_path(str(Path(__file__).with_name("build_wake_word_assets_streaming.py")), run_name="__main__")
    raise SystemExit(0)

import argparse
import json
import os
import shutil
import tarfile
import urllib.request
from collections import Counter
from pathlib import Path

os.environ.setdefault("CUDA_VISIBLE_DEVICES", "-1")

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


def parse_args():
    parser = argparse.ArgumentParser(description="Build wake-word data, model, TFLite, and firmware model.cc")
    parser.add_argument("--keyword", default=DEFAULT_TARGET_KEYWORD, help="Target wake word from the speech commands dataset")
    parser.add_argument("--speech-data-dir", type=Path, default=DEFAULT_SPEECH_DATA_DIR, help="Directory containing the extracted speech commands dataset")
    parser.add_argument("--positive-repeat", type=int, default=DEFAULT_POSITIVE_REPEAT, help="How many augmented copies to create for the target keyword")
    parser.add_argument("--background-random-sections", type=int, default=DEFAULT_BACKGROUND_RANDOM_SECTIONS, help="Random 1s negative sections per background noise file")
    parser.add_argument("--batch-size", type=int, default=DEFAULT_BATCH_SIZE)
    parser.add_argument("--epochs", type=int, default=DEFAULT_EPOCHS)
    parser.add_argument("--finetune-epochs", type=int, default=DEFAULT_FINETUNE_EPOCHS)
    parser.add_argument("--seed", type=int, default=1337)
    parser.add_argument("--max-files-per-word", type=int, default=0, help="Optional cap per foreground word for faster experiments")
    parser.add_argument("--output-dir", type=Path, default=MODEL_DIR, help="Directory for npz/model/tflite outputs")
    parser.add_argument("--firmware-model-cc", type=Path, default=DEFAULT_FIRMWARE_MODEL_CC, help="Path to firmware/lib/neural_network/src/model.cc")
    parser.add_argument("--skip-download", action="store_true", help="Fail instead of downloading the dataset when speech_data is missing")
    parser.add_argument("--export-only", action="store_true", help="Reuse existing npz/model artifacts and only export TFLite/model.cc")
    parser.add_argument("--prepare-only", action="store_true", help="Generate and save dataset npz files, then stop before training")
    parser.add_argument("--train-only", action="store_true", help="Skip dataset generation and train/export from existing npz files")
    return parser.parse_args()


def ensure_keyword(keyword):
    if keyword not in WORDS or keyword.startswith("_"):
        raise ValueError(f"Keyword '{keyword}' must be one of the dataset words: {', '.join(word for word in WORDS if '_' not in word)}")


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


def load_wav(file_path: Path):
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
    audio = audio.astype(np.float32)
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
    audio = load_wav(file_path)
    if len(audio) != EXPECTED_SAMPLES:
        return False
    voice_start, voice_end = get_voice_position(audio)
    return (voice_end - voice_start) >= MINIMUM_VOICE_LENGTH


def get_spectrogram(audio):
    if audio.ndim == 1:
        audio = np.reshape(audio, (EXPECTED_SAMPLES, 1))
    audio = normalize_audio(audio)
    spectrogram = audio_ops.audio_spectrogram(
        audio,
        window_size=WINDOW_SIZE,
        stride=STEP_SIZE,
        magnitude_squared=True,
    ).numpy()
    spectrogram = tf.nn.pool(
        input=tf.expand_dims(spectrogram, -1),
        window_shape=[1, POOLING_SIZE],
        strides=[1, POOLING_SIZE],
        pooling_type="AVG",
        padding="SAME",
    )
    spectrogram = tf.squeeze(spectrogram, axis=0)
    spectrogram = np.log10(spectrogram + 1e-6)
    return np.asarray(spectrogram, dtype=np.float32)


def reposition_audio(audio, rng):
    voice_start, voice_end = get_voice_position(audio)
    if voice_end <= voice_start:
        return audio
    end_gap = len(audio) - voice_end
    random_offset = rng.integers(0, voice_start + end_gap + 1)
    return np.roll(audio, -random_offset + end_gap)


def sample_background(background_clips, rng):
    background = background_clips[rng.integers(0, len(background_clips))]
    start = rng.integers(0, len(background) - EXPECTED_SAMPLES + 1)
    section = background[start : start + EXPECTED_SAMPLES]
    return normalize_audio(section)


def process_foreground_file(file_path, background_clips, rng):
    audio = load_wav(file_path)
    audio = reposition_audio(audio, rng)
    audio = normalize_audio(audio)
    background_volume = rng.uniform(0.0, 0.1)
    audio = audio + background_volume * sample_background(background_clips, rng)
    return get_spectrogram(audio)


def split_counts(total):
    train_size = int(TRAIN_SPLIT * total)
    validation_size = int(VALIDATION_SPLIT * total)
    test_size = max(total - train_size - validation_size, 0)
    return train_size, validation_size, test_size


def gather_background_clips(speech_data_dir: Path):
    background_dir = speech_data_dir / "_background_noise_"
    files = sorted(background_dir.glob("*.wav"))
    if not files:
        raise FileNotFoundError(f"No background noise wav files found in {background_dir}")
    return [load_wav(file_path) for file_path in files]


def add_background_samples(datasets, background_clips, rng, random_sections):
    samples = []
    for clip in tqdm(background_clips, desc="Background negatives"):
        for start in range(0, len(clip) - EXPECTED_SAMPLES, 8000):
            section = clip[start : start + EXPECTED_SAMPLES]
            samples.append((get_spectrogram(section), WORDS.index("_background")))
        for _ in range(random_sections):
            start = rng.integers(0, len(clip) - EXPECTED_SAMPLES + 1)
            section = clip[start : start + EXPECTED_SAMPLES]
            samples.append((get_spectrogram(section), WORDS.index("_background")))

    rng.shuffle(samples)
    train_size, validation_size, _ = split_counts(len(samples))
    datasets["train"].extend(samples[:train_size])
    datasets["validate"].extend(samples[train_size : train_size + validation_size])
    datasets["test"].extend(samples[train_size + validation_size :])


def build_datasets(args):
    rng = np.random.default_rng(args.seed)
    background_clips = gather_background_clips(args.speech_data_dir)
    datasets = {"train": [], "validate": [], "test": []}

    for word in tqdm([item for item in WORDS if "_" not in item], desc="Foreground words"):
        files = [path for path in sorted((args.speech_data_dir / word).glob("*.wav")) if is_valid_file(path)]
        if args.max_files_per_word and word != args.keyword:
            files = files[: args.max_files_per_word]
        rng.shuffle(files)

        train_size, validation_size, _ = split_counts(len(files))
        word_splits = {
            "train": files[:train_size],
            "validate": files[train_size : train_size + validation_size],
            "test": files[train_size + validation_size :],
        }

        repeat = args.positive_repeat if word == args.keyword else 1
        label = WORDS.index(word)
        for split_name, split_files in word_splits.items():
            repeated_files = [file_path for file_path in split_files for _ in range(repeat)]
            iterator = tqdm(repeated_files, desc=f"{split_name}:{word}", leave=False)
            datasets[split_name].extend(
                (process_foreground_file(file_path, background_clips, rng), label) for file_path in iterator
            )

    add_background_samples(datasets, background_clips, rng, args.background_random_sections)
    rng.shuffle(datasets["train"])
    return datasets


def save_dataset_split(output_dir: Path, file_name: str, samples):
    x_values = np.stack([spectrogram for spectrogram, _ in samples]).astype(np.float32)
    y_values = np.array([label for _, label in samples], dtype=np.int16)
    np.savez_compressed(output_dir / file_name, X=x_values, Y=y_values)


def print_dataset_summary(datasets):
    for split_name, samples in datasets.items():
        labels = Counter(label for _, label in samples)
        summary = {WORDS[index]: count for index, count in sorted(labels.items())}
        print(f"{split_name}: {len(samples)} samples")
        print(json.dumps(summary, indent=2))


def build_binary_labels(labels, keyword):
    keyword_index = WORDS.index(keyword)
    return np.array([1 if label == keyword_index else 0 for label in labels], dtype=np.float32)


def create_model(input_shape):
    model = Sequential(
        [
            Conv2D(
                4,
                3,
                padding="same",
                activation="relu",
                kernel_regularizer=regularizers.l2(0.001),
                name="conv_layer1",
                input_shape=input_shape,
            ),
            MaxPooling2D(name="max_pooling1", pool_size=(2, 2)),
            Conv2D(
                4,
                3,
                padding="same",
                activation="relu",
                kernel_regularizer=regularizers.l2(0.001),
                name="conv_layer2",
            ),
            MaxPooling2D(name="max_pooling2", pool_size=(2, 2)),
            Flatten(),
            Dropout(0.2),
            Dense(
                40,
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
    model.compile(optimizer="adam", loss=tf.keras.losses.BinaryCrossentropy(), metrics=["accuracy"])
    return model


def build_representative_dataset(complete_train_x):
    def generator():
        for index in range(0, len(complete_train_x), 100):
            yield [complete_train_x[index : index + 1].astype(np.float32)]

    return generator


def write_c_array(model_bytes, output_path: Path):
    output_path.parent.mkdir(parents=True, exist_ok=True)
    with output_path.open("w", encoding="ascii") as handle:
        handle.write("unsigned char converted_model_tflite[] = {\n")
        for index, value in enumerate(model_bytes):
            if index % 12 == 0:
                handle.write("  ")
            handle.write(f"0x{value:02x}, ")
            if index % 12 == 11:
                handle.write("\n")
        if len(model_bytes) % 12:
            handle.write("\n")
        handle.write("};\n")
        handle.write(f"unsigned int converted_model_tflite_len = {len(model_bytes)};\n")


def train_and_export(args):
    output_dir = args.output_dir.resolve()
    output_dir.mkdir(parents=True, exist_ok=True)

    x_train, y_train_cats, x_validate, y_validate_cats, x_test, y_test_cats = load_training_splits(output_dir)

    y_train = build_binary_labels(y_train_cats, args.keyword)
    y_validate = build_binary_labels(y_validate_cats, args.keyword)
    y_test = build_binary_labels(y_test_cats, args.keyword)

    train_dataset = (
        tf.data.Dataset.from_tensor_slices((x_train, y_train))
        .repeat(count=-1)
        .shuffle(len(x_train), seed=args.seed, reshuffle_each_iteration=True)
        .batch(args.batch_size)
    )
    validation_dataset = tf.data.Dataset.from_tensor_slices((x_validate, y_validate)).batch(len(x_validate))

    checkpoint_path = output_dir / "checkpoint.keras"
    model = create_model(tuple(x_train[0].shape))
    model.fit(
        train_dataset,
        steps_per_epoch=max(len(x_train) // args.batch_size, 1),
        epochs=args.epochs,
        validation_data=validation_dataset,
        validation_steps=1,
        callbacks=[
            keras.callbacks.ModelCheckpoint(
                filepath=checkpoint_path,
                monitor="val_accuracy",
                mode="max",
                save_best_only=True,
            )
        ],
        verbose=2,
    )

    best_model = keras.models.load_model(checkpoint_path)
    test_loss, test_accuracy = best_model.evaluate(x_test, y_test, batch_size=128, verbose=0)
    print(f"Test loss: {test_loss:.4f}")
    print(f"Test accuracy: {test_accuracy:.4f}")

    complete_train_x = np.concatenate((x_train, x_validate, x_test))
    complete_train_y = np.concatenate((y_train, y_validate, y_test))
    complete_train_dataset = (
        tf.data.Dataset.from_tensor_slices((complete_train_x, complete_train_y))
        .repeat(count=-1)
        .shuffle(len(complete_train_x), seed=args.seed, reshuffle_each_iteration=True)
        .batch(args.batch_size)
    )

    best_model.fit(
        complete_train_dataset,
        steps_per_epoch=max(len(complete_train_x) // args.batch_size, 1),
        epochs=args.finetune_epochs,
        verbose=2,
    )

    export_model(
        args=args,
        model=best_model,
        complete_train_x=complete_train_x,
        checkpoint_path=checkpoint_path,
        test_loss=test_loss,
        test_accuracy=test_accuracy,
    )


def load_training_splits(output_dir: Path):
    training_spectrogram = np.load(output_dir / "training_spectrogram.npz")
    validation_spectrogram = np.load(output_dir / "validation_spectrogram.npz")
    test_spectrogram = np.load(output_dir / "test_spectrogram.npz")
    return (
        training_spectrogram["X"],
        training_spectrogram["Y"],
        validation_spectrogram["X"],
        validation_spectrogram["Y"],
        test_spectrogram["X"],
        test_spectrogram["Y"],
    )


def export_model(args, model, complete_train_x, checkpoint_path, test_loss, test_accuracy):
    output_dir = args.output_dir.resolve()
    final_model_path = output_dir / "fully_trained.keras"
    saved_model_dir = output_dir / "fully_trained_saved_model"
    tflite_path = output_dir / "converted_model.tflite"

    if saved_model_dir.exists():
        shutil.rmtree(saved_model_dir)
    model.save(final_model_path)
    tf.saved_model.save(model, saved_model_dir)

    converter = tf.lite.TFLiteConverter.from_keras_model(model)
    converter.optimizations = [tf.lite.Optimize.DEFAULT]
    converter.representative_dataset = build_representative_dataset(complete_train_x)
    converter.target_spec.supported_ops = [tf.lite.OpsSet.TFLITE_BUILTINS_INT8]
    tflite_model = converter.convert()
    tflite_path.write_bytes(tflite_model)
    write_c_array(tflite_model, args.firmware_model_cc.resolve())

    metadata = {
        "keyword": args.keyword,
        "positive_repeat": args.positive_repeat,
        "background_random_sections": args.background_random_sections,
        "batch_size": args.batch_size,
        "epochs": args.epochs,
        "finetune_epochs": args.finetune_epochs,
        "checkpoint_path": str(checkpoint_path),
        "keras_model_path": str(final_model_path),
        "saved_model_dir": str(saved_model_dir),
        "tflite_path": str(tflite_path),
        "firmware_model_cc": str(args.firmware_model_cc.resolve()),
        "test_loss": None if test_loss is None else float(test_loss),
        "test_accuracy": None if test_accuracy is None else float(test_accuracy),
    }
    (output_dir / "wake_word_build_metadata.json").write_text(json.dumps(metadata, indent=2), encoding="utf-8")


def export_existing_model(args):
    output_dir = args.output_dir.resolve()
    x_train, _, x_validate, _, x_test, _ = load_training_splits(output_dir)
    complete_train_x = np.concatenate((x_train, x_validate, x_test))
    model = keras.models.load_model(output_dir / "fully_trained.keras")
    export_model(
        args=args,
        model=model,
        complete_train_x=complete_train_x,
        checkpoint_path=output_dir / "checkpoint.keras",
        test_loss=None,
        test_accuracy=None,
    )


def main():
    args = parse_args()
    args.speech_data_dir = args.speech_data_dir.resolve()
    args.firmware_model_cc = args.firmware_model_cc.resolve()
    ensure_keyword(args.keyword)
    args.output_dir = args.output_dir.resolve()

    if args.export_only:
        export_existing_model(args)
        return

    if args.train_only:
        train_and_export(args)
        return

    ensure_dataset(args.speech_data_dir, args.skip_download)

    print(f"Building wake-word assets for keyword '{args.keyword}'")
    datasets = build_datasets(args)
    print_dataset_summary(datasets)

    save_dataset_split(args.output_dir, "training_spectrogram.npz", datasets["train"])
    save_dataset_split(args.output_dir, "validation_spectrogram.npz", datasets["validate"])
    save_dataset_split(args.output_dir, "test_spectrogram.npz", datasets["test"])

    if args.prepare_only:
        return

    train_and_export(args)


if __name__ == "__main__":
    main()
