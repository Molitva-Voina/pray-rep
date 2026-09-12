import tempfile
from os import close, remove
from urllib.parse import urljoin

import requests

from worker.settings import settings


def download_recording(recording_path: str) -> str:
    if not recording_path.startswith("/getRecord/") or recording_path.count("/") != 2:
        raise ValueError("invalid recording path")
    url = urljoin(settings.MEDIA_BASE_URL.rstrip("/") + "/", recording_path.lstrip("/"))

    with requests.Session() as session:
        with session.get(url, stream=True, timeout=settings.MEDIA_DOWNLOAD_TIMEOUT_SECONDS) as response:
            response.raise_for_status()
            content_length = int(response.headers.get("content-length", "0"))
            if content_length > settings.MEDIA_MAX_BYTES:
                raise ValueError("recording is too large")

            fd, temp_path = tempfile.mkstemp(
                suffix=".webm",
                dir="/tmp",
            )
            close(fd)

            try:
                total = 0
                with open(temp_path, "wb") as target:
                    for chunk in response.iter_content(chunk_size=1024 * 1024):
                        if chunk:
                            total += len(chunk)
                            if total > settings.MEDIA_MAX_BYTES:
                                raise ValueError("recording is too large")
                            target.write(chunk)
            except Exception:
                remove(temp_path)
                raise

    return temp_path
