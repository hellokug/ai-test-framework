<script setup lang="ts">
/** 工具库编辑抽屉（对齐 v1 toolDrawer）：OpenAI tools 条目 JSON 编辑，模板打底；
 * 新建 POST / 整体替换 PUT（不可改名）由页面注入提交语义。 */
import { onMounted, ref } from "vue";
import { toast } from "../stores/toast";
import type { ToolEntry } from "../types";

const props = defineProps<{
  /** 编辑对象；null = 新建 */
  tool?: ToolEntry | null;
  save: (schema: unknown, editName: string | null) => Promise<void>;
}>();
const emit = defineEmits<{ close: []; saved: [] }>();

const TOOL_TEMPLATE = {
  type: "function",
  function: {
    name: "get_weather",
    description: "查询指定城市的天气",
    parameters: {
      type: "object",
      properties: {
        city: { type: "string", description: "城市名，如 北京" },
        unit: { type: "string", enum: ["celsius", "fahrenheit"], description: "温度单位" },
      },
      required: ["city"],
    },
  },
};

const jsonText = ref("");
const busy = ref(false);
const editName = props.tool?.name ?? null;

onMounted(() => {
  jsonText.value = JSON.stringify(props.tool ? props.tool.schema : TOOL_TEMPLATE, null, 2);
});

async function submit(): Promise<void> {
  let schema: unknown;
  try {
    schema = JSON.parse(jsonText.value);
  } catch (err) {
    toast(`工具定义不是合法 JSON：${(err as Error).message}`, true);
    return;
  }
  const fn = (schema as { function?: { name?: string } })?.function?.name;
  if (!fn) {
    toast("JSON 须为 OpenAI tools 条目：function.name 必填", true);
    return;
  }
  busy.value = true;
  try {
    await props.save(schema, editName);
    emit("saved");
    emit("close");
  } catch (err) {
    toast(`保存失败：${(err as Error).message}`, true);
  } finally {
    busy.value = false;
  }
}
</script>

<template>
  <div>
    <div class="scrim" @click="$emit('close')"></div>
    <aside class="drawer">
      <div class="d-head">
        <div class="row">
          <h2>{{ editName ? `编辑工具 · ${editName}` : "新建工具" }}</h2>
          <div class="op" @click="$emit('close')">✕</div>
        </div>
        <div class="crumb">OpenAI tools 条目 · 整体替换（不可改名）· 引用它的场景自动重派生 cases.jsonl</div>
      </div>
      <div class="d-body">
        <div class="d-sec">
          <h3>工具定义 JSON<button class="btn sm" type="button" style="margin-left: auto" @click="jsonText = JSON.stringify(TOOL_TEMPLATE, null, 2)">填入模板</button></h3>
          <textarea v-model="jsonText" class="in" rows="20" spellcheck="false" />
        </div>
      </div>
      <div class="d-foot">
        <button class="btn" :disabled="busy" @click="$emit('close')">取消</button>
        <button class="btn primary" :disabled="busy" @click="submit">
          {{ editName ? "保存修改" : "新建工具" }}
        </button>
      </div>
    </aside>
  </div>
</template>
