<script setup lang="ts">
import type { TaskDetail } from "../types";
import StatusLamp from "./StatusLamp.vue";
import ScoreBar from "./ScoreBar.vue";

defineProps<{ detail: TaskDetail }>();
defineEmits<{ close: [] }>();
</script>

<template>
  <div>
    <div class="scrim" @click="$emit('close')"></div>
    <aside class="drawer">
      <div class="d-head">
        <div class="row">
          <h2>{{ detail.name }} <StatusLamp :status="detail.status" /></h2>
          <div class="op" @click="$emit('close')">✕</div>
        </div>
        <div class="crumb">最近 {{ detail.lastRunAt }} · 触发：{{ detail.trigger }} · engine=pytest</div>
      </div>
      <div class="d-body">
        <div class="d-sec">
          <h3>任务信息</h3>
          <div class="kv">
            <span class="k">套件</span><span class="v mono">{{ detail.suite }}（9 场景 · 84 用例）</span>
            <span class="k">目标模型</span><span class="v mono">{{ detail.model }}</span>
            <span class="k">阈值</span><span class="v">auto = <b>1.0</b> 零容忍</span>
            <span class="k">下次调度</span><span class="v mono">{{ detail.nextSchedule }}</span>
          </div>
        </div>
        <div class="d-sec">
          <h3>场景汇总</h3>
          <table class="mini">
            <thead>
              <tr><th>场景</th><th>用例</th><th>通过</th><th>PASS</th></tr>
            </thead>
            <tbody>
              <tr v-for="s in detail.scenarios" :key="s.name">
                <td>{{ s.name }}</td>
                <td class="mono">{{ s.cases }}</td>
                <td class="mono">{{ s.passed }}</td>
                <td><ScoreBar :rate="s.cases > 0 ? s.passed / s.cases : null" /></td>
              </tr>
            </tbody>
          </table>
        </div>
        <div class="d-sec">
          <h3>最近运行</h3>
          <div v-for="r in detail.runs" :key="r.runId" class="runline">
            <StatusLamp :status="r.status" />
            <span class="rid">#{{ r.runId }}</span>
            <ScoreBar :rate="r.passRate" />
            <span class="when">{{ r.at }} · {{ r.duration }}</span>
          </div>
        </div>
      </div>
      <div class="d-foot">
        <button class="btn">■ 停止队列</button>
        <button class="btn primary">▶ 立即运行</button>
      </div>
    </aside>
  </div>
</template>
