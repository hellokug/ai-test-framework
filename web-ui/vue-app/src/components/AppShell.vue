<script setup lang="ts">
import TopNav from "./TopNav.vue";
import SideNav from "./SideNav.vue";
import Toaster from "./Toaster.vue";
import LiveBadge from "./LiveBadge.vue";
</script>

<template>
  <TopNav />
  <div class="shell">
    <SideNav />
    <main class="page-host">
      <router-view />
    </main>
  </div>
  <LiveBadge />
  <Toaster />
</template>
