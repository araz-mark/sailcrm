/**
 * The "ding" that plays when a lead arrives.
 *
 * Synthesised with the Web Audio API rather than an mp3: no asset to ship, no
 * request to make, and the two frequencies below are a pleasant major third
 * that reads as a doorbell instead of an alarm.
 *
 * Browsers refuse to start audio without a user gesture, so the context is
 * created lazily and `unlockNotificationSound()` is wired to the first click
 * or keypress after sign-in (see `useRealtimeBridge`).
 */

type AudioContextCtor = typeof AudioContext

const TONES = [
  { frequency: 880, delay: 0, duration: 0.16, peak: 0.12 },
  { frequency: 1174.66, delay: 0.15, duration: 0.28, peak: 0.1 },
] as const

let context: AudioContext | null = null

function getContext(): AudioContext | null {
  if (typeof window === 'undefined') {
    return null
  }

  // Safari (and old Chrome) only expose the prefixed constructor.
  const Ctor =
    window.AudioContext ??
    (window as Window & { webkitAudioContext?: AudioContextCtor }).webkitAudioContext
  if (!Ctor) {
    return null
  }

  context ??= new Ctor()
  return context
}

/** Resume the audio clock during a gesture, so a later push can actually play. */
export function unlockNotificationSound(): void {
  const audio = getContext()
  if (audio && audio.state === 'suspended') {
    void audio.resume().catch(() => undefined)
  }
}

export function playNotificationSound(): void {
  const audio = getContext()
  if (!audio) {
    return
  }

  // Still suspended means the unlock never happened: resuming here is allowed
  // to fail silently rather than throw inside an event handler.
  if (audio.state === 'suspended') {
    void audio.resume().catch(() => undefined)
  }

  const start = audio.currentTime + 0.02
  for (const tone of TONES) {
    const oscillator = audio.createOscillator()
    const gain = audio.createGain()
    const from = start + tone.delay

    oscillator.type = 'sine'
    oscillator.frequency.value = tone.frequency
    // A short attack and an exponential tail: a bell, not a click.
    gain.gain.setValueAtTime(0.0001, from)
    gain.gain.exponentialRampToValueAtTime(tone.peak, from + 0.02)
    gain.gain.exponentialRampToValueAtTime(0.0001, from + tone.duration)

    oscillator.connect(gain)
    gain.connect(audio.destination)
    oscillator.start(from)
    oscillator.stop(from + tone.duration + 0.02)
  }
}
