<script setup lang="ts">
import PageHead from "../components/PageHead.vue";
import CardPanel from "../components/CardPanel.vue";
/** 执行机页（对齐 v1 common2 agents 页，纯 mock 演示）：节点卡 + 派发历史表。
 * 后端 /agents 拉取式协议真接线为后续任务（对齐 v1 口径：不接）。 */
</script>

<template>
  <div class="wrap">
    <PageHead title="执行机" crumb="mock 演示页（对齐 v1 静态稿口径）· 后端 /agents 拉取式协议真接线为后续任务" />
    <CardPanel>
      <div class="scene-grid">
        <div class="scene-card">
          <b>node-gpu-01</b>
          <div class="rid mono">agent-7f3a · 192.168.1.31</div>
          <div class="meta">
            <span class="tag">在线 · 心跳 2s 前</span>
            <span class="tag">引擎白名单：evalscope-perf / locust</span>
            <span class="tag">容量 4 并发</span>
          </div>
          <p>压测专用执行机（mock 演示数据）</p>
        </div>
        <div class="scene-card">
          <b>node-cpu-02</b>
          <div class="rid mono">agent-b21c · 192.168.1.32</div>
          <div class="meta">
            <span class="tag">离线 · 心跳超时</span>
            <span class="tag">引擎白名单：pytest</span>
          </div>
          <p>功能域执行机（mock 演示数据）</p>
        </div>
      </div>
        </CardPanel>
    <CardPanel title="派发历史">
      <template #extra><span class="sub">mock 演示</span></template> <table>
        <thead><tr><th>任务</th><th>节点</th><th>状态</th><th>时间</th></tr></thead>
        <tbody>
          <tr><td class="mono">perf-ramp-01</td><td class="dim">node-gpu-01</td><td><span class="lamp ok"><i></i>已回传</span></td><td class="dim">11-19 21:04</td></tr>
          <tr><td class="mono">ft-api-22</td><td class="dim">node-cpu-02</td><td><span class="lamp bad"><i></i>stale 回收</span></td><td class="dim">11-18 09:40</td></tr>
        </tbody>
      </table>
      <div class="footnote">mock 演示数据（common · agents）</div>
        </CardPanel>
  </div>
</template>
