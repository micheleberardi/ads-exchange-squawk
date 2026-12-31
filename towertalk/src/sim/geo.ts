const R = 3440.065
const rad = (d: number) => (d * Math.PI) / 180
export const norm360 = (d: number) => ((d % 360) + 360) % 360
/** Shortest signed turn from a to b. */
export const angleDiff = (a: number, b: number) => ((b - a + 540) % 360 + 360) % 360 - 180

type P = { lat: number; lon: number }
export function distanceNm(a: P, b: P) {
  const dLat = rad(b.lat - a.lat), dLon = rad(b.lon - a.lon)
  const h = Math.sin(dLat / 2) ** 2 + Math.cos(rad(a.lat)) * Math.cos(rad(b.lat)) * Math.sin(dLon / 2) ** 2
  return 2 * R * Math.asin(Math.sqrt(h))
}
export function bearing(a: P, b: P) {
  const dLon = rad(b.lon - a.lon)
  const y = Math.sin(dLon) * Math.cos(rad(b.lat))
  const x = Math.cos(rad(a.lat)) * Math.sin(rad(b.lat)) - Math.sin(rad(a.lat)) * Math.cos(rad(b.lat)) * Math.cos(dLon)
  return norm360((Math.atan2(y, x) * 180) / Math.PI)
}
const DIRS = ['north', 'northeast', 'east', 'southeast', 'south', 'southwest', 'west', 'northwest']
export const compass = (deg: number) => DIRS[Math.round(norm360(deg) / 45) % 8]
export const DIR_IT: Record<string, string> = { north: 'nord', northeast: 'nord-est', east: 'est', southeast: 'sud-est', south: 'sud', southwest: 'sud-ovest', west: 'ovest', northwest: 'nord-ovest' }

/** Sun height in degrees (accurate to about a degree, enough for lighting). */
export function sunElevation(p: P, date: Date) {
  const day = (Date.UTC(date.getUTCFullYear(), date.getUTCMonth(), date.getUTCDate()) - Date.UTC(date.getUTCFullYear(), 0, 0)) / 864e5
  const decl = -23.44 * Math.cos(rad((360 / 365) * (day + 10)))
  const hours = date.getUTCHours() + date.getUTCMinutes() / 60 + p.lon / 15
  const ha = 15 * (hours - 12)
  return (Math.asin(Math.sin(rad(p.lat)) * Math.sin(rad(decl)) + Math.cos(rad(p.lat)) * Math.cos(rad(decl)) * Math.cos(rad(ha))) * 180) / Math.PI
}
