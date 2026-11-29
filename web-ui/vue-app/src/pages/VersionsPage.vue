<script setup lang="ts">
/** 版本管理页（对齐 v1 common2 versions 页）：全局版本注册表（与模型无关）清单 +
 * 创建表单（重名 409）+ 删除。任务抽屉「＋ 新版本」共用 createVersion。 */
import { onMounted, ref } from "vue";
import { ensureLive, live } from "../api/client";
import * as C from "../api/common";
import { toast } from "../stores/toast";
import type { VersionEntry } from "../types";
import PageHead from "../components/PageHead.vue";
import CardPanel from "../components/CardPanel.vue";
import EmptyState from "../components/EmptyState.vue";

const versions = ref<VersionEntry[]>([]);
const loading = ref(true);
const form = ref({ version: "", description: "" });
const busy = ref(false);

async function load(): Promise<void> {
  if (live.value) {
    versions.value = (await C.listVersions()).items;
  } else {
    versions.value = [
      { version: "v1.3.0-rc", description: "预发布候选（mock）" },
      { version: "v1.2.0", description: "" },
      { version: "26.11.0", description: "日历版本（mock）" },
    ];
  }
}

onMounted(async () => {
  try {
    await ensureLive();
    await load();
  } catch (err) {
    toast(`版本清单加载失败：${(err as Error).message}`, true);
  } finally {
    loading.value = false;
  }
});

async function create(): Promise<void> {
  const v = form.value.version.trim();
  if (!v) {
    toast("版本号必填", true);
    return;
  }
  if (!live.value) {
    toast("该操作需 live 模式（后端启动后）可用", true);
    return;
  }
  busy.value = true;
  try {
    // RISK: 网络 POST——写全局版本注册表，重名 409
    await C.createVersion(v, form.value.description.trim() || undefined);
    toast(`版本已创建：${v}`);
    form.value = { version: "", description: "" };
    await load();
  } catch (err) {
    toast(`创建失败：${(err as Error).message}${/409/.test((err as Error).message) ? "（版本号已存在）" : ""}`, true);
  } finally {
    busy.value = false;
  }
}

async function del(v: VersionEntry): Promise<void> {
  if (!live.value) {
    toast("该操作需 live 模式（后端启动后）可用", true);
    return;
  }
  if (!confirm(`删除版本 ${v.version}？已归档的结果与历史任务不受影响`)) return;
  try {
    // RISK: 网络删除——注册表条目移除
    await C.deleteVersion(v.version);
    toast(`已删除版本 ${v.version}`);
  } catch (err) {
    toast(`删除失败：${(err as Error).message}`, true);
    return;
  }
  await load();
}
</script>

<template>
  <div class="wrap">
    <PageHead title="版本管理" crumb="全局版本注册表 · 与模型无关（发起处与目标模型自由组合）· 功能任务 spec.version 自动归档结果">
      <template #right><button class="btn" :disabled="loading" @click="load">↻ 刷新</button></template>
    </PageHead>
    <CardPanel>
      <div class="toolbar">
        <input v-model="form.version" class="in" placeholder="版本号（如 v1.3.0）" style="width: 220px" />
        <input v-model="form.description" class="in" placeholder="说明（可空）" style="width: 320px" />
        <button class="btn primary" :disabled="busy" @click="create">＋ 创建版本</button>
      </div>
      <table>
        <thead><tr><th>版本号</th><th>说明</th><th style="text-align: right">操作</th></tr></thead>
        <tbody>
 <EmptyState v-if="!versions.length" colspan="3">{{ loading ? "加载中…" : "暂无版本 —— 上方创建" }}</EmptyState>
          <tr v-for="v in versions" :key="v.version">
            <td class="mono"><b>{{ v.version }}</b></td>
            <td class="dim">{{ v.description || "—" }}</td>
            <td style="text-align: right"><button class="btn sm danger" @click="del(v)">删除</button></td>
          </tr>
        </tbody>
      </table>
      <div class="footnote">共 {{ versions.length }} 个版本 · 重名创建返回 409</div>
        </CardPanel>
  </div>
</template>
