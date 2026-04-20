from pathlib import Path

EXPECTED_SAMPLES = 16000
NOISE_FLOOR = 0.1
MINIMUM_VOICE_LENGTH = EXPECTED_SAMPLES // 4

WINDOW_SIZE = 320
STEP_SIZE = 160
POOLING_SIZE = 6

TRAIN_SPLIT = 0.8
VALIDATION_SPLIT = 0.1
TEST_SPLIT = 0.1

DEFAULT_TARGET_KEYWORD = "wow"
DEFAULT_POSITIVE_REPEAT = 70
DEFAULT_BATCH_SIZE = 30
DEFAULT_EPOCHS = 30
DEFAULT_FINETUNE_EPOCHS = 5
DEFAULT_BACKGROUND_RANDOM_SECTIONS = 1000

WORDS = [
    "backward",
    "bed",
    "bird",
    "cat",
    "dog",
    "down",
    "eight",
    "five",
    "follow",
    "forward",
    "four",
    "go",
    "happy",
    "house",
    "learn",
    "left",
    "marvin",
    "nine",
    "no",
    "off",
    "on",
    "one",
    "right",
    "seven",
    "sheila",
    "six",
    "stop",
    "three",
    "tree",
    "two",
    "up",
    "visual",
    "wow",
    "yes",
    "zero",
    "_background",
]

MODEL_DIR = Path(__file__).resolve().parent
DEFAULT_SPEECH_DATA_DIR = MODEL_DIR / "speech_data"
DEFAULT_FIRMWARE_MODEL_CC = MODEL_DIR.parent / "firmware" / "lib" / "neural_network" / "src" / "model.cc"

