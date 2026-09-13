# Transcriber service

Сервис распознаёт записи молитв и обменивается управляющими сообщениями только через общий RabbitMQ event bus.
Старые ветки `api-prod` и `redis-prod` больше не нужны в runtime: HTTP API и Redis/RQ заменены durable-очередью
`transcriber.jobs`.

## Поток данных

1. Prayer публикует `prayer.transcription.requested.v1` после сохранения записи Media.
2. Transcriber получает задачу из `transcriber.jobs`, скачивает аудиопоток по относительному `recordingPath` у Media
   и запускает Vosk.
3. Transcriber публикует `transcriber.transcription.succeeded.v1` или
   `transcriber.transcription.failed.v1`.
4. Prayer сохраняет результат через свой RabbitMQ inbox. Legacy HTTP-callback выключен, если
   `TRANSCRIPTION_CALLBACK_SECRET` не задан.

Сам аудиофайл не передаётся через RabbitMQ: event bus ограничен сообщениями до 1 MiB и предназначен для событий,
а не для бинарных потоков. Все контейнеры подключаются к общей сети `${MOLITVA_NETWORK_NAME:-molitva-backend}`.

## Локальный запуск

1. Создайте сеть один раз: `docker network create molitva-backend`.
2. Настройте и запустите `event-bus/docker-compose.yml`, включая отдельный пароль
   `RABBITMQ_TRANSCRIBER_PASSWORD`.
3. Скопируйте `.env.example` в `.env`, задайте абсолютный `MODEL_PATH_HOST` и тот же пароль в
   `TRANSCRIBER_RABBITMQ_URL`.
4. Запустите `docker compose up -d --build` в этой директории.

Для production используйте `amqps://`, `RABBITMQ_PASSWORD_FILE` и клиентские TLS-файлы. Пользователь
`transcriber` имеет право читать только `prayer.transcription.requested.v1` и публиковать только финальные события
транскрибации.

## Надёжность

- healthcheck становится ready только после загрузки Vosk-модели и успешного подключения consumer к RabbitMQ;
- manual ACK выполняется только после publisher confirm финального события;
- временные ошибки загрузки проходят через `molitva.retry` и TTL-очередь;
- исчерпанные или постоянные ошибки завершают job событием `failed`;
- повторная доставка безопасна: ID результата детерминирован из ID исходного события, а Prayer дедуплицирует inbox.
