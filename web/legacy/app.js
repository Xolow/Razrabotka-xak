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
};

function node(tag, text, classes) {
  const element = document.createElement(tag);
  if (text !== undefined && text !== null) element.textContent = String(text);
  if (classes) element.className = classes;
  return element;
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
    '<svg width="18" height="18" viewBox="0 0 18 18" aria-hidden="true"><circle cx="3.5" cy="9" r="1.35" fill="currentColor"/><circle cx="9" cy="9" r="1.35" fill="currentColor"/><circle cx="14.5" cy="9" r="1.35" fill="currentColor"/></svg>';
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
  return field;
}

function option(value, label) {
  return new Option(label, value);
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

function connection(value, label) {
  const target = el("connection-state");
  target.dataset.state = value;
  const caption = target.querySelector("[data-connection-label]") ?? target;
  caption.textContent = label;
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

function renderBatchSelect() {
  const selected = state.batch;
  const options = state.latestBatches.map((id) => state.batches.get(id));
  if (selected && !state.latestBatches.includes(selected.id))
    options.unshift(selected);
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
  for (const key of ["summary", "checks", "issues", "priority", "heatmap", "compare", "shift", "incidents", "quality"])
    state.lookups.get(key)?.abort();
  for (const id of ["overview-metrics", "check-rows", "issue-rows"])
    el(id).removeAttribute("aria-busy");
  state.batch = batch;
  state.checkOffset = 0;
  state.issueOffset = 0;
  state.day = null;
  if (batch) state.batches.set(batch.id, batch);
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
  el("overview-metrics").replaceChildren();
  el("store-rows").replaceChildren();
  if (el("store-count"))
    el("store-count").textContent = summary
      ? integer.format(summary.stores.length)
      : "—";
  const date = state.batch
    ? `Срез ${formatDate(state.batch.as_of)} · ${state.batch.timezone}`
    : "";
  message("overview-scope", date);
  if (!summary) {
    message(
      "overview-empty",
      state.batch
        ? "Загружаем показатели…"
        : "Загрузите файлы или откройте демо, чтобы увидеть показатели.",
    );
    return;
  }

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
      message("overview-empty", error.message);
      message("global-error", error.message);
    }
  } finally {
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

function renderCheck(item) {
  const row = node("tr");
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
    message("check-empty", "Выберите загрузку, чтобы увидеть проверки.");
    return;
  }
  const controller = startLookup("checks");
  if (!preserve) message("check-empty", "Загружаем проверки…");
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
    if (!body.items.length && body.total && state.checkOffset) {
      state.checkOffset = Math.floor((body.total - 1) / pageSize) * pageSize;
      return loadChecks();
    }
    table.replaceChildren(...body.items.map(renderCheck));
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
      table.replaceChildren();
      message("check-empty", error.message);
    }
  } finally {
    if (activeLookup("checks", controller)) table.removeAttribute("aria-busy");
  }
}

async function loadIssues() {
  const table = el("issue-rows");
  table.replaceChildren();
  pagination("issue", null);
  if (!state.batch) {
    message("issue-empty", "Выберите загрузку, чтобы увидеть ошибки строк.");
    return;
  }
  const controller = startLookup("issues");
  table.setAttribute("aria-busy", "true");
  message("issue-empty", "Загружаем ошибки строк…");

  try {
    const { body } = await request(
      batchPath(`/issues?offset=${state.issueOffset}&limit=${pageSize}`),
      { signal: controller.signal },
    );
    if (!activeLookup("issues", controller)) return;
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
    if (activeLookup("issues", controller))
      message("issue-empty", error.message);
  } finally {
    if (activeLookup("issues", controller)) table.removeAttribute("aria-busy");
  }
}

function renderImport(batch) {
  const row = node("article", undefined, "batch-item");
  const selected = batch.id === state.batch?.id;
  row.dataset.batchId = batch.id;
  const count = batch.counts;
  const summary = node("div", undefined, "batch-summary");
  summary.append(
    pair(formatDate(batch.uploaded_at, batch.timezone), batch.id),
    node(
      "small",
      `Срез ${formatDate(batch.as_of, batch.timezone)} · ${batch.timezone}`,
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
      : `Выбрать загрузку от ${formatDate(batch.uploaded_at, batch.timezone)}`,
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
  if (!table.children.length)
    message("import-history-empty", "Загружаем историю импортов…");

  try {
    const { body } = await request(
      `${api}/batches?offset=${state.importOffset}&limit=${pageSize}`,
      { signal: controller.signal },
    );
    if (!activeLookup("imports", controller)) return;
    for (const batch of body.items) state.batches.set(batch.id, batch);
    table.replaceChildren(...body.items.map(renderImport));
    message(
      "import-history-empty",
      body.items.length ? "" : "Загрузок пока нет.",
    );
    pagination("import", body);
    if (el("import-count"))
      el("import-count").textContent = integer.format(body.total);
  } catch (error) {
    if (activeLookup("imports", controller))
      message("import-history-empty", error.message);
  } finally {
    if (activeLookup("imports", controller)) table.removeAttribute("aria-busy");
  }
}

async function loadLatestBatches(preferredId) {
  const { body } = await request(`${api}/batches?limit=50`);
  state.latestBatches = body.items.map((batch) => batch.id);
  for (const batch of body.items) state.batches.set(batch.id, batch);
  let selected = state.batches.get(preferredId);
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
  el("detail-body").replaceChildren(
    section,
    renderTimeline(detail),
    renderActions(detail),
    renderSources(detail),
    renderHistory(detail),
  );
}

function closeDetail() {
  const trigger = state.detailTrigger;
  const id = state.detailId;
  state.detailId = null;
  state.detailTrigger = null;
  state.detailVersion++;
  state.lookups.get("detail")?.abort();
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
  el("demo-button").disabled = busy;
  uploadForm.setAttribute("aria-busy", String(busy));
  for (const control of uploadForm.elements) control.disabled = busy;
}

async function saveBatch(path, options, isDemo) {
  if (state.mutating) return;
  setMutationBusy(true);
  message("global-error");
  message("upload-error");
  message("status-message", isDemo ? "Открываем демо…" : "");
  if (!isDemo) message("upload-status", "Обрабатываем загрузку…");
  try {
    const { body, status } = await request(path, options);
    const batch = body.batch ?? body;
    state.batches.set(batch.id, batch);
    state.importOffset = 0;
    if (!state.latestBatches.includes(batch.id))
      state.latestBatches.unshift(batch.id);
    setBatch(batch, { show: isDemo ? "overview" : "imports" });
    connection("ready", "Сервис доступен");
    if (isDemo) message("status-message", "Демо-набор открыт.");
    else {
      uploadForm.reset();
      message(
        "upload-status",
        status === 200
          ? "Эта загрузка уже есть в истории."
          : `Загрузка завершена. Проверок: ${integer.format(batch.counts.checks ?? 0)}, ошибок строк: ${integer.format(batch.counts.import_issues ?? 0)}.`,
      );
    }
  } catch (error) {
    message(isDemo ? "status-message" : "upload-status");
    message(isDemo ? "global-error" : "upload-error", error.message);
  } finally {
    setMutationBusy(false);
  }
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
  const { body } = await request(`${api}/batches/${encodeURIComponent(job.batch_id)}`);
  state.batches.set(body.id, body);
  state.importOffset = 0;
  if (!state.latestBatches.includes(body.id)) state.latestBatches.unshift(body.id);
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
    connection("ready", "Сервис доступен");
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
  list.replaceChildren();
  if (!state.batch || !state.priorityStore) {
    empty.hidden = false;
    empty.textContent = state.batch
      ? "Выберите магазин, чтобы увидеть очередь."
      : "Загрузите данные, чтобы увидеть очередь.";
    return;
  }
  empty.hidden = false;
  empty.textContent = "Загружаем очередь…";
  const controller = startLookup("priority");
  try {
    const query = new URLSearchParams({ store_id: state.priorityStore });
    const { body } = await request(batchPath(`/priority?${query}`), {
      signal: controller.signal,
    });
    if (!activeLookup("priority", controller)) return;
    if (!body.length) {
      empty.hidden = false;
      empty.textContent = "Нет актуальных незакрытых проверок для этого магазина.";
      return;
    }
    empty.hidden = true;
    list.replaceChildren(...body.map(renderPriority));
  } catch (error) {
    if (error.name === "AbortError") return;
    if (activeLookup("priority", controller)) {
      empty.hidden = false;
      empty.textContent = error.message;
    }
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
  board.replaceChildren();
  if (!state.batch) {
    empty.hidden = false;
    empty.textContent = "Загрузите данные, чтобы увидеть карту.";
    return;
  }
  empty.hidden = false;
  empty.textContent = "Загружаем карту…";
  const controller = startLookup("heatmap");
  try {
    const path = state.heatMode === "quality" ? "/quality" : "/heatmap";
    const { body } = await request(batchPath(path), { signal: controller.signal });
    if (!activeLookup("heatmap", controller)) return;
    renderHeatmap(body);
  } catch (error) {
    if (error.name === "AbortError") return;
    if (activeLookup("heatmap", controller)) {
      empty.hidden = false;
      empty.replaceChildren(document.createTextNode(`${error.message} `));
      const retry = button("Повторить", "secondary");
      retry.addEventListener("click", () => loadHeatmap());
      empty.append(retry);
    }
  }
}

function fillCompareSelects() {
  const previousSelect = el("compare-previous");
  const currentSelect = el("compare-current");
  if (!previousSelect || !currentSelect) return;
  const batches = state.latestBatches
    .map((id) => state.batches.get(id))
    .filter(Boolean);
  if (state.batch && !batches.some((batch) => batch.id === state.batch.id))
    batches.unshift(state.batch);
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
  list.replaceChildren();
  if (note) note.hidden = true;
  const storeId = el("shift-store")?.value || state.shiftStore;
  if (!state.batch || !storeId) {
    empty.hidden = false;
    empty.textContent = "Выберите магазин и составьте план.";
    return;
  }
  empty.hidden = false;
  empty.textContent = "Собираем план…";
  const limit = Math.min(100, Math.max(1, Number(el("shift-limit")?.value || 10)));
  const controller = startLookup("shift");
  try {
    const query = new URLSearchParams({ store_id: storeId, limit: String(limit) });
    const { body } = await request(batchPath(`/shift-plan?${query}`), { signal: controller.signal });
    if (!activeLookup("shift", controller)) return;
    if (el("shift-rule")) el("shift-rule").textContent = body.rule;
    if (note) {
      note.hidden = false;
      note.textContent = body.note
        ? body.note
        : `В плане ${body.items.length} из ${body.available} подходящих позиций.`;
    }
    if (!body.items.length) {
      empty.hidden = false;
      empty.textContent = body.note || "Нет подходящих проверок.";
      return;
    }
    empty.hidden = true;
    list.replaceChildren(...body.items.map((item) => renderPriority(item)));
  } catch (error) {
    if (error.name === "AbortError") return;
    if (activeLookup("shift", controller)) {
      empty.hidden = false;
      empty.textContent = error.message;
      const retry = button("Повторить", "secondary");
      retry.addEventListener("click", () => loadShift());
      empty.append(document.createTextNode(" "), retry);
    }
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

async function loadIncidents() {
  const result = el("incident-result");
  if (!result) return;
  if (!state.batch) {
    result.replaceChildren(node("p", "Выберите загрузку.", "empty-state"));
    return;
  }
  result.replaceChildren(node("p", "Ищем группы…", "empty-state"));
  const query = new URLSearchParams();
  const storeId = el("incident-store")?.value;
  const dateFrom = el("incident-from")?.value;
  const dateTo = el("incident-to")?.value;
  if (storeId) query.set("store_id", storeId);
  if (dateFrom) query.set("date_from", dateFrom);
  if (dateTo) query.set("date_to", dateTo);
  const controller = startLookup("incidents");
  try {
    const { body } = await request(batchPath(`/incidents?${query}`), { signal: controller.signal });
    if (!activeLookup("incidents", controller)) return;
    renderIncidents(body, query);
  } catch (error) {
    if (error.name === "AbortError") return;
    if (activeLookup("incidents", controller)) {
      const retry = button("Повторить", "secondary");
      retry.addEventListener("click", () => loadIncidents());
      result.replaceChildren(node("p", error.message, "inline-error"), retry);
    }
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

async function openIncident(id, query) {
  const result = el("incident-result");
  const controller = startLookup("incidents");
  try {
    const { body } = await request(batchPath(`/incidents/${encodeURIComponent(id)}?${query}`), {
      signal: controller.signal,
    });
    if (!activeLookup("incidents", controller)) return;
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
    back.addEventListener("click", () => loadIncidents());
    result.replaceChildren(card, node("p", `Проверок в группе: ${body.total}.`, "muted"), list, back);
  } catch (error) {
    if (error.name === "AbortError") return;
    result.replaceChildren(node("p", error.message, "inline-error"));
  }
}

function bindActions() {
  bindFloatingFields();
  for (const form of [filterForm, uploadForm]) {
    form.addEventListener("reset", () => {
      setTimeout(() => bindFloatingFields(form), 0);
    });
  }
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
  el("demo-button").addEventListener("click", () =>
    saveBatch(`${api}/demo`, { method: "POST" }, true),
  );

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
  connection("loading", "Подключаемся");
  try {
    const batch = await loadLatestBatches(rememberedBatch());
    setBatch(batch);
    if (state.view === "imports") {
      loadImportHistory();
      resumeJob();
    }
    connection("ready", "Сервис доступен");
  } catch (error) {
    renderBatchSelect();
    renderOverview(null);
    connection("error", "Нет связи");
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
  for (const controller of state.lookups.values()) controller.abort();
}
