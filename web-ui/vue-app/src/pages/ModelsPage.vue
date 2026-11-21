<script setup lang="ts">
/** 模型管理页（对齐 v1 common2 models 页）：DB 注册网关别名表（openai_compatible）
 * + 注册/编辑抽屉（密钥下拉 = 密钥库 | 仅环境变量 | 现场归档）。 */
import { computed, onMounted, ref } from "vue";
import { ensureLive, live } from "../api/client";
import * as C from "../api/common";
import { toast } from "../stores/toast";
import type { CommonModel, DbModel, SecretEntry } from "../types";

const models = ref<DbModel[]>([]);
const commons = ref<CommonModel[]>([]);
const secrets = ref<SecretEntry[]>([]);
const loading = ref(true);
const drawer = ref<{ edit: DbModel | null } | null>(null);
const busy = ref(false);

const form = ref({ name: "", baseUrl: "", model: "", keySel: "", keyEnv: "", keyValue: "" });

/** 预制行剔除与注册同名条目：注册经 POST /models 已同步进 common.yaml，同名不重复展示 */
const commonExtra = computed<CommonModel[]>(() => {
  const registered = new Set(models.value.map((m) => m.name));
  return commons.value.filter((c) => !registered.has(c.name));
});

async function load(): Promise<void> {
  if (live.value) {
    const [ms, cs, ss] = await Promise.all([
      C.listDbModels().catch(() => ({ count: 0, items: [] as DbModel[] })),
      C.listCommonModels().catch(() => ({ count: 0, items: [] as CommonModel[] })),
      C.listSecrets().catch(() => ({ count: 0, items: [] as SecretEntry[] })),
    ]);
    models.value = ms.items;
    commons.value = cs.items;
    secrets.value = ss.items;
  } else {
    models.value = [
      { id: "m01", name: "内网网关A", base_url: "http://10.1.2.3:8000/v1", model: "qwen2.5-72b", api_key_env: "GW_A_KEY" },
      { id: "m02", name: "deepseek-proxy", base_url: "https://api.deepseek.com/v1", model: "deepseek-chat" },
    ];
    commons.value = [
      { name: "ollama-local", base_url: "http://localhost:11434/v1", model: "qwen2.5:3b" },
      { name: "judge-llm", base_url: "https://api.deepseek.com/v1", model: "deepseek-chat", api_key_env: "DEEPSEEK_API_KEY" },
    ];
    secrets.value = [{ name: "OPENAI_API_KEY", mask: "sk-…3f2a" }];
  }
}

onMounted(async () => {
  try {
    await ensureLive();
    await load();
  } catch (err) {
    toast(`模型清单加载失败：${(err as Error).message}`, true);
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

function openDrawer(edit: DbModel | null): void {
  form.value = {
    name: edit?.name || "",
    baseUrl: edit?.base_url || "",
    model: edit?.model || "",
    keySel: edit?.api_key_env || "",
    keyEnv: "",
    keyValue: "",
  };
  drawer.value = { edit };
}

async function submit(): Promise<void> {
  const f = form.value;
  if (!f.name.trim()) {
    toast("网关别名必填", true);
    return;
  }
  const keyEnv =
    f.keySel === "__env__" ? f.keyEnv.trim() : f.keySel === "__archive__" ? "" : f.keySel;
  busy.value = true;
  try {
    // RISK: 网络 POST/PUT——写 common.yaml/DB 注册；__archive__ 模式密钥明文经服务端归档
    if (drawer.value?.edit) {
      await C.updateModel(drawer.value.edit.id, {
        name: f.name.trim(),
        base_url: f.baseUrl.trim(),
        model: f.model.trim(),
        ...(keyEnv ? { api_key_env: keyEnv } : {}),
      });
      toast(`已更新模型 ${f.name.trim()}`);
    } else {
      const row = await C.createModel({
        name: f.name.trim(),
        base_url: f.baseUrl.trim(),
        model: f.model.trim(),
        ...(keyEnv ? { api_key_env: keyEnv } : {}),
      });
      toast(`已注册 ${row.name}${row.key_archived ? `（密钥已归档为 ${row.key_archived}）` : ""}`);
    }
    drawer.value = null;
    await load();
  } catch (err) {
    toast(`保存失败：${(err as Error).message}`, true);
  } finally {
    busy.value = false;
  }
}

async function delModel(m: DbModel): Promise<void> {
  if (!needLive()) return;
  if (!confirm(`删除模型注册 ${m.name}？`)) return;
  try {
    // RISK: 网络删除——注册项移除（引用它的任务 spec 持快照不受影响）
    await C.deleteModel(m.id);
    toast(`已删除 ${m.name}`);
  } catch (err) {
    toast(`删除失败：${(err as Error).message}`, true);
    return;
  }
  await load();
}
</script>

<template>
  <div class="wrap">
    <header class="phead">
      <div>
        <h1>模型管理</h1>
        <div class="crumb">DB 注册网关别名（openai_compatible）· 任务目标模型下拉「注册」来源 · 预制模型来自 common.yaml（随配置发布）</div>
      </div>
      <div class="phead-r">
        <button class="btn" :disabled="loading" @click="load">↻ 刷新</button>
        <button class="btn primary" @click="needLive() && openDrawer(null)">＋ 注册模型</button>
      </div>
    </header>
    <section class="card">
      <table>
        <thead>
          <tr><th>网关别名</th><th>来源</th><th>base_url</th><th>模型名</th><th>密钥环境变量</th><th style="text-align: right">操作</th></tr>
        </thead>
        <tbody>
          <tr v-if="!models.length && !commonExtra.length"><td colspan="6" class="empty">{{ loading ? "加载中…" : "暂无注册模型 —— 「＋ 注册模型」添加网关别名" }}</td></tr>
          <tr v-for="m in models" :key="m.id">
            <td><b>{{ m.name }}</b></td>
            <td><span class="tag">注册</span></td>
            <td class="mono dim">{{ m.base_url || "—" }}</td>
            <td class="mono">{{ m.model || "—" }}</td>
            <td class="mono dim">{{ m.api_key_env || "—" }}</td>
            <td style="text-align: right; white-space: nowrap">
              <div class="acts-txt">
                <button class="btn sm" @click="openDrawer(m)">编辑</button>
                <button class="btn sm danger" @click="delModel(m)">删除</button>
              </div>
            </td>
          </tr>
          <tr v-for="c in commonExtra" :key="`common-${c.name}`">
            <td><b>{{ c.name }}</b></td>
            <td><span class="tag" style="color: var(--ac)">预制</span></td>
            <td class="mono dim">{{ c.base_url || "—" }}</td>
            <td class="mono">{{ c.model || "—" }}</td>
            <td class="mono dim">{{ c.api_key_env || "—" }}</td>
            <td style="text-align: right; white-space: nowrap"><span class="tag">随 common.yaml 发布</span></td>
          </tr>
        </tbody>
      </table>
      <div class="footnote">共 {{ models.length }} 个注册模型 · {{ commonExtra.length }} 个预制（common.yaml，改配置文件后刷新即见）</div>
    </section>
  </div>

  <div v-if="drawer">
    <div class="scrim" @click="drawer = null"></div>
    <aside class="drawer">
      <div class="d-head">
        <div class="row"><h2>{{ drawer.edit ? `编辑模型 · ${drawer.edit.name}` : "注册模型" }}</h2><div class="op" @click="drawer = null">✕</div></div>
        <div class="crumb">openai_compatible 网关别名 · 任务抽屉「注册」来源即此处</div>
      </div>
      <div class="d-body">
        <div class="form-sec">
          <div class="p-row">
            <span class="p-label">网关别名<i class="req">*</i></span>
            <input v-model="form.name" class="in" placeholder="如 内网网关A（任务下拉显示名）" style="max-width: 380px" />
          </div>
          <div class="p-row">
            <span class="p-label">base_url</span>
            <input v-model="form.baseUrl" class="in mono" placeholder="如 http://10.1.2.3:8000/v1" style="max-width: 380px" />
          </div>
          <div class="p-row">
            <span class="p-label">模型名</span>
            <input v-model="form.model" class="in mono" placeholder="请求体 model 字段" style="max-width: 380px" />
          </div>
          <div class="p-row">
            <span class="p-label">鉴权密钥</span>
            <div>
              <select v-model="form.keySel" class="in" style="max-width: 380px">
                <option value="">不显式指定</option>
                <option v-for="s in secrets" :key="s.name" :value="s.name">{{ s.name }}{{ s.mask ? ` 🔑 ${s.mask}` : "" }}</option>
                <option value="__env__">仅环境变量（手填名字）</option>
                <option value="__archive__">现场录入（服务端归档为 AITE_KEY_<别名>）</option>
              </select>
              <input v-if="form.keySel === '__env__'" v-model="form.keyEnv" class="in" placeholder="本机已有变量名" style="max-width: 380px; margin-top: 8px" />
              <input v-if="form.keySel === '__archive__'" v-model="form.keyValue" class="in" type="password" placeholder="粘贴密钥明文（服务端写密钥库后不再回显）" style="max-width: 380px; margin-top: 8px" />
            </div>
          </div>
        </div>
      </div>
      <div class="d-foot">
        <button class="btn" :disabled="busy" @click="drawer = null">取消</button>
        <button class="btn primary" :disabled="busy" @click="submit">{{ drawer.edit ? "保存修改" : "注册" }}</button>
      </div>
    </aside>
  </div>
</template>
