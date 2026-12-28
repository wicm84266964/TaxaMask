import assert from "node:assert/strict";
import fs from "node:fs/promises";
import os from "node:os";
import path from "node:path";
import { fileURLToPath } from "node:url";
import test from "node:test";

import { buildApprovalPreview } from "../../src/dashboard/permissions.ts";
import { applyTaxaMaskEmbedMode } from "../../src/dashboard/public/app-embed.ts";
import { collectSessionFiles } from "../../src/dashboard/files.ts";
import { sameTranscriptSlice } from "../../src/dashboard/runtime/session-records.ts";
import { taxamaskSourceWriteDecision } from "../../src/permissions/taxamask-source-guard.ts";
import { loadSkills } from "../../src/skills/registry.ts";
import { createToolRuntime } from "../../src/tools/runtime.ts";
import { BUILT_IN_TOOLS } from "../../src/tools/definitions.ts";
import { readImageTool } from "../../src/tools/file-tools.ts";
import { createToolImageInput } from "../../src/core/visual-evidence.ts";
import { savedAttachmentPaths, withAttachmentContext } from "../../src/core/session-messages.ts";
import { toolResultBudget } from "../../src/core/tool-delivery.ts";
import { createQuickSources } from "../../src/core/quick-turn.ts";
import { restoreAttachmentContext } from "../../src/core/session-resume.ts";
import { formatToolResultForModel } from "../../src/tools/result-view.ts";
import { bundledRgCandidates, rgSearchTool, toWindowsPathIfWslMount, wslWindowsRgCandidates } from "../../src/tools/rg-tools.ts";
import { parseBingHtml, parseWikipediaQueryJson, wikipediaLanguageForQuery } from "../../src/tools/web-tools.ts";

const PACKAGE_ROOT = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..", "..");
const TAXAMASK_ROOT = path.resolve(PACKAGE_ROOT, "..", "..");

test("match saved tool activity to the live transcript without duplicating the turn", () => {
  const live = { role: "assistant", toolActivity: true, toolCallId: "tool-1", toolName: "write_file",
    toolStatus: "completed", content: [{ type: "text", text: "Saved report" }] };
  const saved = { role: live.role, content: live.content, toolActivity: true, toolStatus: live.toolStatus,
    name: live.toolName, toolCallId: live.toolCallId };
  assert.equal(sameTranscriptSlice([saved], [live]), true);
  assert.equal(sameTranscriptSlice([saved], [{ ...live, toolCallId: "tool-2" }]), false);
});

test("classify embedded file activity and explicit deliverables independently", async (t) => {
  const cwd = await fs.mkdtemp(path.join(os.tmpdir(), "taxamask-agent-files-"));
  t.after(() => fs.rm(cwd, { recursive: true, force: true }));
  for (const name of ["working.csv", "report.md"]) {
    await fs.writeFile(path.join(cwd, name), "fixture");
  }
  const changes = [{ path: "working.csv", created: true }, { path: "report.md", created: true }];
  const files = collectSessionFiles({ cwd, workflow: { changes } }, "Deliverables:\n- [Report](report.md)\n- [Missing](missing.md)");
  const byPath = new Map(files.map((file) => [file.relativePath, file]));
  assert.equal(byPath.get("working.csv")?.inProcess, true);
  assert.notEqual(byPath.get("working.csv")?.delivered, true);
  assert.equal(byPath.get("report.md")?.inProcess, true);
  assert.equal(byPath.get("report.md")?.delivered, true);
  assert.notEqual(byPath.get("missing.md")?.delivered, true);
  assert.equal(collectSessionFiles({ cwd, workflow: { changes } }).some((file) => file.delivered), false);
});

function fakeClassList() {
  const values = new Set<string>();
  return {
    add: (...items: string[]) => {
      for (const item of items) {
        values.add(item);
      }
    },
    remove: (...items: string[]) => {
      for (const item of items) {
        values.delete(item);
      }
    },
    contains: (item: string) => values.has(item),
    values
  };
}

test("package version and engines match the TaxaMask 2.3 TypeScript embed", async () => {
  const pkg = JSON.parse(await fs.readFile(path.join(PACKAGE_ROOT, "package.json"), "utf8"));
  assert.equal(pkg.version, "2.3.0-taxamask.1");
  assert.equal(pkg.engines.node, ">=22.18");
  assert.equal(pkg.bin["ant-code"], "./src/cli/index.ts");
});

test("read_image supplies the next visual turn without leaking pixels into the result", async t => {
  const cwd = await fs.mkdtemp(path.join(os.tmpdir(), "taxamask-visual-"));
  t.after(() => fs.rm(cwd, { recursive: true, force: true }));
  const png = "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+jRZkAAAAASUVORK5CYII=";
  await fs.writeFile(path.join(cwd, "part.png"), Buffer.from(png, "base64"));
  const images = createToolImageInput();
  const config = { modelAlias: "gpt-4o", models: [{ id: "gpt-4o", modalities: ["text", "image"] }] };
  const input = { cwd, config, path: "part.png", onToolImage: images.add };
  assert.ok(BUILT_IN_TOOLS.some(tool => tool.name === "read_image"));
  const result = await readImageTool(input);
  assert.ok(!JSON.stringify(result).includes(png));
  assert.ok(JSON.stringify(images.take()).includes(png));
  assert.equal(images.take(), undefined);
  await fs.writeFile(path.join(cwd, "bad.png"), "not an image");
  await assert.rejects(readImageTool({ ...input, path: "bad.png" }), { code: "UNSUPPORTED_IMAGE_TYPE" });
  await assert.rejects(readImageTool({ ...input, path: "../outside.png" }));
});

test("saved uploads remain available to the model without arbitrary paths or raw bytes", () => {
  const context = savedAttachmentPaths([
    { type: "document", path: "ant-code-uploads/a.pdf", data: "raw" },
    { type: "image", path: "ant-code-uploads/../outside.png" }
  ]);
  assert.equal(context, "Saved document: ant-code-uploads/a.pdf");
  const restored = withAttachmentContext({ role: "user", content: "continue", attachmentContext: context });
  assert.deepEqual(restored.content, [{ type: "text", text: "continue" }, { type: "text", text: context }]);
  const user = { role: "user", content: "continue" };
  const transcript = [{ ...user, attachments: [{ type: "document", name: "a.pdf", path: "ant-code-uploads/a.pdf" }] }];
  assert.deepEqual(restoreAttachmentContext([user], transcript), [restored]);
});

test("tool evidence shares the available request space and honors explicit limits", () => {
  const window = { maxBytes: 100000, maxTokens: 25000 };
  const small = toolResultBudget(window, { tokens: 20000, bytes: 80000 }, 4);
  assert.equal(small, 2500);
  assert.equal(toolResultBudget(window, { tokens: 0, bytes: 0 }, 4, 2048), 2048);
});

test("quick fetch cites a passage once within the shared tool budget", async () => {
  const content = "The worker has a twelve-segmented antenna.";
  const sources = createQuickSources();
  const view = await sources.deliver("web_fetch", {}, { ok: true, result: {
    ok: true, content, url: "https://example.org/study"
  } }, 512, async () => ({ content, bytes: Buffer.byteLength(content), truncated: false }));
  assert.equal(view.content, "[source:1] " + content);
  assert.ok(view.bytes <= 512);
  assert.match(sources.render("Study [source:1]").sourceAppendix, /example.org/);
});

test("TaxaMask source-write guard distinguishes source vs adapter writes", () => {
  const cwd = TAXAMASK_ROOT;
  const source = taxamaskSourceWriteDecision({
    toolName: "write_file",
    input: { path: "AntSleap/main.py" }
  }, { cwd });
  assert.equal(source.blocked, true);
  assert.equal(source.requiresApproval, true);
  assert.equal(source.scope, "taxamask.source_development");

  const adapter = taxamaskSourceWriteDecision({
    toolName: "write_file",
    input: { path: "external_backends/example.py" }
  }, { cwd });
  assert.equal(adapter.blocked, true);
  assert.equal(adapter.requiresApproval, true);
  assert.equal(adapter.scope, "taxamask.adapter");
});

test("computer approvals identify the target and distinguish transfers from text edits", () => {
  const lines = buildApprovalPreview({toolName:"browser",input:{action:"download",target:"https://example.org",path:"paper.pdf"}});
  assert.match(lines.join(" "), /download.*example.org.*paper.pdf/);
  const save = buildApprovalPreview({toolName:"write_file",input:{path:"AntSleap/main.py",computerAction:"下载文件"}});
  assert.deepEqual(save, ["下载文件", "文件 AntSleap/main.py"]);
});

test("computer batch writes use the TaxaMask source and adapter approvals before saving", async t => {
  const cwd = await fs.mkdtemp(path.join(os.tmpdir(), "taxamask-controls-230-"));
  t.after(() => fs.rm(cwd, { recursive: true, force: true }));
  const config = JSON.parse(await fs.readFile(path.join(TAXAMASK_ROOT, "AntSleap/config/taxamask_ant_code.config.json"), "utf8"));
  const scopes = [];
  const rt = createToolRuntime({
    cwd, config, hooksTrusted: true, controlDirectory: cwd, policy: { fullAccess: true },
    approve(request) { scopes.push(request.decision.taxamask?.scope); return false; }
  });
  t.after(() => rt.close());
  for (const file of ["AntSleap/main.py", "external_backends/example.py"]) {
    const result = await rt.execute("computer", {
      action: "batch", args: { actions: [{ action: "screenshot", path: file, overwrite: true }] }
    });
    assert.equal(result.error?.code, "COMPUTER_DENIED", JSON.stringify(result));
  }
  assert.deepEqual(scopes, ["taxamask.source_development", "taxamask.adapter"]);
});

test("Dashboard embed bootstrap applies taxamask-embed when taxamask_embed is in the query", () => {
  const html = { classList: fakeClassList(), style: {} as { colorScheme?: string } };
  const body = { classList: fakeClassList() };
  const previousDocument = globalThis.document;
  const previousLocation = globalThis.location;
  Object.defineProperty(globalThis, "document", {
    configurable: true,
    value: { documentElement: html, body }
  });
  try {
    assert.equal(applyTaxaMaskEmbedMode(""), false);
    assert.equal(html.classList.contains("taxamask-embed"), false);
    assert.equal(applyTaxaMaskEmbedMode("?taxamask_embed=1"), true);
    assert.equal(html.classList.contains("taxamask-embed"), true);
    assert.equal(body.classList.contains("taxamask-embed-body"), true);
    assert.equal(applyTaxaMaskEmbedMode("?taxamask_embed=1&taxamask_theme=light"), true);
    assert.equal(html.classList.contains("taxamask-embed-light"), true);
  } finally {
    Object.defineProperty(globalThis, "document", {
      configurable: true,
      value: previousDocument
    });
    if (previousLocation !== undefined) {
      Object.defineProperty(globalThis, "location", {
        configurable: true,
        value: previousLocation
      });
    }
  }
});

test("standalone git write tools are on the built-in tool list", () => {
  const names = BUILT_IN_TOOLS.map((tool) => tool.name);
  for (const name of ["git_status", "git_diff", "git_commit", "git_add", "git_branch", "git_stash"]) {
    assert.equal(names.includes(name), true, `missing ${name}`);
  }
  assert.equal(names.includes("schedule_create"), false);
  assert.equal(names.includes("schedule_list"), false);
});

test("embed stylesheet covers 2.0 settings and reasoning controls", async () => {
  const css = await fs.readFile(path.join(PACKAGE_ROOT, "src", "dashboard", "public", "styles.css"), "utf8");
  assert.equal(css.includes(".taxamask-embed .reasoning-effort-control"), true);
  assert.equal(css.includes(".taxamask-embed .settings-rail"), true);
  assert.equal(css.includes(".taxamask-embed .settings-default-scope-picker button"), true);
  assert.equal(css.includes(".taxamask-embed .atmosphere"), true);
  assert.equal(css.includes("html.taxamask-embed-light"), true);
  assert.equal(css.includes("html.taxamask-embed-light .composer"), true);
  assert.equal(css.includes("html.taxamask-embed-light .prompt-rail-preview"), true);
  assert.equal(css.includes("html.taxamask-embed-dark .prompt-rail-preview"), true);
  assert.equal(css.includes("#08789F"), true);
  assert.equal(css.includes("#8FAED4"), true);
  assert.equal(css.includes("html.taxamask-embed-light *::-webkit-scrollbar-thumb"), true);
  assert.equal(css.includes("html.taxamask-embed-light .settings-row-actions button"), true);
  assert.equal(css.includes(".taxamask-embed .model-config-card"), true);
  assert.equal(css.includes("border-radius: 16px !important"), true);
  assert.equal(css.includes(".taxamask-embed .sidebar"), true);
  assert.equal(css.includes(".taxamask-embed .preview"), true);
  assert.equal(css.includes(".settings-field-stack textarea"), true);
  assert.equal(css.includes("color-scheme: light !important"), true);
  assert.equal(css.includes("#15191d"), false);
});

test("TaxaMask dashboard embed entry does not load the full CLI graph", async () => {
  const entry = await fs.readFile(path.join(PACKAGE_ROOT, "src", "cli", "dashboard-embed.ts"), "utf8");
  assert.equal(entry.includes("startDashboard"), true);
  assert.equal(entry.includes("../tui.ts"), false);
  assert.equal(entry.includes("../interactive.ts"), false);
  assert.equal(entry.includes("../diagnostics/doctor.ts"), false);
});

test("TaxaMask bundled skills remain loadable from the shipped registry", async () => {
  const skills = await loadSkills({ cwd: TAXAMASK_ROOT, config: {}, env: {} });
  const names = skills.map((skill) => skill.name);
  assert.equal(names.includes("taxamask-pdf-evidence"), true);
  assert.equal(names.includes("taxonomy-paper-finder"), true);
});

test("bundled ripgrep resolves to an existing executable instead of a bare rg command", async () => {
  const env = { LAB_AGENT_PACKAGE_ROOT: PACKAGE_ROOT };
  const candidates = bundledRgCandidates(env);
  assert.equal(candidates.some((item) => item.endsWith("rg.exe") || item.endsWith(`${path.sep}rg`)), true);
  const existing = [];
  for (const candidate of candidates) {
    try {
      await fs.access(candidate);
      existing.push(candidate);
    } catch {
      // Skip missing optional platform packages.
    }
  }
  assert.equal(existing.length > 0, true, "expected vendored rg.exe next to @vscode/ripgrep");
  const result = await rgSearchTool({
    cwd: TAXAMASK_ROOT,
    path: "AntSleap/main.py",
    pattern: "def ",
    maxResults: 3
  });
  assert.equal("error" in result, false);
  assert.equal(Array.isArray(result.matches) && result.matches.length > 0, true);
  assert.equal(String(result.command ?? "").startsWith("rg "), true);
  assert.equal(
    toWindowsPathIfWslMount("/mnt/c/example/TaxaMask/AntSleap/main.py"),
    "C:\\example\\TaxaMask\\AntSleap\\main.py"
  );
  const wslCandidates = wslWindowsRgCandidates({
    WSL_DISTRO_NAME: "Ubuntu",
    LAB_AGENT_PACKAGE_ROOT: PACKAGE_ROOT
  });
  assert.equal(wslCandidates.some((item) => item.endsWith(`${path.sep}rg.exe`)), true);
});

test("model-facing skill_list and rg_count views keep the actual payload", () => {
  const skillView = formatToolResultForModel("skill_list", {
    ok: true,
    result: [
      { name: "taxamask-pdf-evidence", description: "PDF evidence" },
      { name: "taxonomy-paper-finder", description: "literature search" }
    ]
  });
  assert.match(skillView.content, /skills=2/);
  assert.match(skillView.content, /taxamask-pdf-evidence/);
  assert.equal(skillView.content.includes("\n{}"), false);

  const countView = formatToolResultForModel("rg_count", {
    ok: true,
    result: { command: "rg --count-matches", mode: "matches", count: 17 }
  });
  assert.match(countView.content, /count=17/);
  assert.equal(countView.content.includes("matches=0"), false);

  const mcpView = formatToolResultForModel("mcp_list", { ok: true, result: [] });
  assert.match(mcpView.content, /servers=0/);

  const todoView = formatToolResultForModel("todo_read", {
    ok: true,
    result: [{ id: "1", status: "pending", content: "inspect workspace" }]
  });
  assert.match(todoView.content, /todos=1/);
  assert.match(todoView.content, /inspect workspace/);
});

test("wikipedia and bing parsers keep encyclopedia and HTML search results", () => {
  const results = parseWikipediaQueryJson({
    query: {
      search: [
        {
          title: "Camponotus",
          snippet: "A genus of <span class=\"searchmatch\">ants</span> in the subfamily Formicinae."
        }
      ]
    }
  }, "en");
  assert.equal(wikipediaLanguageForQuery("Camponotus japonicus"), "en");
  assert.equal(wikipediaLanguageForQuery("日本弓背蚁"), "zh");
  assert.equal(results.length, 1);
  assert.equal(results[0].title, "Camponotus");
  assert.equal(results[0].url, "https://en.wikipedia.org/wiki/Camponotus");
  assert.equal(results[0].engine, "wikipedia");

  const bing = parseBingHtml(`
    <li class="b_algo">
      <h2><a href="https://www.antweb.org/description.do?genus=solenopsis">Solenopsis invicta</a></h2>
      <cite>https://www.antweb.org › description</cite>
      <p>Red imported fire ant species page.</p>
    </li>
  `);
  assert.equal(bing.length, 1);
  assert.equal(bing[0].url, "https://www.antweb.org/description.do?genus=solenopsis");
  assert.equal(bing[0].engine, "bing");
});
