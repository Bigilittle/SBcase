# HTML-контракт и общий Навигатор

Это необязательная заготовка разметки и общий код интерфейса. Здесь нет готовой статьи,
продуктовых фактов или ответов на задачу. HTML и JavaScript хранятся текстом
в Markdown; Python-файлов в наборе нет.

## Каркас

При необходимости новой оболочки можно использовать каркас ниже и CSS из
`base-css.md`. Существующие пригодные оболочка и интерактив не требуют замены.
`article.article-main` позволяет браузерному инструменту выполнить дополнительные
проверки статьи. Содержательные таблицы сохраняй без потери объединений и ячеек.

Для линейной/диагностической статьи без зависимого дерева оставь `NAVIGATOR`
и `OPTIONAL_SCRIPT` пустыми. Для переключения между независимыми разделами
используй обычные якорные ссылки. Отсутствие Навигатора здесь допустимо.

```html
<!doctype html>
<html lang="ru">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <title>{{TITLE}}</title>
</head>
<body class="{{BODY_CLASS}}">
  <div class="article-shell">
    <main>
      <article class="article-main">
{{ARTICLE_BODY}}
      </article>
    </main>
{{NAVIGATOR}}
  </div>
  <style>
{{BASE_CSS}}
  </style>
{{OPTIONAL_SCRIPT}}
</body>
</html>
```

## Если действительно нужен Навигатор

Помести панель `aside.decision-panel` непосредственно в `.article-shell`
после `main`. Она содержит `#decision-content`, `#decision-path` и кнопку
`#decision-reset`; CSS из `base-css.md` поднимает её перед `main` на узком
экране. Не меняй этот порядок собственным grid/order без проверки 1024/390px.

### Данные Навигатора

Перед общим кодом ниже добавь
`<script id="article-navigator-data" type="application/json">…</script>`.
JSON содержит:

- `start`: ключ первого узла в `nodes`;
- `nodes`: объект по ключам узлов; у каждого `param`, `question`, необязательный
  `target` — существующий id в статье, и массив `options`;
- каждый option: `value`, `label` и ровно одно из `next` (ключ узла)
  или `result` (ключ результата);
- `results`: объект по ключам результата; у каждого `title`, `text`, `target`
  — существующий id в статье.

В этой заготовке переход и подсветка вопроса в основной статье требуют
`node.target`. Без него вопрос работает только в панели; для такого режима
поле остаётся необязательным.

Параметры узлов уникальны; циклов нет. Продуктовые условия, варианты и действия
берутся только из исходника. Все ветки остаются читаемыми в основной статье
без JavaScript. Каждой паре param/value соответствует видимая кнопка статьи
с `data-answer-param` / `data-answer-value`. Не вкладывай в кнопку ссылки.

У карточки более позднего вопроса можно явно задать необязательный
`data-answer-prefix` — JSON-объект предусловий карточки. Скрытый атрибут
не подтверждает факты: единственный явно выбранный ответ — её
`data-answer-param` / `data-answer-value`. Например,
`data-answer-prefix='{"intent":"go"}'` проверяет уже известное намерение,
но не назначает его. Если любое другое предусловие противоречит текущим ответам,
состояние сохраняется и фокус переходит на видимое сообщение о неподходящем
контексте. Неизвестные предусловия не заполняются; применяется только ответ
карточки. Предусловие того же параметра не мешает его явной смене пользователем.
Типы, параметры и значения всего префикса проверяются до изменения состояния.
Если предшествующие ответы ещё неизвестны, поздний выбор сохраняется до их
получения, без добавления этих ответов в путь. Навигатор показывает сообщение
и переводит фокус к недостающему вопросу. Неизвестные предусловия HTML-карточки
хранятся отдельно от ответов и повторно проверяются при уточнении контекста;
несовместимый отложенный выбор удаляется с видимым сообщением. Смена раннего ответа очищает прежние
нижестоящие ответы, включая ожидающие контекста. Для отдельного перехода,
явно устанавливающего несколько фактов, автор пишет собственный обработчик
и вызывает `route()` или `answer(param, value, prefix)`; программные API
поддерживают явно переданные ответы. Это не разрешение выдумывать продуктовые
условия или заполнять неизвестные ответы ради перехода. Неверный JSON,
неизвестные параметры и значения дают видимое сообщение без смены ответов.
Сброс очищает сообщение и путь. Другие HTML, JavaScript и помощники инструментов
можно использовать свободно; эти соглашения относятся только к заготовке ниже.

Браузерная проверка читает этот JSON и проверяет все маршруты через публичный
API `window.ArticleNavigator`. Для другого API покрытие может быть неполным;
это требует подходящей проверки, а не автоматической замены работающего движка.
Если создаёшь новый Навигатор, можно извлечь следующий fenced-блок
как текст и вставить в один inline script после JSON. При вставке JSON экранируй
`<` как `\u003c`, чтобы содержимое статьи не закрывало script.

### Код Навигатора

```javascript
/* Inline after #article-navigator-data. Article knowledge belongs only to its JSON. */
(() => {
  'use strict';

  const data = document.getElementById('article-navigator-data');
  if (!data) throw new Error('Navigator: missing #article-navigator-data');
  const tree = JSON.parse(data.textContent);
  const own = (object, key) => Object.prototype.hasOwnProperty.call(object, key);
  const record = value => value !== null && typeof value === 'object' && !Array.isArray(value);
  const text = value => typeof value === 'string' && value.trim().length > 0;
  const require = (condition, message) => { if (!condition) throw new Error('Navigator: ' + message); };
  require(record(tree) && record(tree.nodes) && record(tree.results), 'expected start, nodes and results');
  require(text(tree.start) && own(tree.nodes, tree.start), 'unknown start node');
  const nodesByParam = new Map();
  const article = document.querySelector('article.article-main');
  const targetExists = id => {
    const target = text(id) && document.getElementById(id);
    return target && article?.contains(target) && !target.closest('.decision-panel,script,style,template,[hidden]');
  };
  for (const [key, node] of Object.entries(tree.nodes)) {
    require(record(node) && text(node.param) && text(node.question), 'invalid node ' + key);
    require(!nodesByParam.has(node.param), 'duplicate param ' + node.param);
    require(node.target === undefined || targetExists(node.target), 'missing node target ' + key);
    require(Array.isArray(node.options) && node.options.length > 0, 'missing options ' + key);
    const values = new Set();
    for (const option of node.options) {
      require(record(option) && text(option.value) && text(option.label), 'invalid option ' + key);
      require(!values.has(option.value), 'duplicate value ' + key + '=' + option.value);
      values.add(option.value);
      require(own(option, 'next') !== own(option, 'result'), 'option needs exactly one next/result ' + key);
      require(own(option, 'next') ? own(tree.nodes, option.next) : own(tree.results, option.result), 'unknown transition ' + key);
    }
    nodesByParam.set(node.param, node);
  }
  for (const [key, result] of Object.entries(tree.results)) {
    require(record(result) && text(result.title) && text(result.text) && targetExists(result.target), 'invalid result ' + key);
  }
  const visited = new Set(), visiting = new Set();
  function checkCycle(key) {
    require(!visiting.has(key), 'cycle at ' + key);
    if (visited.has(key)) return;
    visiting.add(key);
    for (const option of tree.nodes[key].options) if (own(option, 'next')) checkCycle(option.next);
    visiting.delete(key);
    visited.add(key);
  }
  for (const key of Object.keys(tree.nodes)) checkCycle(key);
  const content = document.getElementById('decision-content');
  const pathHost = document.getElementById('decision-path');
  const resetButton = document.getElementById('decision-reset');
  require(content && pathHost && resetButton, 'missing decision-content/path/reset');
  content.setAttribute('role', 'status');
  content.setAttribute('aria-live', 'polite');
  const schema = Object.freeze(Object.fromEntries([...nodesByParam].map(([param, node]) =>
    [param, Object.freeze(node.options.map(option => option.value))])));
  const pendingGuards = new Map();
  let state, currentTarget = null;

  function element(tag, className, value) {
    const node = document.createElement(tag);
    if (className) node.className = className;
    if (value !== undefined) node.textContent = value;
    return node;
  }
  function button(label, className, action) {
    const node = element('button', className, label);
    node.type = 'button';
    node.addEventListener('click', action);
    return node;
  }
  function descendants(node, params = new Set()) {
    if (params.has(node.param)) return params;
    params.add(node.param);
    for (const option of node.options) if (own(option, 'next')) descendants(tree.nodes[option.next], params);
    return params;
  }
  function walk(params) {
    const answers = Object.assign(Object.create(null), params), path = [];
    function finish(question, result) {
      const keep = new Set(path.map(item => item.param));
      if (question !== null) for (const param of descendants(tree.nodes[question])) keep.add(param);
      for (const param of Object.keys(answers)) if (!keep.has(param)) delete answers[param];
      return {answers, path, question, result};
    }
    let key = tree.start;
    while (true) {
      const node = tree.nodes[key];
      if (!own(params, node.param)) return finish(key, null);
      const value = params[node.param];
      const option = node.options.find(item => item.value === value);
      answers[node.param] = value;
      path.push({key, param: node.param, question: node.question, value, label: option.label});
      if (own(option, 'result')) return finish(null, option.result);
      key = option.next;
    }
  }
  function clearTarget() {
    document.querySelectorAll('.navigator-marker').forEach(marker => marker.remove());
    document.querySelectorAll('.navigator-target').forEach(target => target.classList.remove('navigator-target'));
    currentTarget = null;
  }
  function markTarget(id, scroll) {
    clearTarget();
    if (!id) return;
    const target = document.getElementById(id);
    const marker = element('span', 'navigator-marker');
    marker.setAttribute('aria-label', 'Текущий шаг');
    marker.title = 'Текущий шаг';
    target.classList.add('navigator-target');
    (target.tagName === 'TR' ? target.cells[0] : target).appendChild(marker);
    currentTarget = id;
    if (scroll) target.scrollIntoView({block: 'start', behavior: 'auto'});
  }
  function render(params, scroll, mark = true) {
    state = walk(params);
    clearTarget();
    content.replaceChildren();
    pathHost.replaceChildren();
    pathHost.appendChild(element('p', '', 'Пройденный путь'));
    const list = element('ol');
    for (const item of state.path) list.appendChild(element('li', '', item.question + ' — ' + item.label));
    pathHost.appendChild(list);
    let target;
    if (state.question !== null) {
      const node = tree.nodes[state.question];
      content.appendChild(element('p', 'decision-question', node.question));
      if (node.hint) content.appendChild(element('p', 'decision-help', node.hint));
      const options = element('div', 'decision-options');
      for (const option of node.options) options.appendChild(button(option.label, 'decision-button', () => answer(node.param, option.value)));
      content.appendChild(options);
      target = node.target;
    } else {
      const result = tree.results[state.result];
      const box = element('div', 'decision-outcome');
      box.appendChild(element('span', 'decision-status', 'Ветка Навигатора завершена'));
      box.appendChild(element('h3', '', result.title));
      box.appendChild(element('p', '', result.text));
      box.appendChild(element('p', 'decision-finish', 'В этой ветке больше нет вопросов.'));
      const jump = element('a', '', 'Показать выбранный результат');
      jump.href = '#' + result.target;
      jump.addEventListener('click', event => {
        event.preventDefault();
        markTarget(result.target, true);
      });
      jump.dataset.navigatorTarget = result.target;
      box.appendChild(jump);
      content.appendChild(box);
      target = result.target;
    }
    document.querySelectorAll('button[data-answer-param][data-answer-value]').forEach(card => {
      card.setAttribute('aria-pressed', String(state.answers[card.dataset.answerParam] === card.dataset.answerValue));
    });
    if (mark) markTarget(target, scroll);
    return getState();
  }
  function route(params = {}, options = {}) {
    require(record(params) && record(options), 'route expects parameter and option objects');
    const normalized = Object.create(null);
    for (const [param, value] of Object.entries(params)) {
      require(nodesByParam.has(param), 'unknown parameter ' + param);
      require(typeof value === 'string' || typeof value === 'number' || typeof value === 'boolean', 'invalid value ' + param);
      normalized[param] = String(value);
      require(schema[param].includes(normalized[param]), 'unknown value ' + param + '=' + value);
    }
    pendingGuards.clear();
    return render(normalized, options.scroll !== false);
  }
  function notice(message, focus = false) {
    content.querySelector('.decision-notice')?.remove();
    const node = content.appendChild(element('p', 'decision-notice', message));
    if (focus) {
      node.tabIndex = -1;
      node.focus({preventScroll: true});
      node.scrollIntoView({block: 'center', behavior: 'auto'});
    }
  }
  function applyAnswer(answers, param) {
    const result = route(answers);
    if (!result.path.some(item => item.param === param)) {
      notice(own(result.answers, param) ? 'Ответ сохранён. Сначала ответьте на предыдущие вопросы Навигатора.' :
        'Ответ не относится к текущей ветке. Измените предыдущие ответы Навигатора.');
      const prompt = content.querySelector('.decision-question');
      if (prompt) {
        prompt.tabIndex = -1;
        prompt.focus({preventScroll: true});
        prompt.scrollIntoView({block: 'center', behavior: 'auto'});
      }
    }
    return result;
  }
  function answer(param, value, prefix = {}) {
    require(nodesByParam.has(param), 'unknown parameter ' + param);
    require(record(prefix), 'answer prefix must be an object');
    const normalized = String(value);
    require(schema[param].includes(normalized), 'unknown value ' + param + '=' + value);
    const updates = Object.assign(Object.create(null), prefix);
    updates[param] = normalized;
    const guards = new Map([...pendingGuards].filter(([key]) => !own(updates, key)));
    const answers = Object.assign(Object.create(null), state.answers);
    for (const param of Object.keys(updates)) {
      if (!own(state.answers, param) || state.answers[param] === String(updates[param])) continue;
      for (const later of descendants(nodesByParam.get(param))) if (later !== param) delete answers[later];
    }
    Object.assign(answers, updates);
    let conflict = false;
    for (const [key, guard] of guards) {
      if (answers[key] !== guard.value || !guard.entries.some(([key, value]) => own(answers, key) && String(answers[key]) !== value)) continue;
      for (const later of descendants(nodesByParam.get(key))) if (!own(updates, later)) delete answers[later];
      conflict = true;
    }
    const result = applyAnswer(answers, param);
    for (const [key, guard] of guards) {
      if (result.answers[key] === guard.value && guard.entries.some(([key]) => !own(result.answers, key))) pendingGuards.set(key, guard);
    }
    if (conflict) notice('Сохранённый ответ карточки не подходит к выбранному контексту. Выберите ответ заново.', true);
    return result;
  }
  function reset() {
    pendingGuards.clear();
    return render({}, false, false);
  }
  function getState() {
    return {answers: {...state.answers}, path: state.path.map(item => ({...item})),
      question: state.question, result: state.result, target: currentTarget};
  }
  resetButton.addEventListener('click', reset);
  document.querySelectorAll('button[data-answer-param][data-answer-value]').forEach(card => {
    require(nodesByParam.has(card.dataset.answerParam) && schema[card.dataset.answerParam].includes(card.dataset.answerValue), 'body choice not in schema');
    card.addEventListener('click', () => {
      const param = card.dataset.answerParam, value = card.dataset.answerValue;
      if (!card.hasAttribute('data-answer-prefix')) return answer(param, value);
      try {
        const prefix = JSON.parse(card.dataset.answerPrefix);
        require(record(prefix), 'card prefix must be an object');
        const entries = Object.entries(prefix);
        for (const [key, item] of entries) {
          require(nodesByParam.has(key), 'unknown parameter ' + key);
          require(['string', 'number', 'boolean'].includes(typeof item) && schema[key].includes(String(item)), 'invalid value ' + key);
        }
        if (entries.some(([key, item]) => key !== param && own(state.answers, key) && state.answers[key] !== String(item))) {
          notice('Карточка не подходит к выбранному контексту. Измените предыдущие ответы Навигатора.', true);
          return;
        }
        const result = answer(param, value);
        const guard = entries.filter(([key]) => key !== param).map(([key, item]) => [key, String(item)]);
        if (result.answers[param] === value && guard.some(([key]) => !own(result.answers, key))) {
          pendingGuards.set(param, {value, entries: guard});
        }
        return result;
      } catch {
        notice('Не удалось применить контекст карточки. Ответьте на вопросы Навигатора.', true);
      }
    });
  });
  reset();
  window.ArticleNavigator = Object.freeze({route, answer, reset, getState, schema});
})();
```
