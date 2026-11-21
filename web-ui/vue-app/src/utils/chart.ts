/** ECharts 主题桥（对齐 v1 autoCharts 的 t.charts 口径）：颜色取当前主题 CSS 变量，
 * 主题切换由消费方负责联动——option 的 computed 里调用本函数（内部引用 theme ref
 * 触发依赖收集），切换后 option 重建、EChart 组件深度监听重绘。 */
import { theme } from "../stores/theme";

export interface ChartTheme {
  axis: string;
  line: string;
  tipBg: string;
  tipBorder: string;
  tipTx: string;
  /** 多系列取色环（趋势线/雷达/柱状共用） */
  palette: string[];
}

export function getChartTheme(): ChartTheme {
  void theme.value; // 依赖收集：主题切换 → 消费方 computed 重算
  const cs = getComputedStyle(document.documentElement);
  const v = (name: string, fb: string) => cs.getPropertyValue(name).trim() || fb;
  return {
    axis: v("--tx3", "#8a8f98"),
    line: v("--line", "#2a2d34"),
    tipBg: v("--bg1", "#16181d"),
    tipBorder: v("--line", "#2a2d34"),
    tipTx: v("--tx", "#e8eaf0"),
    palette: [
      v("--ac", "#f59e0b"),
      v("--ac2", "#38bdf8"),
      v("--ok", "#4ade80"),
      v("--warn", "#fbbf24"),
      "#a78bfa",
      "#f472b6",
      "#4ade80",
      "#fb923c",
    ],
  };
}

/** 通用坐标轴样式（v1 baseAxis 对应物） */
export function baseAxis(t: ChartTheme): Record<string, unknown> {
  return {
    axisLine: { lineStyle: { color: t.line } },
    axisLabel: { color: t.axis, fontSize: 11 },
    splitLine: { lineStyle: { color: t.line, opacity: 0.45 } },
  };
}

/** epoch 秒 → 本地时钟 HH:MM:SS（withDate 补 MM-DD 前缀）；压测时序绝对时间轴用 */
export function clockLabel(sec: number, withDate = false): string {
  const d = new Date(sec * 1000);
  const p = (n: number) => String(n).padStart(2, "0");
  return withDate
    ? `${p(d.getMonth() + 1)}-${p(d.getDate())} ${p(d.getHours())}:${p(d.getMinutes())}:${p(d.getSeconds())}`
    : `${p(d.getHours())}:${p(d.getMinutes())}:${p(d.getSeconds())}`;
}

/** 压测时序 x 轴类目标签：点带 ts（epoch 墙钟）→ 绝对时间点 HH:MM:SS（首尾跨
 * 自然日自动补 MM-DD 前缀）；无 ts 的旧产物 → 回退相对秒 "0s/35s/…"。 */
export function clockAxis(pts: { t: number; ts?: number | null }[]): string[] {
  const useEpoch = pts.some((p) => p.ts != null);
  if (!useEpoch) return pts.map((p) => `${Math.round(p.t)}s`);
  const first = pts[0]?.ts ?? null;
  const last = pts.at(-1)?.ts ?? null;
  const withDate = first != null && last != null
    && new Date(first * 1000).toDateString() !== new Date(last * 1000).toDateString();
  return pts.map((p) => clockLabel(p.ts ?? 0, withDate));
}

/** 通用 tooltip 样式 */
export function baseTooltip(t: ChartTheme): Record<string, unknown> {
  return {
    backgroundColor: t.tipBg,
    borderColor: t.tipBorder,
    textStyle: { color: t.tipTx, fontSize: 12 },
  };
}
