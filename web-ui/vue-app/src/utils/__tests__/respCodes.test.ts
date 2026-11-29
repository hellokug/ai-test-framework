import { describe, expect, it } from "vitest";
import {
  codeLegend,
  codeValue,
  normCodeKey,
  respCodeKeys,
  type RespCodes,
} from "../respCodes";

describe("normCodeKey", () => {
  it("旧产物 error 键归一为 0，其余原样", () => {
    expect(normCodeKey("error")).toBe("0");
    expect(normCodeKey("0")).toBe("0");
    expect(normCodeKey("200")).toBe("200");
    expect(normCodeKey("429")).toBe("429");
  });
});

describe("codeValue", () => {
  it("0 桶合并旧 error 键计数，其余键直取", () => {
    expect(codeValue({ "0": 2, error: 3, "200": 1 }, "0")).toBe(5);
    expect(codeValue({ "200": 4 }, "200")).toBe(4);
    expect(codeValue(undefined, "429")).toBe(0);
    expect(codeValue({ "429": 2 }, "500")).toBe(0);
  });
});

describe("respCodeKeys", () => {
  it("跨点收集归一键，数值升序、0 沉底", () => {
    const points: Array<{ resp_codes?: RespCodes }> = [
      { resp_codes: { "200": 3, error: 1 } },
      { resp_codes: { "200": 2, "429": 1 } },
      { resp_codes: { "0": 2 } },
      { resp_codes: undefined },
    ];
    expect(respCodeKeys(points)).toEqual(["200", "429", "0"]);
  });
  it("归一后 Number(0)=0 会排最前，沉底分支必须生效", () => {
    expect(respCodeKeys([{ resp_codes: { "0": 1, "500": 1 } }]))
      .toEqual(["500", "0"]);
  });
  it("空点列返回空数组", () => {
    expect(respCodeKeys([])).toEqual([]);
  });
});

describe("codeLegend", () => {
  it("200/0 特命名，其余码原样", () => {
    expect(codeLegend("200")).toBe("200 成功");
    expect(codeLegend("0")).toBe("0（无码失败）");
    expect(codeLegend("429")).toBe("429");
  });
});
