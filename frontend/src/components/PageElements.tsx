import { useQuery } from "@tanstack/react-query"
import { AlertCircle, AlertTriangle, ArrowDownRight, CheckCircle2, FlaskConical, Gauge, LoaderCircle, ShieldAlert } from "lucide-react"
import type { ReactNode } from "react"
import { Button } from "@/components/ui/button"
import { Card } from "@/components/ui/card"
import { cn, percent } from "@/lib/utils"
import { api } from "@/services/api"
import type { RiskLevel } from "@/types/api"

export function PageHeading({ title, description, action, eyebrow = "Cobranza preventiva" }: {
  title: string
  description: ReactNode
  action?: ReactNode
  eyebrow?: string
}) {
  return (
    <div className="flex flex-wrap items-end justify-between gap-4">
      <div>
        <p className="section-label mb-1.5 text-primary">{eyebrow}</p>
        <h1 className="text-2xl font-bold tracking-tight sm:text-3xl">{title}</h1>
        <p className="mt-1.5 max-w-3xl text-sm leading-relaxed text-muted-foreground">{description}</p>
      </div>
      {action}
    </div>
  )
}

export function ProvenanceNotice() {
  const { data } = useQuery({ queryKey: ["contracts"], queryFn: ({ signal }) => api.contracts(signal) })
  if (!data) return null
  const { source, has_model, label_source, evaluation_source } = data
  const confirmed = evaluation_source === "oficial" || evaluation_source === "plantilla"
  if (source === "real" && label_source === "oficial" && confirmed) return null
  const demo = source === "simulado"
  const pending = !has_model
    ? "Aún no hay un modelo validado; la prioridad usa solo cuotas vencidas."
    : label_source !== "oficial"
      ? `Las etiquetas se reconstruyeron desde la planilla; faltan los estados semanales oficiales.${evaluation_source === "plantilla" ? " Se puntúan las filas de la plantilla de Millennium." : ""}`
      : "Falta la tabla de evaluación oficial; las filas puntuadas son provisionales."
  return (
    <div className={cn("flex items-start gap-3 rounded-xl border px-4 py-3 text-sm",
      demo ? "border-blue-200 bg-blue-50 text-blue-950" : "border-amber-300 bg-amber-50 text-amber-950")}>
      <FlaskConical className="mt-0.5 size-4 shrink-0" aria-hidden />
      <p>
        {demo ? (
          <><strong>Demostración con datos 100% sintéticos.</strong> El modelo se entrena de verdad sobre ellos, pero sus métricas no describen la cartera real.</>
        ) : (
          <><strong>Resultados provisionales.</strong> {pending}</>
        )}
      </p>
    </div>
  )
}

const LEVELS: Record<RiskLevel, { label: string; style: string; icon: typeof Gauge }> = {
  "en mora": { label: "En mora", style: "border-red-300 bg-red-50 text-red-900", icon: ShieldAlert },
  alto: { label: "Alto", style: "border-orange-300 bg-orange-50 text-orange-900", icon: AlertTriangle },
  medio: { label: "Medio", style: "border-amber-300 bg-amber-50 text-amber-900", icon: Gauge },
  bajo: { label: "Bajo", style: "border-emerald-300 bg-emerald-50 text-emerald-900", icon: ArrowDownRight },
}

export function RiskBadge({ level }: { level: RiskLevel }) {
  const { label, style, icon: Icon } = LEVELS[level]
  return (
    <span className={cn("inline-flex items-center gap-1 rounded-full border px-2 py-0.5 text-xs font-semibold whitespace-nowrap", style)}>
      <Icon className="size-3" aria-hidden /> {label}
    </span>
  )
}

export function ReviewBadge({ decision }: { decision?: string }) {
  if (!decision) return <span className="text-xs text-muted-foreground">Pendiente</span>
  return (
    <span className="inline-flex items-center gap-1 text-xs font-semibold text-emerald-800">
      <CheckCircle2 className="size-3.5" aria-hidden /> {decision[0].toUpperCase() + decision.slice(1)}
    </span>
  )
}

export function ProbabilityBar({ value }: { value: number | null }) {
  if (value === null) return <span className="text-xs text-muted-foreground">Sin modelo</span>
  return (
    <div className="flex items-center gap-2">
      <span className="w-12 text-right text-sm font-semibold tabular-nums">{percent(value)}</span>
      <span className="h-1.5 w-20 overflow-hidden rounded-full bg-muted" aria-hidden>
        <span className="block h-full rounded-full bg-primary" style={{ width: `${Math.max(2, value * 100)}%` }} />
      </span>
    </div>
  )
}

export function Stat({ label, value, hint, tone }: {
  label: string
  value: ReactNode
  hint?: ReactNode
  tone?: "critical" | "warning" | "primary"
}) {
  return (
    <Card className="p-4">
      <p className="text-xs font-semibold text-muted-foreground">{label}</p>
      <p className={cn("mt-1 text-3xl font-bold tracking-tight",
        tone === "critical" && "text-red-700",
        tone === "warning" && "text-orange-700",
        tone === "primary" && "text-primary")}>{value}</p>
      {hint && <p className="mt-1 text-xs leading-relaxed text-muted-foreground">{hint}</p>}
    </Card>
  )
}

export function CardTitle({ title, hint, action }: { title: string; hint?: string; action?: ReactNode }) {
  return (
    <div className="mb-4 flex flex-wrap items-start justify-between gap-2">
      <div>
        <h2 className="text-base font-bold">{title}</h2>
        {hint && <p className="mt-0.5 text-xs text-muted-foreground">{hint}</p>}
      </div>
      {action}
    </div>
  )
}

export function LoadingState() {
  return (
    <Card className="flex items-center gap-3 p-6 text-sm text-muted-foreground" role="status">
      <LoaderCircle className="size-4 animate-spin" aria-hidden /> Cargando información…
    </Card>
  )
}

export function QueryState({ pending, error, retry }: {
  pending: boolean
  error: Error | null
  retry: () => void
}) {
  if (error) {
    return (
      <Card className="flex flex-wrap items-center gap-3 p-6 text-sm" role="alert">
        <AlertCircle className="size-5 text-red-600" aria-hidden />
        <span>No se pudo cargar la información. {error.message}</span>
        <Button variant="outline" onClick={retry}>Reintentar</Button>
      </Card>
    )
  }
  return pending ? <LoadingState /> : null
}
