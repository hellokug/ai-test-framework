/** 时间/时长格式化（移植 v1 assets/live2.js）：后端时间统一 UTC aware ISO，
 * 必须 parse 后按浏览器本地时区渲染（裸切片拿到的是 UTC 数字，本地看差 8 小时）。 */

export function shortTime(iso?: string | null): string {
  if (!iso) return "";
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return String(iso).slice(5, 16).replace("T", " ");
  const p = (n: number) => String(n).padStart(2, "0");
  return `${p(d.getMonth() + 1)}-${p(d.getDate())} ${p(d.getHours())}:${p(d.getMinutes())}`;
}

/** 完整到秒的本地时间（执行历史轮级起止） */
export function fullTime(iso?: string | null): string {
  if (!iso) return "—";
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return String(iso);
  const p = (n: number) => String(n).padStart(2, "0");
  return `${d.getFullYear()}-${p(d.getMonth() + 1)}-${p(d.getDate())} ${p(d.getHours())}:${p(d.getMinutes())}:${p(d.getSeconds())}`;
}

export function fmtDur(s: number | null | undefined): string {
  if (s == null) return "—";
  return s >= 3600
    ? `${(s / 3600).toFixed(1)} 小时`
    : s >= 60
      ? `${Math.round(s / 60)} 分钟`
      : `${Math.round(s)} 秒`;
}

/** 执行历史单轮耗时 */
export function roundDur(r?: { started_at?: string; finished_at?: string } | null): string | null {
  return r?.started_at && r?.finished_at
    ? fmtDur((new Date(r.finished_at).getTime() - new Date(r.started_at).getTime()) / 1000)
    : null;
}

/** 同日 HH:MM→HH:MM；跨日 HH:MM→MM-DD HH:MM；未收口只显示开始 */
export function roundSpan(a?: string | null, b?: string | null): string {
  if (!a) return "—";
  const s = shortTime(a);
  const e = b ? shortTime(b) : "";
  return !e
    ? s
    : s.slice(0, 5) === e.slice(0, 5)
      ? `${s.slice(6)}→${e.slice(6)}`
      : `${s.slice(6)}→${e}`;
}

/** 0-1 比率 → 百分比文本；null 显示 — */
export function pct(v: number | null | undefined, digits = 1): string {
  if (v == null) return "—";
  return `${(v * 100).toFixed(digits).replace(/\.0$/, "")}%`;
}

export function shortId(id: string): string {
  return id.slice(0, 8);
}

/** 数值显示：非整数保留 1 位小数（40860.89399998309 → 40860.9），整数原样；
 * null/undefined → null（调用方模板兜底 —） */
export function fmtNum(v: number | null | undefined): string | null {
  if (v == null) return null;
  return Number.isInteger(v) ? String(v) : v.toFixed(1);
}
