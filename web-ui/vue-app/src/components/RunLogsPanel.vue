<script setup lang="ts">
/** run 执行日志/产物面板（三域任务详情页共用）：work_dir 全产物按 group 分节
 * 渲染（logs/junit/results/root/其余子目录名），文件超 200KB 后端已留尾部并标注。
 * keylines=true 时对「执行日志」组做关键行抽取 + 全文折叠（引擎日志噪音大的
 * 精度/压测页开；功能页 pytest 日志本身即结论，全文直读）。空态文案区分
 * fail-fast（无任何产物）与旧版本运行。 */
import { computed } from "vue";
import type { RunLogs } from "../types";
import { extractKeyLines, stripAnsi } from "../utils/logLines";

const props = defineProps<{
  logs: RunLogs | null;
  /** 执行日志组启用关键行抽取（噪音大的引擎日志开） */
  keylines?: boolean;
}>();

const GROUP_LABELS: Record<string, string> = {
  logs: "执行日志（引擎子进程输出）",
  junit: "junit 报告（评估留档）",
  results: "用例原始留痕（jsonl）",
  root: "运行状态/根目录产物",
};
const GROUP_ORDER = ["logs", "junit", "results", "root"];

interface DisplayFile {
  name: string;
  path: string;
  size: number;
  /** 关键行抽取结果（未启用或无命中为 null → 模板显示提示） */
  key: string | null;
  /** 剥 ANSI 后的全文 */
  content: string;
}

const groups = computed(() => {
  const byKey = new Map<string, DisplayFile[]>();
  for (const f of props.logs?.items || []) {
    const g = f.group || "logs";
    const content = stripAnsi(f.content);
    const key = props.keylines && g === "logs" ? extractKeyLines(content) || null : null;
    const file: DisplayFile = { name: f.name, path: f.path, size: f.size, key, content };
    const bucket = byKey.get(g);
    if (bucket) bucket.push(file);
    else byKey.set(g, [file]);
  }
  return [...byKey.entries()]
    .sort((a, b) => {
      const ia = GROUP_ORDER.indexOf(a[0]);
      const ib = GROUP_ORDER.indexOf(b[0]);
      return (ia === -1 ? 99 : ia) - (ib === -1 ? 99 : ib) || a[0].localeCompare(b[0]);
    })
    .map(([k, files]) => ({ key: k, label: GROUP_LABELS[k] || `${k}/ 产物`, files }));
});

const fmtSize = (n: number): string =>
  n < 1024 ? `${n} B` : n < 1048576 ? `${(n / 1024).toFixed(1)} KB` : `${(n / 1048576).toFixed(1)} MB`;
</script>

<template>
  <div style="padding: 10px 14px 14px">
    <template v-if="groups.length">
      <template v-for="g in groups" :key="g.key">
        <div class="sec-title">{{ g.label }}（{{ g.files.length }}）</div>
        <div v-for="f in g.files" :key="f.path" style="margin-bottom: 10px">
          <div class="mono dim" style="font-size: 12px; margin-bottom: 4px">{{ f.name }} · {{ fmtSize(f.size) }}</div>
          <pre v-if="f.key" class="dump mono">{{ f.key }}</pre>
          <div v-else-if="g.key === 'logs' && keylines && !f.key" class="empty" style="padding: 8px">
            未提取到关键行——展开下方全文查看
          </div>
          <details style="margin-top: 6px">
            <summary class="mono dim">全文（{{ fmtSize(f.size) }}）</summary>
            <pre class="dump mono">{{ f.content }}</pre>
          </details>
        </div>
      </template>
    </template>
    <div v-else class="empty">
      该轮无任何产物存档——通常 fail-fast 在场景启动前（原因见「执行错误」横幅）；旧版本运行无产物同理
    </div>
  </div>
</template>
