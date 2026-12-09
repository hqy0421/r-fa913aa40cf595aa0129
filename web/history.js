import {
  badge, button, bytes, code, creditTable, details, el, empty, endpoint,
  field, group, heading, listBox, metric, option, section, table,
} from "./ui.js";

function localTime(value) {
  const date = new Date(value);
  return new Intl.DateTimeFormat("zh-CN", {
    dateStyle: "short",
    timeStyle: "medium",
  }).format(date);
}

function packageLink(release, edition) {
  const link = el("a", "下载 ZIP", "secondary");
  link.href = endpoint("/api/package", {release, edition});
  link.download = release + "-" + edition + ".zip";
  return link;
}

function editionList(release, editions, actions) {
  const rows = editions.map(item => [
    button("版次 " + item.edition, () => actions.receipt(item.edition), "link"),
    localTime(item.created),
    item.selection.map(pick => pick.build + ":" + pick.entry).join("、"),
    bytes(item.bytes),
    packageLink(release, item.edition),
  ]);
  return table(
    ["封包版次", "封包时间", "选定入口", "收录体积", "包体"],
    rows,
    "尚无封包。工作篮预检通过后可合入第一版。",
  );
}

function comparisonPicker(editions, actions) {
  const panel = section("比较两版归属");
  if (editions.length < 2) {
    panel.append(empty("有两份封包后可比较文件内容、生产者和输入责任。"));
    return panel;
  }
  const left = el("select");
  const right = el("select");
  for (const item of editions) {
    left.append(option(item.edition, "版次 " + item.edition));
    right.append(option(item.edition, "版次 " + item.edition));
  }
  left.value = String(editions[1].edition);
  right.value = String(editions[0].edition);
  const run = button("查看差异", () => actions.compare(left.value, right.value));
  const update = () => {
    run.disabled = left.value === right.value;
  };
  left.onchange = update;
  right.onchange = update;
  panel.append(group("controls", field("比较基准", left), field("对照版次", right), run));
  return panel;
}

export function renderHistory(release, editions, actions) {
  const root = el("div");
  root.append(heading("发布留档", release));
  const panel = section("已封存的发布包");
  panel.append(editionList(release, editions, actions));
  root.append(panel, comparisonPicker(editions, actions));
  const detail = el("div");
  detail.id = "history-detail";
  root.append(detail);
  return root;
}

export function renderReceipt(edition, receipt, actions) {
  const root = section("版次 " + edition + " · 来源凭证");
  root.append(group(
    "metrics",
    metric("构建", Object.keys(receipt.builds).length),
    metric("收录文件", receipt.members.length),
    metric("产物体积", bytes(receipt.bytes)),
  ));
  root.append(details("发布合同指纹", code(receipt.contract)));
  root.append(group(
    "row",
    button("核对留档一致性", () => actions.audit(edition)),
    button("查看入口占用", () => actions.footprint(edition)),
    button("复查现场来源", () => actions.reconcile(edition)),
  ));
  for (const member of receipt.members) {
    const content = group("receipt-body");
    content.append(el("p", member.build + " / " + member.chunk));
    content.append(code(member.sha256), creditTable(member.credits));
    const distinct = new Map(member.credits.map(item => [item.path, item]));
    const links = [...distinct.values()].map(credit =>
      button(
        "查 " + credit.path + " 的历史",
        () => actions.usage(credit.path, credit.revision),
        "link",
      ),
    );
    content.append(group("row", ...links));
    root.append(details(member.path + " · " + bytes(member.bytes), content));
  }
  return root;
}

const changeNames = {
  added: "新增",
  removed: "移除",
  content: "字节变化",
  origin: "输入责任变化",
  producer: "生产块变化",
  roots: "消费入口变化",
  unchanged: "一致",
};

export function renderComparison(data, left, right) {
  const root = section("版次 " + left + " → " + right);
  const filtered = el("input");
  filtered.type = "checkbox";
  filtered.checked = true;
  const output = el("div");
  const update = () => {
    const visible = data.paths.filter(row =>
      !filtered.checked || !row.changes.includes("unchanged"),
    );
    output.replaceChildren(table(
      ["文件", "变化", "原责任方", "现责任方", "体积差 / B"],
      visible.map(row => [
        code(row.path),
        row.changes.map(key => changeNames[key]).join("、"),
        row.beforeOwners.join("、"),
        row.afterOwners.join("、"),
        row.delta,
      ]),
      "所选两版的文件和来源一致。",
    ));
  };
  filtered.onchange = update;
  root.append(group(
    "metrics",
    metric("收录体积差 / B", data.byteDelta),
    metric("新增入口", data.addedEntries.length),
    metric("移除入口", data.removedEntries.length),
  ));
  root.append(field("仅看变化文件", filtered), output);
  if (data.addedEntries.length) root.append(details("新增入口", listBox(data.addedEntries, "")));
  if (data.removedEntries.length) root.append(details("移除入口", listBox(data.removedEntries, "")));
  update();
  return root;
}

export function renderUsage(data, actions) {
  const root = section("已封包源文件反查");
  root.append(code(data.source));
  if (data.revision) root.append(el("p", data.revision, "hash"));
  root.append(table(
    ["版次", "包内成员", "责任方", "生产者", "模块"],
    data.uses.map(use => [
      button(String(use.edition), () => actions.receipt(use.edition), "link"),
      code(use.member),
      use.owner,
      use.producer + " / " + use.chunk,
      use.module,
    ]),
    "本发布的已封包中没有这条源文件记录。",
  ));
  return root;
}
