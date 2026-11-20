<script setup lang="ts">
/** 故障场景库（对齐 v1 reliability3 lib 页，纯 mock 演示）：场景表 + 「发起实验」
 * 多选抽屉（串行/并行）。 */
import { ref } from "vue";
import { toast } from "../stores/toast";

const scenes = ref([
  { id: "sc-net-latency", name: "网络延迟 +200ms", target: "node-gpu-01", weapons: 1, runs: 12 },
  { id: "sc-proc-kill", name: "worker 进程随机 kill", target: "node-cpu-02", weapons: 1, runs: 8 },
  { id: "sc-bw-limit", name: "带宽限流 1MB/s", target: "node-gpu-01", weapons: 2, runs: 5 },
]);
const drawer = ref(false);
const picked = ref<string[]>([]);
const mode = ref<"serial" | "parallel">("serial");

function toggle(id: string): void {
  picked.value = picked.value.includes(id) ? picked.value.filter((x) => x !== id) : [...picked.value, id];
}
function launch(): void {
  if (!picked.value.length) {
    toast("请至少勾选一个场景", true);
    return;
  }
  toast(`已发起 ${picked.value.length} 个实验（${mode.value === "serial" ? "串行" : "并行"}，mock）`);
  drawer.value = false;
  picked.value = [];
}
</script>

<template>
  <div class="wrap">
    <header class="phead">
      <div>
        <h1>故障场景库</h1>
        <div class="crumb">mock 演示页（对齐 v1 静态稿口径）· 观测页「保存为场景」沉淀于此</div>
      </div>
      <div class="phead-r"><button class="btn primary" @click="drawer = true">发起实验</button></div>
    </header>
    <section class="card">
      <table>
        <thead><tr><th>场景</th><th>目标</th><th>武器数</th><th>累计实验</th><th style="text-align: right">操作</th></tr></thead>
        <tbody>
          <tr v-for="s in scenes" :key="s.id">
            <td>
              <div class="tname"><b>{{ s.name }}</b><span class="sub mono">{{ s.id }}</span></div>
            </td>
            <td class="mono dim">{{ s.target }}</td>
            <td class="num mono">{{ s.weapons }}</td>
            <td class="num mono">{{ s.runs }}</td>
            <td style="text-align: right"><button class="btn sm" @click="toast(`单场景发起（mock）：${s.name}`)">发起</button></td>
          </tr>
        </tbody>
      </table>
      <div class="footnote">mock 演示数据（domain=reliability · lib）</div>
    </section>
  </div>

  <div v-if="drawer">
    <div class="scrim" @click="drawer = false"></div>
    <aside class="drawer">
      <div class="d-head">
        <div class="row"><h2>发起实验</h2><div class="op" @click="drawer = false">✕</div></div>
        <div class="crumb">多选场景 · 串行（逐个收口）或并行（同时注入，注意爆炸半径）</div>
      </div>
      <div class="d-body">
        <div class="form-sec">
          <div class="chips-edit" style="margin-bottom: 10px">
            <span class="chip" :class="{ on: mode === 'serial' }" style="cursor: pointer" @click="mode = 'serial'">串行</span>
            <span class="chip" :class="{ on: mode === 'parallel' }" style="cursor: pointer" @click="mode = 'parallel'">并行</span>
          </div>
          <div v-for="s in scenes" :key="s.id" class="ds-row" :class="{ on: picked.includes(s.id) }" @click="toggle(s.id)">
            <span class="cb" :class="{ on: picked.includes(s.id) }">✓</span>
            <span class="ds-name">{{ s.name }}</span>
            <span class="ds-meta mono">{{ s.id }}</span>
          </div>
        </div>
      </div>
      <div class="d-foot">
        <button class="btn" @click="drawer = false">取消</button>
        <button class="btn primary" @click="launch">发起（mock）</button>
      </div>
    </aside>
  </div>
</template>
