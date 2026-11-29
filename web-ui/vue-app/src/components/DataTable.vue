<script setup lang="ts" generic="T extends { id: string }">
/** 列表表壳共享模板（owner 2026-11-29 确认提取，样式模板轮二）：tbl-wrap/fixcols
 * 外壳 + thead 列模型（useColModel：⚙ 显隐 + 拖宽）+ 空数据行 + 可点行循环全在壳内；
 * 单元格内容由各表按列 key 走动态插槽（#[key]="{ row: t }"），操作列（key="acts"）
 * 壳内固定 td 右对齐 + .acts-txt @click.stop 包裹（按钮防误触发行点击），owner 列
 * 缺省渲染「—」占位。td 附加类走 tdClass（key→class，如 target 列 mono dim）。
 * 要改列表观感（行高/th/空态文案位置）只改这里 + base.css。分页留在页面层
 * （PaginationBar + usePager），壳不管。 */
import { useColModel } from "../composables/useColModel";
import type { ColDef } from "../stores/tableCols";

const props = defineProps<{
  /** 列模型注册 id（localStorage 键 + ⚙ 弹层数据面，如 fn-tasks） */
  tableId: string;
  /** 列定义（ColDef：key/label/required/w/noResize/r） */
  cols: ColDef[];
  /** ⚙ 列设置弹层标题（如「任务列表」），缺省「表格列」 */
  tableLabel?: string;
  /** 行数据 */
  rows: T[];
  /** 空数据行文案，缺省「当前筛选无匹配数据」 */
  emptyText?: string;
  /** 各列 td 附加类（key → class，如 target: "mono dim nw"） */
  tdClass?: Record<string, string>;
}>();
const emit = defineEmits<{ open: [row: T] }>();
const { visibleCols, show, colW, startResize } = useColModel(props.tableId, props.cols, props.tableLabel);
</script>

<template>
  <div class="tbl-wrap">
    <table class="fixcols">
      <thead>
        <tr>
          <th
            v-for="c in visibleCols"
            :key="c.key"
            :class="{ rz: !c.noResize, r: c.r }"
            :style="{ width: colW(c.key) }"
          >
            {{ c.label }}
            <span
              v-if="!c.noResize"
              class="rz-handle"
              aria-hidden="true"
              @mousedown="startResize($event, c.key)"
            ></span>
          </th>
        </tr>
      </thead>
      <tbody>
        <tr v-if="!rows.length">
          <td :colspan="visibleCols.length" class="empty">{{ emptyText ?? "当前筛选无匹配数据" }}</td>
        </tr>
        <tr v-for="row in rows" :key="row.id" class="clickable" @click="emit('open', row)">
          <template v-for="c in visibleCols" :key="c.key">
            <td
              v-if="show(c.key)"
              :class="c.key === 'acts' ? undefined : tdClass?.[c.key]"
              :style="c.key === 'acts' ? 'text-align: right; white-space: nowrap' : undefined"
            >
              <div v-if="c.key === 'acts'" class="acts-txt" @click.stop>
                <slot :name="c.key" :row="row" />
              </div>
              <slot v-else :name="c.key" :row="row">
                <template v-if="c.key === 'owner'">—</template>
              </slot>
            </td>
          </template>
        </tr>
      </tbody>
    </table>
  </div>
</template>
