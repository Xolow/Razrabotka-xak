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
  await page.getByLabel("Логин", { exact: true }).fill(username);
  await page.getByLabel("Пароль").fill(password);
  await page.getByRole("button", { name: "Войти", exact: true }).click();
  await expect(page).toHaveURL(/dashboard/);
  await page.getByRole("link", { name: "Мероприятия" }).click();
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
    .getByRole("table").first()
    .getByRole("row")
    .filter({ hasText: event.title })
    .getByRole("button", { name: "Отчёт" })
    .click();
  await expect(
    page.getByRole("heading", { name: `Отчёт: ${event.title}` }),
  ).toBeVisible();
  await page.getByRole("link", { name: "Импорт" }).click();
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
