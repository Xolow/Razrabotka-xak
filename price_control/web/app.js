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

  const link = el("export-link");
  if (selected) {
    link.href = batchPath("/export.xlsx");
    link.removeAttribute("aria-disabled");
    link.removeAttribute("tabindex");
  } else {
    link.removeAttribute("href");
    link.setAttribute("aria-disabled", "true");
    link.tabIndex = -1;
  }
}

function renderView() {
  for (const view of views) el(`view-${view}`).hidden = view !== state.view;
  for (const item of navItems) {
    const active = item.dataset.view === state.view;
    item.classList.toggle("is-active", active);
    if (active) item.setAttribute("aria-current", "page");
    else item.removeAttribute("aria-current");
  }
}

function setView(view) {
  state.view = view;
  renderView();
  rememberLocation();
  if (view === "checks") loadChecks();
  if (view === "imports") {
    loadImportHistory();
    loadIssues();
  }
}

function setBatch(batch, { show } = {}) {
  if (detailDialog.open) closeDetail();
  for (const key of ["summary", "checks", "issues"])
    state.lookups.get(key)?.abort();
  for (const id of ["overview-metrics", "check-rows", "issue-rows"])
    el(id).removeAttribute("aria-busy");
  state.batch = batch;
  state.checkOffset = 0;
  state.issueOffset = 0;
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
      `Проверок всего: ${integer.format(summary.checks)}`,
    ),
    metric(
      "Доля подтверждённых",
      decimalOrDash(summary.confirmed_share, percentage),
      summary.confirmed_share === null
        ? "Нет проверок с результатом"
        : `${integer.format(summary.confirmed_checks)} из ${integer.format(summary.checked_with_outcome)} проверок`,
    ),
    metric(
      "Среднее время устранения",
      decimalOrDash(summary.average_resolution_minutes, decimal),
      summary.average_resolution_minutes === null
        ? "Нет устранённых случаев"
        : `Минуты · случаев: ${integer.format(summary.resolved_checks)}`,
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
    const open = button("Смотреть проверки");
    open.dataset.storeId = store.store_id;
    open.setAttribute(
      "aria-label",
      `Смотреть проверки магазина ${store.store_id}`,
    );
    open.addEventListener("click", () => {
      filterForm.reset();
      el("check-store").value = store.store_id;
      state.checkOffset = 0;
      setView("checks");
    });
    cell(row, open);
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
  const open = button("Открыть");
  open.dataset.checkId = item.id;
  open.setAttribute(
    "aria-label",
    `Открыть проверку ${item.product_id}, магазин ${item.store_id}`,
  );
  open.addEventListener("click", () => {
    state.detailTrigger = open;
    openDetail(item.id);
  });
  cell(row, open);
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

function sourceValue(field, value) {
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
  const label = node("label", "Примечание");
  label.htmlFor = "detail-note";
  const note = node("textarea");
  note.id = "detail-note";
  note.name = "note";
  note.maxLength = 1000;
  note.rows = 3;
  note.placeholder = "Что выяснили при проверке";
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
  form.append(label, note, error, wrapper);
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
    ["Ценник", money(detail.label_price)],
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

function upload(event) {
  event.preventDefault();
  message("upload-error");
  message("upload-status");
  const body = new FormData(uploadForm);
  const asOf = body.get("as_of");
  if (asOf) {
    const date = new Date(asOf);
    if (!Number.isFinite(date.valueOf())) {
      message("upload-error", "Введите корректную дату и время среза.");
      return;
    }
    body.set("as_of", date.toISOString());
  } else body.delete("as_of");
  if (!body.get("print_delay_minutes")) body.delete("print_delay_minutes");
  saveBatch(`${api}/batches`, { method: "POST", body }, false);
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

function bindActions() {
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
    applyFilters();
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
    if (state.view === "imports") loadImportHistory();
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

initialize();
