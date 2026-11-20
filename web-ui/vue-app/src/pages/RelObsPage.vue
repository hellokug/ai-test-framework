<script setup lang="ts">
/** 故障观测页（对齐 v1 reliability3 observe 页，纯 mock 演示）：编排表单三段
 * （实验对象树/注入武器/探针+背景流量）+ 右侧结果（RTO 统计 + 事件时间线 + 判定统计）。
 * 后端 /chaos/* 端点真接线为后续任务（owner 2026-11-20 确认照 v1 mock 对齐）。 */
import { ref } from "vue";
import { toast } from "../stores/toast";

const form = ref({
  target: "node-gpu-01 / vllm-server",
  weapon: "latency +200ms（网络注入）",
  probe: "POST /v1/chat/completions · 5s 间隔",
  traffic: "背景流量 2 req/s",
  duration: "120",
});
const launched = ref(false);

const events = [
  { when: "00:00", cls: "warn", text: "注入生效：latency +200ms（toxiproxy verify 通过）" },
  { when: "00:03", cls: "bad", text: "探针失败：P0 请求超时（>5s）" },
  { when: "00:31", cls: "ok", text: "恢复完成，探针首个 pass（RTO ≈ 31s）" },
  { when: "02:00", cls: "", text: "观测窗口结束，事件时间线与探针序列落 run details" },
];

function launch(): void {
  launched.value = true;
  toast("已发起观测实验（mock：结果为演示数据）");
}
</script>

<template>
  <div class="wrap">
    <header class="phead">
      <div>
        <h1>故障观测</h1>
        <div class="crumb">mock 演示页（对齐 v1 静态稿口径）· 注入 → 探针打点 → RTO 判定 · /chaos/* 真接线为后续任务</div>
      </div>
    </header>
    <div class="grid2" style="align-items: start">
      <section class="card" style="margin-bottom: 0">
        <div class="form-sec" style="margin-bottom: 0">
          <div class="sec-head"><span class="sec-num">1</span><b>实验对象</b></div>
          <div class="p-row">
            <span class="p-label">目标</span>
            <input v-model="form.target" class="in mono" style="max-width: 340px" />
          </div>
          <div class="sec-head" style="margin-top: 14px"><span class="sec-num">2</span><b>注入武器</b></div>
          <div class="p-row">
            <span class="p-label">故障</span>
            <input v-model="form.weapon" class="in mono" style="max-width: 340px" />
          </div>
          <div class="sec-head" style="margin-top: 14px"><span class="sec-num">3</span><b>探针与背景流量</b></div>
          <div class="p-row">
            <span class="p-label">探针</span>
            <input v-model="form.probe" class="in mono" style="max-width: 340px" />
          </div>
          <div class="p-row">
            <span class="p-label">背景流量</span>
            <input v-model="form.traffic" class="in" style="max-width: 340px" />
          </div>
          <div class="p-row">
            <span class="p-label">观测窗口</span>
            <div class="keyrow">
              <input v-model="form.duration" class="in" style="width: 110px" />
              <span class="faint">秒（≤600）</span>
            </div>
          </div>
          <div style="margin-top: 14px; display: flex; gap: 10px">
            <button class="btn primary" @click="launch">发起观测</button>
            <button class="btn" @click="toast('保存为场景（mock：本地清单）')">保存为场景</button>
          </div>
        </div>
      </section>
      <section class="card" style="margin-bottom: 0">
        <div class="card-head"><h3>观测结果</h3><span class="sub">{{ launched ? "实验完成（演示数据）" : "未发起" }}</span></div>
        <div class="mini-stats" style="grid-template-columns: repeat(3, 1fr)">
          <div class="mstat ac"><b>31s</b><span>RTO（last_fail → 恢复首个 pass）</span></div>
          <div class="mstat bad"><b>7 / 24</b><span>失败探针 / 总探针</span></div>
          <div class="mstat ok"><b>71%</b><span>成功率（观测窗口）</span></div>
        </div>
        <div class="timeline">
          <div v-for="(e, i) in events" :key="i" class="tl-item">
            <span class="tl-dot" :class="e.cls || undefined"></span>
            <span class="tl-when">{{ e.when }}</span>
            <span style="flex: 1">{{ e.text }}</span>
          </div>
        </div>
      </section>
    </div>
  </div>
</template>
