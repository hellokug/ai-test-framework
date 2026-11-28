<script setup lang="ts">
/** 样式模板画廊（/style/templates，不进导航）：样式模板三件套 + FilterSearchBox 一处看全。
 * owner 验收模板观感只看本页：模板单源，改模板全应用一起变，本页始终渲染当前形态。 */
import { ref } from "vue";
import DrawerShell from "../components/DrawerShell.vue";
import FormSection from "../components/FormSection.vue";
import PageHead from "../components/PageHead.vue";
import FilterSearchBox from "../components/FilterSearchBox.vue";
import StatusLamp from "../components/StatusLamp.vue";
import type { FilterField } from "../utils/search";

const kw = ref("");
const vals = ref<Record<string, string>>({});
const FIELDS: FilterField[] = [
  { key: "owner", label: "owner" },
  { key: "ver", label: "版本", ph: "按版本名…" },
];
const drawerOpen = ref(false);
</script>

<template>
  <PageHead title="样式模板画廊" crumb="模板单源验收页 · 改模板全应用一起变 · 不进导航" />

  <section class="card">
    <div class="card-head"><h3>① 页头 PageHead（本页顶部即实例）</h3></div>
    <p class="dim" style="margin: 0; padding: 0 16px 12px">
      title / crumb 纯文本 props；富标题（状态灯/标签）、富副标（含 b）、右侧操作区分别用
      #title / #crumb / #right 插槽；h1 需要加类（如详情页 dh）用 h1-class。
    </p>
  </section>

  <section class="card">
    <div class="card-head"><h3>② 搜索框 FilterSearchBox</h3></div>
    <div style="display: flex; gap: 10px; flex-wrap: wrap; align-items: center; padding: 0 16px 12px">
      <FilterSearchBox v-model:kw="kw" v-model:vals="vals" :fields="FIELDS" />
      <FilterSearchBox v-model:kw="kw" :fields="[]" kw-ph="纯搜索壳（fields=[]）" />
      <span class="faint">左：带筛选项菜单（token 输值）；右：纯壳。输入框宽度由父级 :deep(.fsrch) 控制</span>
    </div>
  </section>

  <section class="card">
    <div class="card-head"><h3>③ 表单分区 FormSection</h3></div>
    <div style="padding: 0 16px 4px">
      <FormSection :num="1" title="带序号分区" sub="sec-head = sec-num 圆标 + 标题 + small 说明" />
      <div class="p-row">
        <span class="p-label">示例字段</span>
        <input class="in" placeholder="p-row = 左标签右控件" />
      </div>
      <FormSection :num="2" title="无说明分区" />
      <FormSection title="无序号分区" />
      <FormSection :num="0" title="序号 0 也是合法分区号" />
      <FormSection>无头分区容器（num/title/sub 都不传）——内容直接铺</FormSection>
    </div>
  </section>

  <section class="card">
    <div class="card-head"><h3>④ 状态灯 / 标签 / chips / 按钮（既有组件与全局类速览）</h3></div>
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
  </section>

  <section class="card">
    <div class="card-head"><h3>⑤ 抽屉壳 DrawerShell</h3></div>
    <div style="display: flex; gap: 10px; flex-wrap: wrap; align-items: center; padding: 0 16px 12px">
      <button class="btn primary" @click="drawerOpen = true">打开抽屉预览（lg 宽）</button>
      <span class="faint">scrim 点击 / 右上 ✕ → @close；d-body / d-foot 两个内容 div 写在默认插槽</span>
    </div>
  </section>

  <DrawerShell
    v-if="drawerOpen"
    title="抽屉壳预览 · DrawerShell"
    crumb="挂载即渲染，不带内部 v-if——父级沿用原 v-if 控制挂载；要改抽屉观感只改 DrawerShell"
    size="lg"
    @close="drawerOpen = false"
  >
    <div class="d-body">
      <FormSection :num="1" title="基础配置" sub="分区头 = 圆标 + 标题 + 说明" />
      <div class="p-row">
        <span class="p-label">示例字段</span>
        <input class="in" placeholder="p-row = 左标签右控件" />
      </div>
      <FormSection :num="2" title="分区二" />
      <div class="p-row">
        <span class="p-label">另一个字段</span>
        <input class="in" />
      </div>
      <FormSection>无头分区容器也可以（不传 num/title/sub）</FormSection>
    </div>
    <div class="d-foot">
      <button class="btn" @click="drawerOpen = false">取消</button>
      <button class="btn primary" @click="drawerOpen = false">保存</button>
    </div>
  </DrawerShell>
</template>
