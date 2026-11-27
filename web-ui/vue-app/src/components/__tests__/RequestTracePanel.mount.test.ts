// @vitest-environment jsdom
/** RequestTracePanel 挂载测试：行渲染与展开打码结构、仅失败筛选带参重拉（展开态
 * 重置）、available=false 原因空态（perf 运行中/旧采集端）、runId 切换重拉与
 * live=false 不发请求。 */
import { describe, expect, it, vi, beforeEach } from "vitest";
import { mount, flushPromises } from "@vue/test-utils";
import type { RequestTracePage } from "../../types";

vi.mock("../../api/perf", () => ({ getRunRequests: vi.fn() }));
import { getRunRequests } from "../../api/perf";
import RequestTracePanel from "../RequestTracePanel.vue";

const mocked = vi.mocked(getRunRequests);

const page = (over: Partial<RequestTracePage> = {}): RequestTracePage => ({
  items: [
    {
      request_id: "u4#000000", resp_id: "chatcmpl-a", level: "u4", ok: 1,
      status: null, error: null, t: 1000.0, latency_ms: 123.4, ttft_ms: 12.3,
      tokens: 64, prompt_tokens: 32,
      request: { model: "m", messages: [{ role: "user", content: "***" }] },
      response: { id: "chatcmpl-a", choices: [{ message: { role: "assistant", content: "***" } }] },
    },
    {
      request_id: "u4#000001", resp_id: null, level: "u4", ok: 0,
      status: 429, error: "HTTP 429", t: 1001.0, latency_ms: null, ttft_ms: null,
      tokens: null, prompt_tokens: null, request: { model: "m" },
      response: { _text: "rate limited" },
    },
  ],
  total: 2,
  levels: ["u4"],
  available: true,
  ...over,
});

beforeEach(() => {
  mocked.mockReset();
  mocked.mockResolvedValue(page());
});

describe("RequestTracePanel 挂载", () => {
  it("渲染行与档位下拉，点行展开打码结构", async () => {
    const w = mount(RequestTracePanel, { props: { runId: 42, live: true } });
    await flushPromises();
    expect(mocked).toHaveBeenCalledWith(42, expect.objectContaining({ offset: 0, limit: 50 }));
    expect(w.findAll(".req-row")).toHaveLength(2);
    expect(w.text()).toContain("u4#000000");
    expect(w.find("select").findAll("option").map((o) => o.text())).toEqual([
      "全部档位",
      "u4",
    ]);
    await w.findAll(".req-row")[0]!.trigger("click");
    const dumps = w.findAll("pre.dump");
    expect(dumps).toHaveLength(2);
    expect(dumps[0]!.text()).toContain("***");
    expect(dumps[1]!.text()).toContain("chatcmpl-a");
  });

  it("仅失败筛选：带 failed=true 重拉并重置展开态", async () => {
    const w = mount(RequestTracePanel, { props: { runId: 42, live: true } });
    await flushPromises();
    await w.findAll(".req-row")[0]!.trigger("click");
    expect(w.findAll("pre.dump").length).toBe(2);
    await w.find("input[type=checkbox]").setValue(true);
    await flushPromises();
    expect(mocked).toHaveBeenLastCalledWith(
      42,
      expect.objectContaining({ failed: true, offset: 0 }),
    );
    expect(w.findAll("pre.dump").length).toBe(0);
  });

  it("available=false 展示原因空态（perf 运行中/旧采集端）", async () => {
    mocked.mockResolvedValue(
      page({
        items: [], total: 0, levels: [], available: false,
        reason: "运行中：请求留痕在收尾收集时生成",
      }),
    );
    const w = mount(RequestTracePanel, { props: { runId: 42, live: true } });
    await flushPromises();
    expect(w.text()).toContain("运行中：请求留痕在收尾收集时生成");
    expect(w.find(".tbl-wrap").exists()).toBe(false);
  });

  it("runId 变化重拉；live=false 不发请求", async () => {
    const w = mount(RequestTracePanel, { props: { runId: 42, live: true } });
    await flushPromises();
    expect(mocked).toHaveBeenCalledTimes(1);
    await w.setProps({ runId: 43 });
    await flushPromises();
    expect(mocked).toHaveBeenCalledTimes(2);
    expect(mocked).toHaveBeenLastCalledWith(43, expect.anything());
    const dead = mount(RequestTracePanel, { props: { runId: 42, live: false } });
    await flushPromises();
    expect(dead.text()).toContain("mock 演示数据无请求留痕");
    expect(mocked).toHaveBeenCalledTimes(2);
  });
});
