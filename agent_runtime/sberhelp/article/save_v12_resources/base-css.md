# Базовый CSS статьи

Источник: skills/build-kb-html/assets/base-article.css. Вставь CSS в style
итогового HTML, не публикуй отдельным файлом и не перепечатывай его в ответ.

Это необязательная CSS-заготовка. Якорные переходы по умолчанию идут без
анимации, чтобы перераскладка при догрузке изображений не сбивала вход в раздел.
Автор свободен подбирать анимацию своей статьи и проверять её холодные переходы.

```css
:root {
    /* Primary palette (blue accent) */
    --primary-accent: hsl(226deg 70% 40% / 100%);
    --primary-major: hsl(226deg 80% 59% / 100%);
    --primary-minor: hsl(226deg 74% 88% / 100%);
    --primary-bg: hsl(226deg 29% 94% / 100%);

    /* Typography */
    --typo-accent: hsl(226deg 37% 12% / 100%);
    --typo-major: hsl(226deg 40% 11% / 85%);
    --typo-minor: hsl(226deg 39% 20% / 70%);
    --typo-hint: hsl(226deg 40% 30% / 25%);
    --typo-inverted: hsl(0deg 0% 100% / 85%);

    /* Neutral */
    --neutral-accent: hsl(226deg 29% 71% / 100%);
    --neutral-major: hsl(226deg 13% 83% / 100%);
    --neutral-minor: hsl(226deg 13% 90% / 100%);
    --neutral-bg: hsl(0deg 0% 98% / 100%);

    /* Success */
    --success-accent: hsl(164deg 70% 34% / 100%);
    --success-major: hsl(164deg 67% 42% / 100%);
    --success-minor: hsl(164deg 65% 60% / 100%);
    --success-bg: hsl(164deg 54% 90% / 100%);

    /* Warning */
    --warning-accent: hsl(40deg 90% 50% / 100%);
    --warning-major: hsl(40deg 90% 60% / 100%);
    --warning-minor: hsl(40deg 90% 77% / 100%);
    --warning-bg: hsl(40deg 90% 86% / 100%);

    /* Danger */
    --danger-accent: hsl(345deg 77% 64% / 100%);
    --danger-major: hsl(345deg 79% 73% / 100%);
    --danger-minor: hsl(345deg 81% 83% / 100%);
    --danger-bg: hsl(345deg 80% 96% / 100%);

    /* Overlay */
    --overlay-hint: hsl(226deg 53% 23% / 10%);
    --overlay-minor: hsl(226deg 22% 38% / 30%);
    --overlay-major: hsl(226deg 30% 25% / 50%);
    --overlay-accent: hsl(226deg 37% 12% / 80%);

    /* Special */
    --search-match: hsl(60deg 100% 66% / 100%);
    --white: hsl(0deg 0% 98% / 100%);
    --new-neutral-empty: hsl(0deg 0% 0% / 0%);
    --new-neutral-minor: hsl(0deg 0% 0% / 4%);
    --new-neutral-major: hsl(0deg 0% 0% / 12%);
    --new-primary-bg: hsl(0deg 0% 100% / 100%);
    --new-minor-bg: hsl(0deg 0% 98% / 100%);
}
* { box-sizing: border-box; }
html { scroll-behavior: auto; }
body {
  margin: 0;
  background: var(--new-minor-bg);
  color: var(--typo-accent);
  font: 16px/1.58 -apple-system, BlinkMacSystemFont, "Segoe UI", Arial, sans-serif;
}
.article-shell {
  max-width: 1040px;
  margin: 0 auto;
  padding: 28px 24px 64px;
}
.article-shell:where(:has(> .decision-panel)) {
  max-width: 1480px;
  padding-right: 392px;
}
.article-shell > main { min-width: 0; }
.article-shell > main > .article-main {
  padding: clamp(20px, 3.4vw, 44px);
  border-radius: 16px;
  background: var(--new-primary-bg);
  box-shadow: 0 10px 30px var(--overlay-hint);
}
.article-shell > .decision-panel {
  position: fixed;
  top: 20px;
  right: max(24px, calc((100vw - 1480px) / 2 + 24px));
  width: 340px;
  max-height: calc(100vh - 40px);
  overflow-y: auto;
  padding: 16px;
  border: 1px solid var(--neutral-minor);
  border-radius: 14px;
  background: var(--new-primary-bg);
  box-shadow: 0 8px 24px var(--overlay-hint);
}
.article-shell > .decision-panel h2 {
  margin: 0 0 10px;
  padding-top: 0;
  border-top: 0;
  font-size: 20px;
}
.article-shell h1, .article-shell h2, .article-shell h3, .article-shell h4 { line-height: 1.25; text-wrap: balance; }
.article-shell h1 { margin: 0 0 10px; font-size: clamp(30px, 4vw, 44px); }
.article-shell h2 {
  margin: 54px 0 20px;
  padding-top: 30px;
  border-top: 1px solid var(--neutral-minor);
  font-size: clamp(24px, 3vw, 31px);
}
.article-shell h3 { margin: 30px 0 14px; font-size: 21px; }
.article-shell h4 { margin: 24px 0 10px; font-size: 17px; }
.article-shell a { color: var(--primary-accent); text-underline-offset: 3px; overflow-wrap: anywhere; }
.article-shell [id] { scroll-margin-top: 18px; }
.article-shell .lead { margin: 0 0 26px; color: var(--typo-minor); font-size: 18px; }
.article-shell .article-layout {
  display: block;
}
.article-shell .article-main { min-width: 0; }
.article-shell .table-scroll { margin: 16px 0 28px; overflow-x: auto; border-radius: 12px; }
.article-shell table { width: 100%; border-collapse: collapse; }
.article-shell th, .article-shell td { padding: 13px 15px; border: 1px solid var(--neutral-minor); text-align: left; vertical-align: top; }
.article-shell thead th { background: var(--neutral-minor); font-weight: 700; }
.article-shell tbody th { font-weight: inherit; }
.article-shell tbody tr:nth-child(even) > :is(th, td) { background: var(--new-minor-bg); }
.article-shell ol, .article-shell ul { padding-left: 24px; }
.article-shell li + li { margin-top: 7px; }
.article-shell .result,
.article-shell .note,
.article-shell .warning,
.article-shell .critical,
.article-shell .phrase {
  margin: 16px 0;
  padding: 14px 17px;
  border-left: 4px solid var(--success-accent);
  border-radius: 8px;
  background: var(--success-bg);
}
.article-shell .note { border-color: var(--primary-major); background: var(--primary-bg); }
.article-shell .warning { border-color: var(--warning-accent); background: var(--warning-bg); }
.article-shell .critical { border-color: var(--danger-accent); background: var(--danger-bg); }
.article-shell .phrase { border-color: var(--neutral-accent); background: var(--neutral-bg); font-style: italic;}
.article-shell .phrase em { color: var(--typo-major); }
.article-shell .choice-grid {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: 12px;
  margin: 16px 0 24px;
}
.article-shell .choice-grid.three { grid-template-columns: repeat(3, minmax(0, 1fr)); }
.article-shell .choice-card {
  padding: 15px 17px;
  border: 1px solid var(--neutral-minor);
  border-radius: 11px;
  background: var(--new-primary-bg);
}
.article-shell .choice-card strong { display: block; margin-bottom: 5px; }
.article-shell .choice-action {
  width: 100%;
  color: var(--typo-accent);
  font: inherit;
  text-align: left;
  cursor: pointer;
}
.article-shell .choice-action:hover,
.article-shell .choice-action:focus-visible {
  border-color: var(--primary-major);
  background: var(--primary-bg);
  outline: 2px solid transparent;
}
.article-shell .choice-action span { display: block; }
.article-shell .choice-static { border-color: var(--neutral-minor); background: var(--new-primary-bg); }
.article-shell .choice-static span { display: block; }
.article-shell .choice-result {
  margin-top: 7px;
  color: var(--typo-minor);
  font-size: 14px;
  font-weight: 500;
}
.article-shell details { margin: 12px 0;}
.article-shell summary {
  padding: 10px 34px 10px 2px;
  color: var(--typo-major);
  font-weight: 650;
  cursor: pointer;
}
.article-shell details > div { padding: 2px 2px 15px; }
.decision-help { margin: 0 0 13px; color: var(--typo-minor); font-size: 14px; }
.decision-question { margin: 12px 0; font-weight: 700; }
.decision-options { display: grid; gap: 8px; }
.decision-button,
.decision-reset {
  width: 100%;
  padding: 11px 12px;
  border: 1px solid var(--success-minor);
  border-radius: 9px;
  background: var(--new-primary-bg);
  color: var(--success-accent);
  font: inherit;
  font-weight: 650;
  text-align: left;
  cursor: pointer;
}
.decision-button:hover,
.decision-button:focus-visible { background: var(--success-bg); outline: 2px solid transparent; }
.article-shell :is(.choice-action, button, a, select, input, summary):focus-visible {
  outline: 3px solid var(--primary-major);
  outline-offset: 3px;
}
.decision-reset {
  margin-top: 14px;
  border-color: var(--neutral-minor);
  color: var(--typo-minor);
  text-align: center;
  font-weight: 500;
}
.decision-path {
  margin: 12px 0 0;
  padding: 10px 0 0;
  border-top: 1px solid var(--neutral-minor);
  color: var(--typo-minor);
  font-size: 13px;
}
.decision-path ol {
  max-height: 190px;
  margin: 6px 0 0;
  padding-left: 20px;
  overflow-y: auto;
}
.decision-outcome { padding: 12px; border-radius: 9px; background: var(--success-bg); }
.decision-status {
  display: inline-block;
  margin-bottom: 8px;
  padding: 4px 8px;
  border-radius: 999px;
  background: var(--success-accent);
  color: var(--new-primary-bg);
  font-size: 12px;
  font-weight: 750;
  letter-spacing: .02em;
  text-transform: uppercase;
}
.decision-finish { margin: 10px 0 0; color: var(--typo-major); font-size: 13px; }
.decision-outcome a { display: inline-block; margin-top: 4px; font-weight: 700; }
.navigator-target:not(tr) { position: relative; }
tr.navigator-target > :first-child { position: relative; }
.navigator-marker {
  position: absolute;
  top: .2em;
  left: -28px;
  width: 20px;
  height: 20px;
  color: var(--success-accent);
  font-size: 20px;
  font-weight: 700;
  line-height: 20px;
  text-align: center;
  pointer-events: none;
}
.navigator-marker::before { content: '→'; }
h1.navigator-target > .navigator-marker,
h3.navigator-target > .navigator-marker,
h4.navigator-target > .navigator-marker {
  top: 50%;
  transform: translateY(-50%);
}
h2.navigator-target > .navigator-marker {
  top: 48px;
  transform: translateY(-50%);
}
tr .navigator-marker { top: 10px; left: -24px; }
.faq-table { min-width: 760px; }
.matrix-table { min-width: 920px; font-size: 14px; }
.source-matrix { max-width: 100%; overflow-x: auto; }
.source-matrix table {
  width: 100% !important;
  min-width: 980px;
  margin: 14px 0 24px;
  font-size: 14px;
}
.source-matrix td { width: auto !important; }
.source-matrix th,
.source-matrix td {
  vertical-align: top !important;
  line-height: 1.48;
}
.source-matrix .matrix-col-restructuring { width: 18% !important; min-width: 190px; }
.source-matrix .matrix-col-repayment { width: 18% !important; min-width: 210px; }
.source-matrix .matrix-col-recommendation { width: 40% !important; min-width: 390px; }
.source-matrix .matrix-col-tech { width: 24% !important; min-width: 280px; }
.source-matrix tbody tr { transition: background-color .15s ease, box-shadow .15s ease; }
.source-matrix tbody tr:hover > :is(th, td) { background-color: var(--success-bg) !important; }
.source-matrix .matrix-col-recommendation::before,
.source-matrix .matrix-col-tech::before {
  display: block;
  margin-bottom: 7px;
  color: var(--typo-major);
  font-size: 12px;
  font-style: normal;
  font-weight: 750;
  letter-spacing: .025em;
  text-transform: uppercase;
}
.source-matrix .matrix-col-recommendation::before { content: "Что сказать клиенту"; }
.source-matrix .matrix-col-tech::before { content: "Фраза перед переводом"; }
.matrix-cell-badges { display: flex; flex-wrap: wrap; gap: 6px; margin: 0 0 9px; }
.matrix-cell-badge {
  display: inline-flex;
  padding: 4px 8px;
  border-radius: 999px;
  background: var(--success-bg);
  color: var(--success-accent);
  font-size: 12px;
  font-weight: 750;
  line-height: 1.2;
}
.matrix-cell-badge.offline { background: var(--warning-bg); color: var(--warning-accent); }
.matrix-cell-badge.tech { background: var(--primary-minor); color: var(--primary-major); }
.matrix-cell-badge.no-tech { background: var(--neutral-minor); color: var(--typo-major); }
.matrix-cell-badge.condition { border-radius: 6px; background: var(--warning-bg); color: var(--warning-accent); }
.source-matrix thead td,
.source-matrix thead th {
  position: sticky;
  top: 0;
  z-index: 4;
  background: var(--success-bg) !important;
  box-shadow: 0 1px 0 var(--success-minor);
}
.source-matrix img { max-width: 100%; height: auto; }
.source-matrix .spoiler {
  margin: 24px 0;
  padding-top: 16px;
  border-top: 1px solid var(--neutral-minor);
}
.source-matrix .spoiler__title {
  margin-bottom: 10px;
  font-size: 18px;
  font-weight: 750;
}
.source-matrix
.source-matrix .html-editor-panel {
  margin: 10px 0;
  padding: 12px 14px;
  border-left: 3px solid var(--neutral-accent);
  background: var(--neutral-bg);
}
.source-matrix .editor-comment { display: none !important; }
.selector-panel {
  margin: 18px 0 28px;
  padding: 18px;
  border: 1px solid var(--success-minor);
  border-radius: 12px;
  background: var(--success-bg);
}
.selector-grid {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: 14px;
}
.selector-grid label { color: var(--typo-major); font-weight: 650; }
.selector-grid select {
  display: block;
  width: 100%;
  margin-top: 6px;
  padding: 10px 11px;
  border: 1px solid var(--neutral-accent);
  border-radius: 8px;
  background: var(--new-primary-bg);
  color: var(--typo-accent);
  font: inherit;
}
.selector-action {
  margin-top: 14px;
  padding: 10px 14px;
  border: 1px solid var(--success-major);
  border-radius: 8px;
  background: var(--success-accent);
  color: var(--new-primary-bg);
  font: inherit;
  font-weight: 700;
  cursor: pointer;
}
.selector-result { margin: 12px 0 0; color: var(--typo-minor); }
.matrix-hit {
  position: relative;
  outline: 4px solid var(--search-match);
  outline-offset: 2px;
  background: var(--warning-bg) !important;
}
.source-matrix tbody tr.matrix-hit > :is(th, td) { background: var(--warning-bg) !important; }
[data-matrix-fields] dt { margin-top: 12px; font-weight: 700; }
[data-matrix-fields] dd { margin: 4px 0 12px; }
.matrix-match-card,
[data-matrix-card] {
  margin: 20px 0 26px;
  padding: 20px;
  border: 1px solid var(--success-minor);
  border-left: 6px solid var(--success-accent);
  border-radius: 14px;
  background: linear-gradient(135deg, var(--success-bg) 0%, var(--new-primary-bg) 70%);
  box-shadow: 0 10px 30px var(--overlay-hint);
}
.matrix-match-card[hidden], [data-matrix-card][hidden] { display: none; }
.matrix-match-title { margin: 0 0 14px; font-size: 20px; }
.matrix-match-badges { display: flex; flex-wrap: wrap; gap: 7px; margin-bottom: 15px; }
.matrix-badge { padding: 5px 9px; border-radius: 999px; background: var(--success-bg); color: var(--success-accent); font-size: 13px; font-weight: 750; }
.matrix-badge.tech { background: var(--primary-minor); color: var(--primary-major); }
.matrix-badge.offline { background: var(--warning-bg); color: var(--warning-accent); }
.matrix-match-grid { display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); gap: 10px 18px; }
.matrix-match-field { padding: 10px 0; border-bottom: 1px solid var(--success-minor); }
.matrix-match-field dt { margin-bottom: 4px; color: var(--typo-minor); font-size: 13px; font-weight: 700; }
.matrix-match-field dd { margin: 0; white-space: pre-line; }
.matrix-match-wide { grid-column: 1 / -1; }
.matrix-match-actions { display: flex; flex-wrap: wrap; gap: 9px; margin-top: 16px; }
.matrix-secondary-action { padding: 9px 12px; border: 1px solid var(--neutral-accent); border-radius: 8px; background: var(--new-primary-bg); color: var(--typo-major); font: inherit; cursor: pointer; }
.matrix-match-actions .selector-action,
.matrix-match-actions .matrix-secondary-action {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  min-height: 42px;
  margin: 0;
  padding: 10px 14px;
  line-height: 1.2;
}
.matrix-source-details { margin: 24px 0 34px; border: 1px solid var(--neutral-accent); border-radius: 12px; background: var(--new-minor-bg); }
.matrix-source-details > summary { padding: 15px 17px; color: var(--typo-accent); font-weight: 700; }
.matrix-source-details > div { padding: 0 17px 18px; }
.product-select {
  width: 100%;
  padding: 11px 12px;
  border: 1px solid var(--success-minor);
  border-radius: 9px;
  background: var(--new-primary-bg);
  color: var(--success-accent);
  font: inherit;
}
.algorithm-map { margin: 30px 0 38px; }
.route-intro { margin: 16px 0 22px; padding: 14px 17px; border: 1px solid var(--primary-minor); border-left: 4px solid var(--primary-major); border-radius: 8px; background: var(--primary-bg); }
.route-section { margin: 28px 0; }
.route-section > h3 { margin-bottom: 10px; }
.route-section > p { margin-top: 0; color: var(--typo-minor); }
.algorithm-map .table-scroll { border: 1px solid var(--neutral-minor); }
.route-table { min-width: 760px; border-collapse: separate; border-spacing: 0; font-size: 14px; line-height: 1.42; }
.route-table th, .route-table td { padding: 12px 14px; border: 0; border-right: 1px solid var(--neutral-minor); border-bottom: 1px solid var(--neutral-minor); }
.route-table th:last-child, .route-table td:last-child { border-right: 0; }
.route-table tr:last-child > * { border-bottom: 0; }
.route-table thead th { background: var(--success-bg); color: var(--success-accent); }
.route-table tbody tr:nth-child(even) td { background: var(--new-minor-bg); }
.route-table tbody tr:hover td { background: var(--success-bg); }
.route-table a { font-weight: 700; }
.route-table .route-stage { width: 24%; font-weight: 700; }
.route-table .route-condition { width: 46%; }
.flag-table .route-stage { width: 30%; }
.flag-table .route-condition { width: 28%; }
.flag-stop { color: var(--danger-accent); font-weight: 700; }
.repayment-matrix { min-width: 940px; font-size: 14px; line-height: 1.42; }
.repayment-matrix th:first-child { width: 18%; }
.repayment-matrix td { width: 27.33%; }
.repayment-matrix td strong { display: block; margin-bottom: 5px; }
.repayment-matrix td a { font-weight: 700; }
.repayment-unavailable { background: var(--warning-bg) !important; }
@media (max-width: 1180px) {
  .article-shell { display: grid; gap: 24px; padding: 20px 18px 48px; }
  .article-shell:has(> .decision-panel) > main { grid-row: 2; }
  .article-shell > .decision-panel {
    position: relative;
    top: auto;
    right: auto;
    width: auto;
    grid-row: 1;
    max-height: none;
    overflow: visible;
    box-shadow: none;
  }
  .article-layout { display: grid; grid-template-columns: 1fr; }
  .decision-panel { position: relative; top: auto; right: auto; width: auto; grid-row: 1; max-height: none; overflow: visible; }
}
@media (max-width: 800px) {
  .article-shell .choice-grid.three { grid-template-columns: 1fr; }
}
@media (max-width: 700px) {
  .article-shell { gap: 16px; padding: 0 0 32px; }
  .article-shell > main > .article-main { padding: 18px 14px 26px; border-radius: 0; box-shadow: none; }
  .article-shell > .decision-panel { margin: 12px 12px 0; }
  .article-shell .choice-grid { grid-template-columns: 1fr; }
  .article-shell th, .article-shell td { min-width: 180px; padding: 11px 12px; }
  .selector-grid { grid-template-columns: 1fr; }
  .matrix-match-grid { grid-template-columns: 1fr; }
  .matrix-match-wide { grid-column: auto; }
  .navigator-marker { left: -14px; }
  tr .navigator-marker { left: -10px; }
}
@media (prefers-reduced-motion: reduce) {
  html { scroll-behavior: auto; }
  .article-shell *, .article-shell *::before, .article-shell *::after {
    animation: none !important;
    transition: none !important;
  }
}

```
