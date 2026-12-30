import { useEffect, useState } from 'react'
import { PreparationError, preparationRequest, type GenerationJob } from './interviewPreparationApi'

const POLL_INTERVAL_MS = 2_000

function rememberJob(key: string, jobId: string | null) {
  try {
    if (jobId) window.sessionStorage.setItem(key, jobId)
    else window.sessionStorage.removeItem(key)
  } catch {
    // The current tab can still poll when browser storage is unavailable.
  }
}

export function useSharedDraftGeneration(path: string, token: string) {
  const generationPath = path + '/generate'
  const storageKey = 'hirewise:shared-draft-job:' + path
  const [jobId, setJobId] = useState<string | null>(() => {
    try {
      return window.sessionStorage.getItem(storageKey)
    } catch {
      return null
    }
  })
  const [success, setSuccess] = useState(false)
  const [error, setError] = useState('')
  const [paused, setPaused] = useState(false)
  const [pollAttempt, setPollAttempt] = useState(0)

  useEffect(() => {
    if (!jobId) return
    const jobPath = generationPath + '/' + encodeURIComponent(jobId)
    const controller = new AbortController()
    let timer: number | undefined
    let failures = 0

    function finish(message = '') {
      rememberJob(storageKey, null)
      setJobId(null)
      setError(message)
    }

    async function poll() {
      try {
        const signal = AbortSignal.any([controller.signal, AbortSignal.timeout(15_000)])
        const job = await preparationRequest<GenerationJob>(jobPath, token, 'GET', undefined, signal)
        if (controller.signal.aborted) return
        failures = 0
        if (job.status === 'succeeded') {
          finish()
          setSuccess(true)
          return
        }
        if (job.status === 'failed') {
          finish(job.error?.message ?? 'Could not generate a draft. Try again or prepare it manually.')
          return
        }
      } catch (failure) {
        if (controller.signal.aborted) return
        if (failure instanceof PreparationError && failure.status === 404) {
          finish('Generation status is unavailable. Reload materials to check for a saved draft before retrying.')
          return
        }
        if (failure instanceof PreparationError && (failure.status === 401 || failure.status === 403)) {
          finish(failure.message)
          return
        }
        failures += 1
        if (failures >= 3) {
          setPaused(true)
          return
        }
      }
      timer = window.setTimeout(poll, POLL_INTERVAL_MS)
    }

    void poll()
    return () => {
      controller.abort()
      window.clearTimeout(timer)
    }
  }, [generationPath, jobId, pollAttempt, storageKey, token])

  async function start(expectedRevision: number) {
    const id = crypto.randomUUID()
    setError('')
    setSuccess(false)
    rememberJob(storageKey, id)
    try {
      const job = await preparationRequest<GenerationJob>(generationPath, token, 'POST', {
        job_id: id, expected_revision: expectedRevision,
      }, AbortSignal.timeout(30_000))
      rememberJob(storageKey, job.id)
      setJobId(job.id)
    } catch (failure) {
      if (failure instanceof PreparationError) {
        rememberJob(storageKey, null)
        setError(failure.message)
      } else {
        // The server may have accepted the job before the connection dropped.
        setJobId(id)
      }
    }
  }

  function resume() {
    setPaused(false)
    setPollAttempt(value => value + 1)
  }

  return { start, resume, running: jobId !== null, success, error, paused }
}
