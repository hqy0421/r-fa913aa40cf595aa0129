/*
 * CDP end-to-end probe for the two-candidate release workflow.
 *
 * Mirrors tests/browser.mjs bootstrap (fresh scratch SQLite, headless
 * Chromium via ORIGIN_CHROME) and drives the real review UI through all four
 * candidate resolution states:
 *
 * 1. [deficient primary, complete backup] -> one-ready, the banner seal
 *    packages exactly the backup (no candidate-fragment leakage);
 * 2. [alpha, beta] -> choice-required gate, the explicit backup card seals
 *    a package whose stored bytes carry only the beta evidence;
 * 3. [gap-palette, gap-labels] -> none-ready, both seal buttons disabled and
 *    the default seal API returns 422 none-ready (no stitching);
 * 4. the mandatory choice gate itself returns 422 choice-required when the UI
 *    is asked to seal without an explicit choice.
 *
 * Run with the same environment as tests/browser.mjs, e.g.:
 *     PATH=/task-cache/bin:$PATH ORIGIN_CHROME=/usr/local/bin/solocoder-chromium \
 *         node tests/browser-candidates.mjs
 */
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
  "/usr/local/bin/solocoder-chromium",
  "/usr/bin/chromium",
  "C:/Program Files/Google/Chrome/Application/chrome.exe",
].filter(Boolean);
let binary;
for (const item of search) {
  if (await access(item).then(() => true, () => false)) {
    binary = item;
    break;
  }
}
assert.ok(binary, "A local Chrome or Chromium installation is required");
const python = execFileSync("py", ["-3.12", "-B", "-c", "import sys; print(sys.executable)"], {
  encoding: "utf8",
}).trim();
await mkdir(path.join(tree, ".local"), {recursive: true});
const scratch = await mkdtemp(path.join(tree, ".local", "browser-cand-"));
const shotsDir = process.env.ORIGIN_CANDIDATE_SHOTS
  || path.join(tree, ".local", "candidate-shots");
await mkdir(shotsDir, {recursive: true});

const server = spawn(python, [
  "-B", "-m", "service.httpd", "--port", "0", "--db", path.join(scratch, "candidates.sqlite"),
], {cwd: tree, stdio: ["ignore", "pipe", "pipe"], windowsHide: true});
const logs = [];
let base;
let chrome;
let socket;
let send;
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
    "--disable-component-update", "--disable-sync", "--window-size=1440,1100",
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
  const sendCdp = connect(socket);
  send = sendCdp;
  const evaluate = async expression => {
    const reply = await sendCdp("Runtime.evaluate", {expression, awaitPromise: true, returnByValue: true});
    if (reply.exceptionDetails) {
      throw new Error(reply.exceptionDetails.exception?.description || reply.exceptionDetails.text);
    }
    return reply.result.value;
  };
  const seen = async (label, expression) => {
    const value = await waitFor(label, () => evaluate(expression));
    milestones.push({label, observed: value});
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
  const setSelect = async (id, value) => {
    const ok = await evaluate(`(() => {
      const sel = document.getElementById(${JSON.stringify(id)});
      if (!sel) return false;
      if (!Array.from(sel.options).some(o => o.value === ${JSON.stringify(value)})) return false;
      sel.value = ${JSON.stringify(value)};
      sel.dispatchEvent(new Event("change", {bubbles: true}));
      return sel.value === ${JSON.stringify(value)};
    })()`);
    assert.ok(ok, `select #${id} should contain ${value}`);
  };
  const shot = async name => {
    const image = await send("Page.captureScreenshot", {format: "png"});
    await writeFile(path.join(shotsDir, name + ".png"), Buffer.from(image.data, "base64"));
  };
  const probeZip = () => evaluate(`(async () => {
    // The download anchor lives in the edition list; pick the row matching
    // the receipt currently rendered in #history-detail (list order is not
    // relied upon).
    const heading = document.querySelector("#history-detail h2")?.textContent || "";
    const edition = (heading.match(/[0-9]+/) || [null])[0];
    const links = Array.from(document.querySelectorAll("a[download]"));
    const link = (edition && links.find(item => item.href.includes("edition=" + edition)))
      || links[links.length - 1];
    if (!link) return {missing: true, edition};
    const response = await fetch(link.href, {cache: "no-store"});
    const body = await response.arrayBuffer();
    const text = new TextDecoder("latin1").decode(body);
    return {
      edition,
      download: link.getAttribute("download"),
      status: response.status,
      bytes: body.byteLength,
      magic: Array.from(new Uint8Array(body.slice(0, 4))),
      etag: response.headers.get("etag"),
      hasBetaMapPath: text.includes("exhibit/candidates/beta-map.mjs"),
      hasBetaPalettePath: text.includes("exhibit/candidates/beta-palette.mjs"),
      hasAlphaPath: text.includes("exhibit/candidates/alpha-map.mjs"),
      hasCandidateDir: text.includes("exhibit/candidates/"),
      hasBetaColor: text.includes("#2f4573"),
      hasAlphaColor: text.includes("#5d7a52"),
      hasMainEntry: text.includes("output/exhibit/map.mjs"),
    };
  })()`);
  const defaultSealGate = () => evaluate(`(async () => {
    const current = await (await fetch("/api/basket?release=winter", {cache: "no-store"})).json();
    const response = await fetch("/api/seal?release=winter", {
      method: "POST",
      headers: {"Content-Type": "application/json"},
      body: JSON.stringify({revision: current.basket.revision, stamp: current.plan.stamp}),
    });
    const body = await response.json();
    return {status: response.status, error: body.error,
      hasDecision: Boolean(body.decision), candidateCount: body.candidates?.length ?? 0};
  })()`);

  await send("Page.enable");
  await send("Runtime.enable");
  await send("Network.enable");
  await send("Page.navigate", {url: base});
  await seen("library loaded",
    `document.querySelector("#main[data-view=library]")?.innerText.includes("来源可核对")`);
  await click('button[data-view="review"]');
  await seen("candidate form with eight winter map entries",
    `document.querySelectorAll("#candidate-primary option").length >= 8 &&
     Array.from(document.querySelectorAll("#candidate-primary option")).some(o => o.value === "winter-cand-gap-labels:map")`);

  // ---- Scenario 1: deficient primary + independently complete backup ----
  await setSelect("candidate-primary", "winter-incomplete:map");
  await setSelect("candidate-backup", "winter-main:map");
  await click("#submit-candidates");
  await seen("one-ready banner",
    `document.querySelector("#candidate-verdict")?.textContent === "仅一份可独立通过"`);
  const oneReady = await evaluate(`(() => ({
    reason: document.querySelector("#candidate-decision-reason")?.textContent,
    primaryBadge: document.querySelector("#candidate-card-primary .badge")?.textContent,
    primaryDisabled: document.querySelector("#seal-candidate-primary")?.disabled,
    backupBadge: document.querySelector("#candidate-card-backup .badge")?.textContent,
    backupDisabled: document.querySelector("#seal-candidate-backup")?.disabled,
    resolvedText: document.querySelector("#seal-resolved")?.textContent,
    resolvedDisabled: document.querySelector("#seal-resolved")?.disabled,
    primaryFinding: document.querySelector("#candidate-card-primary")?.innerText.includes("源文件修订不符"),
    backupMemberPath: document.querySelector("#candidate-card-backup table")?.innerText.includes("exhibit/map.mjs"),
  }))()`);
  assert.match(oneReady.reason, /^仅备选候选（winter-main:map）/);
  assert.equal(oneReady.primaryBadge, "证据不齐 · 不可封包");
  assert.equal(oneReady.primaryDisabled, true);
  assert.equal(oneReady.backupBadge, "证据齐全 · 可独立封包");
  assert.equal(oneReady.backupDisabled, false);
  assert.equal(oneReady.resolvedText, "核准备选候选并封包");
  assert.equal(oneReady.resolvedDisabled, false);
  assert.equal(oneReady.primaryFinding, true);
  assert.equal(oneReady.backupMemberPath, true);
  await shot("01-one-ready");

  await click("#seal-resolved");
  await seen("scenario A receipt",
    `document.querySelector("#history-detail")?.innerText.includes("来源凭证") &&
     document.querySelector("#history-detail")?.textContent.includes("winter-main / map")`);
  const zipA = await probeZip();
  assert.equal(zipA.edition, "1");
  assert.equal(zipA.status, 200);
  assert.deepEqual(zipA.magic, [80, 75, 3, 4]);
  assert.equal(zipA.hasMainEntry, true);
  assert.equal(zipA.hasCandidateDir, false, "backup package must contain no candidate-build evidence");
  await shot("02-a-receipt");

  // ---- Scenario 2: two clear but divergent candidates -> explicit choice ----
  await click('button[data-view="review"]');
  await seen("collapsed flat MAIN basket reopens",
    `document.querySelector("#verdict")?.textContent === "可以合入" &&
     document.querySelector("#candidate-primary")`);
  await setSelect("candidate-primary", "winter-cand-alpha:map");
  await setSelect("candidate-backup", "winter-cand-beta:map");
  await click("#submit-candidates");
  await seen("choice-required banner",
    `document.querySelector("#candidate-verdict")?.textContent === "须由发布人择定"`);
  const choiceState = await evaluate(`(() => ({
    reason: document.querySelector("#candidate-decision-reason")?.textContent,
    resolvedExists: Boolean(document.querySelector("#seal-resolved")),
    primaryDisabled: document.querySelector("#seal-candidate-primary")?.disabled,
    backupDisabled: document.querySelector("#seal-candidate-backup")?.disabled,
    primaryKey: document.querySelector("#candidate-card-primary h3")?.textContent,
    backupKey: document.querySelector("#candidate-card-backup h3")?.textContent,
  }))()`);
  assert.match(choiceState.reason, /必须由发布人明确择定/);
  assert.equal(choiceState.resolvedExists, false, "no implicit seal button for a divergent pair");
  assert.equal(choiceState.primaryDisabled, false);
  assert.equal(choiceState.backupDisabled, false);
  assert.match(choiceState.primaryKey, /winter-cand-alpha:map/);
  assert.match(choiceState.backupKey, /winter-cand-beta:map/);
  const gate = await defaultSealGate();
  assert.deepEqual(gate, {
    status: 422, error: "choice-required", hasDecision: true, candidateCount: 2,
  });
  await shot("03-choice-required");

  await click("#seal-candidate-backup");
  await seen("scenario B beta receipt",
    `document.querySelector("#history-detail")?.innerText.includes("来源凭证") &&
     document.querySelector("#history-detail")?.textContent.includes("winter-cand-beta / map") &&
     document.querySelector("#history-detail")?.textContent.includes("exhibit/candidates/beta-map.mjs")`);
  const zipB = await probeZip();
  assert.equal(zipB.edition, "2");
  assert.equal(zipB.status, 200);
  assert.deepEqual(zipB.magic, [80, 75, 3, 4]);
  assert.equal(zipB.hasBetaMapPath, true);
  assert.equal(zipB.hasBetaPalettePath, true);
  assert.equal(zipB.hasBetaColor, true, "beta payload bytes must be in the STORED zip");
  assert.equal(zipB.hasAlphaPath, false, "chosen beta package must not cite alpha sources");
  assert.equal(zipB.hasAlphaColor, false, "chosen beta package must not contain alpha bytes");
  await shot("04-b-receipt");

  // ---- Scenario 3: complementary missing dependencies -> no stitching ----
  await click('button[data-view="review"]');
  await seen("collapsed flat BETA basket reopens",
    `document.querySelector("#verdict")?.textContent === "可以合入"`);
  await setSelect("candidate-primary", "winter-cand-gap-palette:map");
  await setSelect("candidate-backup", "winter-cand-gap-labels:map");
  await click("#submit-candidates");
  await seen("none-ready banner",
    `document.querySelector("#candidate-verdict")?.textContent === "两份均不能封包"`);
  const gapState = await evaluate(`(() => ({
    reason: document.querySelector("#candidate-decision-reason")?.textContent,
    resolvedExists: Boolean(document.querySelector("#seal-resolved")),
    primaryDisabled: document.querySelector("#seal-candidate-primary")?.disabled,
    backupDisabled: document.querySelector("#seal-candidate-backup")?.disabled,
    primaryGap: document.querySelector("#candidate-card-primary")?.innerText.includes("依赖块缺失") &&
      document.querySelector("#candidate-card-primary")?.innerText.includes("palette"),
    backupGap: document.querySelector("#candidate-card-backup")?.innerText.includes("依赖块缺失") &&
      document.querySelector("#candidate-card-backup")?.innerText.includes("labels"),
    errorPanel: Boolean(document.querySelector("#operation-error")),
  }))()`);
  assert.match(gapState.reason, /不能拼成可发布的一份/);
  assert.equal(gapState.resolvedExists, false);
  assert.equal(gapState.primaryDisabled, true);
  assert.equal(gapState.backupDisabled, true);
  assert.equal(gapState.primaryGap, true, "primary must show the missing palette dependency");
  assert.equal(gapState.backupGap, true, "backup must show the missing labels dependency");
  assert.equal(gapState.errorPanel, false, "a none-ready preview is a normal 200 review, not a UI error");
  const noneGate = await defaultSealGate();
  assert.equal(noneGate.status, 422);
  assert.equal(noneGate.error, "none-ready");
  assert.equal(noneGate.candidateCount, 2);
  await shot("05-none-ready");

  const history = await evaluate(`(async () => {
    const value = await (await fetch("/api/history?release=winter", {cache: "no-store"})).json();
    return value.editions.map(edition => ({
      edition: edition.edition,
      selection: edition.selection,
      members: edition.members,
    }));
  })()`);
  assert.equal(history.length, 2, "the two rejected gates must not create editions");
  // The history list is newest-first (ORDER BY edition DESC).
  const selectionByEdition = new Map(history.map(item => [item.edition, item.selection]));
  assert.deepEqual(selectionByEdition.get(1), [{"build": "winter-main", "entry": "map"}]);
  assert.deepEqual(selectionByEdition.get(2), [{"build": "winter-cand-beta", "entry": "map"}]);

  assert.deepEqual(
    events.filter(event => event.method === "Runtime.exceptionThrown"),
    [],
  );
  const summary = {
    browser: browserVersion.Browser,
    mode: "source-candidates",
    milestones: milestones.length,
    shotsDir,
    scenarioA: zipA,
    scenarioB: zipB,
    history,
  };
  console.log(JSON.stringify({
    browser: summary.browser, milestones: milestones.length,
    shots: shotsDir, editions: history.length,
    zipA: {bytes: zipA.bytes, candidateLeak: zipA.hasCandidateDir},
    zipB: {bytes: zipB.bytes, betaOnly: zipB.hasBetaMapPath && !zipB.hasAlphaPath},
  }, null, 2));
  if (process.env.ORIGIN_CANDIDATE_REPORT) {
    await writeFile(process.env.ORIGIN_CANDIDATE_REPORT, JSON.stringify(summary, null, 2) + "\n", "utf8");
  }
} catch (error) {
  console.error(logs.join(""));
  try {
    if (socket) {
      const shot = await send("Page.captureScreenshot", {format: "png"}).catch(() => null);
      if (shot) {
        await writeFile(path.join(shotsDir, "failure.png"), Buffer.from(shot.data, "base64"));
        console.error("failure screenshot:", path.join(shotsDir, "failure.png"));
      }
    }
  } catch {
    // best-effort diagnostics only
  }
  throw error;
} finally {
  socket?.close();
  await stop(chrome);
  await stop(server);
  await rm(scratch, {recursive: true, force: true, maxRetries: 12, retryDelay: 150});
}
