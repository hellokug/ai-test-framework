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

/** 通用 tooltip 样式 */
export function baseTooltip(t: ChartTheme): Record<string, unknown> {
  return {
    backgroundColor: t.tipBg,
    borderColor: t.tipBorder,
    textStyle: { color: t.tipTx, fontSize: 12 },
  };
}
