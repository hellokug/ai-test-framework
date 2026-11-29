<script setup lang="ts">
import { computed, onMounted, onUnmounted, ref } from "vue";
import PageHead from "../components/PageHead.vue";
import CardPanel from "../components/CardPanel.vue";
import EmptyState from "../components/EmptyState.vue";
import { ensureLive, live } from "../api/client";
import { deleteAgent, listAgents, listAgentTasks } from "../api/agents";
import { toast } from "../stores/toast";
import type { AgentNode, AgentTask } from "../types";

/** 执行机管理页（模块 G 拉取式纳管）：节点卡 live + 派发历史表 + 纳管引导。
 * agent 出站注册/心跳（aite agent serve），master 不存节点地址；列表端点内联
 * sweep，30s 无心跳判 offline。10s 轮询保持新鲜。 */

const agents = ref<AgentNode[]>([]);
const tasks = ref<AgentTask[]>([]);
const loading = ref(true);
/** template 不裸用 import 的 live ref（不自动解包，恒 truthy——挂载测试实踩） */
const isLive = computed(() => live.value);
let timer: number | null = null;

const nodeById = computed(() =>
  new Map(agents.value.map((a) => [a.id, a.name] as const)));

/** 心跳相对时间（新鲜度直读）；缺省显示「—」 */
function hbText(iso?: string | null): string {
  if (!iso) return "—";
  const diff = Math.max(0, Date.now() - new Date(iso).getTime());
  const s = Math.round(diff / 1000);
  if (s < 60) return `${s}s 前`;
  if (s < 3600) return `${Math.round(s / 60)}m 前`;
  return `${Math.round(s / 3600)}h 前`;
}

/** 派发任务状态 → lamp 徽标（进行中含停止中） */
const taskLamp = (t: AgentTask): { cls: string; label: string } => {
  if (t.status === "done") return { cls: "ok", label: "已回传" };
  if (t.status === "error") return { cls: "bad", label: "error" };
  if (t.status === "stale") return { cls: "bad", label: "stale 回收" };
  if (t.status === "stopping" || t.status === "force_stopping")
    return { cls: "warn", label: "停止中" };
  return { cls: "run", label: t.status };
};

const agentLamp = (a: AgentNode): { cls: string; label: string } =>
  a.status === "online" ? { cls: "ok", label: "在线" } : { cls: "bad", label: "离线" };

async function load(force = false): Promise<void> {
  if (!live.value && !force) {
    loading.value = false;   // mock 模式早退也要出空态（不能卡「加载中…」）
    return;
  }
  try {
    const [ns, ts] = await Promise.all([listAgents(), listAgentTasks(50)]);
    agents.value = ns.items;
    tasks.value = ts.items;
  } catch (err) {
    toast(`执行机清单加载失败：${(err as Error).message}`, true);
  } finally {
    loading.value = false;
  }
}

async function removeNode(a: AgentNode): Promise<void> {
  if (!confirm(`移除执行机「${a.name}」？历史派发任务保留审计。`)) return;
  try {
    await deleteAgent(a.id);
    toast(`已移除 ${a.name}`);
    await load(true);
  } catch (err) {
    toast(`移除失败：${(err as Error).message}`, true);
  }
}

/** 纳管引导命令（按当前 origin 生成；开鉴权时提示带 token） */
const serveCommand = computed(() => {
  const origin = window.location.origin;
  return `aite agent serve --master ${origin} --name <执行机名称> --labels os:linux,locust`;
});

async function copyCommand(): Promise<void> {
  try {
    await navigator.clipboard.writeText(serveCommand.value);
    toast("命令已复制");
  } catch {
    toast("复制失败（浏览器剪贴板不可用）", true);
  }
}

onMounted(async () => {
  try {
    await ensureLive();
  } catch {
    loading.value = false;
  }
  await load();
  timer = window.setInterval(() => void load(true), 10_000);
});
onUnmounted(() => {
  if (timer != null) window.clearInterval(timer);
});
</script>

<template>
  <div class="wrap">
    <PageHead title="执行机管理" crumb="拉取式 agent · 心跳即派发 · 30s 超时判 stale">
      <template #right>
        <button class="btn" @click="load(true)">↻ 刷新</button>
      </template>
    </PageHead>

    <CardPanel title="执行机节点">
      <template #extra><span class="sub">{{ agents.length }} 台</span></template>
      <div v-if="agents.length" class="scene-grid">
        <div v-for="a in agents" :key="a.id" class="scene-card">
          <b>{{ a.name }}</b>
          <div class="rid mono">agent-{{ a.id.slice(0, 8) }} · v{{ a.agent_version || "?" }}</div>
          <div class="meta">
            <span class="lamp" :class="agentLamp(a).cls"><i></i>{{ agentLamp(a).label }} · 心跳 {{ hbText(a.last_heartbeat) }}</span>
            <span v-for="lb in a.labels" :key="lb" class="tag">{{ lb }}</span>
          </div>
          <p>
            <template v-if="a.current_task_id">执行中：agent-task {{ a.current_task_id.slice(0, 8) }}</template>
            <template v-else>空闲</template>
          </p>
          <div class="acts-txt">
            <button class="btn sm danger" @click="removeNode(a)">移除</button>
          </div>
        </div>
      </div>
      <EmptyState v-else>
        {{ loading ? "加载中…" : isLive ? "暂无执行机——按下方引导在目标机器启动 agent 纳管" : "未连接后端（mock 模式不展示演示数据）" }}
      </EmptyState>
    </CardPanel>

    <CardPanel title="纳管新执行机">
      <template #extra><button class="btn sm" @click="copyCommand">复制命令</button></template>
      <p class="dim" style="margin: 0 0 8px">
        在目标机器装好 aite 环境（引擎依赖 evalscope / locust 可用）后启动常驻 agent，注册即纳管：
      </p>
      <pre class="mono serve-cmd">{{ serveCommand }}</pre>
      <div class="footnote">
        master 开启 AITE_WEB_TOKEN 鉴权时追加 <code>--token</code>；个人数据集需在执行机上存在同名副本（固定输出模式无此依赖）。
      </div>
    </CardPanel>

    <CardPanel title="派发历史">
      <table>
        <thead><tr><th>任务</th><th>引擎</th><th>节点</th><th>状态</th><th>发起</th><th>回传</th></tr></thead>
        <tbody>
          <tr v-for="t in tasks" :key="t.id">
            <td class="mono">{{ t.run_name }}</td>
            <td><span class="tag">{{ t.engine }}</span></td>
            <td class="dim">{{ nodeById.get(t.node_id || "") || t.node_id?.slice(0, 8) || "任意" }}</td>
            <td><span class="lamp" :class="taskLamp(t).cls"><i></i>{{ taskLamp(t).label }}</span></td>
            <td class="dim">{{ t.created_at?.slice(5, 16).replace("T", " ") || "—" }}</td>
            <td class="dim">{{ t.finished_at?.slice(5, 16).replace("T", " ") || "—" }}</td>
          </tr>
          <EmptyState v-if="!tasks.length" colspan="6" text="暂无派发任务" />
        </tbody>
      </table>
    </CardPanel>
  </div>
</template>

<style scoped>
.serve-cmd {
  background: color-mix(in srgb, var(--panel2, #fff) 60%, transparent);
  border: 1px solid var(--line, #ddd);
  border-radius: 8px;
  padding: 10px 12px;
  font-size: 12px;
  overflow-x: auto;
  margin: 0;
}
</style>
