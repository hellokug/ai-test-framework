<script setup lang="ts">
import type { DomainStats } from "../types";

defineProps<{ stats: DomainStats }>();
</script>

<template>
  <section class="stats">
    <div class="stat s-ac">
      <div class="lab">累计运行</div>
      <div class="val num">{{ stats.total }}</div>
      <div class="foot"><span>domain=functional</span></div>
    </div>
    <div class="stat s-run">
      <div class="lab">运行中</div>
      <div class="val num">{{ stats.running }}</div>
      <div class="foot"><span>5s 自动同步</span></div>
    </div>
    <div class="stat s-ok">
      <div class="lab">评估场景</div>
      <div class="val num">{{ stats.scenarios }}</div>
      <div class="foot"><span>场景全部用户自管</span></div>
    </div>
    <div class="stat s-warn">
      <div class="lab">版本结果</div>
      <div class="val num">{{ stats.vresults ?? "—" }}</div>
      <div class="foot"><span>终态结果按版本归档</span></div>
    </div>
  </section>
</template>
