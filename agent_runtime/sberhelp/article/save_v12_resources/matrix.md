# Фильтр исходной матрицы

Опциональный компонент для выбора конкретной строки по данным источника.
Обычной справочной таблице фильтр не требуется. Если конечная ветка
Навигатора обещает решение, она ведёт к точному правилу/строке, а не к общей
таблице с необходимостью заново выбирать. Переходы по независимым темам
оформляй обычной картой ссылок, без обещания законченного решения.

Данные и объединения исходной таблицы сохраняются. Общий код ниже сам
строит логическую сетку с учётом rowspan/colspan и показывает содержимое
найденных ячеек; продуктовые факты в нём не заданы. Извлеки fenced-блок
как текст и вставь inline после разметки.

## DOM-контракт

- Исходная таблица внутри `article.article-main`, с уникальным id.
- В thead одна строка заголовков th, без объединений; у каждого уникальный
  `data-matrix-column` — техническое имя столбца. Смысл заголовков не меняется.
- Каждая строка tbody сохраняет исходные ячейки/объединения, получает уникальный
  id, `data-matrix-rule` и `data-matrix-values` с JSON-объектом значений фильтров.
  Значение наследуется из логической исходной ячейки при rowspan.
- Элемент фильтра `data-matrix-source="id-таблицы"`; при необходимости
  `data-matrix-fallback` с id доступного раздела для ненайденной комбинации.
- В нём select с `data-matrix-filter="имя-столбца"`. У каждого пустой option
  и уникальные непустые значения из источника, без disabled. Все фильтры
  участвуют в data-matrix-values каждой строки; не придумывай значения.
- Там же кнопка `type=button data-matrix-action="find"`, live-статус
  с `data-matrix-status` и `role=status`, и скрытая карточка
  `data-matrix-card`. Внутри карточки: `data-matrix-title`, `dl data-matrix-fields`
  и две кнопки type=button с `data-matrix-action="source"` / `"close"`.

Публичный API — `window.ArticleMatrix`: `find(sourceId)`, `close(sourceId)`,
`getState(sourceId)` и свойство `schemas`. Значения выбираются обычными select;
к исходной строке ведёт кнопка source. Браузерный инструмент проверяет реальные клики, строки, наследование
объединённых ячеек, содержимое результата и ненайденные комбинации. Полная
исходная матрица доступна; закрытие карточки возвращает к выбору.

```javascript
/* Inline after article markup. Product conditions and actions belong to source rows. */
(() => {
  'use strict';
  const require = (ok, message) => { if (!ok) throw new Error('Matrix: ' + message); };
  const record = value => value !== null && typeof value === 'object' && !Array.isArray(value);
  const text = value => typeof value === 'string' && value.trim().length > 0;
  const article = document.querySelector('article.article-main');
  const instances = new Map();
  const schemas = Object.create(null);
  const usable = node => node && article?.contains(node) &&
    !node.closest('.decision-panel,script,style,template,[hidden]');
  const uniqueId = id => text(id) && [...document.querySelectorAll('[id]')].filter(node => node.id === id).length === 1;
  function reveal(node) {
    for (let parent = node.parentElement; parent; parent = parent.parentElement) {
      if (parent.tagName === 'DETAILS') parent.open = true;
    }
    node.scrollIntoView({block: 'start', behavior:
      window.matchMedia('(prefers-reduced-motion: reduce)').matches ? 'auto' : 'smooth'});
  }
  function cleanClone(node) {
    const clone = node.cloneNode(true);
    clone.querySelectorAll('.matrix-ui-only,.navigator-marker,script,style,template').forEach(item => item.remove());
    clone.removeAttribute('id');
    clone.querySelectorAll('[id]').forEach(item => item.removeAttribute('id'));
    return clone;
  }
  function logicalRows(table, width) {
    const result = [];
    for (const body of table.tBodies) {
      const rows = [...body.rows], grid = rows.map(() => []);
      rows.forEach((row, r) => {
        let column = 0;
        for (const cell of row.cells) {
          while (grid[r][column]) column++;
          const height = cell.rowSpan || rows.length - r, span = cell.colSpan;
          require(r + height <= rows.length && column + span <= width, 'cell span exceeds source grid');
          for (let y = r; y < r + height; y++) for (let x = column; x < column + span; x++) {
            require(!grid[y][x], 'overlapping source cells');
            grid[y][x] = cell;
          }
          column += span;
        }
      });
      rows.forEach((row, index) => {
        require(grid[index].length === width && Array.from({length: width}, (_, c) => grid[index][c]).every(Boolean),
          'incomplete logical row ' + row.id);
        result.push({row, cells: grid[index]});
      });
    }
    return result;
  }
  for (const finder of document.querySelectorAll('[data-matrix-source]')) {
    const id = finder.dataset.matrixSource, table = document.getElementById(id);
    require(usable(finder) && uniqueId(id) && usable(table) && table.tagName === 'TABLE',
      'source binding must name one visible article table: ' + id);
    require(!instances.has(id), 'duplicate source binding ' + id);
    const one = selector => {
      const nodes = finder.querySelectorAll(selector);
      require(nodes.length === 1, id + ' needs exactly one ' + selector);
      return nodes[0];
    };
    require(table.tHead?.rows.length === 1, id + ' needs one flat header row');
    const headers = [...table.tHead.rows[0].cells], keys = headers.map(cell => cell.dataset.matrixColumn);
    require(headers.length && headers.every(cell => cell.tagName === 'TH' && cell.colSpan === 1 && cell.rowSpan === 1) &&
      keys.every(text) && new Set(keys).size === keys.length, id + ' needs unique keyed header columns');
    const filters = [...finder.querySelectorAll('select[data-matrix-filter]')];
    const filterKeys = filters.map(select => select.dataset.matrixFilter);
    require(filters.length && new Set(filterKeys).size === filters.length && filterKeys.every(key => keys.includes(key)),
      id + ' has missing or unknown filter keys');
    const options = Object.create(null);
    for (const select of filters) {
      require(!select.disabled && !select.closest('fieldset[disabled]'), id + ' filter is disabled');
      require([...select.options].every(option => !option.value || (!option.disabled && !option.closest('optgroup[disabled]'))),
        id + ' nonempty filter options must be selectable');
      const values = [...select.options].map(option => option.value);
      require(values.includes('') && values.some(text) && new Set(values).size === values.length,
        id + ' filter needs empty and unique value options: ' + select.dataset.matrixFilter);
      options[select.dataset.matrixFilter] = Object.freeze(values.filter(text));
    }
    const rows = logicalRows(table, headers.length);
    require(rows.length, id + ' has no rule rows');
    for (const item of rows) {
      require(usable(item.row) && uniqueId(item.row.id) && item.row.hasAttribute('data-matrix-rule'), id + ' needs visible identified rule rows');
      try { item.values = JSON.parse(item.row.dataset.matrixValues); }
      catch { throw new Error('Matrix: invalid row JSON ' + item.row.id); }
      require(record(item.values) && Object.keys(item.values).length === filterKeys.length &&
        filterKeys.every(key => text(item.values[key]) && options[key].includes(item.values[key])),
      id + ' incomplete row filter values: ' + item.row.id);
    }
    const card = one('[data-matrix-card]'), title = one('[data-matrix-title]');
    const fields = one('dl[data-matrix-fields]'), status = one('[data-matrix-status]');
    const findButton = one('button[data-matrix-action="find"]');
    const sourceButton = one('button[data-matrix-action="source"]');
    const closeButton = one('button[data-matrix-action="close"]');
    require(card.contains(title) && card.contains(fields) && card.contains(sourceButton) && card.contains(closeButton),
      id + ' result fields and actions must be inside its card');
    require([findButton, sourceButton, closeButton].every(button => button.type === 'button'), id + ' actions must be type=button');
    require(status.getAttribute('role') === 'status' || status.hasAttribute('aria-live'), id + ' needs a live status');
    const fallbackId = finder.dataset.matrixFallback, fallback = fallbackId ? document.getElementById(fallbackId) : table;
    require(!fallbackId || (uniqueId(fallbackId) && usable(fallback)), id + ' fallback must be a visible article target');
    let selected = {}, matches = [], active = null;
    const state = () => ({selected: {...selected}, matches: matches.map(item => item.row.id), activeRow: active?.row.id ?? null});
    function close() {
      card.hidden = true;
      rows.forEach(item => item.row.classList.remove('matrix-hit'));
      matches = []; active = null;
      status.replaceChildren();
      return state();
    }
    function find() {
      close();
      selected = Object.fromEntries(filters.map(select => [select.dataset.matrixFilter, select.value]));
      if (Object.values(selected).some(value => !value)) {
        status.textContent = 'Выбери значения всех параметров и нажми «Найти правило».';
        return state();
      }
      matches = rows.filter(item => filterKeys.every(key => item.values[key] === selected[key]));
      if (matches.length !== 1) {
        status.textContent = matches.length ? 'Найдено несколько правил. Уточни параметры; первое правило не выбрано.' : 'Нет точного совпадения. ';
        if (!matches.length) {
          const link = document.createElement('a');
          link.href = '#' + fallback.id;
          link.textContent = fallbackId ? 'Перейти к инструкции для этого случая' : 'Показать полную матрицу';
          link.addEventListener('click', event => { event.preventDefault(); reveal(fallback); });
          status.appendChild(link);
        }
        return state();
      }
      active = matches[0];
      fields.replaceChildren();
      headers.forEach((header, index) => {
        const term = document.createElement('dt'), value = document.createElement('dd');
        term.textContent = cleanClone(header).textContent.trim();
        value.append(...cleanClone(active.cells[index]).childNodes);
        fields.append(term, value);
      });
      title.textContent = 'Найденное правило';
      card.hidden = false;
      active.row.classList.add('matrix-hit');
      status.textContent = 'Найдено одно правило. Полная матрица остаётся доступной.';
      reveal(card);
      return state();
    }
    findButton.addEventListener('click', find);
    closeButton.addEventListener('click', close);
    sourceButton.addEventListener('click', () => { if (active) reveal(active.row); });
    close();
    instances.set(id, {find, close, state});
    schemas[id] = Object.freeze({filters: Object.freeze(options), rows: Object.freeze(rows.map(item =>
      Object.freeze({id: item.row.id, values: Object.freeze({...item.values})})))});
  }
  const instance = id => { require(instances.has(id), 'unknown source ' + id); return instances.get(id); };
  window.ArticleMatrix = Object.freeze({schemas: Object.freeze(schemas),
    find: id => instance(id).find(), close: id => instance(id).close(), getState: id => instance(id).state()});
})();
```
