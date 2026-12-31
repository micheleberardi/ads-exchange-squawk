/**
 * Voice providers. The MVP uses the browser (Web Speech API). A cloud provider implements the same
 * interface and talks to YOUR backend, which holds the key: never put a key in this client.
 */
export type SttError = 'denied' | 'no-mic' | 'network' | 'no-speech' | 'unavailable'
export interface SpeechRecognizer {
  readonly name: string
  readonly supported: boolean
  /** Asks for the microphone the first time it is called, never earlier. */
  start(cb: { onInterim(text: string): void; /** The microphone is open, then a voice is heard. */ onHearing?(s: 'open' | 'voice'): void; onError(e: SttError): void }): void
  /** Resolves with the possible transcripts, best first. */
  stop(): Promise<string[]>
  abort(): void
}
export interface SpeakOptions { voiceSeed: string; volume: number; rate: number }
export interface SpeechSynthesizer {
  readonly name: string
  readonly supported: boolean
  /** Resolves when the speech ends, also if it is cancelled or fails. */
  speak(text: string, o: SpeakOptions): Promise<void>
  cancel(): void
}
