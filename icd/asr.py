import os
import tempfile
from itertools import chain
from threading import Lock

from . import ROOT
from .library import timestamp

MODELS = ROOT / ".models"
ASR_MODEL = "qwen3-asr-1.7b-f16"
RATE = 16_000
_model_open_lock = Lock()


def model_file(path, repo, revision):
    if not path.is_file():
        from huggingface_hub import hf_hub_download

        hf_hub_download(repo, path.name, revision=revision, local_dir=path.parent)
    return str(path)


def gpu_session():
    from crispasr import Session, set_gpu_backend

    path = model_file(MODELS / "qwen3-asr-gguf" / f"{ASR_MODEL}.gguf", "cstr/qwen3-asr-1.7b-GGUF",
                      "674df5d44b50a63e7102a18895ed20e3f91de301")
    # The pinned runtime reports its actual compute device only on native stderr.
    with _model_open_lock, tempfile.TemporaryFile() as log, os.fdopen(os.dup(2), "wb") as stderr:
        set_gpu_backend("vulkan")
        try:
            os.dup2(log.fileno(), 2)
            model = Session(path, use_gpu=True, n_gpu_layers=28)
        finally:
            os.dup2(stderr.fileno(), 2)
        log.seek(0)
        if not any(line.startswith(b"crispasr_init_gpu_backend: using preferred GPU backend: Vulkan") for line in log):
            model.close()
            raise RuntimeError("Vulkan GPU unavailable")
    return model


def speech_segments(recording, audio):
    import av
    import sherpa_onnx as sherpa

    offset = float((audio.start_time or 0) * audio.time_base) - (recording.start_time or 0) / av.time_base
    config = sherpa.VadModelConfig()
    config.silero_vad.model = model_file(MODELS / "silero_vad_v5.onnx", "csukuangfj/vad",
                                         "fba88cd2e921609e7675c3aaf51e0b9b295da4bc")
    config.silero_vad.min_silence_duration = 3.0
    detector = sherpa.VoiceActivityDetector(config, buffer_size_in_seconds=45)
    resample = av.AudioResampler(format="fltp", layout="mono", rate=RATE, frame_size=4096)
    for frame in chain(recording.decode(audio), (None,)):
        for pcm in resample.resample(frame):
            detector.accept_waveform(pcm.to_ndarray().ravel())
        if frame is None:
            detector.flush()
        while not detector.empty():
            segment = detector.front
            yield max(0, offset + segment.start / RATE), segment.samples
            detector.pop()


def local_transcript(video, course_name=""):
    import av

    with av.open(str(video)) as recording:
        if not recording.streams.audio:
            raise ValueError(f"No audio track in {video}")
        next_report = 300
        with gpu_session() as model:
            if course_name:
                model.set_hotwords(course_name)
            print(f"Transcribing with {ASR_MODEL} (Vulkan)", flush=True)
            for start, samples in speech_segments(recording, recording.streams.audio[0]):
                words = " ".join(part.text for part in model.transcribe(samples)).strip()
                if words:
                    yield f"{timestamp(start)} {words}\n"
                if start >= next_report:
                    print(f"Transcribed to {timestamp(start)}", flush=True)
                    next_report = (int(start // 300) + 1) * 300
