<script setup lang="ts">
/** run 执行日志/产物面板（三域任务详情页共用）：work_dir 全产物统一文件名 tab
 * 切换（组序 logs→junit→results→root 定 tab 序，单文件不出 tab 栏），内容完全
 * 展开 + 按行分页（500 行/页，档位 200/500/1000/全部，复用 PaginationBar）。
 * 文件超 200KB 后端已留尾部并标注（标注行随首页展示）。keylines=true 时对
 * 「执行日志」组做关键行抽取（噪音大的精度/压测页开；功能页 pytest 日志本身
 * 即结论，全文直读）。空态文案区分 fail-fast（无任何产物）与旧版本运行。 */
import { computed, ref, watch } from "vue";
import type { RunLogs } from "../types";
import { extractKeyLines, stripAnsi } from "../utils/logLines";
import { pageSlice, totalPages } from "../composables/usePager";
import PaginationBar from "./PaginationBar.vue";
import EmptyState from "./EmptyState.vue";

const props = defineProps<{
  logs: RunLogs | null;
  /** 执行日志组启用关键行抽取（噪音大的引擎日志开） */
  keylines?: boolean;
}>();

const GROUP_ORDER = ["logs", "junit", "results", "root"];
/** 日志全文每页行数档位（「全部」=0 由 PaginationBar 固定附带） */
const PAGE_SIZES = [200, 500, 1000];

interface DisplayFile {
  name: string;
  path: string;
  size: number;
  group: string;
  /** 关键行抽取结果（未启用或无命中为 null → 模板显示提示） */
  key: string | null;
  /** 剥 ANSI 后的全文 */
  content: string;
}

const files = computed<DisplayFile[]>(() => {
  const rank = (g: string): number => {
    const i = GROUP_ORDER.indexOf(g);
    return i === -1 ? 99 : i;
  };
  return (props.logs?.items || [])
    .map((f) => {
      const group = f.group || "logs";
      const content = stripAnsi(f.content);
      const key = props.keylines && group === "logs" ? extractKeyLines(content) || null : null;
      return { name: f.name, path: f.path, size: f.size, group, key, content };
    })
    .sort((a, b) => rank(a.group) - rank(b.group) || a.group.localeCompare(b.group));
});

const activeIdx = ref(0);
const page = ref(1);
const pageSize = ref(500);

const active = computed(() => files.value[activeIdx.value]);
// RISK: 全文按行 split 的一次性内存峰值以单文件 200KB 尾部封顶为界，正常可控
const lines = computed(() => (active.value ? active.value.content.split(/\r\n|\r|\n/) : []));
const pages = computed(() => totalPages(lines.value.length, pageSize.value));
/** 页码越界收拢：运行中 5s 轮询日志增长/换轮变短时页码不打飞出合法范围 */
const safePage = computed(() => Math.min(page.value, pages.value));
const pageLines = computed(() => pageSlice(lines.value, safePage.value, pageSize.value));

function selectTab(i: number): void {
  if (i === activeIdx.value) return;
  activeIdx.value = i;
  page.value = 1;
}

/** 换轮/切 run（run_id 变化）时回到第一份文件第 1 页；同 run 轮询刷新不重置 */
watch(
  () => props.logs?.run_id,
  () => {
    activeIdx.value = 0;
    page.value = 1;
  },
);

const fmtSize = (n: number): string =>
  n < 1024 ? `${n} B` : n < 1048576 ? `${(n / 1024).toFixed(1)} KB` : `${(n / 1048576).toFixed(1)} MB`;
</script>

<template>
  <div style="padding: 10px 14px 14px">
    <template v-if="files.length">
      <nav v-if="files.length > 1" class="logtabs">
        <button
          v-for="(f, i) in files"
          :key="f.path"
          class="ltab"
          :class="{ on: i === activeIdx }"
          :title="`${f.path} · ${fmtSize(f.size)}`"
          @click="selectTab(i)"
        >
          {{ f.name }}
        </button>
      </nav>
      <template v-if="active">
        <div class="mono dim" style="font-size: 12px; margin: 4px 0 6px">
          {{ active.path }} · {{ fmtSize(active.size) }}
        </div>
        <pre v-if="active.key" class="dump mono">{{ active.key }}</pre>
        <EmptyState v-else-if="keylines && active.group === 'logs'" style="padding: 8px">未提取到关键行——下方全文可直接查看</EmptyState>
        <!-- RISK: 全文展开渲染经 pageLines 分页限量（全部档除外） -->
        <pre class="dump mono">{{ pageLines.join("\n") }}</pre>
        <PaginationBar
          :total="lines.length"
          :page="safePage"
          :page-size="pageSize"
          :sizes="PAGE_SIZES"
          unit="行"
          @update:page="page = $event"
          @update:page-size="pageSize = $event"
        />
      </template>
    </template>
    <EmptyState v-else>该轮无任何产物存档——通常 fail-fast 在场景启动前（原因见「执行错误」横幅）；旧版本运行无产物同理</EmptyState>
  </div>
</template>

<style scoped>
.logtabs { display: flex; flex-wrap: wrap; gap: 6px; margin-bottom: 8px; }
.ltab {
  font-family: inherit; font-size: 12px; cursor: pointer; color: var(--tx2);
  background: transparent; border: 1px solid var(--line); border-radius: 999px;
  padding: 3px 12px;
}
.ltab:hover { color: var(--tx); }
.ltab.on {
  color: var(--ac);
  border-color: color-mix(in srgb, var(--ac) 45%, transparent);
  background: color-mix(in srgb, var(--ac) 12%, transparent);
}
</style>
