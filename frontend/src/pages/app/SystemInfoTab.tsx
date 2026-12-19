import { useQuery } from '@tanstack/react-query'
import { useTranslation } from 'react-i18next'
import { CheckCircle2, AlertTriangle, Tag } from 'lucide-react'
import { systemApi } from '@/api'
import type { SystemInfo, SystemVersion } from '@/api'
import { Spinner } from '@/components/ui'
import styles from './SystemInfoTab.module.css'

// ─── Helpers ──────────────────────────────────────────────────────────

function formatBuildDate(value: string | null, locale: string) {
  if (!value) return null
  const date = new Date(value)
  return isNaN(date.getTime()) ? value : date.toLocaleString(locale)
}

export function versionLabel(v: SystemVersion | undefined) {
  if (!v) return null
  return v.commit_short ? `${v.version} · ${v.commit_short}` : v.version
}

// ─── Version badge (header, all admins) ───────────────────────────────

export function VersionBadge() {
  const { t } = useTranslation()
  const { data } = useQuery({
    queryKey: ['system-version'],
    queryFn: () => systemApi.version().then(r => r.data.data),
    staleTime: Infinity,
  })
  const label = versionLabel(data)
  if (!label) return null

  return (
    <span className={styles.badge} title={t('admin.system.runningVersion')}>
      <Tag size={11} /> Kurbits {label}
    </span>
  )
}

// ─── System tab (system admins) ───────────────────────────────────────

function Row({ label, value, mono }: { label: string; value: React.ReactNode; mono?: boolean }) {
  return (
    <div className={styles.row}>
      <span className={styles.rowLabel}>{label}</span>
      <span className={`${styles.rowValue} ${mono ? styles.mono : ''}`}>{value ?? '—'}</span>
    </div>
  )
}

export default function SystemInfoTab() {
  const { t, i18n } = useTranslation()
  const { data, isLoading } = useQuery<SystemInfo>({
    queryKey: ['system-info'],
    queryFn: () => systemApi.info().then(r => r.data.data),
  })

  if (isLoading) return <div className={styles.loading}><Spinner /></div>
  if (!data) return null

  const dbState = data.database.up_to_date === null ? null : data.database.up_to_date
    ? <span className={styles.ok}><CheckCircle2 size={13} /> {t('admin.system.upToDate')}</span>
    : <span className={styles.warn}><AlertTriangle size={13} /> {t('admin.system.notUpToDate', { head: data.database.head })}</span>

  return (
    <div className={styles.tab}>
      <section className={styles.section}>
        <h3 className={styles.sectionTitle}>{t('admin.system.application')}</h3>
        <Row label={t('admin.system.version')} value={data.version} />
        <Row label={t('admin.system.commit')} value={data.commit} mono />
        <Row label={t('admin.system.ref')} value={data.ref} mono />
        <Row label={t('admin.system.buildDate')} value={formatBuildDate(data.build_date, i18n.language)} />
        <Row label={t('admin.system.environment')} value={data.runtime.environment} />
      </section>

      <section className={styles.section}>
        <h3 className={styles.sectionTitle}>{t('admin.system.database')}</h3>
        <Row label={t('admin.system.dbEngine')} value={
          data.database.server_version
            ? `${data.database.dialect} ${data.database.server_version}`
            : data.database.dialect
        } />
        <Row label={t('admin.system.migration')} value={data.database.revision} mono />
        {dbState && <Row label={t('admin.system.migrationState')} value={dbState} />}
      </section>

      <section className={styles.section}>
        <h3 className={styles.sectionTitle}>{t('admin.system.runtime')}</h3>
        <Row label="Python" value={data.runtime.python} mono />
        <Row label="Flask" value={data.runtime.flask} mono />
        <Row label="SQLAlchemy" value={data.runtime.sqlalchemy} mono />
      </section>
    </div>
  )
}