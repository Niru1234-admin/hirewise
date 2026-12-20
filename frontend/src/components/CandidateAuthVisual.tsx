import { useEffect, useRef, useState } from 'react'

const careersUrl = 'https://surge.global/'
const signInPoster = '/media/hirewise-login-poster.webp'
const reducedMotionQuery = '(prefers-reduced-motion: reduce)'

export function CandidateAuthVisual() {
  const [reducedMotion, setReducedMotion] = useState(
    () => window.matchMedia(reducedMotionQuery).matches,
  )
  const [playbackFailed, setPlaybackFailed] = useState(false)
  const videoRef = useRef<HTMLVideoElement>(null)
  const showVideo = !reducedMotion && !playbackFailed

  useEffect(() => {
    const preference = window.matchMedia(reducedMotionQuery)
    const update = () => setReducedMotion(preference.matches)

    update()
    preference.addEventListener('change', update)
    return () => preference.removeEventListener('change', update)
  }, [])

  useEffect(() => {
    const video = videoRef.current
    if (!showVideo || !video) return

    // Reflect the default mute state before requesting playback.
    video.defaultMuted = true
    let active = true
    void video.play().catch(() => {
      if (active) setPlaybackFailed(true)
    })
    return () => { active = false }
  }, [showVideo])

  return (
    <div className="candidate-sign-in__visual">
      <div className="candidate-sign-in__glass" aria-hidden="true">
        {showVideo ? (
          <video
            ref={videoRef}
            src="/media/hirewise-login.mp4"
            poster={signInPoster}
            preload="auto"
            autoPlay
            loop
            muted
            playsInline
            onError={() => setPlaybackFailed(true)}
          />
        ) : (
          <img src={signInPoster} alt="" />
        )}
      </div>
      <a className="candidate-sign-in__desktop-careers" href={careersUrl}>
        Back to Surge Global ↗
      </a>
    </div>
  )
}

export function CandidateAuthBrand() {
  return (
    <div className="candidate-sign-in__header">
      <span className="candidate-sign-in__logo" role="img" aria-label="HireWise" />
      <a className="candidate-sign-in__mobile-careers" href={careersUrl} aria-label="Back to Surge Global careers">
        ←&nbsp; Careers
      </a>
    </div>
  )
}
