<script setup lang="ts">
/** 性能数据集生成器抽屉（对齐 v1 genDrawer + papiCollectGen）：语料池 + 输入长度
 * 分桶采样 + 权重 + 前缀共享 + 输出定长 + seed；「校验」= validate 干跑（回显将固化
 * 的 spec），「生成」= save 落盘登记。 */
import { reactive, ref } from "vue";
import * as P from "../api/perf";
import { live } from "../api/client";
import { toast } from "../stores/toast";

const emit = defineEmits<{ close: []; saved: [] }>();

const form = reactive({
  name: "",
  corpus: "",
  count: "",
  lengths: "",
  weights: "",
  sharing: "",
  groups: "",
  output: "",
  seed: "",
});
const validateOut = ref<{ ok: boolean; text: string } | null>(null);
const busy = ref(false);

function collect() {
  const intOf = (raw: string, what: string, o: { min?: number } = {}) => {
    const s = raw.trim();
    if (s === "") return undefined;
    const v = Number(s);
    if (Number.isNaN(v) || !Number.isInteger(v) || (o.min !== undefined && v < o.min)) {
      throw new Error(`${what} 不合法：${s}`);
    }
    return v;
  };
  if (!form.corpus.trim()) throw new Error("语料池必填（目录或 .txt/.md/.jsonl 文件）");
  const count = intOf(form.count, "count 须为 ≥1 整数");
  if (count === undefined) throw new Error("count 必填（生成条数）");
  const lengths = form.lengths.trim()
    ? form.lengths.split(/[,，\s]+/).filter(Boolean).map(Number)
    : undefined;
  if (!lengths || !lengths.length || lengths.some((v) => Number.isNaN(v))) {
    throw new Error(`input_lengths 不合法：${form.lengths}（如 80, 320, 640）`);
  }
  const body: Parameters<typeof P.validatePerfDataset>[0] = {
    corpus: form.corpus.trim(),
    count,
    input_lengths: lengths,
    ...(form.name.trim() ? { name: form.name.trim() } : {}),
  };
  const weights = form.weights.trim() ? form.weights.split(/[,，\s]+/).filter(Boolean).map(Number) : undefined;
  if (weights) body.input_weights = weights;
  const seed = intOf(form.seed, "seed 须为整数", { min: -1e9 });
  if (seed !== undefined) body.seed = seed;
  if (form.sharing.trim()) {
    const sharing = Number(form.sharing.trim());
    if (Number.isNaN(sharing) || sharing < 0 || sharing > 1) throw new Error("prefix_sharing 须为 0~1");
    body.prefix_sharing = sharing;
  }
  const groups = intOf(form.groups, "prefix_groups 须为 ≥1 整数");
  if (groups !== undefined) body.prefix_groups = groups;
  const output = intOf(form.output, "output_tokens 须为 ≥1 整数");
  if (output !== undefined) body.output_tokens = output;
  return body;
}

async function validate(): Promise<void> {
  if (!live.value) {
    toast("该操作需 live 模式（后端启动后）可用", true);
    return;
  }
  try {
    const d = await P.validatePerfDataset(collect());
    validateOut.value = { ok: true, text: JSON.stringify(d.spec, null, 2) };
  } catch (err) {
    validateOut.value = { ok: false, text: (err as Error).message };
  }
}

async function generate(): Promise<void> {
  if (!live.value) {
    toast("该操作需 live 模式（后端启动后）可用", true);
    return;
  }
  busy.value = true;
  try {
    // RISK: 网络 POST——生成负载 jsonl 落盘并登记 catalog（同 seed 逐字节可复现）
    const d = await P.savePerfDataset(collect());
    toast(`已生成 ${d.name || d.file}（${d.stats?.count ?? "?"} 条 · 同 seed 可复现）`);
    emit("saved");
    emit("close");
  } catch (err) {
    toast(`生成失败：${(err as Error).message}`, true);
  } finally {
    busy.value = false;
  }
}
</script>

<template>
  <div>
    <div class="scrim" @click="$emit('close')"></div>
    <aside class="drawer drawer-lg">
      <div class="d-head">
        <div class="row"><h2>生成场景数据集</h2><div class="op" @click="$emit('close')">✕</div></div>
        <div class="crumb">语料池 + 长度分桶采样 + 前缀共享（模拟 RAG KV 命中）· 同 seed 逐字节可复现 · 产物两引擎共用</div>
      </div>
      <div class="d-body">
        <div class="form-sec">
          <div class="sec-head"><span class="sec-num">1</span><b>生成参数</b></div>
          <div class="p-row">
            <span class="p-label">场景名</span>
            <input v-model="form.name" class="in mono stretch" placeholder="如 chat_prompts_200（缺省按语料池命名）" />
          </div>
          <div class="p-row">
            <span class="p-label">语料池<i class="req">*</i></span>
            <input v-model="form.corpus" class="in mono stretch" placeholder="目录或 .txt/.md/.jsonl 文件路径" />
          </div>
          <div class="p-row">
            <span class="p-label">count<i class="req">*</i></span>
            <input v-model="form.count" class="in stretch" placeholder="生成条数" />
          </div>
          <div class="p-row">
            <span class="p-label">输入长度分桶<i class="req">*</i></span>
            <div class="stretch">
              <input v-model="form.lengths" class="in mono stretch" placeholder="如 80, 320, 640" />
              <div class="subpane">
                <div class="p-row">
                  <span class="p-label">权重</span>
                  <input v-model="form.weights" class="in mono stretch" placeholder="与分桶同长，如 0.3, 0.45, 0.25（缺省均分）" />
                </div>
              </div>
            </div>
          </div>
          <div class="p-row">
            <span class="p-label">高级参数</span>
            <div class="gen-grid stretch">
              <div class="ns-field"><label>前缀共享率</label><input v-model="form.sharing" class="in" placeholder="0~1" /></div>
              <div class="ns-field"><label>prefix_groups</label><input v-model="form.groups" class="in" /></div>
              <div class="ns-field"><label>输出定长</label><input v-model="form.output" class="in" placeholder="output_tokens" /></div>
              <div class="ns-field"><label>seed</label><input v-model="form.seed" class="in" placeholder="可复现" /></div>
            </div>
          </div>
          <div class="hint" style="font-size: 11.5px; color: var(--tx3); margin-top: 8px">
            前缀共享 0 = 零命中（synthetic 语义）· 1 = 同前缀全命中（RAG/Agent 场景）；输出定长走 vLLM min_tokens+ignore_eos，一般端点退化为区间
          </div>
        </div>
        <div v-if="validateOut" class="form-sec">
          <div class="sec-head"><span class="sec-num">2</span><b>校验结果</b><small>{{ validateOut.ok ? "通过（将固化的 spec）" : "失败" }}</small></div>
          <pre class="dump" style="max-height: 240px; overflow: auto; color: var(--tx)">{{ validateOut.text }}</pre>
        </div>
      </div>
      <div class="d-foot">
        <button class="btn" :disabled="busy" @click="$emit('close')">取消</button>
        <button class="btn" :disabled="busy" @click="validate">校验（干跑）</button>
        <button class="btn primary" :disabled="busy" @click="generate">生成并落盘</button>
      </div>
    </aside>
  </div>
</template>

<style scoped>
/* 输入件统一撑满标签列右侧空间：右缘对齐，替换原 inline max-width 的参差宽度 */
.p-row > .in,
.p-row > .stretch { flex: 1 1 auto; min-width: 0; width: 100%; }
.stretch .in { width: 100%; }
.stretch .subpane { margin-bottom: 0; }
/* 可选高级参数四列；minmax(0,1fr) 压住 input 固有宽度，防把 d-body 撑出横向滚动 */
.gen-grid { display: grid; grid-template-columns: repeat(4, minmax(0, 1fr)); gap: 8px 12px; }
.gen-grid .ns-field { margin-bottom: 0; }
.gen-grid .in { min-width: 0; }
</style>
