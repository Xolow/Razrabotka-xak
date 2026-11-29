import { execFileSync } from "node:child_process";
import { mkdtempSync } from "node:fs";
import { tmpdir } from "node:os";
import path from "node:path";
import { fileURLToPath } from "node:url";
import { expect, test } from "@playwright/test";

const root = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "../..");

const nav = (page, view) => page.locator(`.navigation [data-view="${view}"]`);

function file(name, text) {
  return {
    name: `${name}.csv`,
    mimeType: "text/csv",
    buffer: Buffer.from(text),
  };
}

async function setControlValue(locator, value) {
  await locator.evaluate((element, next) => {
    element.value = next;
  }, value);
}

async function selectStore(page, store) {
  await page.locator("#check-store + .custom-select .custom-select-trigger").click();
  await page.getByRole("option", { name: store, exact: true }).click();
}

test("перемотка одной загрузки и карта инцидента", async ({ page }) => {
  test.setTimeout(180_000);
  const browserErrors = [];
  page.on("pageerror", (error) => browserErrors.push(error.message));

  await page.goto("/");
  await nav(page, "imports").click();
  await page.locator("#upload-form input[name=labels]").setInputFiles(
    file(
      "labels",
      "store_id,product_id,price_label,label_type,changed_at,printed_at,source\n" +
        "103,45002,119.99,promo,2026-04-01 07:35,2026-04-02 10:00,promo\n" +
        "101,45002,129.99,promo,2026-04-01 07:35,,promo\n",
    ),
  );
  await page.locator("#upload-form input[name=cash_prices]").setInputFiles(
    file(
      "cash_prices",
      "store_id,product_id,cash_price,active_from,source_price_list\n" +
        "103,45002,139.99,2026-04-01 07:00,PL-1003\n" +
        "101,45002,139.99,2026-04-01 07:00,PL-1001\n",
    ),
  );
  await page.locator("#upload-form input[name=complaints]").setInputFiles(
    file(
      "complaints",
      "case_id,store_id,product_id,complaint_time,text\n" +
        'C-003,103,45002,2026-04-01 19:20,"Цена на ценнике ниже"\n',
    ),
  );
  await setControlValue(page.locator("#upload-form input[name=as_of]"), "2026-04-02T07:00:00.000Z");
  const uploaded = page.waitForResponse(
    (response) =>
      new URL(response.url()).pathname === "/api/v1/import-jobs" &&
      response.request().method() === "POST",
  );
  await page.locator("#upload-form button[type=submit]").click();
  const job = await (await uploaded).json();
  expect(job.job_id).toBeTruthy();
  await expect(page.locator("#upload-status")).toContainText(/Загрузка завершена|уже есть/, {
    timeout: 60_000,
  });
  const aprilBatch = await page.locator("#batch-select").inputValue();

  await nav(page, "checks").click();
  await selectStore(page, "103");
  await page.locator('#check-filters [name="product_id"]').fill("45002");
  const open = page.locator("#check-rows [data-check-id]").first();
  await expect(open).toBeVisible();
  await open.click();
  await page.getByRole("menuitem", { name: "Открыть" }).click();
  const dialog = page.locator("#detail-dialog");
  await expect(dialog).toBeVisible();
  await dialog.getByRole("button", { name: "Смотреть историю" }).click();
  const slice = dialog.locator("#replay-slice");
  await expect(slice).toHaveAttribute("data-print", /.+/);
  await setControlValue(dialog.locator("#replay-exact"), "2026-04-01T21:00");
  await dialog.getByRole("button", { name: "Показать момент" }).click();
  await expect(slice).toHaveAttribute("data-state", "mismatch");
  await expect(slice).toHaveAttribute("data-print", "overdue");
  await expect(slice).toContainText("119,99");
  await expect(slice).toContainText("139,99");
  await expect(slice).toContainText("+20,00");
  await expect(slice).toContainText("19:20");
  await expect(slice).toContainText("Срок печати истёк");

  const slider = dialog.locator("#replay-slider");
  await slider.focus();
  await page.keyboard.press("End");
  await expect(slice).toHaveAttribute("data-print", "printed_late");
  await page.keyboard.press("Home");
  await expect(slice).not.toHaveAttribute("data-print", "printed_late");
  await page.keyboard.press("End");
  await expect(slice).toHaveAttribute("data-print", "printed_late");

  await dialog.getByRole("button", { name: "К текущей карточке" }).click();
  await expect(dialog.getByRole("button", { name: "Подтвердить" })).toBeVisible();
  await page.locator("#detail-close").click();
  await expect(dialog).toBeHidden();

  await selectStore(page, "101");
  await page.locator("#check-rows [data-check-id]").first().click();
  await page.getByRole("menuitem", { name: "Открыть" }).click();
  await expect(dialog.locator("#detail-title")).toContainText("101");
  await page.locator("#detail-close").click();

  await page.setViewportSize({ width: 390, height: 844 });
  await selectStore(page, "103");
  await page.locator("#check-rows [data-check-id]").first().click();
  await page.getByRole("menuitem", { name: "Открыть" }).click();
  await dialog.getByRole("button", { name: "Смотреть историю" }).click();
  await expect(slice).toBeVisible();
  const overflow = await page.evaluate(
    () => document.documentElement.scrollWidth <= document.documentElement.clientWidth + 1,
  );
  expect(overflow).toBe(true);
  await page.locator("#detail-close").click();

  await page.setViewportSize({ width: 1440, height: 900 });
  const demoDir = mkdtempSync(path.join(tmpdir(), "price-demo-"));
  execFileSync(
    "python",
    ["scripts/generate_data.py", "--profile", "demo", "--output", demoDir, "--seed", "42"],
    { cwd: root, stdio: "ignore" },
  );
  await nav(page, "imports").click();
  await page.locator("#upload-form input[name=labels]").setInputFiles(path.join(demoDir, "labels.csv"));
  await page.locator("#upload-form input[name=cash_prices]").setInputFiles(path.join(demoDir, "cash_prices.csv"));
  await page.locator("#upload-form input[name=complaints]").setInputFiles(path.join(demoDir, "complaints.csv"));
  await page.locator("#upload-form input[name=as_of]").evaluate((element) => {
    element.value = "2026-01-12T00:00";
  });
  const demoJob = page.waitForResponse(
    (response) =>
      new URL(response.url()).pathname === "/api/v1/import-jobs" &&
      response.request().method() === "POST",
  );
  await page.locator("#upload-form button[type=submit]").click();
  const started = await (await demoJob).json();
  await expect
    .poll(async () => {
      const state = await page.request.get(`/api/v1/import-jobs/${started.job_id}`);
      return (await state.json()).status;
    })
    .toBe("succeeded");
  const finished = await (
    await page.request.get(`/api/v1/import-jobs/${started.job_id}`)
  ).json();
  await expect(page.locator("#batch-select")).toHaveValue(finished.batch_id);
  const cutsInOrder = (values) =>
    values.indexOf(aprilBatch) >= 0 && values.indexOf(aprilBatch) < values.indexOf(finished.batch_id);
  const options = await page.locator("#batch-select option").evaluateAll((nodes) => nodes.map((node) => node.value));
  expect(cutsInOrder(options)).toBe(true);
  await expect.poll(async () => {
    const rows = await page.locator("#import-batches .batch-item").evaluateAll(
      (nodes) => nodes.map((node) => node.dataset.batchId),
    );
    return cutsInOrder(rows);
  }).toBe(true);
  await page.goto(`/?view=overview&batch=${finished.batch_id}`);
  await setControlValue(page.locator("#incident-from"), "2026-01-11");
  await setControlValue(page.locator("#incident-to"), "2026-01-11");
  await page.locator("#incident-form button[type=submit]").click();
  const wave = page.locator(".incident-card", { hasText: "PL-WAVE" });
  await expect(wave).toBeVisible();
  await wave.getByRole("button", { name: "Открыть группу" }).click();
  const map = page.locator(".incident-map");
  await expect(map).toContainText("Возможный массовый инцидент");
  await expect(map).toHaveAttribute("data-total", "5");
  for (const store of ["S001", "S002", "S003", "S004", "S005"]) {
    await expect(map.locator(`[data-store="${store}"]`)).toBeVisible();
  }
  await map.getByRole("button", { name: "Открыть проверку магазина S001" }).click();
  await expect(dialog.locator("#detail-title")).toContainText("S001");
  await page.locator("#detail-close").click();
  await map.getByRole("button", { name: "Открыть проверку магазина S005" }).click();
  await expect(dialog.locator("#detail-title")).toContainText("S005");
  const confirm = dialog.getByRole("button", { name: "Подтвердить" });
  if (await confirm.isVisible()) {
    await confirm.click();
    await expect(map.locator('[data-store="S005"]')).toContainText(/подтверждена [1-9]/);
  }
  await page.locator("#detail-close").click();
  const from = page.locator("#incident-from");
  await expect(from).toHaveAttribute("max", "2026-01-12");
  await from.locator("..").locator(".date-field-trigger").click();
  const picker = page.getByRole("dialog", { name: "Выбор даты", exact: true });
  await expect(picker.getByRole("button", { name: /^13 января 2026/ })).toBeDisabled();
  await picker.getByRole("button", { name: /^5 января 2026/ }).click();
  await setControlValue(page.locator("#incident-to"), "2026-01-05");
  await page.locator("#incident-form button[type=submit]").click();
  await expect(page.locator("#incident-result")).toContainText(/не найден/i);
  await page.getByRole("button", { name: "К списку групп" }).click();
  await expect(page.locator(".incident-map")).toHaveCount(0);

  expect(browserErrors).toEqual([]);
});
