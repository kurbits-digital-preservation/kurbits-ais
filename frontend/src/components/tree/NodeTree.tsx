import { useState, useCallback, useEffect, useRef } from 'react'
import { ChevronRight, ChevronDown, Loader2, FilePlus } from 'lucide-react'
import { useQuery, useInfiniteQuery } from '@tanstack/react-query'
import { nodesApi } from '@/api'
import type { NodeStub } from '@/types'
import NodeStatusBadges from '@/components/node/NodeStatusBadges'
import NodeLocationBadge from '@/components/node/NodeLocationBadge'
import styles from './NodeTree.module.css'
import { useAuthStore } from '@/store/auth'

interface NodeTreeProps {
  selectedId: number | null
  onSelect: (node: NodeStub) => void
  onAddChild?: (parentId: number) => void
  searchQuery?: string
  hierarchyTypeId?: number
  // Multi-select for bulk actions
  selectedIds?: Set<number>
  onToggleSelect?: (node: NodeStub) => void
}

interface NodeRowProps {
  node: NodeStub
  depth: number
  selectedId: number | null
  focusPath: number[]
  expandedIds: Set<number>
  onToggle: (id: number) => void
  onSelect: (node: NodeStub) => void
  onAddChild?: (parentId: number) => void
  selectedIds?: Set<number>
  onToggleSelect?: (node: NodeStub) => void
}

// ─── Scrolling the selected row into view ─────────────────────────────

function scrollParent(el: HTMLElement): HTMLElement | null {
  let parent = el.parentElement
  while (parent) {
    const overflowY = getComputedStyle(parent).overflowY
    if ((overflowY === 'auto' || overflowY === 'scroll') && parent.scrollHeight > parent.clientHeight) {
      return parent
    }
    parent = parent.parentElement
  }
  return null
}

function revealRow(el: HTMLElement) {
  const container = scrollParent(el)
  const rect = el.getBoundingClientRect()
  const top = container ? container.getBoundingClientRect().top : 0
  const bottom = container ? container.getBoundingClientRect().bottom : window.innerHeight
  if (rect.top < top || rect.bottom > bottom) {
    el.scrollIntoView({ block: 'center' })
  }
}

// ─── Row ──────────────────────────────────────────────────────────────

function NodeRow({ node, depth, selectedId, focusPath, expandedIds, onToggle, onSelect, onAddChild, selectedIds, onToggleSelect }: NodeRowProps) {
  const expanded = expandedIds.has(node.id)
  const itemRef = useRef<HTMLDivElement>(null)

  const {
    data: childrenPages,
    isLoading,
    fetchNextPage,
    hasNextPage,
    isFetchingNextPage,
  } = useInfiniteQuery({
    queryKey: ['node-children', node.id],
    queryFn: ({ pageParam }) =>
      nodesApi.getChildren(node.id, pageParam).then(r => r.data),
    initialPageParam: 1,
    getNextPageParam: (lastPage) =>
      lastPage.meta && lastPage.meta.page < lastPage.meta.pages
        ? lastPage.meta.page + 1
        : undefined,
    enabled: expanded && node.has_children,
  })

  const childrenData = childrenPages?.pages.flatMap(page => page.data)

  // The child on the way to the selected node, if this row is on that path
  const pathIndex = focusPath.indexOf(node.id)
  const targetChildId = pathIndex >= 0 ? focusPath[pathIndex + 1] : undefined

  useEffect(() => {
    if (!targetChildId || !expanded || !childrenData) return
    if (childrenData.some(c => c.id === targetChildId)) return
    if (hasNextPage && !isFetchingNextPage) fetchNextPage()
  }, [targetChildId, expanded, childrenData, hasNextPage, isFetchingNextPage, fetchNextPage])

  const isSelected = selectedId === node.id

  useEffect(() => {
    if (!isSelected) return
    const frame = requestAnimationFrame(() => {
      if (itemRef.current) revealRow(itemRef.current)
    })
    return () => cancelAnimationFrame(frame)
  }, [isSelected])

  const toggle = useCallback((e: React.MouseEvent) => {
    e.stopPropagation()
    if (node.has_children) onToggle(node.id)
  }, [node.has_children, node.id, onToggle])

  const isChecked = selectedIds?.has(node.id) ?? false

  return (
    <div className={styles.nodeRow}>
      <div
        ref={itemRef}
        className={`${styles.nodeItem} ${isSelected ? styles.selected : ''} ${isChecked ? styles.checked : ''}`}
        style={{ paddingLeft: `${onToggleSelect ? 6 + depth * 18 : 12 + depth * 18}px` }}
        onClick={() => onToggleSelect ? onToggleSelect(node) : onSelect(node)}
      >
        {onToggleSelect && (
          <input
            type="checkbox"
            checked={isChecked}
            onChange={e => { e.stopPropagation(); onToggleSelect(node) }}
            onClick={e => e.stopPropagation()}
            style={{ marginRight: 6, flexShrink: 0, cursor: 'pointer', accentColor: 'var(--color-accent)' }}
          />
        )}
        <button
          className={styles.expandBtn}
          onClick={toggle}
          disabled={!node.has_children}
          aria-label={expanded ? 'Collapse' : 'Expand'}
        >
          {node.has_children ? (
            isLoading ? (
              <Loader2 size={12} className={styles.spinner} />
            ) : expanded ? (
              <ChevronDown size={12} />
            ) : (
              <ChevronRight size={12} />
            )
          ) : (
            <span className={styles.leaf} />
          )}
        </button>

        <div className={styles.nodeInfo}>
          <span className={styles.nodeTitle}>{node.title || node.ref_code}</span>
          <div className={styles.nodeMeta}>
            <span className={`ref-code ${styles.refCode}`}>{node.ref_code}</span>
            <span className={styles.level}>{node.level_of_description}</span>
            <NodeStatusBadges node={node} size="xs" />
            <NodeLocationBadge location={node.location} />
          </div>
        </div>

        {onAddChild && isSelected && (
          <button
            className={styles.addChildBtn}
            onClick={(e) => { e.stopPropagation(); onAddChild(node.id) }}
            title="Add child node"
          >
            <FilePlus size={13} />
          </button>
        )}
      </div>

      {expanded && childrenData && (
        <div className={styles.children}>
          {childrenData.map(child => (
            <NodeRow
              key={child.id}
              node={child}
              depth={depth + 1}
              selectedId={selectedId}
              focusPath={focusPath}
              expandedIds={expandedIds}
              onToggle={onToggle}
              onSelect={onSelect}
              onAddChild={onAddChild}
              selectedIds={selectedIds}
              onToggleSelect={onToggleSelect}
            />
          ))}

          {hasNextPage && (
            <button
              className={styles.loadMore}
              onClick={() => fetchNextPage()}
              disabled={isFetchingNextPage}
              style={{ paddingLeft: `${12 + (depth + 1) * 18}px` }}
            >
              {isFetchingNextPage ? (
                <Loader2 size={12} className={styles.spinner} />
              ) : (
                'Show more…'
              )}
            </button>
          )}
        </div>
      )}
    </div>
  )
}

// ─── Tree ─────────────────────────────────────────────────────────────

export default function NodeTree({ selectedId, onSelect, onAddChild, searchQuery, hierarchyTypeId, selectedIds, onToggleSelect }: NodeTreeProps) {
  const [expandedIds, setExpandedIds] = useState<Set<number>>(new Set())
  const { user } = useAuthStore()
  const institutionId = user?.active_institution?.id

  const { data, isLoading, error } = useQuery({
    queryKey: ['node-tree', institutionId],
    queryFn: () => nodesApi.getTree().then(r => r.data.data),
  })

  // Search results — flat list when query is active
  const { data: searchResults, isLoading: searchLoading } = useQuery({
    queryKey: ['node-tree-search', searchQuery, hierarchyTypeId],
    queryFn: () => nodesApi.list({
      q: searchQuery,
      per_page: 50,
      hierarchy_type_id: hierarchyTypeId,
      include_location: true,
    }).then(r => r.data.data),
    enabled: (searchQuery?.length ?? 0) >= 2,
  })

  // Expand all ancestors of the selected node (e.g. when selected from search)
  const { data: selectedNode } = useQuery({
    queryKey: ['node', selectedId],
    queryFn: () => nodesApi.get(selectedId!).then(r => r.data.data),
    enabled: !!selectedId,
  })

  const focusPath: number[] = selectedNode?.id === selectedId
    ? (selectedNode?.breadcrumb ?? []).map((b: any) => b.id)
    : []

  useEffect(() => {
    if (!selectedNode?.breadcrumb) return
    const ancestorIds = selectedNode.breadcrumb
      .slice(0, -1)
      .map((b: any) => b.id)
    if (ancestorIds.length === 0) return
    setExpandedIds(prev => {
      const next = new Set(prev)
      ancestorIds.forEach((id: number) => next.add(id))
      return next
    })
  }, [selectedNode])

  const onToggle = useCallback((id: number) => {
    setExpandedIds(prev => {
      const next = new Set(prev)
      if (next.has(id)) next.delete(id)
      else next.add(id)
      return next
    })
  }, [])

  if (isLoading) {
    return (
      <div className={styles.state}>
        <Loader2 size={18} className={styles.spinner} />
        <span>Loading…</span>
      </div>
    )
  }

  if (error) {
    return <div className={styles.state}><span className="text-muted">Failed to load tree</span></div>
  }

  if (!data?.length) {
    return (
      <div className={styles.empty}>
        <p>No resources yet.</p>
        <p className="text-faint">Create your first resource to get started.</p>
      </div>
    )
  }

  // Search mode — flat results list
  if (searchQuery && searchQuery.length >= 2) {
    if (searchLoading) return (
      <div className={styles.state}><Loader2 size={18} className={styles.spinner} /><span>Searching…</span></div>
    )
    if (!searchResults?.length) return (
      <div className={styles.empty}><p>No results for "{searchQuery}"</p></div>
    )
    return (
      <div className={styles.tree}>
        {(searchResults as NodeStub[]).map(node => (
          <div
            key={node.id}
            className={`${styles.nodeItem} ${node.id === selectedId ? styles.selected : ''} ${selectedIds?.has(node.id) ? styles.checked : ''}`}
            style={{ paddingLeft: 'var(--space-3)', cursor: 'pointer' }}
            onClick={() => onToggleSelect ? onToggleSelect(node) : onSelect(node)}
          >
            {onToggleSelect && (
              <input
                type="checkbox"
                checked={selectedIds?.has(node.id) ?? false}
                onChange={() => onToggleSelect(node)}
                onClick={e => e.stopPropagation()}
                style={{ marginRight: 6, flexShrink: 0, cursor: 'pointer', accentColor: 'var(--color-accent)' }}
              />
            )}
            <div className={styles.nodeInfo}>
              <span className={styles.nodeTitle}>{node.title}</span>
              <div className={styles.nodeMeta}>
                <span className={`ref-code ${styles.refCode}`}>{node.ref_code}</span>
                {node.level_of_description && (
                  <span style={{ fontSize: 'var(--text-xs)', color: 'var(--color-ink-faint)' }}>
                    {node.level_of_description}
                  </span>
                )}
                <NodeStatusBadges node={node} size="xs" />
                <NodeLocationBadge location={node.location} />
              </div>
            </div>
          </div>
        ))}
      </div>
    )
  }

  return (
    <div className={styles.tree}>
      {data.map(node => (
        <NodeRow
          key={node.id}
          node={node}
          depth={0}
          selectedId={selectedId}
          focusPath={focusPath}
          expandedIds={expandedIds}
          onToggle={onToggle}
          onSelect={onSelect}
          onAddChild={onAddChild}
          selectedIds={selectedIds}
          onToggleSelect={onToggleSelect}
        />
      ))}
    </div>
  )
}