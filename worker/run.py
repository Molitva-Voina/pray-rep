from worker.model.init_model import model  # noqa: F401
from worker.event_bus import EventBusWorker
from worker.tasks import process
from pathlib import Path


def main() -> None:
    Path("/tmp/transcriber-ready").write_text("ready\n", encoding="utf-8")
    EventBusWorker(process).run_forever()


if __name__ == "__main__":
    main()
