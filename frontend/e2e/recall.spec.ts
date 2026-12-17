import { expect, test } from "@playwright/test";

test("recall card, chat answer, and evidence drawer", async ({ page, request }) => {
  const created = await request.post("/api/entries", {
    data: {
      entry_date: "2026-12-04",
      content: "今天把项目往前推了一点，但心里还是紧。晚上出门走了很久。",
    },
  });
  expect(created.ok()).toBeTruthy();

  await expect
    .poll(async () => {
      const response = await request.get("/api/recent-card");
      const data = await response.json();
      return data.card?.id ?? null;
    })
    .not.toBeNull();
  const cardResponse = await request.get("/api/recent-card");
  const cardId = (await cardResponse.json()).card.id as string;

  await page.goto("/#/recall");
  await expect(page.getByRole("button", { name: "开始聊" })).toBeVisible();
  await page.getByRole("button", { name: "开始聊" }).click();
  await expect(page).toHaveURL(/#\/recall\/.+/);

  const suggestion = page.getByRole("button", {
    name: "这篇里，你最想多说的部分是什么？",
  });
  await expect(suggestion).toBeVisible();
  const messageRequest = page.waitForRequest(
    (req) => req.method() === "POST" && req.url().endsWith("/messages"),
  );
  await suggestion.click();
  const posted = (await messageRequest).postDataJSON();
  expect(posted.content).toBe("这篇里，你最想多说的部分是什么？");
  expect(posted.source_card_id).toBe(cardId);

  await expect(page.getByText("相关日记")).toBeVisible({ timeout: 20_000 });
  await expect(page.getByText("本次未联网")).toBeVisible();
  await expect(page.locator(".message-streaming")).toHaveCount(0);
  await expect
    .poll(async () =>
      page.evaluate(() => {
        const messages = [...document.querySelectorAll(".message-list .message")];
        const last = messages[messages.length - 1]?.getBoundingClientRect();
        const composer = document.querySelector(".composer")?.getBoundingClientRect();
        const root = document.documentElement;
        const viewportBottom = window.scrollY + window.innerHeight;
        return Boolean(
          last &&
            composer &&
            root.scrollHeight > window.innerHeight + 120 &&
            viewportBottom >= root.scrollHeight - 120 &&
            last.bottom <= composer.top + 1 &&
            composer.top < window.innerHeight,
        );
      }),
    )
    .toBe(true);
  const quote = page.locator(".evidence-chip .evidence-quote").first();
  await expect(quote).toBeVisible();
  const quoteStyle = await quote.evaluate((element) => {
    const style = getComputedStyle(element);
    const chip = element.closest(".evidence-chip") as HTMLElement;
    return {
      lineClamp: style.getPropertyValue("-webkit-line-clamp"),
      overflow: style.overflow,
      whiteSpace: style.whiteSpace,
      chipOverflow: chip.scrollWidth - chip.clientWidth,
    };
  });
  expect(quoteStyle.lineClamp).toBe("2");
  expect(quoteStyle.overflow).toBe("hidden");
  expect(quoteStyle.whiteSpace).toBe("normal");
  expect(quoteStyle.chipOverflow).toBeLessThanOrEqual(1);
  await page.locator(".evidence-chip").first().click();
  await expect(page.getByText("日记原文")).toBeVisible();
  await page.getByRole("button", { name: "关闭" }).click();
  await expect(page.getByText("相关日记")).toBeVisible();
});
