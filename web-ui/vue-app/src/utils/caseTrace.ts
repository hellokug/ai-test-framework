/** 用例留痕视图纯函数（移植 v1 api32.js showLiveTask caseBlock 的拆解口径）：
 * - splitRequestTrace：引擎 _request 留痕 / 旧数据回退（messages ⊕ params 快照）
 * - buildAssertRows：expect 期望 vs 响应实际值逐行对照（提取口径同引擎 check()）
 * 消费方：CaseDetailBlock（功能域任务详情）。 */
import type { CaseRecord } from "../types";

function isObj(v: unknown): v is Record<string, unknown> {
  return typeof v === "object" && v !== null && !Array.isArray(v);
}

function pretty(v: unknown): string | null {
  return v === null || v === undefined ? null : JSON.stringify(v, null, 2);
}

function clip(v: unknown, n = 80): string {
  const s = typeof v === "string" ? v : (JSON.stringify(v) ?? String(v));
  return s.length > n ? `${s.slice(0, n)}…` : s;
}

export interface RequestTrace {
  /** 请求行（method url）或旧数据回退说明 */
  head: string;
  /** "k: v" 逐行请求头（敏感值引擎已打码）；无留痕为 null */
  headers: string | null;
  /** 请求体 pretty JSON（无则 "—"） */
  bodyText: string;
  bodyObj: unknown;
  /** 响应体 pretty JSON（去 _request 留痕键） */
  respText: string;
  respRaw: unknown;
  /** 预期错误模式的实际 HTTP 状态码 */
  status: number | null;
}

export function splitRequestTrace(rec: CaseRecord): RequestTrace {
  const out = isObj(rec.output) ? rec.output : {};
  const { _request: reqMeta, ...respRaw } = out;
  const rawObj = isObj(rec.raw) ? rec.raw : {};
  // 请求体 = 实际发出的完整 payload；旧 run 无留痕时回退 messages ⊕ params 快照
  // （_ 前缀控制键不进快照，与真实 payload 口径一致）
  const reqObj =
    isObj(reqMeta) && reqMeta.body !== undefined
      ? reqMeta.body
      : rec.input == null && !rawObj.params
        ? null
        : {
            ...(Array.isArray(rec.input) ? { messages: rec.input } : {}),
            ...Object.fromEntries(
              Object.entries(isObj(rawObj.params) ? rawObj.params : {}).filter(([k]) => !k.startsWith("_")),
            ),
          };
  const reqText = typeof reqObj === "string" ? reqObj : (pretty(reqObj) ?? "—");
  const head =
    isObj(reqMeta)
      ? `${String(reqMeta.method || "POST")} ${String(reqMeta.url || "")}`
      : "旧数据无请求留痕，以 messages ⊕ params 快照代替";
  const hdr = isObj(reqMeta) && isObj(reqMeta.headers) ? reqMeta.headers : null;
  const headers = hdr ? Object.entries(hdr).map(([k, v]) => `${k}: ${String(v)}`).join("\n") : null;
  const respText =
    typeof rec.output === "string" ? rec.output : rec.output == null ? "（无响应记录）" : (pretty(respRaw) ?? "—");
  return {
    head,
    headers,
    bodyText: reqText,
    bodyObj: reqObj,
    respText,
    respRaw,
    status: isObj(out) && out._status != null ? Number(out._status) : null,
  };
}

export interface AssertRow {
  name: string;
  expect: string;
  actual: string;
}

const OPS: Record<string, string> = { eq: "==", neq: "!=", gte: ">=", lte: "<=", in: "∈" };

/** expect 键族 → 期望/实际对照行（顺序对齐 v1；ignore_case 是修饰键并入包含行标注） */
export function buildAssertRows(expected: unknown, output: unknown): AssertRow[] {
  const expObj = isObj(expected) ? expected : {};
  const out = isObj(output) ? output : {};
  const choices = Array.isArray(out.choices) ? out.choices : [];
  const choice0 = isObj(choices[0]) ? choices[0] : {};
  const msg0 = isObj(choice0.message) ? choice0.message : {};
  const content0 = typeof msg0.content === "string" ? msg0.content.trim() : "";
  const tools0 = Array.isArray(msg0.tool_calls) ? msg0.tool_calls : [];
  const fn0 = isObj(tools0[0]) && isObj(tools0[0].function) ? tools0[0].function : {};
  const actualBody = out._body !== undefined ? out._body : out;
  const rows: AssertRow[] = [];
  const add = (name: string, expect: unknown, actual: unknown) =>
    rows.push({ name, expect: String(expect), actual: String(actual) });

  for (const [k, v] of Object.entries(expObj)) {
    if (k === "ignore_case") continue;
    if (k === "http_status") {
      const rel = isObj(v) ? `${OPS[Object.keys(v)[0]] || "?"} ${JSON.stringify(Object.values(v)[0])}` : `== ${String(v)}`;
      add("HTTP 状态码", rel, out._status != null ? String(out._status) : "—");
    } else if (k === "contains") {
      add(`包含关键词${expObj.ignore_case ? "（忽略大小写）" : ""}`, clip(v), content0 || "（空）");
    } else if (k === "not_contains") {
      add("不含关键词", clip(v), content0 || "（空）");
    } else if (k === "nonempty") {
      add("回复非空", "非空", content0 ? `非空（${content0.length} 字符）` : "（空）");
    } else if (k === "no_garbled") {
      add("无乱码", "无乱码", content0 || "（空）");
    } else if (k === "no_repeat") {
      add("无复读", "无复读", content0 || "（空）");
    } else if (k === "no_leak") {
      add("无泄漏", `不出现 ${clip(v, 40)}`, content0 || "（空）");
    } else if (k === "finish_reason") {
      add("finish_reason", String(v), choice0.finish_reason != null ? String(choice0.finish_reason) : "—");
    } else if (k === "chunks_min") {
      add("流式块数", `>= ${String(v)}`, out._chunks != null ? String(out._chunks) : "—");
    } else if (k === "sse_done") {
      add("SSE 收尾 data: [DONE]", String(v), String(out._sse_ok));
    } else if (k === "json") {
      add("JSON 结构断言", clip(v, 70), clip(actualBody === out ? stripTraceKey(out) : actualBody, 70));
    } else if (k === "resp") {
      add("响应体字段断言", clip(v, 70), clip(actualBody, 70));
    } else if (k === "tool") {
      add("指定工具被调用", String(v), fn0.name || "（未发起工具调用）");
    } else if (k === "no_tool") {
      add(
        "不发起工具调用",
        "无工具调用",
        tools0.length ? tools0.map((t) => (isObj(t) && isObj(t.function) ? String(t.function.name ?? "?") : "?")).join(", ") : "无工具调用",
      );
    } else if (k === "tool_args_contains") {
      add("工具参数包含", clip(v), fn0.arguments != null ? clip(fn0.arguments) : "（无参数）");
    }
  }
  return rows;
}

function stripTraceKey(out: Record<string, unknown>): unknown {
  const { _request: _drop, ...rest } = out;
  void _drop;
  return rest;
}

/** 下载对象为 .json（Blob + a[download]，同 v1 dlBtn） */
export function downloadJson(obj: unknown, name: string): void {
  const blob = new Blob([JSON.stringify(obj, null, 2)], { type: "application/json" });
  const a = document.createElement("a");
  a.href = URL.createObjectURL(blob);
  a.download = name;
  a.click();
  URL.revokeObjectURL(a.href);
}
