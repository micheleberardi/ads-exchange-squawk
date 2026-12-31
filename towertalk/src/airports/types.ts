/** Where a value comes from. The UI always shows it next to the value. */
export type Origin = 'official' | 'simulated'
export interface RunwayEnd { id: string; headingTrue: number; lengthFt: number }
export interface Freq { mhz: string; origin: Origin }
export interface Airport {
  icao: string
  iata: string
  name: string
  /** Name used on the radio ("Teterboro"). */
  radioName: string
  place: string
  lat: number
  lon: number
  elevFt: number
  /** Magnetic variation, east positive. */
  magVar: number
  fictional: boolean
  towered: boolean
  runways: RunwayEnd[]
  runwayOrigin: Origin
  /** Runway crossed between the ramp and the departure runway (fictional airports only). */
  crossing?: string
  freqs: { atis: Freq; ground: Freq; tower: Freq; departure: Freq; approach: Freq }
  notes: string[]
}
