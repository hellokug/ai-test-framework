<script setup lang="ts">
/** 样式模板画廊（/style/templates，不进导航）：轮一三件套（PageHead/DrawerShell/
 * FormSection）+ FilterSearchBox + 轮二四模板（CardPanel/FormField/EmptyState/
 * DataTable）一处看全。owner 验收模板观感只看本页：模板单源，改模板全应用一起变，
 * 本页始终渲染当前形态。 */
import { ref } from "vue";
import DrawerShell from "../components/DrawerShell.vue";
import FormSection from "../components/FormSection.vue";
import PageHead from "../components/PageHead.vue";
import FilterSearchBox from "../components/FilterSearchBox.vue";
import StatusLamp from "../components/StatusLamp.vue";
import CardPanel from "../components/CardPanel.vue";
import FormField from "../components/FormField.vue";
import EmptyState from "../components/EmptyState.vue";
import DataTable from "../components/DataTable.vue";
import type { FilterField } from "../utils/search";
import type { ColDef } from "../stores/tableCols";
import type { TaskStatus } from "../types";

const kw = ref("");
const vals = ref<Record<string, string>>({});
const FIELDS: FilterField[] = [
  { key: "owner", label: "owner" },
  { key: "ver", label: "版本", ph: "按版本名…" },
];
const drawerOpen = ref(false);

const GCOLS: ColDef[] = [
  { key: "name", label: "名称", required: true, w: 220 },
  { key: "status", label: "状态", required: true, w: 120 },
  { key: "note", label: "备注", w: 200 },
  { key: "acts", label: "操作", required: true, w: 110, noResize: true, r: true },
];
const GROWS: { id: string; name: string; status: TaskStatus; note: string }[] = [
  { id: "g1", name: "示例任务 A", status: "running", note: "行内容走动态插槽 #name/#status/#note" },
  { id: "g2", name: "示例任务 B", status: "succeeded", note: "owner 列不传插槽时壳内缺省「—」占位" },
];
</script>

<template>
  <PageHead title="样式模板画廊" crumb="模板单源验收页 · 改模板全应用一起变 · 不进导航" />

  <CardPanel title="① 页头 PageHead（本页顶部即实例）">
    <p class="dim" style="margin: 0; padding: 0 16px 12px">
      title / crumb 纯文本 props；富标题（状态灯/标签）、富副标（含 b）、右侧操作区分别用
      #title / #crumb / #right 插槽；h1 需要加类（如详情页 dh）用 h1-class。
    </p>
  </CardPanel>

  <CardPanel title="② 搜索框 FilterSearchBox">
    <div style="display: flex; gap: 10px; flex-wrap: wrap; align-items: center; padding: 0 16px 12px">
      <FilterSearchBox v-model:kw="kw" v-model:vals="vals" :fields="FIELDS" />
      <FilterSearchBox v-model:kw="kw" :fields="[]" kw-ph="纯搜索壳（fields=[]）" />
      <span class="faint">左：带筛选项菜单（token 输值）；右：纯壳。输入框宽度由父级 :deep(.fsrch) 控制</span>
    </div>
  </CardPanel>

  <CardPanel title="③ 表单分区 FormSection">
    <div style="padding: 0 16px 4px">
      <FormSection :num="1" title="带序号分区" sub="sec-head = sec-num 圆标 + 标题 + small 说明" />
      <FormField label="示例字段" q="FormField = p-row + p-label + 控件">
        <input class="in" placeholder="控件区走默认插槽" />
      </FormField>
      <FormField label="必填项" req>
        <input class="in" placeholder="req 出必填星标，q 出问号提示" />
      </FormField>
      <FormSection :num="2" title="无说明分区" />
      <FormSection title="无序号分区" />
      <FormSection :num="0" title="序号 0 也是合法分区号" />
      <FormSection>无头分区容器（num/title/sub 都不传）——内容直接铺</FormSection>
    </div>
  </CardPanel>

  <CardPanel title="④ 状态灯 / 标签 / chips / 按钮（既有组件与全局类速览）">
    <div style="display: flex; gap: 10px; flex-wrap: wrap; align-items: center; padding: 0 16px 12px">
      <StatusLamp status="running" />
      <StatusLamp status="succeeded" />
      <StatusLamp status="failed" />
      <StatusLamp status="pending" />
      <StatusLamp status="cancelled" />
      <span class="tag">tag 标签</span>
      <span class="chip on">chip.on</span>
      <button class="btn sm">btn sm</button>
      <button class="btn primary">btn primary</button>
    </div>
  </CardPanel>

  <CardPanel title="⑤ 空态 EmptyState">
    <div style="padding: 0 16px 12px">
      <EmptyState text="卡片内空态（不传 colspan → div.empty）" />
    </div>
  </CardPanel>

  <CardPanel title="⑥ 列表表壳 DataTable（⚙ 显隐 + 拖宽 + 空行 + 可点行）">
    <div style="padding: 0 16px 12px">
      <DataTable table-id="gallery-tbl" :cols="GCOLS" table-label="画廊示例表" :rows="GROWS" empty-text="无匹配示例">
        <template #name="{ row: t }"><b>{{ t.name }}</b></template>
        <template #status="{ row: t }"><StatusLamp :status="t.status" /></template>
        <template #note="{ row: t }"><span class="dim">{{ t.note }}</span></template>
        <template #acts><button class="btn sm">示例</button></template>
      </DataTable>
    </div>
  </CardPanel>

  <CardPanel title="⑦ 抽屉壳 DrawerShell">
    <div style="display: flex; gap: 10px; flex-wrap: wrap; align-items: center; padding: 0 16px 12px">
      <button class="btn primary" @click="drawerOpen = true">打开抽屉预览（lg 宽）</button>
      <span class="faint">scrim 点击 / 右上 ✕ → @close；d-body / d-foot 两个内容 div 写在默认插槽</span>
    </div>
  </CardPanel>

  <DrawerShell
    v-if="drawerOpen"
    title="抽屉壳预览 · DrawerShell"
    crumb="挂载即渲染，不带内部 v-if——父级沿用原 v-if 控制挂载；要改抽屉观感只改 DrawerShell"
    size="lg"
    @close="drawerOpen = false"
  >
    <div class="d-body">
      <FormSection :num="1" title="基础配置" sub="分区头 = 圆标 + 标题 + 说明" />
      <FormField label="示例字段">
        <input class="in" placeholder="p-row = 左标签右控件" />
      </FormField>
      <FormSection :num="2" title="分区二" />
      <FormField label="另一个字段">
        <input class="in" />
      </FormField>
      <FormSection>无头分区容器也可以（不传 num/title/sub）</FormSection>
    </div>
    <div class="d-foot">
      <button class="btn" @click="drawerOpen = false">取消</button>
      <button class="btn primary" @click="drawerOpen = false">保存</button>
    </div>
  </DrawerShell>
</template>
