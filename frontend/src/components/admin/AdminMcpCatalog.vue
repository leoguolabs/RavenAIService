<script setup lang="ts">
import { onMounted, ref } from 'vue'
import { useI18n } from 'vue-i18n'
import { Download, RefreshCw, Upload } from 'lucide-vue-next'
import { userToken } from '@/api/user'
import { downloadFile } from '@/utils'
import { adminToken } from '@/api/admin'
import { API_BASE_URL } from '@/api'
import { getActiveLocale, LOCALE_HEADER } from '@/i18n/runtime'

interface Release {
  id: string
  name: string
  version: string
  target: string
  size: number
  published_at: string
  release_notes: string
}

const props = withDefaults(defineProps<{ workbench?: boolean; canPublish?: boolean }>(), { canPublish: true })
const { t, locale } = useI18n()
const releases = ref<Release[]>([])
const fileInput = ref<HTMLInputElement>()
const busy = ref(false)
const error = ref('')
const published = ref('')

async function request<T>(body?: FormData): Promise<T> {
  const endpoint = props.workbench && !body ? '/api/v1/mcp-catalog' : '/admin/mcp-catalog/releases'
  const token = props.workbench ? userToken.get() : adminToken.get()
  const response = await fetch(`${API_BASE_URL}${endpoint}`, {
    method: body ? 'POST' : 'GET',
    headers: { Authorization: `Bearer ${token || ''}`, [LOCALE_HEADER]: getActiveLocale() },
    body,
    cache: 'no-store',
  })
  if (!response.ok) {
    const data = await response.json().catch(() => null)
    throw new Error(typeof data?.detail === 'string' ? data.detail : t('mcpCatalog.requestError'))
  }
  return response.json()
}

async function refresh() {
  busy.value = true
  error.value = ''
  try {
    releases.value = await request<Release[]>()
  } catch (cause) {
    error.value = cause instanceof Error ? cause.message : t('mcpCatalog.requestError')
  } finally {
    busy.value = false
  }
}

async function publish() {
  const file = fileInput.value?.files?.[0]
  if (!file || busy.value) return
  busy.value = true
  error.value = ''
  published.value = ''
  const body = new FormData()
  body.append('file', file)
  try {
    const release = await request<Release>(body)
    published.value = t('mcpCatalog.published', { name: release.name, version: release.version })
    if (fileInput.value) fileInput.value.value = ''
    releases.value = await request<Release[]>()
  } catch (cause) {
    error.value = cause instanceof Error ? cause.message : t('mcpCatalog.requestError')
  } finally {
    busy.value = false
  }
}

async function download(release: Release) {
  busy.value = true
  error.value = ''
  try {
    const url = `${API_BASE_URL}/api/v1/mcp-catalog/${release.id}/${release.target}/${release.version}/download`
    const response = await fetch(url, { headers: { Authorization: `Bearer ${userToken.get()}` } })
    if (!response.ok) throw new Error(t('mcpCatalog.requestError'))
    downloadFile(await response.blob(), `${release.id}-${release.target}-${release.version}.zip`)
  } catch (cause) {
    error.value = cause instanceof Error ? cause.message : t('mcpCatalog.requestError')
  } finally {
    busy.value = false
  }
}

onMounted(refresh)
</script>

<template>
  <section class="mcp-catalog">
    <div class="mcp-catalog-heading">
      <h2>{{ t('adminNav.mcpCatalog') }}</h2>
      <button class="mcp-catalog-button" type="button" :disabled="busy" @click="refresh">
        <RefreshCw :size="15" aria-hidden="true" />
        {{ t('common.refresh') }}
      </button>
    </div>
    <form v-if="canPublish" class="mcp-catalog-form" @submit.prevent="publish">
      <label>
        <span>{{ t('mcpCatalog.bundle') }}</span>
        <input ref="fileInput" type="file" accept=".zip,application/zip" required :disabled="busy" />
      </label>
      <button class="mcp-catalog-button mcp-catalog-publish" type="submit" :disabled="busy">
        <Upload :size="15" aria-hidden="true" />
        {{ t('mcpCatalog.publish') }}
      </button>
    </form>
    <p v-if="error" role="alert" class="mcp-catalog-error">{{ error }}</p>
    <p v-if="published" role="status">{{ published }}</p>
    <p v-if="!busy && !error && !releases.length" class="mcp-catalog-muted">{{ t('mcpCatalog.empty') }}</p>
    <ul v-if="releases.length" class="mcp-catalog-list" :aria-label="t('mcpCatalog.releases')">
      <li v-for="release in releases" :key="`${release.id}-${release.target}-${release.version}`">
        <div>
          <strong>{{ release.name }}</strong>
          <div class="mcp-catalog-muted">{{ release.id }} · {{ release.target }}</div>
          <p v-if="release.release_notes">{{ release.release_notes }}</p>
        </div>
        <div class="mcp-catalog-version">
          <code>{{ release.version }}</code>
          <button v-if="workbench" class="mcp-catalog-button" type="button" :disabled="busy" @click="download(release)">
            <Download :size="14" aria-hidden="true" />{{ t('mcpCatalog.download') }}
          </button>
          <time :datetime="release.published_at">{{ new Date(release.published_at).toLocaleDateString(locale) }}</time>
        </div>
      </li>
    </ul>
  </section>
</template>

<style scoped>
.mcp-catalog { display: grid; gap: 1rem; color: var(--text-primary, inherit); }
.mcp-catalog-heading, .mcp-catalog-form, .mcp-catalog-list li {
  display: flex;
  align-items: center;
  gap: 1rem;
  justify-content: space-between;
}
.mcp-catalog-heading h2 { font-size: 1.25rem; font-weight: 650; }
.mcp-catalog-form, .mcp-catalog-list {
  border: 1px solid var(--border-color, #94a3b855);
  border-radius: 12px;
  margin: 0;
}
.mcp-catalog-form, .mcp-catalog-list li { padding: 1rem; }
.mcp-catalog-form { flex-wrap: wrap; }
.mcp-catalog-form label { display: grid; gap: 0.4rem; min-width: 0; max-width: 100%; }
.mcp-catalog-form input { max-width: 100%; }
.mcp-catalog-list li + li { border-top: 1px solid var(--border-color, #94a3b855); }
.mcp-catalog-list li > div:first-child { min-width: 0; overflow-wrap: anywhere; }
.mcp-catalog-list p { white-space: pre-wrap; margin-top: 0.35rem; }
.mcp-catalog-button { display: inline-flex; gap: 0.4rem; align-items: center; padding: 0.45rem 0.8rem; border: 1px solid #94a3b855; border-radius: 7px; }
.mcp-catalog-button:disabled { opacity: 0.5; }
.mcp-catalog-publish { background: #06768a; color: white; border-color: transparent; }
.mcp-catalog-version { display: grid; justify-items: end; gap: 0.2rem; font-size: 0.85rem; white-space: nowrap; }
.mcp-catalog-muted, .mcp-catalog-version time { opacity: 0.7; }
.mcp-catalog-error { color: #d84d56; }
</style>
