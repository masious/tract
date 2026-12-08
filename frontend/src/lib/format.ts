// How numbers, money and dates are written on every screen.

const numbers = new Intl.NumberFormat('en-US')
const money = new Intl.NumberFormat('en-US', { style: 'currency', currency: 'USD' })
const dates = new Intl.DateTimeFormat('en-US', { dateStyle: 'medium', timeZone: 'UTC' })

/** 860078 → "860,078" */
export function formatNumber(value: number): string {
  return numbers.format(value)
}

/** The API's decimal string "10553157.06" → "$10,553,157.06" */
export function formatMoney(value: string): string {
  return money.format(Number(value))
}

/** An ISO timestamp → "Dec 8, 2026", the UTC day. */
export function formatDate(value: string): string {
  return dates.format(new Date(value))
}
