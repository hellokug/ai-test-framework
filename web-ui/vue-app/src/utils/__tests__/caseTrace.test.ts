/** caseTrace 纯函数语义测试（对照 v1 api32.js caseBlock 口径） */
import { describe, expect, it } from "vitest";
import { buildAssertRows, splitRequestTrace } from "../caseTrace";
import type { CaseRecord } from "../../types";

describe("splitRequestTrace", () => {
  it("引擎 _request 留痕：head/headers/body 直出，响应体去 _request 键", () => {
    const rec: CaseRecord = {
      output: {
        _request: {
          method: "POST",
          url: "http://h/v1/chat/completions",
          headers: { Authorization: "Bearer ****", "Content-Type": "application/json" },
          body: { model: "m1", messages: [{ role: "user", content: "hi" }] },
        },
        choices: [{ message: { content: "ok" } }],
        _status: 200,
      },
    };
    const t = splitRequestTrace(rec);
    expect(t.head).toBe("POST http://h/v1/chat/completions");
    expect(t.headers).toContain("Authorization: Bearer ****");
    expect(t.bodyText).toContain('"model": "m1"');
    expect(t.respText).not.toContain("_request");
    expect(t.status).toBe(200);
  });

  it("旧数据回退：messages ⊕ params 快照，_ 前缀控制键不进请求体", () => {
    const rec: CaseRecord = {
      input: [{ role: "user", content: "hi" }],
      raw: { params: { temperature: 0, _omit_messages: true } },
      output: { choices: [] },
    };
    const t = splitRequestTrace(rec);
    expect(t.head).toContain("旧数据无请求留痕");
    expect(t.headers).toBeNull();
    const body = JSON.parse(t.bodyText) as Record<string, unknown>;
    expect(body.messages).toHaveLength(1);
    expect(body.temperature).toBe(0);
    expect("_omit_messages" in body).toBe(false);
  });

  it("无 input 无 params：请求体为 —，字符串输出直出", () => {
    const t = splitRequestTrace({ output: "raw text" });
    expect(t.bodyText).toBe("—");
    expect(t.respText).toBe("raw text");
  });
});

describe("buildAssertRows", () => {
  const output = {
    _status: 400,
    choices: [{ message: { content: "Bad", tool_calls: [{ function: { name: "get_weather", arguments: "{\"city\":\"北京\"}" } }] }, finish_reason: "tool_calls" }],
  };

  it("覆盖主要键族并给期望 vs 实际", () => {
    const rows = buildAssertRows(
      {
        http_status: { gte: 400 },
        contains: "Bad",
        not_contains: "good",
        finish_reason: "tool_calls",
        tool: "get_weather",
        tool_args_contains: "北京",
        no_tool: true,
      },
      output,
    );
    const byName = Object.fromEntries(rows.map((r) => [r.name, r]));
    expect(byName["HTTP 状态码"].expect).toBe(">= 400");
    expect(byName["HTTP 状态码"].actual).toBe("400");
    expect(byName["包含关键词"].expect).toBe("Bad");
    expect(byName["finish_reason"].actual).toBe("tool_calls");
    expect(byName["指定工具被调用"].actual).toBe("get_weather");
    expect(byName["工具参数包含"].actual).toContain("北京");
    // no_tool：有工具调用 → 实际列出调用的函数名
    expect(byName["不发起工具调用"].actual).toBe("get_weather");
    expect(rows).toHaveLength(7);
  });

  it("ignore_case 修饰键不单列，并入包含关键词行标注", () => {
    const rows = buildAssertRows({ contains: "ok", ignore_case: true }, { choices: [] });
    expect(rows).toHaveLength(1);
    expect(rows[0].name).toBe("包含关键词（忽略大小写）");
  });

  it("http_status 标量与 json/resp 断言", () => {
    const rows = buildAssertRows(
      { http_status: 200, json: { path: "usage.total_tokens", type: "int" }, resp: { path: "error.message", nonempty: true } },
      { _status: 200 },
    );
    expect(rows[0].expect).toBe("== 200");
    expect(rows[1].expect).toContain("usage.total_tokens");
    expect(rows[2].name).toBe("响应体字段断言");
  });
});
