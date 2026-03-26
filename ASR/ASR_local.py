from faster_whisper import WhisperModel
import os
import pathlib
import sys

if __package__ is None or __package__ == "":
    sys.path.append(str(pathlib.Path(__file__).resolve().parents[1]))

from app.config import settings

MODEL_SIZE = os.getenv("ASR_LOCAL_MODEL_SIZE", settings.asr_model_size)
AUDIO_PATH = os.getenv(
    "ASR_LOCAL_AUDIO_PATH",
    str(pathlib.Path(__file__).resolve().with_name("zph-voice.m4a")),
)

if not os.path.exists(AUDIO_PATH):
    raise FileNotFoundError(f"Audio file not found: {AUDIO_PATH}")

print("Loading Whisper model...")
model = WhisperModel(
    MODEL_SIZE,
    device=os.getenv("ASR_LOCAL_DEVICE", settings.asr_device),
    compute_type=os.getenv("ASR_LOCAL_COMPUTE_TYPE", settings.asr_compute_type),
)

print("Transcribing...\n")

segments, info = model.transcribe(
    AUDIO_PATH,
    beam_size=5,
    vad_filter=True,
)

print(f"Language: {info.language} (confidence {info.language_probability:.2f})\n")

full_text = ""

for segment in segments:
    line = f"[{segment.start:.2f}s -> {segment.end:.2f}s] {segment.text}"
    print(line)
    full_text += segment.text + " "

print("\nFull text:")
print(full_text.strip())
