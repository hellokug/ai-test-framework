<script setup lang="ts">
/** 工具库页（对齐 v1 functional2 tools 页 + api32 wireTools）：OpenAI tools 条目表
 * （参数 * 必填标注、被引用脚本数）+ JSON 编辑抽屉（模板/新建/整体替换/删除 409）。 */
import { onMounted, ref } from "vue";
import { ensureLive, live } from "../api/client";
import * as F from "../api/functional";
import { mockTools } from "../data/mock";
import { toast } from "../stores/toast";
import type { ToolEntry } from "../types";
import ToolFormDrawer from "../components/ToolFormDrawer.vue";
import PageHead from "../components/PageHead.vue";
import EmptyState from "../components/EmptyState.vue";
import CardPanel from "../components/CardPanel.vue";

const tools = ref<ToolEntry[]>([]);
const loading = ref(true);
const drawer = ref<ToolEntry | null | undefined>(undefined); // null=新建；undefined=关

async function load(): Promise<void> {
  if (live.value) {
    const data = await F.listTools();
    tools.value = data.items;
  } else {
    tools.value = mockTools().items;
  }
}

onMounted(async () => {
  try {
    await ensureLive();
    await load();
  } catch (err) {
    toast(`工具清单加载失败：${(err as Error).message}`, true);
  } finally {
    loading.value = false;
  }
});

function needLive(): boolean {
  if (!live.value) {
    toast("该操作需 live 模式（后端启动后）可用", true);
    return false;
  }
  return true;
}

async function saveTool(schema: unknown, editName: string | null): Promise<void> {
  if (!needLive()) throw new Error("mock 模式不可保存");
  // RISK: 网络 POST/PUT——写 common 资产文件并重派生引用场景的 cases.jsonl
  if (editName) {
    await F.updateTool(editName, schema);
    toast(`已更新工具 ${editName}（引用它的场景已重新派生）`);
  } else {
    await F.createTool(schema);
    toast(`已新建工具 ${(schema as { function?: { name?: string } })?.function?.name ?? ""}`);
  }
  await load();
}

async function delTool(t: ToolEntry): Promise<void> {
  if (!needLive()) return;
  if (!confirm(`删除工具 ${t.name}？`)) return;
  try {
    // RISK: 网络删除——仍被数据行引用时后端 409 拒删
    await F.deleteTool(t.name);
    toast(`已删除工具 ${t.name}`);
  } catch (err) {
    toast(`删除失败：${(err as Error).message}`, true);
    return;
  }
  await load();
}

function paramsOf(t: ToolEntry): string {
  const ps = t.schema?.function?.parameters || {};
  const req = ps.required || [];
  return Object.keys(ps.properties || {}).map((k) => (req.includes(k) ? `${k}*` : k)).join(", ") || "—";
}
</script>

<template>
  <div class="wrap">
    <PageHead title="工具库" crumb="OpenAI tools 条目 · 脚本行 request.tools 写名字即引用 · 保存时校验、执行时展开完整定义">
      <template #right><button class="btn" :disabled="loading" @click="load">↻ 刷新</button>
        <button class="btn primary" @click="needLive() && (drawer = null)">＋ 新建工具</button></template>
    </PageHead>
    <CardPanel>
      <table>
        <thead>
          <tr><th>工具名</th><th>说明</th><th>参数（* 必填）</th><th>被引用</th><th style="text-align: right">操作</th></tr>
        </thead>
        <tbody>
 <EmptyState v-if="!tools.length" colspan="5">{{ loading ? "加载中…" : "工具库为空 —— 「＋ 新建工具」定义第一个 tool_calls 工具" }}</EmptyState>
          <tr v-for="t in tools" :key="t.name">
            <td class="nw"><b class="mono">{{ t.name }}</b></td>
            <td class="dim">{{ t.description || "—" }}</td>
            <td class="mono dim">{{ paramsOf(t) }}</td>
            <td>
              <span v-if="t.used_by && t.used_by.length">{{ t.used_by.length }} 个脚本</span>
              <span v-else class="faint">未引用</span>
            </td>
            <td style="text-align: right; white-space: nowrap">
              <div class="acts-txt">
                <button class="btn sm" @click="drawer = t">编辑</button>
                <button class="btn sm danger" @click="delTool(t)">删除</button>
              </div>
            </td>
          </tr>
        </tbody>
      </table>
      <div class="footnote">共 {{ tools.length }} 个工具（domain=functional）</div>
        </CardPanel>
  </div>
  <ToolFormDrawer
    v-if="drawer !== undefined"
    :tool="drawer"
    :save="saveTool"
    @close="drawer = undefined"
    @saved="load"
  />
</template>
