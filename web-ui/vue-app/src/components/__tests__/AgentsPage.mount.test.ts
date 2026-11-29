// @vitest-environment jsdom
/** AgentsPage 挂载测试（执行机管理真接线）：节点卡 live 渲染（在线/离线、心跳、
 * 当前任务）、派发历史表、纳管引导命令生成；api 层全打桩。 */
import { beforeEach, describe, expect, it, vi } from "vitest";
import { flushPromises, mount } from "@vue/test-utils";

const { liveStub, mockAgents } = vi.hoisted(() => ({
  liveStub: { value: true },
  mockAgents: {
    listAgents: vi.fn(async () => ({
      count: 2,
      items: [
        { id: "a1", name: "gpu-box-01", labels: ["linux", "locust"], status: "online",
          agent_version: "1.0.0", current_task_id: "task-xyz", last_heartbeat: new Date().toISOString() },
        { id: "a2", name: "cpu-box-02", labels: [], status: "offline",
          agent_version: "1.0.0", current_task_id: null, last_heartbeat: "" },
      ],
    })),
    deleteAgent: vi.fn(async () => ({ deleted: true })),
    listAgentTasks: vi.fn(async () => ({
      count: 2,
      items: [
        { id: "t1", node_id: "a1", status: "done", run_name: "perf-ramp-01", engine: "evalscope-perf",
          result: { run_id: 42, agent: "gpu-box-01" }, error: null, created_at: "2026-11-29T21:04:00", finished_at: "2026-11-29T21:20:00" },
        { id: "t2", node_id: "a2", status: "stopping", run_name: "perf-soak-02", engine: "locust",
          result: null, error: null, created_at: "2026-11-29T22:00:00", finished_at: null },
      ],
    })),
  },
}));

vi.mock("../../api/client", () => ({
  live: liveStub,
  ensureLive: vi.fn(async () => true),
}));
vi.mock("../../api/agents", () => mockAgents);
vi.mock("../../stores/toast", () => ({ toast: vi.fn() }));

import AgentsPage from "../../pages/AgentsPage.vue";

async function mounted() {
  const w = mount(AgentsPage);
  await flushPromises();   // onMounted ensureLive + load
  return w;
}

beforeEach(() => {
  vi.clearAllMocks();
  liveStub.value = true;
});

describe("AgentsPage 挂载（执行机管理）", () => {
  it("节点卡 live 渲染：名称/版本/标签/在线态/当前任务", async () => {
    const w = await mounted();
    const cards = w.findAll(".scene-card");
    expect(cards.length).toBe(2);
    const first = cards[0].text();
    expect(first).toContain("gpu-box-01");
    expect(first).toContain("linux");
    expect(first).toContain("在线");
    expect(first).toContain("agent-task");   // current_task_id 非空 → 执行中
    expect(cards[1].text()).toContain("离线");
    expect(cards[1].text()).toContain("空闲");
  });

  it("派发历史表：run_name/engine/节点名/状态 lamp（done 已回传 / stopping 停止中）", async () => {
    const w = await mounted();
    const rows = w.findAll("tbody tr").filter((r) => r.find("td").exists());
    expect(rows.length).toBe(2);
    expect(rows[0].text()).toContain("perf-ramp-01");
    expect(rows[0].text()).toContain("gpu-box-01");     // node_id → 节点名映射
    expect(rows[0].text()).toContain("已回传");
    expect(rows[1].text()).toContain("停止中");
  });

  it("纳管引导命令按 origin 生成，含 --master/--name 模板", async () => {
    const w = await mounted();
    const cmd = w.find(".serve-cmd").text();
    expect(cmd).toContain("aite agent serve");
    expect(cmd).toContain(`--master ${window.location.origin}`);
    expect(cmd).toContain("--name");
  });

  it("移除节点：确认后调 deleteAgent 并刷新列表", async () => {
    const confirmSpy = vi.spyOn(window, "confirm").mockReturnValue(true);
    const w = await mounted();
    const del = w.findAll("button").find((b) => b.text() === "移除");
    await del!.trigger("click");
    await flushPromises();
    expect(mockAgents.deleteAgent).toHaveBeenCalledWith("a1");
    expect(mockAgents.listAgents).toHaveBeenCalledTimes(2);   // 初始 + 删除后刷新
    confirmSpy.mockRestore();
  });

  it("live=false 不拉数：页面空态提示", async () => {
    liveStub.value = false;
    const w = await mounted();
    expect(mockAgents.listAgents).not.toHaveBeenCalled();
    expect(w.text()).toContain("未连接后端");
  });
});
