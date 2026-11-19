/** 任务操作（语义对齐 v1 fapiTaskAction）：mock 模式拒绝；delete 二次确认；
 * 成功返回 true 由调用方刷新列表/详情。列表页与详情页共用。 */
import { live } from "../api/client";
import * as F from "../api/functional";
import { toast } from "../stores/toast";
import { shortId } from "../utils/format";
import type { Task } from "../types";

export type TaskActionName = "run" | "stop" | "retry" | "delete";

export async function taskAction(
  action: TaskActionName,
  task: Task,
  opts: { onDeleted?: () => void } = {},
): Promise<boolean> {
  if (!live.value) {
    toast("该操作需 live 模式（后端启动后）可用", true);
    return false;
  }
  const tid = task.id;
  try {
    if (action === "run") {
      await F.runTask(tid);
      toast(`任务 ${shortId(tid)} 已发起运行`);
    } else if (action === "stop") {
      await F.stopTask(tid);
      toast(`任务 ${shortId(tid)} 已停止`);
    } else if (action === "retry") {
      const rt = await F.retryTask(tid);
      toast(`已重跑同一任务 ${shortId(rt.id)}（第 ${(rt.history || []).length} 轮，运行中）`);
    } else if (action === "delete") {
      // RISK: 网络删除 pending/终态任务——执行历史与结果快照一并移除不可恢复（运行中后端 409）
      const t = await F.getTask(tid);
      if (
        !confirm(
          `删除任务「${t.name || "(未命名)"}」（${shortId(tid)}）？\n执行历史与结果快照一并移除，不可恢复。`,
        )
      ) {
        return false;
      }
      await F.deleteTask(tid);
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
