<script setup lang="ts">
/** 可靠性实验详情（对齐 v1 reliability3 detail 页，纯 mock 演示）：
 * RTO 统计 + 事件时间线 + 探针摘要 + 配置快照。 */
import { useRoute, useRouter } from "vue-router";
import PageHead from "../components/PageHead.vue";

const route = useRoute();
const router = useRouter();
const id = String(route.params.id || "");

const events = [
  { when: "00:00", cls: "warn", text: "注入生效：latency +200ms" },
  { when: "00:03", cls: "bad", text: "探针失败：P0 请求超时" },
  { when: "00:12", cls: "bad", text: "探针失败：P0 请求超时（第 3 次）" },
  { when: "00:31", cls: "ok", text: "恢复完成，探针首个 pass（RTO 31s）" },
  { when: "02:00", cls: "", text: "post_window 补测 10 探针全部通过，观测结束" },
];
</script>

<template>
  <div class="wrap">
    <PageHead crumb="mock 演示页 · RTO = last_fail → 恢复后首个 pass（±探针间隔）">
      <template #title>实验详情 · {{ id }}</template>
      <template #right><button class="btn" @click="router.push('/reliability/runs')">← 任务列表</button></template>
    </PageHead>
    <section class="stats">
      <div class="stat s-ac"><div class="lab">RTO</div><div class="val num">31s</div><div class="foot"><span>恢复时间目标（mock）</span></div></div>
      <div class="stat s-bad"><div class="lab">失败探针</div><div class="val num">7</div><div class="foot"><span>注入窗口内</span></div></div>
      <div class="stat s-ok"><div class="lab">成功率</div><div class="val num">71%</div><div class="foot"><span>观测窗口全程</span></div></div>
      <div class="stat s-run"><div class="lab">持续</div><div class="val num">2m</div><div class="foot"><span>含 post_window 补测</span></div></div>
    </section>
    <div class="grid2" style="align-items: start">
      <section class="card" style="margin-bottom: 0">
        <div class="card-head"><h3>事件时间线</h3><span class="sub">注入/生效/恢复时间戳（run details.chaos_events）</span></div>
        <div class="timeline">
          <div v-for="(e, i) in events" :key="i" class="tl-item">
            <span class="tl-dot" :class="e.cls || undefined"></span>
            <span class="tl-when">{{ e.when }}</span>
            <span style="flex: 1">{{ e.text }}</span>
          </div>
        </div>
      </section>
      <section class="card" style="margin-bottom: 0">
        <div class="card-head"><h3>配置快照</h3></div>
        <div class="kv" style="padding: 12px 16px">
          <span class="k">实验对象</span><span class="v mono">node-gpu-01 / vllm-server</span>
          <span class="k">注入武器</span><span class="v mono">toxiproxy latency +200ms</span>
          <span class="k">探针</span><span class="v mono">POST /v1/chat/completions · 5s</span>
          <span class="k">背景流量</span><span class="v mono">2 req/s</span>
        </div>
      </section>
    </div>
  </div>
</template>
