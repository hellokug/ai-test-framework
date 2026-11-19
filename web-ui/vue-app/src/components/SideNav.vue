<script setup lang="ts">
import { computed } from "vue";
import { useRoute, useRouter } from "vue-router";
import { COMMON_PAGES, DOMAINS, type NavPage } from "../nav-config";
import { navCounts } from "../stores/counts";

const route = useRoute();
const router = useRouter();

const domain = computed(() => DOMAINS.find((d) => route.path.startsWith(`/${d.key}/`)));
const isCommon = computed(() => route.path.startsWith("/common/"));
const pages = computed<NavPage[]>(() =>
  domain.value ? domain.value.pages : isCommon.value ? COMMON_PAGES : [],
);

function isActive(p: NavPage): boolean {
  // 任务详情路由不在导航内，落回所属域「任务列表」高亮
  if (p.id === "runs" && route.path.includes("/tasks/")) return true;
  return route.path === p.to || route.path.startsWith(p.to + "/");
}

function switchDomain(e: Event): void {
  const key = (e.target as HTMLSelectElement).value;
  const d = DOMAINS.find((x) => x.key === key);
  if (d) void router.push(d.entry);
}
</script>

<template>
  <aside v-if="pages.length" class="sidenav">
    <select v-if="domain" class="in sideselect" :value="domain.key" @change="switchDomain">
      <option v-for="d in DOMAINS" :key="d.key" :value="d.key">{{ d.label }}</option>
    </select>
    <div class="nav-label">{{ isCommon ? "公共资源" : domain?.label }}</div>
    <nav class="side">
      <router-link
        v-for="p in pages"
        :key="p.to"
        :to="p.to"
        class="side-link"
        :class="{ on: isActive(p) }"
      >
        {{ p.label }}
        <span v-if="p.countKey && navCounts[p.countKey] !== undefined" class="count">{{
          navCounts[p.countKey]
        }}</span>
      </router-link>
    </nav>
    <div class="side-foot"><span>aite · vue</span></div>
  </aside>
</template>
