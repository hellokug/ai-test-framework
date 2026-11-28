<script setup lang="ts">
/** 请求留痕面板（压测详情页「请求留痕」tab）：每请求一行（request_id / resp_id /
 * 档位 / 状态 / 时延 / tokens），点行展开打码后的 request/response JSON 结构。
 * 取数自包含（不进页面 5s 轮询——留痕是采集端落盘的静态数据，切进 tab 拉一次
 * + 筛选变化重拉）；message 内容后端已打码 ***（结构保留），前端只展示。 */
import { onMounted, ref, watch } from "vue";
import { getRunRequests } from "../api/perf";
import type { RequestTracePage, RequestTraceRow } from "../types";
import PaginationBar from "./PaginationBar.vue";
import FilterSearchBox from "./FilterSearchBox.vue";
import type { FilterField } from "../utils/search";

const props = defineProps<{ runId: number | string | null; live: boolean }>();

const PAGE_SIZE = 50;
const data = ref<RequestTracePage | null>(null);
const loading = ref(true);
const error = ref("");
const level = ref("");
const failedOnly = ref(false);
const kw = ref("");
const vals = ref<Record<string, string>>({});
/** 留痕搜索框筛选项：request_id / resp_id / 错误关键字（服务端 q 多词 AND 匹配） */
const FIELDS: FilterField[] = [
  { key: "req", label: "request_id", ph: "request_id 包含…" },
  { key: "resp", label: "resp_id", ph: "resp_id 包含…" },
  { key: "err", label: "错误关键字", ph: "错误关键字包含…" },
];
const page = ref(1);
const expanded = ref("");

/** 查询串：通用关键词 + 各条件 token 值空白拼接（后端按词拆 AND 匹配） */
function queryQ(): string {
  return [kw.value, ...Object.values(vals.value)].filter((v) => v.trim()).join(" ").trim();
}

async function fetchTrace(): Promise<void> {
  if (props.runId == null || !props.live) {
    data.value = null;
    loading.value = false;
    return;
  }
  loading.value = true;
  error.value = "";
  try {
    data.value = await getRunRequests(props.runId, {
      level: level.value || undefined,
      failed: failedOnly.value || undefined,
      q: queryQ() || undefined,
      offset: (page.value - 1) * PAGE_SIZE,
      limit: PAGE_SIZE,
    });
  } catch (err) {
    // 404（非压测 run / 无 work_dir）降级为「无留痕」空态，其余错误原样展示
    if (/^404/.test((err as Error).message)) data.value = null;
    else error.value = (err as Error).message;
  } finally {
    loading.value = false;
  }
}

/** 筛选变化：页码重置回 1（已在 1 则直接拉；页码 watcher 负责翻页拉取） */
function applyFilters(): void {
  expanded.value = "";
  if (page.value !== 1) page.value = 1;
  else void fetchTrace();
}

function toggleRow(row: RequestTraceRow): void {
  expanded.value = expanded.value === row.request_id ? "" : row.request_id;
}

const pretty = (v: unknown): string => JSON.stringify(v, null, 2) || "—";
const fmtT = (t: number | null | undefined): string =>
  t == null ? "—" : new Date(t * 1000).toLocaleTimeString();
const fmtN = (v: number | null | undefined): string => (v == null ? "—" : String(v));

watch(page, () => void fetchTrace());
watch(() => props.runId, applyFilters);
onMounted(() => void fetchTrace());
</script>

<template>
  <section class="card">
    <div class="card-head">
      <h3>请求留痕</h3>
      <span class="sub">每请求一行 · message 内容已打码 ***（结构保留）· resp_id 可去服务端日志对定位</span>
    </div>
    <div v-if="!live" class="empty">mock 演示数据无请求留痕（需真实运行产出）</div>
    <template v-else>
      <div class="trace-bar">
        <select v-model="level" @change="applyFilters">
          <option value="">全部档位</option>
          <option v-for="lv in data?.levels || []" :key="lv" :value="lv">{{ lv }}</option>
        </select>
        <label class="chk">
          <input v-model="failedOnly" type="checkbox" @change="applyFilters" /> 仅失败
        </label>
        <FilterSearchBox
          v-model:kw="kw"
          v-model:vals="vals"
          :fields="FIELDS"
          kw-ph="request_id / resp_id / 错误关键字（回车查询）"
          @enter="applyFilters"
        />
        <button class="qbtn" @click="applyFilters">查询</button>
      </div>
      <div v-if="loading" class="empty">加载中…</div>
      <div v-else-if="error" class="empty">加载失败：{{ error }}</div>
      <div v-else-if="!data || !data.available" class="empty">
        {{ data?.reason || "该轮无请求留痕产物" }}
      </div>
      <template v-else>
        <div class="tbl-wrap">
          <table>
            <thead>
              <tr>
                <th>request_id</th><th>resp_id</th><th>档位</th><th>状态</th>
                <th class="num">latency_ms</th><th class="num">ttft_ms</th>
                <th class="num">tokens</th><th>完成时刻</th>
              </tr>
            </thead>
            <tbody>
              <tr v-if="!data.items.length">
                <td colspan="8" class="empty">无匹配请求（放宽筛选条件试试）</td>
              </tr>
              <template v-for="row in data.items" :key="row.request_id">
                <tr
                  class="req-row"
                  :class="{ bad: !row.ok, open: expanded === row.request_id }"
                  @click="toggleRow(row)"
                >
                  <td class="mono">{{ row.request_id }}</td>
                  <td class="mono resp" :title="row.resp_id || ''">{{ row.resp_id || "—" }}</td>
                  <td class="mono">{{ row.level }}</td>
                  <td>
                    <span class="st" :class="row.ok ? 'ok' : 'bad'">{{
                      row.ok ? "成功" : `失败${row.status != null ? ` ${row.status}` : ""}`
                    }}</span>
                  </td>
                  <td class="num mono">{{ fmtN(row.latency_ms) }}</td>
                  <td class="num mono">{{ fmtN(row.ttft_ms) }}</td>
                  <td class="num mono">{{ fmtN(row.tokens) }}</td>
                  <td class="mono">{{ fmtT(row.t) }}</td>
                </tr>
                <tr v-if="expanded === row.request_id">
                  <td colspan="8" class="detail-cell">
                    <div class="db-h">request（message 已打码）</div>
                    <pre class="dump">{{ pretty(row.request) }}</pre>
                    <div class="db-h">response（message 已打码）</div>
                    <pre class="dump">{{ pretty(row.response) }}</pre>
                  </td>
                </tr>
              </template>
            </tbody>
          </table>
        </div>
        <PaginationBar :total="data.total" v-model:page="page" :page-size="PAGE_SIZE" unit="条" />
      </template>
    </template>
  </section>
</template>

<style scoped>
.trace-bar {
  display: flex; align-items: center; gap: 10px; padding: 10px 12px;
  border-bottom: 1px solid var(--line);
}
.trace-bar select {
  font: inherit; font-size: 12.5px; padding: 4px 8px; border: 1px solid var(--line);
  border-radius: 6px; background: var(--panel); color: var(--tx);
}
.chk {
  display: flex; align-items: center; gap: 5px; font-size: 12.5px;
  color: var(--tx2); white-space: nowrap; cursor: pointer;
}
.kw {
  flex: 1; min-width: 160px; max-width: 320px; font: inherit; font-size: 12.5px;
  padding: 4px 10px; border: 1px solid var(--line); border-radius: 6px;
  background: var(--panel); color: var(--tx);
}
.qbtn {
  font: inherit; font-size: 12.5px; padding: 4px 14px; border: 1px solid var(--line);
  border-radius: 6px; background: transparent; color: var(--tx2); cursor: pointer;
}
.qbtn:hover { color: var(--ac); border-color: color-mix(in srgb, var(--ac) 45%, transparent); }
.req-row { cursor: pointer; }
.req-row:hover td { background: color-mix(in srgb, var(--ac) 6%, transparent); }
.st { padding: 1px 8px; border-radius: 9px; font-size: 12px; border: 1px solid var(--line); }
.st.ok { color: var(--ac); border-color: color-mix(in srgb, var(--ac) 45%, transparent); }
.st.bad {
  color: var(--bad); border-color: color-mix(in srgb, var(--bad) 45%, transparent);
  background: color-mix(in srgb, var(--bad) 8%, transparent);
}
td.resp { max-width: 200px; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
th.num, td.num { text-align: right; }
.detail-cell { background: color-mix(in srgb, var(--panel) 60%, transparent); }
.db-h { font-size: 12px; color: var(--tx3); margin: 8px 0 4px; }
.dump {
  font-size: 12px; line-height: 1.5; background: var(--panel); border: 1px solid var(--line);
  border-radius: 6px; padding: 8px 10px; overflow: auto; max-height: 300px;
  white-space: pre-wrap; word-break: break-all; margin: 0;
}
</style>
