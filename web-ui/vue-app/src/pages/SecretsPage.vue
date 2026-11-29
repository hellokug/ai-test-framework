<script setup lang="ts">
/** 密钥管理页（对齐 v1 common2 secrets 页）：掩码表 + 录入（PUT 密文落盘）+ 删除。
 * 仅名称 + 掩码回显，明文不回传。 */
import { onMounted, ref } from "vue";
import { ensureLive, live } from "../api/client";
import * as C from "../api/common";
import { toast } from "../stores/toast";
import type { SecretEntry } from "../types";
import PageHead from "../components/PageHead.vue";
import CardPanel from "../components/CardPanel.vue";
import EmptyState from "../components/EmptyState.vue";

const secrets = ref<SecretEntry[]>([]);
const loading = ref(true);
const form = ref({ name: "", value: "" });
const busy = ref(false);

async function load(): Promise<void> {
  if (live.value) {
    secrets.value = (await C.listSecrets()).items;
  } else {
    secrets.value = [
      { name: "OPENAI_API_KEY", mask: "sk-…3f2a" },
      { name: "GW_A_KEY", mask: "****" },
    ];
  }
}

onMounted(async () => {
  try {
    await ensureLive();
    await load();
  } catch (err) {
    toast(`密钥清单加载失败：${(err as Error).message}`, true);
  } finally {
    loading.value = false;
  }
});

async function put(): Promise<void> {
  const f = form.value;
  if (!f.name.trim() || !f.value) {
    toast("密钥名与值均必填", true);
    return;
  }
  if (!live.value) {
    toast("该操作需 live 模式（后端启动后）可用", true);
    return;
  }
  if (!confirm(`录入密钥 ${f.name.trim()}？（密文落盘，明文不再回显）`)) return;
  busy.value = true;
  try {
    // RISK: 网络 PUT——密钥明文经服务端写密钥库（落盘前仅本次请求携带）
    await C.putSecret(f.name.trim(), f.value);
    toast(`已录入 ${f.name.trim()}（掩码回显）`);
    form.value = { name: "", value: "" };
    await load();
  } catch (err) {
    toast(`录入失败：${(err as Error).message}`, true);
  } finally {
    busy.value = false;
  }
}

async function del(s: SecretEntry): Promise<void> {
  if (!live.value) {
    toast("该操作需 live 模式（后端启动后）可用", true);
    return;
  }
  if (!confirm(`删除密钥 ${s.name}？引用它的任务配置将无法解析`)) return;
  try {
    // RISK: 网络删除——密钥仓条目移除，引用处即刻失效
    await C.deleteSecret(s.name);
    toast(`已删除 ${s.name}`);
  } catch (err) {
    toast(`删除失败：${(err as Error).message}`, true);
    return;
  }
  await load();
}
</script>

<template>
  <div class="wrap">
    <PageHead title="密钥管理" crumb="密钥仓（api_key_env 引用名）· 掩码回显 · 明文不回传">
      <template #right><button class="btn" :disabled="loading" @click="load">↻ 刷新</button></template>
    </PageHead>
    <CardPanel>
      <div class="toolbar">
        <input v-model="form.name" class="in mono" placeholder="密钥名（环境变量名，如 OPENAI_API_KEY）" style="width: 300px" />
        <input v-model="form.value" class="in" type="password" placeholder="密钥值（密文落盘）" style="width: 320px" />
        <button class="btn primary" :disabled="busy" @click="put">录入</button>
      </div>
      <table>
        <thead><tr><th>密钥名</th><th>掩码</th><th style="text-align: right">操作</th></tr></thead>
        <tbody>
 <EmptyState v-if="!secrets.length" colspan="3">{{ loading ? "加载中…" : "密钥仓为空 —— 上方录入第一条" }}</EmptyState>
          <tr v-for="s in secrets" :key="s.name">
            <td class="mono"><b>{{ s.name }}</b></td>
            <td class="mono dim">{{ s.mask || "****" }}</td>
            <td style="text-align: right"><button class="btn sm danger" @click="del(s)">删除</button></td>
          </tr>
        </tbody>
      </table>
      <div class="footnote">共 {{ secrets.length }} 条 · 模型注册/任务抽屉按名引用</div>
        </CardPanel>
  </div>
</template>
