import { expect, test, type Page } from "@playwright/test";

const systemStatus = {
  environment: "test",
  database: "sqlite",
  gpuDevice: "CPU",
  maxUploadMb: 100,
  activeEngine: "preview",
  engines: [
    { id: "preview", version: "preview-v3", label: "Preview", available: true, reason: null },
    { id: "landmark_preview", version: "landmark-preview-v1", label: "Landmark", available: true, reason: null },
    { id: "high_quality", version: "high-quality-v1", label: "High Quality", available: false, reason: "等待已授权模型" },
  ],
  storage: {
    root: "/tmp/face-studio",
    totalBytes: 1_000_000_000,
    usedBytes: 100_000_000,
    freeBytes: 900_000_000,
    directories: [],
  },
};

function envelope(data: unknown, meta: Record<string, unknown> = {}) {
  return { ok: true, data, error: null, meta };
}

async function mockApi(page: Page) {
  await page.route("**/api/v1/**", async (route) => {
    const path = new URL(route.request().url()).pathname.replace("/api/v1", "");
    let response = envelope({});

    if (path === "/system/status") response = envelope(systemStatus);
    else if (path === "/dashboard") response = envelope({ faces: 0, uploads: 0, creations: 0, activeTasks: 0 });
    else if (path === "/faces") response = envelope({ items: [], total: 0 });
    else if (path === "/assets") response = envelope({ items: [], total: 0, counts: { all: 0, image: 0, video: 0, gif: 0, trash: 0 } }, { nextCursor: null });
    else if (path === "/creations") response = envelope({ items: [], total: 0, counts: { all: 0, image: 0, video: 0, gif: 0, favorites: 0 } }, { nextCursor: null });
    else if (path === "/resources") response = envelope({ cpuPercent: 8, memoryPercent: 22, diskPercent: 31, queueDepth: 0, processing: 0, concurrencyLimit: 1, gpu: { available: false, device: "CPU", message: "CPU mode" } });
    else if (path === "/benchmarks") response = envelope({ items: [] });
    else if (path === "/preferences") response = envelope({ theme: "system", language: "zh-CN", watermarkEnabled: false });

    await route.fulfill({ json: response });
  });
}

const pages = [
  ["/dashboard", "AI Face Swap Studio"],
  ["/face-swap", "选择换脸工作流"],
  ["/media-swap", "Video & GIF Face Swap"],
  ["/ai-tools", "AI Tools"],
  ["/my-faces", "My Faces"],
  ["/my-uploads", "My Uploads"],
  ["/my-creations", "My Creations"],
  ["/settings/output", "Settings"],
] as const;

test.beforeEach(async ({ page }) => {
  await mockApi(page);
});

test.describe("workspace routes", () => {
  for (const [path, title] of pages) {
    test(`${title} renders without horizontal overflow`, async ({ page }) => {
      await page.goto(path);
      await expect(page.getByRole("heading", { level: 1, name: title })).toBeVisible();
      const overflow = await page.evaluate(() => Math.max(document.documentElement.scrollWidth, document.body.scrollWidth) - window.innerWidth);
      expect(overflow).toBeLessThanOrEqual(1);
    });
  }

  test("high quality mode is explicit and unavailable", async ({ page }) => {
    await page.goto("/face-swap");
    await expect(page.getByRole("button", { name: "快速预览" })).toBeEnabled();
    await expect(page.getByRole("button", { name: "关键点" })).toBeEnabled();
    await expect(page.getByRole("button", { name: "高质量" })).toBeDisabled();
  });

  test("settings tabs route to their own panels", async ({ page }) => {
    await page.goto("/settings/output");
    const sections = [
      ["Storage", "/settings/storage", "存储"],
      ["Performance", "/settings/performance", "性能基准"],
      ["Data", "/settings/data", "数据管理"],
      ["Appearance", "/settings/appearance", "界面与来源标记"],
      ["Output", "/settings/output", "输出设置"],
    ] as const;

    for (const [tab, path, heading] of sections) {
      await page.getByRole("link", { name: tab, exact: true }).click();
      await expect(page).toHaveURL(new RegExp(`${path}$`));
      await expect(page.getByRole("heading", { level: 2, name: heading })).toBeVisible();
    }
  });
});

test.describe("mobile workspace", () => {
  test.use({ viewport: { width: 390, height: 844 } });

  for (const [path, title] of pages) {
    test(`${title} fits a mobile viewport`, async ({ page }) => {
      await page.goto(path);
      await expect(page.getByRole("heading", { level: 1, name: title })).toBeVisible();
      const overflow = await page.evaluate(() => Math.max(document.documentElement.scrollWidth, document.body.scrollWidth) - window.innerWidth);
      expect(overflow).toBeLessThanOrEqual(1);
    });
  }

  test("drawer navigation opens, routes, and closes", async ({ page }) => {
    await page.goto("/dashboard");
    const sidebar = page.locator('aside[aria-label="主导航"]');
    await page.getByRole("button", { name: "打开导航" }).click();
    await expect(sidebar).toHaveClass(/is-open/);
    await sidebar.getByRole("link", { name: "My Creations" }).click();
    await expect(page).toHaveURL(/\/my-creations$/);
    await expect(sidebar).not.toHaveClass(/is-open/);
  });
});
