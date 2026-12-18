import { useState } from 'react'
import type { ReactNode } from 'react'
import { useQuery, useInfiniteQuery } from '@tanstack/react-query'
import { useNavigate } from 'react-router-dom'
import {
  ListTree, FileCheck, MapPin, Image, CalendarRange, Layers,
  ChevronDown, ChevronRight, ExternalLink,
} from 'lucide-react'
import { nodesApi, nodeRelationsApi } from '@/api'
import { Spinner } from '@/components/ui'
import { useTranslation } from 'react-i18next'
import styles from './NodeOverviewTab.module.css'

interface NodeOverview {
  descendant_count: number
  child_count: number
  levels: { level: string; direct: number; total: number }[]
  description_status: Record<string, number>
  access_status: Record<string, number>
  portal_published: number
  placement: {
    placeable: number
    placed: number
    checked_out: number
    unplaced: number
    in_storage: number
  }
  digitization: {
    objects: number
    objects_with_representations: number
    nodes_with_representations: number
    files: number
  }
  date_range: { start: string | null; end: string | null }
}

const TREE_NODES_PER_PAGE = 25

// ─── Overview tab ─────────────────────────────────────────────────────

export default function NodeOverviewTab({ nodeId }: { nodeId: number }) {
  const { t, i18n } = useTranslation()

  const { data, isLoading } = useQuery({
    queryKey: ['node-overview', nodeId],
    queryFn: () => nodesApi.overview(nodeId).then(r => r.data.data as NodeOverview),
  })

  if (isLoading) return <div className={styles.loading}><Spinner /></div>
  if (!data) return null

  if (data.descendant_count === 0) {
    return <p className={styles.empty}>{t('resources.overview.noDescendants')}</p>
  }

  const fmt = (n: number) => n.toLocaleString(i18n.language)
  const year = (d: string | null) => (d ? d.slice(0, 4) : '–')

  return (
    <div className={styles.overview}>
      <div className={styles.summary}>
        <SummaryTile label={t('resources.overview.descendants')} value={fmt(data.descendant_count)} />
        <SummaryTile label={t('resources.overview.directChildren')} value={fmt(data.child_count)} />
        <SummaryTile
          label={t('resources.overview.dateRange')}
          value={`${year(data.date_range.start)} – ${year(data.date_range.end)}`}
          icon={<CalendarRange size={13} />}
        />
      </div>

      <Card icon={<ListTree size={13} />} title={t('resources.overview.levels')}>
        <table className={styles.levelTable}>
          <thead>
            <tr>
              <th>{t('resources.overview.level')}</th>
              <th className={styles.num}>{t('resources.overview.direct')}</th>
              <th className={styles.num}>{t('resources.overview.total')}</th>
            </tr>
          </thead>
          <tbody>
            {data.levels.map(l => (
              <tr key={l.level}>
                <td>{l.level}</td>
                <td className={styles.num}>{fmt(l.direct)}</td>
                <td className={styles.num}>{fmt(l.total)}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </Card>

      <Card icon={<FileCheck size={13} />} title={t('resources.overview.statusAndAccess')}>
        <StatGroup
          title={t('resources.overview.descriptionStatus')}
          total={data.descendant_count}
          items={Object.entries(data.description_status).map(([key, n]) => ({
                        label: t(`resources.descriptionStatus.${key}`, { defaultValue: key }),
            value: n,
          }))}
          fmt={fmt}
        />
        <StatGroup
          title={t('resources.overview.accessStatus')}
          total={data.descendant_count}
          items={Object.entries(data.access_status).map(([key, n]) => ({
                        label: t(`resources.access.${key}`, { defaultValue: key }),
            value: n,
          }))}
          fmt={fmt}
        />
        <StatGroup
          title={t('resources.overview.portal')}
          total={data.descendant_count}
          items={[{ label: t('resources.overview.published'), value: data.portal_published }]}
          fmt={fmt}
        />
      </Card>

      <Card icon={<MapPin size={13} />} title={t('resources.overview.placement')}>
        {data.placement.placeable === 0 ? (
          <p className={styles.muted}>{t('resources.overview.nothingPlaceable')}</p>
        ) : (
          <StatGroup
            total={data.placement.placeable}
            totalLabel={t('resources.overview.placeableUnits', { count: data.placement.placeable })}
            items={[
              { label: t('resources.overview.inStorage'), value: data.placement.in_storage },
              { label: t('resources.overview.checkedOut'), value: data.placement.checked_out, tone: 'warning' },
              { label: t('resources.overview.unplaced'), value: data.placement.unplaced, tone: 'muted' },
            ]}
            fmt={fmt}
          />
        )}
      </Card>

      <Card icon={<Image size={13} />} title={t('resources.overview.digitization')}>
        {data.digitization.objects > 0 && (
          <StatGroup
            total={data.digitization.objects}
            totalLabel={t('resources.overview.objectUnits', { count: data.digitization.objects })}
            items={[{
              label: t('resources.overview.withRepresentations'),
              value: data.digitization.objects_with_representations,
            }]}
            fmt={fmt}
          />
        )}
        <div className={styles.factRow}>
          <span>{t('resources.overview.nodesWithRepresentations')}</span>
          <span className={styles.num}>{fmt(data.digitization.nodes_with_representations)}</span>
        </div>
        <div className={styles.factRow}>
          <span>{t('resources.overview.files')}</span>
          <span className={styles.num}>{fmt(data.digitization.files)}</span>
        </div>
      </Card>

      <TreeClassificationsCard nodeId={nodeId} />
    </div>
  )
}

// ─── Building blocks ──────────────────────────────────────────────────

function SummaryTile({ label, value, icon }: { label: string; value: string; icon?: ReactNode }) {
  return (
    <div className={styles.tile}>
      <span className={styles.tileValue}>{value}</span>
      <span className={styles.tileLabel}>{icon}{label}</span>
    </div>
  )
}

function Card({ icon, title, children }: { icon: ReactNode; title: string; children: ReactNode }) {
  return (
    <section className={styles.card}>
      <h3 className={styles.cardTitle}>{icon}{title}</h3>
      {children}
    </section>
  )
}

interface StatItem {
  label: string
  value: number
  tone?: 'default' | 'warning' | 'muted'
}

function StatGroup({ title, total, totalLabel, items, fmt }: {
  title?: string
  total: number
  totalLabel?: string
  items: StatItem[]
  fmt: (n: number) => string
}) {
  return (
    <div className={styles.statGroup}>
      {(title || totalLabel) && (
        <div className={styles.statGroupHeader}>
          {title && <span className={styles.statGroupTitle}>{title}</span>}
          {totalLabel && <span className={styles.muted}>{totalLabel}</span>}
        </div>
      )}
      {items.map(item => {
        const pct = total > 0 ? Math.round((item.value / total) * 100) : 0
        const toneClass = item.tone === 'warning' ? styles.barWarning : item.tone === 'muted' ? styles.barMuted : ''
        return (
          <div key={item.label} className={styles.statRow}>
            <span className={styles.statLabel}>{item.label}</span>
            <div className={styles.bar}>
              <div className={`${styles.barFill} ${toneClass}`} style={{ width: `${pct}%` }} />
            </div>
            <span className={styles.statValue}>{fmt(item.value)}</span>
            <span className={styles.statPct}>{pct}%</span>
          </div>
        )
      })}
    </div>
  )
}

// ─── Classifications used in the tree ─────────────────────────────────

function TreeClassificationsCard({ nodeId }: { nodeId: number }) {
  const { t } = useTranslation()

  const { data: schemes, isLoading } = useQuery({
    queryKey: ['tree-classification-schemes', nodeId],
    queryFn: () => nodeRelationsApi.getTreeClassificationSchemes(nodeId).then(r => r.data.data),
  })

  return (
    <Card icon={<Layers size={13} />} title={t('relations.treeClassifications.title')}>
      {isLoading && <div className={styles.loading}><Spinner size={14} /></div>}
      {!isLoading && !schemes?.length && (
        <p className={styles.muted}>{t('relations.treeClassifications.none')}</p>
      )}
      {!!schemes?.length && (
        <>
          <p className={styles.muted}>{t('relations.treeClassifications.hint')}</p>
          {schemes.map((scheme: any) => (
            <TreeSchemeRow key={scheme.root_id} nodeId={nodeId} scheme={scheme} />
          ))}
        </>
      )}
    </Card>
  )
}

function TreeSchemeRow({ nodeId, scheme }: { nodeId: number; scheme: any }) {
  const { t } = useTranslation()
  const [open, setOpen] = useState(false)

  const { data: items, isLoading } = useQuery({
    queryKey: ['tree-classifications', nodeId, scheme.root_id],
    queryFn: () => nodeRelationsApi.getTreeClassifications(nodeId, scheme.root_id).then(r => r.data.data),
    enabled: open,
  })

  return (
    <div>
      <button
        className={styles.treeRow}
        onClick={() => setOpen(v => !v)}
        title={scheme.hierarchy_type ?? undefined}
      >
        {open ? <ChevronDown size={12} /> : <ChevronRight size={12} />}
        <span className={styles.treeName}>{scheme.name}</span>
        {scheme.version_label && <span className={styles.versionBadge}>{scheme.version_label}</span>}
        <span className={styles.treeMeta}>
          {t('relations.treeClassifications.classificationsCount', { count: scheme.classification_count })}
          {' · '}
          {t('relations.treeClassifications.nodesCount', { count: scheme.node_count })}
        </span>
      </button>

      {open && (
        <div className={styles.treeChildren}>
          {isLoading && <div className={styles.loading}><Spinner size={14} /></div>}
          {items?.map((item: any) => (
            <TreeClassificationRow key={item.id} nodeId={nodeId} item={item} />
          ))}
        </div>
      )}
    </div>
  )
}

function TreeClassificationRow({ nodeId, item }: { nodeId: number; item: any }) {
  const { t } = useTranslation()
  const navigate = useNavigate()
  const [open, setOpen] = useState(false)

  return (
    <div>
      <div className={styles.treeRowWrap}>
        <button className={styles.treeRow} onClick={() => setOpen(v => !v)}>
          {open ? <ChevronDown size={12} /> : <ChevronRight size={12} />}
          <span className={styles.treeCode}>{item.full_code}</span>
          <span className={styles.treeName}>{item.name}</span>
          <span className={styles.treeMeta}>
            {t('relations.treeClassifications.nodesCount', { count: item.node_count })}
          </span>
        </button>
        <button
          className="btn btn-ghost btn-sm btn-icon"
          onClick={() => navigate('/app/classifications', { state: { selectClassificationId: item.id } })}
          title={t('relations.classifications.openInClassifications')}
        >
          <ExternalLink size={12} />
        </button>
      </div>

      {open && (
        <div className={styles.treeChildren}>
          <TreeClassificationNodes nodeId={nodeId} classificationId={item.id} />
        </div>
      )}
    </div>
  )
}

function TreeClassificationNodes({ nodeId, classificationId }: { nodeId: number; classificationId: number }) {
  const { t } = useTranslation()
  const navigate = useNavigate()

  const { data, isLoading, fetchNextPage, hasNextPage, isFetchingNextPage } = useInfiniteQuery({
    queryKey: ['tree-classification-nodes', nodeId, classificationId],
    queryFn: ({ pageParam }) =>
      nodeRelationsApi
        .getTreeClassificationNodes(nodeId, classificationId, pageParam, TREE_NODES_PER_PAGE)
        .then(r => r.data),
    initialPageParam: 1,
    getNextPageParam: (last) => (last.meta.page < last.meta.pages ? last.meta.page + 1 : undefined),
  })

  if (isLoading) return <div className={styles.loading}><Spinner size={14} /></div>

  const nodes = data?.pages.flatMap(p => p.data) ?? []
  const total = data?.pages[0]?.meta.total ?? 0

  return (
    <>
      {nodes.map((n: any) => (
        <button
          key={n.id}
          className={styles.treeRow}
          onClick={() => navigate('/app/resources', { state: { selectNodeId: n.id } })}
          title={t('relations.picker.openInResources')}
        >
          <span className={styles.treeCode}>{n.ref_code}</span>
          <span className={styles.treeName}>{n.title}</span>
        </button>
      ))}
      {hasNextPage && (
        <button
          className={`btn btn-ghost btn-sm ${styles.loadMore}`}
          onClick={() => fetchNextPage()}
          disabled={isFetchingNextPage}
        >
          {isFetchingNextPage && <Spinner size={12} />}
          {t('relations.treeClassifications.showMore', { shown: nodes.length, total })}
        </button>
      )}
    </>
  )
}