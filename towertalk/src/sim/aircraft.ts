export interface Aircraft { id: string; name: string; telephony: string; rotateKt: number; climbKt: number; cruiseKt: number; approachKt: number; rangeNm: number; maxCrosswindKt: number; accent: string }
/** Rounded, typical figures for the simulation only: never use them for a real flight. */
export const AIRCRAFT: Aircraft[] = [
  { id: 'C172', name: 'Cessna 172 Skyhawk', telephony: 'Cessna', rotateKt: 55, climbKt: 78, cruiseKt: 115, approachKt: 65, rangeNm: 520, maxCrosswindKt: 15, accent: '#b8462f' },
  { id: 'P28A', name: 'Piper PA-28 Cherokee', telephony: 'Cherokee', rotateKt: 60, climbKt: 80, cruiseKt: 118, approachKt: 68, rangeNm: 480, maxCrosswindKt: 17, accent: '#2f5fb8' },
  { id: 'SR22', name: 'Cirrus SR22', telephony: 'Cirrus', rotateKt: 73, climbKt: 105, cruiseKt: 175, approachKt: 80, rangeNm: 800, maxCrosswindKt: 20, accent: '#8f959c' },
]
