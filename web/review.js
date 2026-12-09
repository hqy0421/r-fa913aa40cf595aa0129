import {
  badge, button, bytes, code, creditTable, details, el, empty, field,
  findings, group, heading, metric, section, table,
} from "./ui.js";

function pickKey(pick) {
  return pick.build + ":" + pick.entry;
}

function pickMap(selection) {
  return new Map(selection.map(item => [pickKey(item), item]));
}

function selectedRows(library, selection) {
  const selected = pickMap(selection);
  const rows = [];
  for (const build of library.builds) {
    for (const entry of build.entries) {
      const pick = {build: build.key, entry: entry.key};
      rows.push({
        pick,
        key: pickKey(pick),
        title: entry.title,
        build: build.title,
        release: build.release,
        checked: selected.has(pickKey(pick)),
      });
    }
  }
  return rows;
}

function editor(library, basket, actions) {
  const panel = section("选择构建入口");
  const selected = pickMap(basket.selection);
  const original = new Set(selected.keys());
  const save = button("保存选择并预检", () => actions.save([...selected.values()]), "primary");
  save.id = "save";
  const hint = el("span", null, "muted");
  const refresh = () => {
    const same = original.size === selected.size &&
      [...original].every(key => selected.has(key));
    save.disabled = same;
    hint.textContent = same ? "与已保存选择一致" : "已选 " + selected.size + " 个入口，等待预检";
    actions.dirty(!same);
  };
  const rows = selectedRows(library, basket.selection).map(record => {
    const box = el("input");
    box.type = "checkbox";
    box.checked = record.checked;
    box.dataset.pick = record.key;
    box.setAttribute("aria-label", record.build + " " + record.title);
    box.onchange = () => {
      if (box.checked) selected.set(record.key, record.pick);
      else selected.delete(record.key);
      refresh();
    };
    return [box, record.title, record.build, code(record.release)];
  });
  panel.append(table(["收录", "入口", "构建", "发布"], rows, "没有可选入口。"));
  panel.append(group("row", save, hint));
  refresh();
  return panel;
}

function memberPanel(plan) {
  const panel = section("预计收录");
  panel.append(table(
    ["包内路径", "提供方", "大小", "消费入口"],
    plan.members.map(member => [
      code(member.path),
      member.build + " / " + member.chunk,
      bytes(member.bytes),
      member.roots.map(pickKey).join("、"),
    ]),
    "当前工作篮为空。",
  ));
  for (const member of plan.members) {
    panel.append(details(
      member.path + " · 来源凭据",
      code(member.sha256),
      creditTable(member.credits),
    ));
  }
  return panel;
}

function verdict(plan, basket, actions) {
  const panel = section("发布预检");
  const label = plan.ready ? "可以合入" : "暂缓合入";
  const state = badge(label, plan.ready ? "good" : "warn");
  state.id = "verdict";
  panel.append(group(
    "row",
    state,
    el("span", "工作篮修订 " + basket.revision, "muted"),
  ));
  panel.append(group(
    "metrics",
    metric("去重后文件", plan.members.length),
    metric("实际占用", bytes(plan.bytes)),
    metric("合同容量", bytes(plan.capacity)),
  ));
  if (plan.findings.length) panel.append(findings(plan.findings));
  const seal = button("合入发布包", actions.seal, "primary");
  seal.id = "seal";
  seal.disabled = !plan.ready;
  panel.append(group("row", seal, button("重新读取证据", actions.refresh)));
  if (Object.keys(plan.builds).length) {
    const evidence = table(
      ["构建", "证据指纹"],
      Object.entries(plan.builds).map(([build, stamp]) => [code(build), code(stamp)]),
      "",
    );
    panel.append(details("本次预检绑定的构建", evidence));
  }
  return panel;
}

export function renderReview(library, current, actions) {
  const root = el("div");
  const {basket, plan} = current;
  const decision = verdict(plan, basket, actions);
  const seal = decision.querySelector("#seal");
  const selection = editor(library, basket, {
    ...actions,
    dirty(changed) {
      seal.disabled = !plan.ready || changed;
      seal.title = changed ? "请先保存修改的入口" : "";
    },
  });
  root.append(heading("合入工作篮", basket.release));
  root.append(selection, decision, memberPanel(plan));
  return root;
}
