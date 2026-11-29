"use strict";

const api = "/api/v1";
const pageSize = 25;
const integer = new Intl.NumberFormat("ru-RU", { maximumFractionDigits: 0 });
const decimal = new Intl.NumberFormat("ru-RU", { maximumFractionDigits: 2 });
const percentage = new Intl.NumberFormat("ru-RU", {
  style: "percent",
  maximumFractionDigits: 1,
});
const storeCollator = new Intl.Collator("ru", { numeric: true });
const riskNames = {
  high: "Высокий",
  medium: "Средний",
  low: "Низкий",
  none: "Нет риска",
};
const statusNames = {
  open: "Открыта",
  confirmed: "Подтверждена",
  dismissed: "Отклонена",
  resolved: "Устранена",
};
const actions = {
  confirmed: "Подтвердить",
  dismissed: "Отклонить",
  resolved: "Отметить устранение",
};
const reasonNames = {
  price_difference: "Цены различаются",
  label_missing: "Нет ценника",
  cash_price_missing: "Нет кассовой цены",
  source_conflict: "Конфликт источников",
  print_pending: "Нет отметки о печати",
  print_late: "Ценник напечатан с опозданием",
  print_time_invalid: "Ошибка времени печати",
  complaint: "Обращение о цене",
  repeated_complaints: "Повторные обращения",
};
const labelTypeNames = {
  regular: "Обычный",
  promo: "Акционный",
  promotion: "Акционный",
  промо: "Акционный",
  акция: "Акционный",
  акционный: "Акционный",
  акционная: "Акционный",
};
const directionNames = {
  cash_higher: "Касса дороже ценника",
  cash_lower: "Касса дешевле ценника",
};
const comparisonNames = {
  no_data: "Нет данных",
  missing_price: "Нет одной из цен",
  blocked: "Сравнение заблокировано",
  matched: "Цены совпадают",
  mismatch: "Цены различаются",
};
const printStateNames = {
  unavailable: "Печать недоступна",
  waiting: "Ожидается печать",
  overdue: "Срок печати истёк",
  printed_on_time: "Напечатано в срок",
  printed_late: "Напечатано с опозданием",
  invalid: "Некорректная отметка печати",
};
const qualityNames = {
  comparable: "Сопоставимые цены",
  missing_price: "Нет одной из цен",
  conflict: "Конфликт версий",
  invalid: "Некорректные данные",
  discrepancy: "Расхождение",
};
const sourceNames = {
  labels: "Ценники",
  cash_prices: "Кассовые цены",
  complaints: "Обращения",
};
const issueMessages = {
  "Required value is missing": "Пропущено обязательное значение.",
  "Expected a non-negative price fitting NUMERIC(18, 2)":
    "Укажите неотрицательную цену с точностью до копеек.",
  "Expected a valid date and time": "Укажите корректные дату и время.",
  "Expected a valid identifier": "Некорректный идентификатор, например дробь, отрицательное число или служебное значение.",
  "Identifier is outside the participant catalog": "Идентификатор отсутствует в справочнике набора участников.",
  "Expected a regular or promotional label type": "Укажите обычный или акционный тип ценника.",
  "Date outside the observation period": "Дата вне периода наблюдения.",
  outside_observation_period: "Вне периода наблюдения.",
  "Identical duplicate skipped":
    "Строка пропущена, поскольку полностью дублирует предыдущую.",
  "Conflicting records share an identity":
    "Для одного ключа найдены записи с разными значениями.",
};
const fields = {
  row_number: "Строка",
  store_id: "Магазин",
  product_id: "Товар",
  price_label: "Цена на ценнике",
  label_type: "Тип ценника",
  changed_at: "Ценник изменён",
  printed_at: "Печать",
  source: "Источник",
  cash_price: "Цена на кассе",
  active_from: "Цена действует с",
  source_price_list: "Прайс-лист",
  case_id: "Номер обращения",
  complaint_time: "Дата обращения",
  text: "Текст обращения",
};
const views = ["overview", "checks", "imports"];
const filters = ["store_id", "product_id", "risk", "status", "current"];
const url = new URL(location.href);
const el = (id) => document.getElementById(id);
const navItems = Array.from(document.querySelectorAll("[data-view]")).filter(
  (item) => views.includes(item.dataset.view),
);
const batchSelect = el("batch-select");
const filterForm = el("check-filters");
const uploadForm = el("upload-form");
const detailDialog = el("detail-dialog");

const state = {
  view: views.includes(url.searchParams.get("view"))
    ? url.searchParams.get("view")
    : "overview",
  batch: null,
  batches: new Map(),
  latestBatches: [],
  lookups: new Map(),
  checkOffset: 0,
  issueOffset: 0,
  importOffset: 0,
  detailId: null,
  detailTrigger: null,
  detailVersion: 0,
  mutating: false,
  day: null,
  priorityStore: "",
  heatMode: "risk",
  shiftStore: "",
  incidentOpen: null,
  replayToken: 0,
  replayTimer: 0,
  replayDetail: null,
};

function node(tag, text, classes) {
  const element = document.createElement(tag);
  if (text !== undefined && text !== null) element.textContent = String(text);
  if (classes) element.className = classes;
  return element;
}

const skeletonTokens = new Map();

function bone(kind = "skeleton-line") {
  const element = node("span", undefined, `skeleton ${kind}`);
  element.setAttribute("aria-hidden", "true");
  return element;
}

const LOADER_DELAY_MS = 100;
const SKELETON_DELAY_MS = 1000;

function scheduleSkeleton(key, paint) {
  const token = (skeletonTokens.get(key) ?? 0) + 1;
  skeletonTokens.set(key, token);
  clearTimeout(skeletonTokens.get(`${key}:timer`));
  clearTimeout(skeletonTokens.get(`${key}:late`));
  skeletonTokens.set(
    `${key}:timer`,
    setTimeout(() => {
      if (skeletonTokens.get(key) !== token) return;
      paint();
    }, LOADER_DELAY_MS),
  );
}

function schedulePending(key, showStatus, paint) {
  const token = (skeletonTokens.get(key) ?? 0) + 1;
  skeletonTokens.set(key, token);
  clearTimeout(skeletonTokens.get(`${key}:timer`));
  clearTimeout(skeletonTokens.get(`${key}:late`));
  skeletonTokens.set(
    `${key}:timer`,
    setTimeout(() => {
      if (skeletonTokens.get(key) !== token) return;
      showStatus();
    }, LOADER_DELAY_MS),
  );
  skeletonTokens.set(
    `${key}:late`,
    setTimeout(() => {
      if (skeletonTokens.get(key) !== token) return;
      paint();
    }, SKELETON_DELAY_MS),
  );
}

function cancelSkeleton(key) {
  skeletonTokens.set(key, (skeletonTokens.get(key) ?? 0) + 1);
  clearTimeout(skeletonTokens.get(`${key}:timer`));
  clearTimeout(skeletonTokens.get(`${key}:late`));
}

function settlePending(lookupKey, controller, dismiss, ...skeletonKeys) {
  if (state.lookups.get(lookupKey) !== controller) return;
  const keys = skeletonKeys.length ? skeletonKeys : [lookupKey];
  for (const key of keys) cancelSkeleton(key);
  dismiss?.();
}

function showLoading(id, text) {
  message(id, text);
}

function hideLoading(id, text) {
  const target = el(id);
  if (!target || target.textContent !== text) return;
  message(id, "");
}

function showIncidentLoading() {
  const result = el("incident-result");
  if (!result) return;
  result.replaceChildren(node("p", "Ищем группы…", "empty-state"));
}

function hideIncidentLoading() {
  const result = el("incident-result");
  const line = result?.firstElementChild;
  if (
    !line ||
    result.childElementCount !== 1 ||
    !line.matches("p.empty-state") ||
    line.textContent !== "Ищем группы…"
  ) {
    return;
  }
  result.replaceChildren();
}

function metricSkeletons() {
  return Array.from({ length: 4 }, () => {
    const card = node("article", undefined, "metric-card");
    card.setAttribute("aria-hidden", "true");
    card.append(
      bone("skeleton-line skeleton-line--short"),
      bone("skeleton-value"),
      bone("skeleton-line"),
    );
    return card;
  });
}

function prioritySkeletons(count = 3) {
  return Array.from({ length: count }, () => {
    const item = node("li", undefined, "priority-item");
    item.setAttribute("aria-hidden", "true");
    const main = node("div", undefined, "priority-main");
    main.append(
      bone("skeleton-line skeleton-line--title"),
      bone("skeleton-line"),
      bone("skeleton-line skeleton-line--long"),
    );
    item.append(main, bone("skeleton-button"));
    return item;
  });
}

function tableSkeletons(columns, rows = 6) {
  const fragment = document.createDocumentFragment();
  for (let rowIndex = 0; rowIndex < rows; rowIndex += 1) {
    const row = node("tr");
    row.setAttribute("aria-hidden", "true");
    for (let column = 0; column < columns; column += 1) {
      const tableCell = node("td");
      tableCell.append(
        bone(column === columns - 1 ? "skeleton-dot" : "skeleton-line"),
      );
      row.append(tableCell);
    }
    fragment.append(row);
  }
  return fragment;
}

function heatSkeleton() {
  const wrap = node("div", undefined, "skeleton-heat");
  wrap.setAttribute("aria-hidden", "true");
  for (let rowIndex = 0; rowIndex < 6; rowIndex += 1) {
    const row = node("div", undefined, "skeleton-heat-row");
    row.append(bone("skeleton-heat-label"));
    for (let column = 0; column < 12; column += 1)
      row.append(bone("skeleton-heat-cell"));
    wrap.append(row);
  }
  return wrap;
}

function batchSkeletons(count = 3) {
  return Array.from({ length: count }, () => {
    const row = node("article", undefined, "batch-item");
    row.setAttribute("aria-hidden", "true");
    const summary = node("div", undefined, "batch-summary");
    summary.append(
      bone("skeleton-line skeleton-line--title"),
      bone("skeleton-line"),
      bone("skeleton-line skeleton-line--long"),
    );
    row.append(summary, bone("skeleton-button"));
    return row;
  });
}

function incidentSkeletons(count = 2) {
  return Array.from({ length: count }, () => {
    const block = node("section", undefined, "compare-group");
    block.setAttribute("aria-hidden", "true");
    block.append(
      bone("skeleton-line skeleton-line--title"),
      bone("skeleton-line skeleton-line--long"),
    );
    return block;
  });
}

function paintMetricSkeletons() {
  const grid = el("overview-metrics");
  if (!grid) return;
  grid.setAttribute("aria-busy", "true");
  grid.replaceChildren(...metricSkeletons());
}

function paintStoreSkeletons() {
  const body = el("store-rows");
  if (!body) return;
  body.setAttribute("aria-busy", "true");
  body.replaceChildren(tableSkeletons(6, 5));
}

function paintPrioritySkeletons() {
  const list = el("priority-list");
  if (!list) return;
  list.setAttribute("aria-busy", "true");
  list.replaceChildren(...prioritySkeletons(3));
}

function paintHeatSkeletons() {
  const board = el("heatmap");
  if (!board) return;
  board.setAttribute("aria-busy", "true");
  board.replaceChildren(heatSkeleton());
}

function paintShiftSkeletons() {
  const list = el("shift-list");
  if (!list) return;
  list.setAttribute("aria-busy", "true");
  list.replaceChildren(...prioritySkeletons(2));
}

function paintIncidentSkeletons() {
  const result = el("incident-result");
  if (!result) return;
  result.setAttribute("aria-busy", "true");
  result.replaceChildren(...incidentSkeletons(2));
}

function paintCheckSkeletons() {
  const table = el("check-rows");
  if (!table) return;
  table.setAttribute("aria-busy", "true");
  table.replaceChildren(tableSkeletons(9, 6));
}

function paintImportSkeletons() {
  const table = el("import-batches");
  if (!table) return;
  table.setAttribute("aria-busy", "true");
  table.replaceChildren(...batchSkeletons(3));
}

function paintIssueSkeletons() {
  const table = el("issue-rows");
  if (!table) return;
  table.setAttribute("aria-busy", "true");
  table.replaceChildren(tableSkeletons(5, 4));
}

function paintBootSkeletons() {
  if (state.batch) return;
  if (state.view === "checks") {
    message("check-empty", "");
    paintCheckSkeletons();
    return;
  }
  if (state.view === "imports") {
    message("import-history-empty", "");
    message("issue-empty", "");
    paintImportSkeletons();
    paintIssueSkeletons();
    return;
  }
  message("overview-empty", "");
  message("priority-empty", "");
  message("heatmap-empty", "");
  message("shift-empty", "");
  paintMetricSkeletons();
  paintPrioritySkeletons();
  paintHeatSkeletons();
  paintStoreSkeletons();
  paintShiftSkeletons();
  paintIncidentSkeletons();
}

function button(text, style = "ghost") {
  const element = node("button", text, `button button--${style}`);
  element.type = "button";
  return element;
}

let openMenu = null;

function closeRowMenu() {
  if (!openMenu) return;
  openMenu.panel.hidden = true;
  openMenu.trigger.setAttribute("aria-expanded", "false");
  openMenu.trigger.removeAttribute("data-state");
  openMenu = null;
}

function positionRowMenu(trigger, panel) {
  const rect = trigger.getBoundingClientRect();
  if (
    !trigger.isConnected ||
    rect.bottom <= 0 ||
    rect.top >= window.innerHeight ||
    rect.right <= 0 ||
    rect.left >= window.innerWidth
  ) {
    closeRowMenu();
    return;
  }
  const width = panel.offsetWidth;
  const height = panel.offsetHeight;
  let top = rect.bottom + 6;
  let left = rect.right - width;
  if (left < 12) left = 12;
  if (left + width > window.innerWidth - 12)
    left = Math.max(12, window.innerWidth - 12 - width);
  if (top + height > window.innerHeight - 12)
    top = Math.max(12, rect.top - height - 6);
  panel.style.top = `${top}px`;
  panel.style.left = `${left}px`;
}

function openRowMenu(trigger, panel, { focus = false } = {}) {
  closeRowMenu();
  panel.hidden = false;
  trigger.setAttribute("aria-expanded", "true");
  trigger.dataset.state = "open";
  openMenu = { trigger, panel };
  positionRowMenu(trigger, panel);
  if (focus && openMenu) {
    panel.querySelector("button:not(:disabled)")?.focus({ preventScroll: true });
  }
}

function rowMenu(label, items) {
  const wrap = node("span", undefined, "row-menu");
  const trigger = node("button", undefined, "row-menu-trigger");
  trigger.type = "button";
  trigger.setAttribute("aria-label", label);
  trigger.setAttribute("aria-haspopup", "menu");
  trigger.setAttribute("aria-expanded", "false");
  trigger.innerHTML =
    '<svg class="menu-icon" viewBox="-1 -1 16 16" aria-hidden="true"><path fill="currentColor" d="M3.5 7A1.25 1.25 0 1 1 1 7a1.25 1.25 0 0 1 2.5 0Zm4.75 0A1.25 1.25 0 1 1 7 7a1.25 1.25 0 0 1 2.5 0ZM14 7a1.25 1.25 0 1 1-2.5 0A1.25 1.25 0 0 1 14 7Z"/></svg>';
  const tip = node("span", label, "row-menu-tip");
  tip.setAttribute("role", "tooltip");
  const panel = node("div", undefined, "row-menu-panel");
  panel.hidden = true;
  panel.setAttribute("role", "menu");
  panel.setAttribute("aria-label", label);
  for (const item of items) {
    const action = node("button", item.label, "row-menu-item");
    action.type = "button";
    action.setAttribute("role", "menuitem");
    if (item.disabled) action.disabled = true;
    action.addEventListener("click", () => {
      closeRowMenu();
      item.onSelect?.(trigger);
    });
    panel.append(action);
  }
  trigger.addEventListener("click", (event) => {
    event.stopPropagation();
    if (trigger.getAttribute("aria-expanded") === "true") {
      closeRowMenu();
      trigger.focus();
    } else openRowMenu(trigger, panel);
  });
  trigger.addEventListener("keydown", (event) => {
    if (event.key === "ArrowDown") {
      event.preventDefault();
      openRowMenu(trigger, panel, { focus: true });
    }
  });
  panel.addEventListener("keydown", (event) => {
    const buttons = [...panel.querySelectorAll("button:not(:disabled)")];
    const index = buttons.indexOf(document.activeElement);
    if (event.key === "ArrowDown" || event.key === "ArrowUp") {
      event.preventDefault();
      const next =
        event.key === "ArrowDown"
          ? (index + 1) % buttons.length
          : (index - 1 + buttons.length) % buttons.length;
      buttons[next]?.focus();
    } else if (event.key === "Tab") closeRowMenu();
  });
  wrap.append(trigger, tip, panel);
  return { wrap, trigger, panel };
}

function bindFloating(field) {
  const control = field.querySelector("input, textarea");
  const label = field.querySelector(".floating-field-label");
  if (!control || !label || field.dataset.bound === "true") return;
  field.dataset.bound = "true";
  const sync = () => {
    const floated =
      document.activeElement === control || String(control.value ?? "").length > 0;
    label.dataset.floated = floated ? "true" : "false";
    control.classList.toggle("is-floated", floated);
  };
  control.addEventListener("focus", sync);
  control.addEventListener("blur", sync);
  control.addEventListener("input", sync);
  control.addEventListener("change", sync);
  sync();
}

function bindFloatingFields(root = document) {
  root.querySelectorAll(".floating-field").forEach(bindFloating);
}

function floatingControl(labelText, control) {
  if (!control.id) control.id = `field-${Math.random().toString(36).slice(2)}`;
  control.placeholder = " ";
  const label = node("label", labelText, "floating-field-label");
  label.htmlFor = control.id;
  const field = node("div", undefined, "floating-field");
  field.append(control, label);
  bindFloating(field);
  if (control instanceof HTMLInputElement && control.type === "number") enhanceNumber(control);
  return field;
}

function option(value, label) {
  return new Option(label, value);
}

const selectChevron =
  '<svg viewBox="0 0 14 14" aria-hidden="true"><path fill="currentColor" fill-rule="evenodd" d="M6.47 11.78a.75.75 0 0 0 1.06 0l4.5-4.5a.75.75 0 0 0-1.06-1.06L7.5 9.94V2.75a.75.75 0 0 0-1.5 0v7.19L2.53 6.22a.75.75 0 0 0-1.06 1.06l4.5 4.5Z"/></svg>';
const selectCheck =
  '<svg class="custom-select-check" viewBox="0 0 14 14" aria-hidden="true"><path fill="currentColor" fill-rule="evenodd" d="M11.78 3.22a.75.75 0 0 1 0 1.06l-5.5 5.5a.75.75 0 0 1-1.06 0l-2.5-2.5a.75.75 0 1 1 1.06-1.06L5.75 8.19l4.97-4.97a.75.75 0 0 1 1.06 0Z"/></svg>';

let openSelect = null;

function closeCustomSelect() {
  if (!openSelect) return;
  openSelect.menu.hidden = true;
  openSelect.trigger.setAttribute("aria-expanded", "false");
  openSelect.root.classList.remove("is-open");
  openSelect = null;
}

function enhanceSelect(select) {
  if (select.dataset.enhanced === "true") return;
  select.dataset.enhanced = "true";
  const field = select.closest(".field") || select.parentElement;
  const labelText = [...field.childNodes]
    .filter((item) => item.nodeType === Node.TEXT_NODE)
    .map((item) => item.textContent.trim())
    .filter(Boolean)
    .join(" ");
  for (const item of [...field.childNodes]) {
    if (item.nodeType === Node.TEXT_NODE && item.textContent.trim()) item.remove();
  }
  if (field.tagName === "LABEL") field.removeAttribute("for");

  const root = node("div", undefined, "custom-select");
  const trigger = node("button", undefined, "custom-select-trigger");
  trigger.type = "button";
  trigger.setAttribute("aria-haspopup", "listbox");
  trigger.setAttribute("aria-expanded", "false");
  const copy = node("span", undefined, "custom-select-copy");
  const label = node("span", labelText || "Выберите", "custom-select-label");
  const value = node("span", "", "custom-select-value");
  copy.append(label, value);
  const chevron = node("span", undefined, "custom-select-chevron");
  chevron.innerHTML = selectChevron;
  trigger.append(copy, chevron);
  const menu = node("div", undefined, "custom-select-menu thin-scroll");
  menu.hidden = true;
  menu.setAttribute("role", "listbox");
  if (labelText) menu.setAttribute("aria-label", labelText);

  select.classList.add("custom-select-native");
  select.hidden = true;
  select.tabIndex = -1;
  select.setAttribute("aria-hidden", "true");
  field.classList.add("custom-select-field");
  root.append(trigger, menu);
  select.after(root);

  const refresh = () => {
    const current = select.options[select.selectedIndex];
    const text = current?.textContent?.trim() ?? "";
    value.textContent = text;
    root.classList.toggle("is-floated", Boolean(text));
    trigger.disabled = select.disabled;
    root.classList.toggle("is-disabled", select.disabled);
    if (!menu.hidden) paintMenu();
  };

  function paintMenu() {
    const active = select.selectedIndex;
    menu.replaceChildren(
      ...[...select.options].map((item, index) => {
        const choice = node("button", undefined, "custom-select-option");
        choice.type = "button";
        choice.setAttribute("role", "option");
        const selected = index === active;
        choice.setAttribute("aria-selected", selected ? "true" : "false");
        choice.classList.toggle("is-active", selected);
        choice.append(node("span", item.textContent, "custom-select-option-text"));
        if (selected) choice.insertAdjacentHTML("beforeend", selectCheck);
        choice.addEventListener("click", () => {
          select.selectedIndex = index;
          select.dispatchEvent(new Event("change", { bubbles: true }));
          refresh();
          closeCustomSelect();
          trigger.focus();
        });
        return choice;
      }),
    );
  }

  function placeMenu() {
    const rect = trigger.getBoundingClientRect();
    const below = window.innerHeight - rect.bottom - 16;
    const above = rect.top - 16;
    const openUp = below < 180 && above > below;
    const room = Math.max(120, Math.min(260, openUp ? above : below));
    menu.style.left = `${Math.max(12, Math.min(rect.left, window.innerWidth - rect.width - 12))}px`;
    menu.style.width = `${rect.width}px`;
    menu.style.maxHeight = `${room}px`;
    if (openUp) {
      menu.style.top = "auto";
      menu.style.bottom = `${window.innerHeight - rect.top + 8}px`;
    } else {
      menu.style.bottom = "auto";
      menu.style.top = `${rect.bottom + 8}px`;
    }
  }

  function openMenu() {
    if (select.disabled) return;
    closeDateField();
    closeCustomSelect();
    paintMenu();
    menu.hidden = false;
    trigger.setAttribute("aria-expanded", "true");
    root.classList.add("is-open");
    openSelect = { root, trigger, menu, placeMenu };
    placeMenu();
    menu.querySelector(".is-active")?.scrollIntoView({ block: "nearest" });
  }

  trigger.addEventListener("click", () => {
    if (trigger.getAttribute("aria-expanded") === "true") closeCustomSelect();
    else openMenu();
  });
  trigger.addEventListener("keydown", (event) => {
    if (event.key === "ArrowDown" || event.key === "ArrowUp") {
      event.preventDefault();
      openMenu();
    }
  });
  select.addEventListener("focus", () => trigger.focus());

  const valueDesc = Object.getOwnPropertyDescriptor(HTMLSelectElement.prototype, "value");
  const disabledDesc = Object.getOwnPropertyDescriptor(HTMLSelectElement.prototype, "disabled");
  Object.defineProperty(select, "value", {
    configurable: true,
    get() {
      return valueDesc.get.call(select);
    },
    set(next) {
      valueDesc.set.call(select, next);
      refresh();
    },
  });
  Object.defineProperty(select, "disabled", {
    configurable: true,
    get() {
      return disabledDesc.get.call(select);
    },
    set(next) {
      disabledDesc.set.call(select, next);
      refresh();
    },
  });
  new MutationObserver(refresh).observe(select, { childList: true, subtree: true });
  select._refreshCustom = refresh;
  refresh();
}

function enhanceSelects(root = document) {
  root.querySelectorAll("select").forEach(enhanceSelect);
}

function refreshCustomSelects(root = document) {
  root.querySelectorAll("select").forEach((select) => select._refreshCustom?.());
}

const numberArrowUp =
  '<svg viewBox="0 0 14 14" aria-hidden="true"><path fill="currentColor" fill-rule="evenodd" d="M7.53 2.22a.75.75 0 0 0-1.06 0l-4.5 4.5a.75.75 0 0 0 1.06 1.06L6.5 4.06v7.19a.75.75 0 0 0 1.5 0V4.06l3.47 3.72a.75.75 0 1 0 1.06-1.06l-4.5-4.5Z"/></svg>';
const numberArrowDown =
  '<svg viewBox="0 0 14 14" aria-hidden="true"><path fill="currentColor" fill-rule="evenodd" d="M6.47 11.78a.75.75 0 0 0 1.06 0l4.5-4.5a.75.75 0 0 0-1.06-1.06L7.5 9.94V2.75a.75.75 0 0 0-1.5 0v7.19L2.53 6.22a.75.75 0 0 0-1.06 1.06l4.5 4.5Z"/></svg>';

function bumpNumber(input, direction) {
  if (input.disabled || input.readOnly) return;
  const previous = input.value;
  if (input.getAttribute("step") === "any") {
    const min = input.min === "" ? null : Number(input.min);
    const max = input.max === "" ? null : Number(input.max);
    const parsed = Number(input.value);
    const current =
      input.value.trim() === "" || !Number.isFinite(parsed) ? 0 : parsed;
    let next = current + direction;
    if (min !== null && Number.isFinite(min)) next = Math.max(min, next);
    if (max !== null && Number.isFinite(max)) next = Math.min(max, next);
    input.value = String(next);
  } else {
    try {
      if (direction > 0) input.stepUp();
      else input.stepDown();
    } catch {
      return;
    }
  }
  if (input.value === previous) return;
  input.dispatchEvent(new Event("input", { bubbles: true }));
  input.dispatchEvent(new Event("change", { bubbles: true }));
}

function enhanceNumber(input) {
  if (!(input instanceof HTMLInputElement) || input.type !== "number") return;
  if (input.dataset.stepper === "true" || !input.parentNode) return;
  const up = node("button", undefined, "number-stepper-btn");
  const down = node("button", undefined, "number-stepper-btn");
  for (const [button, direction] of [
    [up, 1],
    [down, -1],
  ]) {
    button.type = "button";
    button.tabIndex = -1;
    button.dataset.step = direction > 0 ? "up" : "down";
    button.setAttribute("aria-label", direction > 0 ? "Увеличить" : "Уменьшить");
    button.innerHTML = direction > 0 ? numberArrowUp : numberArrowDown;
    button.addEventListener("mousedown", (event) => event.preventDefault());
    button.addEventListener("click", () => bumpNumber(input, direction));
  }
  const controls = node("span", undefined, "number-stepper-controls");
  controls.append(up, down);
  const wrap = node("span", undefined, "number-stepper");
  input.before(wrap);
  wrap.append(input, controls);
  input.dataset.stepper = "true";
}

function enhanceNumbers(root = document) {
  root.querySelectorAll('input[type="number"]').forEach(enhanceNumber);
}

const dateWeekdays = ["Пн", "Вт", "Ср", "Чт", "Пт", "Сб", "Вс"];
const dateMonths = [
  "Январь",
  "Февраль",
  "Март",
  "Апрель",
  "Май",
  "Июнь",
  "Июль",
  "Август",
  "Сентябрь",
  "Октябрь",
  "Ноябрь",
  "Декабрь",
];
const dateMedium = new Intl.DateTimeFormat("ru-RU", { dateStyle: "medium" });
const dateTimeShort = new Intl.DateTimeFormat("ru-RU", {
  hour: "2-digit",
  minute: "2-digit",
  hourCycle: "h23",
});
const dateDayName = new Intl.DateTimeFormat("ru-RU", {
  day: "numeric",
  month: "long",
  year: "numeric",
});
const dateCalendarIcon =
  '<svg viewBox="0 0 24 24" aria-hidden="true"><rect x="3.5" y="5" width="17" height="15" rx="3" fill="none" stroke="currentColor" stroke-width="1.6"/><path d="M3.5 9.5h17M8 3.5v3M16 3.5v3" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linecap="round"/></svg>';
const dateChevronIcon =
  '<svg viewBox="0 0 16 16" aria-hidden="true"><path fill="currentColor" d="M3.47 5.47a.75.75 0 0 1 1.06 0L8 8.94l3.47-3.47a.75.75 0 1 1 1.06 1.06l-4 4a.75.75 0 0 1-1.06 0l-4-4a.75.75 0 0 1 0-1.06Z"/></svg>';
const dateArrowLeft =
  '<svg viewBox="0 0 16 16" aria-hidden="true"><path fill="currentColor" d="M10.53 3.47a.75.75 0 0 1 0 1.06L7.06 8l3.47 3.47a.75.75 0 1 1-1.06 1.06l-4-4a.75.75 0 0 1 0-1.06l4-4a.75.75 0 0 1 1.06 0Z"/></svg>';
const dateArrowRight =
  '<svg viewBox="0 0 16 16" aria-hidden="true"><path fill="currentColor" d="M5.47 3.47a.75.75 0 0 1 1.06 0l4 4a.75.75 0 0 1 0 1.06l-4 4a.75.75 0 1 1-1.06-1.06L8.94 8 5.47 4.53a.75.75 0 0 1 0-1.06Z"/></svg>';

let openDateField = null;
let dateChromeBound = false;
let dateFieldSeq = 0;
const dateResetForms = new WeakSet();

function padDate(number) {
  return String(number).padStart(2, "0");
}

function todayParts() {
  const now = new Date();
  return {
    y: now.getFullYear(),
    m: now.getMonth(),
    d: now.getDate(),
    h: now.getHours(),
    min: now.getMinutes(),
  };
}

function sameDay(left, right) {
  return !!left && !!right && left.y === right.y && left.m === right.m && left.d === right.d;
}

function parseDateStamp(value, withTime) {
  if (!value) return null;
  const match = withTime
    ? /^(\d{4})-(\d{2})-(\d{2})T(\d{2}):(\d{2})(?::\d{2})?$/.exec(value)
    : /^(\d{4})-(\d{2})-(\d{2})$/.exec(value);
  if (!match) return null;
  const y = Number(match[1]);
  const m = Number(match[2]) - 1;
  const d = Number(match[3]);
  const h = withTime ? Number(match[4]) : 0;
  const min = withTime ? Number(match[5]) : 0;
  if (m < 0 || m > 11 || h > 23 || min > 59) return null;
  const dt = new Date(y, m, d);
  if (dt.getFullYear() !== y || dt.getMonth() !== m || dt.getDate() !== d) return null;
  return { y, m, d, h, min };
}

function dateStamp(parts, withTime) {
  const date = `${parts.y}-${padDate(parts.m + 1)}-${padDate(parts.d)}`;
  if (!withTime) return date;
  return `${date}T${padDate(parts.h)}:${padDate(parts.min)}`;
}

function dateDisplay(parts, withTime) {
  const dt = new Date(parts.y, parts.m, parts.d, parts.h || 0, parts.min || 0);
  const date = dateMedium.format(dt);
  if (!withTime) return date;
  return `${date}, ${dateTimeShort.format(dt)}`;
}

function buildDateCells(year, month) {
  const first = new Date(year, month, 1);
  const daysInMonth = new Date(year, month + 1, 0).getDate();
  const offset = (first.getDay() + 6) % 7;
  const cells = [];
  const prevDays = new Date(year, month, 0).getDate();
  for (let index = offset - 1; index >= 0; index -= 1) {
    const day = prevDays - index;
    const dt = new Date(year, month - 1, day);
    cells.push({ y: dt.getFullYear(), m: dt.getMonth(), d: day, outside: true });
  }
  for (let day = 1; day <= daysInMonth; day += 1) cells.push({ y: year, m: month, d: day, outside: false });
  let next = 1;
  while (cells.length < 42) {
    const dt = new Date(year, month + 1, next);
    next += 1;
    cells.push({ y: dt.getFullYear(), m: dt.getMonth(), d: dt.getDate(), outside: true });
  }
  return cells;
}

function closeDateField(restoreFocus = false) {
  if (!openDateField) return;
  const current = openDateField;
  openDateField = null;
  current.popover.hidden = true;
  current.trigger.setAttribute("aria-expanded", "false");
  current.root.classList.remove("is-open");
  if (restoreFocus) current.trigger.focus();
}

function bindDateChrome() {
  if (dateChromeBound) return;
  dateChromeBound = true;
  document.addEventListener("pointerdown", (event) => {
    if (!openDateField) return;
    const target = event.target;
    if (!(target instanceof Node)) return;
    if (openDateField.root.contains(target) || openDateField.popover.contains(target)) return;
    closeDateField(false);
  });
  document.addEventListener("keydown", (event) => {
    if (event.key !== "Escape" || !openDateField) return;
    event.preventDefault();
    event.stopPropagation();
    closeDateField(true);
  });
  document.addEventListener(
    "scroll",
    (event) => {
      if (!openDateField) return;
      const target = event.target;
      if (target instanceof Node && openDateField.popover.contains(target)) return;
      openDateField.place();
    },
    true,
  );
  window.addEventListener("resize", () => {
    if (openDateField) openDateField.place();
  });
  window.visualViewport?.addEventListener("resize", () => {
    if (openDateField) openDateField.place();
  });
}

function dateKindOf(input) {
  if (input.dataset.date === "datetime" || input.dataset.date === "date") return input.dataset.date;
  if (input.type === "datetime-local") return "datetime";
  if (input.type === "date") return "date";
  return "";
}

function enhanceDateInput(input) {
  if (!(input instanceof HTMLInputElement) || input.dataset.dateBound === "true") return;
  const kind = dateKindOf(input);
  if (!kind || !input.parentNode) return;
  input.dataset.dateBound = "true";
  input.dataset.date = kind;
  const withTime = kind === "datetime";
  input.classList.add("date-field-native");
  input.tabIndex = -1;
  input.setAttribute("aria-hidden", "true");
  input.autocomplete = "off";
  const kept = input.value;
  if (input.type !== "text") input.type = "text";
  input.readOnly = true;
  if (input.value !== kept) input.value = kept;
  try {
    input.showPicker = () => {};
  } catch {
    // Prototype showPicker can be read-only; the control is hidden either way.
  }

  const field = input.closest(".field") || input.parentElement;
  const labelText =
    [...field.childNodes]
      .filter((item) => item.nodeType === Node.TEXT_NODE)
      .map((item) => item.textContent.trim())
      .filter(Boolean)
      .join(" ") || (withTime ? "Дата и время" : "Дата");
  for (const item of [...field.childNodes]) {
    if (item.nodeType === Node.TEXT_NODE) item.remove();
  }
  if (field.tagName === "LABEL") field.removeAttribute("for");
  field.classList.add("date-field-host");

  const uid = `date-field-${(dateFieldSeq += 1)}`;
  const hint = withTime ? "Выберите дату и время" : "Выберите дату";
  const root = node("div", undefined, "date-field");
  root.dataset.mode = kind;
  const trigger = node("button", undefined, "date-field-trigger");
  trigger.type = "button";
  trigger.id = `${uid}-trigger`;
  trigger.setAttribute("aria-haspopup", "dialog");
  trigger.setAttribute("aria-expanded", "false");
  trigger.setAttribute("aria-controls", `${uid}-popover`);
  const copy = node("span", undefined, "date-field-copy");
  const label = node("span", labelText, "date-field-label");
  const valueText = node("span", hint, "date-field-value is-empty");
  copy.append(label, valueText);
  const icon = node("span", undefined, "date-field-icon");
  icon.innerHTML = dateCalendarIcon;
  trigger.append(copy, icon);

  const popover = node("div", undefined, "date-popover thin-scroll");
  popover.id = `${uid}-popover`;
  popover.hidden = true;
  popover.setAttribute("role", "dialog");
  popover.setAttribute("aria-modal", "false");
  popover.setAttribute("aria-label", withTime ? "Выбор даты и времени" : "Выбор даты");
  const head = node("div", undefined, "date-popover-head");
  const titleBtn = node("button", undefined, "date-popover-title");
  titleBtn.type = "button";
  const titleText = node("span", "", "date-popover-title-text");
  const titleChevron = node("span", undefined, "date-popover-chevron");
  titleChevron.innerHTML = dateChevronIcon;
  titleBtn.append(titleText, titleChevron);
  const nav = node("div", undefined, "date-popover-nav");
  const prevBtn = node("button", undefined, "date-popover-arrow");
  const nextBtn = node("button", undefined, "date-popover-arrow");
  prevBtn.type = "button";
  nextBtn.type = "button";
  prevBtn.innerHTML = dateArrowLeft;
  nextBtn.innerHTML = dateArrowRight;
  nav.append(prevBtn, nextBtn);
  head.append(titleBtn, nav);
  const bodyEl = node("div", undefined, "date-popover-body");
  const foot = node("div", undefined, "date-popover-foot");
  let hourInput = null;
  let minuteInput = null;
  if (withTime) {
    const time = node("div", undefined, "date-time");
    const buildUnit = (caption, buttonLess, buttonMore) => {
      const unit = node("div", undefined, "date-time-unit");
      unit.append(node("span", caption, "date-time-caption"));
      const control = node("div", undefined, "date-time-control");
      const down = node("button", "−", "date-time-step");
      const up = node("button", "+", "date-time-step");
      down.type = "button";
      up.type = "button";
      down.setAttribute("aria-label", buttonLess);
      up.setAttribute("aria-label", buttonMore);
      const fieldInput = node("input", undefined, "date-time-value");
      fieldInput.type = "text";
      fieldInput.inputMode = "numeric";
      fieldInput.maxLength = 2;
      fieldInput.autocomplete = "off";
      fieldInput.spellcheck = false;
      fieldInput.setAttribute("aria-label", caption);
      control.append(down, fieldInput, up);
      unit.append(control);
      return { unit, down, up, fieldInput };
    };
    const hour = buildUnit("Час", "Уменьшить час", "Увеличить час");
    const minute = buildUnit("Минуты", "Уменьшить минуты", "Увеличить минуты");
    const sep = node("span", ":", "date-time-sep");
    sep.setAttribute("aria-hidden", "true");
    time.append(hour.unit, sep, minute.unit);
    foot.append(time);
    hourInput = hour.fieldInput;
    minuteInput = minute.fieldInput;
    hour.down.addEventListener("click", () => stepUnit("h", -1));
    hour.up.addEventListener("click", () => stepUnit("h", 1));
    minute.down.addEventListener("click", () => stepUnit("min", -1));
    minute.up.addEventListener("click", () => stepUnit("min", 1));
    bindUnit(hourInput, "h");
    bindUnit(minuteInput, "min");
  }
  const clearBtn = node("button", "Очистить", "date-popover-action");
  const todayBtn = node("button", "Сегодня", "date-popover-action");
  clearBtn.type = "button";
  todayBtn.type = "button";
  const actions = node("div", undefined, "date-popover-actions");
  actions.append(clearBtn, todayBtn);
  foot.append(actions);
  popover.append(head, bodyEl, foot);
  root.append(trigger);
  input.after(root);
  document.body.append(popover);

  let view = "days";
  let cursor = { y: todayParts().y, m: todayParts().m };
  let gridFocus = null;
  const draft = { h: todayParts().h, min: todayParts().min };
  const valueDesc = Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, "value");
  const disabledDesc = Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, "disabled");

  function readValue() {
    return valueDesc.get.call(input);
  }

  function refresh() {
    const parsed = parseDateStamp(readValue(), withTime);
    if (parsed) {
      valueText.textContent = dateDisplay(parsed, withTime);
      valueText.classList.remove("is-empty");
    } else {
      valueText.textContent = hint;
      valueText.classList.add("is-empty");
    }
    trigger.disabled = input.disabled;
    root.classList.toggle("is-disabled", input.disabled);
    if (input.disabled && openDateField?.root === root) closeDateField(false);
  }

  function commit(next) {
    const value = next || "";
    if (readValue() !== value) {
      valueDesc.set.call(input, value);
      input.dispatchEvent(new Event("input", { bubbles: true }));
      input.dispatchEvent(new Event("change", { bubbles: true }));
    }
    refresh();
  }

  function commitDraftTime() {
    if (!withTime) return;
    const parsed = parseDateStamp(readValue(), true);
    if (!parsed) return;
    commit(dateStamp({ ...parsed, h: draft.h, min: draft.min }, true));
  }

  function readUnit(raw, max) {
    const digits = String(raw ?? "").replace(/\D/g, "");
    if (!digits) return null;
    const number = Number(digits);
    if (!Number.isInteger(number) || number < 0 || number > max) return null;
    return number;
  }

  function applyUnit(unit) {
    const control = unit === "h" ? hourInput : minuteInput;
    const max = unit === "h" ? 23 : 59;
    const next = readUnit(control.value, max);
    if (next === null) {
      control.value = padDate(unit === "h" ? draft.h : draft.min);
      return;
    }
    if (unit === "h") draft.h = next;
    else draft.min = next;
    control.value = padDate(next);
    commitDraftTime();
  }

  function stepUnit(unit, delta) {
    applyUnit(unit);
    if (unit === "h") draft.h = (draft.h + delta + 24) % 24;
    else draft.min = (draft.min + delta + 60) % 60;
    if (hourInput) hourInput.value = padDate(draft.h);
    if (minuteInput) minuteInput.value = padDate(draft.min);
    commitDraftTime();
  }

  function bindUnit(control, unit) {
    control.addEventListener("beforeinput", (event) => {
      if (event.inputType === "insertText" && event.data && /\D/.test(event.data)) event.preventDefault();
    });
    control.addEventListener("input", () => {
      control.value = control.value.replace(/\D/g, "").slice(0, 2);
      if (control.value.length === 2) applyUnit(unit);
    });
    control.addEventListener("blur", () => applyUnit(unit));
    control.addEventListener("keydown", (event) => {
      if (event.key === "Enter") {
        event.preventDefault();
        applyUnit(unit);
      } else if (event.key === "ArrowUp") {
        event.preventDefault();
        stepUnit(unit, 1);
      } else if (event.key === "ArrowDown") {
        event.preventDefault();
        stepUnit(unit, -1);
      }
    });
  }

  function syncTimeInputs() {
    if (!hourInput) return;
    if (document.activeElement !== hourInput) hourInput.value = padDate(draft.h);
    if (document.activeElement !== minuteInput) minuteInput.value = padDate(draft.min);
  }

  function placePopover() {
    if (!trigger.isConnected) {
      closeDateField(false);
      return;
    }
    const margin = 12;
    const gap = 8;
    const rect = trigger.getBoundingClientRect();
    const width = Math.min(320, window.innerWidth - margin * 2);
    popover.style.width = `${Math.round(width)}px`;
    let left = rect.left;
    if (left + width > window.innerWidth - margin) left = window.innerWidth - margin - width;
    if (left < margin) left = margin;
    const spaceBelow = Math.max(0, window.innerHeight - rect.bottom - margin - gap);
    const spaceAbove = Math.max(0, rect.top - margin - gap);
    const openUp = spaceBelow < 280 && spaceAbove > spaceBelow;
    const room = Math.max(240, Math.min(openUp ? spaceAbove : spaceBelow, 520));
    popover.style.maxHeight = `${Math.round(room)}px`;
    const height = popover.offsetHeight;
    let top = openUp ? rect.top - gap - height : rect.bottom + gap;
    if (top < margin) top = margin;
    if (top + height > window.innerHeight - margin) top = Math.max(margin, window.innerHeight - margin - height);
    popover.style.left = `${Math.round(left)}px`;
    popover.style.top = `${Math.round(top)}px`;
  }

  function focusInside() {
    const active = document.activeElement;
    if (
      active instanceof HTMLElement &&
      popover.contains(active) &&
      !active.closest("[hidden]") &&
      active.tabIndex >= 0
    ) {
      return;
    }
    if (view === "days") popover.querySelector(".date-day.is-roving")?.focus();
    else titleBtn.focus();
  }

  function paint(options = {}) {
    const parsed = parseDateStamp(readValue(), withTime);
    const today = todayParts();
    const yearBlock = Math.floor(cursor.y / 12) * 12;
    if (view === "years") titleText.textContent = `${yearBlock}–${yearBlock + 11}`;
    else if (view === "months") titleText.textContent = String(cursor.y);
    else titleText.textContent = `${dateMonths[cursor.m]} ${cursor.y}`;
    titleBtn.classList.toggle("is-lifted", view !== "days");
    const labels =
      view === "months"
        ? ["Предыдущий год", "Следующий год"]
        : view === "years"
          ? ["Более ранние годы", "Более поздние годы"]
          : ["Предыдущий месяц", "Следующий месяц"];
    prevBtn.setAttribute("aria-label", labels[0]);
    nextBtn.setAttribute("aria-label", labels[1]);
    foot.hidden = view !== "days";
    todayBtn.disabled = Boolean(input.max && dateStamp(today, false) > input.max);
    bodyEl.replaceChildren();
    if (view === "days") {
      const weekdays = node("div", undefined, "date-weekdays");
      for (const name of dateWeekdays) weekdays.append(node("span", name, "date-weekday"));
      const grid = node("div", undefined, "date-grid");
      const focusDay = gridFocus || (parsed ? { y: parsed.y, m: parsed.m, d: parsed.d } : today);
      for (const cell of buildDateCells(cursor.y, cursor.m)) {
        const day = node("button", String(cell.d), "date-day");
        day.type = "button";
        day.disabled = Boolean(input.max && dateStamp(cell, false) > input.max);
        const selected = parsed && sameDay(parsed, cell);
        const roving = sameDay(focusDay, cell);
        const todayCell = sameDay(today, cell);
        day.classList.toggle("is-outside", cell.outside);
        day.classList.toggle("is-selected", selected);
        day.classList.toggle("is-today", todayCell);
        day.classList.toggle("is-roving", roving);
        day.tabIndex = roving ? 0 : -1;
        day.setAttribute("aria-pressed", selected ? "true" : "false");
        day.setAttribute(
          "aria-label",
          dateDayName.format(new Date(cell.y, cell.m, cell.d)),
        );
        if (todayCell) day.setAttribute("aria-current", "date");
        day.addEventListener("click", () => pickDay(cell));
        grid.append(day);
      }
      bodyEl.append(weekdays, grid);
      syncTimeInputs();
    } else if (view === "months") {
      const grid = node("div", undefined, "date-choice-grid");
      dateMonths.forEach((name, index) => {
        const choice = node("button", name.slice(0, 3), "date-choice");
        choice.type = "button";
        choice.classList.toggle("is-selected", cursor.m === index);
        choice.setAttribute("aria-pressed", cursor.m === index ? "true" : "false");
        choice.addEventListener("click", () => {
          cursor = { y: cursor.y, m: index };
          view = "days";
          paint();
        });
        grid.append(choice);
      });
      bodyEl.append(grid);
    } else {
      const grid = node("div", undefined, "date-choice-grid");
      for (let offset = 0; offset < 12; offset += 1) {
        const year = yearBlock + offset;
        const choice = node("button", String(year), "date-choice");
        choice.type = "button";
        choice.classList.toggle("is-selected", cursor.y === year);
        choice.setAttribute("aria-pressed", cursor.y === year ? "true" : "false");
        choice.addEventListener("click", () => {
          cursor = { y: year, m: cursor.m };
          view = "months";
          paint();
        });
        grid.append(choice);
      }
      bodyEl.append(grid);
    }
    if (!popover.hidden) placePopover();
    if (!popover.hidden && options.focus !== false) focusInside();
  }

  function shift(delta) {
    if (view === "days") {
      const dt = new Date(cursor.y, cursor.m + delta, 1);
      cursor = { y: dt.getFullYear(), m: dt.getMonth() };
    } else if (view === "months") cursor = { y: cursor.y + delta, m: cursor.m };
    else cursor = { y: cursor.y + delta * 12, m: cursor.m };
    paint();
  }

  function moveFocus(deltaMonths, deltaDays) {
    const base = gridFocus || todayParts();
    const dt = new Date(base.y, base.m + deltaMonths, base.d + deltaDays);
    gridFocus = { y: dt.getFullYear(), m: dt.getMonth(), d: dt.getDate() };
    cursor = { y: gridFocus.y, m: gridFocus.m };
    view = "days";
    paint();
  }

  function pickDay(cell) {
    if (input.max && dateStamp(cell, false) > input.max) return;
    gridFocus = { y: cell.y, m: cell.m, d: cell.d };
    cursor = { y: cell.y, m: cell.m };
    commit(dateStamp({ y: cell.y, m: cell.m, d: cell.d, h: draft.h, min: draft.min }, withTime));
    if (!withTime) {
      closeDateField(true);
      return;
    }
    paint({ focus: false });
    hourInput?.focus();
    hourInput?.select();
  }

  function openPopover() {
    if (input.disabled || openDateField?.root === root) return;
    closeDateField(false);
    closeCustomSelect();
    closeRowMenu();
    closeWidgetMenu();
    const parsed = parseDateStamp(readValue(), withTime);
    const now = todayParts();
    const bounded = input.max && dateStamp(now, false) > input.max
      ? parseDateStamp(input.max, false) : now;
    if (parsed) {
      cursor = { y: parsed.y, m: parsed.m };
      draft.h = parsed.h;
      draft.min = parsed.min;
      gridFocus = { y: parsed.y, m: parsed.m, d: parsed.d };
    } else {
      cursor = { y: bounded.y, m: bounded.m };
      draft.h = now.h;
      draft.min = now.min;
      gridFocus = { y: bounded.y, m: bounded.m, d: bounded.d };
    }
    view = "days";
    popover.hidden = false;
    trigger.setAttribute("aria-expanded", "true");
    root.classList.add("is-open");
    openDateField = { root, trigger, popover, place: placePopover };
    paint();
  }

  titleBtn.addEventListener("click", () => {
    view = view === "days" ? "months" : view === "months" ? "years" : "days";
    paint();
  });
  prevBtn.addEventListener("click", () => shift(-1));
  nextBtn.addEventListener("click", () => shift(1));
  clearBtn.addEventListener("click", () => {
    const now = todayParts();
    draft.h = now.h;
    draft.min = now.min;
    commit("");
    closeDateField(true);
  });
  todayBtn.addEventListener("click", () => {
    const now = todayParts();
    if (input.max && dateStamp(now, false) > input.max) return;
    cursor = { y: now.y, m: now.m };
    gridFocus = { y: now.y, m: now.m, d: now.d };
    view = "days";
    if (withTime) {
      draft.h = now.h;
      draft.min = now.min;
    }
    commit(dateStamp(now, withTime));
    if (!withTime) {
      closeDateField(true);
      return;
    }
    paint({ focus: false });
    hourInput?.focus();
    hourInput?.select();
  });
  trigger.addEventListener("click", () => {
    if (trigger.getAttribute("aria-expanded") === "true") closeDateField(false);
    else openPopover();
  });
  trigger.addEventListener("keydown", (event) => {
    if (event.key === "ArrowDown" || event.key === "ArrowUp") {
      event.preventDefault();
      if (trigger.getAttribute("aria-expanded") !== "true") openPopover();
    }
  });
  bodyEl.addEventListener("keydown", (event) => {
    if (!(event.target instanceof HTMLElement) || !event.target.classList.contains("date-day")) return;
    if (event.key === "ArrowLeft") moveFocus(0, -1);
    else if (event.key === "ArrowRight") moveFocus(0, 1);
    else if (event.key === "ArrowUp") moveFocus(0, -7);
    else if (event.key === "ArrowDown") moveFocus(0, 7);
    else if (event.key === "PageUp") moveFocus(event.shiftKey ? -12 : -1, 0);
    else if (event.key === "PageDown") moveFocus(event.shiftKey ? 12 : 1, 0);
    else if (event.key === "Home") {
      const base = gridFocus || todayParts();
      gridFocus = { y: base.y, m: base.m, d: 1 };
      cursor = { y: base.y, m: base.m };
      view = "days";
      paint();
    } else if (event.key === "End") {
      const base = gridFocus || todayParts();
      const last = new Date(base.y, base.m + 1, 0).getDate();
      gridFocus = { y: base.y, m: base.m, d: last };
      cursor = { y: base.y, m: base.m };
      view = "days";
      paint();
    } else return;
    event.preventDefault();
  });
  popover.addEventListener("mousedown", (event) => {
    if (event.target instanceof HTMLInputElement) return;
    event.preventDefault();
  });
  popover.addEventListener("keydown", (event) => {
    if (event.key !== "Tab") return;
    const items = [...popover.querySelectorAll("button, input")].filter((item) => {
      if (item.disabled || item.tabIndex < 0) return false;
      return !item.closest("[hidden]");
    });
    if (!items.length) return;
    const first = items[0];
    const last = items.at(-1);
    if (event.shiftKey && document.activeElement === first) {
      event.preventDefault();
      last.focus();
    } else if (!event.shiftKey && document.activeElement === last) {
      event.preventDefault();
      first.focus();
    }
  });

  const form = input.form;
  if (form && !dateResetForms.has(form)) {
    dateResetForms.add(form);
    form.addEventListener("reset", () => {
      setTimeout(() => {
        if (openDateField && form.contains(openDateField.trigger)) closeDateField(false);
        form.querySelectorAll("input[data-date]").forEach((item) => item._refreshDate?.());
      }, 0);
    });
  }

  Object.defineProperty(input, "value", {
    configurable: true,
    get() {
      return valueDesc.get.call(input);
    },
    set(next) {
      valueDesc.set.call(input, next == null ? "" : String(next));
      refresh();
    },
  });
  Object.defineProperty(input, "disabled", {
    configurable: true,
    get() {
      return disabledDesc.get.call(input);
    },
    set(next) {
      disabledDesc.set.call(input, next);
      refresh();
    },
  });
  input._refreshDate = refresh;
  bindDateChrome();
  refresh();
}

function enhanceDateInputs(root = document) {
  root
    .querySelectorAll('input[data-date], input[type="date"], input[type="datetime-local"]')
    .forEach(enhanceDateInput);
}

function refreshDateFields(root = document) {
  root.querySelectorAll("input[data-date]").forEach((item) => item._refreshDate?.());
}

function bubble(value, names) {
  return node("span", names[value] ?? value, `badge badge--${value}`);
}

function pair(primary, secondary) {
  const group = node("div", undefined, "table-pair");
  group.append(node("strong", primary, "table-primary"));
  if (secondary) group.append(node("small", secondary, "table-secondary"));
  return group;
}

function cell(row, value) {
  const element = node("td");
  element.setAttribute("role", "cell");
  if (value instanceof Node) element.append(value);
  else element.textContent = value ?? "—";
  row.append(element);
  return element;
}

function labelTableRow(row, tableBodyId) {
  row.setAttribute("role", "row");
  const headings = el(tableBodyId).closest("table").tHead.rows[0].cells;
  Array.from(row.cells).forEach((tableCell, index) => {
    if (index === row.cells.length - 1 && tableBodyId !== "issue-rows") return;
    const label = node(
      "span",
      headings[index].textContent,
      "mobile-cell-label",
    );
    label.setAttribute("aria-hidden", "true");
    tableCell.prepend(label);
  });
}

function message(id, value = "") {
  const target = el(id);
  if (!target) return;
  target.textContent = value;
  target.hidden = !value;
}

function errorText(response, body) {
  if (Array.isArray(body?.detail)) {
    return body.detail
      .map((item) => {
        const field = item.loc?.at(-1);
        return [sourceNames[field] ?? fields[field] ?? field, item.msg]
          .filter(Boolean)
          .join(" — ");
      })
      .join(". ");
  }
  if (typeof body?.detail === "string") return body.detail;
  return `Сервис вернул ошибку (${response.status}).`;
}

async function request(path, init = {}) {
  let response;
  try {
    response = await fetch(path, {
      ...init,
      headers: { Accept: "application/json", ...init.headers },
    });
  } catch (error) {
    if (error.name === "AbortError") throw error;
    throw new Error("Не удалось связаться с сервисом. Повторите попытку.");
  }
  const body = await response.json().catch(() => null);
  if (!response.ok) {
    const error = new Error(errorText(response, body));
    error.status = response.status;
    throw error;
  }
  if (body === null) throw new Error("Сервис вернул неполный ответ.");
  return { body, status: response.status };
}

function startLookup(key) {
  state.lookups.get(key)?.abort();
  const controller = new AbortController();
  state.lookups.set(key, controller);
  return controller;
}

function activeLookup(key, controller) {
  return state.lookups.get(key) === controller && !controller.signal.aborted;
}

function batchPath(suffix = "", batch = state.batch) {
  return `${api}/batches/${encodeURIComponent(batch.id)}${suffix}`;
}

function formatDate(value, timeZone = state.batch?.timezone) {
  if (!value) return "—";
  const date = new Date(value);
  if (!Number.isFinite(date.valueOf())) return "—";
  return new Intl.DateTimeFormat("ru-RU", {
    dateStyle: "medium",
    timeStyle: "short",
    timeZone,
  }).format(date);
}

function money(value, signed = false) {
  if (value === null || value === undefined) return "—";
  const match = /^(-?)(\d+)(?:\.(\d{1,2}))?$/.exec(String(value));
  if (!match) return String(value);
  const whole = BigInt(match[2]);
  const fraction = (match[3] ?? "").padEnd(2, "0");
  const nonzero = whole !== 0n || fraction !== "00";
  const sign = nonzero && match[1] ? "−" : nonzero && signed ? "+" : "";
  return `${sign}${integer.format(whole)},${fraction}\u00a0₽`;
}

function rememberLocation() {
  const next = new URL(location.href);
  next.searchParams.set("view", state.view);
  if (state.batch) next.searchParams.set("batch", state.batch.id);
  else next.searchParams.delete("batch");
  history.replaceState(null, "", next);
  try {
    if (state.batch)
      localStorage.setItem("price-control.batch", state.batch.id);
    else localStorage.removeItem("price-control.batch");
  } catch {
    // Browsers can disallow storage independently of the application.
  }
}

function rememberedBatch() {
  if (url.searchParams.has("batch")) return url.searchParams.get("batch");
  try {
    return localStorage.getItem("price-control.batch");
  } catch {
    return null;
  }
}

function compareBatchTime(a, b) {
  const compareTime = (left, right) => {
    const fraction = (time) => Number((time.match(/\.(\d+)/)?.[1] ?? "").padEnd(6, "0"));
    return Date.parse(right) - Date.parse(left) || fraction(right) - fraction(left);
  };
  return compareTime(a.as_of, b.as_of) ||
    compareTime(a.uploaded_at, b.uploaded_at) || a.id.localeCompare(b.id);
}

function batchChoices() {
  const batches = state.latestBatches.map((id) => state.batches.get(id)).filter(Boolean);
  if (state.batch && !batches.some((batch) => batch.id === state.batch.id)) {
    batches.push(state.batch);
    batches.sort(compareBatchTime);
  }
  return batches;
}

function renderBatchSelect() {
  const selected = state.batch;
  const options = batchChoices();
  batchSelect.replaceChildren(
    ...(options.length
      ? options.map((batch) =>
          option(
            batch.id,
            `${formatDate(batch.as_of, batch.timezone)} · ${batch.id.slice(0, 6)}`,
          ),
        )
      : [option("", "Нет загрузок")]),
  );
  batchSelect.disabled = options.length === 0;
  if (selected) batchSelect.value = selected.id;

  for (const [id, suffix] of [
    ["export-link", "/export.xlsx"],
    ["export-csv", "/export.csv"],
  ]) {
    const link = el(id);
    if (!link) continue;
    if (selected) {
      link.href = batchPath(suffix);
      link.removeAttribute("aria-disabled");
      link.removeAttribute("tabindex");
    } else {
      link.removeAttribute("href");
      link.setAttribute("aria-disabled", "true");
      link.tabIndex = -1;
    }
  }
}

function renderView() {
  closeRowMenu();
  closeDateField();
  for (const view of views) el(`view-${view}`).hidden = view !== state.view;
  for (const item of navItems) {
    const active = item.dataset.view === state.view;
    item.classList.toggle("is-active", active);
    if (active) item.setAttribute("aria-current", "page");
    else item.removeAttribute("aria-current");
  }
}

function setView(view) {
  const leavingImports = state.view === "imports" && view !== "imports";
  if (leavingImports) stopJobWatch();
  state.view = view;
  renderView();
  rememberLocation();
  if (view === "checks") loadChecks();
  if (view === "imports") {
    loadImportHistory();
    loadIssues();
    resumeJob();
  }
}

function setBatch(batch, { show } = {}) {
  if (detailDialog.open) closeDetail();
  state.incidentOpen = null;
  clearTimeout(state.replayTimer);
  for (const key of ["summary", "checks", "issues", "priority", "heatmap", "compare", "shift", "incidents", "quality", "replay"])
    state.lookups.get(key)?.abort();
  for (const id of ["overview-metrics", "check-rows", "issue-rows"])
    el(id).removeAttribute("aria-busy");
  state.batch = batch;
  state.checkOffset = 0;
  state.issueOffset = 0;
  state.day = null;
  if (batch) state.batches.set(batch.id, batch);
  const lastDay = batch
    ? new Intl.DateTimeFormat("sv-SE", { timeZone: batch.timezone }).format(new Date(batch.as_of))
    : "";
  for (const id of ["incident-from", "incident-to"]) {
    const input = el(id);
    if (!input) continue;
    input.max = lastDay;
    if (input.value > lastDay) input.value = "";
  }
  filterForm.reset();
  el("check-store").replaceChildren(option("", "Все магазины"));
  renderBatchSelect();
  renderOverview(null);
  if (show) setView(show);
  else {
    rememberLocation();
    if (state.view === "checks") loadChecks();
    if (state.view === "imports") loadIssues();
  }
  loadSummary();
}

function metric(label, value, description) {
  const article = node("article", undefined, "metric-card");
  article.append(
    node("span", label, "metric-label"),
    node("strong", value, "metric-value"),
    node("small", description, "metric-note"),
  );
  return article;
}

function renderOverview(summary) {
  cancelSkeleton("boot");
  cancelSkeleton("metrics");
  cancelSkeleton("stores");
  if (el("store-count"))
    el("store-count").textContent = summary
      ? integer.format(summary.stores.length)
      : "—";
  const date = state.batch
    ? `Срез ${formatDate(state.batch.as_of)} · ${state.batch.timezone}`
    : "";
  message("overview-scope", date);
  if (!summary) {
    if (state.batch) {
      message("overview-empty", "");
      schedulePending(
        "metrics",
        () => showLoading("overview-empty", "Загружаем показатели…"),
        () => {
          hideLoading("overview-empty", "Загружаем показатели…");
          paintMetricSkeletons();
          paintStoreSkeletons();
        },
      );
      return;
    }
    el("overview-metrics").replaceChildren();
    el("overview-metrics").removeAttribute("aria-busy");
    el("store-rows").replaceChildren();
    el("store-rows").removeAttribute("aria-busy");
    message(
      "overview-empty",
      "Загрузите файлы, чтобы увидеть показатели.",
    );
    return;
  }
  el("overview-metrics").replaceChildren();
  el("overview-metrics").removeAttribute("aria-busy");
  el("store-rows").replaceChildren();
  el("store-rows").removeAttribute("aria-busy");

  const decimalOrDash = (value, formatter) =>
    value === null ? "—" : formatter.format(value);
  el("overview-metrics").append(
    metric(
      "Потенциальные расхождения",
      integer.format(summary.potential_discrepancies),
      `Эпизодов с разницей цен: ${integer.format(summary.price_difference_episodes ?? summary.potential_discrepancies)}. Уникальных пар: ${integer.format(summary.price_difference_pairs ?? summary.potential_discrepancies)}. Всего проверок: ${integer.format(summary.checks)}.`,
    ),
    metric(
      "Доля подтверждённых",
      summary.price_confirmed_denominator
        ? percentage.format(summary.price_confirmed_share)
        : "—",
      summary.price_confirmed_denominator
        ? `${integer.format(summary.price_confirmed_numerator)} из ${integer.format(summary.price_confirmed_denominator)} ценовых расхождений с решением. Сюда не входят задания только по печати.`
        : "Нет ценовых расхождений с решением сотрудника",
    ),
    metric(
      "Среднее время устранения",
      summary.price_resolved_checks
        ? decimal.format(summary.price_average_resolution_minutes)
        : "—",
      summary.price_resolved_checks
        ? `Минуты от обнаружения до отметки об устранении. Ценовых расхождений: ${integer.format(summary.price_resolved_checks)}.`
        : "Нет устранённых ценовых расхождений",
    ),
    metric(
      "Обращения о цене",
      integer.format(summary.price_complaints),
      "К моменту среза",
    ),
    metric(
      "Промо с расхождениями",
      decimalOrDash(summary.promo_discrepancy_share, percentage),
      summary.promo_discrepancy_share === null
        ? "Нет сопоставимых промо"
        : `${integer.format(summary.promo_positions_with_discrepancies)} из ${integer.format(summary.comparable_promo_positions)} позиций`,
    ),
  );
  message(
    "overview-empty",
    summary.stores.length ? "" : "К моменту среза нет данных по магазинам.",
  );
  const order = ["high", "medium", "low", "none"];
  const sorted = [...summary.stores].sort(
    (first, second) =>
      order.indexOf(first.risk) - order.indexOf(second.risk) ||
      storeCollator.compare(first.store_id, second.store_id),
  );
  const rows = document.createDocumentFragment();
  for (const store of sorted) {
    const row = node("tr");
    cell(row, pair(store.store_id));
    cell(row, bubble(store.risk, riskNames));
    cell(row, integer.format(store.potential_discrepancies));
    cell(
      row,
      integer.format(
        Object.values(store.open_checks_by_risk).reduce(
          (sum, count) => sum + count,
          0,
        ),
      ),
    );
    cell(row, integer.format(store.price_complaints));
    const menu = rowMenu(`Действия для магазина ${store.store_id}`, [
      {
        label: "Смотреть проверки",
        onSelect: () => {
          filterForm.reset();
          el("check-store").value = store.store_id;
          state.checkOffset = 0;
          setView("checks");
        },
      },
    ]);
    menu.trigger.dataset.storeId = store.store_id;
    cell(row, menu.wrap);
    labelTableRow(row, "store-rows");
    rows.append(row);
  }
  el("store-rows").append(rows);
}

async function loadSummary() {
  if (!state.batch) return;
  const controller = startLookup("summary");
  el("overview-metrics").setAttribute("aria-busy", "true");
  try {
    const { body } = await request(batchPath("/summary"), {
      signal: controller.signal,
    });
    if (!activeLookup("summary", controller)) return;
    renderOverview(body);
    const store = el("check-store");
    const previous = store.value;
    const options = document.createDocumentFragment();
    options.append(option("", "Все магазины"));
    for (const item of body.stores)
      options.append(option(item.store_id, item.store_id));
    store.replaceChildren(options);
    if (body.stores.some((item) => item.store_id === previous))
      store.value = previous;
    fillPriorityStores(body.stores);
    fillCompareSelects();
    loadPriority();
    loadHeatmap();
    loadShift();
    loadIncidents();
  } catch (error) {
    if (activeLookup("summary", controller)) {
      cancelSkeleton("metrics");
      cancelSkeleton("stores");
      el("overview-metrics").replaceChildren();
      el("overview-metrics").removeAttribute("aria-busy");
      el("store-rows").replaceChildren();
      el("store-rows").removeAttribute("aria-busy");
      message("overview-empty", error.message);
      message("global-error", error.message);
    }
  } finally {
    settlePending(
      "summary",
      controller,
      () => hideLoading("overview-empty", "Загружаем показатели…"),
      "metrics",
      "stores",
    );
    if (activeLookup("summary", controller))
      el("overview-metrics").removeAttribute("aria-busy");
  }
}

function pagination(prefix, page) {
  const previous = el(`${prefix}-prev`);
  const next = el(`${prefix}-next`);
  const info = el(`${prefix}-page-info`);
  if (previous) previous.disabled = !page || !page.offset;
  if (next)
    next.disabled = !page || page.offset + page.items.length >= page.total;
  if (info)
    info.textContent = page?.total
      ? `${integer.format(page.offset + 1)}–${integer.format(page.offset + page.items.length)} из ${integer.format(page.total)}`
      : "—";
}

function resultRows(item, row) {
  cell(row, money(item.label_price));
  cell(row, money(item.cash_price));
  const delta = cell(row, money(item.cash_minus_label, true));
  delta.classList.add("price-delta");
  if (delta.textContent.startsWith("+")) {
    delta.classList.add("price-delta--high");
  }
}

function renderCheck(item, number) {
  const row = node("tr");
  cell(row, integer.format(number));
  cell(row, bubble(item.risk, riskNames));
  cell(row, pair(item.store_id, item.product_id));
  resultRows(item, row);
  cell(
    row,
    pair(
      item.reason_codes
        .map((reason) => reasonNames[reason] ?? reason)
        .join(", "),
      item.ended_at ? "Исторический эпизод" : "Текущий эпизод",
    ),
  );
  cell(row, bubble(item.status, statusNames));
  const menu = rowMenu(
    `Действия для проверки ${item.product_id}, магазин ${item.store_id}`,
    [
      {
        label: "Открыть",
        onSelect: (trigger) => {
          state.detailTrigger = trigger;
          openDetail(item.id);
        },
      },
    ],
  );
  menu.trigger.dataset.checkId = item.id;
  cell(row, menu.wrap);
  labelTableRow(row, "check-rows");
  return row;
}

async function loadChecks({ preserve = false } = {}) {
  const table = el("check-rows");
  pagination("check", null);
  if (!preserve) table.replaceChildren();
  if (!state.batch) {
    cancelSkeleton("checks");
    message("check-empty", "Выберите загрузку, чтобы увидеть проверки.");
    return;
  }
  const controller = startLookup("checks");
  if (!preserve) {
    message("check-empty", "");
    schedulePending(
      "checks",
      () => showLoading("check-empty", "Загружаем проверки…"),
      () => {
        hideLoading("check-empty", "Загружаем проверки…");
        paintCheckSkeletons();
      },
    );
  } else {
    cancelSkeleton("checks");
  }
  table.setAttribute("aria-busy", "true");
  const query = new URLSearchParams({
    offset: state.checkOffset,
    limit: pageSize,
  });
  for (const name of filters) {
    const value = filterForm.elements.namedItem(name)?.value.trim();
    if (value) query.set(name, value);
  }
  if (state.day) query.set("day", state.day);
  renderDayFilter();

  try {
    const { body } = await request(batchPath(`/checks?${query}`), {
      signal: controller.signal,
    });
    if (!activeLookup("checks", controller)) return;
    cancelSkeleton("checks");
    if (!body.items.length && body.total && state.checkOffset) {
      state.checkOffset = Math.floor((body.total - 1) / pageSize) * pageSize;
      return loadChecks();
    }
    table.replaceChildren(...body.items.map((item, index) => renderCheck(item, body.offset + index + 1)));
    message(
      "check-empty",
      body.items.length
        ? ""
        : state.day
          ? "В этот день нет эпизодов с расхождением цен."
          : "Нет проверок, подходящих под выбранные условия.",
    );
    pagination("check", body);
    if (el("check-count"))
      el("check-count").textContent = integer.format(body.total);
  } catch (error) {
    if (activeLookup("checks", controller)) {
      cancelSkeleton("checks");
      table.replaceChildren();
      message("check-empty", error.message);
    }
  } finally {
    settlePending("checks", controller, () =>
      hideLoading("check-empty", "Загружаем проверки…"),
    );
    if (activeLookup("checks", controller)) table.removeAttribute("aria-busy");
  }
}

async function loadIssues() {
  const table = el("issue-rows");
  table.replaceChildren();
  pagination("issue", null);
  if (!state.batch) {
    cancelSkeleton("issues");
    message("issue-empty", "Выберите загрузку, чтобы увидеть ошибки строк.");
    return;
  }
  const controller = startLookup("issues");
  table.setAttribute("aria-busy", "true");
  message("issue-empty", "");
  scheduleSkeleton("issues", paintIssueSkeletons);

  try {
    const { body } = await request(
      batchPath(`/issues?offset=${state.issueOffset}&limit=${pageSize}`),
      { signal: controller.signal },
    );
    if (!activeLookup("issues", controller)) return;
    cancelSkeleton("issues");
    table.replaceChildren(
      ...body.items.map((item) => {
        const row = node("tr");
        cell(row, sourceNames[item.source] ?? item.source);
        cell(row, item.part_id || "—");
        cell(row, item.row_number || "—");
        cell(
          row,
          pair(
            fields[item.field] ?? item.field,
            fields[item.field] && item.field,
          ),
        );
        const textLimit =
          /^Expected text up to (\d+) characters without NUL$/.exec(
            item.message,
          );
        cell(
          row,
          textLimit
            ? `Допустимо до ${integer.format(Number(textLimit[1]))} знаков. Нулевые символы запрещены.`
            : (issueMessages[item.message] ?? item.message),
        );
        labelTableRow(row, "issue-rows");
        return row;
      }),
    );
    message(
      "issue-empty",
      body.items.length ? "" : "В выбранной загрузке нет ошибок строк.",
    );
    pagination("issue", body);
    if (el("issue-count"))
      el("issue-count").textContent = integer.format(body.total);
  } catch (error) {
    if (activeLookup("issues", controller)) {
      cancelSkeleton("issues");
      table.replaceChildren();
      message("issue-empty", error.message);
    }
  } finally {
    if (activeLookup("issues", controller)) table.removeAttribute("aria-busy");
  }
}

function renderImport(batch, number) {
  const row = node("article", undefined, "batch-item");
  const selected = batch.id === state.batch?.id;
  row.dataset.batchId = batch.id;
  const count = batch.counts;
  const summary = node("div", undefined, "batch-summary");
  summary.append(
    node("span", `№ ${integer.format(number)}`, "batch-number"),
    pair(`Срез ${formatDate(batch.as_of, batch.timezone)} · ${batch.timezone}`, batch.id),
    node(
      "small",
      `Загружено ${formatDate(batch.uploaded_at, batch.timezone)}`,
      "table-secondary",
    ),
    node(
      "small",
      `Ценники: ${integer.format(count.labels ?? 0)} · касса: ${integer.format(count.cash_prices ?? 0)} · обращения: ${integer.format(count.complaints ?? 0)} · ошибки: ${integer.format(count.import_issues ?? 0)}`,
      "table-secondary",
    ),
  );
  const select = button(selected ? "Выбрана" : "Выбрать");
  select.disabled = selected;
  select.setAttribute(
    "aria-label",
    selected
      ? "Эта загрузка выбрана"
      : `Выбрать загрузку со срезом ${formatDate(batch.as_of, batch.timezone)}`,
  );
  select.addEventListener("click", () => setBatch(batch, { show: "imports" }));
  row.append(summary, select);
  return row;
}

async function loadImportHistory() {
  const table = el("import-batches");
  const controller = startLookup("imports");
  pagination("import", null);
  table.setAttribute("aria-busy", "true");
  message("import-history-empty", "");
  schedulePending(
    "imports",
    () => showLoading("import-history-empty", "Загружаем историю импортов…"),
    () => {
      hideLoading("import-history-empty", "Загружаем историю импортов…");
      paintImportSkeletons();
    },
  );

  try {
    const { body } = await request(
      `${api}/batches?order=as_of&offset=${state.importOffset}&limit=${pageSize}`,
      { signal: controller.signal },
    );
    if (!activeLookup("imports", controller)) return;
    cancelSkeleton("imports");
    for (const batch of body.items) state.batches.set(batch.id, batch);
    table.replaceChildren(...body.items.map((batch, index) => renderImport(batch, body.offset + index + 1)));
    message(
      "import-history-empty",
      body.items.length ? "" : "Загрузок пока нет.",
    );
    pagination("import", body);
    if (el("import-count"))
      el("import-count").textContent = integer.format(body.total);
  } catch (error) {
    if (activeLookup("imports", controller)) {
      cancelSkeleton("imports");
      table.replaceChildren();
      message("import-history-empty", error.message);
    }
  } finally {
    settlePending("imports", controller, () =>
      hideLoading("import-history-empty", "Загружаем историю импортов…"),
    );
    if (activeLookup("imports", controller)) table.removeAttribute("aria-busy");
  }
}

async function loadLatestBatches(preferredId) {
  const { body } = await request(`${api}/batches?order=as_of&limit=50`);
  state.latestBatches = body.items.map((batch) => batch.id);
  for (const batch of body.items) state.batches.set(batch.id, batch);
  let selected = body.items.find((batch) => batch.id === preferredId);
  if (!selected && preferredId && /^[0-9a-f-]{36}$/i.test(preferredId)) {
    try {
      selected = (
        await request(`${api}/batches/${encodeURIComponent(preferredId)}`)
      ).body;
    } catch (error) {
      if (error.status !== 404 && error.status !== 422) throw error;
    }
  }
  return selected ?? body.items[0] ?? null;
}

function group(title) {
  const element = node("section", undefined, "detail-section");
  element.append(node("h3", title));
  return element;
}

function detailFields(container, entries) {
  const list = node("dl", undefined, "detail-fields");
  for (const [label, value] of entries) {
    const item = node("div", undefined, "detail-field");
    item.append(node("dt", label), node("dd", value ?? "—"));
    list.append(item);
  }
  container.append(list);
}

function labelTypeText(value) {
  if (value === null || value === undefined || value === "") return "—";
  const title = labelTypeNames[String(value).toLowerCase()];
  return title ? `${title} (${value})` : String(value);
}

function sourceValue(field, value) {
  if (field === "label_type") return labelTypeText(value);
  if (field === "price_label" || field === "cash_price") return money(value);
  if (
    ["changed_at", "printed_at", "active_from", "complaint_time"].includes(
      field,
    )
  ) {
    return formatDate(value);
  }
  return value;
}

function renderSources(detail) {
  const section = group("Исходные данные");
  for (const [key, label] of Object.entries(sourceNames)) {
    const source = node("div", undefined, "detail-source");
    source.append(node("h4", label));
    const rows = detail.inputs[key] ?? [];
    if (!rows.length)
      source.append(
        node("p", "Для этого эпизода нет исходных строк.", "muted"),
      );
    for (const row of rows) {
      const article = node("article", undefined, "source-row");
      const entries = Object.entries(row)
        .filter(([field]) => field !== "text")
        .map(([field, value]) => [
          fields[field] ?? field,
          sourceValue(field, value),
        ]);
      detailFields(article, entries);
      if (key === "complaints")
        article.append(node("blockquote", row.text, "complaint-text"));
      source.append(article);
    }
    section.append(source);
  }
  return section;
}

function renderHistory(detail) {
  const section = group("История действий");
  if (!detail.history.length) {
    section.append(node("p", "Статус пока не менялся.", "muted"));
    return section;
  }
  const history = node("ol", undefined, "detail-history");
  for (const event of detail.history) {
    const item = node("li");
    item.append(
      node(
        "strong",
        `${statusNames[event.previous_status]} → ${statusNames[event.new_status]}`,
      ),
      node("time", formatDate(event.occurred_at)),
    );
    item.querySelector("time").dateTime = event.occurred_at;
    if (event.note) item.append(node("p", event.note));
    history.append(item);
  }
  section.append(history);
  return section;
}

function renderActions(detail) {
  const section = group("Результат проверки");
  const transitions = {
    open: ["confirmed", "dismissed"],
    confirmed: ["resolved"],
  };
  const allowed = transitions[detail.status] ?? [];
  if (!allowed.length) {
    section.append(node("p", "Проверка завершена.", "muted"));
    return section;
  }
  const form = node("form", undefined, "detail-form");
  const note = node("textarea");
  note.id = "detail-note";
  note.name = "note";
  note.maxLength = 1000;
  note.rows = 3;
  const noteField = floatingControl("Примечание", note);
  const hint = node("p", "Что выяснили при проверке", "field-hint");
  const error = node("p", undefined, "inline-error");
  error.id = "detail-error";
  error.setAttribute("role", "alert");
  error.hidden = true;
  const wrapper = node("div", undefined, "detail-actions");
  for (const status of allowed) {
    const submit = button(
      actions[status],
      status === "dismissed" ? "secondary" : "primary",
    );
    submit.type = "submit";
    submit.dataset.status = status;
    wrapper.append(submit);
  }
  form.append(noteField, hint, error, wrapper);
  form.addEventListener("submit", (event) => {
    event.preventDefault();
    const status = event.submitter?.dataset.status;
    if (status) changeStatus(detail, status, note.value, form);
  });
  section.append(form);
  return section;
}

function zoneParts(date, timeZone) {
  const fmt = new Intl.DateTimeFormat("en-US", {
    timeZone: timeZone || "UTC",
    hourCycle: "h23",
    year: "numeric",
    month: "2-digit",
    day: "2-digit",
    hour: "2-digit",
    minute: "2-digit",
    second: "2-digit",
  });
  const bag = {};
  for (const part of fmt.formatToParts(date)) {
    if (part.type !== "literal") bag[part.type] = part.value;
  }
  if (bag.hour === "24") bag.hour = "00";
  return bag;
}

function zoneInputValue(date, timeZone) {
  const shown = zoneParts(date, timeZone);
  return `${shown.year}-${shown.month}-${shown.day}T${shown.hour}:${shown.minute}`;
}

function dateFromZoneInput(value, timeZone) {
  const match = /^(\d{4})-(\d{2})-(\d{2})T(\d{2}):(\d{2})$/.exec(value);
  if (!match) return null;
  const desired = Date.UTC(
    Number(match[1]),
    Number(match[2]) - 1,
    Number(match[3]),
    Number(match[4]),
    Number(match[5]),
  );
  let guess = desired;
  for (let step = 0; step < 3; step += 1) {
    const shown = zoneParts(new Date(guess), timeZone);
    const shownUtc = Date.UTC(
      Number(shown.year),
      Number(shown.month) - 1,
      Number(shown.day),
      Number(shown.hour),
      Number(shown.minute),
      Number(shown.second),
    );
    guess += desired - shownUtc;
  }
  return new Date(guess);
}

function momentFromSlider(slider) {
  const start = Number(slider.dataset.start);
  const end = Number(slider.dataset.end);
  const max = Number(slider.max) || 1;
  const ratio = Number(slider.value) / max;
  if (!Number.isFinite(start) || !Number.isFinite(end) || end <= start) return new Date(end || start || Date.now());
  return new Date(start + (end - start) * ratio);
}

function placeSlider(slider, date) {
  const start = Number(slider.dataset.start);
  const end = Number(slider.dataset.end);
  if (!(end > start)) {
    slider.value = slider.max;
    return;
  }
  const ratio = (date.getTime() - start) / (end - start);
  const max = Number(slider.max) || 1;
  slider.value = String(Math.round(Math.min(1, Math.max(0, ratio)) * max));
}

function renderReplayEntry(detail) {
  const section = group("История товара");
  section.append(
    node(
      "p",
      "Вся история пары магазин–товар в этой загрузке, включая события вне текущего эпизода. Перемотка только читает данные.",
      "muted",
    ),
  );
  const open = button("Смотреть историю", "secondary");
  open.addEventListener("click", () => openReplay(detail));
  section.append(open);
  return section;
}

function openReplay(detail) {
  state.replayDetail = detail;
  const zone = detail.timezone || state.batch?.timezone;
  const panel = node("section", undefined, "detail-section replay-panel");
  panel.append(node("h3", "История товара"));
  panel.append(
    node(
      "p",
      "Момент показан в часовом поясе загрузки. Ползунок управляется стрелками. Статусы и журнал действий при этом не меняются.",
      "muted",
    ),
  );
  const tools = node("div", undefined, "replay-tools");
  const toStart = button("К началу", "secondary");
  toStart.id = "replay-start";
  const toEnd = button("К срезу загрузки", "secondary");
  toEnd.id = "replay-end";
  const sliderField = node("label", undefined, "replay-slider-field");
  sliderField.append(node("span", "Момент истории"));
  const slider = node("input");
  slider.id = "replay-slider";
  slider.type = "range";
  slider.min = "0";
  slider.max = "1000";
  slider.step = "1";
  slider.value = "1000";
  slider.className = "replay-slider";
  slider.setAttribute("aria-label", "Момент истории товара");
  slider.setAttribute("aria-valuemin", "0");
  slider.setAttribute("aria-valuemax", "1000");
  sliderField.append(slider);
  tools.append(toStart, sliderField, toEnd);
  const clock = node("p", "Считаем срез…", "replay-clock");
  clock.id = "replay-clock";
  const exactField = node("label", "Точный момент", "replay-exact-field");
  const exact = node("input");
  exact.id = "replay-exact";
  exact.type = "datetime-local";
  exact.step = "60";
  exact.className = "replay-exact";
  exactField.append(exact);
  const apply = button("Показать момент", "secondary");
  apply.id = "replay-apply";
  const back = button("К текущей карточке", "secondary");
  back.id = "replay-back";
  const status = node("p", "", "muted");
  status.id = "replay-status";
  status.setAttribute("role", "status");
  const error = node("p", "", "inline-error");
  error.id = "replay-error";
  error.hidden = true;
  error.setAttribute("role", "alert");
  const slice = node("div", undefined, "replay-slice");
  slice.id = "replay-slice";
  panel.append(tools, clock, exactField, apply, status, error, slice, back);
  el("detail-body").replaceChildren(panel);
  enhanceDateInputs(panel);

  const showMoment = (date) => {
    const text = formatDate(date.toISOString(), zone);
    clock.textContent = text;
    slider.setAttribute("aria-valuetext", text);
  };
  slider.addEventListener("input", () => {
    const date = momentFromSlider(slider);
    showMoment(date);
    queueReplay(detail, date);
  });
  slider.addEventListener("change", () => loadReplay(detail, momentFromSlider(slider)));
  toStart.addEventListener("click", () => {
    const start = Number(slider.dataset.start);
    if (!Number.isFinite(start)) return;
    slider.value = "0";
    const date = new Date(start);
    showMoment(date);
    loadReplay(detail, date);
  });
  toEnd.addEventListener("click", () => {
    const end = Number(slider.dataset.end);
    if (!Number.isFinite(end)) return;
    slider.value = slider.max;
    const date = new Date(end);
    showMoment(date);
    loadReplay(detail, date);
  });
  const applyExact = () => {
    error.hidden = true;
    const date = dateFromZoneInput(exact.value, zone);
    if (!date) {
      error.hidden = false;
      error.textContent = "Введите дату и время.";
      return;
    }
    const end = Number(slider.dataset.end);
    if (Number.isFinite(end) && date.getTime() > end) {
      error.hidden = false;
      error.textContent = "Момент не может быть позже среза загрузки.";
      return;
    }
    if (document.activeElement !== slider) placeSlider(slider, date);
    showMoment(date);
    loadReplay(detail, date);
  };
  apply.addEventListener("click", applyExact);
  exact.addEventListener("keydown", (event) => {
    if (event.key === "Enter") {
      event.preventDefault();
      applyExact();
    }
  });
  back.addEventListener("click", () => {
    clearTimeout(state.replayTimer);
    state.lookups.get("replay")?.abort();
    renderDetail(detail);
  });
  loadReplay(detail, null);
}

function queueReplay(detail, date) {
  clearTimeout(state.replayTimer);
  state.replayTimer = setTimeout(() => {
    if (state.detailId !== detail.id) return;
    loadReplay(detail, date);
  }, 160);
}

async function loadReplay(detail, date) {
  clearTimeout(state.replayTimer);
  if (!detail || state.detailId !== detail.id) return;
  const controller = startLookup("replay");
  const token = ++state.replayToken;
  const slice = el("replay-slice");
  const status = el("replay-status");
  if (slice) slice.setAttribute("aria-busy", "true");
  if (status) status.textContent = "Считаем срез…";
  const query = new URLSearchParams();
  if (date) query.set("as_of", date.toISOString());
  const suffix = query.toString() ? `?${query}` : "";
  try {
    const { body } = await request(
      `${api}/checks/${encodeURIComponent(detail.id)}/replay${suffix}`,
      { signal: controller.signal },
    );
    if (!activeLookup("replay", controller) || token !== state.replayToken || state.detailId !== detail.id) return;
    paintReplay(detail, body);
  } catch (error) {
    if (error.name === "AbortError") return;
    if (!activeLookup("replay", controller) || token !== state.replayToken || state.detailId !== detail.id) return;
    if (status) status.textContent = "";
    if (!slice) return;
    const retry = button("Повторить", "secondary");
    retry.addEventListener("click", () => loadReplay(detail, date));
    const alert = node("p", error.message, "inline-error");
    alert.setAttribute("role", "alert");
    slice.replaceChildren(alert, retry);
  } finally {
    if (activeLookup("replay", controller)) slice?.removeAttribute("aria-busy");
  }
}

function paintReplay(detail, body) {
  const zone = body.timezone || detail.timezone || state.batch?.timezone;
  const status = el("replay-status");
  if (status) status.textContent = "";
  const clock = el("replay-clock");
  const momentText = formatDate(body.as_of, zone);
  if (clock) clock.textContent = momentText;
  const slider = el("replay-slider");
  const start = body.range_start ? new Date(body.range_start).getTime() : NaN;
  const end = new Date(body.range_end).getTime();
  if (slider) {
    slider.dataset.start = String(start);
    slider.dataset.end = String(end);
    const bounded = Number.isFinite(start) && end > start;
    slider.disabled = !bounded;
    slider.setAttribute("aria-valuetext", momentText);
    if (document.activeElement !== slider && bounded) placeSlider(slider, new Date(body.as_of));
  }
  const toStart = el("replay-start");
  if (toStart) toStart.disabled = !Number.isFinite(start);
  const exact = el("replay-exact");
  if (exact && document.activeElement !== exact) exact.value = zoneInputValue(new Date(body.as_of), zone);
  const slice = el("replay-slice");
  if (!slice) return;
  slice.dataset.asOf = body.as_of;
  slice.dataset.state = body.comparison_state;
  slice.dataset.print = body.print_state;
  const fields = node("div");
  detailFields(fields, [
    ["Момент", momentText],
    ["Цена по данным о ценнике", money(body.label_price)],
    ["Касса", money(body.cash_price)],
    ["Разница", money(body.cash_minus_label, true)],
    ["Сравнение", comparisonNames[body.comparison_state] || body.comparison_state],
    ["Печать", printStateNames[body.print_state] || body.print_state],
    ["Изменение ценника", formatDate(body.label_changed_at, zone)],
    ["Кассовая версия", formatDate(body.cash_active_from, zone)],
    ["Отметка печати", formatDate(body.label_printed_at, zone)],
    [
      "Причины",
      body.reason_codes.length
        ? body.reason_codes.map((reason) => reasonNames[reason] ?? reason).join(", ")
        : "Нет активного сигнала",
    ],
    ["Риск", body.risk ? riskNames[body.risk] || body.risk : "Нет активного сигнала"],
  ]);
  const blocks = [fields];
  if (body.recommendation) blocks.push(node("p", body.recommendation, "detail-recommendation"));
  if (body.legacy_block_without_timestamp) {
    blocks.push(
      node(
        "p",
        "Для этой загрузки время блокировки не сохранено. Сравнение закрыто с начала истории пары. Повторный импорт запишет момент проблемы.",
        "muted",
      ),
    );
  }
  if (body.comparison_state === "no_data" && !body.events.length) {
    blocks.push(node("p", "На выбранный момент нет наблюдений по этому товару.", "empty-state"));
  }
  if (body.events.length) {
    const list = node("ol", undefined, "timeline");
    for (const event of body.events) {
      const item = node("li", undefined, `timeline-item timeline-item--${event.kind}`);
      const when = node("time", formatDate(event.occurred_at, zone));
      when.dateTime = event.occurred_at;
      item.append(when, node("strong", event.title), node("p", event.detail));
      list.append(item);
    }
    blocks.push(list);
  }
  slice.replaceChildren(...blocks);
}

function renderDetail(detail) {
  const title = el("detail-title");
  const heading = `${detail.store_id} · ${detail.product_id}`;
  if (title) title.textContent = heading;
  const section = group("Сведения о проверке");
  const badges = node("div", undefined, "detail-badges");
  badges.append(
    bubble(detail.risk, riskNames),
    bubble(detail.status, statusNames),
  );
  section.append(badges);
  if (!title) section.prepend(node("h2", heading));
  detailFields(section, [
    ["Цена по данным о ценнике", money(detail.label_price)],
    ["Тип ценника", labelTypeText(detail.label_type)],
    ["Касса", money(detail.cash_price)],
    ["Разница", money(detail.cash_minus_label, true)],
    ["Эпизод с", formatDate(detail.started_at)],
    [
      "Окончание эпизода",
      detail.ended_at ? formatDate(detail.ended_at) : "Текущий",
    ],
    ["Обнаружено", formatDate(detail.detected_at)],
    ["Проверено", formatDate(detail.checked_at)],
    ["Устранено", formatDate(detail.resolved_at)],
    [
      "Причины",
      detail.reason_codes
        .map((reason) => reasonNames[reason] ?? reason)
        .join(", "),
    ],
  ]);
  section.append(node("p", detail.recommendation, "detail-recommendation"));
  clearTimeout(state.replayTimer);
  state.lookups.get("replay")?.abort();
  state.replayDetail = detail;
  el("detail-body").replaceChildren(
    section,
    renderTimeline(detail),
    renderActions(detail),
    renderSources(detail),
    renderHistory(detail),
    renderReplayEntry(detail),
  );
}

function closeDetail() {
  const trigger = state.detailTrigger;
  const id = state.detailId;
  state.detailId = null;
  state.detailTrigger = null;
  state.detailVersion++;
  clearTimeout(state.replayTimer);
  state.lookups.get("detail")?.abort();
  state.lookups.get("replay")?.abort();
  el("detail-body").removeAttribute("aria-busy");
  if (detailDialog.open) {
    detailDialog.close();
    if (trigger?.isConnected) trigger.focus();
    else if (id && state.view === "checks") {
      const replacement = el("check-rows").querySelector(
        `[data-check-id="${CSS.escape(id)}"]`,
      );
      (replacement ?? el("check-store")).focus();
    }
  }
}

async function openDetail(id) {
  clearTimeout(state.replayTimer);
  state.lookups.get("replay")?.abort();
  const controller = startLookup("detail");
  state.detailId = id;
  state.detailVersion++;
  const title = el("detail-title");
  if (title) title.textContent = "Проверка";
  const container = el("detail-body");
  container.replaceChildren(node("p", "Загружаем карточку проверки…", "muted"));
  container.setAttribute("aria-busy", "true");
  if (!detailDialog.open) detailDialog.showModal();
  try {
    const { body } = await request(`${api}/checks/${encodeURIComponent(id)}`, {
      signal: controller.signal,
    });
    if (activeLookup("detail", controller)) renderDetail(body);
  } catch (error) {
    if (activeLookup("detail", controller)) {
      const message = node("p", error.message, "inline-error");
      message.setAttribute("role", "alert");
      const retry = button("Повторить", "secondary");
      retry.addEventListener("click", () => openDetail(id));
      container.replaceChildren(message, retry);
    }
  } finally {
    if (activeLookup("detail", controller))
      container.removeAttribute("aria-busy");
  }
}

async function changeStatus(detail, status, note, form) {
  if (form.getAttribute("aria-busy") === "true") return;
  const version = state.detailVersion;
  const stillOpen = () =>
    state.detailId === detail.id && state.detailVersion === version;
  const inputs = Array.from(form.querySelectorAll("button, textarea"));
  inputs.forEach((input) => {
    input.disabled = true;
  });
  form.setAttribute("aria-busy", "true");
  message("detail-error");
  try {
    const { body } = await request(
      `${api}/checks/${encodeURIComponent(detail.id)}/status`,
      {
        method: "PATCH",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ status, note: note.trim() || null }),
      },
    );
    if (stillOpen()) {
      renderDetail(body);
      (el("detail-note") ?? el("detail-close")).focus();
    }
    if (state.batch?.id === detail.batch_id) {
      message(
        "status-message",
        `Статус проверки обновлён: ${statusNames[body.status].toLowerCase()}.`,
      );
      loadSummary();
      loadPriority();
      loadShift();
      if (state.view === "checks") loadChecks({ preserve: true });
    }
  } catch (error) {
    if (stillOpen()) message("detail-error", error.message);
  } finally {
    form.removeAttribute("aria-busy");
    inputs.forEach((input) => {
      input.disabled = false;
    });
  }
}

function setMutationBusy(busy) {
  state.mutating = busy;
  uploadForm.setAttribute("aria-busy", String(busy));
  for (const control of uploadForm.elements) control.disabled = busy;
}

const phaseNames = {
  queued: "ожидание запуска",
  parsing: "чтение таблиц",
  analyzing: "расчёт проверок",
  saving: "запись результата",
  completed: "готово",
};
const jobNames = {
  queued: "В очереди",
  running: "Обрабатывается",
  succeeded: "Готово",
  failed: "Ошибка",
};
let jobTimer = null;
let jobGeneration = 0;
let watchedJobId = null;

function rememberedJob() {
  try {
    return sessionStorage.getItem("price-control.job");
  } catch {
    return null;
  }
}

function rememberJob(id) {
  try {
    if (id) sessionStorage.setItem("price-control.job", id);
    else sessionStorage.removeItem("price-control.job");
  } catch {
    // Storage can be unavailable. The current screen still shows the status.
  }
}

function setImportLocked(locked) {
  const submit = uploadForm.querySelector("[type=submit]");
  if (submit) submit.disabled = locked;
}

function stopJobWatch() {
  jobGeneration += 1;
  watchedJobId = null;
  if (jobTimer) clearTimeout(jobTimer);
  jobTimer = null;
  setImportLocked(false);
}

function jobStatusText(job) {
  const phase = phaseNames[job.phase] ?? job.phase;
  return `${jobNames[job.status] ?? job.status}. ${phase}. Задание ${job.job_id}.`;
}

async function openFinishedJob(job) {
  const body = await loadLatestBatches(job.batch_id);
  if (body?.id !== job.batch_id) throw new Error("Загрузка не найдена.");
  state.importOffset = 0;
  setBatch(body, { show: "imports" });
  uploadForm.reset();
  message(
    "upload-status",
    `Загрузка завершена. Проверок: ${integer.format(body.counts.checks ?? 0)}, ошибок строк: ${integer.format(body.counts.import_issues ?? 0)}.`,
  );
}

function watchJob(jobId) {
  stopJobWatch();
  const generation = jobGeneration;
  watchedJobId = jobId;
  rememberJob(jobId);
  setImportLocked(true);
  const retry = el("job-retry");
  if (retry) retry.hidden = true;

  const tick = async () => {
    if (generation !== jobGeneration) return;
    try {
      const { body } = await request(`${api}/import-jobs/${encodeURIComponent(jobId)}`, {
        cache: "no-store",
      });
      if (generation !== jobGeneration) return;
      message("upload-status", jobStatusText(body));
      if (body.status === "queued" || body.status === "running") {
        jobTimer = setTimeout(tick, 1000);
        return;
      }
      rememberJob(null);
      watchedJobId = null;
      setImportLocked(false);
      if (body.status === "succeeded" && body.batch_id) {
        await openFinishedJob(body);
        return;
      }
      message("upload-status");
      message(
        "upload-error",
        `${body.error?.message || "Задание завершилось ошибкой."} Задание ${body.job_id}. Исправьте файлы и загрузите набор снова. Готовая загрузка не создана.`,
      );
    } catch (error) {
      if (error.name === "AbortError" || generation !== jobGeneration) return;
      message(
        "upload-error",
        "Состояние задания временно неизвестно. Можно повторить проверку, файлы заново отправлять не нужно.",
      );
      if (retry) retry.hidden = false;
    }
  };
  void tick();
}

function resumeJob() {
  const id = rememberedJob();
  if (!id || watchedJobId === id) return;
  message("upload-status", "Проверяем состояние задания…");
  watchJob(id);
}

async function upload(event) {
  event.preventDefault();
  if (state.mutating) return;
  message("upload-error");
  message("upload-status", "Передаём файлы…");
  const retry = el("job-retry");
  if (retry) retry.hidden = true;
  const body = new FormData(uploadForm);
  const periodFrom = body.get("observation_from");
  const periodTo = body.get("observation_to");
  if (Boolean(periodFrom) !== Boolean(periodTo)) {
    message("upload-error", "Укажите обе даты периода наблюдения.");
    message("upload-status");
    return;
  }
  if (periodFrom && periodFrom > periodTo) {
    message("upload-error", "Начало периода не может быть позже конца.");
    message("upload-status");
    return;
  }
  if (!periodFrom) {
    body.delete("observation_from");
    body.delete("observation_to");
  }
  const asOf = body.get("as_of");
  if (asOf) {
    const date = new Date(asOf);
    if (!Number.isFinite(date.valueOf())) {
      message("upload-error", "Введите корректную дату и время среза.");
      message("upload-status");
      return;
    }
    body.set("as_of", date.toISOString());
  } else body.delete("as_of");
  if (!body.get("print_delay_minutes")) body.delete("print_delay_minutes");
  setMutationBusy(true);
  try {
    const { body: job, status } = await request(`${api}/import-jobs`, { method: "POST", body });
    message("upload-status", status === 202 ? "Файлы приняты. Ждём обработку на сервере." : jobStatusText(job));
    if (job.status === "succeeded" && job.batch_id) {
      rememberJob(null);
      await openFinishedJob(job);
      if (status === 200) message("upload-status", "Эта загрузка уже есть в истории.");
      return;
    }
    if (job.status === "failed") {
      message("upload-status");
      message(
        "upload-error",
        `${job.error?.message || "Задание завершилось ошибкой."} Задание ${job.job_id}. Исправьте файлы и загрузите набор снова. Готовая загрузка не создана.`,
      );
      return;
    }
    watchJob(job.job_id);
    return;
  } catch (error) {
    message("upload-status");
    message(
      "upload-error",
      `${error.message} Если файлы уже были приняты, обработка на сервере продолжится: отмены задания нет.`,
    );
  } finally {
    setMutationBusy(false);
    if (watchedJobId) setImportLocked(true);
  }
}

function attachPagination(prefix, offset, loader) {
  el(`${prefix}-prev`)?.addEventListener("click", () => {
    state[offset] = Math.max(0, state[offset] - pageSize);
    loader();
  });
  el(`${prefix}-next`)?.addEventListener("click", () => {
    state[offset] += pageSize;
    loader();
  });
}

function fillStoreSelect(select, stores, previous, emptyLabel) {
  if (!select) return "";
  const options = [option("", emptyLabel)];
  for (const store of stores) options.push(option(store.store_id, store.store_id));
  select.replaceChildren(...options);
  const chosen = stores.some((store) => store.store_id === previous) ? previous : "";
  select.value = chosen;
  return chosen;
}

function fillPriorityStores(stores) {
  const select = el("priority-store");
  if (!select) return;
  const previous = state.priorityStore || select.value;
  const options = [option("", "Выберите магазин")];
  for (const store of stores) options.push(option(store.store_id, store.store_id));
  select.replaceChildren(...options);
  const chosen = stores.some((store) => store.store_id === previous)
    ? previous
    : (stores[0]?.store_id ?? "");
  select.value = chosen;
  state.priorityStore = chosen;
  fillStoreSelect(el("shift-store"), stores, state.shiftStore || chosen, "Выберите магазин");
  fillStoreSelect(el("incident-store"), stores, el("incident-store")?.value || "", "Все магазины");
  if (!state.shiftStore && chosen) {
    state.shiftStore = chosen;
    if (el("shift-store")) el("shift-store").value = chosen;
  }
}

function renderPriority(item) {
  const entry = node("li", undefined, "priority-item");
  const main = node("div", undefined, "priority-main");
  const delta = node("span", money(item.cash_minus_label, true), "price-delta");
  if (String(item.cash_minus_label ?? "").startsWith("-") || Number(item.cash_minus_label) > 0)
    delta.classList.add("price-delta--high");
  main.append(
    node("strong", `${item.product_id} · магазин ${item.store_id}`),
    delta,
    node("p", item.priority_reasons.join(" · "), "priority-reasons"),
    node("p", item.recommendation, "priority-action"),
  );
  const open = button("Открыть", "primary");
  open.addEventListener("click", () => {
    state.detailTrigger = open;
    openDetail(item.id);
  });
  entry.append(main, open);
  return entry;
}

async function loadPriority() {
  const list = el("priority-list");
  const empty = el("priority-empty");
  if (!list || !empty) return;
  if (!state.batch || !state.priorityStore) {
    cancelSkeleton("priority");
    list.replaceChildren();
    list.removeAttribute("aria-busy");
    empty.hidden = false;
    empty.textContent = state.batch
      ? "Выберите магазин, чтобы увидеть очередь."
      : "Загрузите данные, чтобы увидеть очередь.";
    return;
  }
  empty.hidden = true;
  hideLoading("priority-empty", "Загружаем очередь…");
  const controller = startLookup("priority");
  schedulePending(
    "priority",
    () => showLoading("priority-empty", "Загружаем очередь…"),
    () => {
      hideLoading("priority-empty", "Загружаем очередь…");
      paintPrioritySkeletons();
    },
  );
  try {
    const query = new URLSearchParams({ store_id: state.priorityStore });
    const { body } = await request(batchPath(`/priority?${query}`), {
      signal: controller.signal,
    });
    if (!activeLookup("priority", controller)) return;
    cancelSkeleton("priority");
    list.removeAttribute("aria-busy");
    if (!body.length) {
      list.replaceChildren();
      empty.hidden = false;
      empty.textContent = "Нет актуальных незакрытых проверок для этого магазина.";
      return;
    }
    empty.hidden = true;
    list.replaceChildren(...body.map(renderPriority));
  } catch (error) {
    if (error.name === "AbortError") return;
    if (activeLookup("priority", controller)) {
      cancelSkeleton("priority");
      list.replaceChildren();
      list.removeAttribute("aria-busy");
      empty.hidden = false;
      empty.textContent = error.message;
    }
  } finally {
    settlePending("priority", controller, () =>
      hideLoading("priority-empty", "Загружаем очередь…"),
    );
  }
}

function heatLevel(count) {
  if (count === null || count === undefined) return "empty";
  if (count === 0) return "zero";
  if (count <= 2) return "low";
  if (count <= 5) return "mid";
  return "high";
}

function renderDayFilter() {
  const banner = el("day-filter");
  if (!banner) return;
  banner.replaceChildren();
  if (!state.day) {
    banner.hidden = true;
    return;
  }
  banner.hidden = false;
  banner.append(
    `День ${state.day}. В списке эпизоды с расхождением цен, которые действовали в этот день, в том числе начавшиеся раньше. `,
  );
  if (state.heatStore) {
    const incidents = button("Инциденты этого дня", "secondary");
    incidents.addEventListener("click", () => {
      state.incidentOpen = null;
      setView("overview");
      loadIncidents();
      el("incident-result")?.scrollIntoView({ block: "nearest" });
    });
    banner.append(incidents);
  }
  const clear = button("Сбросить день", "secondary");
  clear.addEventListener("click", () => {
    state.day = null;
    state.checkOffset = 0;
    loadChecks();
  });
  banner.append(clear);
}

function openHeatCell(storeId, day) {
  filterForm.reset();
  state.day = day;
  state.heatStore = storeId;
  const incidentStore = el("incident-store");
  const incidentFrom = el("incident-from");
  const incidentTo = el("incident-to");
  if (incidentStore) incidentStore.value = storeId;
  if (incidentFrom) incidentFrom.value = day;
  if (incidentTo) incidentTo.value = day;
  state.checkOffset = 0;
  const store = el("check-store");
  if (![...store.options].some((item) => item.value === storeId))
    store.append(option(storeId, storeId));
  store.value = storeId;
  renderDayFilter();
  setView("checks");
}

function setHeatMode(mode) {
  state.heatMode = mode;
  el("heat-mode-risk")?.setAttribute("aria-pressed", mode === "risk" ? "true" : "false");
  el("heat-mode-quality")?.setAttribute("aria-pressed", mode === "quality" ? "true" : "false");
  const caption = el("heatmap-caption");
  if (caption) {
    caption.textContent =
      mode === "quality"
        ? "Покрытие наблюдаемых пар: две сопоставимые цены к числу пар хотя бы с одним ценовым источником."
        : "Уникальные товары с расхождением цен по магазину и дню.";
  }
  const legend = el("heat-legend");
  if (legend) legend.hidden = mode === "quality";
  const rule = el("quality-rule");
  if (rule) rule.hidden = mode !== "quality";
  loadHeatmap();
}

function renderHeatmap(body) {
  const board = el("heatmap");
  const empty = el("heatmap-empty");
  board.replaceChildren();
  if (body.mode === "quality") {
    renderQualityMap(body);
    return;
  }
  if (!body.days.length || !body.rows.length) {
    empty.hidden = false;
    empty.textContent = "Для этой загрузки нет дней с наблюдениями.";
    return;
  }
  empty.hidden = true;
  const table = node("table", undefined, "heat-table");
  const head = node("tr");
  head.append(node("th", "Магазин"));
  for (const day of body.days) {
    const heading = node("th", day.slice(8) + "." + day.slice(5, 7));
    heading.title = day;
    head.append(heading);
  }
  const thead = node("thead");
  thead.append(head);
  const tbody = node("tbody");
  for (const row of body.rows) {
    const line = node("tr");
    const store = node("th", row.store_id);
    store.scope = "row";
    line.append(store);
    for (const cell of row.cells) {
      const holder = node("td");
      const level = heatLevel(cell.count);
      const caption = cell.count === null ? "—" : String(cell.count);
      const control = node("button", caption, `heat-cell heat-cell--${level}`);
      control.type = "button";
      control.setAttribute(
        "aria-label",
        cell.count === null
          ? `Магазин ${row.store_id}, ${cell.day}: нет сопоставимых данных`
          : `Магазин ${row.store_id}, ${cell.day}: ${cell.count} уникальных товаров с расхождением цен`,
      );
      control.addEventListener("click", () => {
        if (cell.count === null) {
          message(
            "status-message",
            `Магазин ${row.store_id}, ${cell.day}: нет сопоставимых данных. Это не нулевой риск.`,
          );
          return;
        }
        openHeatCell(row.store_id, cell.day);
      });
      holder.append(control);
      line.append(holder);
    }
    tbody.append(line);
  }
  table.append(thead, tbody);
  board.append(table);
}

async function loadHeatmap() {
  const empty = el("heatmap-empty");
  const board = el("heatmap");
  if (!empty || !board) return;
  if (!state.batch) {
    cancelSkeleton("heatmap");
    board.replaceChildren();
    board.removeAttribute("aria-busy");
    empty.hidden = false;
    empty.textContent = "Загрузите данные, чтобы увидеть карту.";
    return;
  }
  empty.hidden = true;
  hideLoading("heatmap-empty", "Загружаем карту…");
  const controller = startLookup("heatmap");
  schedulePending(
    "heatmap",
    () => showLoading("heatmap-empty", "Загружаем карту…"),
    () => {
      hideLoading("heatmap-empty", "Загружаем карту…");
      paintHeatSkeletons();
    },
  );
  try {
    const path = state.heatMode === "quality" ? "/quality" : "/heatmap";
    const { body } = await request(batchPath(path), { signal: controller.signal });
    if (!activeLookup("heatmap", controller)) return;
    cancelSkeleton("heatmap");
    board.removeAttribute("aria-busy");
    renderHeatmap(body);
  } catch (error) {
    if (error.name === "AbortError") return;
    if (activeLookup("heatmap", controller)) {
      cancelSkeleton("heatmap");
      board.replaceChildren();
      board.removeAttribute("aria-busy");
      empty.hidden = false;
      empty.replaceChildren(document.createTextNode(`${error.message} `));
      const retry = button("Повторить", "secondary");
      retry.addEventListener("click", () => loadHeatmap());
      empty.append(retry);
    }
  } finally {
    settlePending("heatmap", controller, () =>
      hideLoading("heatmap-empty", "Загружаем карту…"),
    );
  }
}

function fillCompareSelects() {
  const previousSelect = el("compare-previous");
  const currentSelect = el("compare-current");
  if (!previousSelect || !currentSelect) return;
  const batches = batchChoices();
  const savedPrevious = previousSelect.value;
  const savedCurrent = currentSelect.value;
  const choices = batches.length
    ? batches.map((batch) =>
        option(
          batch.id,
          `${formatDate(batch.as_of, batch.timezone)} · ${batch.id.slice(0, 6)}`,
        ),
      )
    : [option("", "Нет загрузок")];
  previousSelect.replaceChildren(...choices.map((item) => item.cloneNode(true)));
  currentSelect.replaceChildren(...choices);
  const pick = (select, saved, fallback) => {
    if ([...select.options].some((item) => item.value === saved && saved))
      select.value = saved;
    else if (fallback) select.value = fallback;
  };
  pick(previousSelect, savedPrevious, batches[1]?.id ?? batches[0]?.id ?? "");
  pick(currentSelect, savedCurrent, state.batch?.id ?? batches[0]?.id ?? "");
  previousSelect.disabled = batches.length === 0;
  currentSelect.disabled = batches.length === 0;
}

const compareNames = {
  appeared: "Появились",
  repeating: "Повторяются",
  aligned: "Цены сошлись",
  insufficient: "Недостаточно данных",
};

function pricePair(label, cash) {
  return `цена по данным о ценнике ${money(label)}, касса ${money(cash)}`;
}

function renderCompare(body) {
  const result = el("compare-result");
  result.replaceChildren();
  for (const key of ["appeared", "repeating", "aligned", "insufficient"]) {
    const items = body[key] ?? [];
    const section = node("section", undefined, "compare-group");
    const total = body[`${key}_total`] ?? items.length;
    section.append(node("h3", `${compareNames[key]} · ${integer.format(total)}`));
    if (total > items.length) {
      section.append(node("p", `Показаны первые ${integer.format(items.length)}.`, "muted"));
    }
    if (!items.length) {
      section.append(node("p", "Нет позиций в этой группе.", "muted"));
    } else {
      const list = node("ul", undefined, "compare-list");
      for (const item of items) {
        const row = node("li");
        row.append(node("strong", `${item.store_id} · ${item.product_id}`));
        row.append(node("p", `Было: ${pricePair(item.previous_label, item.previous_cash)}`));
        row.append(node("p", `Стало: ${pricePair(item.current_label, item.current_cash)}`));
        if (key === "repeating" && item.previous_check_id) {
          const status = statusNames[item.previous_status] ?? item.previous_status;
          if (status) row.append(node("p", `Статус прошлой проверки: ${status}`, "muted"));
          const open = button("Открыть прошлую проверку", "ghost");
          open.addEventListener("click", () => {
            state.detailTrigger = open;
            openDetail(item.previous_check_id);
          });
          row.append(open);
        }
        list.append(row);
      }
      section.append(list);
    }
    result.append(section);
  }
}

async function runCompare(event) {
  event.preventDefault();
  const result = el("compare-result");
  const previous = el("compare-previous").value;
  const current = el("compare-current").value;
  if (!previous || !current) {
    result.replaceChildren(node("p", "Выберите две загрузки.", "inline-error"));
    return;
  }
  result.replaceChildren(node("p", "Сравниваем загрузки…", "empty-state"));
  const controller = startLookup("compare");
  try {
    const query = new URLSearchParams({ previous, current });
    const { body } = await request(`${api}/compare?${query}`, { signal: controller.signal });
    if (!activeLookup("compare", controller)) return;
    renderCompare(body);
  } catch (error) {
    if (error.name === "AbortError") return;
    if (activeLookup("compare", controller)) {
      const retry = button("Повторить", "secondary");
      retry.addEventListener("click", () => runCompare(event));
      result.replaceChildren(node("p", error.message, "inline-error"), retry);
    }
  }
}

function renderTimeline(detail) {
  const section = group("Хронология");
  const events = detail.timeline ?? [];
  if (!events.length) {
    section.append(node("p", "На момент среза нет событий по этому магазину и товару.", "muted"));
    return section;
  }
  const list = node("ol", undefined, "timeline");
  for (const event of events) {
    const item = node("li", undefined, `timeline-item timeline-item--${event.kind}`);
    const when = node("time", formatDate(event.occurred_at));
    when.dateTime = event.occurred_at;
    item.append(when, node("strong", event.title), node("p", event.detail));
    list.append(item);
  }
  section.append(list);
  return section;
}

function renderQualityMap(body) {
  const board = el("heatmap");
  const empty = el("heatmap-empty");
  const rule = el("quality-rule");
  if (rule) {
    rule.hidden = false;
    rule.textContent = body.rule || "";
  }
  if (!body.days.length || !body.rows.length) {
    empty.hidden = false;
    empty.textContent = "Для этой загрузки нет ценовых наблюдений.";
    return;
  }
  empty.hidden = true;
  const table = node("table", undefined, "heat-table");
  const head = node("tr");
  head.append(node("th", "Магазин"));
  for (const day of body.days) {
    const heading = node("th", day.slice(8) + "." + day.slice(5, 7));
    heading.title = day;
    head.append(heading);
  }
  const thead = node("thead");
  thead.append(head);
  const tbody = node("tbody");
  for (const row of body.rows) {
    const line = node("tr");
    const store = node("th", row.store_id);
    store.scope = "row";
    line.append(store);
    for (const cell of row.cells) {
      const holder = node("td");
      const control = node("button", undefined, "heat-cell heat-cell--quality");
      control.type = "button";
      if (cell.state === "no_data") {
        control.textContent = "—";
        control.classList.add("heat-cell--empty");
        control.setAttribute(
          "aria-label",
          `Магазин ${row.store_id}, ${cell.day}: нет данных`,
        );
      } else {
        const percent = cell.coverage === null ? "—" : `${Math.round(cell.coverage * 100)}%`;
        control.append(node("span", `${cell.comparable}/${cell.observed}`), node("small", percent));
        control.classList.add(cell.discrepancies ? "heat-cell--mid" : "heat-cell--zero");
        control.setAttribute(
          "aria-label",
          `Магазин ${row.store_id}, ${cell.day}: покрытие ${cell.comparable} из ${cell.observed}, ${percent}, расхождений ${cell.discrepancies}`,
        );
      }
      control.addEventListener("click", () => openQualityCell(row.store_id, cell));
      holder.append(control);
      line.append(holder);
    }
    tbody.append(line);
  }
  table.append(thead, tbody);
  board.append(table);
}

function openQualityCell(storeId, cell) {
  const panel = el("quality-detail");
  if (!panel) return;
  if (cell.state === "no_data") {
    startLookup("quality");
    panel.hidden = false;
    panel.replaceChildren(
      node("h3", `${storeId} · ${cell.day}`),
      node("p", "Нет данных: в этом срезе у магазина нет ценовых наблюдений. Это не нулевое покрытие."),
    );
    return;
  }
  loadQualityDetails(storeId, cell);
}

function loadQualityDetails(storeId, cell, reason = "", offset = 0) {
  const panel = el("quality-detail");
  panel.hidden = false;
  panel.replaceChildren(node("p", "Загружаем пары…", "empty-state"));
  const controller = startLookup("quality");
  const query = new URLSearchParams({ store_id: storeId, day: cell.day, offset });
  if (reason) query.set("reason", reason);
  request(batchPath(`/quality/pairs?${query}`), { signal: controller.signal })
    .then(({ body }) => {
      if (!activeLookup("quality", controller)) return;
      renderQualityDetail(body, cell, reason);
    })
    .catch((error) => {
      if (error.name === "AbortError" || !activeLookup("quality", controller)) return;
      panel.replaceChildren(node("p", error.message, "inline-error"));
    });
}

function renderQualityDetail(body, cell, reason) {
  const panel = el("quality-detail");
  panel.hidden = false;
  const heading = node(
    "h3",
    `${body.store_id} · ${body.day}: ${cell.comparable} из ${cell.observed}, расхождений ${cell.discrepancies}`,
  );
  const reasons = node("div", undefined, "quality-reasons");
  for (const [key, label] of [["", "Все пары"], ...Object.entries(qualityNames)]) {
    const count = !key ? cell.observed : key === "discrepancy" ? cell.discrepancies : cell[key];
    if (count === undefined || count === null) continue;
    const link = button(`${label}: ${count}`, "secondary");
    link.setAttribute("aria-pressed", String(key === reason));
    link.addEventListener("click", () => loadQualityDetails(body.store_id, cell, key));
    reasons.append(link);
  }
  const list = node("ul", undefined, "compare-list");
  if (!body.items.length) list.append(node("li", "В этой выборке нет пар."));
  for (const item of body.items) {
    const row = node("li");
    row.append(node("strong", `${item.product_id}`));
    const names = item.reasons.map((reason) => qualityNames[reason] || reason).join(", ");
    row.append(
      node(
        "p",
        `${qualityNames[item.primary] || item.primary}. ${names}. Ценник, строка ${item.label_row ?? "—"}; касса, строка ${item.cash_row ?? "—"}${item.part_id ? `, часть ${item.part_id}` : ""}.`,
      ),
    );
    for (const event of item.block_events ?? []) {
      const reference = [`${sourceNames[event.source] || event.source}, строка ${event.row_number}`];
      if (event.part_id) reference.push(`часть ${event.part_id}`);
      if (event.occurred_at) reference.push(formatDate(event.occurred_at));
      row.append(node("p", `${qualityNames[event.reason]} · ${reference.join(" · ")}`));
    }
    list.append(row);
  }
  const note = node(
    "p",
    body.items.length
      ? `Пары ${body.offset + 1}–${body.offset + body.items.length} из ${body.total}.`
      : `Пар в выборке: ${body.total}.`,
    "muted",
  );
  panel.replaceChildren(heading, reasons, note, list);
  if (body.total > body.limit) {
    const navigation = node("div", undefined, "quality-reasons");
    const previous = button("Назад", "secondary");
    previous.disabled = body.offset === 0;
    previous.addEventListener("click", () =>
      loadQualityDetails(body.store_id, cell, reason, Math.max(0, body.offset - body.limit)),
    );
    const next = button("Далее", "secondary");
    next.disabled = body.offset + body.limit >= body.total;
    next.addEventListener("click", () =>
      loadQualityDetails(body.store_id, cell, reason, body.offset + body.limit),
    );
    navigation.append(previous, next);
    panel.append(navigation);
  }
}

async function loadShift() {
  const list = el("shift-list");
  const empty = el("shift-empty");
  const note = el("shift-note");
  if (!list || !empty) return;
  if (note) note.hidden = true;
  const storeId = el("shift-store")?.value || state.shiftStore;
  if (!state.batch || !storeId) {
    cancelSkeleton("shift");
    list.replaceChildren();
    list.removeAttribute("aria-busy");
    empty.hidden = false;
    empty.textContent = "Выберите магазин и составьте план.";
    return;
  }
  empty.hidden = true;
  hideLoading("shift-empty", "Собираем план…");
  const limit = Math.min(100, Math.max(1, Number(el("shift-limit")?.value || 10)));
  const controller = startLookup("shift");
  schedulePending(
    "shift",
    () => showLoading("shift-empty", "Собираем план…"),
    () => {
      hideLoading("shift-empty", "Собираем план…");
      paintShiftSkeletons();
    },
  );
  try {
    const query = new URLSearchParams({ store_id: storeId, limit: String(limit) });
    const { body } = await request(batchPath(`/shift-plan?${query}`), { signal: controller.signal });
    if (!activeLookup("shift", controller)) return;
    cancelSkeleton("shift");
    list.removeAttribute("aria-busy");
    if (el("shift-rule")) el("shift-rule").textContent = body.rule;
    if (note) {
      note.hidden = false;
      note.textContent = body.note
        ? body.note
        : `В плане ${body.items.length} из ${body.available} подходящих позиций.`;
    }
    if (!body.items.length) {
      list.replaceChildren();
      empty.hidden = false;
      empty.textContent = body.note || "Нет подходящих проверок.";
      return;
    }
    empty.hidden = true;
    list.replaceChildren(...body.items.map((item) => renderPriority(item)));
  } catch (error) {
    if (error.name === "AbortError") return;
    if (activeLookup("shift", controller)) {
      cancelSkeleton("shift");
      list.replaceChildren();
      list.removeAttribute("aria-busy");
      empty.hidden = false;
      empty.textContent = error.message;
      const retry = button("Повторить", "secondary");
      retry.addEventListener("click", () => loadShift());
      empty.append(document.createTextNode(" "), retry);
    }
  } finally {
    settlePending("shift", controller, () =>
      hideLoading("shift-empty", "Собираем план…"),
    );
  }
}

function incidentMessage(body) {
  if (body.availability === "insufficient") {
    return "Недостаточно данных: в выбранном периоде нет расхождений с известным прайс-листом и временем кассовой цены.";
  }
  if (body.availability === "empty") {
    return "По этому фильтру групп нет. Правило не объединило расхождения.";
  }
  return "";
}

function incidentQuery() {
  const query = new URLSearchParams();
  const storeId = el("incident-store")?.value;
  const dateFrom = el("incident-from")?.value;
  const dateTo = el("incident-to")?.value;
  if (storeId) query.set("store_id", storeId);
  if (dateFrom) query.set("date_from", dateFrom);
  if (dateTo) query.set("date_to", dateTo);
  return query;
}

async function loadIncidents() {
  const result = el("incident-result");
  if (!result) return;
  if (state.incidentOpen && state.batch) {
    const saved = state.incidentOpen;
    return openIncident(saved.id, saved.params, saved.offset);
  }
  if (!state.batch) {
    cancelSkeleton("incidents");
    result.replaceChildren(node("p", "Выберите загрузку.", "empty-state"));
    result.removeAttribute("aria-busy");
    return;
  }
  hideIncidentLoading();
  const query = incidentQuery();
  const controller = startLookup("incidents");
  schedulePending(
    "incidents",
    showIncidentLoading,
    () => {
      hideIncidentLoading();
      paintIncidentSkeletons();
    },
  );
  try {
    const { body } = await request(batchPath(`/incidents?${query}`), { signal: controller.signal });
    if (!activeLookup("incidents", controller)) return;
    cancelSkeleton("incidents");
    result.removeAttribute("aria-busy");
    renderIncidents(body, query);
  } catch (error) {
    if (error.name === "AbortError") return;
    if (activeLookup("incidents", controller)) {
      cancelSkeleton("incidents");
      result.removeAttribute("aria-busy");
      const retry = button("Повторить", "secondary");
      retry.addEventListener("click", () => loadIncidents());
      result.replaceChildren(node("p", error.message, "inline-error"), retry);
    }
  } finally {
    settlePending("incidents", controller, hideIncidentLoading);
  }
}

function renderIncidents(body, query) {
  const result = el("incident-result");
  const rule = el("incident-rule");
  if (rule) rule.textContent = body.rule;
  const message = incidentMessage(body);
  if (message) {
    result.replaceChildren(node("p", message, "empty-state"));
    return;
  }
  const list = node("div", undefined, "incident-list");
  for (const group of body.groups) {
    const card = node("article", undefined, "panel incident-card");
    card.append(node("h3", group.title));
    card.append(
      node(
        "p",
        `${group.price_list} · ${directionNames[group.direction] || group.direction} · магазинов ${group.stores}, позиций ${group.positions}`,
      ),
    );
    card.append(node("p", group.recommendation, "muted"));
    const open = button("Открыть группу", "secondary");
    open.addEventListener("click", () => openIncident(group.id, query));
    card.append(open);
    list.append(card);
  }
  const count = node("p", `Групп: ${body.total}.`, "muted");
  result.replaceChildren(count, list);
}

function axisPercent(moment, start, end) {
  const from = new Date(start).getTime();
  const to = new Date(end).getTime();
  if (!Number.isFinite(from) || !Number.isFinite(to) || to <= from) return 0;
  const value = new Date(moment).getTime();
  return Math.min(100, Math.max(0, ((value - from) / (to - from)) * 100));
}

function incidentParams(query) {
  const params = query instanceof URLSearchParams ? new URLSearchParams(query) : new URLSearchParams(query || "");
  params.delete("offset");
  params.delete("limit");
  params.delete("store_id");
  return params;
}

function renderIncidentMap(timeline) {
  const zone = timeline.timezone || state.batch?.timezone;
  const highlight = el("incident-store")?.value || "";
  const map = node("section", undefined, "incident-map");
  map.dataset.total = String(timeline.total);
  map.append(node("h3", "Возможный массовый инцидент"));
  map.append(
    node(
      "p",
      "Критерий объединения: один прайс-лист, один знак разницы «касса минус ценник» и окно 60 минут, где начало входит, а конец относится к следующему окну. Окно выровнено по UTC. В группе не меньше трёх магазинов. Общие признаки — гипотеза, результат подтверждает проверка.",
    ),
  );
  map.append(
    node(
      "p",
      `${timeline.price_list}. ${directionNames[timeline.direction] || timeline.direction}. Окно ${formatDate(timeline.window_start, zone)} — ${formatDate(timeline.window_end, zone)}. Магазинов ${timeline.total}.`,
    ),
  );
  const legend = node("ul", undefined, "incident-legend");
  legend.append(
    node("li", "Касса — самое раннее вступление кассовой версии в этой группе."),
    node("li", "Расхождение — самое раннее начало эпизода ценового расхождения."),
    node(
      "li",
      "Окончание эпизода и отметка сотрудника об устранении — разные события. Устранение может быть позже окна наблюдений.",
    ),
  );
  map.append(legend);
  if (!timeline.items.length) {
    map.append(node("p", "На этой странице нет магазинов. Общее число магазинов в группе сохранено.", "empty-state"));
  }
  const lanes = node("ol", undefined, "incident-lanes");
  for (const item of timeline.items) {
    const lane = node("li", undefined, "incident-lane");
    lane.dataset.store = item.store_id;
    if (item.store_id === highlight) {
      lane.classList.add("incident-lane--selected");
      lane.append(node("p", "Выбранный магазин", "incident-selected"));
    }
    const open = button(`Открыть проверку магазина ${item.store_id}`, "ghost");
    open.addEventListener("click", () => {
      state.detailTrigger = open;
      openDetail(item.check_id);
    });
    const counts = item.status_counts;
    const scale = node("div", undefined, "incident-scale");
    scale.setAttribute("aria-hidden", "true");
    const cashMark = node("span", undefined, "incident-mark incident-mark--cash");
    cashMark.style.left = `${axisPercent(item.first_cash_active_from, timeline.axis_start, timeline.axis_end)}%`;
    const mismatchMark = node("span", undefined, "incident-mark incident-mark--mismatch");
    mismatchMark.style.left = `${axisPercent(item.first_mismatch_at, timeline.axis_start, timeline.axis_end)}%`;
    scale.append(cashMark, mismatchMark);
    lane.append(
      open,
      scale,
      node(
        "p",
        `Кассовая версия: ${formatDate(item.first_cash_active_from, zone)}. Начало расхождения: ${formatDate(item.first_mismatch_at, zone)}.`,
      ),
      node("p", `Позиций ${item.positions}, эпизодов ${item.episodes}.`),
      node(
        "p",
        `Сейчас: открыта ${counts.open}, подтверждена ${counts.confirmed}, устранена ${counts.resolved}, отклонена ${counts.dismissed}.`,
      ),
      node(
        "p",
        `Первое подтверждение: ${formatDate(item.first_confirmed_at, zone)}. Первое устранение сотрудником: ${formatDate(item.first_resolved_at, zone)}.`,
      ),
    );
    lanes.append(lane);
  }
  map.append(lanes);
  if (timeline.total > timeline.limit) {
    const nav = node("div", undefined, "incident-map-nav");
    const previous = button("Предыдущие магазины", "secondary");
    previous.disabled = timeline.offset === 0;
    previous.addEventListener("click", () =>
      openIncident(timeline.id, state.incidentOpen?.params || "", Math.max(0, timeline.offset - timeline.limit)),
    );
    const next = button("Следующие магазины", "secondary");
    next.disabled = timeline.offset + timeline.items.length >= timeline.total;
    next.addEventListener("click", () =>
      openIncident(timeline.id, state.incidentOpen?.params || "", timeline.offset + timeline.limit),
    );
    nav.append(previous, next);
    map.append(
      node(
        "p",
        `Магазины ${timeline.offset + 1}–${timeline.offset + timeline.items.length} из ${timeline.total}.`,
        "muted",
      ),
      nav,
    );
  }
  return map;
}

async function openIncident(id, query, offset = 0) {
  const params = incidentParams(query);
  state.incidentOpen = { id, params: params.toString(), offset };
  const result = el("incident-result");
  const controller = startLookup("incidents");
  cancelSkeleton("incidents");
  const detailQuery = new URLSearchParams(params);
  const timelineQuery = new URLSearchParams(params);
  timelineQuery.set("offset", String(offset));
  timelineQuery.set("limit", "50");
  if (result && !result.querySelector(".incident-map")) {
    result.replaceChildren(node("p", "Собираем карту инцидента…", "empty-state"));
  }
  result?.setAttribute("aria-busy", "true");
  try {
    const [detail, timeline] = await Promise.all([
      request(batchPath(`/incidents/${encodeURIComponent(id)}?${detailQuery}`), { signal: controller.signal }),
      request(batchPath(`/incidents/${encodeURIComponent(id)}/timeline?${timelineQuery}`), {
        signal: controller.signal,
      }),
    ]);
    if (!activeLookup("incidents", controller)) return;
    const body = detail.body;
    const card = node("article", undefined, "panel incident-card");
    card.append(node("h3", body.title));
    card.append(
      node(
        "p",
        `Прайс-лист ${body.price_list}. ${directionNames[body.direction] || body.direction}. Магазинов ${body.stores}, позиций ${body.positions}.`,
      ),
    );
    card.append(node("p", body.recommendation));
    const list = node("ul", undefined, "compare-list");
    for (const item of body.items) {
      const row = node("li");
      row.append(node("strong", `${item.store_id} · ${item.product_id}`));
      row.append(node("p", `${money(item.label_price)} → касса ${money(item.cash_price)}`));
      const open = button("Открыть проверку", "ghost");
      open.addEventListener("click", () => {
        state.detailTrigger = open;
        openDetail(item.id);
      });
      row.append(open);
      list.append(row);
    }
    const back = button("К списку групп", "secondary");
    back.addEventListener("click", () => {
      state.incidentOpen = null;
      loadIncidents();
    });
    result.replaceChildren(
      renderIncidentMap(timeline.body),
      card,
      node("p", `Проверок в группе: ${body.total}. Окончание эпизода смотрите в карточке: это не отметка об устранении.`, "muted"),
      list,
      back,
    );
  } catch (error) {
    if (error.name === "AbortError" || !activeLookup("incidents", controller)) return;
    const retry = button("Повторить", "secondary");
    retry.addEventListener("click", () => openIncident(id, params, offset));
    const back = button("К списку групп", "secondary");
    back.addEventListener("click", () => {
      state.incidentOpen = null;
      loadIncidents();
    });
    const alert = node("p", error.message, "inline-error");
    alert.setAttribute("role", "alert");
    result.replaceChildren(alert, retry, back);
  } finally {
    if (activeLookup("incidents", controller)) result?.removeAttribute("aria-busy");
  }
}

const widgetCatalog = [
  ["metrics", "Показатели"],
  ["priority", "Что проверить первым"],
  ["shift", "План на смену"],
  ["heatmap", "Карта рисков"],
  ["incidents", "Массовые инциденты"],
  ["compare", "Сравнение загрузок"],
  ["stores", "Где нужна проверка"],
];

function readWidgets() {
  try {
    const parsed = JSON.parse(localStorage.getItem("price-control.widgets") || "null");
    const known = new Set(widgetCatalog.map(([id]) => id));
    if (Array.isArray(parsed) && parsed.every((id) => known.has(id))) return parsed;
  } catch {
    // Keep the full dashboard when storage is unavailable.
  }
  return widgetCatalog.map(([id]) => id);
}

function writeWidgets(ids) {
  try {
    localStorage.setItem("price-control.widgets", JSON.stringify(ids));
  } catch {
    // The current view still updates even if the browser blocks storage.
  }
}

function closeWidgetMenu() {
  const menu = el("widget-menu");
  const button = el("add-widget");
  if (menu) menu.hidden = true;
  if (button) button.setAttribute("aria-expanded", "false");
}

function paintWidgets(active) {
  const chosen = new Set(active);
  document.querySelectorAll(".widget").forEach((widget) => {
    widget.hidden = !chosen.has(widget.dataset.widget);
  });
  const empty = el("widgets-empty");
  if (empty) empty.hidden = active.length > 0;
  const menu = el("widget-menu");
  if (!menu) return;
  menu.replaceChildren();
  const missing = widgetCatalog.filter(([id]) => !chosen.has(id));
  if (!missing.length) {
    menu.append(node("p", "Все виджеты уже на обзоре.", "widget-menu-note"));
    return;
  }
  for (const [id, label] of missing) {
    const item = node("button", label, "widget-menu-item");
    item.type = "button";
    item.setAttribute("role", "menuitem");
    item.addEventListener("click", () => addWidget(id));
    menu.append(item);
  }
}

function addWidget(id) {
  const current = new Set(readWidgets());
  current.add(id);
  const ordered = widgetCatalog.map(([key]) => key).filter((key) => current.has(key));
  writeWidgets(ordered);
  paintWidgets(ordered);
  closeWidgetMenu();
}

function bindDashboard() {
  const button = el("add-widget");
  const menu = el("widget-menu");
  paintWidgets(readWidgets());
  if (!button || !menu) return;
  button.addEventListener("click", () => {
    const open = button.getAttribute("aria-expanded") === "true";
    if (open) {
      closeWidgetMenu();
      return;
    }
    paintWidgets(readWidgets());
    menu.hidden = false;
    button.setAttribute("aria-expanded", "true");
  });
  document.querySelectorAll("[data-remove-widget]").forEach((control) => {
    control.addEventListener("click", () => {
      const next = readWidgets().filter((id) => id !== control.dataset.removeWidget);
      writeWidgets(next);
      paintWidgets(next);
    });
  });
  document.addEventListener("pointerdown", (event) => {
    if (menu.hidden) return;
    const target = event.target;
    if (!(target instanceof Node)) return;
    if (button.contains(target) || menu.contains(target)) return;
    closeWidgetMenu();
  });
  document.addEventListener("keydown", (event) => {
    if (event.key !== "Escape" || menu.hidden) return;
    event.preventDefault();
    closeWidgetMenu();
    button.focus();
  });
}

function syncFileField(field) {
  const input = field.querySelector('input[type="file"]');
  const name = field.querySelector(".file-name");
  if (!input || !name) return;
  const file = input.files?.[0];
  name.textContent = file ? file.name : "Файл не выбран";
  name.classList.toggle("is-empty", !file);
}

function bindFileFields(root = document) {
  root.querySelectorAll(".file-field").forEach((field) => {
    if (field.dataset.bound === "true") return;
    field.dataset.bound = "true";
    field.querySelector('input[type="file"]')?.addEventListener("change", () => {
      syncFileField(field);
    });
    syncFileField(field);
  });
}

function bindActions() {
  bindDashboard();
  bindFloatingFields();
  bindFileFields();
  enhanceSelects();
  enhanceDateInputs();
  enhanceNumbers();
  for (const form of [filterForm, uploadForm]) {
    form.addEventListener("reset", () => {
      setTimeout(() => {
        bindFloatingFields(form);
        refreshCustomSelects(form);
        refreshDateFields(form);
        form.querySelectorAll(".file-field").forEach(syncFileField);
      }, 0);
    });
  }
  document.addEventListener("pointerdown", (event) => {
    if (!openSelect) return;
    const target = event.target;
    if (!(target instanceof Node)) return;
    if (openSelect.root.contains(target)) return;
    closeCustomSelect();
  });
  document.addEventListener("keydown", (event) => {
    if (event.key !== "Escape" || !openSelect) return;
    event.preventDefault();
    event.stopPropagation();
    const trigger = openSelect.trigger;
    closeCustomSelect();
    trigger.focus();
  });
  document.addEventListener(
    "scroll",
    () => {
      if (openSelect) openSelect.placeMenu();
    },
    true,
  );
  window.addEventListener("resize", () => {
    if (openSelect) openSelect.placeMenu();
  });
  document.addEventListener("pointerdown", (event) => {
    if (!openMenu) return;
    const target = event.target;
    if (!(target instanceof Node)) return;
    if (openMenu.trigger.contains(target) || openMenu.panel.contains(target)) return;
    closeRowMenu();
  });
  document.addEventListener("keydown", (event) => {
    if (event.key !== "Escape" || !openMenu) return;
    event.preventDefault();
    event.stopPropagation();
    const trigger = openMenu.trigger;
    closeRowMenu();
    trigger.focus();
  });
  document.addEventListener(
    "scroll",
    () => {
      if (openMenu) positionRowMenu(openMenu.trigger, openMenu.panel);
    },
    true,
  );
  window.addEventListener("resize", () => closeRowMenu());
  for (const item of navItems) {
    item.addEventListener("click", (event) => {
      event.preventDefault();
      message("global-error");
      setView(item.dataset.view);
    });
  }
  batchSelect.addEventListener("change", () => {
    message("global-error");
    message("status-message");
    const batch = state.batches.get(batchSelect.value);
    if (batch) {
      setBatch(batch);
      if (state.view === "imports") loadImportHistory();
    }
  });
  uploadForm.addEventListener("submit", upload);

  let filterTimer;
  const applyFilters = () => {
    clearTimeout(filterTimer);
    state.checkOffset = 0;
    loadChecks();
  };
  filterForm.addEventListener("submit", (event) => {
    event.preventDefault();
    applyFilters();
  });
  filterForm.addEventListener("change", (event) => {
    if (event.target.name !== "product_id") applyFilters();
  });
  filterForm.elements.namedItem("product_id")?.addEventListener("input", () => {
    clearTimeout(filterTimer);
    state.lookups.get("checks")?.abort();
    pagination("check", null);
    filterTimer = setTimeout(applyFilters, 250);
  });
  el("check-reset")?.addEventListener("click", () => {
    filterForm.reset();
    state.day = null;
    applyFilters();
  });
  el("priority-store")?.addEventListener("change", () => {
    state.priorityStore = el("priority-store").value;
    const shiftStore = el("shift-store");
    if (shiftStore && !state.shiftStore) shiftStore.value = state.priorityStore;
    loadPriority();
  });
  el("heat-mode-risk")?.addEventListener("click", () => setHeatMode("risk"));
  el("heat-mode-quality")?.addEventListener("click", () => setHeatMode("quality"));
  el("shift-form")?.addEventListener("submit", (event) => {
    event.preventDefault();
    state.shiftStore = el("shift-store").value;
    loadShift();
  });
  el("incident-form")?.addEventListener("submit", (event) => {
    event.preventDefault();
    if (state.incidentOpen) {
      openIncident(state.incidentOpen.id, incidentQuery(), 0);
      return;
    }
    loadIncidents();
  });
  el("compare-form")?.addEventListener("submit", runCompare);
  el("job-retry")?.addEventListener("click", () => {
    const id = rememberedJob();
    if (id) watchJob(id);
  });
  attachPagination("check", "checkOffset", loadChecks);
  attachPagination("issue", "issueOffset", loadIssues);
  attachPagination("import", "importOffset", loadImportHistory);
  el("detail-close").addEventListener("click", (event) => {
    event.preventDefault();
    closeDetail();
  });
  detailDialog.addEventListener("cancel", (event) => {
    event.preventDefault();
    closeDetail();
  });
}

async function initialize() {
  bindActions();
  renderView();
  setMutationBusy(true);
  scheduleSkeleton("boot", paintBootSkeletons);
  try {
    const batch = await loadLatestBatches(rememberedBatch());
    cancelSkeleton("boot");
    setBatch(batch);
    if (state.view === "imports") {
      loadImportHistory();
      resumeJob();
    }
  } catch (error) {
    cancelSkeleton("boot");
    renderBatchSelect();
    renderOverview(null);
    message("global-error", error.message);
    if (state.view === "checks") loadChecks();
  } finally {
    setMutationBusy(false);
  }
}

let started = false;

export function start() {
  if (started) return;
  started = true;
  void initialize();
}

export function stop() {
  started = false;
  stopJobWatch();
  clearTimeout(state.replayTimer);
  for (const controller of state.lookups.values()) controller.abort();
}
