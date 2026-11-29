import { useQuery } from "@tanstack/react-query"
import { Download, FlaskConical } from "lucide-react"
import { CartesianGrid, Legend, Line, LineChart, ResponsiveContainer, Tooltip, XAxis, YAxis } from "recharts"
import { DemoNotice, PageHeading, QueryState } from "@/components/PageElements"
import { Button } from "@/components/ui/button"
import { Card } from "@/components/ui/card"
import { percent, shortDate } from "@/lib/utils"
import { api } from "@/services/api"

export default function MetricsPage() {
  const query = useQuery({ queryKey: ["metrics"], queryFn: ({ signal }) => api.metrics(signal) })
  const metrics = query.data?.status === "demostracion" ? query.data : undefined
  const points = metrics ? `${metrics.delta > 0 ? "+" : ""}${(metrics.delta * 100).toLocaleString("es-PE")} pp` : ""

  return (
    <div className="space-y-5">
      <PageHeading
        title="Rendimiento del modelo"
        description="Recall@20% mide qué parte de los nuevos atrasos se detecta dentro del 20% de contratos priorizados."
        action={metrics && (
          <Button asChild variant="outline">
            <a href={api.exportUrl} download><Download aria-hidden /> Descargar CSV simulado</a>
          </Button>
        )}
      />
      {metrics && (
        <DemoNotice>Las cifras y cortes son ilustrativos. Aún no existe validación oficial ni evidencia de mejora por GPS.</DemoNotice>
      )}
      <QueryState pending={query.isPending} error={query.error} retry={() => void query.refetch()} />
      {query.data?.status === "pendiente" && (
        <Card className="p-5">
          <h2 className="text-lg font-bold">Validación oficial pendiente</h2>
          <p className="mt-2 text-sm text-muted-foreground">
            Se necesitan estados semanales para medir Recall@20% y la tabla de evaluación para
            exportar predicciones. Aún no hay un resultado validado sobre el aporte de GPS.
          </p>
        </Card>
      )}
      {metrics && (
        <>
          <div className="grid gap-4 sm:grid-cols-3">
            {[
              { label: "Baseline", value: percent(metrics.baseline_recall), note: "Recall@20% · Solo pagos" },
              { label: "Avanzado", value: percent(metrics.advanced_recall), note: "Recall@20% · Pagos + GPS" },
              { label: "Diferencia ilustrativa", value: points, note: "Avanzado menos baseline" },
            ].map(({ label, value, note }) => (
              <Card key={label} className="p-5">
                <h2 className="text-sm font-semibold text-muted-foreground">{label}</h2>
                <p className="mt-2 text-3xl font-bold text-primary tabular-nums">{value}</p>
                <p className="mt-1 text-xs text-muted-foreground">{note}</p>
              </Card>
            ))}
          </div>
          <div className="grid items-start gap-5 lg:grid-cols-[minmax(0,1fr)_minmax(230px,0.45fr)]">
            <Card className="min-w-0 p-5">
              <h2 className="text-lg font-bold">Validación temporal ilustrativa</h2>
              <p className="mt-1 text-sm text-muted-foreground">Comparación de Recall@20% por corte, con la misma población priorizable.</p>
              <div className="mt-5 h-64">
                <ResponsiveContainer width="100%" height="100%" minWidth={0}>
                  <LineChart data={metrics.weekly} margin={{ top: 7, right: 16 }}>
                    <CartesianGrid vertical={false} stroke="#e0e6ef" />
                    <XAxis dataKey="cutoff" tickFormatter={shortDate} tick={{ fontSize: 12 }} />
                    <YAxis domain={[0, 1]} tickFormatter={(value: number) => percent(value)} width={52} tick={{ fontSize: 12 }} />
                    <Tooltip labelFormatter={(value) => shortDate(String(value))} formatter={(value) => percent(Number(value))} />
                    <Legend />
                    <Line name="Baseline" dataKey="baseline_recall" stroke="#54647d" strokeWidth={2} strokeDasharray="5 4" />
                    <Line name="Avanzado" dataKey="advanced_recall" stroke="#2455ce" strokeWidth={2} />
                  </LineChart>
                </ResponsiveContainer>
              </div>
            </Card>
            <Card className="p-5">
              <h2 className="flex items-center gap-2 font-bold"><FlaskConical className="size-4 text-primary" aria-hidden /> Señales por evaluar</h2>
              <ul className="mt-3 list-disc space-y-2 pl-5 text-sm text-muted-foreground">
                {metrics.example_signals.map((signal) => <li key={signal}>{signal}</li>)}
              </ul>
              <p className="mt-4 border-t border-border pt-3 text-xs text-muted-foreground">
                Las últimas seis semanas se reservarán para la evaluación oficial.
              </p>
            </Card>
          </div>
        </>
      )}
    </div>
  )
}
