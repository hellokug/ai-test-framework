<script setup lang="ts">
import { computed, ref } from "vue";
import { clampPage, pageMarks, totalPages } from "../composables/usePager";

// sizes：每页档位（不含「全部」=0，组件固定附带）；unit：计数单位文案（列表页「条」，日志面板「行」）
// allowAll=false 隐藏「全部」档（表单面板等有每页上限语义的场景，如参数银行 10/20/30/50）
const props = withDefaults(
  defineProps<{ total: number; page: number; pageSize: number; sizes?: number[]; unit?: string; allowAll?: boolean }>(),
  { sizes: () => [15, 30, 50], unit: "条", allowAll: true },
);
const emit = defineEmits<{ "update:page": [p: number]; "update:pageSize": [s: number] }>();

const pages = computed(() => totalPages(props.total, props.pageSize));
const marks = computed(() => pageMarks(props.page, pages.value));

function go(p: number): void {
  emit("update:page", clampPage(p, pages.value));
}

const sizeModel = computed<number>({
  get: () => props.pageSize,
  set: (v) => {
    emit("update:pageSize", v);
    emit("update:page", 1); // 档位切换重置回第 1 页（对齐 v1 uiPagerBind）
  },
});

const jump = ref("");
function doJump(): void {
  const n = parseInt(jump.value, 10);
  if (!Number.isFinite(n)) return; // 非数字忽略不跳；越界由 go 收拢
  go(n);
}
</script>

<template>
  <div class="pager">
    <span>共 {{ total }} {{ unit }}</span>
    <span class="gap"></span>
    <template v-if="pages > 1 || pageSize === 0">
      <div class="pg" :class="{ off: page <= 1 }" title="跳至最前页" @click="page > 1 && go(1)">«</div>
      <div class="pg dis" :class="{ off: page <= 1 }" @click="page > 1 && go(page - 1)">‹ 上一页</div>
      <div
        v-for="(m, i) in marks"
        :key="i"
        class="pg"
        :class="{ on: m === page, ell: m === '…', off: m === '…' }"
        @click="m !== '…' && go(m)"
      >
        {{ m }}
      </div>
      <div class="pg" :class="{ off: page >= pages }" @click="page < pages && go(page + 1)">下一页 ›</div>
      <div class="pg" :class="{ off: page >= pages }" title="跳至最后页" @click="page < pages && go(pages)">»</div>
      <span class="pginfo">第 {{ page }} / {{ pages }} 页 · 跳至</span>
      <div class="pg jump">
        <input v-model="jump" inputmode="numeric" aria-label="页码，回车跳转" @keyup.enter="doJump" />
      </div>
      <span class="pginfo">页</span>
    </template>
    <select v-model.number="sizeModel" class="in pgsel" :title="allowAll ? '每页行数；「全部」一页铺完不翻页' : '每页行数'">
      <option v-for="s in sizes" :key="s" :value="s">{{ s }} {{ unit }}/页</option>
      <option v-if="allowAll" :value="0">全部</option>
    </select>
  </div>
</template>
