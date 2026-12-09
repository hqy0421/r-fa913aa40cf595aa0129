import {
  badge, button, code, details, el, findings, group, metric, section, table,
} from "./ui.js";

const statusNames = {
  "build-unavailable": "构建不在现场",
  "chunk-unavailable": "块已不存在",
  "position-changed": "输出位置已变化",
  "evidence-gap": "当前证据有缺口",
  "content-changed": "产物字节变化",
  "origin-changed": "来源责任变化",
  matched: "当前证据一致",
};

function compareHashes(row) {
  return details(
    row.oldChecksum.slice(0, 12) + " → " + (row.newChecksum?.slice(0, 12) || "缺失"),
    group("row", el("span", "封存"), code(row.oldChecksum)),
    group("row", el("span", "现场"), code(row.newChecksum || "无可核对字节")),
  );
}

function sourceChanges(value) {
  return table(
    ["变化", "模块", "原始路径", "责任", "修订"],
    value.map(item => [
      item.action === "added" ? "新增" : "退出",
      item.module,
      code(item.source),
      item.owner,
      details(item.revision.slice(0, 12), code(item.revision)),
    ]),
    "责任记录与封存版相同。",
  );
}

function buildRows(data) {
  return data.builds.map(row => {
    let summary = "现场已变化";
    if (row.currentStamp === row.sealedStamp) summary = "指纹一致";
    if (row.error) summary = row.error;
    return [
      code(row.build),
      summary,
      details("查看指纹", code(row.sealedStamp), code(row.currentStamp || "无")),
    ];
  });
}

export function renderReconciliation(data, edition, actions) {
  const panel = section("版次 " + edition + " · 现场来源复查");
  const match = data.fullyMatched;
  panel.append(group(
    "row",
    badge(match ? "成员证据一致" : "有成员已发生变化", match ? "good" : "warn"),
    button("返回来源凭证", () => actions.receipt(edition)),
  ));
  panel.append(group("metrics", ...Object.entries(data.counts).map(
    ([key, count]) => metric(statusNames[key] || key, count),
  )));
  panel.append(table(
    ["旧版构建", "当前指纹", "构建对比"], buildRows(data), "没有构建记录。",
  ));
  for (const row of data.members) {
    const caption = row.path + " · " + statusNames[row.status];
    const content = group("receipt-body", el("p", row.build + " / " + row.chunk));
    if (row.detail) content.append(el("p", row.detail));
    content.append(compareHashes(row));
    if (row.findings.length) content.append(findings(row.findings));
    if (row.sourceChanges.length) content.append(sourceChanges(row.sourceChanges));
    const disclosure = details(caption, content);
    disclosure.open = row.status !== "matched";
    panel.append(disclosure);
  }
  return panel;
}
