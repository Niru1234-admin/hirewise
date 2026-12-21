import { useEffect, useState } from 'react'

type Resource<T> =
  | { kind: 'loading' }
  | { kind: 'ready'; data: T }
  | { kind: 'error'; status?: number }

export function useCandidateResource<T>(path: string, accessToken: string) {
  const [state, setState] = useState<Resource<T>>({ kind: 'loading' })
  const [attempt, setAttempt] = useState(0)

  useEffect(() => {
    const controller = new AbortController()

    async function load() {
      try {
        const response = await fetch(path, {
          headers: { Authorization: `Bearer ${accessToken}` },
          cache: 'no-store',
          signal: controller.signal,
        })
        if (!response.ok) {
          if (!controller.signal.aborted) setState({ kind: 'error', status: response.status })
          return
        }
        const data: T = await response.json()
        if (!controller.signal.aborted) setState({ kind: 'ready', data })
      } catch {
        if (!controller.signal.aborted) setState({ kind: 'error' })
      }
    }

    void load()
    return () => controller.abort()
  }, [path, accessToken, attempt])

  function retry() {
    setState({ kind: 'loading' })
    setAttempt(value => value + 1)
  }

  function update(change: (data: T) => T) {
    setState(current => current.kind === 'ready' ? { kind: 'ready', data: change(current.data) } : current)
  }

  return { state, retry, update }
}
