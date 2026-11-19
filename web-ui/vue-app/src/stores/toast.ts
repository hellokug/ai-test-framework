/** 轻提示（对齐 v1 liveToast）：顶部右侧短暂弹出，4.6s 自动消失 */
import { ref } from "vue";

export interface ToastItem {
  id: number;
  msg: string;
  bad: boolean;
}

const toasts = ref<ToastItem[]>([]);
let seq = 0;

export function toast(msg: string, bad = false): void {
  const id = ++seq;
  toasts.value = [...toasts.value, { id, msg, bad }];
  setTimeout(() => {
    toasts.value = toasts.value.filter((t) => t.id !== id);
  }, 4600);
}

export function useToasts() {
  return toasts;
}
