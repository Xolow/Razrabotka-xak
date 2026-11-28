import { test, expect } from "@playwright/test";
import path from "node:path";

test.use({ timezoneId: "Europe/Moscow" });

test("organizer workflow through the gateway", async ({ page, request }) => {
  const username = process.env.DEMO_USERNAME,
    password = process.env.DEMO_PASSWORD;
  if (!username || !password)
    throw new Error("Укажите DEMO_USERNAME и DEMO_PASSWORD");
  const login = await request.post("/api/v1/auth/login", {
    data: { username, password },
  });
  expect(login.ok()).toBeTruthy();
  const { access_token } = await login.json();
  const headers = { Authorization: `Bearer ${access_token}` };
  const suffix = Date.now().toString();
  async function create(url: string, data: unknown) {
    const r = await request.post(`/api/v1/${url}`, { headers, data });
    expect(r.ok(), await r.text()).toBeTruthy();
    return r.json();
  }
  const one = await create("students", {
    external_id: `E2E-A-${suffix}`,
    full_name: `Тест Первый ${suffix}`,
    group_name: "ТЕСТ",
    contact: "test@example.invalid",
  });
  const two = await create("students", {
    external_id: `E2E-B-${suffix}`,
    full_name: `Тест Второй ${suffix}`,
    group_name: "ТЕСТ",
    contact: "test@example.invalid",
  });
  const event = await create("events", {
    external_id: `E2E-E-${suffix}`,
    title: `Тестовое мероприятие ${suffix}`,
    event_datetime: "2020-01-01T12:00:00Z",
    location: "Тест",
    capacity: 1,
    organizer: "Тест",
  });
  await page.goto("/login");
  let loginPosts = 0;
  page.on("request", (request) => {
    if (
      request.url().endsWith("/api/v1/auth/login") &&
      request.method() === "POST"
    )
      loginPosts++;
  });
  await page.getByLabel("Логин", { exact: true }).fill("   ");
  await page.getByLabel("Пароль").fill(password);
  await page.getByRole("button", { name: "Войти", exact: true }).click();
  await expect(
    page.getByRole("alert").filter({ hasText: "Введите логин и пароль" }),
  ).toBeVisible();
  expect(loginPosts).toBe(0);
  await page.getByLabel("Логин", { exact: true }).fill(username);
  await page.getByLabel("Пароль").fill(password);
  await page.getByRole("button", { name: "Войти", exact: true }).click();
  await expect(page).toHaveURL(/dashboard/);
  await page.getByRole("link", { name: "Студенты" }).click();
  await expect(page.getByLabel("Идентификатор", { exact: true })).toHaveCount(
    0,
  );
  let studentPosts = 0;
  page.on("request", (request) => {
    if (
      request.url().endsWith("/api/v1/students") &&
      request.method() === "POST"
    )
      studentPosts++;
  });
  await page.getByLabel("ФИО").fill("   ");
  await page.getByLabel("Группа", { exact: true }).last().fill("ТЕСТ");
  await page.getByLabel("Контакт").fill("test@example.invalid");
  await page.getByRole("button", { name: "Сохранить" }).click();
  await expect(
    page.getByRole("alert").filter({ hasText: "Заполните обязательные поля" }),
  ).toBeVisible();
  expect(studentPosts).toBe(0);
  const newName = `Через форму ${suffix}`;
  await page.getByLabel("ФИО").fill(newName);
  const createdResponse = page.waitForResponse(
    (response) =>
      response.url().endsWith("/api/v1/students") &&
      response.request().method() === "POST",
  );
  await page.getByRole("button", { name: "Сохранить" }).click();
  const createdStudent = await (await createdResponse).json();
  expect(createdStudent.external_id).toBeTruthy();
  await page.getByLabel("Поиск", { exact: true }).fill(newName);
  const studentRow = page.getByRole("row").filter({ hasText: newName });
  await expect(studentRow).toContainText(createdStudent.external_id);
  await page.getByLabel("Контакт").fill("draft@example.invalid");
  const studentEdit = studentRow.getByRole("button", { name: "Редактировать" });
  await studentEdit.click();
  const studentDialog = page.getByRole("dialog", { name: "Редактировать студента" });
  await expect(studentDialog.getByLabel("ФИО")).toHaveValue(newName);
  await studentDialog.getByLabel("Группа").fill("Черновик");
  await page.keyboard.press("Escape");
  await expect(studentDialog).toBeHidden();
  await expect(studentEdit).toBeFocused();
  await studentEdit.click();
  await expect(studentDialog.getByLabel("Группа")).toHaveValue("ТЕСТ");
  await studentDialog.getByLabel("Группа").fill("ТЕСТ-ИЗМ");
  await studentDialog.getByRole("button", { name: "Сохранить" }).click();
  await expect(studentDialog).toBeHidden();
  await expect(studentRow).toContainText("ТЕСТ-ИЗМ");
  await expect(page.getByRole("textbox", { name: "Контакт" })).toHaveValue("draft@example.invalid");
  await page.getByRole("link", { name: "Мероприятия" }).click();
  await expect(page.locator("form:visible")).toHaveCount(0);
  await page.getByRole("button", { name: "Создать мероприятие" }).click();
  const eventDialog = page.getByRole("dialog", { name: "Создать мероприятие" });
  await expect(eventDialog.getByLabel("Название", { exact: true })).toBeFocused();
  await expect(eventDialog.getByLabel("Идентификатор", { exact: true })).toHaveCount(
    0,
  );
  let eventPosts = 0;
  page.on("request", (request) => {
    if (request.url().endsWith("/api/v1/events") && request.method() === "POST")
      eventPosts++;
  });
  await eventDialog.getByLabel("Название", { exact: true }).fill("   ");
  await eventDialog.getByRole("button", { name: "Открыть календарь: Дата" }).click();
  await eventDialog.getByRole("button", { name: "Сегодня", exact: true }).click();
  await expect(eventDialog.getByLabel("Дата", { exact: true })).toHaveValue(/\d{2}\.\d{2}\.\d{4}/);
  await eventDialog.getByLabel("Дата", { exact: true }).fill("01012030");
  await eventDialog.getByLabel("Время", { exact: true }).fill("1200");
  await eventDialog.getByLabel("Место", { exact: true }).fill("Тест");
  await eventDialog.getByLabel("Организатор", { exact: true }).fill("Тест");
  await eventDialog.getByRole("button", { name: "Сохранить" }).click();
  await expect(
    eventDialog.getByRole("alert").filter({ hasText: "Заполните обязательные поля" }),
  ).toBeVisible();
  expect(eventPosts).toBe(0);
  await eventDialog
    .getByLabel("Название", { exact: true })
    .fill(`Через форму ${suffix}`);
  await eventDialog.getByLabel("Вместимость", { exact: true }).fill("0");
  await eventDialog.getByRole("button", { name: "Сохранить" }).click();
  expect(eventPosts).toBe(0);
  await eventDialog.getByLabel("Вместимость", { exact: true }).fill("2");
  const createdEventResponse = page.waitForResponse(
    (response) =>
      response.url().endsWith("/api/v1/events") &&
      response.request().method() === "POST",
  );
  await eventDialog.getByRole("button", { name: "Сохранить" }).click();
  const createdEvent = await (await createdEventResponse).json();
  expect(createdEvent.external_id).toBeTruthy();
  await expect(eventDialog).toBeHidden();
  await page.getByLabel("Поиск").fill(event.title);
  await page.getByRole("link", { name: event.title }).click();
  await expect(page.getByText(/свободно: 1/)).toBeVisible();
  async function selectStudent(fullName: string) {
    await page.getByRole("combobox", { name: "Студент", exact: true }).click();
    await page.getByRole("option", { name: fullName }).click();
  }
  await page.getByLabel("Поиск студента").fill(one.full_name);
  await selectStudent(one.full_name);
  await page.getByRole("button", { name: "Зарегистрировать" }).click();
  await expect(page.getByText(/свободно: 0/)).toBeVisible();
  await page.getByRole("button", { name: "Зарегистрировать" }).click();
  await expect(page.locator("main").getByRole("alert")).toContainText(
    "DUPLICATE_REGISTRATION",
  );
  await page.getByLabel("Поиск студента").fill(two.full_name);
  await selectStudent(two.full_name);
  await page.getByRole("button", { name: "Зарегистрировать" }).click();
  await expect(page.locator("main").getByRole("alert")).toContainText(
    "EVENT_FULL",
  );
  await page.getByRole("button", { name: "Отменить регистрацию" }).click();
  await expect(page.getByText(/свободно: 1/)).toBeVisible();
  await page.getByLabel("Поиск студента").fill(one.full_name);
  await selectStudent(one.full_name);
  await page.getByRole("button", { name: "Зарегистрировать" }).click();
  await expect(page.getByText(/свободно: 0/)).toBeVisible();
  await page
    .getByRole("row")
    .filter({ hasText: "Зарегистрирован" })
    .getByRole("button", { name: "Отметить посещение" })
    .click();
  await expect(page.getByText("Посетил")).toBeVisible();
  await page.getByRole("link", { name: "Регистрации" }).click();
  const registrationRow = page
    .getByRole("row")
    .filter({ hasText: one.full_name })
    .filter({ hasText: event.title })
    .first();
  await expect(registrationRow).toContainText(one.external_id);
  await expect(registrationRow).toContainText(event.external_id);
  await expect(registrationRow).not.toContainText(one.id);
  await page.route("**/api/v1/registrations/*/history", (route) =>
    route.fulfill({ json: [] }),
  );
  const historyTrigger = registrationRow.getByRole("button", { name: "История" });
  const historyDialog = page.getByRole("dialog", { name: "История изменений" });
  await historyTrigger.click();
  await expect(historyDialog.getByText("История изменений отсутствует.")).toBeVisible();
  await expect(
    historyDialog.getByRole("heading", { name: "История изменений" }),
  ).toBeFocused();
  await historyDialog.getByRole("button", { name: "Закрыть" }).click();
  await expect(historyTrigger).toBeFocused();
  await page.unroute("**/api/v1/registrations/*/history");
  await page.reload();
  const attendedRegistration = page
    .getByRole("row")
    .filter({ hasText: one.full_name })
    .filter({ hasText: event.title })
    .filter({ hasText: "Посетил" });
  await attendedRegistration.getByRole("button", { name: "История" }).click();
  await expect(historyDialog.getByRole("row").filter({ hasText: "Посетил" })).toBeVisible();
  await page.keyboard.press("Escape");
  await expect(historyDialog).toBeHidden();
  await page.getByRole("link", { name: "Студенты" }).click();
  await page.getByLabel("Поиск", { exact: true }).fill(one.full_name);
  page.once("dialog", (dialog) => dialog.accept());
  await page
    .getByRole("row")
    .filter({ hasText: one.full_name })
    .getByRole("button", { name: "Удалить" })
    .click();
  await expect(
    page.getByRole("row").filter({ hasText: one.full_name }),
  ).toHaveCount(0);
  await page.getByRole("link", { name: "Регистрации" }).click();
  await expect(
    page.getByRole("row").filter({ hasText: one.full_name }).first(),
  ).toBeVisible();
  await page.getByRole("link", { name: "Аналитика" }).click();
  await expect(page.getByRole("heading", { name: "Аналитика" })).toBeVisible();
  await expect
    .poll(
      async () => {
        const r = await request.get("/api/v1/analytics/events", { headers });
        if (!r.ok()) return false;
        const ids = (await r.json()).items.map((item: { id: string }) => item.id);
        return ids.includes(event.id) && ids.includes(createdEvent.id);
      },
      { timeout: 60000 },
    )
    .toBeTruthy();
  await page.reload();
  const cardTitles = [
    "Всего мероприятий",
    "Всего мест",
    "Занято мест",
    "Посещения",
    "Заполненность и посещаемость",
    "Выберите мероприятие",
    "Мероприятия",
    "Посещаемость прошедших мероприятий",
  ];
  const card = (title: string) => page.getByRole("region", { name: title, exact: true });
  const removeName = (title: string) => `Убрать «${title}»`;
  const resizeName = (title: string) => `Изменить размер «${title}»`;
  const moveName = (title: string) => `Переместить «${title}»`;
  for (const title of cardTitles) {
    await expect(card(title)).toBeVisible();
    await expect(card(title).getByRole("button", { name: removeName(title), exact: true })).toBeVisible();
    await expect(card(title).getByRole("button", { name: resizeName(title), exact: true })).toBeVisible();
    await expect(card(title).getByRole("button", { name: moveName(title), exact: true })).toBeVisible();
  }
  await expect(page.getByRole("button", { name: "Назад", exact: true })).toHaveCount(0);
  await expect(page.getByRole("button", { name: "Далее", exact: true })).toHaveCount(0);
  for (const title of cardTitles) {
    const hasInnerVerticalScroll = await card(title).evaluate((root) =>
      [root, ...Array.from(root.querySelectorAll("*"))].some((element) => {
        const style = getComputedStyle(element);
        return (
          (style.overflowY === "auto" || style.overflowY === "scroll") &&
          element.scrollHeight > element.clientHeight + 1
        );
      }),
    );
    expect(hasInnerVerticalScroll, `${title} has an internally scrollable body`).toBe(false);
  }

  const chart = card("Заполненность и посещаемость");
  const picker = card("Выберите мероприятие");
  const pickerSearch = picker.getByRole("searchbox", { name: "Поиск мероприятия" });
  const chartChoice = picker.getByRole("button", {
    name: `Показать на графике: ${createdEvent.title}`,
    exact: true,
  });
  await pickerSearch.fill(createdEvent.title);
  await chartChoice.click();
  await expect(chartChoice).toHaveAttribute("aria-pressed", "true");
  await expect(chart.getByRole("link", { name: createdEvent.title, exact: true })).toBeVisible();
  await expect(page).toHaveURL(/\/analytics$/);
  await pickerSearch.fill(event.title);
  await picker.getByRole("link", { name: event.title, exact: true }).click();
  await expect(page).toHaveURL(new RegExp(`/events/${event.id}$`));
  await expect(page.getByRole("heading", { name: event.title, exact: true })).toBeVisible();
  await expect(page.getByText("01.01.2020, 15:00", { exact: false })).toBeVisible();
  await page.getByRole("link", { name: "Аналитика" }).click();

  const chartResize = chart.getByRole("button", { name: resizeName("Заполненность и посещаемость"), exact: true });
  await expect(chart.getByText("Заполненность", { exact: true })).toBeVisible();
  await expect(chart.getByText("Свободных мест", { exact: true })).toBeHidden();
  const chartBefore = (await chart.boundingBox())!;
  const chartGrip = (await chartResize.boundingBox())!;
  const mainBounds = (await page.getByRole("main").boundingBox())!;
  const contentWidth = await page.getByRole("main").evaluate((main) => {
    const style = getComputedStyle(main);
    return main.clientWidth - parseFloat(style.paddingLeft) - parseFloat(style.paddingRight);
  });
  expect(contentWidth).toBeGreaterThan(720);
  await page.mouse.move(chartGrip.x + chartGrip.width / 2, chartGrip.y + chartGrip.height / 2);
  await page.mouse.down();
  await page.mouse.move(mainBounds.x + mainBounds.width - 4, chartGrip.y + chartGrip.height / 2, { steps: 12 });
  await page.mouse.up();
  await expect.poll(async () => (await chart.boundingBox())!.width).toBeGreaterThan(chartBefore.width + 80);
  await expect(chart.getByText("Свободных мест", { exact: true })).toBeVisible();
  const chartWide = (await chart.boundingBox())!;
  expect(Math.abs(chartWide.width - contentWidth)).toBeLessThan(2);
  const shrinkGrip = (await chartResize.boundingBox())!;
  await page.mouse.move(shrinkGrip.x + shrinkGrip.width / 2, shrinkGrip.y + shrinkGrip.height / 2);
  await page.mouse.down();
  await page.mouse.move(mainBounds.x + mainBounds.width * 0.3, shrinkGrip.y + shrinkGrip.height / 2, { steps: 12 });
  await page.mouse.up();
  await expect.poll(async () => (await chart.boundingBox())!.width).toBeLessThan(chartWide.width - 80);
  await expect(chart.getByText("Свободных мест", { exact: true })).toBeHidden();

  await card("Всего мест").getByRole("button", { name: moveName("Всего мест"), exact: true })
    .press("ArrowLeft");
  await expect(page.locator("[data-dashboard-widget]").first()).toHaveAttribute("data-dashboard-widget", "capacity");

  // Opening a report adds the optional report card to the dashboard.
  await card("Мероприятия").getByRole("searchbox", { name: "Поиск мероприятия" }).fill(event.title);
  const reportRow = card("Мероприятия").getByRole("row").filter({ hasText: event.title });
  await expect(reportRow.getByText("01.01.2020, 15:00", { exact: true })).toBeVisible();
  await expect(reportRow.getByRole("link", { name: event.title, exact: true }))
    .toHaveAttribute("href", `/events/${event.id}`);
  await reportRow.getByRole("button", { name: "Отчёт" }).click();
  const reportTitle = "Отчёт о мероприятии";
  await expect(card(reportTitle)).toBeVisible();
  await expect(card(reportTitle).getByRole("button", { name: removeName(reportTitle), exact: true })).toBeVisible();
  await expect(card(reportTitle).getByRole("button", { name: resizeName(reportTitle), exact: true })).toBeVisible();
  await expect(card(reportTitle).getByRole("button", { name: moveName(reportTitle), exact: true })).toBeVisible();
  await expect(page.getByRole("heading", { name: `Отчёт: ${event.title}` })).toBeVisible();
  await expect(card(reportTitle).getByText("01.01.2020, 15:00", { exact: true })).toBeVisible();
  const dateFilter = page.getByRole("textbox", { name: "На дату", exact: true });
  const exportAll = page.getByRole("button", { name: "Экспорт Excel", exact: true });
  const exportOne = card(reportTitle).getByRole("button", { name: "Экспорт мероприятия Excel" });
  const cutoffRequests: string[] = [];
  page.on("request", (req) => {
    const url = new URL(req.url());
    const cutoff = url.searchParams.get("as_of");
    if (url.pathname.startsWith("/api/v1/analytics/") && cutoff) cutoffRequests.push(cutoff);
  });

  await dateFilter.fill("31.02.2024");
  await expect(dateFilter).toHaveAttribute("aria-invalid", "true");
  await expect(page.getByText("Введите существующую дату в формате ДД.ММ.ГГГГ.")).toBeVisible();
  await expect(exportAll).toBeDisabled();
  await expect(exportOne).toBeDisabled();
  await dateFilter.fill("2024-02-290");
  await expect(dateFilter).toHaveValue("2024-02-290");
  await expect(exportAll).toBeDisabled();
  expect(cutoffRequests).toEqual([]);

  const typedDate = page.waitForResponse((response) => {
    const url = new URL(response.url());
    return url.pathname.endsWith(`/analytics/events/${event.id}`) && url.searchParams.get("as_of") === "2024-02-29";
  });
  await dateFilter.clear();
  await dateFilter.pressSequentially("29022024");
  await expect(dateFilter).toHaveValue("29.02.2024");
  expect((await typedDate).ok()).toBeTruthy();
  await expect(card(reportTitle).getByRole("combobox", { name: "Мероприятие" })).toHaveValue(event.id);
  await expect(card(reportTitle).getByRole("heading", { name: `Отчёт: ${event.title}` })).toBeVisible();

  const pastedDate = page.waitForResponse((response) => {
    const url = new URL(response.url());
    return url.pathname.endsWith(`/analytics/events/${event.id}`) && url.searchParams.get("as_of") === "2024-03-01";
  });
  await dateFilter.fill("2024-03-01");
  await expect(dateFilter).toHaveValue("01.03.2024");
  expect((await pastedDate).ok()).toBeTruthy();
  const download = page.waitForEvent("download");
  await exportOne.click();
  expect((await download).suggestedFilename()).toMatch(/\.xlsx$/i);

  // Every current card, including the report card, can be removed.
  for (const title of [...cardTitles, reportTitle]) {
    const current = card(title);
    await current.getByRole("button", { name: removeName(title), exact: true }).click();
    await expect(current).toHaveCount(0);
  }
  await expect(page.getByRole("region")).toHaveCount(0);
  await page.getByRole("button", { name: "Добавить виджет", exact: true }).click();
  const addWidget = page.getByRole("dialog", { name: "Доступные виджеты" });
  await expect(addWidget).toBeVisible();
  for (const title of [...cardTitles, reportTitle]) {
    await expect(addWidget.getByRole("button", { name: title, exact: true })).toBeVisible();
  }
  await expect(addWidget.getByRole("button", { name: /Показать|Восстановить|Сбросить/ })).toHaveCount(0);
  await addWidget.getByRole("button", { name: "Заполненность и посещаемость", exact: true }).click();
  await expect(card("Заполненность и посещаемость")).toBeVisible();
  await expect(page.getByRole("button", { name: "Убрать «Заполненность и посещаемость»", exact: true })).toHaveCount(1);
  await page.reload();
  await expect(card("Заполненность и посещаемость")).toBeVisible();
  await expect(page.getByRole("button", { name: "Убрать «Заполненность и посещаемость»", exact: true })).toHaveCount(1);
  await expect(page.getByRole("button", { name: "Показать график", exact: true })).toHaveCount(0);
  await expect(page.getByRole("button", { name: "Показать выбор мероприятия", exact: true })).toHaveCount(0);
  await page.getByRole("link", { name: "Импорт" }).click();
  let importPosts = 0;
  page.on("request", (request) => {
    if (request.url().includes("/api/v1/import") && request.method() === "POST")
      importPosts++;
  });
  await page
    .getByRole("button", { name: "Импортировать", exact: true })
    .click();
  expect(importPosts).toBe(0);
  expect(
    await page
      .getByLabel("Файл Excel")
      .evaluate((input: HTMLInputElement) => input.validity.valueMissing),
  ).toBe(true);
  await page
    .getByLabel("Файл Excel")
    .setInputFiles(path.join(__dirname, "fixtures/students.xlsx"));
  await page.getByRole("button", { name: "Предварительный просмотр" }).click();
  await expect(
    page.getByRole("heading", { name: "Предварительный просмотр" }),
  ).toBeVisible();
  await page
    .getByRole("button", { name: "Импортировать", exact: true })
    .click();
  const resultDialog = page.getByRole("dialog", { name: "Результат импорта" });
  await expect(resultDialog).toContainText("Завершён", { timeout: 60000 });
  await resultDialog.getByRole("button", { name: "Закрыть" }).click();
  await page.getByRole("row").filter({ hasText: "students.xlsx" }).first()
    .getByRole("button", { name: "Результат", exact: true }).click();
  await expect(resultDialog).toContainText("Завершён");
  await page.keyboard.press("Escape");
  await expect(resultDialog).toBeHidden();
});
