<script setup lang="ts">
/** 性能脚本库页（对齐 v1 perf2 scripts 页口径）：演示数据 + 脚注显式声明
 * 无 /perf/scripts 端点（编排用「克隆上一次任务 spec」方式暂存——详情/编辑抽屉）。 */
</script>

<template>
  <div class="wrap">
    <header class="phead">
      <div>
        <h1>脚本库</h1>
        <div class="crumb">演示数据（后端暂无 /perf/scripts 端点）· 编排暂存口径：任务「编辑」复用 + 克隆 spec</div>
      </div>
    </header>
    <section class="card">
      <table>
        <thead><tr><th>编排</th><th>引擎/模式</th><th>负载</th><th>梯度</th><th>最近结果</th></tr></thead>
        <tbody>
          <tr>
            <td><b>网关冒烟-8 并发</b><div class="tname"><span class="sub mono">demo-smoke-8c</span></div></td>
            <td class="dim mono">evalscope-perf · 基准</td>
            <td class="dim">chat_prompts_200</td>
            <td class="mono dim">固定 8</td>
            <td class="dim">TTFT p95 0.92s（mock）</td>
          </tr>
          <tr>
            <td><b>上线前爬坡-1→16</b><div class="tname"><span class="sub mono">demo-ramp-sla</span></div></td>
            <td class="dim mono">evalscope-perf · 爬坡</td>
            <td class="dim">rag_prefix_500</td>
            <td class="mono dim">1→16 步 5</td>
            <td class="dim">SLA 1.5s 最大合规 11 并发（mock）</td>
          </tr>
          <tr>
            <td><b>长稳 10 分钟</b><div class="tname"><span class="sub mono">demo-soak-10m</span></div></td>
            <td class="dim mono">locust · 长稳</td>
            <td class="dim">chat_prompts_200</td>
            <td class="mono dim">固定 4</td>
            <td class="dim">吞吐 760 tok/s（mock）</td>
          </tr>
        </tbody>
      </table>
      <div class="footnote">演示数据（domain=perf · scripts）——「保存为脚本」暂未落库：编排用任务「编辑」抽屉复用（v1 同口径脚注）</div>
    </section>
  </div>
</template>
