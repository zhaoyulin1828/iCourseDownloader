import io
import json
import os
import sys
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest.mock import patch

import av
import requests
from PIL import Image

from icd import __main__ as cli
from icd import course, notes


def reply(data):
    response = requests.Response()
    response.status_code = 200
    response.raw = io.BytesIO(data if isinstance(data, bytes) else json.dumps(data).encode())
    return response


class PipelineTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)

    def course_get(self, url, **kwargs):
        if url.endswith("/get-course-detail"):
            rows = [
                {"id": 13, "sub_title": "2026-01-03", "playback_status": 0},
                {"id": 11, "sub_title": "2026-01-01", "playback_status": 1},
                {"id": 12, "sub_title": "2026-01-02", "playback_status": "1"},
            ]
            return reply({"code": 0, "data": {"title": "概率论", "sub_list": {"2026": {"1": {"1": rows}}}}})
        if url.endswith("/get-sub-info"):
            return reply({"code": 0, "data": {"video_list": [{"preview_url": "https://media.example/lesson.mp4"}]}})
        self.assertTrue(url.startswith("https://media.example/lesson.mp4?"))
        data = io.BytesIO()
        with av.open(data, "w", format="mp4") as recording:
            stream = recording.add_stream("mpeg4", rate=1)
            stream.width = stream.height = 16
            recording.mux(stream.encode(av.VideoFrame.from_image(Image.new("RGB", (16, 16)))))
            recording.mux(stream.encode(None))
        return reply(data.getvalue())

    def run_cli(self, *args):
        output = io.StringIO()
        with (patch.object(sys, "argv", ["icd", *args]), patch.object(cli, "ROOT", self.root),
              patch.dict(os.environ, {"DEEPSEEK_API_KEY": "test-key"}, clear=True),
              patch.object(course, "authenticate", return_value={"id": "test"}), redirect_stdout(output)):
            cli.main()
        return output.getvalue().splitlines()

    def test_list_lectures(self):
        with patch.object(requests.Session, "get", side_effect=self.course_get):
            lines = self.run_cli("list", "100")
        self.assertEqual([line.split() for line in lines[1:]], [
            ["11", "2026-01-01", "yes"], ["12", "2026-01-02", "yes"], ["13", "2026-01-03", "no"],
        ])

    def test_run_multiple_lectures_and_reuse_notes(self):
        args = ("run", "100", "--lecture", "12", "11")
        transcript = "[00:00:00] 数学期望"
        body = "## 期望的定义"
        result = reply({"choices": [{"message": {"content": body}}]})
        with (patch.object(requests.Session, "get", side_effect=self.course_get) as get,
              patch.object(notes, "local_transcript", return_value=[transcript]) as transcribe,
              patch.object(requests, "post", return_value=result) as model):
            self.run_cli(*args)
            get.reset_mock()
            self.run_cli(*args)
        get.assert_not_called()
        self.assertEqual([call.args[0].parent.name for call in transcribe.call_args_list], ["12", "11"])
        self.assertEqual(model.call_count, 2)
        text, image = model.call_args.kwargs["json"]["messages"][-1]["content"]
        self.assertIn(transcript, text["text"])
        self.assertEqual(image["type"], "image_url")
        for lecture_id in ("12", "11"):
            note = self.root / "library" / "100" / lecture_id / "lecture-note.md"
            self.assertIn(body, note.read_text(encoding="utf-8"))

if __name__ == "__main__":
    unittest.main()
