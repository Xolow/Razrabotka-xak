import { randomUUID } from "node:crypto";
import { existsSync } from "node:fs";
import { join } from "node:path";
import { fileURLToPath } from "node:url";
import { expect, test } from "@playwright/test";

const nav = (page, view) => page.locator(`.navigation [data-view="${view}"]`);
const uploadInput = (page, input) =>
  page.locator(`#upload-form input[name="${input}"]`);
const participantDir = process.env.PRICING_PARTICIPANT_DATA_DIR ||
  fileURLToPath(new URL("../../data/participants/", import.meta.url));
const participantFiles = {
  labels: join(participantDir, "price_labels.csv"),
  cash_prices: join(participantDir, "cash_prices.csv"),
  complaints: join(participantDir, "complaints.csv"),
};

function file(name, text) {
  return {
    name: `${name}.csv`,
    mimeType: "text/csv",
    buffer: Buffer.from(text),
  };
}

async function setControlValue(locator, value) {
  await locator.evaluate((element, next) => { element.value = next; }, value);
}

function uploaded(page, path) {
  return page.waitForResponse(
    (response) =>
      new URL(response.url()).pathname === path &&
      response.request().method() === "POST",
  );
}

function statusUpdate(page) {
  return page.waitForResponse(
    (response) =>
      /^\/api\/v1\/checks\/[^/]+\/status$/.test(
        new URL(response.url()).pathname,
      ) && response.request().method() === "PATCH",
  );
}

test("загрузка, карточка проверки, история и выгрузка Excel", async ({
  page,
}) => {
  test.setTimeout(120_000);
  const browserErrors = [];
  page.on("pageerror", (error) => browserErrors.push(error.message));

  await page.goto("/");
  await expect(
    page.getByRole("heading", { name: "Обзор расхождений" }),
  ).toBeVisible();

  await expect(page.getByRole("button", { name: "Демо-данные" })).toHaveCount(0);
  await nav(page, "imports").click();
  await expect(
    page.getByRole("heading", { name: "Загрузки", exact: true }),
  ).toBeVisible();
  const store = `QA-${randomUUID().slice(0, 8)}`;
  await uploadInput(page, "labels").setInputFiles(
    file(
      "labels",
      "store_id,product_id,price_label,label_type,changed_at,printed_at,source\n" +
        `${store},P-42,99.99,promo,2026-04-01T06:00:00Z,2026-04-01T06:10:00Z,ценообразование\n` +
        `${store},P-43,bad,regular,2026-04-01T06:00:00Z,,ценообразование\n`,
    ),
  );
  await uploadInput(page, "cash_prices").setInputFiles(
    file(
      "cash_prices",
      "store_id,product_id,cash_price,active_from,source_price_list\n" +
        `${store},P-42,109.99,2026-04-01T06:00:00Z,PL-01\n`,
    ),
  );
  await uploadInput(page, "complaints").setInputFiles(
    file(
      "complaints",
      "case_id,store_id,product_id,complaint_time,text\n" +
        `C-42,${store},P-42,2026-04-01T08:00:00Z,<em>Скидка отсутствует</em>\n`,
    ),
  );
  const jobRequest = uploaded(page, "/api/v1/import-jobs");
  await page.locator("#upload-form button[type=submit]").click();
  const jobResponse = await jobRequest;
  expect([200, 202]).toContain(jobResponse.status());
  const job = await jobResponse.json();
  await expect
    .poll(async () => {
      const state = await page.request.get(`/api/v1/import-jobs/${job.job_id}`);
      return (await state.json()).status;
    })
    .toBe("succeeded");
  const finished = await (
    await page.request.get(`/api/v1/import-jobs/${job.job_id}`)
  ).json();
  const batch = await (
    await page.request.get(`/api/v1/batches/${finished.batch_id}`)
  ).json();
  await expect(page.locator("#batch-select")).toHaveValue(batch.id);

  await nav(page, "imports").click();
  expect(batch.counts.import_issues).toBe(1);
  await expect(page.locator("#issue-rows tr")).toHaveCount(1);
  await expect(page.locator("#issue-rows tr")).toContainText(
    "Укажите неотрицательную цену",
  );
  await expect(
    page.locator(`#import-batches [data-batch-id="${batch.id}"]`),
  ).toContainText("Выбрана");
  await expect(page.locator("#import-batches .batch-number").first()).toHaveText("№ 1");
  await nav(page, "overview").click();
  await expect(page.locator("#overview-metrics")).toContainText(/расхождени/i);
  await page.locator(`#store-rows .row-menu-trigger[data-store-id="${store}"]`).click();
  await page.getByRole("menuitem", { name: "Смотреть проверки" }).click();
  await expect(page.locator("#check-store")).toHaveValue(store);
  await page.locator("#check-filters [name=product_id]").fill("P-42");
  await page.locator("#check-filters [name=current] + .custom-select .custom-select-trigger").click();
  await page.getByRole("option", { name: "Актуальные", exact: true }).click();
  await page.locator("#check-filters button[type=submit]").click();
  const row = page.locator("#check-rows tr").filter({ hasText: "P-42" });
  await expect(row).toHaveCount(1);
  await expect(row.locator("td").first()).toHaveText(/№\s*1$/);
  await row.locator(".row-menu-trigger").click();
  await page.getByRole("menuitem", { name: "Открыть" }).click();

  const details = page.locator("#detail-dialog");
  await expect(details).toBeVisible();
  await expect(details).toContainText("<em>Скидка отсутствует</em>");
  await expect(details).toContainText("PL-01");
  await details.locator("textarea").fill("Проверено по ценнику и кассе");
  const confirming = statusUpdate(page);
  await details.getByRole("button", { name: /Подтверд/ }).click();
  const confirmed = await confirming;
  expect(confirmed.ok()).toBe(true);
  expect((await confirmed.json()).status).toBe("confirmed");
  await expect(details).toContainText("Проверено по ценнику и кассе");

  const resolving = statusUpdate(page);
  await details.locator('[data-status="resolved"]').click();
  const resolved = await resolving;
  expect(resolved.ok()).toBe(true);
  expect((await resolved.json()).status).toBe("resolved");
  await page.keyboard.press("Escape");
  await expect(details).toBeHidden();
  await nav(page, "overview").click();

  await page.getByRole("button", { name: "Качество данных", exact: true }).click();
  await page.getByRole("button", { name: new RegExp(`Магазин ${store}.*покрытие 1 из 2`) }).click();
  const quality = page.locator("#quality-detail");
  await quality.getByRole("button", { name: "Некорректные данные: 1" }).click();
  await expect(quality.getByText("P-43", { exact: true })).toBeVisible();
  await expect(quality).toContainText("Ценники, строка 3");

  const download = page.waitForEvent("download");
  await page.locator("#export-link").click();
  expect((await download).suggestedFilename()).toMatch(/\.xlsx$/i);
  expect(browserErrors).toEqual([]);
});

test("интерфейс открывается на узком экране без горизонтальной прокрутки страницы", async ({
  page,
}) => {
  await page.setViewportSize({ width: 390, height: 844 });
  const store = `mobile-${randomUUID().slice(0, 8)}`;
  const sources = {
    labels: file("labels",
      `store_id,product_id,price_label,label_type,changed_at,printed_at,source\n${store},P1,99.99,promo,2026-04-01T06:00:00Z,2026-04-01T06:10:00Z,prices\n`),
    cash_prices: file("cash_prices",
      `store_id,product_id,cash_price,active_from,source_price_list\n${store},P1,109.99,2026-04-01T06:00:00Z,PL-01\n`),
    complaints: file("complaints", "case_id,store_id,product_id,complaint_time,text\n"),
  };
  const response = await page.request.post("/api/v1/batches", { multipart: sources });
  expect(response.ok()).toBe(true);
  const batch = await response.json();
  await page.goto("/");
  await expect(
    page.getByRole("heading", { name: "Обзор расхождений" }),
  ).toBeVisible();
  await page.locator("#batch-select + .custom-select .custom-select-trigger").click();
  await page.getByRole("option", { name: new RegExp(batch.id.slice(0, 6)) }).click();
  const storeTrigger = page.locator(`#store-rows .row-menu-trigger[data-store-id="${store}"]`);
  await expect.poll(async () => {
    const box = await storeTrigger.boundingBox();
    return box ? box.x + box.width : Infinity;
  }).toBeLessThanOrEqual(390);
  expect(
    await page.evaluate(() => document.documentElement.scrollWidth),
  ).toBeLessThanOrEqual(390);
  await storeTrigger.click();
  await page.getByRole("menuitem", { name: "Смотреть проверки" }).click();
  const checkTrigger = page.locator("#check-rows .row-menu-trigger").first();
  await expect.poll(async () => {
    const box = await checkTrigger.boundingBox();
    return box ? box.x + box.width : Infinity;
  }).toBeLessThanOrEqual(390);

  await nav(page, "imports").click();
  await expect(
    page.getByRole("heading", { name: "Загрузки", exact: true }),
  ).toBeVisible();
  for (const source of ["labels", "cash_prices", "complaints"]) {
    await expect(uploadInput(page, source)).toBeVisible();
    await expect(uploadInput(page, source)).toHaveAttribute("required", "");
  }
  expect(
    await page.evaluate(() => document.documentElement.scrollWidth),
  ).toBeLessThanOrEqual(390);
});

test("исходные CSV участников загружаются и открываются в аналитике", async ({ page }) => {
  test.skip(!Object.values(participantFiles).every(existsSync), "Нужны исходные CSV участников");
  test.setTimeout(180_000);
  await page.goto("/");
  await nav(page, "imports").click();
  for (const [input, path] of Object.entries(participantFiles)) {
    await uploadInput(page, input).setInputFiles(path);
  }
  const submitted = uploaded(page, "/api/v1/import-jobs");
  await page.locator("#upload-form button[type=submit]").click();
  const response = await submitted;
  expect([200, 202]).toContain(response.status());
  const job = await response.json();
  await expect.poll(async () => {
    const result = await page.request.get(`/api/v1/import-jobs/${job.job_id}`);
    return (await result.json()).status;
  }, { timeout: 140_000 }).toBe("succeeded");
  const result = await (await page.request.get(`/api/v1/import-jobs/${job.job_id}`)).json();
  const stats = `/api/v1/batches/${result.batch_id}`;
  const batch = await (await page.request.get(stats)).json();
  expect(batch.counts.labels).toBe(47651);
  expect(batch.counts.cash_prices).toBe(48868);
  expect(batch.counts.complaints).toBe(11729);
  expect(batch.counts.import_issues).toBe(155150);
  expect(new Date(batch.as_of).toISOString()).toBe("2026-04-21T20:59:59.999Z");
  for (const endpoint of ["heatmap", "quality"]) {
    const response = await page.request.get(`${stats}/${endpoint}`);
    expect(response.ok()).toBe(true);
    const result = await response.json();
    expect(result.days).toHaveLength(21);
    expect(result.days[0]).toBe("2026-04-01");
    expect(result.days[20]).toBe("2026-04-21");
    expect(result.rows.map((row) => row.store_id).sort()).toEqual(
      Array.from({ length: 15 }, (_, index) => String(101 + index)),
    );
  }
  await expect(page.locator("#batch-select")).toHaveValue(batch.id);
  await nav(page, "overview").click();
  const heatmap = page.getByRole("region", { name: "Карта рисков по магазинам и дням" });
  await expect(heatmap.getByRole("table")).toBeVisible();
  await page.getByRole("button", { name: "Качество данных", exact: true }).click();
  await expect(heatmap.getByRole("button", { name: /покрытие/i }).first()).toBeVisible();
  await expect(page.getByRole("button", { name: "Демо-данные" })).toHaveCount(0);
  await nav(page, "checks").click();
  const firstCheck = page.locator("#check-rows tr").first().locator("td").first();
  await expect(firstCheck).toHaveText(/№\s*1$/);
  await page.locator("#check-next").click();
  await expect(firstCheck).toHaveText(/№\s*26$/);
});

test("границы периода задаются вместе и передаются включительно", async ({ page }) => {
  await page.goto("/");
  await nav(page, "imports").click();
  for (const kind of ["labels", "cash_prices", "complaints"]) {
    await uploadInput(page, kind).setInputFiles(file(kind, "header\n"));
  }
  const from = uploadInput(page, "observation_from");
  const to = uploadInput(page, "observation_to");
  await setControlValue(from, "2026-04-21");
  await page.locator("#upload-form button[type=submit]").click();
  await expect(page.locator("#upload-error")).toContainText("Укажите обе даты");
  await setControlValue(to, "2026-04-01");
  await page.locator("#upload-form button[type=submit]").click();
  await expect(page.locator("#upload-error")).toContainText("Начало периода");
  await setControlValue(from, "2026-04-01");
  await setControlValue(to, "2026-04-21");
  await setControlValue(uploadInput(page, "as_of"), "2026-04-21T09:00");
  let requestBody;
  await page.route("**/api/v1/import-jobs", async (route) => {
    requestBody = route.request().postData();
    await route.fulfill({ status: 400, contentType: "application/json", body: '{"detail":"test"}' });
  });
  await page.locator("#upload-form button[type=submit]").click();
  await expect.poll(() => requestBody).toContain('name="observation_from"');
  expect(requestBody).toContain("2026-04-01");
  expect(requestBody).toContain('name="observation_to"');
  expect(requestBody).toContain("2026-04-21");
  expect(requestBody).toContain('name="as_of"');
  expect(requestBody).toContain("2026-04-21T06:00:00.000Z");
});
