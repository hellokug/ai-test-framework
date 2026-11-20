<script setup lang="ts">
/** 脚本编辑抽屉（对齐 v1 newScriptDrawer + submitNewScript/openEditScript 全量语义）：
 * 场景归属（编辑态锁定）+ 脚本标识 + 1..N 数据行卡（行折叠/复制/jsonl 批量导入/
 * request 模板 + 工具库挂载 + 预览完整请求体/复制 curl/生成值占位符 5 类/
 * 断言 15 类 chips 参数行）→ POST / PATCH（保存时后端 harness.Case 真实校验）。 */
import { computed, onMounted, reactive, ref } from "vue";
import { ensureLive, live } from "../api/client";
import * as F from "../api/functional";
import { mockScenarios, mockTools } from "../data/mock";
import { toast } from "../stores/toast";
import type { CommonModel, Scenario, ScriptRow, ToolEntry } from "../types";

const props = defineProps<{
  /** 编辑模式：脚本 id（PATCH，场景/脚本 id 不可改） */
  editScriptId?: string | null;
  /** 编辑回填数据（定位直达时由页面先 GET 好传入，省一次请求） */
  presetScript?: { scenario: string; name?: string; case_type?: string; external_ref?: string; rows?: ScriptRow[] } | null;
  /** 新建模式预选场景（场景卡「＋ 脚本」） */
  presetScenario?: string;
  /** 定位高亮的行 id（用例明细「编辑」直达） */
  revealRowId?: string | null;
}>();
const emit = defineEmits<{ close: []; saved: [] }>();

const NS_ROW_TYPES = ["基础", "边界", "异常", "兼容", "bad case"];
const NS_ROW_LEVELS = ["P0", "P1", "P2", "P3"];
const NS_REQ_TEMPLATE = {
  messages: [
    { role: "system", content: "你是一个有帮助的助手。" },
    { role: "user", content: "在这里填写用户输入" },
  ],
  temperature: 0,
  max_tokens: 512,
  stream: false,
};

/* ---------------- 断言定义（chips 白名单 = 引擎 expect 键族） ---------------- */

interface AssertDef {
  key: string;
  label: string;
  hasRel?: string[];
  hasPath?: boolean;
  hasVal?: string;
  valSelect?: string[];
  icb?: boolean;
}

const ASSERT_DEFS: AssertDef[] = [
  { key: "http_status", label: "http_status", hasRel: ["eq", "neq", "gte", "lte", "in"], hasVal: "200（∈ 逗号分隔）" },
  { key: "json", label: "JSON 字段", hasPath: true, hasRel: ["eq", "neq", "in", "contains", "len", "type"], hasVal: "期望值（∈ 逗号分隔）" },
  { key: "contains", label: "包含关键词", hasVal: "关键词", icb: true },
  { key: "not_contains", label: "不含关键词", hasVal: "不得出现的关键词" },
  { key: "nonempty", label: "非空" },
  { key: "no_leak", label: "no_leak 无泄漏" },
  { key: "finish_reason", label: "finish_reason", valSelect: ["stop", "length", "tool_calls", "content_filter"] },
  { key: "sse_done", label: "sse_done" },
  { key: "chunks_min", label: "最少块数", hasVal: "2" },
  { key: "tool", label: "指定工具被调用", hasVal: "函数名" },
  { key: "tool_args_contains", label: "工具参数包含", hasVal: "参数中须包含的文本" },
  { key: "no_tool", label: "不发起工具调用" },
  { key: "no_garbled", label: "无乱码" },
  { key: "no_repeat", label: "无复读" },
  { key: "resp", label: "错误体字段", hasPath: true, hasRel: ["eq", "contains", "len", "type", "nonempty"], hasVal: "期望值（非空可留空）" },
];
const REL_LABEL: Record<string, string> = { eq: "==", neq: "!=", in: "∈", contains: "包含", len: "长度", type: "类型", gte: "≥", lte: "≤", nonempty: "非空" };

/* ---------------- 生成值占位符定义 ---------------- */

const VAR_KINDS = [
  { kind: "garbled", label: "乱码" },
  { kind: "random_string", label: "定长字符串" },
  { kind: "random_number", label: "随机数字" },
  { kind: "random_choice", label: "随机选项" },
  { kind: "haystack", label: "长文埋码" },
] as const;
type VarKind = (typeof VAR_KINDS)[number]["kind"];

/* ---------------- 行卡状态 ---------------- */

interface AssertLine {
  key: string;
  rel: string;
  path: string;
  val: string;
  icb: boolean;
}

interface VarLine {
  name: string;
  kind: VarKind;
  length: string;
  charset: string;
  min: string;
  max: string;
  options: string;
  chars: string;
  keyAt: string;
  key: string;
  seed: string;
}

interface RowCard {
  key: number;
  id: string;
  caseId: string;
  type: string;
  level: string;
  desc: string;
  reqText: string;
  asserts: AssertLine[];
  vars: VarLine[];
  collapsed: boolean;
  previewOpen: boolean;
}

let rowKeySeq = 0;
function newRowCard(): RowCard {
  return {
    key: ++rowKeySeq,
    id: "",
    caseId: "",
    type: "",
    level: "",
    desc: "",
    reqText: "",
    asserts: [],
    vars: [],
    collapsed: false,
    previewOpen: false,
  };
}

const scenarios = ref<Scenario[]>([]);
const tools = ref<ToolEntry[]>([]);
const presets = ref<CommonModel[]>([]);
const busy = ref(false);
const jsonlOpen = ref(false);
const jsonlText = ref("");

const head = reactive({
  scenarioId: "",
  scriptId: "",
  name: "",
  caseType: "基础",
  externalRef: "",
});
const rows = ref<RowCard[]>([newRowCard()]);

const isEdit = computed(() => !!props.editScriptId);

/* ---------------- request ⇄ 行存储（harness.Case 平铺形状） ---------------- */

function splitRequest(req: Record<string, unknown>): ScriptRow {
  const p = { ...req };
  const out: Record<string, unknown> = {};
  if ("messages" in p) {
    out.messages = p.messages;
    delete p.messages;
  } else {
    out.messages = [];
    p._omit_messages = true;
  }
  if ("tools" in p) {
    out.tools = p.tools;
    delete p.tools;
  }
  if (Object.keys(p).length) out.params = p;
  return out as ScriptRow;
}

function mergeRequest(row: ScriptRow): Record<string, unknown> {
  const p = { ...(row.params || {}) } as Record<string, unknown>;
  const req: Record<string, unknown> = {};
  if (p._omit_messages) delete p._omit_messages;
  else req.messages = row.messages ?? [];
  Object.assign(req, p);
  if (row.tools) req.tools = row.tools;
  return req;
}

/* ---------------- expect ⇄ 断言行 ---------------- */

function parseExpect(expect: Record<string, unknown>): AssertLine[] {
  const lines: AssertLine[] = [];
  const push = (key: string, extra: Partial<AssertLine> = {}) =>
    lines.push({ key, rel: "", path: "", val: "", icb: false, ...extra });
  const e = expect as Record<string, unknown>;
  if (e.http_status !== undefined) {
    const hs = e.http_status;
    if (hs && typeof hs === "object") {
      const [op, val] = Object.entries(hs as Record<string, unknown>)[0];
      push("http_status", { rel: op, val: Array.isArray(val) ? val.join(",") : String(val) });
    } else push("http_status", { rel: "eq", val: String(hs) });
  }
  const j = e.json as Record<string, unknown> | undefined;
  if (j && typeof j === "object") {
    const rel =
      j.eq !== undefined ? ["eq", JSON.stringify(j.eq)] :
      j.neq !== undefined ? ["neq", JSON.stringify(j.neq)] :
      j.in !== undefined ? ["in", (j.in as unknown[]).join(",")] :
      j.len !== undefined ? ["len", String(j.len)] :
      j.contains !== undefined ? ["contains", String(j.contains)] :
      ["type", String(j.type || "")];
    push("json", { path: String(j.path || ""), rel: rel[0], val: rel[1] });
  }
  if (e.contains !== undefined) push("contains", { val: String(e.contains), icb: !!e.ignore_case });
  if (e.not_contains !== undefined) push("not_contains", { val: String(e.not_contains) });
  if (e.finish_reason !== undefined) push("finish_reason", { val: String(e.finish_reason) });
  if (e.chunks_min !== undefined) push("chunks_min", { val: String(e.chunks_min) });
  if (e.tool !== undefined) push("tool", { val: String(e.tool) });
  if (e.tool_args_contains !== undefined) push("tool_args_contains", { val: String(e.tool_args_contains) });
  const r = e.resp as Record<string, unknown> | undefined;
  if (r && typeof r === "object") {
    const rel =
      r.eq !== undefined ? ["eq", JSON.stringify(r.eq)] :
      r.contains !== undefined ? ["contains", String(r.contains)] :
      r.len !== undefined ? ["len", String(r.len)] :
      r.type !== undefined ? ["type", String(r.type)] :
      ["nonempty", ""];
    push("resp", { path: String(r.path || ""), rel: rel[0], val: rel[1] });
  }
  if (e.no_tool) push("no_tool");
  if (e.no_garbled) push("no_garbled");
  if (e.no_repeat) push("no_repeat");
  if (e.nonempty) push("nonempty");
  if (e.no_leak) push("no_leak");
  if (e.sse_done) push("sse_done");
  return lines;
}

function looseVal(s: string): unknown {
  try {
    return JSON.parse(s);
  } catch {
    return s;
  }
}

/** 断言行 → expect 对象（带行级校验，报错带行标题；口径对齐 v1 submitNewScript） */
function buildExpect(card: RowCard, title: string): Record<string, unknown> {
  const expect: Record<string, unknown> = {};
  for (const a of card.asserts) {
    if (a.key === "http_status") {
      const raws = a.val.trim() || "200";
      const nums = raws.split("，").join(",").split(",").map((s) => Number(s.trim()));
      if (nums.some((n) => !Number.isInteger(n) || n < 100 || n > 599)) {
        throw new Error(`${title}：http_status 须为 100-599 的整数（∈ 逗号分隔多值）`);
      }
      expect.http_status = a.rel === "eq" || !a.rel ? nums[0] : { [a.rel]: a.rel === "in" ? nums : nums[0] };
    } else if (a.key === "json" || a.key === "resp") {
      const path = a.path.trim();
      if (!path) throw new Error(`${title}：${a.key === "json" ? "JSON 字段" : "错误体字段"}断言须填字段路径`);
      const spec: Record<string, unknown> = { path };
      const rel = a.rel || "eq";
      if (rel === "len") {
        const n = Number(a.val.trim());
        if (!a.val.trim() || !Number.isInteger(n) || n < 0) throw new Error(`${title}：字段 ${path} 的长度须为 ≥0 整数`);
        spec.len = n;
      } else if (rel === "in") {
        const opts = a.val.split("，").join(",").split(",").map((s) => looseVal(s.trim())).filter((s) => s !== "");
        if (!opts.length) throw new Error(`${title}：字段 ${path} 的 ∈ 至少 1 个候选值（逗号分隔）`);
        spec.in = opts;
      } else if (rel === "type") {
        if (!["str", "int", "list", "dict"].includes(a.val.trim())) {
          throw new Error(`${title}：字段 ${path} 的类型须为 str/int/list/dict`);
        }
        spec.type = a.val.trim();
      } else if (rel === "eq" || rel === "neq") {
        if (!a.val.trim()) throw new Error(`${title}：字段 ${path} 期望值不能为空`);
        spec[rel] = looseVal(a.val.trim());
      } else if (rel === "contains") {
        if (!a.val.trim()) throw new Error(`${title}：字段 ${path} 的包含关键词不能为空`);
        spec.contains = a.val.trim();
      } else if (rel === "nonempty") {
        spec.nonempty = true;
      }
      expect[a.key] = spec;
    } else if (a.key === "contains") {
      if (!a.val.trim()) throw new Error(`${title}：包含关键词须填关键词`);
      expect.contains = a.val.trim();
      if (a.icb) expect.ignore_case = true;
    } else if (a.key === "not_contains") {
      if (!a.val.trim()) throw new Error(`${title}：不含关键词须填关键词`);
      expect.not_contains = a.val.trim();
    } else if (a.key === "chunks_min") {
      const n = Number(a.val.trim());
      if (!Number.isInteger(n) || n < 1) throw new Error(`${title}：最少块数须为 ≥1 的整数（SSE chunk 数下限）`);
      expect.chunks_min = n;
    } else if (a.key === "tool") {
      if (!a.val.trim()) throw new Error(`${title}：指定工具被调用须填函数名`);
      expect.tool = a.val.trim();
    } else if (a.key === "tool_args_contains") {
      if (!a.val.trim()) throw new Error(`${title}：工具参数包含须填文本`);
      expect.tool_args_contains = a.val.trim();
    } else if (a.key === "finish_reason") {
      expect.finish_reason = a.val || "stop";
    } else {
      // no_tool / no_garbled / no_repeat / nonempty / no_leak / sse_done：命中即过
      expect[a.key] = true;
    }
  }
  return expect;
}

/* ---------------- vars ⇄ 占位符行 ---------------- */

function parseVars(vars: Record<string, Record<string, unknown>> | undefined): VarLine[] {
  const out: VarLine[] = [];
  for (const [name, spec] of Object.entries(vars || {})) {
    const kind = (Object.keys(spec)[0] || "garbled") as VarKind;
    const kw = (spec[kind] || {}) as Record<string, unknown>;
    const s = (v: unknown) => (v === undefined || v === null ? "" : String(v));
    out.push({
      name,
      kind,
      length: s(kw.length),
      charset: s(kw.charset) || "alnum",
      min: s(kw.min),
      max: s(kw.max),
      options: Array.isArray(kw.options) ? kw.options.join(",") : s(kw.options),
      chars: s(kw.chars),
      keyAt: s(kw.key_at),
      key: s(kw.key),
      seed: s(kw.seed),
    });
  }
  return out;
}

function buildVars(card: RowCard, title: string): Record<string, Record<string, unknown>> | undefined {
  if (!card.vars.length) return undefined;
  const vars: Record<string, Record<string, unknown>> = {};
  for (const v of card.vars) {
    const intOf = (raw: string, label: string) => {
      const n = Number(raw.trim());
      if (raw.trim() === "" || !Number.isInteger(n)) throw new Error(`${title}：{${v.name}} ${label} 须为整数`);
      return n;
    };
    let spec: Record<string, unknown>;
    if (v.kind === "garbled") spec = { length: intOf(v.length, "长度") };
    else if (v.kind === "random_string") spec = { length: intOf(v.length, "长度"), charset: v.charset || "alnum" };
    else if (v.kind === "random_number") spec = { min: intOf(v.min, "min"), max: intOf(v.max, "max") };
    else if (v.kind === "random_choice") {
      const opts = v.options.split("，").join(",").split(",").map((s) => s.trim()).filter(Boolean);
      if (!opts.length) throw new Error(`${title}：{${v.name}} 候选至少 1 项（逗号分隔）`);
      spec = { options: opts };
    } else {
      const ka = Number(v.keyAt || 0.5);
      if (!(ka >= 0 && ka <= 1)) throw new Error(`${title}：{${v.name}} 埋码位置须在 [0,1]`);
      spec = { chars: intOf(v.chars, "字符量"), key_at: ka, key: v.key.trim() };
      if (!spec.key) throw new Error(`${title}：{${v.name}} 埋码关键词不能为空`);
    }
    if (v.seed.trim() !== "") {
      const seed = Number(v.seed.trim());
      if (!Number.isInteger(seed)) throw new Error(`${title}：{${v.name}} seed 须为整数（留空 = 每次执行新随机值）`);
      spec.seed = seed;
    }
    vars[v.name] = { [v.kind]: spec };
  }
  return vars;
}

/* ---------------- 行卡操作 ---------------- */

function assertDefOf(key: string): AssertDef {
  return ASSERT_DEFS.find((d) => d.key === key)!;
}
function toggleAssert(card: RowCard, def: AssertDef): void {
  const i = card.asserts.findIndex((a) => a.key === def.key);
  if (i >= 0) card.asserts.splice(i, 1);
  else card.asserts.push({ key: def.key, rel: def.hasRel?.[0] || "", path: "", val: def.valSelect?.[0] || "", icb: false });
}
function assertOn(card: RowCard, key: string): boolean {
  return card.asserts.some((a) => a.key === key);
}

function addRow(): void {
  const card = newRowCard();
  rows.value.forEach((r) => (r.collapsed = true));
  rows.value.push(card);
}
function copyRow(card: RowCard): void {
  const clone: RowCard = { ...JSON.parse(JSON.stringify(card)), key: ++rowKeySeq, id: "", collapsed: false };
  rows.value.forEach((r) => (r.collapsed = true));
  rows.value.splice(rows.value.indexOf(card) + 1, 0, clone);
  toast("已复制一行——改参数即可成新变体");
}
function delRow(card: RowCard): void {
  if (rows.value.length <= 1) {
    toast("至少保留 1 行数据（数据行 1..N）", true);
    return;
  }
  rows.value = rows.value.filter((r) => r.key !== card.key);
}

function fillTemplate(card: RowCard): void {
  if (card.reqText.trim() && !confirm("用模板覆盖当前 request？")) return;
  card.reqText = JSON.stringify(NS_REQ_TEMPLATE, null, 2);
}
function addTool(card: RowCard, name: string): void {
  if (!name) return;
  let req: Record<string, unknown>;
  try {
    req = card.reqText.trim() ? JSON.parse(card.reqText) : JSON.parse(JSON.stringify(NS_REQ_TEMPLATE));
  } catch {
    toast("request 不是合法 JSON，先修正再添加工具", true);
    return;
  }
  req.tools = Array.isArray(req.tools) ? req.tools : [];
  if (!(req.tools as unknown[]).includes(name)) (req.tools as unknown[]).push(name);
  card.reqText = JSON.stringify(req, null, 2);
}

function addVar(card: RowCard, kind: VarKind): void {
  const used = new Set(card.vars.map((v) => v.name));
  let n = 1;
  while (used.has(`g${n}`)) n += 1;
  const name = `g${n}`;
  const dflt: Record<VarKind, Partial<VarLine>> = {
    garbled: { length: "64" },
    random_string: { length: "32", charset: "alnum" },
    random_number: { min: "0", max: "100" },
    random_choice: { options: "" },
    haystack: { chars: "16000", keyAt: "0.5", key: "" },
  };
  card.vars.push({
    name,
    kind,
    length: "",
    charset: "alnum",
    min: "",
    max: "",
    options: "",
    chars: "",
    keyAt: "",
    key: "",
    seed: "",
    ...dflt[kind],
  });
  const ph = `{${name}}`;
  if (!card.reqText.trim()) {
    const tpl = JSON.parse(JSON.stringify(NS_REQ_TEMPLATE)) as typeof NS_REQ_TEMPLATE;
    tpl.messages[tpl.messages.length - 1].content = ph;
    card.reqText = JSON.stringify(tpl, null, 2);
  } else {
    card.reqText += ph; // 追加到末尾（textarea 无光标句柄，追加不破坏 JSON 太多）
  }
}
function delVar(card: RowCard, v: VarLine): void {
  card.reqText = card.reqText.split(`{${v.name}}`).join("");
  card.vars = card.vars.filter((x) => x !== v);
}

/* ---------------- jsonl 批量导入 ---------------- */

function rowFromData(data: ScriptRow): RowCard {
  const card = newRowCard();
  card.id = String(data.id || "");
  card.caseId = String(data.case_id || "");
  card.type = String(data.type || "");
  card.level = String(data.level || "");
  card.desc = String(data.desc || "");
  card.reqText = JSON.stringify(mergeRequest(data), null, 2);
  card.asserts = parseExpect((data.expect || {}) as Record<string, unknown>);
  card.vars = parseVars(data.vars);
  return card;
}

function parseJsonl(): void {
  const lines = jsonlText.value.split("\n");
  const parsed: ScriptRow[] = [];
  for (let i = 0; i < lines.length; i++) {
    const s = lines[i].trim();
    if (!s) continue;
    let obj: unknown;
    try {
      obj = JSON.parse(s);
    } catch (e) {
      toast(`第 ${i + 1} 行解析失败：${(e as Error).message}`, true);
      return;
    }
    if (typeof obj !== "object" || obj === null || Array.isArray(obj)) {
      toast(`第 ${i + 1} 行须为 JSON 对象`, true);
      return;
    }
    parsed.push(obj as ScriptRow);
  }
  if (!parsed.length) {
    toast("没有可导入的行（每行一个 JSON 对象）", true);
    return;
  }
  rows.value = parsed.map(rowFromData);
  if (rows.value.length > 1) rows.value.forEach((r) => (r.collapsed = true));
  jsonlOpen.value = false;
  toast(`已导入 ${parsed.length} 行——审阅后保存`);
}

/* ---------------- 预览（完整请求体 + curl） ---------------- */

const previewModel = ref("");

function buildBody(card: RowCard, model: string): { body?: Record<string, unknown>; error?: string } {
  let req: Record<string, unknown> = {};
  if (card.reqText.trim()) {
    try {
      req = JSON.parse(card.reqText);
    } catch (e) {
      return { error: `request JSON 解析失败：${(e as Error).message}` };
    }
  }
  const body: Record<string, unknown> = { model, ...req };
  if (Array.isArray(body.tools)) {
    body.tools = (body.tools as unknown[]).map((x) =>
      typeof x === "string" ? tools.value.find((t) => t.name === x)?.schema ?? { __unknown_tool: x } : x,
    );
  }
  return { body };
}

function previewText(card: RowCard): string {
  const preset = presets.value.find((p) => p.name === previewModel.value);
  const { body, error } = buildBody(card, preset?.model || "target-model");
  return error || JSON.stringify(body, null, 2);
}
function previewCurl(card: RowCard): string {
  const preset = presets.value.find((p) => p.name === previewModel.value);
  const json = previewText(card);
  const base = (preset?.base_url || "https://target.example/v1").replace(/[/]+$/, "");
  const url = base.endsWith("/chat/completions") ? base : `${base}/chat/completions`;
  const auth = `Authorization: Bearer your-api-key`;
  const BQ = "\\";
  return [
    `curl -X POST "${url}"`,
    `  -H "Content-Type: application/json"`,
    `  -H "${auth}"`,
    `  -d '${json.split("'").join(BQ + "'")}'`,
  ].join(` ${BQ}\n`);
}

function copyPreview(card: RowCard, what: "json" | "curl"): void {
  void navigator.clipboard
    .writeText(what === "curl" ? previewCurl(card) : previewText(card))
    .then(() => toast("已复制 ✓"))
    .catch(() => toast("复制失败（剪贴板权限）", true));
}

/* ---------------- 初始化与提交 ---------------- */

function fillFromScript(t: NonNullable<typeof props.presetScript>): void {
  head.scenarioId = t.scenario;
  head.scriptId = props.editScriptId || "";
  head.name = t.name || "";
  head.caseType = t.case_type || "基础";
  head.externalRef = t.external_ref || "";
  rows.value = (t.rows && t.rows.length ? t.rows : [{} as ScriptRow]).map(rowFromData);
  if (rows.value.length > 1) rows.value.forEach((r) => (r.collapsed = true));
  if (props.revealRowId) {
    const hit = rows.value.find((r) => r.id === props.revealRowId);
    if (hit) {
      rows.value.forEach((r) => (r.collapsed = true));
      hit.collapsed = false;
      setTimeout(() => {
        document.querySelector(".ns-row.hl")?.scrollIntoView({ behavior: "smooth", block: "center" });
      }, 100);
    }
  }
}

onMounted(async () => {
  await ensureLive();
  if (live.value) {
    const [sc, tl, pv] = await Promise.all([
      F.listScenarios().catch(() => ({ count: 0, items: [] as Scenario[] })),
      F.listTools().catch(() => ({ count: 0, items: [] as ToolEntry[] })),
      F.listCommonModels().catch(() => ({ count: 0, items: [] as CommonModel[] })),
    ]);
    scenarios.value = sc.items;
    tools.value = tl.items;
    presets.value = pv.items;
  } else {
    scenarios.value = mockScenarios().items;
    tools.value = mockTools().items;
    presets.value = [{ name: "qwen2.5:3b", model: "qwen2.5:3b", base_url: "http://127.0.0.1:11434/v1" }];
  }
  previewModel.value = presets.value[0]?.name || "";
  if (props.presetScript) {
    fillFromScript(props.presetScript);
    return;
  }
  if (isEdit.value && props.editScriptId) {
    try {
      const t = await F.getScript(props.editScriptId);
      fillFromScript(t);
    } catch (err) {
      toast(`打开编辑失败：${(err as Error).message}`, true);
      emit("close");
    }
    return;
  }
  if (props.presetScenario) head.scenarioId = props.presetScenario;
});

async function submit(): Promise<void> {
  if (!live.value) {
    toast("该操作需 live 模式（后端启动后）可用", true);
    return;
  }
  try {
    const payload: Record<string, unknown> = {
      name: head.name.trim(),
      case_type: head.caseType,
      external_ref: head.externalRef.trim(),
      rows: [] as ScriptRow[],
    };
    if (isEdit.value) {
      payload.script_id = props.editScriptId;
    } else {
      payload.scenario_id = head.scenarioId.trim();
      payload.script_id = head.scriptId.trim();
      if (!payload.scenario_id) throw new Error("请先选择评估场景（先场景后用例）");
      if (!payload.script_id) throw new Error("请填写脚本 id（英文编号）");
    }
    if (!payload.name) throw new Error("请填写脚本名称（中文名称）");
    const outRows: ScriptRow[] = [];
    for (let i = 0; i < rows.value.length; i++) {
      const card = rows.value[i];
      const title = `行 ${i + 1}`;
      const desc = card.desc.trim() || `变体 ${outRows.length + 1}`;
      if (!card.reqText.trim()) throw new Error(`${title}：request 不能为空（点「填入模板」开始）`);
      let req: Record<string, unknown>;
      try {
        req = JSON.parse(card.reqText);
      } catch (e) {
        throw new Error(`${title}：request 不是合法 JSON：${(e as Error).message}`);
      }
      if (typeof req !== "object" || req === null || Array.isArray(req)) {
        throw new Error(`${title}：request 须为 JSON 对象`);
      }
      const row: ScriptRow = { desc, ...splitRequest(req) };
      if (card.id.trim()) row.id = card.id.trim();
      if (card.caseId.trim()) row.case_id = card.caseId.trim();
      if (card.type) row.type = card.type;
      if (card.level) row.level = card.level;
      const expect = buildExpect(card, desc);
      if (!Object.keys(expect).length) {
        throw new Error(`${desc}：至少选择 1 个断言（评估方法必填，空断言=恒过无意义）`);
      }
      row.expect = expect;
      const vars = buildVars(card, title);
      if (vars) row.vars = vars;
      outRows.push(row);
    }
    payload.rows = outRows;
    busy.value = true;
    // RISK: 网络 POST/PATCH——物化场景目录下脚本文件并重派生 cases.jsonl；编辑为整体替换
    const saved = isEdit.value
      ? await F.patchScript(props.editScriptId!, payload)
      : await F.createScript(payload as unknown as Parameters<typeof F.createScript>[0]);
    toast(
      isEdit.value
        ? `已更新脚本 ${saved.id}（${saved.row_count} 行，cases.jsonl 已重派生）`
        : `已创建脚本 ${saved.id}（${saved.row_count} 行，cases.jsonl 已重派生）`,
    );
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
    <aside class="drawer drawer-xl">
      <div class="d-head">
        <div class="row">
          <h2>{{ isEdit ? `编辑脚本 · ${editScriptId}` : "新建脚本（从 0）" }}</h2>
          <div class="op" @click="$emit('close')">✕</div>
        </div>
        <div class="crumb">
          1 脚本 = 1 jsonl 文件 · N 行 = 变体 · 保存时逐行过 harness.Case 真实校验 · 执行 = 任务选场景或行内定向执行
        </div>
      </div>
      <div class="d-body">
        <div class="form-sec">
          <div class="sec-head"><span class="sec-num">1</span><b>归属与标识</b></div>
          <div class="p-row">
            <span class="p-label">评估场景<i class="req">*</i></span>
            <select v-model="head.scenarioId" class="in" style="max-width: 380px" :disabled="isEdit">
              <option value="">请选择评估场景…</option>
              <option v-for="s in scenarios" :key="s.id" :value="s.id">{{ s.id }} · {{ s.display_name }}</option>
            </select>
          </div>
          <div class="p-row">
            <span class="p-label">脚本 id<i class="req">*</i></span>
            <input v-model="head.scriptId" class="in mono" placeholder="英文编号（= jsonl 文件名，全平台唯一）" style="max-width: 380px" :disabled="isEdit" />
          </div>
          <div class="p-row">
            <span class="p-label">脚本名称<i class="req">*</i></span>
            <input v-model="head.name" class="in" placeholder="中文名称（测试意图）" style="max-width: 380px" />
          </div>
          <div class="p-row">
            <span class="p-label">类型标签</span>
            <select v-model="head.caseType" class="in" style="max-width: 200px">
              <option>基础</option><option>边界</option><option>异常</option><option>兼容</option><option>迁移</option>
            </select>
          </div>
          <div class="p-row">
            <span class="p-label">外部用例编号</span>
            <input v-model="head.externalRef" class="in mono" placeholder="外部用例平台编号（映射键，可留空）" style="max-width: 380px" />
          </div>
        </div>

        <div class="form-sec">
          <div class="sec-head" style="justify-content: space-between; width: 100%">
            <span style="display: flex; align-items: baseline; gap: 9px">
              <span class="sec-num">2</span><b>数据行（1..N）</b><small>行折叠审阅 · 复制行成变体 · jsonl 批量导入</small>
            </span>
            <span style="display: flex; gap: 6px">
              <button class="btn sm" type="button" @click="jsonlOpen = !jsonlOpen">{{ jsonlOpen ? "收起 jsonl 导入" : "从 jsonl 导入行" }}</button>
              <button class="btn sm primary" type="button" @click="addRow">＋ 添加一行</button>
            </span>
          </div>
          <div v-if="jsonlOpen" style="margin-bottom: 12px">
            <textarea v-model="jsonlText" class="in" rows="6" spellcheck="false" placeholder="每行一个 JSON 对象（行存储形状：id/desc/messages/tools/params/expect/vars）" />
            <div style="margin-top: 6px; display: flex; gap: 8px; align-items: center">
              <button class="btn sm primary" type="button" @click="parseJsonl">解析并回填全部行</button>
              <span class="faint" style="font-size: 11px">导入会替换当前全部行卡（可审阅后再保存）</span>
            </div>
          </div>

          <div
            v-for="(card, i) in rows"
            :key="card.key"
            class="ns-row"
            :data-collapsed="card.collapsed ? '1' : '0'"
            :class="{ hl: revealRowId && card.id === revealRowId }"
          >
            <div class="ns-row-head" @click="card.collapsed = !card.collapsed">
              <span class="ns-fold" :class="{ open: !card.collapsed }">▶</span>
              <span style="font-weight: 650">行 {{ i + 1 }}</span>
              <div class="ns-sum">
                <div class="ns-sum-l1">
                  <span class="tag mono" :style="{ opacity: card.id ? 1 : 0.55 }">{{ card.id || "id 自动" }}</span>
                  <span v-if="card.caseId" class="tag mono">{{ card.caseId }}</span>
                  <span v-if="card.type" class="tag">{{ card.type }}</span>
                  <span v-if="card.level" class="tag">{{ card.level }}</span>
                  <span class="ns-sum-meta">
                    <span :class="card.reqText.trim() ? 'ok' : 'warn'">request {{ card.reqText.trim() ? "✓" : "空" }}</span>
                    <span>断言 {{ card.asserts.length }}</span>
                    <span v-if="card.vars.length">占位符 {{ card.vars.length }}</span>
                  </span>
                </div>
                <div class="ns-row-desc" :title="card.desc">{{ card.desc || "（未填描述）" }}</div>
              </div>
              <button class="btn sm" type="button" title="复制此行（行 id 清空，其余照搬）" @click.stop="copyRow(card)">复制此行</button>
              <button class="btn sm" type="button" title="删除此行（至少保留 1 行）" @click.stop="delRow(card)">删除此行</button>
            </div>
            <div class="ns-row-body">
              <div class="ns-grid4">
                <div class="ns-field">
                  <label>行 id</label>
                  <input v-model="card.id" class="in mono" placeholder="留空自动生成" />
                </div>
                <div class="ns-field">
                  <label>用例 id</label>
                  <input v-model="card.caseId" class="in mono" placeholder="如 TC-1024" />
                </div>
                <div class="ns-field">
                  <label>类型</label>
                  <select v-model="card.type" class="in">
                    <option value="">—</option>
                    <option v-for="t in NS_ROW_TYPES" :key="t" :value="t">{{ t }}</option>
                  </select>
                </div>
                <div class="ns-field">
                  <label>等级</label>
                  <select v-model="card.level" class="in">
                    <option value="">—</option>
                    <option v-for="l in NS_ROW_LEVELS" :key="l" :value="l">{{ l }}</option>
                  </select>
                </div>
              </div>
              <div class="ns-field">
                <label>描述</label>
                <input v-model="card.desc" class="in" placeholder="这一行测什么，如：超长输入 64k 应返回 400" />
              </div>
              <div class="ns-field">
                <label>
                  request（请求体 JSON）
                  <button class="btn sm" type="button" @click="fillTemplate(card)">填入模板</button>
                  <select class="in" style="width: auto; max-width: 260px" @change="addTool(card, ($event.target as HTMLSelectElement).value); ($event.target as HTMLSelectElement).value = ''">
                    <option value="">＋ 从工具库添加…</option>
                    <option v-for="t in tools" :key="t.name" :value="t.name">{{ t.name }}{{ t.description ? ` · ${t.description}` : "" }}</option>
                  </select>
                </label>
                <textarea v-model="card.reqText" class="in" rows="9" spellcheck="false" placeholder="点「填入模板」开始，基于模板修改" />
              </div>
              <div class="ns-field">
                <label>生成值占位符（执行时替换；seed 留空 = 每次新随机值）</label>
                <div style="display: flex; flex-direction: column; gap: 6px">
                  <div v-for="v in card.vars" :key="v.name" class="ns-var-line">
                    <span class="tag mono">{{ "{" + v.name + "}" }}</span>
                    <span class="tag">{{ VAR_KINDS.find(k => k.kind === v.kind)?.label }}</span>
                    <template v-if="v.kind === 'garbled'">长度 <input v-model="v.length" class="in" style="width: 70px" /></template>
                    <template v-else-if="v.kind === 'random_string'">
                      长度 <input v-model="v.length" class="in" style="width: 70px" />
                      字符集 <select v-model="v.charset" class="in" style="width: auto"><option>alnum</option><option>letters</option><option>digits</option><option>hex</option></select>
                    </template>
                    <template v-else-if="v.kind === 'random_number'">
                      min <input v-model="v.min" class="in" style="width: 60px" /> max <input v-model="v.max" class="in" style="width: 60px" />
                    </template>
                    <template v-else-if="v.kind === 'random_choice'">候选（逗号分隔）<input v-model="v.options" class="in" style="width: 170px" /></template>
                    <template v-else>
                      字符量 <input v-model="v.chars" class="in" style="width: 80px" />
                      埋码位置 <input v-model="v.keyAt" class="in" style="width: 60px" />
                      埋码句 <input v-model="v.key" class="in" style="width: 130px" placeholder="取回关键词" />
                    </template>
                    <template v-if="v.kind !== 'haystack'">seed<input v-model="v.seed" class="in" style="width: 60px" placeholder="随机" /></template>
                    <button class="btn sm" type="button" style="margin-left: auto" @click="delVar(card, v)">移除</button>
                  </div>
                </div>
                <div style="display: flex; gap: 6px; margin-top: 6px; flex-wrap: wrap">
                  <button v-for="k in VAR_KINDS" :key="k.kind" class="btn sm" type="button" @click="addVar(card, k.kind)">＋ {{ k.label }}</button>
                </div>
              </div>
              <div class="ns-field" style="margin-bottom: 0">
                <label>expect（断言 · 可多选，至少 1 个）</label>
                <div class="chips-edit">
                  <span
                    v-for="def in ASSERT_DEFS"
                    :key="def.key"
                    class="chip"
                    :class="{ on: assertOn(card, def.key) }"
                    style="cursor: pointer"
                    @click="toggleAssert(card, def)"
                  >{{ def.label }}</span>
                </div>
                <div style="margin-top: 8px; display: flex; flex-direction: column; gap: 6px">
                  <div v-if="!card.asserts.length" class="faint" style="font-size: 12px">
                    勾选断言类型后在此填参数（目标 / 关系 / 期望值）——每行至少 1 个断言才能保存
                  </div>
                  <div v-for="(a, ai) in card.asserts" :key="a.key" class="ns-asserts-line">
                    <span class="tag mono">{{ assertDefOf(a.key).label }}</span>
                    <template v-if="a.key === 'finish_reason'">
                      <span class="mono dim">=</span>
                      <select v-model="a.val" class="in" style="width: auto">
                        <option v-for="o in assertDefOf(a.key).valSelect" :key="o" :value="o">{{ o }}</option>
                      </select>
                    </template>
                    <template v-else>
                      <input
                        v-if="assertDefOf(a.key).hasPath"
                        v-model="a.path"
                        class="in mono"
                        style="width: 170px"
                        :placeholder="a.key === 'resp' ? 'error.message' : 'usage.total_tokens'"
                      />
                      <select v-if="assertDefOf(a.key).hasRel" v-model="a.rel" class="in" style="width: auto">
                        <option v-for="r in assertDefOf(a.key).hasRel" :key="r" :value="r">{{ REL_LABEL[r] || r }}</option>
                      </select>
                      <input
                        v-if="assertDefOf(a.key).hasVal"
                        v-model="a.val"
                        class="in"
                        style="width: 150px"
                        :placeholder="assertDefOf(a.key).hasVal"
                      />
                      <label v-if="assertDefOf(a.key).icb" class="fitem"><input v-model="a.icb" type="checkbox" />忽略大小写</label>
                    </template>
                    <span v-if="!assertDefOf(a.key).hasVal && !assertDefOf(a.key).valSelect && !assertDefOf(a.key).hasRel" class="faint" style="font-size: 11px">命中即过</span>
                    <button class="btn sm" type="button" style="margin-left: auto" @click="card.asserts.splice(ai, 1)">移除</button>
                  </div>
                </div>
              </div>
              <div style="margin-top: 8px">
                <button class="btn sm" type="button" @click="card.previewOpen = !card.previewOpen">预览完整请求体 ▾</button>
                <div v-if="card.previewOpen" class="ns-preview-box">
                  <div style="display: flex; gap: 6px; align-items: center; margin-bottom: 6px; flex-wrap: wrap">
                    <span class="faint" style="font-size: 11px">目标模型</span>
                    <select v-model="previewModel" class="in" style="width: auto; max-width: 240px">
                      <option v-for="p in presets" :key="p.name" :value="p.name">{{ p.name }} · {{ p.model }}</option>
                      <option v-if="!presets.length" value="">（无预制模型）</option>
                    </select>
                    <button class="btn sm" type="button" @click="copyPreview(card, 'json')">复制 JSON</button>
                    <button class="btn sm" type="button" @click="copyPreview(card, 'curl')">复制 curl</button>
                  </div>
                  <pre style="margin: 0 0 8px; padding: 10px; border: 1px solid var(--line); border-radius: 8px; font-size: 11.5px; white-space: pre-wrap; max-height: 200px; overflow: auto">{{ previewText(card) }}</pre>
                  <pre style="margin: 0; padding: 10px; border: 1px dashed var(--line); border-radius: 8px; font-size: 11.5px; white-space: pre-wrap; max-height: 160px; overflow: auto; color: var(--tx2)">{{ previewCurl(card) }}</pre>
                </div>
              </div>
            </div>
          </div>
        </div>
      </div>
      <div class="d-foot">
        <button class="btn" :disabled="busy" @click="$emit('close')">取消</button>
        <button class="btn primary" :disabled="busy" @click="submit">
          {{ isEdit ? "保存修改（真实校验）" : "保存脚本（真实校验）" }}
        </button>
      </div>
    </aside>
  </div>
</template>
