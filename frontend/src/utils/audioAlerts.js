/**
 * 🔔 AUDIO ALERTS SYSTEM
 * =======================
 * Play sound notifications for trading events
 * 
 * Events:
 * - Signal confirmed (BUY_CE / BUY_PE)
 * - Trade entry
 * - Trade exit (win/loss)
 * - Reversal flip
 * - Stop loss hit
 * - Target hit
 */

class AudioAlertManager {
  constructor() {
    this.enabled = true
    this.volume = 0.7
    this.audioContext = null
    
    // Load saved preferences
    this.loadPreferences()
  }

  loadPreferences() {
    try {
      const saved = localStorage.getItem('audioAlerts')
      if (saved) {
        const prefs = JSON.parse(saved)
        this.enabled = prefs.enabled ?? true
        this.volume = prefs.volume ?? 0.7
      }
    } catch (e) {
      console.warn('Failed to load audio preferences:', e)
    }
  }

  savePreferences() {
    try {
      localStorage.setItem('audioAlerts', JSON.stringify({
        enabled: this.enabled,
        volume: this.volume
      }))
    } catch (e) {
      console.warn('Failed to save audio preferences:', e)
    }
  }

  setEnabled(enabled) {
    this.enabled = enabled
    this.savePreferences()
  }

  setVolume(volume) {
    this.volume = Math.max(0, Math.min(1, volume))
    this.savePreferences()
  }

  // Initialize AudioContext (must be called after user interaction)
  initAudioContext() {
    if (!this.audioContext) {
      this.audioContext = new (window.AudioContext || window.webkitAudioContext)()
    }
    if (this.audioContext.state === 'suspended') {
      this.audioContext.resume()
    }
    return this.audioContext
  }

  /**
   * Generate a beep sound using Web Audio API
   * @param {number} frequency - Frequency in Hz
   * @param {number} duration - Duration in seconds
   * @param {string} type - Wave type: 'sine', 'square', 'triangle', 'sawtooth'
   * @param {number} attack - Attack time in seconds
   * @param {number} decay - Decay time in seconds
   */
  playBeep(frequency, duration = 0.2, type = 'sine', attack = 0.01, decay = 0.1) {
    if (!this.enabled) return

    try {
      const ctx = this.initAudioContext()
      const oscillator = ctx.createOscillator()
      const gainNode = ctx.createGain()

      oscillator.connect(gainNode)
      gainNode.connect(ctx.destination)

      oscillator.frequency.value = frequency
      oscillator.type = type

      // Envelope
      const now = ctx.currentTime
      gainNode.gain.setValueAtTime(0, now)
      gainNode.gain.linearRampToValueAtTime(this.volume, now + attack)
      gainNode.gain.linearRampToValueAtTime(this.volume * 0.7, now + attack + duration * 0.5)
      gainNode.gain.linearRampToValueAtTime(0, now + duration + decay)

      oscillator.start(now)
      oscillator.stop(now + duration + decay + 0.1)
    } catch (e) {
      console.warn('Audio playback failed:', e)
    }
  }

  /**
   * Play a melody (sequence of notes)
   * @param {Array} notes - Array of [frequency, duration] pairs
   * @param {string} type - Wave type
   */
  playMelody(notes, type = 'sine') {
    if (!this.enabled) return

    let delay = 0
    for (const [freq, dur] of notes) {
      setTimeout(() => this.playBeep(freq, dur, type), delay * 1000)
      delay += dur + 0.05
    }
  }

  // =====================================
  // 🔔 TRADING EVENT SOUNDS
  // =====================================

  /**
   * 🟢 Signal Confirmed - Pleasant ascending ding
   */
  signalConfirmed(optionType = 'CE') {
    if (!this.enabled) return
    
    if (optionType === 'CE') {
      // Ascending notes for bullish CE
      this.playMelody([
        [523.25, 0.1],  // C5
        [659.25, 0.1],  // E5
        [783.99, 0.15]  // G5
      ], 'sine')
    } else {
      // Descending notes for bearish PE
      this.playMelody([
        [783.99, 0.1],  // G5
        [659.25, 0.1],  // E5
        [523.25, 0.15]  // C5
      ], 'sine')
    }
  }

  /**
   * 🚀 Trade Entry - Confirmation chime
   */
  tradeEntry() {
    if (!this.enabled) return
    
    this.playMelody([
      [880, 0.1],    // A5
      [1174.66, 0.15] // D6
    ], 'sine')
  }

  /**
   * 💰 Target Hit - Victory fanfare
   */
  targetHit() {
    if (!this.enabled) return
    
    this.playMelody([
      [523.25, 0.1],  // C5
      [659.25, 0.1],  // E5
      [783.99, 0.1],  // G5
      [1046.50, 0.2]  // C6
    ], 'sine')
  }

  /**
   * 🛑 Stop Loss Hit - Warning sound
   */
  stopLossHit() {
    if (!this.enabled) return
    
    this.playMelody([
      [440, 0.15],   // A4
      [392, 0.15],   // G4
      [349.23, 0.2]  // F4
    ], 'triangle')
  }

  /**
   * 🔄 Reversal Flip - Dramatic transition
   */
  reversalFlip() {
    if (!this.enabled) return
    
    this.playMelody([
      [523.25, 0.1],  // C5
      [392, 0.1],     // G4 (down)
      [659.25, 0.1],  // E5 (up)
      [523.25, 0.15]  // C5 (resolve)
    ], 'sawtooth')
  }

  /**
   * ⚠️ Warning Alert - Attention sound
   */
  warning() {
    if (!this.enabled) return
    
    this.playBeep(880, 0.1, 'square')
    setTimeout(() => this.playBeep(880, 0.1, 'square'), 150)
  }

  /**
   * 📊 Persistence Building - Subtle tick
   */
  persistenceTick() {
    if (!this.enabled) return
    
    this.playBeep(1200, 0.03, 'sine', 0.005, 0.02)
  }

  /**
   * ✅ Success - Quick confirmation
   */
  success() {
    if (!this.enabled) return
    
    this.playMelody([
      [880, 0.08],
      [1100, 0.1]
    ], 'sine')
  }

  /**
   * 🔔 Test all sounds
   */
  testAllSounds() {
    const tests = [
      { name: 'Signal Confirmed (CE)', fn: () => this.signalConfirmed('CE') },
      { name: 'Signal Confirmed (PE)', fn: () => this.signalConfirmed('PE') },
      { name: 'Trade Entry', fn: () => this.tradeEntry() },
      { name: 'Target Hit', fn: () => this.targetHit() },
      { name: 'Stop Loss Hit', fn: () => this.stopLossHit() },
      { name: 'Reversal Flip', fn: () => this.reversalFlip() },
      { name: 'Warning', fn: () => this.warning() }
    ]

    let delay = 0
    for (const test of tests) {
      setTimeout(() => {
        console.log(`🔔 Playing: ${test.name}`)
        test.fn()
      }, delay)
      delay += 1500
    }
  }
}

// Singleton instance
const audioAlerts = new AudioAlertManager()

export default audioAlerts
export { AudioAlertManager }
