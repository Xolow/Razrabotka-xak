import { randomUUID } from "node:crypto";
import { expect, test } from "@playwright/test";

const nav = (page, view) => page.locator(`.navigation [data-view="${view}"]`);
const uploadInput = (page, input) =>
  page.locator(`#upload-form input[name="${input}"]`);

function file(name, text) {
  return {
    name: `${name}.csv`,
    mimeType: "text/csv",
    buffer: Buffer.from(text),
  };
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
  await nav(page, "checks").click();
  await page.locator("#check-store").selectOption(store);
  await page.locator("#check-filters [name=product_id]").fill("P-42");
  await page.locator("#check-filters [name=current]").selectOption("true");
  await page.locator("#check-filters button[type=submit]").click();
  const row = page.locator("#check-rows tr").filter({ hasText: "P-42" });
  await expect(row).toHaveCount(1);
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
  await page.goto("/");
  await expect(
    page.getByRole("heading", { name: "Обзор расхождений" }),
  ).toBeVisible();
  await expect(page.locator("#demo-button")).toHaveCount(0);
  await nav(page, "imports").click();
  const store = `QA-${randomUUID().slice(0, 8)}`;
  await uploadInput(page, "labels").setInputFiles(
    file(
      "labels",
      "store_id,product_id,price_label,label_type,changed_at,printed_at,source\n" +
        `${store},P-42,99.99,regular,2026-04-01T06:00:00Z,2026-04-01T06:10:00Z,ценообразование\n`,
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
        `C-42,${store},P-42,2026-04-01T08:00:00Z,текст\n`,
    ),
  );
  const jobRequest = uploaded(page, "/api/v1/import-jobs");
  await page.locator("#upload-form button[type=submit]").click();
  const job = await (await jobRequest).json();
  await expect
    .poll(async () => {
      const state = await page.request.get(`/api/v1/import-jobs/${job.job_id}`);
      return (await state.json()).status;
    })
    .toBe("succeeded");
  await nav(page, "overview").click();
  const storeTrigger = page.locator("#store-rows .row-menu-trigger").first();
  await expect(storeTrigger).toBeVisible();
  expect(
    await storeTrigger.boundingBox().then((box) => box.x + box.width),
  ).toBeLessThanOrEqual(390);
  expect(
    await page.evaluate(() => document.documentElement.scrollWidth),
  ).toBeLessThanOrEqual(390);
  await storeTrigger.click();
  await page.getByRole("menuitem", { name: "Смотреть проверки" }).click();
  const checkTrigger = page.locator("#check-rows .row-menu-trigger").first();
  await expect(checkTrigger).toBeVisible();
  expect(
    await checkTrigger.boundingBox().then((box) => box.x + box.width),
  ).toBeLessThanOrEqual(390);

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
