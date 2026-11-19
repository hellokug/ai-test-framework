/**
 * API 接缝层：组件只认这里的函数签名与 types.ts 的类型。
 * 当前实现指向本地 mock（零网络）；接真实后端时把函数体换成
 * fetch("/api/v1/...") 即可，组件与类型不动。
 */
import { buildMockDetail, buildMockStats, buildMockTasks } from "./data/mock";
import type { DomainStats, Task, TaskDetail } from "./types";

export async function listTasks(): Promise<Task[]> {
  // TODO 接后端：return (await fetch("/api/v1/functional/tasks")).json();
  return buildMockTasks();
}

export async function getStats(): Promise<DomainStats> {
  return buildMockStats();
}

export async function getTaskDetail(id: string): Promise<TaskDetail> {
  return buildMockDetail(id);
}
