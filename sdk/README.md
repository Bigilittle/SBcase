# HaaS Python SDK

Python 3.12 и новее. Установите пакет из индекса вашей команды.

~~~sh
pip install haas-sdk
~~~

Укажите адрес HaaS в `HAAS_BASE_URL`. Если на стенде настроен общий ключ, передайте его в `HAAS_API_KEY` или в аргументе `api_key`. На открытом стенде достаточно адреса. Для другого workspace укажите `HAAS_WORKSPACE_ID`. ID агента можно взять из его конфигурации.

~~~python
from haas_sdk import HaaS

with HaaS() as client:
    result = client.run(agent_id="agent_demo", input="Подготовь ответ")
    print(result.output_text)
~~~

Модели и хернесы для конфигурации возвращают `client.management.models()` и `client.management.harnesses()`. Для каталога навыков используйте `client.management.skillsets`, для настроек и квот workspace — `client.management.workspaces`. Методы management возвращают словари с полями HTTP API.

## Клиентская функция

Зарегистрируйте обработчик с именем, версией и аргументами функции, объявленной в сценарии. SDK открывает исходящий поток событий, подтверждает назначение, продлевает аренду во время исполнения и передаёт результат в HaaS.

~~~python
import asyncio
from haas_sdk import AsyncHaaS, tool


@tool(version="1")
async def add(a: int, b: int) -> int:
    """Сложить два целых числа."""
    return a + b


async def main():
    async with AsyncHaaS() as client, client.receiver(tools=[add]) as receiver:
        result = await client.run(agent_id="agent_demo", input="Сложи 2 и 3", receiver=receiver)
        print(result.output_text)


asyncio.run(main())
~~~

Агента также можно создать из SDK. Передайте те же декорированные функции как декларации при создании сценария.

~~~python
agent = await client.agents.create(model=model_id, name="Помощник", tools=[add])
result = await client.run(agent_id=agent.id, input="Сложи 2 и 3", receiver=receiver)
~~~

Для переноса конфигурации используйте `client.agents.export(agent.id)` и `client.agents.import_scenario(scenario)`. Для замены существующей конфигурации передайте также `agent_id` и `expected_version`.

Для существующей сессии используйте `await receiver.attach(session_id)`. Каждый исполнитель этой сессии должен уметь выполнить её клиентские функции: HaaS может назначить вызов любому из подключённых исполнителей. Дополнительные экземпляры регистрируются со своим `receiver_id` и каталогом `store`. На одной машине один экземпляр владеет своим каталогом квитанций. При повторном запуске с тем же каталогом SDK восстанавливает подключения и доставляет сохранённые результаты. `await receiver.detach(session_id)` отзывает назначения этого исполнителя в сессии.

При восстановлении SDK сверяет закреплённые версии и сигнатуры функций с обработчиками. Если обработчик удалён или несовместим, причина остановки подписки доступна в `receiver.stream_errors`, а `attach` укажет на конкретную функцию. Если прежнее соединение ещё держит аренду, SDK повторяет подключение в фоне. При первом подключении новой сессии конфликт возвращается сразу.

SDK использует отдельный HTTP-пул для SSE, поэтому длительные подписки оставляют соединения для heartbeat и отправки результата. Если вы настраиваете прокси, клиентские сертификаты или собственный транспорт через `http_client`, передайте второй клиент с теми же настройками в `stream_http_client`. Оба переданных клиента закрывает приложение.

SDK сохраняет результат функции по `call_id`. Если функция изменяет внешние данные, используйте `current_tool_call().call_id` как ключ идемпотентности в той же системе, где происходит изменение. Это защищает от дублирования после сбоя непосредственно между внешним эффектом и записью результата, а также при передаче работы другому исполнителю.

## Наблюдение и восстановление

~~~python
async for event in client.sessions.events.stream(session_id, last_event_id=cursor):
    print(event.type, event.event_id)
~~~

Поток переподключается с последним публичным курсором. Через него также доставляются приватные назначения, когда подписку открывает `receiver`. Ответ пользователя на вопрос агента передаёт `client.sessions.actions.answer`. Несколько входных команд можно отправить одним вызовом `client.sessions.events.create(session_id, events, idempotency_key=key)`.

~~~python
import json
from pathlib import Path

path = Path("session.json")
snapshot = await client.sessions.snapshot(session_id)
path.write_text(json.dumps(snapshot, ensure_ascii=False), encoding="utf-8")
restored = await client.sessions.restore(
    json.loads(path.read_text(encoding="utf-8")), idempotency_key="restore-session-1"
)
await receiver.attach(restored.session_id)
~~~

Снимок содержит пользовательские данные и файлы. Восстановление создаёт отдельную сессию, в том числе если снимок сделан во время ожидания функции. Для повторной попытки восстановления используйте тот же ключ.

Примеры запуска, функций, делегирования и продолжения хода находятся в `examples/`.
