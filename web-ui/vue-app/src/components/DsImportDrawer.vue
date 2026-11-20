<script setup lang="ts">
/** 数据集导入抽屉（对齐 v1 dsImport 四来源卡 + dsBenchImport 预填）：
 * 上传文件 / 开源基准（HF 搜索 + 回填 split/subset/n/seed/fields）/ 远程直链 /
 * 功能 jsonl；能力维度多选 + 私有性单选 + force 覆盖。 */
import { reactive, ref } from "vue";
import * as D from "../api/datasets";
import { live } from "../api/client";
import { DS_CAP_LABELS } from "../data/mock";
import { toast } from "../stores/toast";
import type { HfSearchItem } from "../types";

const props = defineProps<{
  /** 预填（基准行「导入」）：hf_id + name + capabilities */
  preset?: { hfId?: string; name?: string; capabilities?: string[] } | null;
}>();
const emit = defineEmits<{ close: []; saved: [] }>();

const MODES = [
  { key: "upload", label: "上传文件" },
  { key: "hf", label: "开源基准（HF）" },
  { key: "remote", label: "远程直链" },
  { key: "functional", label: "功能 jsonl" },
] as const;

const mode = ref<(typeof MODES)[number]["key"]>(props.preset?.hfId ? "hf" : "upload");
const busy = ref(false);

const form = reactive({
  name: props.preset?.name || "",
  notes: "",
  force: false,
  caps: (props.preset?.capabilities || []) as string[],
  own: "self" as string,
  // upload
  type: "accuracy",
  fileName: "",
  fileText: "",
  // hf
  hfId: props.preset?.hfId || "",
  hfType: "accuracy",
  split: "test",
  subset: "",
  n: "",
  seed: "42",
  fields: "",
  // remote
  remoteType: "accuracy",
  remoteUrl: "",
  // functional
  jsonl: "",
});

const hfResults = ref<HfSearchItem[]>([]);
const hfSearching = ref(false);
const hfHint = ref("");

async function onFile(ev: Event): Promise<void> {
  const file = (ev.target as HTMLInputElement).files?.[0];
  if (!file) return;
  form.fileName = file.name;
  form.fileText = await file.text();
}

async function searchHf(): Promise<void> {
  const q = form.hfId.trim();
  if (!q) {
    toast("请先填 HF dataset id 或关键词（如 openai/gsm8k）", true);
    return;
  }
  hfSearching.value = true;
  try {
    const data = await D.hfSearch(q);
    hfResults.value = data.items || [];
    if (!hfResults.value.length) toast("无匹配数据集（换个关键词试试）", true);
  } catch (err) {
    toast(`HF 搜索失败：${(err as Error).message}`, true);
  } finally {
    hfSearching.value = false;
  }
}

function pickHf(item: HfSearchItem): void {
  form.hfId = String(item.hf_id || item.id || "");
  if (!form.name) form.name = String(item.hf_id || item.id || "").split("/").pop() || "";
  hfHint.value = "";
  void D.hfDetail(form.hfId)
    .then((d) => {
      const parts: string[] = [];
      if (d.files?.length) parts.push(`文件 ${d.files.slice(0, 3).join("、")}`);
      if (d.splits?.length) parts.push(`splits ${d.splits.join("/")}`);
      if (d.fields_hint) parts.push(d.fields_hint);
      hfHint.value = parts.join(" · ");
    })
    .catch(() => {
      /* 详情提示 fail-soft */
    });
}

function toggleCap(c: string): void {
  form.caps = form.caps.includes(c) ? form.caps.filter((x) => x !== c) : [...form.caps, c];
}

async function submit(): Promise<void> {
  if (!live.value) {
    toast("该操作需 live 模式（后端启动后）可用", true);
    return;
  }
  try {
    let doneMsg = "";
    if (mode.value === "functional") {
      if (!form.name) throw new Error("请填数据集名（类型下唯一）");
      // RISK: 网络 POST——逐行过 harness.Case 校验后落位数据集目录
      await D.functionalImport({ name: form.name, jsonl: form.jsonl, notes: form.notes, force: form.force });
      doneMsg = `功能数据集 ${form.name} 已导入（harness.Case 校验通过）`;
    } else if (mode.value === "hf") {
      if (!form.hfId) throw new Error("请填 HF dataset id（如 openai/gsm8k）");
      busy.value = true;
      toast("HF 拉取中（下载→转换→采样，视数据集大小可能要一会儿）…");
      // RISK: 网络 POST——外网下载落盘 + 登记 catalog（长时间阻塞调用）
      const row = await D.hfImport({
        hf_id: form.hfId,
        name: form.name || undefined,
        type: form.hfType,
        split: form.split || "test",
        subset: form.subset || undefined,
        n: form.n ? Number(form.n) : undefined,
        seed: form.seed ? Number(form.seed) : 42,
        fields: form.fields || undefined,
        notes: form.notes,
        capabilities: form.caps,
        ownership: form.own,
      });
      doneMsg = `已导入 ${row.type}/${row.name}（${row.stats?.count ?? "—"} 条，之后完全离线可用）`;
    } else if (mode.value === "remote") {
      if (!form.name) throw new Error("请填数据集名（类型下唯一）");
      if (!form.remoteUrl) throw new Error("请填远程直链 url");
      busy.value = true;
      // RISK: 网络 POST——按 remote_url 拉取落盘 + 登记
      const row = await D.remoteImport({
        type: form.remoteType,
        name: form.name,
        url: form.remoteUrl,
        notes: form.notes,
        force: form.force,
        capabilities: form.caps,
        ownership: form.own,
      });
      doneMsg = `已导入 ${row.type}/${row.name}（${row.stats?.count ?? "—"} 条）`;
    } else {
      if (!form.name) throw new Error("请填数据集名（类型下唯一）");
      if (!form.fileText) throw new Error("请选择数据集文件（.jsonl/.json/.csv）");
      // RISK: 网络 POST——文件内容文本上传，规范化为 jsonl 落位
      const row = await D.uploadDataset({
        type: form.type,
        name: form.name,
        filename: form.fileName,
        content: form.fileText,
        notes: form.notes,
        force: form.force,
        capabilities: form.caps,
        ownership: form.own,
      });
      doneMsg = `已上传 ${row.type}/${row.name}（${row.stats?.count ?? "—"} 条，规范化为 jsonl 落位数据集目录）`;
    }
    toast(doneMsg);
    emit("saved");
    emit("close");
  } catch (err) {
    toast(`导入失败：${(err as Error).message}`, true);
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
        <div class="row"><h2>导入数据集</h2><div class="op" @click="$emit('close')">✕</div></div>
        <div class="crumb">四来源：上传 / 开源基准（HF）/ 远程直链 / 功能 jsonl · 导入即登记 catalog</div>
      </div>
      <div class="d-body">
        <div class="form-sec">
          <div class="sec-head"><span class="sec-num">1</span><b>来源</b></div>
          <div class="chips-edit">
            <span v-for="m in MODES" :key="m.key" class="chip" :class="{ on: mode === m.key }" style="cursor: pointer" @click="mode = m.key">{{ m.label }}</span>
          </div>

          <template v-if="mode === 'upload'">
            <div class="p-row" style="margin-top: 12px">
              <span class="p-label">类型</span>
              <select v-model="form.type" class="in" style="max-width: 200px">
                <option>accuracy</option><option>functional</option><option>judge_calibration</option><option>perf</option>
              </select>
            </div>
            <div class="p-row">
              <span class="p-label">文件<i class="req">*</i></span>
              <input class="in" type="file" accept=".jsonl,.json,.csv" style="max-width: 380px" @change="onFile" />
            </div>
          </template>

          <template v-else-if="mode === 'hf'">
            <div class="p-row" style="margin-top: 12px">
              <span class="p-label">HF dataset id<i class="req">*</i></span>
              <div class="keyrow">
                <input v-model="form.hfId" class="in mono" placeholder="如 openai/gsm8k（或关键词搜索）" style="max-width: 300px" @keydown.enter.prevent="searchHf" />
                <button class="btn sm" type="button" :disabled="hfSearching" @click="searchHf">搜索</button>
              </div>
            </div>
            <div v-if="hfResults.length" class="ds-pick-list" style="margin: 4px 0 10px 124px; max-height: 160px">
              <div v-for="r in hfResults" :key="String(r.hf_id || r.id)" class="ds-row" @click="pickHf(r)">
                <span class="ds-name mono">{{ r.hf_id || r.id }}</span>
                <span class="ds-meta">↓ {{ r.downloads ?? "—" }} · ♥ {{ r.likes ?? "—" }}</span>
              </div>
            </div>
            <div v-if="hfHint" class="hint mono" style="font-size: 11px; color: var(--tx3); margin: 0 0 10px 124px">{{ hfHint }}</div>
            <div style="display: grid; grid-template-columns: repeat(3, 1fr); gap: 8px 14px; margin-left: 124px">
              <div class="ns-field"><label>split</label><input v-model="form.split" class="in" placeholder="test" /></div>
              <div class="ns-field"><label>subset</label><input v-model="form.subset" class="in" placeholder="子集（可空）" /></div>
              <div class="ns-field"><label>抽样 n</label><input v-model="form.n" class="in" placeholder="留空全量" /></div>
              <div class="ns-field"><label>seed</label><input v-model="form.seed" class="in" placeholder="42" /></div>
              <div class="ns-field"><label>类型</label>
                <select v-model="form.hfType" class="in"><option>accuracy</option><option>judge_calibration</option></select>
              </div>
              <div class="ns-field"><label>字段映射</label><input v-model="form.fields" class="in" placeholder="如 q,a,pred（可空）" /></div>
            </div>
          </template>

          <template v-else-if="mode === 'remote'">
            <div class="p-row" style="margin-top: 12px">
              <span class="p-label">类型</span>
              <select v-model="form.remoteType" class="in" style="max-width: 200px">
                <option>accuracy</option><option>functional</option><option>perf</option>
              </select>
            </div>
            <div class="p-row">
              <span class="p-label">直链 url<i class="req">*</i></span>
              <input v-model="form.remoteUrl" class="in mono" placeholder="https://…/data.jsonl（覆盖全局 remote_url）" style="max-width: 420px" />
            </div>
          </template>

          <template v-else>
            <div class="p-row" style="margin-top: 12px">
              <span class="p-label">jsonl 文本<i class="req">*</i></span>
              <textarea v-model="form.jsonl" class="in" rows="8" spellcheck="false" placeholder='{"id": "case_1", "desc": "…", "messages": […], "expect": {…}}（逐行过 harness.Case 校验）' />
            </div>
          </template>
        </div>

        <div class="form-sec">
          <div class="sec-head"><span class="sec-num">2</span><b>登记信息</b></div>
          <div class="p-row">
            <span class="p-label">数据集名<i class="req">*</i></span>
            <input v-model="form.name" class="in mono" placeholder="类型下唯一" style="max-width: 380px" />
          </div>
          <div class="p-row">
            <span class="p-label">能力维度</span>
            <div class="chips-edit">
              <span v-for="(label, cap) in DS_CAP_LABELS" :key="cap" class="chip" :class="{ on: form.caps.includes(cap) }" style="cursor: pointer" @click="toggleCap(cap)">{{ label }}</span>
            </div>
          </div>
          <div class="p-row">
            <span class="p-label">私有性</span>
            <div class="chips-edit">
              <span class="chip" :class="{ on: form.own === 'self' }" style="cursor: pointer" @click="form.own = 'self'">自建</span>
              <span class="chip" :class="{ on: form.own === 'open' }" style="cursor: pointer" @click="form.own = 'open'">开源</span>
            </div>
          </div>
          <div class="p-row">
            <span class="p-label">notes</span>
            <input v-model="form.notes" class="in" placeholder="一句话说明（可空）" style="max-width: 380px" />
          </div>
          <div class="p-row">
            <span class="p-label">覆盖同名</span>
            <label class="fitem"><input v-model="form.force" type="checkbox" />同名强制覆盖（默认 409 拒绝）</label>
          </div>
        </div>
      </div>
      <div class="d-foot">
        <button class="btn" :disabled="busy" @click="$emit('close')">取消</button>
        <button class="btn primary" :disabled="busy" @click="submit">校验并导入</button>
      </div>
    </aside>
  </div>
</template>
