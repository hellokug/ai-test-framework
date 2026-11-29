/** 模型参数银行（owner 2026-11-29 确认：功能/精度/性能三域任务表单统一 28 常用参数，
 * 样式参考性能「扩展参数」行式 + 分页默认 10/页、档位最大 50）。本模块只放定义与
 * 纯函数序列化；各域透传通道：功能 = 请求体默认参数（tools.extra_args.gen_params，
 * 用例 params 优先）、精度 = generation_config（stop→stop_seqs）、性能 = 显式 7 键
 * （抽屉自带范围校验）+ 其余键并入 custom_json 兜底展开。 */

export type GenParamKind = "num" | "int" | "text" | "bool" | "list";

export interface GenParamDef {
  key: string;
  kind: GenParamKind;
  desc: string;
}

export const GEN_PARAM_BANK: GenParamDef[] = [
  { key: "max_new_tokens", kind: "int", desc: "最多生成 token 数（HF generate 口径；OpenAI 兼容端点常用 max_tokens）" },
  { key: "max_tokens", kind: "int", desc: "最多生成 token 数（OpenAI 兼容口径）" },
  { key: "min_new_tokens", kind: "int", desc: "最少生成 token 数（防短输出）" },
  { key: "stop", kind: "list", desc: "停止词序列，逗号分隔；命中即截断输出（精度域映射 stop_seqs）" },
  { key: "echo", kind: "bool", desc: "回显输入 prompt（completions 端点语义；多数 chat 端点忽略）" },
  { key: "temperature", kind: "num", desc: "采样温度 0~2，越高越随机" },
  { key: "top_p", kind: "num", desc: "核采样概率质量 0~1（只保留累计概率前 top_p 的候选）" },
  { key: "top_k", kind: "int", desc: "top-k 采样候选数" },
  { key: "min_p", kind: "num", desc: "min-p 采样：概率低于（最高概率×min_p）的候选被剪枝" },
  { key: "top_a", kind: "num", desc: "top-a 采样：概率质量超过 a² 的尾部候选被剪枝" },
  { key: "repetition_penalty", kind: "num", desc: "重复惩罚 >1 抑制重复（常见 1.0~1.3）" },
  { key: "frequency_penalty", kind: "num", desc: "频率惩罚 -2~2，越高越抑制已出现的 token" },
  { key: "presence_penalty", kind: "num", desc: "存在惩罚 -2~2，出现过的 token 一律降权" },
  { key: "length_penalty", kind: "num", desc: "beam 长度惩罚（0~2，beam search 归一化用）" },
  { key: "num_beams", kind: "int", desc: "beam search 束宽（>1 开启 beam 解码；多数推理服务端不支持）" },
  { key: "num_beam_groups", kind: "int", desc: "beam 分组数（diverse beam search，须整除 num_beams）" },
  { key: "diversity_penalty", kind: "num", desc: "diverse beam search 组间惩罚（num_beam_groups>1 时生效）" },
  { key: "early_stopping", kind: "bool", desc: "beam search 提前停止开关" },
  { key: "gpu_memory_utilization", kind: "num", desc: "vLLM 服务启动参数：GPU 显存利用率（请求透传多数端点忽略）" },
  { key: "max_model_len", kind: "int", desc: "vLLM 服务启动参数：最大上下文长度（请求透传多数端点忽略）" },
  { key: "enforce_eager", kind: "bool", desc: "vLLM 服务启动参数：禁用 CUDA graph（请求透传多数端点忽略）" },
  { key: "enable_prefix_caching", kind: "bool", desc: "vLLM 服务启动参数：前缀缓存开关（请求透传多数端点忽略）" },
  { key: "scheduler", kind: "text", desc: "vLLM 服务启动参数：调度策略（如 async_scheduling；请求透传多数端点忽略）" },
  { key: "tp_size", kind: "int", desc: "vLLM 服务启动参数：tensor 并行度（请求透传多数端点忽略）" },
  { key: "pp_size", kind: "int", desc: "vLLM 服务启动参数：pipeline 并行度（请求透传多数端点忽略）" },
  { key: "quantization", kind: "text", desc: "vLLM 服务启动参数：量化方案 awq/gptq/fp8…（请求透传多数端点忽略）" },
  { key: "max_num_batched_tokens", kind: "int", desc: "vLLM 服务启动参数：单批最大 token 数（请求透传多数端点忽略）" },
  { key: "max_num_seqs", kind: "int", desc: "vLLM 服务启动参数：最大并发序列数（请求透传多数端点忽略）" },
];

const BANK_KEYS = new Set(GEN_PARAM_BANK.map((p) => p.key));

export function isBankKey(key: string): boolean {
  return BANK_KEYS.has(key);
}

/** 全空表单值（28 键全空串），抽屉 init/回填打底用 */
export function emptyGenValues(): Record<string, string> {
  return Object.fromEntries(GEN_PARAM_BANK.map((p) => [p.key, ""]));
}

/** 性能域跳过 collectGenParams 的键：7 个显式映射键（抽屉沿用原范围校验）
 * + max_tokens（「数据与负载」卡专属入口，面板不重复承载） */
export const PERF_BANK_SKIP_KEYS = new Set([
  "temperature",
  "top_p",
  "top_k",
  "min_new_tokens",
  "frequency_penalty",
  "repetition_penalty",
  "stop",
  "max_tokens",
]);

/** 已填值 → spec 对象（空串跳过；num/int 校验抛错；bool 转布尔；list 逗号拆数组）。
 * 值经 JSON spec 落库，仅产出 JSON 标量/数组，无注入面。 */
export function collectGenParams(
  values: Record<string, string>,
  opts: { skip?: Set<string> } = {},
): Record<string, unknown> {
  const out: Record<string, unknown> = {};
  for (const p of GEN_PARAM_BANK) {
    if (opts.skip?.has(p.key)) continue;
    const raw = (values[p.key] || "").trim();
    if (raw === "") continue;
    if (p.kind === "bool") {
      out[p.key] = raw === "true";
    } else if (p.kind === "list") {
      out[p.key] = raw.split(/[,，]/).map((s) => s.trim()).filter(Boolean);
    } else if (p.kind === "num" || p.kind === "int") {
      const v = Number(raw);
      if (Number.isNaN(v) || (p.kind === "int" && !Number.isInteger(v))) {
        throw new Error(`参数 ${p.key} 不合法：${raw}${p.kind === "int" ? "（须为整数）" : ""}`);
      }
      out[p.key] = v;
    } else {
      out[p.key] = raw;
    }
  }
  return out;
}

/** spec 值 → 表单字符串（回填用：bool 转字符串、数组 join 逗号） */
export function genValueToForm(v: unknown): string {
  if (v === undefined || v === null) return "";
  if (typeof v === "boolean") return String(v);
  if (Array.isArray(v)) return v.join(", ");
  return String(v);
}
