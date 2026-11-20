/** 表格列设置 store：右上角 ⚙ 弹层与表格列宽拖拽共享的数据面。
 * 表格组件 setup 时 register 列定义（label / 必选 / 默认宽），弹层管显隐、
 * 表头拖拽管宽度；prefs 持久化 localStorage（aite.vue.tableCols.v1）。
 * 后续加列时在表格组件的 COLS 里标 required / 调 w 即可，弹层自动跟进。 */
import { reactive } from "vue";

export interface ColDef {
  key: string;
  label: string;
  /** 必选列：弹层开关禁用、toggle 忽略 */
  required?: boolean;
  /** 默认宽度 px（fixed 布局下的初始列宽；无持久值时兜底） */
  w: number;
  /** 不出拖拽手柄（如操作列） */
  noResize?: boolean;
  /** 右对齐列（如操作） */
  r?: boolean;
}

interface Prefs {
  visible: Record<string, boolean>;
  widths: Record<string, number>;
}

const LS_KEY = "aite.vue.tableCols.v1";
const MIN_W = 56;

function loadPrefs(): Record<string, Prefs> {
  try {
    const raw = localStorage.getItem(LS_KEY);
    if (!raw) return {};
    const parsed = JSON.parse(raw) as Record<string, Prefs>;
    return parsed && typeof parsed === "object" ? parsed : {};
  } catch {
    return {}; // RISK: 解析失败按无设置处理（localStorage 脏数据静默丢弃）
  }
}

const state = reactive({
  defs: {} as Record<string, ColDef[]>,
  labels: {} as Record<string, string>,
  prefs: loadPrefs(),
});

function prefsOf(tableId: string): Prefs {
  return state.prefs[tableId] || (state.prefs[tableId] = { visible: {}, widths: {} });
}

function persist(): void {
  try {
    localStorage.setItem(LS_KEY, JSON.stringify(state.prefs));
  } catch {
    /* RISK: 写不进（隐私模式等）只影响下次记忆，静默降级 */
  }
}

function colDef(tableId: string, key: string): ColDef | undefined {
  return state.defs[tableId]?.find((c) => c.key === key);
}

export const tableCols = {
  state,
  register(tableId: string, defs: ColDef[], label = "表格列"): void {
    state.defs[tableId] = defs;
    state.labels[tableId] = label;
  },
  unregister(tableId: string): void {
    delete state.defs[tableId];
    delete state.labels[tableId];
  },
  tables(): Array<{ id: string; label: string; defs: ColDef[] }> {
    return Object.keys(state.defs).map((id) => ({
      id,
      label: state.labels[id] ?? "表格列",
      defs: state.defs[id],
    }));
  },
  /** 默认全显示；用户关过才记 false */
  isOn(tableId: string, key: string): boolean {
    return state.prefs[tableId]?.visible?.[key] !== false;
  },
  toggle(tableId: string, key: string): void {
    const def = colDef(tableId, key);
    if (!def || def.required) return;
    prefsOf(tableId).visible[key] = !tableCols.isOn(tableId, key);
    persist();
  },
  widthOf(tableId: string, key: string): number {
    const w = state.prefs[tableId]?.widths?.[key];
    return w ?? colDef(tableId, key)?.w ?? 120;
  },
  /** 拖拽过程只写响应式状态（不落盘），mouseup 时由组件调 persist() */
  setWidth(tableId: string, key: string, px: number): void {
    const def = colDef(tableId, key);
    if (!def || def.noResize) return;
    prefsOf(tableId).widths[key] = Math.max(MIN_W, Math.round(px));
  },
  persist,
  reset(tableId: string): void {
    delete state.prefs[tableId];
    persist();
  },
};
