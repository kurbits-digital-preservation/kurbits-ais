import type { ReactNode } from 'react'
import styles from './SearchSnippet.module.css'

// Must match SNIPPET_START / SNIPPET_STOP in app/search.py
const START = '\u27e6'
const STOP = '\u27e7'

export default function SearchSnippet({ text }: { text?: string | null }) {
  if (!text) return null

  const parts: ReactNode[] = []
  let rest = text
  let key = 0
  while (rest) {
    const start = rest.indexOf(START)
    if (start < 0) {
      parts.push(<span key={key++}>{rest}</span>)
      break
    }
    if (start > 0) parts.push(<span key={key++}>{rest.slice(0, start)}</span>)
    const stop = rest.indexOf(STOP, start + 1)
    if (stop < 0) {
      parts.push(<span key={key++}>{rest.slice(start + 1)}</span>)
      break
    }
    parts.push(<mark key={key++} className={styles.hit}>{rest.slice(start + 1, stop)}</mark>)
    rest = rest.slice(stop + 1)
  }

  return <div className={styles.snippet}>{parts}</div>
}