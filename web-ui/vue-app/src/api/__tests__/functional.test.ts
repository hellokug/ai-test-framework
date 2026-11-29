/** mergeModelSources 纯函数：目标模型下拉的预制/注册合并与同名去重语义（对齐 v1 mockup） */
import { describe, expect, it } from "vitest";
import { mergeModelSources } from "../functional";

describe("mergeModelSources", () => {
  it("同名只留预制一条（注册同步进 common.yaml 后两来源重复）", () => {
    const out = mergeModelSources(
      [{ name: "judge-llm", model: "deepseek-chat" }],
      [{ id: "1", name: "judge-llm", model: "deepseek-chat", base_url: "http://x" }],
    );
    expect(out).toHaveLength(1);
    expect(out[0]!.key).toBe("common:judge-llm");
    expect(out[0]!.label).toContain("（预制）");
  });

  it("未同名的注册条目保留，target 带显式端点", () => {
    const out = mergeModelSources(
      [{ name: "glm-5.3", model: "glm-5.3" }],
      [
        {
          id: "9",
          name: "qwen-0.5b",
          model: "Qwen/Qwen2.5-0.5B-Instruct",
          base_url: "http://y",
          api_key_env: "K",
        },
      ],
    );
    expect(out.map((s) => s.key)).toEqual(["common:glm-5.3", "db:9"]);
    expect(out[1]!.label).toContain("（注册）");
    expect(out[1]!.target).toEqual({
      type: "openai_compatible",
      base_url: "http://y",
      model: "Qwen/Qwen2.5-0.5B-Instruct",
      api_key_env: "K",
    });
  });

  it("预制侧拉空时注册侧全量保留（fail-open）", () => {
    const out = mergeModelSources([], [{ id: "2", name: "m", model: "m" }]);
    expect(out).toHaveLength(1);
    expect(out[0]!.label).toContain("（注册）");
  });
});
