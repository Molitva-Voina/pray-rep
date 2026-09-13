from __future__ import annotations

import asyncio
import json
import random
import re
import ssl
import subprocess
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Callable
from urllib.parse import quote, unquote, urlsplit, urlunsplit

import aio_pika
import requests

from worker.settings import settings
from worker.logging_utils import safe_error
from worker.readiness import mark_not_ready, mark_ready


REQUEST_EVENT = "prayer.transcription.requested"
SUCCESS_EVENT = "transcriber.transcription.succeeded"
FAILED_EVENT = "transcriber.transcription.failed"
ENVELOPE_KEYS = {
    "eventId",
    "eventType",
    "eventVersion",
    "occurredAt",
    "producer",
    "correlationId",
    "causationId",
    "payload",
}
PAYLOAD_KEYS = {"jobId", "sessionId", "recordingPath"}
UUID_RE = re.compile(r"^[0-9a-f]{8}-[0-9a-f]{4}-[1-5][0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}$", re.I)
SAFE_ID_RE = re.compile(r"^[A-Za-z0-9._:-]{1,128}$")


class InvalidEvent(ValueError):
    pass


def _connection_url() -> str:
    parsed = urlsplit(settings.RABBITMQ_URL)
    if not settings.RABBITMQ_PASSWORD_FILE:
        return settings.RABBITMQ_URL
    password = Path(settings.RABBITMQ_PASSWORD_FILE).read_text(encoding="utf-8").strip()
    if not password:
        raise RuntimeError("RABBITMQ_PASSWORD_FILE is empty")
    username = unquote(parsed.username or "")
    if not username:
        raise RuntimeError("RABBITMQ_URL must include a username")
    host = parsed.hostname or "rabbitmq"
    port = f":{parsed.port}" if parsed.port else ""
    netloc = f"{quote(username, safe='')}:{quote(password, safe='')}@{host}{port}"
    return urlunsplit((parsed.scheme, netloc, parsed.path, parsed.query, parsed.fragment))


def _ssl_context() -> ssl.SSLContext | None:
    if not settings.RABBITMQ_URL.startswith("amqps://"):
        return None
    if not settings.RABBITMQ_TLS_CA_FILE:
        raise RuntimeError("RABBITMQ_TLS_CA_FILE is required for AMQPS")
    context = ssl.create_default_context(cafile=settings.RABBITMQ_TLS_CA_FILE)
    if settings.RABBITMQ_TLS_CERT_FILE or settings.RABBITMQ_TLS_KEY_FILE:
        if not settings.RABBITMQ_TLS_CERT_FILE or not settings.RABBITMQ_TLS_KEY_FILE:
            raise RuntimeError("both RabbitMQ client certificate and key are required")
        context.load_cert_chain(settings.RABBITMQ_TLS_CERT_FILE, settings.RABBITMQ_TLS_KEY_FILE)
    context.check_hostname = True
    context.verify_mode = ssl.CERT_REQUIRED
    return context


def validate_request(body: bytes) -> dict:
    if len(body) > settings.EVENT_MAX_BYTES:
        raise InvalidEvent("event body is too large")
    try:
        envelope = json.loads(body.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise InvalidEvent("event body is not valid JSON") from exc
    if not isinstance(envelope, dict) or set(envelope) != ENVELOPE_KEYS:
        raise InvalidEvent("invalid envelope fields")
    if not UUID_RE.fullmatch(str(envelope["eventId"])):
        raise InvalidEvent("invalid eventId")
    if (
        envelope["eventType"] != REQUEST_EVENT
        or type(envelope["eventVersion"]) is not int
        or envelope["eventVersion"] != 1
        or envelope["producer"] != "prayer"
    ):
        raise InvalidEvent("unsupported event type, version or producer")
    if not isinstance(envelope["correlationId"], str) or not SAFE_ID_RE.fullmatch(envelope["correlationId"]):
        raise InvalidEvent("invalid correlationId")
    if envelope["causationId"] is not None:
        raise InvalidEvent("request causationId must be null")
    try:
        occurred_at = datetime.fromisoformat(str(envelope["occurredAt"]).replace("Z", "+00:00"))
        if occurred_at.tzinfo is None:
            raise ValueError("timezone is required")
    except (TypeError, ValueError) as exc:
        raise InvalidEvent("invalid occurredAt") from exc
    payload = envelope["payload"]
    if not isinstance(payload, dict) or set(payload) != PAYLOAD_KEYS:
        raise InvalidEvent("invalid payload fields")
    if not UUID_RE.fullmatch(str(payload["jobId"])):
        raise InvalidEvent("invalid jobId")
    if not re.fullmatch(r"[1-9][0-9]*", str(payload["sessionId"])):
        raise InvalidEvent("invalid sessionId")
    recording_path = payload["recordingPath"]
    if not isinstance(recording_path, str) or not re.fullmatch(r"/getRecord/[^/]+", recording_path):
        raise InvalidEvent("invalid recordingPath")
    return envelope


def result_envelope(source: dict, event_type: str, payload: dict) -> bytes:
    suffix = "succeeded" if event_type == SUCCESS_EVENT else "failed"
    event_id = uuid.uuid5(uuid.NAMESPACE_URL, f"molitva:transcriber:{source['eventId']}:{suffix}")
    envelope = {
        "eventId": str(event_id),
        "eventType": event_type,
        "eventVersion": 1,
        # Keep the envelope stable if RabbitMQ redelivers the request after
        # publishing the result but before acknowledging the request.
        "occurredAt": source["occurredAt"],
        "producer": "transcriber",
        "correlationId": source["correlationId"],
        "causationId": source["eventId"],
        "payload": payload,
    }
    body = json.dumps(envelope, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    if len(body) > settings.EVENT_MAX_BYTES:
        raise ValueError("result event is too large")
    return body


def _attempt(headers: dict | None) -> int:
    deaths = (headers or {}).get("x-death", [])
    return sum(int(item.get("count", 0)) for item in deaths if isinstance(item, dict))


def _error_code(error: Exception) -> str:
    if isinstance(error, requests.RequestException):
        return "RECORDING_DOWNLOAD_FAILED"
    if isinstance(error, subprocess.CalledProcessError):
        return "AUDIO_DECODE_FAILED"
    if isinstance(error, ValueError) and "empty" in str(error).lower():
        return "EMPTY_TRANSCRIPT"
    return "TRANSCRIPTION_FAILED"


def _is_transient(error: Exception) -> bool:
    return isinstance(error, (requests.RequestException, TimeoutError, ConnectionError))


class EventBusWorker:
    def __init__(self, processor: Callable[[str, str, str], str]):
        self.processor = processor
        self.connection: aio_pika.RobustConnection | None = None
        self.channel: aio_pika.RobustChannel | None = None
        self.events_exchange: aio_pika.Exchange | None = None
        self.retry_exchange: aio_pika.Exchange | None = None

    async def _publish(self, event_type: str, body: bytes) -> None:
        if self.events_exchange is None:
            raise RuntimeError("RabbitMQ events exchange is not ready")
        envelope = json.loads(body)
        message = aio_pika.Message(
            body=body,
            content_type="application/json",
            content_encoding="utf-8",
            delivery_mode=aio_pika.DeliveryMode.PERSISTENT,
            message_id=envelope["eventId"],
            correlation_id=envelope["correlationId"],
            timestamp=datetime.now(timezone.utc),
            type=f"{event_type}.v1",
        )
        await self.events_exchange.publish(message, routing_key=f"{event_type}.v1", mandatory=True)

    async def _retry(self, message: aio_pika.IncomingMessage) -> None:
        if self.retry_exchange is None:
            raise RuntimeError("RabbitMQ retry exchange is not ready")
        retry = aio_pika.Message(
            body=message.body,
            headers=message.headers,
            content_type="application/json",
            content_encoding="utf-8",
            delivery_mode=aio_pika.DeliveryMode.PERSISTENT,
            message_id=message.message_id,
            correlation_id=message.correlation_id,
            timestamp=message.timestamp,
            type=message.type,
        )
        await self.retry_exchange.publish(retry, routing_key=message.routing_key, mandatory=True)

    async def _handle(self, message: aio_pika.IncomingMessage) -> None:
        try:
            if message.content_type != "application/json":
                raise InvalidEvent("invalid content type")
            envelope = validate_request(message.body)
            expected_key = f"{envelope['eventType']}.v{envelope['eventVersion']}"
            if message.routing_key != expected_key:
                raise InvalidEvent("routing key does not match envelope")
        except InvalidEvent as error:
            print(f"[EVENT_BUS] rejected message_id={message.message_id} reason={error}")
            await message.reject(requeue=False)
            return

        payload = envelope["payload"]
        try:
            text = await asyncio.to_thread(
                self.processor,
                payload["jobId"],
                payload["sessionId"],
                payload["recordingPath"],
            )
            text = text.strip()
            if not text:
                raise ValueError("empty transcript")
            if len(text) > 500_000:
                raise ValueError("transcript is too large")
        except Exception as error:
            attempt = _attempt(message.headers)
            if _is_transient(error) and attempt + 1 < settings.EVENT_MAX_ATTEMPTS:
                await self._retry(message)
                await message.ack()
                print(f"[EVENT_BUS] retry job_id={payload['jobId']} attempt={attempt + 1}")
                return
            failure = result_envelope(
                envelope,
                FAILED_EVENT,
                {"jobId": payload["jobId"], "sessionId": payload["sessionId"], "errorCode": _error_code(error)},
            )
            await self._publish(FAILED_EVENT, failure)
            await message.ack()
            return
        body = result_envelope(
            envelope,
            SUCCESS_EVENT,
            {"jobId": payload["jobId"], "sessionId": payload["sessionId"], "transcriptionText": text},
        )
        await self._publish(SUCCESS_EVENT, body)
        await message.ack()

    async def _consume(self) -> None:
        self.connection = await aio_pika.connect_robust(
            _connection_url(),
            ssl_context=_ssl_context(),
            client_properties={"connection_name": "transcriber"},
            timeout=30,
        )
        self.channel = await self.connection.channel(publisher_confirms=True, on_return_raises=True)
        self.events_exchange = await self.channel.get_exchange(settings.EVENT_EXCHANGE, ensure=True)
        self.retry_exchange = await self.channel.get_exchange(settings.EVENT_RETRY_EXCHANGE, ensure=True)
        await self.channel.set_qos(prefetch_count=settings.EVENT_PREFETCH)
        queue = await self.channel.get_queue(settings.TRANSCRIPTION_QUEUE, ensure=True)
        mark_ready()
        try:
            async with queue.iterator() as messages:
                async for message in messages:
                    await self._handle(message)
        finally:
            mark_not_ready()

    async def run(self) -> None:
        mark_not_ready()
        delay = settings.EVENT_RECONNECT_MIN_SECONDS
        while True:
            try:
                await self._consume()
                delay = settings.EVENT_RECONNECT_MIN_SECONDS
            except asyncio.CancelledError:
                raise
            except Exception as error:
                mark_not_ready()
                print(
                    f"[EVENT_BUS] connection error={type(error).__name__} "
                    f"detail={safe_error(error)}; reconnecting",
                    flush=True,
                )
                if self.connection and not self.connection.is_closed:
                    await self.connection.close()
                await asyncio.sleep(delay * random.uniform(0.75, 1.25))
                delay = min(delay * 2, settings.EVENT_RECONNECT_MAX_SECONDS)

    def run_forever(self) -> None:
        asyncio.run(self.run())
