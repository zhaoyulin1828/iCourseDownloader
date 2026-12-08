import tempfile
from contextlib import contextmanager
from pathlib import Path


@contextmanager
def atomic_file(path, mode="w"):
    """Publish a complete file in one rename, even across competing runs."""
    path.parent.mkdir(parents=True, exist_ok=True)
    kwargs = {} if "b" in mode else {"encoding": "utf-8", "newline": "\n"}
    handle = tempfile.NamedTemporaryFile(mode, dir=path.parent, prefix=".partial-",
                                         delete=False, **kwargs)
    temp = Path(handle.name)
    try:
        with handle:
            yield handle
        temp.replace(path)
    except BaseException:
        temp.unlink(missing_ok=True)
        raise


def timestamp(seconds):
    minutes, sec = divmod(int(float(seconds)), 60)
    hours, minutes = divmod(minutes, 60)
    return f"[{hours:02}:{minutes:02}:{sec:02}]"
