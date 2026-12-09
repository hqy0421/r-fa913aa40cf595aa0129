import assert from "node:assert/strict";
import { spawn, execFileSync } from "node:child_process";
import { access, mkdir, mkdtemp, readFile, rm, writeFile } from "node:fs/promises";
import path from "node:path";
import { fileURLToPath } from "node:url";
import { once } from "node:events";
import { setTimeout as delay } from "node:timers/promises";

const tree = fileURLToPath(new URL("../", import.meta.url));
const search = [
  process.env.ORIGIN_CHROME,
  "C:/Program Files/Google/Chrome/Application/chrome.exe",
  "C:/Program Files (x86)/Microsoft/Edge/Application/msedge.exe",
].filter(Boolean);
let binary;
for (const item of search) {
  if (await access(item).then(() => true, () => false)) {
    binary = item;
    break;
  }
}
assert.ok(binary, "A local Chrome or Edge installation is required");
const python = execFileSync("py", ["-3.12", "-B", "-c", "import sys; print(sys.executable)"], {
  encoding: "utf8",
}).trim();
await mkdir(path.join(tree, ".local"), {recursive: true});
const scratch = await mkdtemp(path.join(tree, ".local", "browser-"));
const runRoot = process.env.ORIGIN_STAGE ? path.resolve(process.env.ORIGIN_STAGE) : tree;
const server = spawn(python, [
  "-B", "-m", "service.httpd", "--port", "0", "--db", path.join(scratch, "browser.sqlite"),
], {cwd: runRoot, stdio: ["ignore", "pipe", "pipe"], windowsHide: true});
const logs = [];
let base;
let chrome;
let socket;
let browserVersion;
const events = [];
const milestones = [];

async function waitFor(label, read, timeout = 15000) {
  const until = Date.now() + timeout;
  while (Date.now() < until) {
    try {
      const result = await read();
      if (result) return result;
    } catch (error) {
      if (error.name !== "FetchError" && !["ENOENT", "TypeError"].includes(error.code ?? error.name)) {
        throw error;
      }
    }
    await delay(35);
  }
  throw new Error("Timed out: " + label);
}

async function stop(child) {
  if (!child || child.exitCode !== null || child.signalCode !== null) return;
  const done = once(child, "exit");
  child.kill();
  await Promise.race([done, delay(2500)]);
}

function connect(ws) {
  let id = 0;
  const pending = new Map();
  ws.addEventListener("message", ({data}) => {
    const reply = JSON.parse(data);
    if (reply.id) {
      const handler = pending.get(reply.id);
      pending.delete(reply.id);
      if (handler) {
        if (reply.error) handler.reject(new Error(reply.error.message));
        else handler.resolve(reply.result);
      }
    } else if (["Runtime.exceptionThrown", "Network.loadingFailed"].includes(reply.method)) {
      events.push(reply);
    }
  });
  ws.addEventListener("close", () => {
    for (const handler of pending.values()) handler.reject(new Error("Chrome target closed"));
    pending.clear();
  });
  return (method, params = {}) => new Promise((resolve, reject) => {
    const next = ++id;
    pending.set(next, {resolve, reject});
    ws.send(JSON.stringify({id: next, method, params}));
  });
}

server.stdout.setEncoding("utf8");
server.stdout.on("data", value => {
  base ??= value.match(/http:\/\/127\.0\.0\.1:\d+/)?.[0];
});
server.stderr.setEncoding("utf8");
server.stderr.on("data", value => logs.push(value));
try {
  await waitFor("local HTTP bootstrap", () => {
    if (server.exitCode !== null) throw new Error(logs.join(""));
    return base;
  });
  chrome = spawn(binary, [
    "--headless=new", "--remote-debugging-port=0", "--no-first-run",
    "--no-default-browser-check", "--disable-background-networking",
    "--disable-component-update", "--disable-sync", "--window-size=1280,960",
    "--user-data-dir=" + path.join(scratch, "profile"), "about:blank",
  ], {stdio: "ignore", windowsHide: true});
  const port = await waitFor("Chrome DevTools endpoint", async () =>
    (await readFile(path.join(scratch, "profile", "DevToolsActivePort"), "utf8")).trim().split(/\s+/)[0],
  );
  const cdp = "http://127.0.0.1:" + port;
  browserVersion = await (await fetch(cdp + "/json/version")).json();
  const targets = await (await fetch(cdp + "/json/list")).json();
  socket = new WebSocket(targets.find(item => item.type === "page").webSocketDebuggerUrl);
  await new Promise((resolve, reject) => {
    socket.addEventListener("open", resolve, {once: true});
    socket.addEventListener("error", reject, {once: true});
  });
  const send = connect(socket);
  const evaluate = async expression => {
    const reply = await send("Runtime.evaluate", {expression, awaitPromise: true, returnByValue: true});
    if (reply.exceptionDetails) throw new Error(reply.exceptionDetails.exception?.description || reply.exceptionDetails.text);
    return reply.result.value;
  };
  const seen = async (label, expression) => {
    const value = await waitFor(label, () => evaluate(expression));
    milestones.push({label, atMs: await evaluate("performance.now()"), observed: value});
    return value;
  };
  const clickTarget = expression => waitFor("clickable " + expression, () =>
    evaluate(`(() => {
      const element = ${expression};
      if (!element || element.disabled || element.closest("[inert]")) return false;
      element.click();
      return true;
    })()`),
  );
  const click = selector => clickTarget("document.querySelector(" + JSON.stringify(selector) + ")");
  const clickLabel = label => clickTarget(
    'Array.from(document.querySelectorAll("button")).find(x => x.textContent === ' +
    JSON.stringify(label) + ')',
  );
  await send("Page.enable");
  await send("Runtime.enable");
  await send("Network.enable");
  await send("Page.navigate", {url: base});
  await seen("Entry trace", 'document.querySelector("#main[data-view=library]")?.innerText.includes("来源可核对")');
  await click('button[data-view="review"]');
  await seen("Initial empty basket", 'document.querySelector("#verdict")?.textContent === "暂缓合入"');
  await click('input[data-pick="winter-incomplete:map"]');
  await click("#save");
  await seen("Invalid source revision blocks sealing", 'document.querySelector("#main")?.innerText.includes("源文件修订不符") && document.querySelector("#seal").disabled');
  await click('input[data-pick="winter-incomplete:map"]');
  await click('input[data-pick="winter-main:map"]');
  await click("#save");
  await seen("Approved evidence enables sealing", 'document.querySelector("#verdict")?.textContent === "可以合入" && !document.querySelector("#seal").disabled');
  await click("#seal");
  await seen("Immutable receipt rendered", 'document.querySelector("#history-detail")?.innerText.includes("来源凭证")');
  const download = await evaluate(`
    (async () => {
      const link = document.querySelector("a[download]");
      const response = await fetch(link.href);
      const body = await response.arrayBuffer();
      const zip = Array.from(new Uint8Array(body.slice(0, 4)));
      const hash = await crypto.subtle.digest("SHA-256", body);
      const checksum = Array.from(new Uint8Array(hash), v => v.toString(16).padStart(2, "0")).join("");
      return {status: response.status, bytes: body.byteLength, zip, checksum,
        etag: response.headers.get("etag"), attachment: response.headers.get("content-disposition")};
    })()
  `);
  assert.equal(download.status, 200);
  assert.deepEqual(download.zip, [80, 75, 3, 4]);
  assert.equal(download.etag, '"' + download.checksum + '"');
  await clickLabel("核对留档一致性");
  await seen("Edition indexes reconciled with ZIP", 'document.querySelector("#history-detail")?.innerText.includes("包体、回执和索引一致")');
  await clickLabel("返回来源凭证");
  await seen("Returned to immutable receipt", 'document.querySelector("#history-detail h2")?.textContent.endsWith("来源凭证")');
  await clickLabel("复查现场来源");
  await seen("Current origin reconciled", 'document.querySelector("#history-detail")?.innerText.includes("成员证据一致")');
  await click('button[data-view="review"]');
  await seen("Prior selection reopened", 'document.querySelector("input[data-pick=\'winter-main:map\']")?.checked');
  await click('input[data-pick="winter-main:guide"]');
  await click("#save");
  await seen("Second package ready", 'document.querySelector("#verdict")?.textContent === "可以合入" && !document.querySelector("#seal").disabled && !document.querySelector(".shell").inert');
  await click("#seal");
  await seen("Second edition visible", 'document.querySelector("#history-detail")?.innerText.includes("版次 2")');
  await clickLabel("查看入口占用");
  await seen("Shared footprint from sealed bytes", 'document.querySelector("#history-detail")?.innerText.includes("共同消费入口")');
  await clickLabel("查看差异");
  await seen("Shared output compared", 'document.querySelector("#history-detail")?.innerText.includes("消费入口变化")');
  const timing = await evaluate(`
    (() => {
      const nav = performance.getEntriesByType("navigation")[0];
      const list = performance.getEntriesByType("resource");
      return {
        navigation: {domContentLoadedMs: nav.domContentLoadedEventEnd, loadMs: nav.loadEventEnd,
          firstResponseMs: nav.responseStart, transferBytes: nav.transferSize},
        resources: list.map(({name, initiatorType, duration, transferSize, encodedBodySize,
          responseStatus}) => ({path: new URL(name).pathname, origin: new URL(name).origin,
          initiatorType, duration, transferSize, encodedBodySize, responseStatus})),
      };
    })()
  `);
  assert.ok(timing.navigation.domContentLoadedMs > 0);
  assert.ok(timing.resources.some(item => item.path === "/api/package" && item.responseStatus === 200));
  assert.ok(timing.resources.some(item => item.path === "/api/compare"));
  assert.ok(timing.resources.every(item => item.origin === base));
  assert.deepEqual(events.filter(event => event.method === "Runtime.exceptionThrown"), []);
  const evidence = {
    browser: browserVersion.Browser,
    protocol: browserVersion["Protocol-Version"],
    platform: process.platform,
    runtime: process.version,
    mode: process.env.ORIGIN_STAGE ? "staged" : "source",
    milestones,
    download,
    ...timing,
  };
  const destination = process.env.ORIGIN_BROWSER_REPORT;
  if (destination) await writeFile(destination, JSON.stringify(evidence, null, 2) + "\n", "utf8");
  console.log(JSON.stringify({
    browser: evidence.browser, mode: evidence.mode, milestones: milestones.length,
    resources: timing.resources.length, archiveBytes: download.bytes,
  }));
  if (process.env.ORIGIN_BROWSER_SCREENSHOT) {
    const shot = await send("Page.captureScreenshot", {format: "png"});
    await writeFile(process.env.ORIGIN_BROWSER_SCREENSHOT, Buffer.from(shot.data, "base64"));
  }
} catch (error) {
  console.error(logs.join(""));
  throw error;
} finally {
  socket?.close();
  await stop(chrome);
  await stop(server);
  await rm(scratch, {recursive: true, force: true, maxRetries: 12, retryDelay: 150});
}
