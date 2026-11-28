/** 任务操作（语义对齐 v1 fapiTaskAction/aapiTaskAction）：mock 模式拒绝；delete 二次确认；
 * 成功返回 true 由调用方刷新列表/详情。列表页与详情页共用；api 可注入（四域任务
 * 端点同形契约，缺省功能域）。 */
import { live } from "../api/client";
import * as F from "../api/functional";
import { toast } from "../stores/toast";
import { shortId } from "../utils/format";
import type { Task } from "../types";

export type TaskActionName = "run" | "stop" | "retry" | "resume" | "delete";

/** 域任务端点子集（domain 工厂产物同形；按结构约束而非具体模块）。
 * resumeTask：断点续推为 accuracy 专有端点，其余域不实现（UI 也不出该按钮）。 */
export interface DomainTaskApi {
  runTask: (id: string) => Promise<unknown>;
  stopTask: (id: string, mode?: "graceful" | "force") => Promise<unknown>;
  retryTask: (id: string) => Promise<Task>;
  resumeTask?: (id: string) => Promise<Task>;
  getTask: (id: string) => Promise<Task>;
  deleteTask: (id: string) => Promise<unknown>;
}

export async function taskAction(
  action: TaskActionName,
  task: Task,
  opts: { onDeleted?: () => void; api?: DomainTaskApi } = {},
): Promise<boolean> {
  if (!live.value) {
    toast("该操作需 live 模式（后端启动后）可用", true);
    return false;
  }
  const A: DomainTaskApi = opts.api ?? F;
  const tid = task.id;
  try {
    if (action === "run") {
      await A.runTask(tid);
      toast(`任务 ${shortId(tid)} 已发起运行`);
    } else if (action === "stop") {
      await A.stopTask(tid);
      toast(`任务 ${shortId(tid)} 已停止`);
    } else if (action === "retry") {
      const rt = await A.retryTask(tid);
      toast(`已发起重试 ${shortId(rt.id)}（第 ${(rt.history || []).length} 轮，运行中）`);
    } else if (action === "resume") {
      if (!A.resumeTask) {
        toast("断点续推仅精度域任务支持", true);
        return false;
      }
      const rt = await A.resumeTask(tid);
      toast(`已发起断点续推 ${shortId(rt.id)}（复用上次输出目录，只补缺失样本）`);
    } else if (action === "delete") {
      // RISK: 网络删除 pending/终态任务——执行历史与结果快照一并移除不可恢复（运行中后端 409）
      const t = await A.getTask(tid);
      if (
        !confirm(
          `删除任务「${t.name || "(未命名)"}」（${shortId(tid)}）？\n执行历史与结果快照一并移除，不可恢复。`,
        )
      ) {
        return false;
      }
      await A.deleteTask(tid);
      toast(`任务 ${shortId(tid)} 已删除`);
      opts.onDeleted?.();
      return true;
    }
    return true;
  } catch (err) {
    toast(`任务操作失败：${(err as Error).message}`, true);
    return false;
  }
}
