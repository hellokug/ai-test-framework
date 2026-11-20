<script setup lang="ts">
/** 新建评估场景抽屉（功能/精度两域共用，对齐 v1 scnDrawer）：显示名/场景 id/
 * 维度标签（共享标签库 chips，自定义即登记）/说明。提交语义由页面注入（create 回调），
 * 组件本身不碰 API——两域 POST 路径不同。 */
import { onMounted, ref } from "vue";
import { toast } from "../stores/toast";

const props = defineProps<{
  domainLabel: string;
  /** 已有标签（共享标签库） */
  tags: string[];
  create: (body: { id: string; display_name: string; dimension: string; description: string }) => Promise<void>;
}>();
const emit = defineEmits<{ close: []; saved: [] }>();

const form = ref({ display_name: "", id: "", dimension: "", description: "" });
const busy = ref(false);

const ID_RE = /^[a-z][a-z0-9/-_]{1,63}$/;

onMounted(() => {
  form.value.display_name = "";
  form.value.id = "";
  form.value.dimension = props.tags[0] ?? "";
  form.value.description = "";
});

function pickTag(t: string): void {
  form.value.dimension = form.value.dimension === t ? "" : t;
}

async function submit(): Promise<void> {
  const f = form.value;
  if (!f.display_name.trim()) {
    toast("请填写场景中文名称", true);
    return;
  }
  if (!ID_RE.test(f.id.trim())) {
    toast("场景编号不合法：小写字母开头，允许字母/数字/-/_，2-64 位（创建后不可改）", true);
    return;
  }
  busy.value = true;
  try {
    await props.create({
      id: f.id.trim(),
      display_name: f.display_name.trim(),
      dimension: f.dimension.trim(),
      description: f.description.trim(),
    });
    emit("saved");
    emit("close");
  } catch (err) {
    toast(`创建失败：${(err as Error).message}`, true);
  } finally {
    busy.value = false;
  }
}
</script>

<template>
  <div>
    <div class="scrim" @click="$emit('close')"></div>
    <aside class="drawer">
      <div class="d-head">
        <div class="row"><h2>新建评估场景 · {{ domainLabel }}</h2><div class="op" @click="$emit('close')">✕</div></div>
        <div class="crumb">场景 = 目录即注册表：创建后即可在其中沉淀脚本（数据行）</div>
      </div>
      <div class="d-body">
        <div class="form-sec">
          <div class="sec-head"><span class="sec-num">1</span><b>基础信息</b><small>标识与归属</small></div>
          <div class="p-row">
            <span class="p-label">场景中文名<i class="req">*</i></span>
            <input v-model="form.display_name" class="in" placeholder="卡片标题 / 场景树 / 大屏维度行名" style="max-width: 380px" />
          </div>
          <div class="p-row">
            <span class="p-label">场景编号<i class="req">*</i></span>
            <input v-model="form.id" class="in mono" placeholder="如 api_params（小写字母开头，创建后不可改）" style="max-width: 380px" />
          </div>
          <div class="p-row">
            <span class="p-label">维度标签</span>
            <div>
              <div class="chips-edit">
                <span
                  v-for="t in tags"
                  :key="t"
                  class="chip"
                  :class="{ on: form.dimension === t }"
                  style="cursor: pointer"
                  @click="pickTag(t)"
                >{{ t }}</span>
                <span v-if="!tags.length" class="faint">（标签库为空，可手填）</span>
              </div>
              <div class="keyrow" style="margin-top: 8px">
                <input v-model="form.dimension" class="in" placeholder="或手填自定义标签（保存时登记进共享标签库）" style="max-width: 380px" />
              </div>
            </div>
          </div>
          <div class="p-row">
            <span class="p-label">一句话说明</span>
            <input v-model="form.description" class="in" placeholder="该场景测什么" style="max-width: 380px" />
          </div>
        </div>
      </div>
      <div class="d-foot">
        <button class="btn" :disabled="busy" @click="$emit('close')">取消</button>
        <button class="btn primary" :disabled="busy" @click="submit">创建场景（真实校验）</button>
      </div>
    </aside>
  </div>
</template>
