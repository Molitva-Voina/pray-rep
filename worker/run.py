from worker.model.init_model import model  # noqa: F401
from worker.event_bus import EventBusWorker
from worker.tasks import process


def main() -> None:
    EventBusWorker(process).run_forever()


if __name__ == "__main__":
    main()
