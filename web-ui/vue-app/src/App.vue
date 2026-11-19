<script setup lang="ts">
import { computed, onMounted, ref, watch } from "vue";
import type { DomainStats, Task, TaskDetail } from "./types";
import { getStats, getTaskDetail, listTasks } from "./api";
import TopNav from "./components/TopNav.vue";
import StatStrip from "./components/StatStrip.vue";
import FilterChips from "./components/FilterChips.vue";
import TaskTable from "./components/TaskTable.vue";
import PaginationBar from "./components/PaginationBar.vue";
import TaskDrawer from "./components/TaskDrawer.vue";

type Filter = "all" | Task["status"];
const PAGE_SIZE = 15;
const THEME_KEY = "aite_vue_theme";

const themes = ["ember", "violet", "paper"] as const;
const theme = ref<string>(localStorage.getItem(THEME_KEY) ?? "ember");
function applyTheme(t: string) {
  document.documentElement.dataset.theme = t;
  // RISK: 写浏览器本地偏好（localStorage），仅本机 UI 偏好持久化，无服务端影响
  localStorage.setItem(THEME_KEY, t);
}
applyTheme(theme.value);
watch(theme, applyTheme);

const stats = ref<DomainStats | null>(null);
const tasks = ref<Task[]>([]);
const filter = ref<Filter>("all");
const page = ref(1);
const selected = ref<TaskDetail | null>(null);

const counts = computed<Record<Filter, number>>(() => {
  const c: Record<Filter, number> = {
    all: tasks.value.length,
    running: 0,
    queued: 0,
    passed: 0,
    failed: 0,
    stopped: 0,
  };
  for (const t of tasks.value) c[t.status] += 1;
  return c;
});

const filtered = computed(() =>
  filter.value === "all" ? tasks.value : tasks.value.filter((t) => t.status === filter.value),
);
const pageItems = computed(() => {
  const start = (page.value - 1) * PAGE_SIZE;
  return filtered.value.slice(start, start + PAGE_SIZE);
});
watch(filter, () => {
  page.value = 1;
});

async function openDetail(t: Task) {
  selected.value = await getTaskDetail(t.id);
}

onMounted(async () => {
  const [s, ts] = await Promise.all([getStats(), listTasks()]);
  stats.value = s;
  tasks.value = ts;
});
</script>

<template>
  <TopNav v-model:theme="theme" :themes="[...themes]" />
  <div class="wrap">
    <header class="phead">
      <div>
        <h1>任务列表</h1>
        <div class="crumb">engine=<b>pytest</b> · 场景级 pass_rate · 阈值 auto=<b>1.0</b> 零容忍</div>
      </div>
      <div class="phead-r">
        <button class="btn">↻ 刷新</button>
        <button class="btn primary">＋ 新建任务</button>
      </div>
    </header>
    <StatStrip v-if="stats" :stats="stats" />
    <section class="card">
      <FilterChips v-model="filter" :counts="counts" />
      <TaskTable :tasks="pageItems" @open="openDetail" />
      <PaginationBar v-model:page="page" :total="filtered.length" :page-size="PAGE_SIZE" />
    </section>
  </div>
  <TaskDrawer v-if="selected" :detail="selected" @close="selected = null" />
</template>
