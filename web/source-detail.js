import {
  badge, button, code, details, el, empty, group, metric, section, table,
} from "./ui.js";

function revision(value, expected) {
  const display = details(value.slice(0, 12), code(value));
  if (value !== expected) display.append(badge("修订不符", "warn"));
  return display;
}

function inputRows(value) {
  return value.modules.flatMap(row =>
    row.references.map(reference => [
      code(row.module),
      revision(reference, value.revision),
      row.chunks.join("、") || "未输出",
      row.entries.join("、") || "未收录",
    ]),
  );
}

function exportRows(value) {
  return value.modules.flatMap(row =>
    row.exports.map(item => [
      code(row.module),
      code(item.name),
      revision(item.revision, value.revision),
    ]),
  );
}

export function renderSource(value, actions) {
  const panel = section("源文件证据");
  panel.append(group(
    "row",
    code(value.path),
    badge(value.owner),
    badge(value.release),
    button("查已封包使用", () => actions.usage(value.path, value.revision)),
    button("关闭", actions.close),
  ));
  panel.append(el("h3", "登记修订"), code(value.revision));
  const counts = value.counts;
  panel.append(el("h3", "构建内引用"));
  panel.append(group(
    "metrics",
    metric("输入引用", counts.input),
    metric("导出引用", counts.export),
    metric("修订不一致", counts.differentRevision),
    metric("关联入口", value.entries.length),
  ));
  if (value.entries.length) {
    panel.append(el("p", value.entries.join("、"), "muted"));
  } else {
    panel.append(empty("此文件未关联可发布入口。"));
  }
  panel.append(table(
    ["模块", "输入修订", "输出块", "消费入口"],
    inputRows(value),
    "没有模块声明使用此输入。",
  ));
  panel.append(table(
    ["模块", "导出名", "引用修订"],
    exportRows(value),
    "没有导出声明引用此路径。",
  ));
  return panel;
}
