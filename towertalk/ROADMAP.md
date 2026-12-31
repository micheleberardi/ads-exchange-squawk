# After the MVP

## iOS and Android

1. **Wrap the web app with Capacitor.** The engine, scenarios and screens stay as they are. Only the voice
   adapters change: they already sit behind the interfaces in `src/speech/types.ts`.
2. **Native speech.** Apple Speech and Android SpeechRecognizer, on the device where available. Give the
   recognizer the expected call signs, runways and station names as hints: this should help accuracy most.
3. **Real radio sound.** Native voices can return audio, so the 300-3000 Hz filter in `radioFx.ts` can apply to it.
4. **Phone use.** Volume button or headset button as push-to-talk, haptic click, offline lessons, lower 3D detail.
5. **Stores.** Microphone and speech permission texts, privacy labels, and the educational disclaimer in the listing.

Move to a fully native interface only if tests on real phones show that the 3D view is too slow.

## Content

- FAA NASR data for real Ground, Approach and Departure frequencies (free, updated every 28 days).
- IFR: clearance (CRAFT), departure, approach. The draft scenario already passes the validator.
- Non-towered airports (CTAF calls), go-around, emergencies, lost communications.
- ICAO/EASA phraseology as a separate rule set, for flights outside the United States.
- Review of all scenarios by a flight instructor or controller.

## Voice and AI (needs a small backend)

- Cloud voices and recognition, with keys on the server and a spending limit.
- AI explanations and phrase variants, filtered by `safeVariants()` so that only valid phraseology is shown.
