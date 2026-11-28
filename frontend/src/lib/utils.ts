import { clsx, type ClassValue } from "clsx"
import { twMerge } from "tailwind-merge"

export function cn(...inputs: ClassValue[]) {
  return twMerge(clsx(inputs))
}

export function percent(value: number, digits = 1) {
  return new Intl.NumberFormat("es-PE", {
    style: "percent",
    maximumFractionDigits: digits,
  }).format(value)
}

export function shortDate(value: string) {
  return new Intl.DateTimeFormat("es-PE", {
    day: "numeric",
    month: "short",
    timeZone: "UTC",
  }).format(new Date(value))
}
