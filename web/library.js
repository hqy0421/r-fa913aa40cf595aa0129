import {
  badge, button, bytes, code, creditTable, details, el, empty, field,
  findings, group, heading, listBox, metric, option, section, table,
} from "./ui.js";

function entryMenu(overview, current, actions) {
  const select = el("select");
  select.id = "trace-entry";
  for (const entry of overview.entries) {
    select.append(option(entry.key, entry.title));
  }
  select.value = current;
  select.onchange = () => actions.entry(select.value);
  return field("追溯入口", select);
}

function buildMenu(builds, build, actions) {
  const select = el("select");
  select.id = "build";
  for (const item of builds) {
    select.append(option(item.key, item.title + " / " + item.release));
  }
  select.value = build;
  select.onchange = () => actions.build(select.value);
  return field("构建", select);
}

function overviewCard(overview) {
  return group(
    "metrics",
    metric("输出块", overview.chunkCount),
    metric("输入模块", overview.moduleCount),
    metric("登记源文件", overview.sourceCount),
    metric("实际输出", bytes(overview.outputBytes)),
  );
}

function moduleList(modules) {
  return table(
    ["模块", "所在块", "导出名称", "被哪些入口收录"],
    modules.map(row => [
      code(row.module),
      row.chunks.join("、"),
      row.exports.join("、"),
      row.entries.join("、"),
    ]),
    "没有模块。",
  );
}

function usageTable(rows) {
  return table(
    ["块", "直接入口", "反向依赖", "所有消费入口"],
    rows.map(row => [
      code(row.chunk),
      row.direct.join("、") || "—",
      row.parents.join("、") || "—",
      row.entries.join("、") || "未使用",
    ]),
    "没有依赖边。",
  );
}

function sourceTable(rows, actions) {
  const wrapper = section("源文件反查");
  const search = el("input");
  search.type = "search";
  search.placeholder = "路径或责任方";
  const body = el("div");
  const update = () => {
    const needle = search.value.trim().toLowerCase();
    const visible = rows.filter(row =>
      (row.path + " " + row.owner).toLowerCase().includes(needle),
    );
    body.replaceChildren(table(
      ["源文件", "责任方", "影响入口", "历史使用"],
      visible.map(row => [
        button(row.path, () => actions.source(row.path), "link"),
        row.owner,
        row.entries.join("、") || "未使用",
        button("查此修订", () => actions.usage(row.path, row.revision)),
      ]),
      needle ? "没有匹配的源文件。" : "没有登记源文件。",
    ));
  };
  search.addEventListener("input", update);
  update();
  const detail = el("div");
  detail.id = "source-detail";
  wrapper.append(field("筛选源文件", search), body, detail);
  return wrapper;
}

function routeTable(trace, actions) {
  return table(
    ["块", "最短引用链", "声明大小", "输出文件"],
    trace.graph.map(item => [
      button(item.chunk, () => actions.chunk(item.chunk), "link"),
      item.route.join(" → "),
      bytes(item.bytes),
      code(item.file),
    ]),
    "入口没有可达输出。",
  );
}

function exportTable(chunk) {
  return table(
    ["模块", "导出", "指向源文件", "修订"],
    chunk.exports.map(item => [
      code(item.module),
      code(item.name),
      code(item.path),
      item.revision.slice(0, 12),
    ]),
    "此块没有具名导出。",
  );
}

function tracePanel(trace, actions) {
  const panel = section("入口溯源");
  const status = trace.findings.length
    ? badge(trace.findings.length + " 项证据异常", "warn")
    : badge("来源可核对", "good");
  panel.append(group(
    "row",
    code(trace.entry),
    status,
    el("span", trace.sourceCount + " 个源文件 · " + trace.owners.join("、")),
  ));
  panel.append(routeTable(trace, actions));
  if (trace.findings.length) panel.append(findings(trace.findings));
  const records = trace.chunks.map(chunk => details(
    chunk.chunk + " · " + chunk.credits.length + " 条来源",
    creditTable(chunk.credits),
    exportTable(chunk),
  ));
  panel.append(...records);
  return panel;
}

export function renderChunk(value, close) {
  const panel = section("块证据");
  panel.append(group("row", code(value.path), button("关闭", close)));
  panel.append(group(
    "metrics",
    metric("声明长度", bytes(value.expectedBytes)),
    metric("文件长度", value.actualBytes === null ? "缺失" : bytes(value.actualBytes)),
    metric("影响入口", value.entries.length),
  ));
  panel.append(el("h3", "构建摘要"), code(value.expectedDigest));
  panel.append(el("h3", "上游引用"), listBox(value.parents, "此块没有上游引用。"));
  panel.append(el("h3", "下游依赖"), listBox(value.needs, "此块没有下游依赖。"));
  panel.append(el("h3", "来源记录"), creditTable(value.attribution.credits));
  panel.append(exportTable(value.attribution));
  if (value.attribution.findings.length) {
    panel.append(findings(value.attribution.findings));
  }
  return panel;
}

export function renderLibrary(context, buildData, trace, actions) {
  const {overview, sources, modules} = buildData;
  const root = el("div");
  const record = context.library.builds.find(row => row.key === overview.build);
  root.append(heading("构建档案", record.caption));
  root.append(group(
    "controls",
    buildMenu(context.library.builds, overview.build, actions),
    entryMenu(overview, trace.entry, actions),
    button("选入工作篮", () => actions.add(overview.build, trace.entry), "primary"),
  ));
  root.append(overviewCard(overview));
  root.append(tracePanel(trace, actions));
  const location = el("div");
  location.id = "chunk-detail";
  root.append(location);
  const inventory = section("构建清单");
  inventory.append(
    details("模块及其消费入口", moduleList(modules)),
    details("引用与共享关系", usageTable(overview.usage)),
    details("构建证据指纹", code(overview.stamp)),
  );
  if (overview.findings.length) {
    inventory.append(details("全构建异常", findings(overview.findings)));
  }
  root.append(inventory, sourceTable(sources, actions));
  return root;
}
