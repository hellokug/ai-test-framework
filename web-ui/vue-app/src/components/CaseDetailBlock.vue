<script setup lang="ts">
/** 单条用例详情块（对齐 v1 caseBlock）：行头（判定/行 id/标签/失败首行/编辑直达）+
 * 展开体（断言期望 vs 实际对照表、请求头、请求体、响应体、引擎原始日志）。
 * 长文本 300 字符折叠展开；复制/下载 .json。 */
import { computed, ref } from "vue";
import type { CaseRecord } from "../types";
import { buildAssertRows, downloadJson, splitRequestTrace } from "../utils/caseTrace";

const props = defineProps<{ c: CaseRecord; failed: boolean }>();
const emit = defineEmits<{ editCase: [rowId: string, scenario: string] }>();

const open = ref(props.failed); // 失败用例默认展开（v1 行为：失败详情直出）
const COLLAPSE_AT = 300;

const trace = computed(() => splitRequestTrace(props.c));
const assertRows = computed(() => buildAssertRows(props.c.expected, props.c.output));
const errFirst = computed(() => (props.c.error || "").split("\n")[0] || "");

function clipText(text: string): string {
  return text.length > COLLAPSE_AT ? `${text.slice(0, COLLAPSE_AT)}…` : text;
}
const expanded = ref(new Set<string>());
function toggle(key: string): void {
  expanded.value.has(key) ? expanded.value.delete(key) : expanded.value.add(key);
}
function isLong(text: string): boolean {
  return text.length > COLLAPSE_AT;
}

async function copyText(text: string, ev: Event): Promise<void> {
  try {
    await navigator.clipboard.writeText(text);
    const b = ev.target as HTMLButtonElement;
    const orig = b.textContent;
    b.textContent = "已复制 ✓";
    setTimeout(() => {
      b.textContent = orig;
    }, 1200);
  } catch {
    /* 剪贴板权限被拒：按钮文案不再变化 */
  }
}

const md = computed(() =>
  typeof props.c.metadata === "object" && props.c.metadata ? (props.c.metadata as Record<string, unknown>) : {},
);
</script>

<template>
  <div class="case-item" :class="{ fail: failed }">
    <div class="case-item-head" @click="open = !open">
      <span class="lamp" :class="failed ? 'bad' : 'ok'"><i></i>{{ failed ? "失败" : "通过" }}</span>
      <span class="mono" style="font-weight: 650">{{ c.external_key || c.id || "—" }}</span>
      <span v-if="md.case_id" class="tag mono" title="外部用例 id">用例 {{ md.case_id }}</span>
      <span v-if="md.type" class="tag" title="行类型">{{ md.type }}</span>
      <span v-if="md.level" class="tag" title="优先级等级">{{ md.level }}</span>
      <span v-if="failed && errFirst" class="err-first" :title="c.error">{{ errFirst }}</span>
      <span v-else style="flex: 1"></span>
      <button
        class="btn sm"
        type="button"
        title="打开所属脚本并定位此行编辑"
        @click.stop="emit('editCase', c.external_key || '', c.dataset || '')"
      >
        编辑
      </button>
      <button class="btn sm" type="button" @click.stop="open = !open">{{ open ? "收起" : "详情" }}</button>
    </div>
    <div v-if="open" class="case-item-body">
      <template v-if="assertRows.length">
        <div class="sec-title">
          断言判定
          <span class="lamp" :class="failed ? 'bad' : 'ok'"><i></i>{{ failed ? "不通过" : "通过" }}</span>
          <button class="btn sm" type="button" style="padding: 1px 8px; font-size: 11px" @click="copyText(JSON.stringify(c.expected ?? {}, null, 2), $event)">
            复制断言配置
          </button>
        </div>
        <table class="assert-tbl">
          <thead>
            <tr><th>断言项</th><th class="expect">期望</th><th>实际</th></tr>
          </thead>
          <tbody>
            <tr v-for="r in assertRows" :key="r.name">
              <td class="name">{{ r.name }}</td>
              <td>{{ r.expect }}</td>
              <td>{{ r.actual }}</td>
            </tr>
          </tbody>
        </table>
      </template>

      <template v-if="trace.headers">
        <div class="sec-title">
          请求头
          <button class="btn sm" type="button" style="padding: 1px 8px; font-size: 11px" @click="copyText(trace.headers!, $event)">复制请求头</button>
        </div>
        <pre class="dump">{{ trace.headers }}</pre>
      </template>

      <div class="sec-title">
        请求体 · {{ trace.head }}
        <button class="btn sm" type="button" style="padding: 1px 8px; font-size: 11px" @click="copyText(trace.bodyText, $event)">复制请求体</button>
        <button class="btn sm" type="button" style="padding: 1px 8px; font-size: 11px" @click="downloadJson(trace.bodyObj, `${c.external_key || 'case'}-request.json`)">
          下载 .json
        </button>
      </div>
      <div class="dump-wrap">
        <pre class="dump" :class="{ clipped: isLong(trace.bodyText) && !expanded.has('body') }">{{ expanded.has("body") ? trace.bodyText : clipText(trace.bodyText) }}</pre>
        <button v-if="isLong(trace.bodyText)" class="btn sm" type="button" style="margin-top: 3px; padding: 1px 8px; font-size: 11px" @click="toggle('body')">
          {{ expanded.has("body") ? "收起" : `展开全文（共 ${trace.bodyText.length} 字符）` }}
        </button>
      </div>

      <div class="sec-title">
        响应体<template v-if="trace.status !== null"> · HTTP {{ trace.status }}</template>
        <button class="btn sm" type="button" style="padding: 1px 8px; font-size: 11px" @click="copyText(trace.respText, $event)">复制响应体</button>
        <button class="btn sm" type="button" style="padding: 1px 8px; font-size: 11px" @click="downloadJson(trace.respRaw, `${c.external_key || 'case'}-response.json`)">
          下载 .json
        </button>
      </div>
      <div class="dump-wrap">
        <pre class="dump" :class="{ clipped: isLong(trace.respText) && !expanded.has('resp') }">{{ expanded.has("resp") ? trace.respText : clipText(trace.respText) }}</pre>
        <button v-if="isLong(trace.respText)" class="btn sm" type="button" style="margin-top: 3px; padding: 1px 8px; font-size: 11px" @click="toggle('resp')">
          {{ expanded.has("resp") ? "收起" : `展开全文（共 ${trace.respText.length} 字符）` }}
        </button>
      </div>

      <div v-if="failed && c.error" class="log-box">
        <div style="font-weight: 650; font-size: 12.5px; color: var(--bad); margin-bottom: 4px">引擎原始日志</div>
        <div class="first">{{ errFirst }}</div>
        <pre>{{ c.error }}</pre>
      </div>
    </div>
  </div>
</template>
