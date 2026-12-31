import { useEffect, useState } from 'react'

async function copy(text: string): Promise<boolean> {
  try { await navigator.clipboard.writeText(text); return true } catch { /* blocked or plain http: older way */ }
  const t = document.createElement('textarea')
  t.value = text; t.style.position = 'fixed'; t.style.opacity = '0'
  document.body.append(t); t.select()
  try { return document.execCommand('copy') } catch { return false } finally { t.remove() }
}

/** Copies a phrase and says so for a moment. */
export function CopyButton({ text }: { text: string }) {
  const [state, setState] = useState<'' | 'Copied' | 'Copy failed'>('')
  useEffect(() => { setState('') }, [text])
  useEffect(() => { if (!state) return; const t = setTimeout(() => setState(''), 1800); return () => clearTimeout(t) }, [state])
  // Focus is given back so that the space bar still works as push to talk.
  return <button aria-live="polite" onClick={async (e) => { const b = e.currentTarget; setState((await copy(text)) ? 'Copied' : 'Copy failed'); b.blur() }}>{state || 'Copy'}</button>
}
