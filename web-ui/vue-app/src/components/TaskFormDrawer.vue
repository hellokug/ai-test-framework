<script setup lang="ts">
/** 任务表单抽屉（新建 / 编辑 / 复制草稿三态，对齐 v1 bindTaskSubmit + openTaskEdit/saveTaskEdit）：
 * - 新建：场景→用例两级选择器，POST /functional/tasks + run；
 * - 编辑：pending 改首发配置 / 终态改参重跑，spec 以原 spec 打底表单字段覆盖（未识别键保留），
 *   保存 = PATCH，可「保存并运行」追加执行历史轮次；
 * - 复制：草稿态不建任务，「创建（并运行）」才 POST duplicate + PATCH 表单改动，取消不复制。
 * mock 模式打开可见表单，提交时拒绝（live 模式提示）。 */
import { computed, onMounted, reactive, ref } from "vue";
import { ensureLive, live } from "../api/client";
import * as F from "../api/functional";
import { mockScenarios, mockScripts } from "../data/mock";
import { shellScenesIn } from "../utils/scenarios";
import { toast } from "../stores/toast";
import type { ModelSource, Scenario, SecretEntry, Task, TaskSpec, TargetSpec } from "../types";
import ScenarioPicker, { type PickerSelection } from "./ScenarioPicker.vue";

const props = defineProps<{
  mode: "new" | "edit" | "copy";
  task?: Task | null;
  /** 新建态预填（脚本库「定向执行」）：圈选单一场景 + 该脚本行 id 全集 */
  prefill?: { scenario?: string; cases?: string[] } | null;
}>();
const emit = defineEmits<{ close: []; saved: [] }>();

const busy = ref(false);
const scenarios = ref<Scenario[]>([]);
const caseMap = reactive<Record<string, [string, string?][]>>({});
const versions = ref<string[]>([]);
const modelSources = ref<ModelSource[]>([]);
const secrets = ref<SecretEntry[]>([]);

const form = reactive({
  name: "",
  modelKey: "",
  version: "",
  timeout: "",
});
const custom = reactive({ baseUrl: "", modelName: "", keySel: "", keyEnv: "" });

/** 新建态：选择器对外选中集（scenes = all+part，cases = part 裸 id） */
const pickerSel = ref<PickerSelection>({ scenes: [], cases: [] });
/** 定向执行预填 → 选择器初始选中集（"场景.用例" 全 id） */
const pickerInitialSel = computed(() => {
  if (props.mode !== "new" || !props.prefill?.scenario || !props.prefill.cases?.length) return null;
  return props.prefill.cases.map((c) => `${props.prefill!.scenario}.${c}`);
});
/** 编辑/复制态：场景 chips + 用例 textarea（v1 taskEditDrawer 同款交互） */
const editScenes = ref<string[]>([]);
const casesText = ref("");
const addScene = ref("");

async function loadAssets(): Promise<void> {
  if (live.value) {
    const [sc, scripts, vers, sources, secs] = await Promise.all([
      F.listScenarios().catch(() => ({ count: 0, items: [] as Scenario[] })),
      F.listScripts().catch(() => ({ count: 0, items: [] as ScriptMetaLite[] })),
      F.listVersions().catch(() => ({ count: 0, items: [] as { version: string }[] })),
      F.loadModelSources(),
      F.listSecrets().catch(() => ({ count: 0, items: [] as SecretEntry[] })),
    ]);
    scenarios.value = sc.items;
    // 场景用例清单 = 脚本行索引按场景合并（对齐 v1 wireScripts → FT_CASES）
    for (const s of sc.items) caseMap[s.id] = [];
    for (const it of scripts.items) {
      caseMap[it.scenario] = [...(caseMap[it.scenario] || []), ...(it.row_index || [])];
    }
    versions.value = vers.items.map((v) => v.version);
    modelSources.value = sources;
    secrets.value = secs.items;
  } else {
    const sc = mockScenarios();
    const scripts = mockScripts();
    scenarios.value = sc.items;
    for (const s of sc.items) caseMap[s.id] = [];
    for (const it of scripts.items) {
      caseMap[it.scenario] = [...(caseMap[it.scenario] || []), ...(it.row_index || [])];
    }
    versions.value = ["v1.3.0-rc", "v1.2.0"];
    modelSources.value = [
      { key: "common:qwen2.5:3b", label: "qwen2.5:3b（预制）", target: { profile: "qwen2.5:3b" } },
      { key: "common:DeepSeek-V3", label: "DeepSeek-V3（预制）", target: { profile: "DeepSeek-V3" } },
    ];
    secrets.value = [{ name: "OPENAI_API_KEY", mask: "sk-…3f2a" }];
  }
}

interface ScriptMetaLite {
  scenario: string;
  row_index?: [string, string?][];
}

/** 目标模型预填：profile / 端点命中登记项则选中，否则落自定义面板回填（v1 同规则） */
function prefillTarget(target: TargetSpec | undefined): void {
  const hit =
    modelSources.value.find((s) => target?.profile && s.target.profile === target.profile) ||
    modelSources.value.find(
      (s) =>
        target?.type === "openai_compatible" &&
        s.target.base_url === (target.base_url || "") &&
        s.target.model === (target.model || ""),
    );
  if (hit) {
    form.modelKey = hit.key;
  } else {
    form.modelKey = "__custom__";
    custom.baseUrl = target?.base_url || "";
    custom.modelName = target?.model || "";
    if (target?.api_key_env) {
      custom.keySel = "__env__";
      custom.keyEnv = target.api_key_env;
    }
  }
}

async function init(): Promise<void> {
  await ensureLive(); // boot 探活就绪再取数，避免抽屉误走 mock 资产
  await loadAssets();
  if (props.mode === "new") {
    form.name = "";
    form.modelKey = modelSources.value[0]?.key ?? "__custom__";
    form.version = versions.value[0] ?? "";
    form.timeout = "";
    return;
  }
  const t = props.task;
  const spec: TaskSpec = t?.spec || {};
  form.name = props.mode === "copy" ? `${t?.name || "任务"} · 副本` : t?.name || "";
  form.version = spec.version || "";
  form.timeout = String(spec.extra?.timeout ?? "");
  editScenes.value = [...(spec.tools?.datasets || [])];
  casesText.value = (spec.tools?.cases || []).join("\n");
  if (!modelSources.value.length && !form.modelKey) form.modelKey = "__custom__";
  prefillTarget(spec.target);
  if (!form.modelKey) form.modelKey = modelSources.value[0]?.key ?? "__custom__";
}

onMounted(init);

function removeScene(s: string): void {
  editScenes.value = editScenes.value.filter((x) => x !== s);
}
function doAddScene(): void {
  const s = addScene.value.trim();
  if (!s) return;
  if (editScenes.value.includes(s)) {
    toast(`场景 ${s} 已在列表`, true);
    return;
  }
  editScenes.value.push(s);
  addScene.value = "";
}

async function createVersionInline(): Promise<void> {
  const version = (prompt("输入版本号（如 v1.3.0）：") || "").trim();
  if (!version) return;
  if (!live.value) {
    toast("创建版本需 live 模式（后端启动后）可用", true);
    return;
  }
  try {
    await F.createVersion(version);
    versions.value = [version, ...versions.value.filter((v) => v !== version)];
    form.version = version;
    toast(`版本已创建：${version}（「公共 · 版本管理」页可管理）`);
  } catch (err) {
    toast(`创建失败：${(err as Error).message}`, true);
  }
}

function buildTarget(): TargetSpec | null {
  if (form.modelKey === "__custom__") {
    const keyEnv = custom.keySel === "__env__" ? custom.keyEnv.trim() : custom.keySel;
    const target: TargetSpec = {
      type: "openai_compatible",
      base_url: custom.baseUrl.trim(),
      model: custom.modelName.trim(),
      ...(keyEnv ? { api_key_env: keyEnv } : {}),
    };
    if (!target.base_url || !target.model) {
      toast("自定义端点需填写 模型访问 url 与 模型名称", true);
      return null;
    }
    return target;
  }
  const src = modelSources.value.find((s) => s.key === form.modelKey);
  if (!src) {
    toast("目标模型已失效，请重新选择", true);
    return null;
  }
  return { ...src.target };
}

function validateCommon(): boolean {
  if (!form.name.trim()) {
    toast("任务名称必填（同域内唯一，便于列表检索）", true);
    return false;
  }
  if (!form.version.trim()) {
    toast("请选择被测版本（没有就点「＋ 新版本」就地创建）", true);
    return false;
  }
  return true;
}

async function submit(runAfter: boolean): Promise<void> {
  if (!live.value) {
    toast("该操作需 live 模式（后端启动后）可用", true);
    return;
  }
  const name = form.name.trim();
  const target = buildTarget();
  if (!validateCommon()) return;
  if (!target) return; // buildTarget 已 toast 具体原因
  const timeout = form.timeout.trim();
  busy.value = true;
  try {
    if (props.mode === "new") {
      const scenes = pickerSel.value.scenes;
      if (!scenes.length) {
        toast("请至少选择一个评估场景", true);
        return;
      }
      // 部分勾选的场景 → tools.cases 限定用例（场景内用例 id，不带场景前缀）
      const tools: NonNullable<TaskSpec["tools"]> = {
        tests_dir: "data/functional/scenarios",
        datasets: scenes,
      };
      if (pickerSel.value.cases.length) tools.cases = pickerSel.value.cases;
      const spec: TaskSpec = {
        module: "functional",
        engine: "pytest",
        version: form.version.trim(),
        target,
        tools,
      };
      spec.run_name = name;
      if (timeout) spec.extra = { timeout: Number(timeout) };
      const task = await F.createTask({ name, spec });
      await F.runTask(task.id);
      toast(`任务已发起：${task.id.slice(0, 8)}（运行中，任务列表可查）`);
    } else {
      const orig: TaskSpec = props.task?.spec || {};
      const scenes = editScenes.value;
      if (!scenes.length) {
        toast("至少保留一个场景", true);
        return;
      }
      // RISK: 空壳场景拦截——校验依赖 scenarios 列表加载成功；listScenarios
      // 失败静默兜底为空数组时该校验放行（退回引擎侧报错，文案带录入指引）
      const shells = shellScenesIn(scenes, scenarios.value);
      if (shells.length) {
        toast(
          `场景 ${shells.join("、")} 还没录入用例（引擎不可跑）——先到评估场景页录入脚本并保存，或从本任务移除这些场景`,
          true,
        );
        return;
      }
      const spec: TaskSpec = JSON.parse(JSON.stringify(orig)); // 原样打底，未识别字段不丢
      spec.version = form.version.trim();
      spec.target = target;
      const tools: NonNullable<TaskSpec["tools"]> = { ...(orig.tools || {}) };
      tools.datasets = [...scenes];
      const cases = casesText.value
        .split("\n")
        .map((s) => s.trim())
        .filter(Boolean);
      if (cases.length) tools.cases = cases;
      else delete tools.cases;
      spec.tools = tools;
      if (timeout) spec.extra = { ...(orig.extra || {}), timeout: Number(timeout) };
      else if (orig.extra && orig.extra.timeout !== undefined) {
        delete (spec.extra as Record<string, unknown>).timeout;
        if (!Object.keys(spec.extra || {}).length) delete spec.extra;
      }
      if (name) spec.run_name = name;
      else delete spec.run_name;
      if (props.mode === "copy") {
        // RISK: 网络 POST duplicate——从这一刻起才真建任务；随后 PATCH 表单改动。
        // 名字冲突时副本已按默认「· 副本」名留在列表（不静默回滚），改完重存即可
        const nt = await F.duplicateTask(props.task!.id);
        await F.patchTask(nt.id, { name, spec });
        if (runAfter) await F.runTask(nt.id);
        toast(`已复制为「${name}」（${nt.id.slice(0, 8)}，pending）`);
      } else {
        await F.patchTask(props.task!.id, { name: name || undefined, spec });
        if (runAfter) await F.runTask(props.task!.id);
        toast(
          runAfter
            ? `配置已保存，任务 ${props.task!.id.slice(0, 8)} 已发起运行（本轮追加进执行历史）`
            : `配置已保存（${props.task!.id.slice(0, 8)}，随时可运行，历史不受影响）`,
        );
      }
    }
    emit("saved");
    emit("close");
  } catch (err) {
    toast(
      `保存失败：${(err as Error).message}${
        /409/.test((err as Error).message)
          ? props.mode === "copy"
            ? "（副本已创建，改名/改参失败——修正后重存即补写，或到列表中处理该副本）"
            : "（任务正在运行中不可改，或名称与同域其他任务冲突）"
          : ""
      }`,
      true,
    );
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
        <div class="row">
          <h2>
            {{ mode === "new" ? "新建功能运行" : mode === "copy" ? "复制任务（草稿）" : "编辑任务" }}
          </h2>
          <div class="op" @click="$emit('close')">✕</div>
        </div>
        <div class="crumb">
          {{
            mode === "new"
              ? "选评估场景（全选 / 多选 / 散选子用例），后台生成 pytest 执行配置；结果按被测版本自动归档"
              : mode === "copy"
                ? "以源任务 spec 打底；点「创建副本」才真建任务，取消不复制"
                : "非运行中可改；终态任务「保存并运行」= 同一任务追加历史轮次"
          }}
        </div>
      </div>
      <div class="d-body">
        <div class="form-sec">
          <div class="sec-head"><span class="sec-num">1</span><b>基础配置</b><small>任务标识与被测对象</small></div>
          <div class="p-row">
            <span class="p-label">任务名称</span>
            <input v-model="form.name" class="in" placeholder="如 ft-regression-0930（必填，同域唯一）" />
          </div>
          <div class="p-row">
            <span class="p-label">目标模型</span>
            <select v-model="form.modelKey" class="in">
              <option v-for="m in modelSources" :key="m.key" :value="m.key">{{ m.label }}</option>
              <option value="__custom__">自定义（手填端点）</option>
            </select>
          </div>
          <div v-if="form.modelKey === '__custom__'" class="subpane">
            <div class="p-row">
              <span class="p-label">模型访问 url</span>
              <input v-model="custom.baseUrl" class="in" placeholder="如 http://10.1.2.3:8000/v1" />
            </div>
            <div class="p-row">
              <span class="p-label">模型名称</span>
              <input v-model="custom.modelName" class="in" placeholder="请求体 model 字段" />
            </div>
            <div class="p-row">
              <span class="p-label">鉴权密钥</span>
              <div class="keyrow">
                <select v-model="custom.keySel" class="in">
                  <option v-for="s in secrets" :key="s.name" :value="s.name">
                    {{ s.name }}{{ s.mask ? ` 🔑 ${s.mask}` : "" }}
                  </option>
                  <option value="__env__">仅环境变量（手填名字）</option>
                </select>
                <input
                  v-if="custom.keySel === '__env__'"
                  v-model="custom.keyEnv"
                  class="in"
                  placeholder="本机已有变量名，如 OPENAI_API_KEY"
                />
              </div>
            </div>
          </div>
          <div class="p-row">
            <span class="p-label">被测版本<i class="req">*</i></span>
            <div class="keyrow">
              <select v-model="form.version" class="in">
                <option v-for="v in versions" :key="v" :value="v">{{ v }}</option>
                <option v-if="!versions.length" value="">暂无版本 —— 点「＋ 新版本」创建</option>
              </select>
              <button class="btn sm" type="button" title="就地创建到全局版本管理，创建后立即选中" @click="createVersionInline">
                ＋ 新版本
              </button>
            </div>
          </div>
          <div class="p-row">
            <span class="p-label">超时（秒）</span>
            <input v-model="form.timeout" class="in" placeholder="缺省用引擎默认" />
          </div>
        </div>
        <div class="form-sec">
          <div class="sec-head">
            <span class="sec-num">2</span><b>评估场景选择</b>
            <small>{{ mode === "new" ? "全选 / 多选场景 · 勾场景 = 选中其全部子用例 · 展开可散选单条" : "场景 chips 增删 + 用例过滤（每行一条，不带场景前缀）" }}</small>
          </div>
          <ScenarioPicker
            v-if="mode === 'new'"
            :scenarios="scenarios"
            :case-map="caseMap"
            :initial-sel="pickerInitialSel"
            @select="pickerSel = $event"
          />
          <template v-else>
            <div class="chips-edit">
              <span v-for="s in editScenes" :key="s" class="chip on">
                {{ s }} <i class="x" title="移除" @click="removeScene(s)">✕</i>
              </span>
              <span v-if="!editScenes.length" class="faint">（无场景——至少保留一个）</span>
            </div>
            <div class="keyrow" style="margin-top: 8px">
              <input v-model="addScene" class="in" list="scene-ids" placeholder="添加场景 id…" />
              <button class="btn sm" type="button" @click="doAddScene">添加</button>
            </div>
            <datalist id="scene-ids">
              <option v-for="sc in scenarios" :key="sc.id" :value="sc.id">{{ sc.display_name }}</option>
            </datalist>
            <div class="p-row" style="margin-top: 10px">
              <span class="p-label">
                用例过滤
                <small class="faint">每行一条，不带场景前缀；留空 = 场景全量</small>
              </span>
              <textarea v-model="casesText" class="in" rows="4" placeholder="如 greet_basic&#10;role_follow" />
            </div>
          </template>
        </div>
      </div>
      <div class="d-foot">
        <button class="btn" :disabled="busy" @click="$emit('close')">取消</button>
        <button v-if="mode !== 'new'" class="btn" :disabled="busy" @click="submit(false)">
          {{ mode === "copy" ? "创建副本" : "保存" }}
        </button>
        <button class="btn primary" :disabled="busy" @click="submit(true)">
          {{ mode === "new" ? "创建并运行" : mode === "copy" ? "创建并运行" : "保存并运行" }}
        </button>
      </div>
    </aside>
  </div>
</template>

<style scoped>
/* 输入件统一撑满标签列右侧（与 PerfGenDrawer 同规）：右缘对齐、占位符不再截断；
 * keyrow 内 select/输入均分剩余宽（被测版本＋新版本按钮、鉴权密钥组合行） */
.p-row > .in,
.p-row > .keyrow { flex: 1 1 auto; min-width: 0; width: 100%; }
.p-row > .keyrow .in { flex: 1 1 auto; min-width: 0; }
</style>
