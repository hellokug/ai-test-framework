import { createApp } from "vue";
import App from "./App.vue";
import router from "./router";
import { probeLive } from "./api/client";
import "./styles/themes.css";
import "./styles/base.css";

createApp(App).use(router).mount("#app");

// boot 探活：live/mock 双模判定（徽标 + 各页数据源切换；页面经 ensureLive 复用同一次）
void probeLive();
