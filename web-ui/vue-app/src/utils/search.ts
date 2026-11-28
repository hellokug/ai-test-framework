/** 搜索过滤共享工具（FilterSearchBox 模板配套）：页面 filtered 统一写
 * `hit(vals.x, ...) && … && hit(kw, ...全字段)`，替换各页内联的拼串 contains。 */

/** FilterSearchBox 菜单筛选项描述 */
export interface FilterField {
  key: string;
  label: string;
  /** token 值输入框 placeholder（缺省「按{label}…」） */
  ph?: string;
}

/** 小写归一（trim + toLowerCase） */
export const norm = (v: string | null | undefined): string => (v ?? "").trim().toLowerCase();

/** 单条件命中：条件值为空串/undefined 视为未启用直接放行；否则 hay 任一字段
 * contains 即命中。hay 元素可为任意值（内部 String() 归一，undefined→""）。 */
export const hit = (v: string | null | undefined, ...hay: unknown[]): boolean => {
  const n = norm(v);
  return n === "" || hay.some((h) => norm(String(h ?? "")).includes(n));
};
