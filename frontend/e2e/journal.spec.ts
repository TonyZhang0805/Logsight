import { expect, test } from "@playwright/test";

test("journal shell loads with recall entry", async ({ page }) => {
  await page.goto("/");
  await expect(page.getByText("Logsight").first()).toBeVisible();
  await expect(page.getByRole("heading", { name: "把这段时间写下来。" })).toBeVisible();
  await expect(page.getByRole("link", { name: "去回忆" })).toBeVisible();
  await expect(page.getByRole("button", { name: "开始回顾" })).toHaveCount(0);
});

test("journal paginates all entries and clamps long previews", async ({ page, request }) => {
  for (let index = 0; index < 25; index += 1) {
    const day = String(index + 1).padStart(2, "0");
    const response = await request.post("/api/entries", {
      data: {
        entry_date: `2026-02-${day}`,
        content: `分页测试第 ${index + 1} 篇。${"这是一段很长的正文，用来验证列表最多显示五行。".repeat(4)}`,
      },
    });
    expect(response.ok()).toBeTruthy();
  }

  await page.goto("/");
  await expect(page.getByText(/第 1 \/ 3 页 · 共 25 篇/)).toBeVisible();
  await expect(page.locator("article.entry")).toHaveCount(10);

  const clamp = await page
    .locator(".entry-preview")
    .first()
    .evaluate((element) => getComputedStyle(element).webkitLineClamp);
  expect(clamp).toBe("5");

  await page.getByRole("button", { name: "下一页" }).click();
  await expect(page.getByText(/第 2 \/ 3 页/)).toBeVisible();
  await expect(page.locator("article.entry")).toHaveCount(10);

  const jump = page.getByLabel("输入页码");
  await jump.fill("3");
  await page.getByRole("button", { name: "跳转" }).click();
  await expect(page.getByText(/第 3 \/ 3 页/)).toBeVisible();
  await expect(page.locator("article.entry")).toHaveCount(5);
  await expect(page.getByRole("button", { name: "末页" })).toBeDisabled();

  await page.getByRole("button", { name: "首页" }).click();
  await expect(page.getByText(/第 1 \/ 3 页/)).toBeVisible();
});

test("draft follows between list and focus page and survives reload", async ({ page }) => {
  await page.goto("/#/write");
  await expect(page.getByRole("heading", { name: "今天，慢慢写。" })).toBeVisible();

  const draftText = "草稿一致性测试：这一段还没有保存。";
  await page.getByLabel("日期").fill("2026-03-02");
  await page.getByLabel("日记正文").fill(draftText);

  await expect(page.getByText(/草稿已自动保存/)).toBeVisible();

  await page.getByRole("link", { name: "← 回到日记" }).click();
  await expect(page.getByLabel("日记正文")).toHaveValue(draftText);

  await page.getByRole("link", { name: "回忆", exact: true }).click();
  await page.getByRole("link", { name: "日记", exact: true }).click();
  await expect(page.getByLabel("日记正文")).toHaveValue(draftText);

  await page.reload();
  await expect(page.getByLabel("日记正文")).toHaveValue(draftText);

  await page.goto("/#/write");
  await expect(page.getByLabel("日记正文")).toHaveValue(draftText);
  await expect(page.getByLabel("日期")).toHaveValue("2026-03-02");

  await page.getByRole("button", { name: "保存日记" }).click();
  await expect(page.getByText(/已保存/)).toBeVisible();

  await page.reload();
  await expect(page.getByLabel("日记正文")).toHaveValue("");
});

test("editing an existing diary opens the focus page and keeps unsaved edits separate", async ({ page, request }) => {
  const createResponse = await request.post("/api/entries", {
    data: { entry_date: "2026-03-05", content: "这是原文，先不要改。" },
  });
  expect(createResponse.ok()).toBeTruthy();
  const created = (await createResponse.json()) as { id: string };

  await page.goto("/");
  const row = page.locator("article.entry", { hasText: "2026-03-05" });
  await row.getByRole("link", { name: "编辑" }).click();

  await expect(page).toHaveURL(new RegExp(`#/write/${created.id}$`));
  await expect(page.getByRole("heading", { name: "这一天，慢慢改。" })).toBeVisible();
  await expect(page.getByLabel("日记正文")).toHaveValue("这是原文，先不要改。");

  const edited = "改到一半，还没保存。";
  await page.getByLabel("日记正文").fill(edited);
  await expect(page.getByText(/未保存的修改已自动保留/)).toBeVisible();

  await page.getByRole("link", { name: "← 查看日记" }).click();
  await expect(page).toHaveURL(new RegExp(`#/entries/${created.id}$`));
  await expect(page.getByText("这是原文，先不要改。")).toBeVisible();
  await expect(page.getByText(edited)).toHaveCount(0);
  await expect(page.getByText(/还没保存的修改/)).toBeVisible();

  await page.getByRole("link", { name: /继续编辑/ }).click();
  await expect(page.getByLabel("日记正文")).toHaveValue(edited);

  await page.reload();
  await expect(page.getByLabel("日记正文")).toHaveValue(edited);

  await page.getByRole("button", { name: "保存修改" }).click();
  await expect(page.getByText("已经保存修改。")).toBeVisible();
  await expect(page.getByText(edited)).toBeVisible();

  await page.reload();
  await expect(page.getByText(edited)).toBeVisible();
  await expect(page.getByText("这是原文，先不要改。")).toHaveCount(0);
});

test("new diary refuses a date that already has a diary and can enter its edit", async ({ page, request }) => {
  const createResponse = await request.post("/api/entries", {
    data: { entry_date: "2026-03-06", content: "2026-03-06 的日记。" },
  });
  expect(createResponse.ok()).toBeTruthy();

  await page.goto("/#/write");
  const date = page.getByLabel("日期");
  const before = await date.inputValue();

  await date.fill("2026-03-06");
  const dialog = page.getByRole("dialog");
  await expect(dialog).toBeVisible();
  await expect(dialog.getByText("2026-03-06 已有日记")).toBeVisible();

  await dialog.getByRole("button", { name: "退出" }).click();
  await expect(dialog).toHaveCount(0);
  await expect(date).toHaveValue(before);

  await date.fill("2026-03-07");
  await expect(date).toHaveValue("2026-03-07");
  await expect(page.getByRole("dialog")).toHaveCount(0);

  await date.fill("2026-03-06");
  const secondDialog = page.getByRole("dialog");
  await expect(secondDialog).toBeVisible();
  await expect(secondDialog.getByRole("link", { name: "编辑当天日记" })).toHaveAttribute(
    "href",
    new RegExp(`#/write/`),
  );
  await secondDialog.getByRole("link", { name: "编辑当天日记" }).click();

  await expect(page.getByRole("heading", { name: "这一天，慢慢改。" })).toBeVisible();
  await expect(page.getByLabel("日记正文")).toHaveValue("2026-03-06 的日记。");
});
