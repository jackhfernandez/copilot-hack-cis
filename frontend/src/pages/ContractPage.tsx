import { useQuery } from "@tanstack/react-query"
import { Activity, ArrowLeft, Radio, ReceiptText, ShieldCheck } from "lucide-react"
import { Link, useParams } from "react-router-dom"
import { Bar, BarChart, CartesianGrid, ResponsiveContainer, Tooltip, XAxis, YAxis } from "recharts"
import { CopilotPanel } from "@/components/CopilotPanel"
import { DemoNotice, PageHeading, QueryState } from "@/components/PageElements"
import { Button } from "@/components/ui/button"
import { Card } from "@/components/ui/card"
import { percent, shortDate } from "@/lib/utils"
import { api } from "@/services/api"

export default function ContractPage() {
  const { id = "" } = useParams()
  const query = useQuery({ queryKey: ["contract", id], queryFn: ({ signal }) => api.contract(id, signal) })
  const gpsQuery = useQuery({
    queryKey: ["contract", id, "gps"],
    queryFn: ({ signal }) => api.contract(id, signal, true),
    enabled: false,
  })
  const contract = gpsQuery.data ?? query.data
  const real = contract?.source === "real"

  return (
    <div className="space-y-5">
      <Link to="/" className="inline-flex items-center gap-2 text-sm font-semibold text-primary hover:underline">
        <ArrowLeft className="size-4" aria-hidden /> Volver a la bandeja
      </Link>
      <PageHeading
        title={`Contrato ${id}`}
        description={contract ? [
          contract.product,
          `Corte: ${shortDate(contract.fecha_corte)}`,
          contract.next_due_date
            ? `Próximo vencimiento registrado: ${shortDate(contract.next_due_date)}`
            : "No figura próximo vencimiento",
        ].filter(Boolean).join(" · ") : "Evidencias y acción preventiva sugerida para cobranzas."}
        action={contract?.prioritized && (
          <span className="rounded-full bg-amber-100 px-3 py-1 text-xs font-bold text-amber-950">Prioridad de revisión</span>
        )}
      />
      {real && (
        <p className="rounded-xl border border-blue-200 bg-blue-50 px-4 py-3 text-sm text-blue-950">
          Datos históricos del reto. Verifica los saldos actuales antes de actuar.
        </p>
      )}
      {contract?.source === "simulado" && (
        <DemoNotice>La probabilidad, las evidencias y la conversación corresponden a un contrato ficticio.</DemoNotice>
      )}
      <QueryState pending={query.isPending} error={query.error} retry={() => void query.refetch()} />
      {contract && (
        <div className="grid items-start gap-5 xl:grid-cols-[minmax(0,1fr)_minmax(360px,0.65fr)]">
          <div className="min-w-0 space-y-5">
            <div className="grid gap-4 sm:grid-cols-2">
              <Card className="p-5">
                <h2 className="flex items-center gap-2 text-sm font-bold">
                  <Activity className="size-4 text-primary" aria-hidden /> {real ? "Atraso observado al corte" : "Riesgo de atraso"}
                </h2>
                {contract.probability !== null ? (
                  <>
                    <p className="mt-2 text-4xl font-bold text-primary tabular-nums">{percent(contract.probability)}</p>
                    <p className="mt-2 text-sm text-muted-foreground">7+ días de atraso en los próximos 14 días</p>
                  </>
                ) : (
                  <>
                    <p className="mt-2 text-3xl font-bold text-primary tabular-nums">{contract.oldest_days_overdue ?? 0} días</p>
                    <p className="mt-2 text-sm text-muted-foreground">{contract.overdue_installments} cuotas vencidas sin completar.</p>
                    <p className="mt-1 text-xs text-muted-foreground">Probabilidad de atraso pendiente de validación.</p>
                  </>
                )}
              </Card>
              <Card className="p-5">
                <h2 className="flex items-center gap-2 text-sm font-bold"><Radio className="size-4 text-primary" aria-hidden /> Cobertura GPS</h2>
                <p className="mt-2 text-xl font-bold first-letter:uppercase" aria-live="polite">{contract.gps.status}</p>
                {contract.gps.observed_days !== null && (
                  <p className="mt-1 text-sm text-muted-foreground">
                    {contract.gps.observed_days}/{contract.gps.window_days} {real ? "días con reportes antes del corte" : "días con señal"}
                    {contract.tracker_model && ` · ${contract.tracker_model}`}
                  </p>
                )}
                {contract.gps.note && <p className="mt-1 text-xs text-muted-foreground">{contract.gps.note}</p>}
                <p className="mt-1 text-xs text-muted-foreground">La ausencia de reportes no implica inactividad.</p>
                {real && (contract.gps.observed_days === null || gpsQuery.isFetching) && (
                  <Button className="mt-3" variant="outline" disabled={gpsQuery.isFetching}
                    onClick={() => void gpsQuery.refetch()}>
                    {gpsQuery.isFetching ? "Consultando GPS…" : "Consultar cobertura GPS"}
                  </Button>
                )}
                {gpsQuery.error && <p role="alert" className="mt-2 text-xs text-red-700">{gpsQuery.error.message}</p>}
              </Card>
            </div>
            <Card className="p-5">
              <h2 className="text-lg font-bold">{real ? "Evidencias de revisión" : "Factores y evidencias"}</h2>
              <ul className="mt-3 divide-y divide-border">
                {contract.factors.map((factor) => (
                  <li key={factor.label} className="pb-3">
                    <p className="font-semibold">{factor.label}</p>
                    <p className="mt-1 text-sm text-muted-foreground">
                      {factor.direction === "aumenta" ? "Eleva" : "Reduce"} el puntaje ilustrativo. {factor.detail}
                    </p>
                  </li>
                ))}
                {contract.evidence.map((item) => (
                  <li key={item.label} className="py-3 last:pb-0">
                    <p className="text-sm font-semibold">{item.source} · {item.label}</p>
                    <p className="mt-1 text-sm text-muted-foreground">{item.detail}</p>
                  </li>
                ))}
              </ul>
            </Card>
            {contract.payments.length > 0 && (
              <Card className="p-5">
                <h2 className="flex items-center gap-2 font-bold"><ReceiptText className="size-4 text-primary" aria-hidden /> Atraso en pagos previos</h2>
                <p className="mb-4 mt-1 text-sm text-muted-foreground">
                  {real ? "Días respecto al vencimiento. Un valor negativo indica pago anticipado." : "Días de atraso por fecha de vencimiento."}
                </p>
                <div className="h-48">
                  <ResponsiveContainer width="100%" height="100%" minWidth={0}>
                    <BarChart data={contract.payments}>
                      <CartesianGrid vertical={false} stroke="#e0e6ef" />
                      <XAxis dataKey="due_date" tickFormatter={shortDate} tick={{ fontSize: 12 }} />
                      <YAxis allowDecimals={false} domain={real ? ["auto", "auto"] : [0, "auto"]} width={30} tick={{ fontSize: 12 }} />
                      <Tooltip labelFormatter={(value) => shortDate(String(value))} />
                      <Bar name={real ? "Días respecto al vencimiento" : "Días de atraso"} dataKey="days_late" fill="#2455ce" radius={[5, 5, 0, 0]} />
                    </BarChart>
                  </ResponsiveContainer>
                </div>
              </Card>
            )}
          </div>
          <div className="min-w-0 space-y-5">
            <Card className="border-blue-200 bg-blue-50/70 p-5">
              <h2 className="flex items-center gap-2 font-bold text-blue-950">
                <ShieldCheck className="size-4 text-primary" aria-hidden /> Acción preventiva sugerida
              </h2>
              <p className="mt-2 text-sm text-blue-950">{contract.recommended_action}</p>
              <p className="mt-2 text-xs font-semibold text-blue-800">Requiere revisión de un analista.</p>
            </Card>
            <CopilotPanel id={contract.id_contrato} source={contract.source} key={contract.id_contrato} />
          </div>
        </div>
      )}
    </div>
  )
}
