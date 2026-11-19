<script setup lang="ts">
import type { DomainStats } from "../types";

defineProps<{ stats: DomainStats }>();
</script>

<template>
  <section class="stats">
    <div class="stat s-run">
      <div class="lab">RUNNING</div>
      <div class="val num">{{ stats.running }}</div>
      <div class="foot"><span>并行域 {{ Math.min(stats.running, 3) }}</span><span class="trend">+1 vs 昨日</span></div>
    </div>
    <div class="stat s-warn">
      <div class="lab">QUEUED</div>
      <div class="val num">{{ stats.queued }}</div>
      <div class="foot"><span>预计 4 分钟内调度</span></div>
    </div>
    <div class="stat s-ok">
      <div class="lab">今日通过</div>
      <div class="val num">{{ stats.passedToday }}<small>run</small></div>
      <div class="foot">
        <span>失败 {{ stats.failedToday }} · 停止 1</span>
        <div class="spark"><i style="height:5px"></i><i style="height:8px"></i><i style="height:6px"></i><i style="height:11px"></i><i class="hi" style="height:14px"></i><i class="hi" style="height:16px"></i></div>
      </div>
    </div>
    <div class="stat s-ac">
      <div class="lab">平均 PASS RATE</div>
      <div class="val num">{{ stats.avgPassRate.toFixed(1) }}<small>%</small></div>
      <div class="foot"><span>近 7 日 · 84 场景</span><span class="trend" :class="{ down: stats.deltaPct < 0 }">{{ stats.deltaPct > 0 ? "+" : "" }}{{ stats.deltaPct.toFixed(1) }}%</span></div>
    </div>
  </section>
</template>
