/** 侧栏导航真实计数（v1 setNavCount 对应物）：key = `${domain}:${pageId}` */
import { ref } from "vue";

export const navCounts = ref<Record<string, number>>({});

export function setNavCount(key: string, n: number | null | undefined): void {
  if (n == null) return;
  navCounts.value = { ...navCounts.value, [key]: n };
}
