import { clsx, type ClassValue } from "clsx"
import { twMerge } from "tailwind-merge"

export function cn(...inputs: ClassValue[]) {
  return twMerge(clsx(inputs))
}

export function percent(value: number | null | undefined, digits = 1) {
  if (value === null || value === undefined) return "n/d"
  return new Intl.NumberFormat("es-PE", { style: "percent", maximumFractionDigits: digits }).format(value)
}

export function number(value: number, digits = 0) {
  return new Intl.NumberFormat("es-PE", { maximumFractionDigits: digits }).format(value)
}

export function soles(value: number) {
  return `S/ ${number(value)}`
}

export function shortDate(value: string) {
  return new Intl.DateTimeFormat("es-PE", { day: "numeric", month: "short", timeZone: "UTC" })
    .format(new Date(value))
}

// Paleta de gráficos validada para daltonismo (azul/naranja) y estados reservados.
export const chart = {
  primary: "#2a78d6",
  secondary: "#eb6834",
  muted: "#c4cdda",
  grid: "#e6ebf2",
  critical: "#d03b3b",
  text: "#54647d",
}
