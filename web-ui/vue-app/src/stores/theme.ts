/** 主题状态（从 App.vue 抽出）：一套主题 = themes.css 一段变量块，
 * 切换写 data-theme + localStorage 持久化。 */
import { ref, watch } from "vue";

export const THEMES = ["ember", "violet", "paper"] as const;
const THEME_KEY = "aite_vue_theme";

export const theme = ref<string>(localStorage.getItem(THEME_KEY) ?? "ember");

function apply(t: string): void {
  document.documentElement.dataset.theme = t;
  // RISK: 写浏览器本地偏好（localStorage），仅本机 UI 偏好持久化，无服务端影响
  localStorage.setItem(THEME_KEY, t);
}
apply(theme.value);
watch(theme, apply);
