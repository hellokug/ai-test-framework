import { describe, expect, it } from "vitest";
import { extractKeyLines, stripAnsi } from "../logLines";

describe("stripAnsi", () => {
  it("剥除 ANSI 颜色与光标序列，正文保留", () => {
    expect(stripAnsi("\x1b[32mPASS\x1b[0m done\x1b[A")).toBe("PASS done");
  });
  it("无序列原文返回", () => {
    expect(stripAnsi("plain log line")).toBe("plain log line");
  });
});

describe("extractKeyLines", () => {
  it("按关键词命中并保序，未命中返回空串", () => {
    const log = ["noise line", "SLA 违反 @100 并发", "another noise", "ERROR: conn refused"].join("\n");
    expect(extractKeyLines(log)).toBe("SLA 违反 @100 并发\nERROR: conn refused");
    expect(extractKeyLines("all quiet\nnothing here")).toBe("");
  });
  it("命中行为空行跳过；args dump 里的 \"stop\": null 不算运行事件", () => {
    const log = ['{"args": {"stop": null}}', "stopping worker"].join("\n");
    expect(extractKeyLines(log)).toBe("stopping worker");
  });
  it("超 300 条只保留尾部并带标注", () => {
    const lines = Array.from({ length: 305 }, (_, i) => `ERROR line ${i + 1}`);
    const out = extractKeyLines(lines.join("\n"));
    expect(out).toContain("关键行共 305 条");
    expect(out).toContain("ERROR line 305");
    expect(out).not.toContain("ERROR line 1\n");
  });
});
