import { test, expect } from "@playwright/test";
import path from "node:path";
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
  await expect(
    page.getByRole("row").filter({ hasText: newName }),
  ).toContainText(createdStudent.external_id);
  await page.getByRole("link", { name: "Мероприятия" }).click();
  await expect(page.getByLabel("Идентификатор", { exact: true })).toHaveCount(
    0,
  );
  let eventPosts = 0;
  page.on("request", (request) => {
    if (request.url().endsWith("/api/v1/events") && request.method() === "POST")
      eventPosts++;
  });
  await page.getByLabel("Название", { exact: true }).fill("   ");
  await page.getByLabel("Дата", { exact: true }).fill("01012030");
  await page.getByLabel("Время", { exact: true }).fill("1200");
  await page.getByLabel("Место", { exact: true }).fill("Тест");
  await page.getByLabel("Организатор", { exact: true }).fill("Тест");
  await page.getByRole("button", { name: "Сохранить" }).click();
  await expect(
    page.getByRole("alert").filter({ hasText: "Заполните обязательные поля" }),
  ).toBeVisible();
  expect(eventPosts).toBe(0);
  await page
    .getByLabel("Название", { exact: true })
    .fill(`Через форму ${suffix}`);
  await page.getByLabel("Вместимость", { exact: true }).fill("0");
  await page.getByRole("button", { name: "Сохранить" }).click();
  expect(eventPosts).toBe(0);
  await page.getByLabel("Вместимость", { exact: true }).fill("2");
  const createdEventResponse = page.waitForResponse(
    (response) =>
      response.url().endsWith("/api/v1/events") &&
      response.request().method() === "POST",
  );
  await page.getByRole("button", { name: "Сохранить" }).click();
  const createdEvent = await (await createdEventResponse).json();
  expect(createdEvent.external_id).toBeTruthy();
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
  await registrationRow.getByRole("button", { name: "История" }).click();
  await expect(page.getByText("История изменений отсутствует.")).toBeVisible();
  await expect(
    page.getByRole("heading", { name: "История изменений" }),
  ).toBeFocused();
  await page.unroute("**/api/v1/registrations/*/history");
  await registrationRow.getByRole("button", { name: "История" }).click();
  await expect(
    page.getByRole("heading", { name: "История изменений" }),
  ).toBeVisible();
  await expect(page.getByText("История изменений отсутствует.")).toHaveCount(0);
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
  await expect(
    page.getByRole("heading", { name: "Мероприятия", exact: true }),
  ).toBeVisible();
  await expect
    .poll(
      async () => {
        const r = await request.get("/api/v1/analytics/events", { headers });
        if (!r.ok()) return false;
        return (await r.json()).items.some(
          (item: { id: string }) => item.id === event.id,
        );
      },
      { timeout: 60000 },
    )
    .toBeTruthy();
  await page.reload();
  await page
    .getByRole("table")
    .first()
    .getByRole("row")
    .filter({ hasText: event.title })
    .getByRole("button", { name: "Отчёт" })
    .click();
  await expect(
    page.getByRole("heading", { name: `Отчёт: ${event.title}` }),
  ).toBeVisible();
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
  await expect(
    page.getByRole("heading", { name: "Результат импорта" }),
  ).toBeVisible();
  await expect(
    page.locator("section").filter({
      has: page.getByRole("heading", { name: "Результат импорта" }),
    }),
  ).toContainText("Завершён", { timeout: 60000 });
});
