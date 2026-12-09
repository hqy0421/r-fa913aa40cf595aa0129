import {badge, button, code, group, metric, section, table} from "./ui.js";

const names = {
  "missing-member-record": "缺少成员索引",
  "extra-member-record": "多余成员索引",
  "member-record-mismatch": "成员索引有差异",
  "missing-credit-record": "缺少来源索引",
  "extra-credit-record": "多余来源索引",
  "package-evidence": "ZIP 校验失败",
};

export function renderAudit(data, actions) {
  const panel = section("版次 " + data.edition + " · 留档一致性");
  panel.append(group(
    "row",
    badge(
      data.consistent ? "包体、回执和索引一致" : "发现留档差异",
      data.consistent ? "good" : "warn",
    ),
    button("返回来源凭证", () => actions.receipt(data.edition)),
  ));
  panel.append(code(data.archiveSha));
  panel.append(group(
    "metrics",
    metric("回执成员", data.archiveMembers),
    metric("索引成员", data.indexedMembers),
    metric("回执来源", data.archiveCredits),
    metric("索引来源", data.indexedCredits),
  ));
  panel.append(table(
    ["证据差异", "成员", "来源", "记录内容"],
    data.findings.map(item => [
      names[item.code] || item.code,
      item.path ? code(item.path) : "—",
      item.source ? code(item.source) : "—",
      item.detail || [item.owner, item.release, item.revision].filter(Boolean).join(" / "),
    ]),
    "所选版次的留档记录可核对。",
  ));
  return panel;
}
