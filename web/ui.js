export function el(tag, text, className) {
  const node = document.createElement(tag);
  if (text !== undefined && text !== null) {
    node.textContent = String(text);
  }
  if (className) node.className = className;
  return node;
}

export function group(className, ...children) {
  const container = el("div", null, className);
  container.append(...children);
  return container;
}

export function button(caption, action, kind = "secondary") {
  const node = el("button", caption, kind);
  node.type = "button";
  node.addEventListener("click", action);
  return node;
}

export function option(value, caption) {
  const node = el("option", caption);
  node.value = value;
  return node;
}

export function field(caption, input) {
  const container = el("label", caption, "field");
  container.append(input);
  return container;
}

export function section(title) {
  const node = el("section", null, "panel");
  node.append(el("h2", title));
  return node;
}

export function heading(title, context) {
  return group("page-head", el("p", context, "context"), el("h1", title));
}

export function empty(text) {
  return el("p", text, "empty");
}

export function code(value) {
  return el("code", value);
}

export function bytes(size) {
  if (size < 1024) return size + " B";
  if (size < 1024 * 1024) return (size / 1024).toFixed(1) + " KiB";
  return (size / (1024 * 1024)).toFixed(1) + " MiB";
}

export function metric(label, value) {
  return group("metric", el("span", label), el("strong", value));
}

export function table(columns, rows, fallback) {
  if (!rows.length) return empty(fallback);
  const element = el("table");
  const head = element.createTHead().insertRow();
  for (const label of columns) {
    const cell = el("th", label);
    cell.scope = "col";
    head.append(cell);
  }
  const body = element.createTBody();
  for (const row of rows) {
    const tr = body.insertRow();
    for (const value of row) {
      const cell = tr.insertCell();
      if (value instanceof Node) {
        cell.append(value);
      } else {
        cell.textContent = String(value ?? "—");
      }
    }
  }
  return group("scroll", element);
}

export function listBox(items, fallback) {
  if (!items.length) return empty(fallback);
  const list = el("ul", null, "plain");
  for (const item of items) {
    const li = el("li");
    if (item instanceof Node) li.append(item);
    else li.textContent = item;
    list.append(li);
  }
  return list;
}

export function details(label, ...content) {
  const node = el("details");
  node.append(el("summary", label), ...content);
  return node;
}

export function badge(text, state = "") {
  return el("span", text, "badge " + state);
}

const reasons = {
  "missing-chunk": "依赖块缺失",
  "output-size": "产物长度有差异",
  "output-digest": "产物摘要有差异",
  "missing-output": "产物文件缺失",
  "entry-module": "入口模块与根块不符",
  "missing-export": "入口缺少声明的导出",
  "no-inputs": "模块缺少输入",
  "unlisted-input": "导出引用未列入模块输入",
  "source-revision": "源文件修订不符",
  "unknown-source": "缺少源文件记录",
  "unknown-module": "缺少模块记录",
  "build-release": "构建属于其他发布",
  "source-release": "源文件属于其他发布",
  "owner-outside-contract": "责任方未列入发布合同",
  "capacity": "超过发布容量",
  "output-collision": "两个生产者占用同一输出路径",
  "empty-selection": "尚未选择入口",
  "unknown-entry": "构建缺少指定入口",
};

export function findings(rows) {
  return table(
    ["判据", "对象", "证据"],
    rows.map(row => [reasons[row.code] || row.code, code(row.subject), code(row.detail)]),
    "当前检查未发现阻断项。",
  );
}

export function endpoint(path, parameters = {}) {
  const query = new URLSearchParams();
  for (const [key, value] of Object.entries(parameters)) {
    if (value !== null && value !== undefined) query.set(key, String(value));
  }
  const suffix = query.toString();
  return suffix ? path + "?" + suffix : path;
}

export class ApiFailure extends Error {
  constructor(status, detail, payload) {
    super(detail);
    this.status = status;
    this.payload = payload;
  }
}

export async function request(path, query = {}, payload, signal) {
  const settings = {signal, cache: "no-store"};
  if (payload !== undefined) {
    settings.method = "POST";
    settings.headers = {"Content-Type": "application/json"};
    settings.body = JSON.stringify(payload);
  }
  const response = await fetch(endpoint(path, query), settings);
  const value = await response.json();
  if (!response.ok) {
    throw new ApiFailure(response.status, value.detail || response.statusText, value);
  }
  return value;
}

export function creditTable(credits) {
  return table(
    ["源文件", "模块", "责任方", "所属发布", "修订"],
    credits.map(row => [
      code(row.path),
      row.module,
      row.owner,
      row.release,
      details(row.revision.slice(0, 10), code(row.revision)),
    ]),
    "没有可核对的来源记录。",
  );
}
