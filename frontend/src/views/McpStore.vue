<script setup lang="ts">
import AdminMcpCatalog from '@/components/admin/AdminMcpCatalog.vue'
import { useUserStore } from '@/stores/user'

const user = useUserStore()
</script>

<template>
  <div class="rw-page-scroll mcp-store">
    <AdminMcpCatalog v-if="user.isAuthenticated" workbench :can-publish="user.adminIdentity?.access_level === 'global_admin'" />
    <p v-else>{{ $t('mcpCatalog.signIn') }}</p>
  </div>
</template>

<style scoped>
.mcp-store { padding: clamp(16px, 4vw, 48px); width: 100%; overflow-y: auto; }
</style>
