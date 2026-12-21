import { MapPin, LogOut } from 'lucide-react'
import { useTranslation } from 'react-i18next'
import type { NodeLocationSummary } from '@/types'
import styles from './NodeLocationBadge.module.css'

export default function NodeLocationBadge({ location }: { location: NodeLocationSummary | null | undefined }) {
  const { t } = useTranslation()
  if (!location) return null

  if (location.checked_out) {
    return (
      <span
        className={`${styles.badge} ${styles.out}`}
        title={t('resources.children.checkedOutTo', { place: location.path })}
      >
        <LogOut size={10} /> {location.name}
      </span>
    )
  }

  return (
    <span className={styles.badge} title={location.path}>
      <MapPin size={10} /> {location.code || location.name}
    </span>
  )
}