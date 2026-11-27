<script setup lang="ts">
/** 归档抽屉（手动归档 + 人工参数 KV 行）：create 态选来源 run（任务→轮次，
 * 详情页入口经 prefill 锁死）+ 被测版本（全局注册表 + 就地新建）+ 动态参数行
 * （key ComboBox 候补常用键、可手填新键）；edit 态仅补录/修订 params/notes/
 * version（PATCH，不动结果快照）。骨架照 PerfFormDrawer（scrim + drawer-lg
 * + form-sec 分区），提交守卫 !live 拒绝（mock 不产档）。 */
import { computed, onMounted, ref } from "vue";
import { ensureLive, live } from "../api/client";
import * as P from "../api/perf";
import * as C from "../api/common";
import { mockPerfTasks } from "../data/mock";
import { toast } from "../stores/toast";
import { shortTime } from "../utils/format";
import type { PerfArchive, Task } from "../types";
import ComboBox from "./ComboBox.vue";

const props = defineProps<{
  /** 详情页入口预填（runId + 版本），来源锁死不出现在任务下拉 */
  prefill?: { run_id?: number | string | null; task_id?: string | null;
              task_name?: string | null; version?: string | null } | null;
  /** 编辑参数态：传归档行 → 只改 params/notes/version（PATCH） */
  editArchive?: PerfArchive | null;
}>();
const emit = defineEmits<{ (e: "close"): void; (e: "saved"): void }>();

/** 参数键候补（开放集合，允许手填任意新键） */
const KEY_OPTS = [
  { value: "batch_size", label: "推理批大小" },
  { value: "部署形态", label: "vLLM / SGLang / TRT-LLM …" },
  { value: "tp_size", label: "张量并行" },
  { value: "pp_size", label: "流水线并行" },
  { value: "dp_size", label: "数据并行" },
  { value: "量化", label: "w4a16 / fp8 …" },
  { value: "GPU", label: "硬件环境" },
  { value: "调度策略", label: "调度 / 拼批相关" },
].map((o) => o);

const isEdit = computed(() => !!props.editArchive);
const busy = ref(false);
const versions = ref<string[]>([]);
const tasks = ref<Task[]>([]);
const sourceTaskId = ref("");
const selRunId = ref("");
const version = ref("");
const notes = ref("");
const paramRows = ref<{ key: string; value: string }[]>([{ key: "", value: "" }]);

/** 来源轮次：prefill 锁死 / edit 态显示原 run / 其余走选中任务的轮次表 */
const rounds = computed<{ run_id: string; label: string }[]>(() => {
  if (props.editArchive?.run_id != null) {
    return [{ run_id: String(props.editArchive.run_id), label: `原归档 run #${String(props.editArchive.run_id).slice(0, 8)}` }];
  }
  const locked = props.prefill?.run_id;
  if (locked != null && locked !== "") return [{ run_id: String(locked), label: `run #${String(locked).slice(0, 8)}` }];
  const t = tasks.value.find((x) => x.id === sourceTaskId.value);
  if (!t) return [];
  const seen = new Set<string>();
  const out: { run_id: string; label: string }[] = [];
  for (const h of t.history || []) {
    if (!h.run_id) continue;
    const id = String(h.run_id);
    if (seen.has(id)) continue;
    seen.add(id);
    out.push({ run_id: id, label: `第 ${h.n ?? out.length + 1} 轮 · ${h.status || "?"} · ${shortTime(h.finished_at) || "—"}` });
  }
  if (t.result?.run_id != null && !seen.has(String(t.result.run_id))) {
    out.push({ run_id: String(t.result.run_id), label: `run #${String(t.result.run_id).slice(0, 8)}（最新）` });
  }
  return out;
});

const sourceLocked = computed(() =>
  isEdit.value || (props.prefill?.run_id != null && props.prefill.run_id !== ""));

function addRow(): void {
  paramRows.value.push({ key: "", value: "" });
}
function removeRow(i: number): void {
  paramRows.value.splice(i, 1);
}

function pickTask(id: string): void {
  sourceTaskId.value = id;
  selRunId.value = "";
}

async function createVersionInline(): Promise<void> {
  const v = (prompt("输入版本号（如 v1.3.0）：") || "").trim();
  if (!v) return;
  try {
    await C.createVersion(v);
    versions.value = [v, ...versions.value.filter((x) => x !== v)];
    version.value = v;
    toast(`版本已创建：${v}（「公共 · 版本管理」页可管理）`);
  } catch (err) {
    toast(`创建版本失败：${(err as Error).message}`, true);
  }
}

function compileParams(): Record<string, string> {
  const keys = paramRows.value.map((r) => r.key.trim());
  const dup = keys.find((k, i) => k && keys.indexOf(k) !== i);
  if (dup) throw new Error(`参数键重复：${dup}`);
  const out: Record<string, string> = {};
  paramRows.value.forEach((r, i) => {
    if (keys[i]) out[keys[i]] = r.value;
  });
  return out;
}

async function submit(): Promise<void> {
  if (!live.value) {
    toast("该操作需 live 模式（后端启动后）可用", true);
    return;
  }
  if (!version.value.trim()) {
    toast("请先标注被测版本（对比按版本归档组织）", true);
    return;
  }
  let params: Record<string, string>;
  try {
    params = compileParams();
  } catch (err) {
    toast((err as Error).message, true);
    return;
  }
  busy.value = true;
  try {
    if (isEdit.value && props.editArchive) {
      // RISK: 网络 PATCH——只改人工参数/备注/版本，结果快照不动
      await P.updatePerfArchive(props.editArchive.id, {
        params, notes: notes.value, version: version.value.trim(),
      });
      toast("归档参数已更新");
    } else {
      if (!selRunId.value) {
        toast("请选择要归档的 run 轮次", true);
        busy.value = false;
        return;
      }
      const src = tasks.value.find((x) => x.id === sourceTaskId.value);
      // RISK: 网络 POST——落 perf_archive 一档；同 run 重复归档后端 409
      await P.createPerfArchive({
        run_id: selRunId.value,
        version: version.value.trim(),
        params,
        notes: notes.value,
        task_id: props.prefill?.task_id || sourceTaskId.value || undefined,
        task_name: props.prefill?.task_name || (src?.name || undefined),
      });
      toast(`已归档 run #${selRunId.value.slice(0, 8)} → ${version.value.trim()}`);
    }
    emit("saved");
    emit("close");
  } catch (err) {
    toast(`归档失败：${(err as Error).message}`, true);
  } finally {
    busy.value = false;
  }
}

onMounted(async () => {
  await ensureLive();
  if (props.editArchive) {
    version.value = props.editArchive.version;
    notes.value = props.editArchive.notes || "";
    paramRows.value = Object.entries(props.editArchive.params || {}).map(
      ([key, value]) => ({ key, value: String(value) }));
    if (paramRows.value.length === 0) paramRows.value = [{ key: "", value: "" }];
    return;
  }
  if (live.value) {
    const [vers, ts] = await Promise.all([
      C.listVersions().catch(() => ({ count: 0, items: [] as { version: string }[] })),
      props.prefill?.run_id != null && props.prefill.run_id !== ""
        ? Promise.resolve({ count: 0, items: [] as Task[] })
        : P.listTasks().catch(() => ({ count: 0, items: [] as Task[] })),
    ]);
    versions.value = vers.items.map((v) => v.version);
    tasks.value = ts.items.filter(
      (t) => ["succeeded", "failed", "cancelled"].includes(t.status)
        && (t.result?.run_id != null || (t.history || []).some((h) => h.run_id)));
  } else {
    tasks.value = mockPerfTasks().items.filter(
      (t) => t.result?.run_id != null || (t.history || []).some((h) => h.run_id));
  }
  version.value = props.prefill?.version || "";
  if (!props.prefill?.run_id && tasks.value.length === 1) pickTask(tasks.value[0].id);
});
</script>

<template>
  <div>
    <div class="scrim" @click="$emit('close')"></div>
    <aside class="drawer drawer-lg">
      <div class="d-head">
        <div class="row">
          <h2>{{ isEdit ? `编辑归档参数 · ${editArchive!.version}` : "归档版本结果" }}</h2>
          <div class="op" @click="$emit('close')">✕</div>
        </div>
        <div class="crumb">
          {{ isEdit ? "仅修订人工参数 / 备注 / 版本——测试结果快照不可改" : "快照测试结果 + 人工填写部署/输入参数 · 同 run 重复归档会被拒绝" }}
        </div>
      </div>
      <div class="d-body">
        <div v-if="!isEdit" class="form-sec">
          <div class="sec-head"><span class="sec-num">1</span><b>来源 run</b><small>选定轮次收口后的统计快照入档</small></div>
          <div v-if="sourceLocked" class="p-row">
            <span class="p-label">来源</span>
            <span class="mono dim">{{ prefill?.task_name || editArchive?.task_name || "指定 run" }} · run #{{ String(prefill?.run_id ?? "").slice(0, 8) }}</span>
          </div>
          <template v-else>
            <div class="p-row">
              <span class="p-label">压测任务<i class="req">*</i></span>
              <select class="in" style="max-width: 420px" :value="sourceTaskId" @change="pickTask(($event.target as HTMLSelectElement).value)">
                <option value="">请选择…</option>
                <option v-for="t in tasks" :key="t.id" :value="t.id">
                  {{ t.name || t.id.slice(0, 8) }}（{{ t.status }}{{ t.spec?.version ? ` · ${t.spec.version}` : "" }}）
                </option>
              </select>
            </div>
            <div class="p-row">
              <span class="p-label">轮次 run<i class="req">*</i></span>
              <select v-model="selRunId" class="in mono" style="max-width: 420px">
                <option value="">请选择…</option>
                <option v-for="r in rounds" :key="r.run_id" :value="r.run_id">{{ r.label }}</option>
              </select>
            </div>
            <div class="hint" style="font-size: 11.5px; color: var(--tx3)">
              仅列出已有产出的终态任务；同一 run 只允许归档一档
            </div>
          </template>
        </div>

        <div class="form-sec">
          <div class="sec-head"><span class="sec-num">{{ isEdit ? 1 : 2 }}</span><b>被测版本</b><small>对比按版本组织 · 全局版本注册表共享</small></div>
          <div class="p-row">
            <span class="p-label">版本<i class="req">*</i></span>
            <div class="keyrow">
              <select v-model="version" class="in" style="max-width: 300px">
                <option value="">请选择…</option>
                <option v-for="v in versions" :key="v" :value="v">{{ v }}</option>
              </select>
              <button class="btn sm" type="button" title="就地创建到全局版本管理" @click="createVersionInline">＋ 新版本</button>
            </div>
          </div>
        </div>

        <div class="form-sec">
          <div class="sec-head"><span class="sec-num">{{ isEdit ? 2 : 3 }}</span><b>人工参数</b><small>batch_size / 部署形态等部署与输入参数 · 键可候补可手填</small></div>
          <div v-for="(r, i) in paramRows" :key="i" class="p-row" style="gap: 8px; flex-wrap: wrap; align-items: center">
            <ComboBox v-model="r.key" :options="KEY_OPTS" placeholder="参数名（如 batch_size）" width="180px" />
            <input v-model="r.value" class="in" placeholder="值（如 8 / vLLM tp=2）" style="width: 220px" />
            <span class="op" title="删除该行" style="cursor: pointer" @click="removeRow(i)">✕</span>
          </div>
          <div style="margin-top: 10px">
            <button class="btn sm" type="button" @click="addRow">＋ 添加参数行</button>
          </div>
        </div>

        <div class="form-sec">
          <div class="sec-head"><span class="sec-num">{{ isEdit ? 3 : 4 }}</span><b>备注</b></div>
          <textarea v-model="notes" class="in" rows="3" placeholder="选填：本次归档背景 / 观察记录" style="width: 100%; resize: vertical"></textarea>
        </div>
      </div>
      <div class="d-foot">
        <button class="btn" :disabled="busy" @click="$emit('close')">取消</button>
        <button class="btn primary" :disabled="busy" @click="submit">{{ isEdit ? "保存参数" : "归档" }}</button>
      </div>
    </aside>
  </div>
</template>

<style scoped>
.p-label {
  flex-direction: row;
  align-items: baseline;
  gap: 4px;
}
</style>
