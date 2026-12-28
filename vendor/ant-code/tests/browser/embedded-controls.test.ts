import assert from "node:assert/strict";
import fs from "node:fs/promises";
import os from "node:os";
import path from "node:path";
import { once } from "node:events";
import test from "node:test";
import { chromium } from "playwright-core";
import { createDashboardServer } from "../../src/dashboard/server.ts";
import { computerStatus, control } from "../../src/computer/coordinator.ts";

const executablePath = process.env.ANT_CODE_BROWSER_EXECUTABLE ?? {
  win32: "C:/Program Files (x86)/Microsoft/Edge/Application/msedge.exe",
  linux: "/usr/bin/google-chrome",
  darwin: "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome"
}[process.platform];

test("TaxaMask header controls the managed queue across reload and external takeover", async t => {
  const dir = await fs.mkdtemp(path.join(os.tmpdir(), "embedded-dashboard-"));
  const settings = { network: { mode: "approved-web", computer: { screenshots: false, keyboard: true } } };
  const saves = [];
  const runtime = {
    status: () => ({ ok: true, settings }),
    trustStatus: () => ({ ok: true, trust: { trusted: true } }),
    listSessionRecords: () => [],
    saveSettingsConfig: input => {
      saves.push(input);
      settings.network.computer.keyboard = input.settings.keyboard;
      return { ok: true, settings };
    }
  };
  const server = createDashboardServer({ cwd: dir, runtime, controlDirectory: dir });
  server.listen(0, "127.0.0.1");
  await once(server, "listening");
  const url = "http://127.0.0.1:" + server.address().port;
  t.after(async () => {
    server.closeAllConnections();
    server.close();
    await fs.rm(dir, { recursive: true, force: true });
  });
  assert.equal((await fetch(url + "/api/computer/status")).status, 401);
  const browser = await chromium.launch({ executablePath, headless: true });
  t.after(() => browser.close());
  const errors = [];
  for (const [width, theme] of [[390, "light"], [1100, "dark"]]) {
    const page = await browser.newPage({ viewport: { width, height: 740 } });
    page.setDefaultTimeout(6000);
    page.on("pageerror", error => errors.push(error.message));
    await page.goto(url + "/?taxamask_embed=1&taxamask_theme=" + theme);
    const trigger = page.locator(".header-actions #computer-control");
    const menu = page.locator("#computer-menu");
    const waitMode = mode => page.locator('#computer-control[data-mode="' + mode + '"]').waitFor();
    await waitMode("ready");
    assert.ok(await page.locator(".sidebar").isHidden());
    assert.equal(await page.evaluate(async () => (await fetch("/api/computer/control", {
      method:"POST", headers: { "Content-Type":"application/json" }, body: '{"action":"stop"}'
    })).status), 403);
    await trigger.click();
    const box = await menu.boundingBox();
    const button = await trigger.boundingBox();
    assert.ok(box.y >= button.y + button.height && box.x >= 0 && box.x + box.width <= width && box.y + box.height < 740, JSON.stringify({box, button}));
    await page.keyboard.press("Escape");
    assert.ok(await menu.isHidden());
    assert.equal(await page.evaluate(() => document.activeElement.id), "computer-control");
    for (const [action, mode] of [["status","ready"],["pause","pause"],["takeover","takeover"],["resume","ready"],["stop","stop"],["resume","ready"]]) {
      await trigger.click();
      const response = page.waitForResponse(r => r.url().endsWith("/api/computer/control"));
      await menu.locator('button[value="' + action + '"]').click();
      assert.equal((await (await response).json()).mode, mode);
      await waitMode(mode);
      assert.equal((await computerStatus(dir)).mode, mode);
      if (action === "pause") {
        await page.reload();
        await waitMode("pause");
      }
    }
    await control("takeover", dir);
    await page.evaluate(() => window.dispatchEvent(new Event("focus")));
    await waitMode("takeover");
    await control("resume", dir);
    await page.locator("#settings-button").click();
    await page.locator('[data-settings-section="network"]').click();
    const form = page.locator('form[data-settings-form="network"]');
    const keys = form.locator("input[name=keyboard]");
    const shots = form.locator("input[name=screenshots]");
    assert.equal(await form.locator('input[type=checkbox]').count(), 6);
    assert.equal(await shots.isChecked(), false);
    const mode = form.locator("select[name=mode]");
    await mode.click();
    await page.keyboard.press("Escape");
    assert.ok(await form.isVisible());
    const old = await keys.isChecked();
    await keys.press("Space");
    await form.locator('button[type=submit]').click();
    await page.locator(".settings-feedback.success").waitFor();
    assert.deepEqual(saves.at(-1).changedFields, ["keyboard"]);
    assert.equal(saves.at(-1).settings.keyboard, !old);
    assert.equal("screenshots" in saves.at(-1).settings, false);
    assert.equal(await shots.isChecked(), false);
    assert.equal(await keys.isChecked(), !old);
    assert.ok(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth));
    await page.close();
  }
  assert.deepEqual(errors, []);
});
