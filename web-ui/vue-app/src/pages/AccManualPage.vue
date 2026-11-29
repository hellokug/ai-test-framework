<script setup lang="ts">
/** 人工评测页（对齐 v1 accuracy2 manual 页，纯 mock 演示）：待评/已评 chips +
 * 评分卡（1-5 档）。后端 /manual-eval/* 真接线为后续任务（对齐 v1 口径：不接）。 */
import { computed, ref } from "vue";
import { toast } from "../stores/toast";
import PageHead from "../components/PageHead.vue";
import CardPanel from "../components/CardPanel.vue";
import EmptyState from "../components/EmptyState.vue";

interface ManualCard {
  id: string;
  q: string;
  pred: string;
  gold: string;
  score?: number;
}

const tab = ref<"pending" | "done">("pending");
const cards = ref<ManualCard[]>([
  { id: "mc-001", q: "用一句话解释什么是 KV cache", pred: "KV cache 是推理时缓存注意力键值矩阵以避免重复计算的机制。", gold: "键值缓存：推理时保留历史 K/V 矩阵，增量计算注意力。" },
  { id: "mc-002", q: "总结这段客服对话的投诉要点", pred: "客户投诉物流慢且客服响应不及时。", gold: "投诉要点：①物流超时 ②客服首响超 24h ③要求补偿运费。" },
  { id: "mc-003", q: "把这句英文翻译成中文", pred: "模型输出的翻译质量中等。", gold: "高质量翻译应保留术语并通顺。" },
]);

const filtered = computed(() =>
  tab.value === "pending" ? cards.value.filter((c) => c.score === undefined) : cards.value.filter((c) => c.score !== undefined),
);

function score(c: ManualCard, n: number): void {
  c.score = n;
  toast(`${c.id} 已评分 ${n} 分（mock：刷新即恢复）`);
}
</script>

<template>
  <div class="wrap">
    <PageHead title="人工评测" crumb="mock 演示页（对齐 v1 静态稿口径）· 后端 /manual-eval/* 端点真接线为后续任务" />
    <CardPanel>
      <div class="toolbar">
        <span class="chip" :class="{ on: tab === 'pending' }" style="cursor: pointer" @click="tab = 'pending'">
          待评 <span class="n">{{ cards.filter((c) => c.score === undefined).length }}</span>
        </span>
        <span class="chip" :class="{ on: tab === 'done' }" style="cursor: pointer" @click="tab = 'done'">
          已评 <span class="n">{{ cards.filter((c) => c.score !== undefined).length }}</span>
        </span>
      </div>
      <div style="padding: 12px 14px; display: flex; flex-direction: column; gap: 10px">
        <EmptyState v-if="!filtered.length">{{ tab === "pending" ? "待评队列为空 ✓" : "尚无已评记录" }}</EmptyState>
        <div v-for="c in filtered" :key="c.id" class="exp-card" style="margin-top: 0">
          <summary style="list-style: none">
            <b class="mono">{{ c.id }}</b> · {{ c.q }}
            <span v-if="c.score !== undefined" class="tag" style="margin-left: 8px; color: var(--ok)">已评 {{ c.score }} 分</span>
          </summary>
          <div class="tri tri-in" style="margin-top: 8px"><div class="t">模型输出</div><pre>{{ c.pred }}</pre></div>
          <div class="tri tri-gold"><div class="t">参考答案</div><pre>{{ c.gold }}</pre></div>
          <div v-if="c.score === undefined" style="margin-top: 8px; display: flex; gap: 6px; align-items: center">
            <span class="pginfo">评分</span>
            <button v-for="n in 5" :key="n" class="btn sm" @click="score(c, n)">{{ n }}</button>
          </div>
        </div>
      </div>
      <div class="footnote">mock 演示数据（domain=accuracy · manual）</div>
        </CardPanel>
  </div>
</template>
