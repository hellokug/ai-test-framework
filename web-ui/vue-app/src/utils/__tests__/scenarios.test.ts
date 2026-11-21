/** 空壳场景判定纯函数测试（与引擎 pytest_adapter._available_scenarios 口径对齐）。 */
import { describe, expect, it } from "vitest";
import { isEmptyShell, shellScenesIn } from "../scenarios";
import type { Scenario } from "../../types";

describe("isEmptyShell", () => {
  it("jsonl 形态 0 用例 = 空壳（新建场景未录脚本）", () => {
    expect(isEmptyShell({ cases: 0, forms: "jsonl" })).toBe(true);
  });
  it("手写 test_*.py 场景（script 形态）不算空壳——caseMap 空但引擎可跑", () => {
    expect(isEmptyShell({ cases: 0, forms: "script" })).toBe(false);
  });
  it("有用例的 jsonl 场景不是空壳；字段缺失（旧后端）按可跑处理", () => {
    expect(isEmptyShell({ cases: 3, forms: "jsonl" })).toBe(false);
    expect(isEmptyShell({})).toBe(false);
  });
});

describe("shellScenesIn", () => {
  const scenarios: Scenario[] = [
    { id: "ok", display_name: "有例", cases: 2, forms: "jsonl" },
    { id: "shell", display_name: "空壳", cases: 0, forms: "jsonl" },
    { id: "hand", display_name: "手写", cases: 0, forms: "script" },
  ];
  it("只挑出 datasets 里的空壳场景；未知 id（自定义目录场景）不误报", () => {
    expect(shellScenesIn(["ok", "shell", "hand", "custom-x"], scenarios)).toEqual(["shell"]);
  });
  it("空 datasets / 空场景列表 → 空", () => {
    expect(shellScenesIn([], scenarios)).toEqual([]);
    expect(shellScenesIn(["shell"], [])).toEqual([]);
  });
});
