from fractions import Fraction

from .library import atomic_file, timestamp

FRAME_INTERVAL = 5 * 60


def sample_frames(video):
    """Sample on the same playback clock as the ASR, seeking between frames."""
    import av

    with av.open(str(video)) as recording:
        if not recording.streams.video:
            return
        stream = recording.streams.video[0]
        origin = Fraction(recording.start_time or 0, av.time_base)
        second = 0
        while recording.duration is None or second * av.time_base < recording.duration:
            target = origin + second
            if second:
                recording.seek(int(target / stream.time_base), stream=stream)
            frame = next((f for f in recording.decode(stream)
                          if f.pts is not None and f.pts * f.time_base >= target), None)
            if frame is None:
                return
            elapsed = int(frame.pts * frame.time_base - origin)
            name = timestamp(elapsed)[1:-1].replace(":", "-") + ".jpg"
            path = video.parent / "frames" / name
            with atomic_file(path, "wb") as image:
                frame.to_image().save(image, format="JPEG", quality=92)
            yield elapsed, path
            second = (elapsed // FRAME_INTERVAL + 1) * FRAME_INTERVAL
