"""PyAV's stand-in in the Flatpak, installed as `av`.

faster-whisper imports av for decode_audio(path) only, and podcastificator hands Whisper audio it decoded itself
(audio.load), so the real PyAV (~127 MB, its own ffmpeg with video encoders) is left out (#55).
"""


def __getattr__(name):
    raise AttributeError(f"av.{name}: PyAV is not in the Flatpak; decode audio with podcastificator.audio.load")
