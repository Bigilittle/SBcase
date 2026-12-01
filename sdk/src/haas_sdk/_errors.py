"""Ошибки транспорта и ожидания без автоматического раскрытия тел и секретов."""

from collections.abc import Iterator
from contextlib import contextmanager

import httpx

RETRYABLE_HTTP = frozenset({408, 429, 500, 502, 503, 504})


class HaaSError(Exception):
    """Общая ошибка SDK."""


class APIConnectionError(HaaSError):
    """Соединение не установлено либо ответ потерян."""

    def __init__(self, *, idempotency_key: str | None = None) -> None:
        super().__init__("Не удалось получить ответ HaaS")
        self.idempotency_key = idempotency_key


class APITimeoutError(APIConnectionError):
    """Истёк срок HTTP-запроса; исход команды может быть неизвестен."""


class APIStatusError(HaaSError):
    """HTTP-ошибка; исходный ответ доступен явно через response."""

    def __init__(self, response: httpx.Response, *, idempotency_key: str | None = None) -> None:
        super().__init__(f"HaaS вернул HTTP {response.status_code}")
        self.status_code = response.status_code
        self.response = response
        self.idempotency_key = idempotency_key
        try:
            self.body = response.json()
        except ValueError:
            self.body = None


class BadRequestError(APIStatusError):
    """Запрос отклонён как некорректный."""


class AuthenticationError(APIStatusError):
    """Ключ доступа не принят."""


class PermissionDeniedError(APIStatusError):
    """Доступ запрещён."""


class NotFoundError(APIStatusError):
    """Ресурс не найден в доступной области."""


class ConflictError(APIStatusError):
    """Конфликт состояния или идемпотентности."""


class PayloadTooLargeError(APIStatusError):
    """Превышен допустимый размер запроса."""


class RateLimitError(APIStatusError):
    """Превышен лимит запросов."""


class InternalServerError(APIStatusError):
    """Сервис временно недоступен либо вернул внутреннюю ошибку."""


class ProtocolError(HaaSError):
    """Ответ не соответствует обязательной части протокола."""


class WaitTimeoutError(HaaSError):
    """Локальное ожидание закончилось; серверное задание не отменено."""

    def __init__(self, session_id: str, turn_id: str) -> None:
        super().__init__("Истёк срок ожидания; работа остаётся в HaaS")
        self.session_id, self.turn_id = session_id, turn_id


class ReceiverSetupError(HaaSError):
    """Сессия создана, но подключить исполнитель не удалось."""

    def __init__(self, session_id: str, turn_id: str, idempotency_key: str) -> None:
        super().__init__("Сессия принята, но получатель не подключён; повторите attach")
        self.session_id, self.turn_id = session_id, turn_id
        self.idempotency_key = idempotency_key


@contextmanager
def retry_interrupted_poll() -> Iterator[None]:
    """Следующий опрос уже принятого хода продолжится после восстановления связи."""
    try:
        yield
    except APIConnectionError:
        pass
    except APIStatusError as error:
        if error.status_code not in RETRYABLE_HTTP:
            raise


def status_error(response: httpx.Response, key: str | None) -> APIStatusError:
    """Выбрать тип ошибки по HTTP-коду, сохранив исходный ответ."""
    cls = {
        400: BadRequestError,
        401: AuthenticationError,
        403: PermissionDeniedError,
        404: NotFoundError,
        409: ConflictError,
        413: PayloadTooLargeError,
        429: RateLimitError,
    }.get(
        response.status_code, InternalServerError if response.status_code >= 500 else APIStatusError
    )
    return cls(response, idempotency_key=key)
