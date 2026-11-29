<script setup lang="ts">
/** 模型参数银行共享面板（owner 2026-11-29 确认：功能/精度/性能三域任务表单统一
 * 28 常用参数）：每参数一行 FormField（留空 = 不透传），bool 走 select，list 逗号
 * 分隔；分页复用 PaginationBar（默认 10/页，档位 10/20/30/50，「全部」档关闭）。
 * 序列化在各抽屉 collect 里走 utils/genParams.collectGenParams（各域透传通道不同，
 * 见 genParams.ts 头注释）。要改参数清单/描述只改 genParams.ts。 */
import { computed, ref } from "vue";
import FormField from "./FormField.vue";
import PaginationBar from "./PaginationBar.vue";
import { GEN_PARAM_BANK } from "../utils/genParams";

const props = withDefaults(
  defineProps<{
    /** 参数名 → 表单字符串值（空串 = 未填不透传）；由父抽屉持有并序列化 */
    modelValue: Record<string, string>;
    /** 本域不进面板的键（如 perf 的 max_tokens 已有「数据与负载」专属入口） */
    excludeKeys?: string[];
  }>(),
  { excludeKeys: () => [] },
);
const emit = defineEmits<{ "update:modelValue": [v: Record<string, string>] }>();

const shown = computed(() => GEN_PARAM_BANK.filter((p) => !props.excludeKeys.includes(p.key)));
const filled = computed(() => shown.value.filter((p) => (props.modelValue[p.key] || "").trim() !== "").length);

const page = ref(1);
const pageSize = ref(10);
const rows = computed(() => shown.value.slice((page.value - 1) * pageSize.value, page.value * pageSize.value));

const PLACEHOLDER: Record<string, string> = {
  num: "数字（留空 = 不透传）",
  int: "整数（留空 = 不透传）",
  text: "文本（留空 = 不透传）",
  list: "逗号分隔（留空 = 不透传）",
};

function set(key: string, v: string): void {
  emit("update:modelValue", { ...props.modelValue, [key]: v });
}
</script>

<template>
  <div class="genparams">
    <div class="hint" style="font-size: 11.5px; color: var(--tx3); margin-bottom: 8px">
      共 {{ shown.length }} 个常用参数 · 已填 {{ filled }} · 逐行显式填写才透传（留空 = 端点缺省）
    </div>
    <FormField v-for="p in rows" :key="p.key" :label="p.key" :q="p.desc">
      <select
        v-if="p.kind === 'bool'"
        :value="modelValue[p.key] || ''"
        class="in"
        style="max-width: 300px"
        @change="set(p.key, ($event.target as HTMLSelectElement).value)"
      >
        <option value="">—</option>
        <option value="true">true</option>
        <option value="false">false</option>
      </select>
      <input
        v-else
        :value="modelValue[p.key] || ''"
        class="in"
        :class="{ mono: p.kind === 'text' || p.kind === 'list' }"
        :placeholder="PLACEHOLDER[p.kind]"
        style="max-width: 300px"
        @input="set(p.key, ($event.target as HTMLInputElement).value)"
      />
    </FormField>
    <PaginationBar
      v-model:page="page"
      v-model:page-size="pageSize"
      class="gp-pager"
      :total="shown.length"
      :sizes="[10, 20, 30, 50]"
      :allow-all="false"
      unit="个"
    />
  </div>
</template>

<style scoped>
.gp-pager {
  margin-top: 8px;
}
</style>
