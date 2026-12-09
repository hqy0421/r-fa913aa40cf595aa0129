import {
  button, code, el, empty, group, option, request, section,
} from "./ui.js";
import {renderChunk, renderLibrary} from "./library.js";
import {renderReview} from "./review.js";
import {renderSource} from "./source-detail.js";
import {renderAudit} from "./archive-audit.js";
import {renderFootprint} from "./footprint.js";
import {renderReconciliation} from "./reconcile.js";
import {
  renderComparison, renderHistory, renderReceipt, renderUsage,
} from "./history.js";

const main = document.querySelector("#main");
const notice = document.querySelector("#notice");
const releaseSelect = document.querySelector("#release");
const state = {
  library: null,
  release: null,
  view: "library",
  build: null,
  entry: null,
  current: null,
  busy: false,
};
let navigation = null;
let detailRequest = null;
let noticeTimer;

function announce(message) {
  clearTimeout(noticeTimer);
  notice.textContent = message;
  notice.hidden = false;
  noticeTimer = setTimeout(() => {
    notice.hidden = true;
  }, 5000);
}

function report(error) {
  if (error.name === "AbortError") return;
  const panel = section("操作未完成");
  panel.id = "operation-error";
  panel.setAttribute("role", "alert");
  panel.append(el("p", error.message));
  if (error.status === 409) {
    panel.append(el("p", "请重新载入工作篮以核对当前选择与构建证据。"));
  }
  panel.append(button("重新载入", navigate));
  main.querySelector("#operation-error")?.remove();
  main.prepend(panel);
}

function contractPanel() {
  const contract = state.library.releases.find(item => item.release === state.release);
  const target = document.querySelector("#contract");
  target.replaceChildren(
    el("strong", contract.title),
    el("p", contract.release, "mono"),
    el("p", "获准责任方"),
    el("p", contract.owners.join(" / ")),
    el("p", "容量 " + contract.capacity + " B"),
  );
}

function buildInfo() {
  return state.library.builds.find(item => item.key === state.build);
}

function selectBuild(key) {
  state.build = key;
  state.entry = buildInfo().entries[0].key;
}

async function navigate() {
  navigation?.abort();
  detailRequest?.abort();
  navigation = new AbortController();
  const signal = navigation.signal;
  const release = state.release;
  for (const nav of document.querySelectorAll("[data-view]")) {
    if (nav.dataset.view === state.view) nav.setAttribute("aria-current", "page");
    else nav.removeAttribute("aria-current");
  }
  main.setAttribute("aria-busy", "true");
  try {
    let output;
    if (state.view === "library") {
      const build = state.build;
      const entry = state.entry;
      const [data, trace] = await Promise.all([
        request("/api/build", {build}, undefined, signal),
        request("/api/trace", {build, entry}, undefined, signal),
      ]);
      output = renderLibrary(state, data, trace, actions);
    } else if (state.view === "review") {
      const current = await request("/api/basket", {release}, undefined, signal);
      if (signal.aborted) return;
      state.current = current;
      output = renderReview(state.library, current, actions);
    } else {
      const data = await request("/api/history", {release}, undefined, signal);
      output = renderHistory(release, data.editions, actions);
    }
    if (!signal.aborted) {
      main.replaceChildren(output);
      main.dataset.view = state.view;
      main.dataset.release = release;
    }
  } catch (error) {
    if (!signal.aborted) report(error);
  } finally {
    if (!signal.aborted) main.removeAttribute("aria-busy");
  }
}

async function showDetail(selector, path, query, render) {
  detailRequest?.abort();
  detailRequest = new AbortController();
  const signal = detailRequest.signal;
  const target = document.querySelector(selector);
  if (!target) return;
  try {
    const value = await request(path, query, undefined, signal);
    if (signal.aborted || !target.isConnected) return;
    target.replaceChildren(render(value));
    target.scrollIntoView({block: "nearest"});
  } catch (error) {
    if (!signal.aborted) report(error);
  }
}

async function mutate(action) {
  if (state.busy) return;
  state.busy = true;
  document.querySelector(".shell").inert = true;
  releaseSelect.disabled = true;
  try {
    await action();
  } catch (error) {
    report(error);
  } finally {
    state.busy = false;
    document.querySelector(".shell").inert = false;
    releaseSelect.disabled = false;
  }
}

const actions = {
  build(key) {
    selectBuild(key);
    return navigate();
  },
  entry(key) {
    state.entry = key;
    return navigate();
  },
  async add(build, entry) {
    return mutate(async () => {
      const query = {release: state.release};
      const current = await request("/api/basket", query);
      const selection = [...current.basket.selection, {build, entry}];
      await request("/api/basket", query, {revision: current.basket.revision, selection});
      state.view = "review";
      await navigate();
      announce("已载入所选入口的预检结果");
    });
  },
  save(selection) {
    return mutate(async () => {
      const query = {release: state.release};
      const revision = state.current.basket.revision;
      await request("/api/basket", query, {revision, selection});
      await navigate();
      announce("工作篮已保存");
    });
  },
  submitCandidates(primary, backup) {
    return mutate(async () => {
      const query = {release: state.release};
      const current = await request("/api/basket", query);
      await request("/api/basket", query, {
        revision: current.basket.revision,
        candidates: [primary, backup],
      });
      state.view = "review";
      await navigate();
      const status = state.current?.decision?.status;
      if (status === "choice-required") {
        announce("两份候选均通过且内容不一致，请明确择定一份");
      } else if (status === "none-ready") {
        announce("两份候选均存在阻断项，不能拼成可发布包");
      } else if (status === "one-ready") {
        announce("仅一份候选可独立封包，可直接核准");
      } else {
        announce("两份候选预检完成");
      }
    });
  },
  seal() {
    return mutate(async () => {
      const {basket, plan} = state.current;
      const value = await request("/api/seal", {release: state.release}, {
        revision: basket.revision,
        stamp: plan.stamp,
      });
      await actions.openEdition(value.edition);
    });
  },
  sealCandidate(selector) {
    return mutate(async () => {
      const current = state.current;
      const candidate = current.candidates.find(row => row.id === selector)
        || current.candidates.find(row => row.candidateId === selector)
        || current.candidates[Number(selector)];
      if (!candidate) throw new Error("未找到要核准的候选：" + selector);
      if (!candidate.ready) throw new Error("该候选证据不齐，不能独立封包");
      const value = await request("/api/seal", {release: state.release}, {
        revision: current.basket.revision,
        stamp: candidate.plan.stamp,
        choice: candidate.id,
      });
      await actions.openEdition(value.edition);
    });
  },
  async openEdition(edition) {
    state.view = "history";
    await navigate();
    await actions.receipt(edition);
    announce("已封存版次 " + edition);
  },
  refresh: navigate,
  chunk(key) {
    const selector = "#chunk-detail";
    return showDetail(selector, "/api/chunk", {build: state.build, chunk: key}, data =>
      renderChunk(data, () => document.querySelector(selector)?.replaceChildren()),
    );
  },
  source(source) {
    const selector = "#source-detail";
    return showDetail(selector, "/api/source", {build: state.build, source}, data =>
      renderSource(data, {
        usage: actions.usage,
        close: () => document.querySelector(selector)?.replaceChildren(),
      }),
    );
  },
  compare(before, after) {
    return showDetail(
      "#history-detail",
      "/api/compare",
      {release: state.release, before, after},
      data => renderComparison(data, before, after),
    );
  },
  async usage(source, revision) {
    if (state.view !== "history") {
      state.view = "history";
      await navigate();
    }
    return showDetail(
      "#history-detail", "/api/usage", {release: state.release, source, revision},
      data => renderUsage(data, actions),
    );
  },
  receipt(edition) {
    return showDetail(
      "#history-detail", "/api/receipt", {release: state.release, edition},
      data => renderReceipt(edition, data, actions),
    );
  },
  audit(edition) {
    return showDetail(
      "#history-detail", "/api/audit", {release: state.release, edition},
      data => renderAudit(data, actions),
    );
  },
  footprint(edition) {
    return showDetail(
      "#history-detail", "/api/footprint", {release: state.release, edition},
      data => renderFootprint(data, edition, actions),
    );
  },
  reconcile(edition) {
    return showDetail(
      "#history-detail", "/api/reconcile", {release: state.release, edition},
      data => renderReconciliation(data, edition, actions),
    );
  },
};

async function start() {
  state.library = await request("/api/library");
  for (const item of state.library.releases) {
    releaseSelect.append(option(item.release, item.title));
  }
  state.release = releaseSelect.value;
  const matching = state.library.builds.find(build => build.release === state.release);
  selectBuild((matching || state.library.builds[0]).key);
  for (const nav of document.querySelectorAll("nav [data-view]")) {
    nav.onclick = () => {
      state.view = nav.dataset.view;
      return navigate();
    };
  }
  releaseSelect.onchange = () => {
    state.release = releaseSelect.value;
    const matchingBuild = state.library.builds.find(build => build.release === state.release);
    if (matchingBuild) selectBuild(matchingBuild.key);
    contractPanel();
    return navigate();
  };
  contractPanel();
  await navigate();
}

start().catch(error => {
  main.replaceChildren(empty("无法打开本地构建目录。"));
  report(error);
});
