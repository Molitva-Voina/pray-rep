from pathlib import Path


READY_PATH = Path("/tmp/transcriber-ready")


def mark_ready(path: Path = READY_PATH) -> None:
    path.write_text("ready\n", encoding="utf-8")


def mark_not_ready(path: Path = READY_PATH) -> None:
    path.unlink(missing_ok=True)
