import { AlertCircle, FlaskConical, LoaderCircle } from "lucide-react"
import type { ReactNode } from "react"
import { Button } from "@/components/ui/button"
import { Card } from "@/components/ui/card"

export function PageHeading({
  title,
  description,
  action,
}: {
  title: string
  description: string
  action?: ReactNode
}) {
  return (
    <div className="flex flex-wrap items-end justify-between gap-4">
      <div>
        <p className="section-label mb-2 text-primary">Cobranza preventiva</p>
        <h1 className="text-3xl font-bold tracking-tight sm:text-4xl">{title}</h1>
        <p className="mt-2 max-w-2xl text-sm leading-relaxed text-muted-foreground">{description}</p>
      </div>
      {action}
    </div>
  )
}

export function DemoNotice({ children }: { children: ReactNode }) {
  return (
    <div className="flex items-start gap-3 rounded-xl border border-blue-200 bg-blue-50 px-4 py-3 text-sm text-blue-950">
      <FlaskConical className="mt-0.5 size-4 shrink-0 text-primary" aria-hidden />
      <p><strong>Datos simulados.</strong> {children}</p>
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
  if (pending) return <LoadingState />
  if (!error) return null
  return (
    <Card className="flex flex-wrap items-center gap-3 p-6 text-sm" role="alert">
      <AlertCircle className="size-5 text-red-600" aria-hidden />
      <span>No se pudo cargar la información. {error.message}</span>
      <Button variant="outline" onClick={retry}>Reintentar</Button>
    </Card>
  )
}
