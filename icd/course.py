import hashlib
import json
import re
import time
import uuid
from urllib.parse import urlencode, urlsplit

from .auth import ICOURSE, authenticate
from .library import atomic_file

MIB = 1024 * 1024


def _download_size(size):
    return f"{size / MIB:.1f} MiB" if size >= MIB else f"{size:,} B"


class Courses:
    def __init__(self, session, config):
        self.session = session
        self.user = authenticate(session, config)

    def api(self, path, **params):
        response = self.session.get(ICOURSE + path, params=params, timeout=60)
        response.raise_for_status()
        result = response.json()
        if (code := result.get("code")) != 0:
            raise RuntimeError(f"iCourse API error {code}")
        return result["data"]

    def lectures(self, course_id):
        data = self.api("/courseapi/v3/multi-search/get-course-detail", course_id=course_id)
        lectures = []
        for year, months in (data.get("sub_list") or {}).items():
            for month, days in months.items():
                for day, items in days.items():
                    for item in items:
                        sub_id = str(item.get("id", ""))
                        if not re.fullmatch(r"[0-9]+", sub_id):
                            continue
                        title = item.get("sub_title") or sub_id
                        date = re.match(r"\d{4}-\d{2}-\d{2}", title)
                        lectures.append({
                            "course_id": course_id, "course": data.get("title") or course_id,
                            "sub_id": sub_id, "lecture": title,
                            "playable": str(item.get("playback_status")) == "1",
                            "teacher": item.get("lecturer_name") or data.get("realname") or "",
                            "date": date[0] if date else f"{int(year):04}-{int(month):02}-{int(day):02}",
                        })
        return sorted(lectures, key=lambda row: (row["date"], int(row["sub_id"])))

    def playback(self, lecture):
        info = self.api("/courseapi/v3/portal-home-setting/get-sub-info",
                        course_id=lecture["course_id"], sub_id=lecture["sub_id"])
        videos = info.get("video_list") or {}
        entries = videos.values() if isinstance(videos, dict) else videos
        urls = [v.get("preview_url") for v in entries if isinstance(v, dict)]
        alternate = info.get("playurl")
        if isinstance(alternate, dict):
            urls.extend(alternate.values())
        elif isinstance(alternate, str):
            urls.append(alternate)
        for url in urls:
            if not isinstance(url, str):
                continue
            parts = urlsplit(url)
            if parts.scheme not in ("http", "https") or not parts.path.lower().endswith(".mp4"):
                continue
            now = int(info.get("now") or time.time())
            uid = self.user["id"]
            phone = str(self.user.get("phone") or "")[::-1]
            data = f"{parts.path}{uid}{self.user.get('tenant_id', '')}{phone}{now}"
            digest = hashlib.md5(data.encode()).hexdigest()
            signature = urlencode({"clientUUID": str(uuid.uuid4()), "t": f"{uid}-{now}-{digest}"})
            return parts._replace(query="&".join(filter(None, (parts.query, signature))),
                                  fragment="").geturl()
        raise RuntimeError("No MP4 replay")

    def download(self, lecture, path):
        url = self.playback(lecture)
        with self.session.get(url, stream=True, timeout=(15, 90),
                              headers={"Accept-Encoding": "identity"}) as response:
            response.raise_for_status()
            if response.status_code != 200:
                raise RuntimeError(f"Incomplete replay (HTTP {response.status_code})")
            expected = int(response.headers.get("Content-Length") or 0)
            total = f" / {_download_size(expected)}" if expected else ""
            next_report = time.monotonic() + 5
            with atomic_file(path, "w+b") as output:
                for chunk in response.iter_content(MIB):
                    output.write(chunk)
                    now = time.monotonic()
                    if now >= next_report:
                        print(f"Downloading {_download_size(output.tell())}{total}", flush=True)
                        next_report = now + 5
                size = output.tell()
                if not size or (expected and expected != size):
                    raise RuntimeError("Incomplete download")
                output.seek(4)
                if output.read(4) not in (b"ftyp", b"moov", b"free", b"mdat", b"wide"):
                    raise RuntimeError("Invalid MP4 header")
        print(f"Downloaded {_download_size(size)}", flush=True)

    def save(self, lecture, folder):
        video = folder / "video.mp4"
        if not video.exists():
            print(f"Downloading {lecture['course_id']}/{lecture['sub_id']}", flush=True)
            self.download(lecture, video)
        with atomic_file(folder / "lecture.json") as output:
            json.dump(lecture, output, ensure_ascii=False, indent=2)
