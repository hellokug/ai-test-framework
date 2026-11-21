/** 场景可跑性判定（前端侧；与引擎 pytest_adapter._available_scenarios 口径对齐）。
 *
 * 空壳场景 = 资产层「新建场景」只写 manifest.json、还没录入脚本（派生
 * cases.jsonl 缺失/0 行）→ pytest 引擎不可跑（要求 cases.jsonl 或 test_*.py）。
 * 手写 test_*.py 场景（forms="script"、caseMap 空）引擎可跑，不算空壳——
 * 单看「caseMap 空」会误伤手写场景，必须看后端 summary 的 forms+cases。 */
import type { Scenario } from "../types";

/** jsonl 形态且派生用例为 0 → 引擎不可跑（选了必炸「功能场景不可跑」） */
export function isEmptyShell(s: Pick<Scenario, "cases" | "forms">): boolean {
  return s.forms === "jsonl" && s.cases === 0;
}

/** datasets 中的空壳场景 id 清单（编辑/复制态提交前校验用）。 */
export function shellScenesIn(datasets: string[], scenarios: Scenario[]): string[] {
  const byId = new Map(scenarios.map((s) => [s.id, s]));
  return datasets.filter((d) => {
    const s = byId.get(d);
    return !!s && isEmptyShell(s);
  });
}
