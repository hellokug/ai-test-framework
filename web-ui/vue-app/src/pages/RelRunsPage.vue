<script setup lang="ts">
/** 可靠性任务列表（对齐 v1 reliability3 history 页，纯 mock 演示）。 */
import { useRouter } from "vue-router";
import PageHead from "../components/PageHead.vue";
import CardPanel from "../components/CardPanel.vue";

const router = useRouter();
const rows = [
  { id: "rel-0001", name: "vllm 网络延迟注入", weapon: "latency +200ms", rto: "31s", status: "已完成", at: "11-19 21:40" },
  { id: "rel-0002", name: "worker 进程 kill", weapon: "process kill", rto: "8s", status: "已完成", at: "11-18 15:02" },
  { id: "rel-0003", name: "带宽限制 1MB/s", weapon: "bandwidth", rto: "—", status: "执行异常", at: "11-17 09:31" },
];
</script>

<template>
  <div class="wrap">
    <PageHead title="任务列表" crumb="mock 演示页（对齐 v1 静态稿口径）· 行点击进实验详情" />
    <CardPanel>
      <table>
        <thead><tr><th>实验</th><th>注入武器</th><th>RTO</th><th>状态</th><th>时间</th></tr></thead>
        <tbody>
          <tr v-for="r in rows" :key="r.id" class="clickable" @click="router.push(`/reliability/tasks/${r.id}`)">
            <td>
              <div class="tname"><b>{{ r.name }}</b><span class="sub mono">{{ r.id }}</span></div>
            </td>
            <td class="mono dim">{{ r.weapon }}</td>
            <td class="num mono">{{ r.rto }}</td>
            <td>
              <span class="lamp" :class="r.status === '已完成' ? 'ok' : 'bad'"><i></i>{{ r.status }}</span>
            </td>
            <td class="dim">{{ r.at }}</td>
          </tr>
        </tbody>
      </table>
      <div class="footnote">mock 演示数据（domain=reliability）</div>
        </CardPanel>
  </div>
</template>
