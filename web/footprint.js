import {button, bytes, code, details, el, group, metric, section, table} from "./ui.js";

function account(size) {
  return bytes(size.bytes) + " / " + size.members + " 文件";
}

function entryRows(entries) {
  return entries.map(row => [
    code(row.entry),
    bytes(row.totalBytes),
    account(row.exclusive),
    account(row.shared),
    row.responsibilities.map(item => item.owner + " (" + item.members + ")").join("、"),
  ]);
}

function sharing(value) {
  const panel = el("div");
  panel.append(table(
    ["包内路径", "实际体积", "共同消费入口", "来源责任"],
    value.paths.map(row => [
      code(row.path),
      bytes(row.bytes),
      row.roots.join("、"),
      row.owners.join("、"),
    ]),
    "没有被多个入口消费的文件。",
  ));
  if (value.pairs.length) {
    panel.append(details("两入口共同收录", table(
      ["入口一", "入口二", "共同字节", "共同文件"],
      value.pairs.map(row => [code(row.first), code(row.second), bytes(row.bytes), row.members]),
      "",
    )));
  }
  return panel;
}

export function renderFootprint(value, edition, actions) {
  const panel = section("版次 " + edition + " · 入口收录占用");
  panel.append(group(
    "metrics",
    metric("已封包字节", account(value.overall)),
    metric("共享字节", account(value.shared)),
    metric("入口", value.entries.length),
  ));
  panel.append(table(
    ["入口", "可达体积", "独占输出", "共享输出", "责任方与文件数"],
    entryRows(value.entries),
    "此版次没有入口。",
  ));
  panel.append(el("h3", "共享输出明细"), sharing(value));
  panel.append(button("返回来源凭证", () => actions.receipt(edition)));
  return panel;
}
