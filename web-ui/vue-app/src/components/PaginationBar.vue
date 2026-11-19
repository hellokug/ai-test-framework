<script setup lang="ts">
import { computed, ref } from "vue";

const props = defineProps<{ page: number; total: number; pageSize: number }>();
const emit = defineEmits<{ "update:page": [p: number] }>();

const totalPages = computed(() => Math.max(1, Math.ceil(props.total / props.pageSize)));
const items = computed<(number | "…")[]>(() => {
  const t = totalPages.value;
  const c = props.page;
  const out: (number | "…")[] = [1];
  for (let p = 2; p <= t; p++) {
    if (p <= 2 || p > t - 1 || Math.abs(p - c) <= 1) out.push(p);
    else if (out[out.length - 1] !== "…") out.push("…");
  }
  return out;
});

function go(p: number) {
  const c = Math.min(Math.max(1, p), totalPages.value);
  if (c !== props.page) emit("update:page", c);
}

const jump = ref("");
function doJump() {
  const n = parseInt(jump.value, 10);
  if (!Number.isNaN(n)) go(n);
  jump.value = "";
}
</script>

<template>
  <div class="pager">
    <span>共 {{ total }} 条 · 每页 {{ pageSize }}</span>
    <div class="gap"></div>
    <div class="pg" @click="go(page - 1)">‹</div>
    <div
      v-for="(it, i) in items"
      :key="i"
      class="pg"
      :class="{ on: it === page }"
      @click="it !== '…' && go(it)"
    >
      {{ it }}
    </div>
    <div class="pg" @click="go(page + 1)">›</div>
    <div class="pg jump">
      <input v-model="jump" placeholder="跳页" @keyup.enter="doJump" />
    </div>
  </div>
</template>
