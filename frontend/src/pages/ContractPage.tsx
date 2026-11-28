import { useQuery } from "@tanstack/react-query"
import { Activity, ArrowLeft, Radio, ReceiptText, ShieldCheck } from "lucide-react"
import { Link, useParams } from "react-router-dom"
import { Bar, BarChart, CartesianGrid, ResponsiveContainer, Tooltip, XAxis, YAxis } from "recharts"
import { CopilotPanel } from "@/components/CopilotPanel"
import { DemoNotice, PageHeading, QueryState } from "@/components/PageElements"
import { Card } from "@/components/ui/card"
import { percent, shortDate } from "@/lib/utils"
import { api } from "@/services/api"

export default function ContractPage() {
  const { id = "" } = useParams()
  const query = useQuery({ queryKey: ["contract", id], queryFn: ({ signal }) => api.contract(id, signal) })
  const contract = query.data

  return (
    <div className="space-y-5">
      <Link to="/" className="inline-flex items-center gap-2 text-sm font-semibold text-primary hover:underline">
        <ArrowLeft className="size-4" aria-hidden /> Volver a la bandeja
      </Link>
      <PageHeading
        title={`Contrato ${id}`}
        description={contract
          ? `${contract.product} · Corte: ${shortDate(contract.fecha_corte)} · Próximo vencimiento: ${shortDate(contract.next_due_date)}`
          : "Evidencias y acción preventiva sugerida para cobranzas."}
        action={contract?.prioritized && (
          <span className="rounded-full bg-amber-100 px-3 py-1 text-xs font-bold text-amber-950">Prioridad de revisión</span>
        )}
      />
      <DemoNotice>La probabilidad, las evidencias y la conversación corresponden a un contrato ficticio.</DemoNotice>
      <QueryState pending={query.isPending} error={query.error} retry={() => void query.refetch()} />
      {contract && (
        <div className="grid items-start gap-5 xl:grid-cols-[minmax(0,1fr)_minmax(360px,0.65fr)]">
          <div className="min-w-0 space-y-5">
            <div className="grid gap-4 sm:grid-cols-2">
              <Card className="p-5">
                <h2 className="flex items-center gap-2 text-sm font-bold"><Activity className="size-4 text-primary" aria-hidden /> Riesgo de atraso</h2>
                <p className="mt-2 text-4xl font-bold text-primary tabular-nums">{percent(contract.probability)}</p>
                <p className="mt-2 text-sm text-muted-foreground">7+ días de atraso en los próximos 14 días</p>
              </Card>
              <Card className="p-5">
                <h2 className="flex items-center gap-2 text-sm font-bold"><Radio className="size-4 text-primary" aria-hidden /> Cobertura GPS</h2>
                <p className="mt-2 text-xl font-bold first-letter:uppercase">{contract.gps.status}</p>
                <p className="mt-1 text-sm text-muted-foreground">
                  {contract.gps.observed_days}/{contract.gps.window_days} días con señal · {contract.tracker_model}
                </p>
                <p className="mt-1 text-xs text-muted-foreground">Sin señal no implica inactividad.</p>
              </Card>
            </div>
            <Card className="p-5">
              <h2 className="text-lg font-bold">Factores y evidencias</h2>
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
                <p className="mb-4 mt-1 text-sm text-muted-foreground">Días de atraso por fecha de vencimiento.</p>
                <div className="h-48">
                  <ResponsiveContainer width="100%" height="100%" minWidth={0}>
                    <BarChart data={contract.payments}>
                      <CartesianGrid vertical={false} stroke="#e0e6ef" />
                      <XAxis dataKey="due_date" tickFormatter={shortDate} tick={{ fontSize: 12 }} />
                      <YAxis allowDecimals={false} width={30} tick={{ fontSize: 12 }} />
                      <Tooltip labelFormatter={(value) => shortDate(String(value))} />
                      <Bar name="Días de atraso" dataKey="days_late" fill="#2455ce" radius={[5, 5, 0, 0]} />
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
            <CopilotPanel id={contract.id_contrato} key={contract.id_contrato} />
          </div>
        </div>
      )}
    </div>
  )
}
