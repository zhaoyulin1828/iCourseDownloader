import base64
import json

import requests

from .asr import local_transcript
from .frames import sample_frames
from .library import atomic_file, timestamp

GUIDE = (
    "Write a Markdown lecture note in Chinese. "
    "Include all concepts, theorems, proofs and examples mentioned. "
    "Never use \\(...\\) or \\[...\\]. Use $...$ and $$...$$ instead. "
    "Cite transcript and frame timestamps. "
)


def deepseek(prompt, images, key):
    content = [{"type": "text", "text": prompt}]
    for _, path in images:
        data = base64.b64encode(path.read_bytes()).decode("ascii")
        content.append({"type": "image_url", "image_url": {"url": "data:image/jpeg;base64," + data,
                                                          "detail": "high"}})
    response = requests.post("https://api.deepseek.com/chat/completions", timeout=(15, 600),
                             headers={"Authorization": f"Bearer {key}"},
                             json={"model": "deepseek-flash", "reasoning_effort": "max",
                                   "messages": [{"role": "system", "content": GUIDE},
                                                {"role": "user", "content": content}]})
    response.raise_for_status()
    choice = response.json()["choices"][0]
    if choice.get("finish_reason") == "length":
        raise RuntimeError("DeepSeek output truncated")
    body = choice["message"]["content"]
    text = body.strip() if isinstance(body, str) else ""
    if not text:
        raise RuntimeError("Empty DeepSeek response")
    return text


def generate(folder, api_key, *, force=False):
    note = folder / "lecture-note.md"
    if note.is_file() and not force:
        print(f"Cached {note}")
        return
    if not api_key:
        raise ValueError("Set DEEPSEEK_API_KEY")
    video = folder / "video.mp4"
    meta = folder / "lecture.json"
    info = json.loads(meta.read_text(encoding="utf-8")) if meta.exists() else {}
    transcript = folder / "transcript.txt"
    if transcript.is_file():
        text = transcript.read_text(encoding="utf-8-sig").strip()
        if not text:
            raise ValueError(f"Empty transcript ({transcript})")
    else:
        with atomic_file(transcript) as output:
            raw = "".join(local_transcript(video, info.get("course", "")))
            text = raw.strip()
            if not text:
                raise RuntimeError("No speech detected")
            output.write(raw)
    title = " · ".join(filter(None, [info.get("course"), info.get("lecture")])) or folder.resolve().name
    images = [(timestamp(second), path) for second, path in sample_frames(video)]
    prompt = title
    if teacher := info.get("teacher"):
        prompt += f"\nInstructor {teacher}"
    if images:
        prompt += "\nFrames " + " ".join(stamp for stamp, _ in images)
    print("Writing notes", flush=True)
    body = deepseek(f"{prompt}\n\n{text}", images, api_key)
    with atomic_file(note) as output:
        output.write(f"# {title}\n\n")
        output.write(f"[Video](video.mp4) · [Transcript]({transcript.name})\n\n")
        output.write(body + "\n\n")
        if images:
            links = [f"{stamp}({path.relative_to(folder).as_posix()})" for stamp, path in images]
            output.write("Screenshots " + " · ".join(links) + "\n\n")
    print(note)
