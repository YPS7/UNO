"""
System-wide Background Voice Listener for Uno (works even when the browser UI is CLOSED!).
- Listens silently in the background on your laptop microphone.
- When asleep: waits for "Uno lets work" (also matches "you know lets work" / "Uno wake up").
- When awake: forwards spoken commands directly to Uno (http://127.0.0.1:8787/api/chat),
  triggering the top-right hanging widget automatically!
- Say "Uno go to sleep" (or 3 minutes of silence) -> sleeps & hides the hanging widget again.

Requires: pip install SpeechRecognition pyaudio
"""
from __future__ import annotations

import json
import re
import sys
import urllib.request

SERVER = "http://127.0.0.1:8787"


def _norm(text: str) -> str:
    return re.sub(r"\s+", " ", re.sub(r"[^a-z0-9\s]", "", (text or "").lower())).strip()


def _is_wake(norm: str) -> bool:
    return any(
        p in norm
        for p in ("uno lets work", "uno let us work", "you know lets work", "you know let us work", "uno wake up", "wake up uno")
    ) or norm in ("hey uno", "uno", "wake up")


def _is_sleep(norm: str) -> bool:
    return any(p in norm for p in ("uno go to sleep", "you know go to sleep", "go to sleep", "uno sleep", "goodnight uno"))


def _send_to_uno(text: str) -> dict | None:
    try:
        req = urllib.request.Request(
            f"{SERVER}/api/chat",
            data=json.dumps({"text": text}).encode("utf-8"),
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        with urllib.request.urlopen(req, timeout=45) as resp:
            return json.loads(resp.read().decode("utf-8"))
    except Exception as exc:
        print(f"[Uno Voice] Could not reach Uno server: {exc}")
        return None


def _get_mood() -> str:
    try:
        with urllib.request.urlopen(f"{SERVER}/api/state", timeout=2.0) as resp:
            data = json.loads(resp.read().decode("utf-8"))
        return data["companion"]["mood"]
    except Exception:
        return "OFFLINE"


def main() -> None:
    try:
        import speech_recognition as sr  # type: ignore[import-not-found]
    except ImportError:
        print("\n[Uno Voice] Missing packages for system-wide mic listening.")
        print("Install once with:\n    pip install SpeechRecognition pyaudio\n")
        print("Then re-run:\n    python desktop\\uno_voice.py\n")
        sys.exit(1)

    recognizer = sr.Recognizer()
    recognizer.energy_threshold = 300
    recognizer.dynamic_energy_threshold = True
    recognizer.pause_threshold = 0.8

    print("[Uno Voice] Calibrating mic for ambient noise (1s)...")
    try:
        mic = sr.Microphone()
    except Exception as exc:
        print(f"[Uno Voice] Could not open microphone: {exc}")
        print("Install PyAudio if missing: pip install pyaudio")
        sys.exit(1)

    with mic as source:
        recognizer.adjust_for_ambient_noise(source, duration=1.0)

    print("[Uno Voice] Listening in background! Say 'Uno lets work' to wake, 'Uno go to sleep' to sleep.")
    while True:
        try:
            with mic as source:
                audio = recognizer.listen(source, timeout=4, phrase_time_limit=8)
        except sr.WaitTimeoutError:
            continue
        except KeyboardInterrupt:
            print("\n[Uno Voice] Stopped.")
            break

        try:
            heard = recognizer.recognize_google(audio)
        except sr.UnknownValueError:
            continue
        except sr.RequestError as exc:
            print(f"[Uno Voice] Speech service error: {exc}")
            continue

        norm = _norm(heard)
        print(f"[Heard] {heard}")
        mood = _get_mood()

        if _is_wake(norm):
            res = _send_to_uno("Uno lets work")
            if res:
                print(f"[Uno] {res['reply']}")
        elif _is_sleep(norm):
            res = _send_to_uno("Uno go to sleep")
            if res:
                print(f"[Uno] {res['reply']}")
        elif mood not in ("IDLE", "SLEEPY", "OFFLINE"):
            # Active session: forward any spoken command straight to Uno!
            res = _send_to_uno(heard)
            if res:
                print(f"[Uno] {res['reply']}")


if __name__ == "__main__":
    main()
