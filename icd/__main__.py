import argparse
import os
import sys
from urllib.parse import urlsplit

import requests
from dotenv import dotenv_values

from . import ROOT
from .course import Courses
from .notes import generate


def numeric_id(value):
    if not (value.isascii() and value.isdecimal()):
        raise argparse.ArgumentTypeError("ID must use digits 0-9")
    return value


def main():
    parser = argparse.ArgumentParser(prog="icd", description="Fudan iCourse lecture notes")
    commands = parser.add_subparsers(dest="command", required=True)
    listing = commands.add_parser("list", help="List lectures")
    listing.add_argument("course_id", type=numeric_id)
    run = commands.add_parser("run", help="Generate lecture notes",
                              usage="%(prog)s course_id --lecture ID [ID ...] [--force]")
    run.add_argument("course_id", type=numeric_id)
    run.add_argument("-l", "--lecture", type=numeric_id, metavar="ID", nargs="+", action="extend", required=True,
                     help="Lecture IDs in order")
    run.add_argument("-f", "--force", action="store_true", help="Regenerate notes")
    args = parser.parse_args()
    config = {**dotenv_values(ROOT / ".env.local", encoding="utf-8-sig", interpolate=False), **os.environ}
    with requests.Session() as session:
        if args.command == "list":
            lectures = Courses(session, config).lectures(args.course_id)
            print("ID        Date        Replay" if lectures else "No lectures")
            for row in lectures:
                status = "yes" if row["playable"] else "no"
                print(f"{row['sub_id']:<8}  {row['date']}  {status}")
            return
        course_dir = ROOT / "library" / args.course_id
        client = None
        for lecture_id in dict.fromkeys(args.lecture):
            folder = course_dir / lecture_id
            if not (folder / "video.mp4").is_file():
                if client is None:
                    client = Courses(session, config)
                    playable = {}
                    for row in client.lectures(args.course_id):
                        if row["playable"]:
                            playable.setdefault(row["sub_id"], row)
                if lecture_id not in playable:
                    raise ValueError(f"No replay for {args.course_id}/{lecture_id}")
                client.save(playable[lecture_id], folder)
            generate(folder, config.get("DEEPSEEK_API_KEY"), force=args.force)


def request_error(exc):
    """Keep CAS tickets, credentials and video signatures out of error messages."""
    host = urlsplit(getattr(exc.request, "url", "") or "").hostname or "server"
    detail = str(exc)
    if exc.response is not None:
        reason = f"HTTP {exc.response.status_code}"
    elif "UNEXPECTED_EOF_WHILE_READING" in detail:
        reason = "TLS closed early (UNEXPECTED_EOF_WHILE_READING)"
    elif "CERTIFICATE_VERIFY_FAILED" in detail:
        reason = "TLS certificate verification failed (CERTIFICATE_VERIFY_FAILED)"
    elif "[WinError 10013]" in detail:
        reason = "Socket access denied (WinError 10013)"
    elif isinstance(exc, requests.ConnectTimeout):
        reason = "Connection timed out"
    elif isinstance(exc, requests.ReadTimeout):
        reason = "Read timed out"
    else:
        reason = type(exc).__name__
    return f"{host} — {reason}"


if __name__ == "__main__":
    if os.name == "nt":
        for stream in (sys.stdout, sys.stderr):
            if not stream.isatty():
                stream.reconfigure(encoding="utf-8")
    try:
        main()
    except requests.RequestException as exc:
        print(request_error(exc), file=sys.stderr)
        sys.exit(1)
    except (RuntimeError, ValueError, OSError, KeyError, IndexError) as exc:
        print(exc, file=sys.stderr)
        sys.exit(1)
