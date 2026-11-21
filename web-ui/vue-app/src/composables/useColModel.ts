/** 列模型表格 composable：⚙ 列显隐 + 表头拖宽的统一数据面与交互逻辑。
 * 表格组件 setup 时传 TABLE_ID 与列定义注册进 tableCols store（ColSettings 弹层
 * 自动跟进），组件卸载时注销；各域表格只保留列定义与单元格渲染差异，
 * 显隐/宽度/拖拽行为统一从这里出（功能域 TaskTable 与精度/性能域表格共用）。 */
import { computed, onBeforeUnmount } from "vue";
import { tableCols, type ColDef } from "../stores/tableCols";

export function useColModel(tableId: string, cols: ColDef[], label = "表格列") {
  tableCols.register(tableId, cols, label);
  onBeforeUnmount(() => tableCols.unregister(tableId));

  const visibleCols = computed(() => cols.filter((c) => tableCols.isOn(tableId, c.key)));
  function show(key: string): boolean {
    return tableCols.isOn(tableId, key);
  }
  function colW(key: string): string {
    return `${tableCols.widthOf(tableId, key)}px`;
  }

  /** th 右缘拖拽改宽：mousemove 实时写 store（fixed 布局即时生效），mouseup 落盘 */
  function startResize(ev: MouseEvent, key: string): void {
    const th = (ev.currentTarget as HTMLElement).closest("th");
    if (!th) return;
    ev.preventDefault();
    ev.stopPropagation();
    const startX = ev.clientX;
    const startW = th.offsetWidth;
    document.body.classList.add("col-resizing");
    const onMove = (e: MouseEvent): void => {
      tableCols.setWidth(tableId, key, startW + e.clientX - startX);
    };
    const onUp = (): void => {
      document.body.classList.remove("col-resizing");
      window.removeEventListener("mousemove", onMove);
      window.removeEventListener("mouseup", onUp);
      tableCols.persist();
    };
    // RISK: 全局监听依赖 mouseup 收尾（切窗口失焦时不触发则监听残留，下次拖拽前 body 仍带 col-resizing）
    window.addEventListener("mousemove", onMove);
    window.addEventListener("mouseup", onUp);
  }

  return { visibleCols, show, colW, startResize };
}
