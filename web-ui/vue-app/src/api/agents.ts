/** 执行机纳管（模块 G 拉取式协议）：节点列表/派发历史/删除。
 * 注册与心跳由执行机侧 `aite agent serve` 出站完成，master 不存节点地址；
 * 增量产物走 /agent-tasks/{id}/files（agent 侧通道，前端不直接调用）。 */
import { api } from "./client";
import type { AgentNode, AgentTask, Paged } from "../types";

export const listAgents = () => api.get<Paged<AgentNode>>("/agents");
export const deleteAgent = (agentId: string) =>
  api.del<unknown>(`/agents/${encodeURIComponent(agentId)}`);
export const listAgentTasks = (limit = 50) =>
  api.get<Paged<AgentTask>>(`/agent-tasks?limit=${limit}`);
