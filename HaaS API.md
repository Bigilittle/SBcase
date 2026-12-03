# HaaS API

HaaS запускает агента по сохранённой конфигурации. Приложение отправляет сообщения, получает ответы и выполняет клиентские функции. Для интеграции достаточно HTTP-клиента с поддержкой Server-Sent Events (SSE).

| Задача | Раздел |
|---|---|
| Первое сообщение агенту и его ответ | [Первый запрос](#первый-запрос) |
| Создание агента, выбор модели и навыков, перенос конфигурации | [Настройка агента](#настройка-агента) |
| События диалога, история, файлы и вопросы агента | [Работа с диалогом](#работа-с-диалогом) |
| Вызов функции приложения | [Клиентские функции](#вызов-клиентской-функции) |
| Пользователь вернулся через несколько часов или пропала связь | [Возврат в сессию](#возврат-в-сессию) |
| Ошибка запроса или повтор операции | [Ошибки и повторы](#ошибки-и-повторы) |

Полный список операций доступен в Swagger UI стенда (`/docs`), спецификация OpenAPI – по адресу `/openapi.json`.

## Первый запрос

**Сессия** – диалог с агентом. **Ход** – обработка одного сообщения в этом диалоге.

`GET /v1/management/workspaces` возвращает доступные пространства, `GET /v1/management/agents` – агентов выбранного пространства. Без `X-Workspace-ID` HaaS использует корневое пространство. Для другого workspace приложение передаёт его ID в каждом запросе к его ресурсам, включая подписку SSE.

**1. Первое сообщение**

```http
POST /v1/agents/sessions
X-Workspace-ID: <workspace_id>
Content-Type: application/json
Idempotency-Key: <ключ операции>

{"agent_id": "agent_example", "input": "Составь короткий план встречи."}
```

Ответ `200` содержит `id` сессии и `initial_turn_id` первого хода. Если ответ потерялся, запрос можно повторить с тем же `Idempotency-Key`.

**2. Статус хода**

```http
GET /v1/agents/sessions/{session_id}/turns/{turn_id}
```

Фрагмент ответа `200`

```json
{
  "id": "turn_example",
  "session_id": "session_example",
  "status": "completed",
  "error": null
}
```

**3. Сообщения завершённого хода (`completed`)**

```http
GET /v1/agents/sessions/{session_id}/turns/{turn_id}/items?order=asc
```

Итоговый ответ – сообщение в `data` с `role: "assistant"` и `phase: "final_answer"`. В массиве `content` текст выглядит как `{"type":"output_text","text":"План встречи готов."}`. Там же могут быть части `output_file` с файлами. При `has_more: true` значением `after` для следующей страницы служит `last_id` из ответа.

```http
GET /v1/agents/sessions/{session_id}/turns/{turn_id}/items?order=asc&after=msg_42
```

## Настройка агента

**1. Доступные хернесы и модели**

```http
GET /v1/management/harnesses
```

Для запуска подходит хернес с `enabled: true`. В его записи указаны `name`, `version` и доступные модели (`models`).

**2. Создание агента.** `platform_tools` – встроенные инструменты HaaS, `tools` – функции, которые выполняет приложение. Оба поля необязательны.

```http
POST /v1/management/agents
X-Workspace-ID: <workspace_id>
Idempotency-Key: <ключ операции>

{
  "name": "Помощник по заказам",
  "model": "<модель>",
  "instructions": "Уточняй дату доставки по номеру заказа.",
  "haas": {
    "kernel": {"name": "<хернес>", "version": "<версия>"},
    "skillsets": [{"id": "8084cb9a-a42f-47dd-816e-ce295af31d8c", "version": "1.2.0"}],
    "model_params": {"max_tokens": 2048, "temperature": 0.2},
    "max_model_calls": 10
  },
  "platform_tools": [
    {"name": "sandbox", "version": "1"},
    {"name": "files", "version": "1"},
    {"name": "web_search", "version": "1"}
  ],
  "tools": [{
    "type": "function",
    "name": "get_delivery_date",
    "description": "Узнать дату доставки заказа по его номеру.",
    "parameters": {
      "type": "object",
      "properties": {"order_id": {"type": "string"}},
      "required": ["order_id"],
      "additionalProperties": false
    }
  }]
}
```

Ответ `200` содержит `id` и `version`. При создании сессии этот `id` передаётся в поле `agent_id`.

На вопрос «Когда доставят заказ A-123?» агент может вызвать `get_delivery_date`. Приложение [берёт вызов](#вызов-клиентской-функции) с аргументами `{"order_id": "A-123"}` и возвращает дату из своей системы.

| Настройка | Когда нужна |
|---|---|
| `instructions`, `name`, `description` | Правила работы агента и подписи для людей, выбирающих его в каталоге. |
| `haas.tool_versions` | Версия клиентской функции по её имени, например `{"get_delivery_date": "2"}`. По умолчанию – `"1"`. |
| `platform_tools` | Встроенные инструменты HaaS. Например, `sandbox` выполняет Python-код, `files` даёт доступ к файлам, `web_search` ищет в интернете. |
| `haas.skillsets` | Наборы инструкций агента. Для каждого набора нужны UUID из каталога workspace и версия. |
| `haas.model_params` | `max_tokens` ограничивает число выходных токенов одного ответа модели, `temperature` задаёт вариативность генерации. |
| `haas.max_model_calls` | Сколько раз агент может обратиться к модели за один ход. При достижении лимита ход приостанавливается. |
| `haas.kind`, `haas.allowed_agent_ids`, `haas.orchestration_tools` | Для оркестратора конфигурация задаёт ID доступных специалистов и имена клиентских функций, из которых приложение может их вызывать. |

Конфигурация одиночного агента по умолчанию имеет `haas.kind:"agent"`. У `orchestrator` список `allowed_agent_ids` содержит ID существующих агентов.

**Навыки.** `GET /v1/management/skillsets` возвращает наборы текущего workspace, `GET /v1/management/skillsets/{identity}/versions` – версии выбранного набора. У готовой публикации `status` и `search_status` равны `ready`. В `haas.skillsets` можно закрепить точную версию или указать `latest`. В последнем случае HaaS выбирает версию в начале каждого хода. Карточка навыка содержит список его файлов. `POST /v1/management/skills/search` с полями `message` и `skillsets` позволяет посмотреть выдачу до подключения набора.

**Изменение.** `POST /v1/management/agents/{agent_id}` принимает изменяемые поля. Например, `{"instructions":"Отвечай по-русски."}` создаёт следующую версию под прежним ID. Переданный массив `tools` или `haas.skillsets` заменяет соответствующий список целиком. Уже открытые сессии используют закреплённые версии. При создании сессии `haas.expected_agent_versions` позволяет проверить ожидаемые версии агентов, например `{"<agent_id>": 3}`.

### Скачать конфигурацию или перенести её на другой стенд

**Экспорт.** `GET /v1/management/agents/{agent_id}/export` возвращает конфигурацию агента в JSON. Переписка и вложения переносятся через [снимок сессии](#возврат-в-сессию).

Пример файла конфигурации

```json
{
  "format": "haas.scenario/v1",
  "config": {
    "name": "Ассистент команды",
    "model": "<model>",
    "haas": {"kernel": {"name": "<name>", "version": "<version>"}}
  }
}
```

**Создание копии.** `POST /v1/management/agents/import` принимает экспортированный JSON целиком. Заголовок `X-Workspace-ID` задаёт целевое пространство. В ответе – `id` нового агента.

**Замена конфигурации.** `PUT /v1/management/agents/{agent_id}/import?expected_version={version}` принимает тот же файл. Текущую `version` возвращает `GET /v1/management/agents/{agent_id}`.

## Работа с диалогом

**Список ходов сессии**

```http
GET /v1/agents/sessions/{session_id}/turns?order=asc
```

В `data` ходы идут в порядке создания, от первого к последнему. У каждого есть `id`, `created_at` и `status`. Для следующей страницы `after` принимает `last_id` из ответа.

**Следующее сообщение в том же диалоге**

```http
POST /v1/agents/sessions/{session_id}/events
Idempotency-Key: <ключ операции>

{"events": [{
  "type": "agent.session.input.message",
  "input": [{"role": "user", "content": "Что подготовить заранее?"}]
}]}
```

Для одного сообщения ответ `202` возвращает ID нового хода в заголовке `X-HAAS-Turn-ID`.

**Подписка на события**

```http
GET /v1/agents/sessions/{session_id}/events
Accept: text/event-stream
```

После обрыва клиент открывает тот же поток с заголовком `Last-Event-ID`, равным `id` последнего обработанного события журнала. Без курсора новые события поступают с момента подключения. История доступна по `GET …/items`, состояние хода – по `GET …/turns/{turn_id}`.

При подключении HaaS присылает для каждого доступного вызова событие `agent.action.available` без SSE-поля `id`.

```text
event: agent.action.available
data: {"session_id":"session_example","participant_id":null,"agent_id":"agent_example","agent_version":1,"turn_id":"turn_example","call_id":"call_example","name":"get_delivery_date","tool_version":"1"}

```

**Состояния хода**

| Статус | Что означает |
|---|---|
| `queued` | Ход в очереди на выполнение. |
| `in_progress` | Агент обрабатывает сообщение. |
| `waiting` | Агент ждёт внешнего действия, например ответа пользователя или результата функции. |
| `paused` | Ход приостановлен, например из-за лимита вызовов модели. |
| `completed` | Ход успешно завершён. |
| `failed` | Ход завершился с ошибкой. Причина – в `error`. |
| `cancelled` | Ход отменён. |

Итоговый ответ доступен в `GET /v1/agents/sessions/{session_id}/turns/{turn_id}/items` в сообщении с `phase: "final_answer"`.

**Ответ на `ask_user`**

Ответ на вопрос содержит `turn_id` и `call_id` из `required_actions` сессии. Если у вопроса есть `participant_id`, он входит и в ответ.

```http
POST /v1/agents/sessions/{session_id}/events

{"events":[{"type":"agent.session.input.tool_result","turn_id":"turn_example","call_id":"call_example","success":true,"output":"Да, продолжай."}]}
```

Тем же маршрутом приложение может отменить ход. Тело запроса – `{"events":[{"type":"agent.session.input.cancel","turn_id":"turn_example"}]}`. Для хода дополнительного участника в событие входит и его `participant_id`. Ответ `202` подтверждает приём команды. Итог отмены виден в статусе хода.

### Файлы

`POST /v1/files` принимает файл в поле `file` формы `multipart/form-data` и возвращает его `id`. При повторной отправке одной загрузки сохраняются `Idempotency-Key`, имя, тип и байты файла.

В `POST /v1/agents/sessions` сообщение может содержать текст и `file_id` загруженного файла.

```json
{
  "agent_id": "agent_example",
  "input": [{"role":"user","content":[
    {"type":"input_text","text":"Выдели основные выводы отчёта."},
    {"type":"input_file","file_id":"file_example"}
  ]}]
}
```

ID готового файла находится в части `output_file` итогового сообщения. `GET /v1/files/{file_id}` возвращает метаданные, `GET /v1/files/{file_id}/content` – байты. Файл из промежуточного вывода инструмента может отличаться от итогового.

## Вызов клиентской функции

```drawio
<mxfile host="app.diagrams.net">
  <diagram name="Как приложение выполняет функцию агента" id="client-call">
    <mxGraphModel grid="0" page="1" pageScale="1" pageWidth="960" pageHeight="989" background="#ffffff">
      <root>
        <mxCell id="0" />
        <mxCell id="1" parent="0" />
        <mxCell id="2" parent="1" value="Как приложение выполняет функцию агента" vertex="1" style="rounded=0;whiteSpace=wrap;html=0;fillColor=none;strokeColor=none;fontFamily=Arial;fontSize=23;fontColor=#222222;fontStyle=1;align=left;verticalAlign=middle;spacingLeft=10;">
          <mxGeometry x="9" y="8" width="940" height="36" as="geometry" />
        </mxCell>
        <mxCell id="3" parent="1" value="Приложение" vertex="1" style="rounded=0;whiteSpace=wrap;html=0;fillColor=#f4f4f3;strokeColor=#90908d;fontFamily=Arial;fontSize=16;fontColor=#222222;fontStyle=1;align=center;verticalAlign=middle;spacingLeft=0;">
          <mxGeometry x="28" y="52" width="264" height="39" as="geometry" />
        </mxCell>
        <mxCell id="4" parent="1" edge="1" style="strokeColor=#b0b0ad;strokeWidth=1.25;dashed=1;endArrow=none;endFill=1;">
          <mxGeometry relative="1" as="geometry">
            <mxPoint x="160" y="91" as="sourcePoint" />
            <mxPoint x="160" y="974" as="targetPoint" />
          </mxGeometry>
        </mxCell>
        <mxCell id="5" parent="1" value="HaaS" vertex="1" style="rounded=0;whiteSpace=wrap;html=0;fillColor=#f4f4f3;strokeColor=#90908d;fontFamily=Arial;fontSize=16;fontColor=#222222;fontStyle=1;align=center;verticalAlign=middle;spacingLeft=0;">
          <mxGeometry x="348" y="52" width="264" height="39" as="geometry" />
        </mxCell>
        <mxCell id="6" parent="1" edge="1" style="strokeColor=#b0b0ad;strokeWidth=1.25;dashed=1;endArrow=none;endFill=1;">
          <mxGeometry relative="1" as="geometry">
            <mxPoint x="480" y="91" as="sourcePoint" />
            <mxPoint x="480" y="974" as="targetPoint" />
          </mxGeometry>
        </mxCell>
        <mxCell id="7" parent="1" value="Исполнитель приложения" vertex="1" style="rounded=0;whiteSpace=wrap;html=0;fillColor=#f4f4f3;strokeColor=#90908d;fontFamily=Arial;fontSize=16;fontColor=#222222;fontStyle=1;align=center;verticalAlign=middle;spacingLeft=0;">
          <mxGeometry x="668" y="52" width="264" height="39" as="geometry" />
        </mxCell>
        <mxCell id="8" parent="1" edge="1" style="strokeColor=#b0b0ad;strokeWidth=1.25;dashed=1;endArrow=none;endFill=1;">
          <mxGeometry relative="1" as="geometry">
            <mxPoint x="800" y="91" as="sourcePoint" />
            <mxPoint x="800" y="974" as="targetPoint" />
          </mxGeometry>
        </mxCell>
        <mxCell id="9" parent="1" value="Запуск и подписка" vertex="1" style="rounded=0;whiteSpace=wrap;html=0;fillColor=none;strokeColor=none;fontFamily=Arial;fontSize=15;fontColor=#353535;fontStyle=1;align=left;verticalAlign=middle;spacingLeft=10;">
          <mxGeometry x="14" y="105" width="932" height="32" as="geometry" />
        </mxCell>
        <mxCell id="10" parent="1" value="Создать сессию с первым сообщением" vertex="1" style="rounded=0;whiteSpace=wrap;html=0;fillColor=none;strokeColor=none;fontFamily=Arial;fontSize=15;fontColor=#383838;fontStyle=0;align=center;verticalAlign=middle;spacingLeft=0;">
          <mxGeometry x="166" y="147" width="308" height="23" as="geometry" />
        </mxCell>
        <mxCell id="11" parent="1" edge="1" style="strokeColor=#383838;strokeWidth=1.25;dashed=0;endArrow=block;endFill=1;">
          <mxGeometry relative="1" as="geometry">
            <mxPoint x="160" y="178" as="sourcePoint" />
            <mxPoint x="480" y="178" as="targetPoint" />
          </mxGeometry>
        </mxCell>
        <mxCell id="12" parent="1" value="ID сессии и первого хода" vertex="1" style="rounded=0;whiteSpace=wrap;html=0;fillColor=none;strokeColor=none;fontFamily=Arial;fontSize=15;fontColor=#535353;fontStyle=0;align=center;verticalAlign=middle;spacingLeft=0;">
          <mxGeometry x="166" y="204" width="308" height="23" as="geometry" />
        </mxCell>
        <mxCell id="13" parent="1" edge="1" style="strokeColor=#535353;strokeWidth=1.25;dashed=1;endArrow=block;endFill=1;">
          <mxGeometry relative="1" as="geometry">
            <mxPoint x="480" y="235" as="sourcePoint" />
            <mxPoint x="160" y="235" as="targetPoint" />
          </mxGeometry>
        </mxCell>
        <mxCell id="14" parent="1" value="Передать исполнителю ID сессии" vertex="1" style="rounded=0;whiteSpace=wrap;html=0;fillColor=none;strokeColor=none;fontFamily=Arial;fontSize=15;fontColor=#383838;fontStyle=0;align=center;verticalAlign=middle;spacingLeft=0;">
          <mxGeometry x="166" y="261" width="628" height="23" as="geometry" />
        </mxCell>
        <mxCell id="15" parent="1" edge="1" style="strokeColor=#383838;strokeWidth=1.25;dashed=0;endArrow=block;endFill=1;">
          <mxGeometry relative="1" as="geometry">
            <mxPoint x="160" y="292" as="sourcePoint" />
            <mxPoint x="800" y="292" as="targetPoint" />
          </mxGeometry>
        </mxCell>
        <mxCell id="16" parent="1" value="Открыть SSE этой сессии" vertex="1" style="rounded=0;whiteSpace=wrap;html=0;fillColor=none;strokeColor=none;fontFamily=Arial;fontSize=15;fontColor=#383838;fontStyle=0;align=center;verticalAlign=middle;spacingLeft=0;">
          <mxGeometry x="486" y="318" width="308" height="23" as="geometry" />
        </mxCell>
        <mxCell id="17" parent="1" edge="1" style="strokeColor=#383838;strokeWidth=1.25;dashed=0;endArrow=block;endFill=1;">
          <mxGeometry relative="1" as="geometry">
            <mxPoint x="800" y="349" as="sourcePoint" />
            <mxPoint x="480" y="349" as="targetPoint" />
          </mxGeometry>
        </mxCell>
        <mxCell id="18" parent="1" value="Агенту понадобились данные приложения" vertex="1" style="rounded=0;whiteSpace=wrap;html=0;fillColor=none;strokeColor=none;fontFamily=Arial;fontSize=15;fontColor=#353535;fontStyle=1;align=left;verticalAlign=middle;spacingLeft=10;">
          <mxGeometry x="14" y="374" width="932" height="32" as="geometry" />
        </mxCell>
        <mxCell id="19" parent="1" value="agent.action.available" vertex="1" style="rounded=0;whiteSpace=wrap;html=0;fillColor=none;strokeColor=none;fontFamily=Arial;fontSize=15;fontColor=#535353;fontStyle=0;align=center;verticalAlign=middle;spacingLeft=0;">
          <mxGeometry x="486" y="416" width="308" height="23" as="geometry" />
        </mxCell>
        <mxCell id="20" parent="1" edge="1" style="strokeColor=#535353;strokeWidth=1.25;dashed=1;endArrow=block;endFill=1;">
          <mxGeometry relative="1" as="geometry">
            <mxPoint x="480" y="447" as="sourcePoint" />
            <mxPoint x="800" y="447" as="targetPoint" />
          </mxGeometry>
        </mxCell>
        <mxCell id="21" parent="1" value="claim с новым ключом" vertex="1" style="rounded=0;whiteSpace=wrap;html=0;fillColor=none;strokeColor=none;fontFamily=Arial;fontSize=15;fontColor=#383838;fontStyle=0;align=center;verticalAlign=middle;spacingLeft=0;">
          <mxGeometry x="486" y="473" width="308" height="23" as="geometry" />
        </mxCell>
        <mxCell id="22" parent="1" edge="1" style="strokeColor=#383838;strokeWidth=1.25;dashed=0;endArrow=block;endFill=1;">
          <mxGeometry relative="1" as="geometry">
            <mxPoint x="800" y="504" as="sourcePoint" />
            <mxPoint x="480" y="504" as="targetPoint" />
          </mxGeometry>
        </mxCell>
        <mxCell id="23" parent="1" value="Аргументы и токен попытки" vertex="1" style="rounded=0;whiteSpace=wrap;html=0;fillColor=none;strokeColor=none;fontFamily=Arial;fontSize=15;fontColor=#535353;fontStyle=0;align=center;verticalAlign=middle;spacingLeft=0;">
          <mxGeometry x="486" y="530" width="308" height="23" as="geometry" />
        </mxCell>
        <mxCell id="24" parent="1" edge="1" style="strokeColor=#535353;strokeWidth=1.25;dashed=1;endArrow=block;endFill=1;">
          <mxGeometry relative="1" as="geometry">
            <mxPoint x="480" y="561" as="sourcePoint" />
            <mxPoint x="800" y="561" as="targetPoint" />
          </mxGeometry>
        </mxCell>
        <mxCell id="25" parent="1" value="heartbeat перед выполнением" vertex="1" style="rounded=0;whiteSpace=wrap;html=0;fillColor=none;strokeColor=none;fontFamily=Arial;fontSize=15;fontColor=#383838;fontStyle=0;align=center;verticalAlign=middle;spacingLeft=0;">
          <mxGeometry x="486" y="587" width="308" height="23" as="geometry" />
        </mxCell>
        <mxCell id="26" parent="1" edge="1" style="strokeColor=#383838;strokeWidth=1.25;dashed=0;endArrow=block;endFill=1;">
          <mxGeometry relative="1" as="geometry">
            <mxPoint x="800" y="618" as="sourcePoint" />
            <mxPoint x="480" y="618" as="targetPoint" />
          </mxGeometry>
        </mxCell>
        <mxCell id="27" parent="1" value="После 200 можно запустить функцию" vertex="1" style="rounded=0;whiteSpace=wrap;html=0;fillColor=none;strokeColor=none;fontFamily=Arial;fontSize=15;fontColor=#535353;fontStyle=0;align=center;verticalAlign=middle;spacingLeft=0;">
          <mxGeometry x="486" y="644" width="308" height="23" as="geometry" />
        </mxCell>
        <mxCell id="28" parent="1" edge="1" style="strokeColor=#535353;strokeWidth=1.25;dashed=1;endArrow=block;endFill=1;">
          <mxGeometry relative="1" as="geometry">
            <mxPoint x="480" y="675" as="sourcePoint" />
            <mxPoint x="800" y="675" as="targetPoint" />
          </mxGeometry>
        </mxCell>
        <mxCell id="29" parent="1" value="Завершение" vertex="1" style="rounded=0;whiteSpace=wrap;html=0;fillColor=none;strokeColor=none;fontFamily=Arial;fontSize=15;fontColor=#353535;fontStyle=1;align=left;verticalAlign=middle;spacingLeft=10;">
          <mxGeometry x="14" y="700" width="932" height="32" as="geometry" />
        </mxCell>
        <mxCell id="30" parent="1" value="result с результатом функции" vertex="1" style="rounded=0;whiteSpace=wrap;html=0;fillColor=none;strokeColor=none;fontFamily=Arial;fontSize=15;fontColor=#383838;fontStyle=0;align=center;verticalAlign=middle;spacingLeft=0;">
          <mxGeometry x="486" y="742" width="308" height="23" as="geometry" />
        </mxCell>
        <mxCell id="31" parent="1" edge="1" style="strokeColor=#383838;strokeWidth=1.25;dashed=0;endArrow=block;endFill=1;">
          <mxGeometry relative="1" as="geometry">
            <mxPoint x="800" y="773" as="sourcePoint" />
            <mxPoint x="480" y="773" as="targetPoint" />
          </mxGeometry>
        </mxCell>
        <mxCell id="32" parent="1" value="Ответ 202 подтверждает запись результата" vertex="1" style="rounded=0;whiteSpace=wrap;html=0;fillColor=none;strokeColor=none;fontFamily=Arial;fontSize=15;fontColor=#535353;fontStyle=0;align=center;verticalAlign=middle;spacingLeft=0;">
          <mxGeometry x="486" y="799" width="308" height="23" as="geometry" />
        </mxCell>
        <mxCell id="33" parent="1" edge="1" style="strokeColor=#535353;strokeWidth=1.25;dashed=1;endArrow=block;endFill=1;">
          <mxGeometry relative="1" as="geometry">
            <mxPoint x="480" y="830" as="sourcePoint" />
            <mxPoint x="800" y="830" as="targetPoint" />
          </mxGeometry>
        </mxCell>
        <mxCell id="34" parent="1" value="Прочитать ход и его сообщения" vertex="1" style="rounded=0;whiteSpace=wrap;html=0;fillColor=none;strokeColor=none;fontFamily=Arial;fontSize=15;fontColor=#383838;fontStyle=0;align=center;verticalAlign=middle;spacingLeft=0;">
          <mxGeometry x="166" y="856" width="308" height="23" as="geometry" />
        </mxCell>
        <mxCell id="35" parent="1" edge="1" style="strokeColor=#383838;strokeWidth=1.25;dashed=0;endArrow=block;endFill=1;">
          <mxGeometry relative="1" as="geometry">
            <mxPoint x="160" y="887" as="sourcePoint" />
            <mxPoint x="480" y="887" as="targetPoint" />
          </mxGeometry>
        </mxCell>
        <mxCell id="36" parent="1" value="Ответ агента и итоговые файлы" vertex="1" style="rounded=0;whiteSpace=wrap;html=0;fillColor=none;strokeColor=none;fontFamily=Arial;fontSize=15;fontColor=#535353;fontStyle=0;align=center;verticalAlign=middle;spacingLeft=0;">
          <mxGeometry x="166" y="913" width="308" height="23" as="geometry" />
        </mxCell>
        <mxCell id="37" parent="1" edge="1" style="strokeColor=#535353;strokeWidth=1.25;dashed=1;endArrow=block;endFill=1;">
          <mxGeometry relative="1" as="geometry">
            <mxPoint x="480" y="944" as="sourcePoint" />
            <mxPoint x="160" y="944" as="targetPoint" />
          </mxGeometry>
        </mxCell>
      </root>
    </mxGraphModel>
  </diagram>
</mxfile>
```

**1. Получение вызова.** По событию SSE `agent.action.available` приложение выбирает обработчик по `name` и `tool_version`. Если обработчик свободен, приложение отправляет `claim` с пустым телом.

```http
POST /v1/agents/sessions/{session_id}/calls/{call_id}/claim
Idempotency-Key: <случайный ключ попытки>
```

Ответ `200` содержит `arguments`, `attempt_id`, `attempt_token` и `heartbeat_interval_s`. Если ответ потерялся, повтор с тем же ключом возвращает данные той же попытки. `409` означает, что вызов уже недоступен.

**2. Подтверждение аренды.** Первый `heartbeat` содержит `attempt_id` и `attempt_token` из ответа на `claim`.

```http
POST /v1/agents/sessions/{session_id}/calls/{call_id}/heartbeat

{"attempt_id": "<attempt_id>", "attempt_token": "<attempt_token>"}
```

После первого `200` обработчик запускает функцию с `arguments`. Пока она работает, приложение продолжает читать SSE и отправляет `heartbeat` каждые `heartbeat_interval_s` секунд. При `409` попытка прекращается. `execution_timeout_s` показывает, сколько времени осталось на выполнение функции. Heartbeat продлевает только аренду. У функции оркестрации `execution_timeout_s` может быть `null`.

**3. Результат.** При успехе приложение передаёт `success: true` и `output`, при ошибке – `success: false` и строку `error`.

```http
POST /v1/agents/sessions/{session_id}/calls/{call_id}/result

{
  "attempt_id": "<attempt_id>",
  "attempt_token": "<attempt_token>",
  "success": true,
  "output": {"delivery_date": "2026-12-10"}
}
```

`202` подтверждает запись результата. Если ответ потерялся, тот же результат можно отправить повторно. Обрыв SSE не мешает отправке `heartbeat` или результата по HTTP. У новой попытки меняется токен и сохраняется `call_id`. По этому ID приложение может вернуть сохранённый результат уже выполненной операции.

### Если работает несколько агентов

Координатор вызывает функцию приложения. Приложение передаёт задание специалисту через API той же сессии.

```drawio
<mxfile host="app.diagrams.net">
  <diagram name="Как координатор получает ответ специалиста" id="specialist-call">
    <mxGraphModel grid="0" page="1" pageScale="1" pageWidth="960" pageHeight="704" background="#ffffff">
      <root>
        <mxCell id="0" />
        <mxCell id="1" parent="0" />
        <mxCell id="2" parent="1" value="Как координатор получает ответ специалиста" vertex="1" style="rounded=0;whiteSpace=wrap;html=0;fillColor=none;strokeColor=none;fontFamily=Arial;fontSize=23;fontColor=#222222;fontStyle=1;align=left;verticalAlign=middle;spacingLeft=10;">
          <mxGeometry x="9" y="8" width="940" height="36" as="geometry" />
        </mxCell>
        <mxCell id="3" parent="1" value="Координатор в HaaS" vertex="1" style="rounded=0;whiteSpace=wrap;html=0;fillColor=#f4f4f3;strokeColor=#90908d;fontFamily=Arial;fontSize=16;fontColor=#222222;fontStyle=1;align=center;verticalAlign=middle;spacingLeft=0;">
          <mxGeometry x="28" y="52" width="264" height="39" as="geometry" />
        </mxCell>
        <mxCell id="4" parent="1" edge="1" style="strokeColor=#b0b0ad;strokeWidth=1.25;dashed=1;endArrow=none;endFill=1;">
          <mxGeometry relative="1" as="geometry">
            <mxPoint x="160" y="91" as="sourcePoint" />
            <mxPoint x="160" y="689" as="targetPoint" />
          </mxGeometry>
        </mxCell>
        <mxCell id="5" parent="1" value="Приложение" vertex="1" style="rounded=0;whiteSpace=wrap;html=0;fillColor=#f4f4f3;strokeColor=#90908d;fontFamily=Arial;fontSize=16;fontColor=#222222;fontStyle=1;align=center;verticalAlign=middle;spacingLeft=0;">
          <mxGeometry x="348" y="52" width="264" height="39" as="geometry" />
        </mxCell>
        <mxCell id="6" parent="1" edge="1" style="strokeColor=#b0b0ad;strokeWidth=1.25;dashed=1;endArrow=none;endFill=1;">
          <mxGeometry relative="1" as="geometry">
            <mxPoint x="480" y="91" as="sourcePoint" />
            <mxPoint x="480" y="689" as="targetPoint" />
          </mxGeometry>
        </mxCell>
        <mxCell id="7" parent="1" value="Специалист в HaaS" vertex="1" style="rounded=0;whiteSpace=wrap;html=0;fillColor=#f4f4f3;strokeColor=#90908d;fontFamily=Arial;fontSize=16;fontColor=#222222;fontStyle=1;align=center;verticalAlign=middle;spacingLeft=0;">
          <mxGeometry x="668" y="52" width="264" height="39" as="geometry" />
        </mxCell>
        <mxCell id="8" parent="1" edge="1" style="strokeColor=#b0b0ad;strokeWidth=1.25;dashed=1;endArrow=none;endFill=1;">
          <mxGeometry relative="1" as="geometry">
            <mxPoint x="800" y="91" as="sourcePoint" />
            <mxPoint x="800" y="689" as="targetPoint" />
          </mxGeometry>
        </mxCell>
        <mxCell id="9" parent="1" value="Вызов функции оркестрации" vertex="1" style="rounded=0;whiteSpace=wrap;html=0;fillColor=none;strokeColor=none;fontFamily=Arial;fontSize=15;fontColor=#353535;fontStyle=1;align=left;verticalAlign=middle;spacingLeft=10;">
          <mxGeometry x="14" y="105" width="932" height="32" as="geometry" />
        </mxCell>
        <mxCell id="10" parent="1" value="Вызвать клиентскую функцию" vertex="1" style="rounded=0;whiteSpace=wrap;html=0;fillColor=none;strokeColor=none;fontFamily=Arial;fontSize=15;fontColor=#383838;fontStyle=0;align=center;verticalAlign=middle;spacingLeft=0;">
          <mxGeometry x="166" y="147" width="308" height="23" as="geometry" />
        </mxCell>
        <mxCell id="11" parent="1" edge="1" style="strokeColor=#383838;strokeWidth=1.25;dashed=0;endArrow=block;endFill=1;">
          <mxGeometry relative="1" as="geometry">
            <mxPoint x="160" y="178" as="sourcePoint" />
            <mxPoint x="480" y="178" as="targetPoint" />
          </mxGeometry>
        </mxCell>
        <mxCell id="12" parent="1" value="Приложение передаёт задание специалисту" vertex="1" style="rounded=0;whiteSpace=wrap;html=0;fillColor=none;strokeColor=none;fontFamily=Arial;fontSize=15;fontColor=#353535;fontStyle=1;align=left;verticalAlign=middle;spacingLeft=10;">
          <mxGeometry x="14" y="203" width="932" height="32" as="geometry" />
        </mxCell>
        <mxCell id="13" parent="1" value="Подключить – POST …/participants" vertex="1" style="rounded=0;whiteSpace=wrap;html=0;fillColor=none;strokeColor=none;fontFamily=Arial;fontSize=15;fontColor=#383838;fontStyle=0;align=center;verticalAlign=middle;spacingLeft=0;">
          <mxGeometry x="486" y="245" width="308" height="23" as="geometry" />
        </mxCell>
        <mxCell id="14" parent="1" edge="1" style="strokeColor=#383838;strokeWidth=1.25;dashed=0;endArrow=block;endFill=1;">
          <mxGeometry relative="1" as="geometry">
            <mxPoint x="480" y="276" as="sourcePoint" />
            <mxPoint x="800" y="276" as="targetPoint" />
          </mxGeometry>
        </mxCell>
        <mxCell id="15" parent="1" value="ID участника" vertex="1" style="rounded=0;whiteSpace=wrap;html=0;fillColor=none;strokeColor=none;fontFamily=Arial;fontSize=15;fontColor=#535353;fontStyle=0;align=center;verticalAlign=middle;spacingLeft=0;">
          <mxGeometry x="486" y="302" width="308" height="23" as="geometry" />
        </mxCell>
        <mxCell id="16" parent="1" edge="1" style="strokeColor=#535353;strokeWidth=1.25;dashed=1;endArrow=block;endFill=1;">
          <mxGeometry relative="1" as="geometry">
            <mxPoint x="800" y="333" as="sourcePoint" />
            <mxPoint x="480" y="333" as="targetPoint" />
          </mxGeometry>
        </mxCell>
        <mxCell id="17" parent="1" value="Отправить задание – POST …/events" vertex="1" style="rounded=0;whiteSpace=wrap;html=0;fillColor=none;strokeColor=none;fontFamily=Arial;fontSize=15;fontColor=#383838;fontStyle=0;align=center;verticalAlign=middle;spacingLeft=0;">
          <mxGeometry x="486" y="359" width="308" height="23" as="geometry" />
        </mxCell>
        <mxCell id="18" parent="1" edge="1" style="strokeColor=#383838;strokeWidth=1.25;dashed=0;endArrow=block;endFill=1;">
          <mxGeometry relative="1" as="geometry">
            <mxPoint x="480" y="390" as="sourcePoint" />
            <mxPoint x="800" y="390" as="targetPoint" />
          </mxGeometry>
        </mxCell>
        <mxCell id="19" parent="1" value="ID хода в X-HAAS-Turn-ID" vertex="1" style="rounded=0;whiteSpace=wrap;html=0;fillColor=none;strokeColor=none;fontFamily=Arial;fontSize=15;fontColor=#535353;fontStyle=0;align=center;verticalAlign=middle;spacingLeft=0;">
          <mxGeometry x="486" y="416" width="308" height="23" as="geometry" />
        </mxCell>
        <mxCell id="20" parent="1" edge="1" style="strokeColor=#535353;strokeWidth=1.25;dashed=1;endArrow=block;endFill=1;">
          <mxGeometry relative="1" as="geometry">
            <mxPoint x="800" y="447" as="sourcePoint" />
            <mxPoint x="480" y="447" as="targetPoint" />
          </mxGeometry>
        </mxCell>
        <mxCell id="21" parent="1" value="Приложение возвращает результат координатору" vertex="1" style="rounded=0;whiteSpace=wrap;html=0;fillColor=none;strokeColor=none;fontFamily=Arial;fontSize=15;fontColor=#353535;fontStyle=1;align=left;verticalAlign=middle;spacingLeft=10;">
          <mxGeometry x="14" y="472" width="932" height="32" as="geometry" />
        </mxCell>
        <mxCell id="22" parent="1" value="GET …/turns/{turn_id}/items" vertex="1" style="rounded=0;whiteSpace=wrap;html=0;fillColor=none;strokeColor=none;fontFamily=Arial;fontSize=15;fontColor=#383838;fontStyle=0;align=center;verticalAlign=middle;spacingLeft=0;">
          <mxGeometry x="486" y="514" width="308" height="23" as="geometry" />
        </mxCell>
        <mxCell id="23" parent="1" edge="1" style="strokeColor=#383838;strokeWidth=1.25;dashed=0;endArrow=block;endFill=1;">
          <mxGeometry relative="1" as="geometry">
            <mxPoint x="480" y="545" as="sourcePoint" />
            <mxPoint x="800" y="545" as="targetPoint" />
          </mxGeometry>
        </mxCell>
        <mxCell id="24" parent="1" value="Ответ специалиста" vertex="1" style="rounded=0;whiteSpace=wrap;html=0;fillColor=none;strokeColor=none;fontFamily=Arial;fontSize=15;fontColor=#535353;fontStyle=0;align=center;verticalAlign=middle;spacingLeft=0;">
          <mxGeometry x="486" y="571" width="308" height="23" as="geometry" />
        </mxCell>
        <mxCell id="25" parent="1" edge="1" style="strokeColor=#535353;strokeWidth=1.25;dashed=1;endArrow=block;endFill=1;">
          <mxGeometry relative="1" as="geometry">
            <mxPoint x="800" y="602" as="sourcePoint" />
            <mxPoint x="480" y="602" as="targetPoint" />
          </mxGeometry>
        </mxCell>
        <mxCell id="26" parent="1" value="POST …/calls/{call_id}/result" vertex="1" style="rounded=0;whiteSpace=wrap;html=0;fillColor=none;strokeColor=none;fontFamily=Arial;fontSize=15;fontColor=#383838;fontStyle=0;align=center;verticalAlign=middle;spacingLeft=0;">
          <mxGeometry x="166" y="628" width="308" height="23" as="geometry" />
        </mxCell>
        <mxCell id="27" parent="1" edge="1" style="strokeColor=#383838;strokeWidth=1.25;dashed=0;endArrow=block;endFill=1;">
          <mxGeometry relative="1" as="geometry">
            <mxPoint x="480" y="659" as="sourcePoint" />
            <mxPoint x="160" y="659" as="targetPoint" />
          </mxGeometry>
        </mxCell>
      </root>
    </mxGraphModel>
  </diagram>
</mxfile>
```

**Пример задания.** `POST …/participants` принимает `agent_id` разрешённого специалиста. В сообщении специалисту `participant_id` – это `id` из ответа, а `parent_call_id` – это `call_id` вызова координатора.

```http
POST /v1/agents/sessions/{session_id}/events

{
  "events": [{
    "type": "agent.session.input.message",
    "participant_id": "participant_reviewer",
    "parent_call_id": "call_review",
    "input": [{"role": "user", "content": "Проверь дату доставки заказа A-123."}]
  }]
}
```

Ответ на отправку задания содержит ID хода специалиста в заголовке `X-HAAS-Turn-ID`. Приложение возвращает итог специалиста в `output` вызова координатора. До этого оно продлевает аренду родительского вызова и принимает вызовы функций специалиста.

## Возврат в сессию

`GET /v1/agents/sessions/{session_id}` по сохранённому `session_id` возвращает текущее состояние диалога и `required_actions`.

| Ситуация | Продолжение диалога |
|---|---|
| Оборвался SSE | Клиент открывает `GET …/events` той же сессии с `Last-Event-ID`. Если курсора нет, после подключения клиент сверяет состояние по HTTP. |
| Ход на паузе | При `pause.reason = model_call_limit` метод `POST …/turns/{turn_id}/resume` принимает новый общий лимит `max_model_calls` хода. При `workspace_budget` сначала нужна доступная квота workspace. |
| Исходная сессия удалена | Из сохранённого снимка можно восстановить диалог. Без снимка общение начинается в новой сессии, которой можно передать нужный контекст. |

### Сохранение и восстановление снимка

```drawio
<mxfile host="app.diagrams.net">
  <diagram name="Как вернуть разговор из переносимого снимка" id="session-recovery">
    <mxGraphModel grid="0" page="1" pageScale="1" pageWidth="960" pageHeight="932" background="#ffffff">
      <root>
        <mxCell id="0" />
        <mxCell id="1" parent="0" />
        <mxCell id="2" parent="1" value="Как вернуть разговор из переносимого снимка" vertex="1" style="rounded=0;whiteSpace=wrap;html=0;fillColor=none;strokeColor=none;fontFamily=Arial;fontSize=23;fontColor=#222222;fontStyle=1;align=left;verticalAlign=middle;spacingLeft=10;">
          <mxGeometry x="9" y="8" width="940" height="36" as="geometry" />
        </mxCell>
        <mxCell id="3" parent="1" value="Хранилище приложения" vertex="1" style="rounded=0;whiteSpace=wrap;html=0;fillColor=#f4f4f3;strokeColor=#90908d;fontFamily=Arial;fontSize=16;fontColor=#222222;fontStyle=1;align=center;verticalAlign=middle;spacingLeft=0;">
          <mxGeometry x="28" y="52" width="264" height="39" as="geometry" />
        </mxCell>
        <mxCell id="4" parent="1" edge="1" style="strokeColor=#b0b0ad;strokeWidth=1.25;dashed=1;endArrow=none;endFill=1;">
          <mxGeometry relative="1" as="geometry">
            <mxPoint x="160" y="91" as="sourcePoint" />
            <mxPoint x="160" y="917" as="targetPoint" />
          </mxGeometry>
        </mxCell>
        <mxCell id="5" parent="1" value="Приложение" vertex="1" style="rounded=0;whiteSpace=wrap;html=0;fillColor=#f4f4f3;strokeColor=#90908d;fontFamily=Arial;fontSize=16;fontColor=#222222;fontStyle=1;align=center;verticalAlign=middle;spacingLeft=0;">
          <mxGeometry x="348" y="52" width="264" height="39" as="geometry" />
        </mxCell>
        <mxCell id="6" parent="1" edge="1" style="strokeColor=#b0b0ad;strokeWidth=1.25;dashed=1;endArrow=none;endFill=1;">
          <mxGeometry relative="1" as="geometry">
            <mxPoint x="480" y="91" as="sourcePoint" />
            <mxPoint x="480" y="917" as="targetPoint" />
          </mxGeometry>
        </mxCell>
        <mxCell id="7" parent="1" value="HaaS" vertex="1" style="rounded=0;whiteSpace=wrap;html=0;fillColor=#f4f4f3;strokeColor=#90908d;fontFamily=Arial;fontSize=16;fontColor=#222222;fontStyle=1;align=center;verticalAlign=middle;spacingLeft=0;">
          <mxGeometry x="668" y="52" width="264" height="39" as="geometry" />
        </mxCell>
        <mxCell id="8" parent="1" edge="1" style="strokeColor=#b0b0ad;strokeWidth=1.25;dashed=1;endArrow=none;endFill=1;">
          <mxGeometry relative="1" as="geometry">
            <mxPoint x="800" y="91" as="sourcePoint" />
            <mxPoint x="800" y="917" as="targetPoint" />
          </mxGeometry>
        </mxCell>
        <mxCell id="9" parent="1" value="Сохранение – пока сессия доступна и хернес поддерживает перенос" vertex="1" style="rounded=0;whiteSpace=wrap;html=0;fillColor=none;strokeColor=none;fontFamily=Arial;fontSize=15;fontColor=#353535;fontStyle=1;align=left;verticalAlign=middle;spacingLeft=10;">
          <mxGeometry x="14" y="105" width="932" height="32" as="geometry" />
        </mxCell>
        <mxCell id="10" parent="1" value="GET …/sessions/{id}/snapshot" vertex="1" style="rounded=0;whiteSpace=wrap;html=0;fillColor=none;strokeColor=none;fontFamily=Arial;fontSize=15;fontColor=#383838;fontStyle=0;align=center;verticalAlign=middle;spacingLeft=0;">
          <mxGeometry x="486" y="147" width="308" height="23" as="geometry" />
        </mxCell>
        <mxCell id="11" parent="1" edge="1" style="strokeColor=#383838;strokeWidth=1.25;dashed=0;endArrow=block;endFill=1;">
          <mxGeometry relative="1" as="geometry">
            <mxPoint x="480" y="178" as="sourcePoint" />
            <mxPoint x="800" y="178" as="targetPoint" />
          </mxGeometry>
        </mxCell>
        <mxCell id="12" parent="1" value="200 – подписанный JSON" vertex="1" style="rounded=0;whiteSpace=wrap;html=0;fillColor=none;strokeColor=none;fontFamily=Arial;fontSize=15;fontColor=#535353;fontStyle=0;align=center;verticalAlign=middle;spacingLeft=0;">
          <mxGeometry x="486" y="204" width="308" height="23" as="geometry" />
        </mxCell>
        <mxCell id="13" parent="1" edge="1" style="strokeColor=#535353;strokeWidth=1.25;dashed=1;endArrow=block;endFill=1;">
          <mxGeometry relative="1" as="geometry">
            <mxPoint x="800" y="235" as="sourcePoint" />
            <mxPoint x="480" y="235" as="targetPoint" />
          </mxGeometry>
        </mxCell>
        <mxCell id="14" parent="1" value="Сохранить снимок и связь с диалогом" vertex="1" style="rounded=0;whiteSpace=wrap;html=0;fillColor=none;strokeColor=none;fontFamily=Arial;fontSize=15;fontColor=#383838;fontStyle=0;align=center;verticalAlign=middle;spacingLeft=0;">
          <mxGeometry x="166" y="261" width="308" height="23" as="geometry" />
        </mxCell>
        <mxCell id="15" parent="1" edge="1" style="strokeColor=#383838;strokeWidth=1.25;dashed=0;endArrow=block;endFill=1;">
          <mxGeometry relative="1" as="geometry">
            <mxPoint x="480" y="292" as="sourcePoint" />
            <mxPoint x="160" y="292" as="targetPoint" />
          </mxGeometry>
        </mxCell>
        <mxCell id="16" parent="1" value="Когда пользователю снова нужен диалог" vertex="1" style="rounded=0;whiteSpace=wrap;html=0;fillColor=none;strokeColor=none;fontFamily=Arial;fontSize=15;fontColor=#353535;fontStyle=1;align=left;verticalAlign=middle;spacingLeft=10;">
          <mxGeometry x="14" y="317" width="932" height="32" as="geometry" />
        </mxCell>
        <mxCell id="17" parent="1" value="Запросить снимок диалога" vertex="1" style="rounded=0;whiteSpace=wrap;html=0;fillColor=none;strokeColor=none;fontFamily=Arial;fontSize=15;fontColor=#383838;fontStyle=0;align=center;verticalAlign=middle;spacingLeft=0;">
          <mxGeometry x="166" y="359" width="308" height="23" as="geometry" />
        </mxCell>
        <mxCell id="18" parent="1" edge="1" style="strokeColor=#383838;strokeWidth=1.25;dashed=0;endArrow=block;endFill=1;">
          <mxGeometry relative="1" as="geometry">
            <mxPoint x="480" y="390" as="sourcePoint" />
            <mxPoint x="160" y="390" as="targetPoint" />
          </mxGeometry>
        </mxCell>
        <mxCell id="19" parent="1" value="Сохранённый JSON" vertex="1" style="rounded=0;whiteSpace=wrap;html=0;fillColor=none;strokeColor=none;fontFamily=Arial;fontSize=15;fontColor=#535353;fontStyle=0;align=center;verticalAlign=middle;spacingLeft=0;">
          <mxGeometry x="166" y="416" width="308" height="23" as="geometry" />
        </mxCell>
        <mxCell id="20" parent="1" edge="1" style="strokeColor=#535353;strokeWidth=1.25;dashed=1;endArrow=block;endFill=1;">
          <mxGeometry relative="1" as="geometry">
            <mxPoint x="160" y="447" as="sourcePoint" />
            <mxPoint x="480" y="447" as="targetPoint" />
          </mxGeometry>
        </mxCell>
        <mxCell id="21" parent="1" value="POST …/sessions/restore" vertex="1" style="rounded=0;whiteSpace=wrap;html=0;fillColor=none;strokeColor=none;fontFamily=Arial;fontSize=15;fontColor=#383838;fontStyle=0;align=center;verticalAlign=middle;spacingLeft=0;">
          <mxGeometry x="486" y="473" width="308" height="23" as="geometry" />
        </mxCell>
        <mxCell id="22" parent="1" edge="1" style="strokeColor=#383838;strokeWidth=1.25;dashed=0;endArrow=block;endFill=1;">
          <mxGeometry relative="1" as="geometry">
            <mxPoint x="480" y="504" as="sourcePoint" />
            <mxPoint x="800" y="504" as="targetPoint" />
          </mxGeometry>
        </mxCell>
        <mxCell id="23" parent="1" value="201 – новый session_id и id_map" vertex="1" style="rounded=0;whiteSpace=wrap;html=0;fillColor=none;strokeColor=none;fontFamily=Arial;fontSize=15;fontColor=#535353;fontStyle=0;align=center;verticalAlign=middle;spacingLeft=0;">
          <mxGeometry x="486" y="530" width="308" height="23" as="geometry" />
        </mxCell>
        <mxCell id="24" parent="1" edge="1" style="strokeColor=#535353;strokeWidth=1.25;dashed=1;endArrow=block;endFill=1;">
          <mxGeometry relative="1" as="geometry">
            <mxPoint x="800" y="561" as="sourcePoint" />
            <mxPoint x="480" y="561" as="targetPoint" />
          </mxGeometry>
        </mxCell>
        <mxCell id="25" parent="1" value="Сохранить новые ID для этого диалога" vertex="1" style="rounded=0;whiteSpace=wrap;html=0;fillColor=none;strokeColor=none;fontFamily=Arial;fontSize=15;fontColor=#383838;fontStyle=0;align=center;verticalAlign=middle;spacingLeft=0;">
          <mxGeometry x="166" y="587" width="308" height="23" as="geometry" />
        </mxCell>
        <mxCell id="26" parent="1" edge="1" style="strokeColor=#383838;strokeWidth=1.25;dashed=0;endArrow=block;endFill=1;">
          <mxGeometry relative="1" as="geometry">
            <mxPoint x="480" y="618" as="sourcePoint" />
            <mxPoint x="160" y="618" as="targetPoint" />
          </mxGeometry>
        </mxCell>
        <mxCell id="27" parent="1" value="Продолжение с сохранённой точки" vertex="1" style="rounded=0;whiteSpace=wrap;html=0;fillColor=none;strokeColor=none;fontFamily=Arial;fontSize=15;fontColor=#353535;fontStyle=1;align=left;verticalAlign=middle;spacingLeft=10;">
          <mxGeometry x="14" y="643" width="932" height="32" as="geometry" />
        </mxCell>
        <mxCell id="28" parent="1" value="Прочитать состояние новой сессии" vertex="1" style="rounded=0;whiteSpace=wrap;html=0;fillColor=none;strokeColor=none;fontFamily=Arial;fontSize=15;fontColor=#383838;fontStyle=0;align=center;verticalAlign=middle;spacingLeft=0;">
          <mxGeometry x="486" y="685" width="308" height="23" as="geometry" />
        </mxCell>
        <mxCell id="29" parent="1" edge="1" style="strokeColor=#383838;strokeWidth=1.25;dashed=0;endArrow=block;endFill=1;">
          <mxGeometry relative="1" as="geometry">
            <mxPoint x="480" y="716" as="sourcePoint" />
            <mxPoint x="800" y="716" as="targetPoint" />
          </mxGeometry>
        </mxCell>
        <mxCell id="30" parent="1" value="Открыть её поток событий" vertex="1" style="rounded=0;whiteSpace=wrap;html=0;fillColor=none;strokeColor=none;fontFamily=Arial;fontSize=15;fontColor=#383838;fontStyle=0;align=center;verticalAlign=middle;spacingLeft=0;">
          <mxGeometry x="486" y="742" width="308" height="23" as="geometry" />
        </mxCell>
        <mxCell id="31" parent="1" edge="1" style="strokeColor=#383838;strokeWidth=1.25;dashed=0;endArrow=block;endFill=1;">
          <mxGeometry relative="1" as="geometry">
            <mxPoint x="480" y="773" as="sourcePoint" />
            <mxPoint x="800" y="773" as="targetPoint" />
          </mxGeometry>
        </mxCell>
        <mxCell id="32" parent="1" value="Текущее ожидание или новые события" vertex="1" style="rounded=0;whiteSpace=wrap;html=0;fillColor=none;strokeColor=none;fontFamily=Arial;fontSize=15;fontColor=#535353;fontStyle=0;align=center;verticalAlign=middle;spacingLeft=0;">
          <mxGeometry x="486" y="799" width="308" height="23" as="geometry" />
        </mxCell>
        <mxCell id="33" parent="1" edge="1" style="strokeColor=#535353;strokeWidth=1.25;dashed=1;endArrow=block;endFill=1;">
          <mxGeometry relative="1" as="geometry">
            <mxPoint x="800" y="830" as="sourcePoint" />
            <mxPoint x="480" y="830" as="targetPoint" />
          </mxGeometry>
        </mxCell>
        <mxCell id="34" parent="1" value="Для новой реплики: POST …/events" vertex="1" style="rounded=0;whiteSpace=wrap;html=0;fillColor=none;strokeColor=none;fontFamily=Arial;fontSize=15;fontColor=#383838;fontStyle=0;align=center;verticalAlign=middle;spacingLeft=0;">
          <mxGeometry x="486" y="856" width="308" height="23" as="geometry" />
        </mxCell>
        <mxCell id="35" parent="1" edge="1" style="strokeColor=#383838;strokeWidth=1.25;dashed=0;endArrow=block;endFill=1;">
          <mxGeometry relative="1" as="geometry">
            <mxPoint x="480" y="887" as="sourcePoint" />
            <mxPoint x="800" y="887" as="targetPoint" />
          </mxGeometry>
        </mxCell>
      </root>
    </mxGraphModel>
  </diagram>
</mxfile>
```

1. **Экспорт.** `GET /v1/agents/sessions/{session_id}/snapshot` возвращает JSON с подписью HaaS.
2. **Восстановление.** `POST /v1/agents/sessions/restore` принимает скачанный JSON без изменений и заголовок `Idempotency-Key`. HaaS проверяет подпись своим ключом и доступность исходных версий агентов в том же workspace.
3. **Продолжение.** В ответе `201` – новый `session_id` и `id_map` с соответствиями ID участников, ходов, вызовов и файлов. История (`items`) и открытые действия (`required_actions`) доступны по новому `session_id`. Первая подписка на его `events` открывается без `Last-Event-ID` исходной сессии.

| На момент снимка | После восстановления |
|---|---|
| Открытый `ask_user` | Вопрос остаётся в `required_actions` новой сессии. |
| Функция без результата | Возможна новая попытка с тем же `call_id`. Если действие уже выполнено, приложение возвращает сохранённый результат. |
| Принятый результат | Доступен в истории хода. |
| Неизвестный исход внешнего действия | Результат требует сверки с системой, где выполнялось действие. |

Восстановление создаёт отдельную сессию. Если ответ `restore` потерялся, повтор с тем же ключом возвращает её `session_id`.

## Ошибки и повторы

У ошибки запроса есть `error.code` и `error.message`, иногда – `error.param`. У инфраструктурных ошибок `5xx` формат тела может отличаться. `GET …/turns/{turn_id}` может вернуть `200` и ход со статусом `failed`. В этом случае причина сбоя – в `turn.error`.

**Повтор записи.** Если маршрут поддерживает `Idempotency-Key`, повтор одной операции с тем же ключом и эквивалентным телом возвращает прежний результат. Другое тело с тем же ключом даёт `409`. Для каждой новой попытки `claim` нужен отдельный ключ. Результат функции можно повторно передать с теми же данными попытки. Создание workspace не поддерживает ключ. Если ответ потерялся, перед повтором приложение сверяет список пространств.
