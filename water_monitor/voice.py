"""NAO conversations: speech-to-text on the laptop (faster-whisper, offline after the first model download)
and spoken commands that the robot handles itself (no LLM needed, so they are instant)."""
import io
import re
import threading

from config import CONFIG

_model = None
_lock = threading.Lock()  # one transcription at a time (CPU bound anyway)

COMMANDS = [  # first match wins
    ("stay", r"\b(stop following|stay( here)?|don'?t follow)\b"),
    ("follow", r"\bfollow( me)?\b"),
    ("bye", r"\b(good ?bye|bye|that'?s all|see you|stop talking|thank you,? that'?s it)\b"),
]


def command(text):
    t = text.lower()
    return next((name for name, rx in COMMANDS if re.search(rx, t)), None)


def transcribe(wav_bytes):
    global _model
    cfg = CONFIG["voice"]
    with _lock:
        if _model is None:
            from faster_whisper import WhisperModel  # pip install faster-whisper
            _model = WhisperModel(cfg["stt_model"], device="cpu", compute_type="int8")
        segments, _ = _model.transcribe(io.BytesIO(wav_bytes), language=cfg["language"],
                                        beam_size=1, vad_filter=True)
        return " ".join(s.text.strip() for s in segments).strip()
