<script setup lang="ts">
import PageHead from "../components/PageHead.vue";
import CardPanel from "../components/CardPanel.vue";
/** 后台任务页（对齐 v1 common2 tasks 页，纯 mock 演示）：后台任务表 + SSE 日志流
 * 按钮占位。后端 /tasks + SSE 端点真接线为后续任务（对齐 v1 口径：不接）。 */
</script>

<template>
  <div class="wrap">
    <PageHead title="后台任务" crumb="mock 演示页（对齐 v1 静态稿口径）· 后端 GET /tasks + SSE stream 真接线为后续任务" />
    <CardPanel>
      <table>
        <thead><tr><th>任务</th><th>类型</th><th>状态</th><th>进度</th><th>时间</th><th style="text-align: right">操作</th></tr></thead>
        <tbody>
          <tr>
            <td class="mono">bt-hf-import-09</td><td class="dim">HF 数据集导入</td>
            <td><span class="lamp ok"><i></i>succeeded</span></td>
            <td class="num mono">1606 / 1606</td><td class="dim">11-19 15:12</td>
            <td style="text-align: right"><button class="btn sm" disabled title="SSE 日志流为后续任务">日志 ↗</button></td>
          </tr>
          <tr>
            <td class="mono">bt-acc-run-31</td><td class="dim">精度评测执行</td>
            <td><span class="lamp idle"><i></i>running</span></td>
            <td class="num mono">6 / 10</td><td class="dim">11-20 10:02</td>
            <td style="text-align: right"><button class="btn sm" disabled title="SSE 日志流为后续任务">日志 ↗</button></td>
          </tr>
        </tbody>
      </table>
      <div class="footnote">mock 演示数据（common · tasks）</div>
        </CardPanel>
  </div>
</template>
