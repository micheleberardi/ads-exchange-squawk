export type Category = 'VFR' | 'MVFR' | 'IFR' | 'LIFR'
export interface Cloud { cover: 'FEW' | 'SCT' | 'BKN' | 'OVC' | 'OVX'; base: number }
export interface Weather {
  source: 'real' | 'custom' | 'simulated'
  station: string
  /** Degrees true; null = variable. */
  windDir: number | null
  windKt: number
  gustKt?: number
  visSm: number
  clouds: Cloud[]
  tempC: number
  dewC: number
  altimInHg: number
  wx: string
  category: Category
  /** ISO time of the observation. */
  observed: string
  rawMetar?: string
  rawTaf?: string
  taf?: TafPeriod[]
}
export interface TafPeriod { from: number; to: number; change?: string; windDir: number | null; windKt: number; gustKt?: number; visSm: number; clouds: Cloud[]; wx: string; category: Category }

export const ceilingOf = (clouds: Cloud[]): number | null => {
  const c = clouds.filter((x) => x.cover === 'BKN' || x.cover === 'OVC' || x.cover === 'OVX').map((x) => x.base)
  return c.length ? Math.min(...c) : null
}

/** FAA/NWS flight categories. */
export const categoryOf = (visSm: number, clouds: Cloud[]): Category => {
  const c = ceilingOf(clouds) ?? Infinity
  if (c < 500 || visSm < 1) return 'LIFR'
  if (c < 1000 || visSm < 3) return 'IFR'
  if (c <= 3000 || visSm <= 5) return 'MVFR'
  return 'VFR'
}
