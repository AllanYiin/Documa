import { formatMeasurement } from "./public"

function describe(value: string): string {
    return value.toUpperCase()
}

const marker = "🧪"; export const reading = marker + describe(formatMeasurement(3.5))
