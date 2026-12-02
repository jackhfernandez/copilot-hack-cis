import { keepPreviousData, useQuery } from "@tanstack/react-query"
import { useState } from "react"
import { CardTitle, Stat } from "@/components/PageElements"
import { Card } from "@/components/ui/card"
import { cn, number, percent, soles } from "@/lib/utils"
import { api } from "@/services/api"

const FIELDS = [
  { key: "capacity", label: "Llamadas por ciclo", min: 1 },
  { key: "minutes", label: "Minutos por llamada", min: 1 },
  { key: "amount", label: "S/ en riesgo por atraso", min: 1 },
  { key: "implementation", label: "S/ implementación", min: 0 },
  { key: "monthly", label: "S/ operación al mes", min: 0 },
] as const

const PILOT = [
  ["Diseño", "6 semanas; cuotas con riesgo asignadas al azar a gestión Copilot o tradicional, mismo equipo y misma capacidad."],
  ["Indicador principal", "Cuotas que llegan a 7+ días de atraso en cada grupo (diferencia e intervalo)."],
  ["Secundarios", "Llamadas por cliente, minutos por gestión, promesas cumplidas, costo por atraso evitado, quejas."],
  ["Criterio de avance", "Reducción de atrasos con intervalo por encima de cero y costo menor al monto protegido."],
  ["Resguardos", "Decisión humana en cada contacto, sin sanciones automáticas, datos en equipos autorizados."],
]

export function QuotaImpact() {
  const [values, setValues] = useState({ capacity: 20, minutes: 6, amount: 150, implementation: 3000, monthly: 200 })
  const query = useQuery({
    queryKey: ["quota-impact", values],
    queryFn: ({ signal }) => api.quotaImpact(values, signal),
    placeholderData: keepPreviousData,
  })
  const data = query.data
  if (!data?.available) return null
  const best = Math.max(...data.strategies.map((row) => row.expected_late_covered), 1)
  const traditional = data.strategies[0]
  const ours = data.strategies[data.strategies.length - 1]
  const gain = traditional.expected_late_covered ? ours.expected_late_covered / traditional.expected_late_covered - 1 : 0

  return (
    <div className="space-y-4">
      <Card className="p-5">
        <CardTitle title="Cobranza por cuota: tradicional frente a inteligente"
          hint={`Simulación ${data.source === "simulado" ? "con datos sintéticos" : "sobre la cartera del corte"}: mismas llamadas, distinta forma de elegir`} />
        <div className="mb-4 grid gap-3 sm:grid-cols-3 lg:grid-cols-5">
          {FIELDS.map((field) => (
            <label key={field.key} className="text-xs font-semibold text-muted-foreground">
              {field.label}
              <input type="number" min={field.min} className="field mt-1 w-full" value={values[field.key]}
                onChange={(event) => setValues({ ...values, [field.key]: Math.max(field.min, Number(event.target.value) || field.min) })} />
            </label>
          ))}
        </div>
        <ul className="space-y-2.5">
          {data.strategies.map((row) => (
            <li key={row.name} className="grid items-center gap-2 text-sm sm:grid-cols-[17rem_1fr_16rem]">
              <span className="font-semibold">{row.name}</span>
              <span className="h-4 rounded-r bg-muted" aria-hidden>
                <span className={cn("block h-full rounded-r", row === ours ? "bg-primary" : "bg-slate-400")} style={{ width: `${(row.expected_late_covered / best) * 100}%` }} />
              </span>
              <span className="tabular-nums text-muted-foreground">
                <strong className="text-foreground">{number(row.expected_late_covered, 1)}</strong> atrasos esperados · {row.calls} llamadas · {row.cuotas} cuotas
              </span>
            </li>
          ))}
        </ul>
        <p className="mt-3 text-xs text-muted-foreground">Cobertura estimada por el modelo: no son atrasos evitados ni una reducción de morosidad comprobada.</p>
      </Card>
      <div className="grid gap-3 sm:grid-cols-2 xl:grid-cols-4">
        <Stat label="Cobertura esperada vs. tradicional" value={`${gain >= 0 ? "+" : ""}${percent(gain, 0)}`} tone="primary" hint="Simulación; supone que una llamada sirve para las 2 cuotas del cliente" />
        <Stat label="Llamadas repetidas que se evitan" value={data.calls_saved} hint="Por ciclo, para cubrir las mismas cuotas" />
        <Stat label="Horas de gestor ahorradas" value={number(data.hours_saved_per_cycle, 1)} hint="Por ciclo; depende de los minutos supuestos" />
        <Stat label="Efectividad mínima para recuperar el costo" value={data.break_even_effectiveness === null ? "n/d" : percent(data.break_even_effectiveness, 0)} tone="warning" hint="Primer año, con estos supuestos" />
      </div>
      <div className="grid gap-4 xl:grid-cols-[1.3fr_1fr]">
        <Card className="p-5">
          <CardTitle title="Escenarios del primer año" hint="Efectividad hipotética: se mide en el piloto" />
          <div className="overflow-x-auto">
            <table className="w-full min-w-[520px] text-left text-sm tabular-nums">
              <thead className="section-label border-b border-border">
                <tr>{["Escenario", "Efectividad", "Valor protegido", "Costo", "Neto", "ROI"].map((title) => <th key={title} className="px-2 py-2">{title}</th>)}</tr>
              </thead>
              <tbody className="divide-y divide-border">
                {data.scenarios.map((row) => (
                  <tr key={row.name}>
                    <td className="px-2 py-1.5 font-semibold">{row.name}</td>
                    <td className="px-2 py-1.5">{percent(row.effectiveness, 0)}</td>
                    <td className="px-2 py-1.5">{soles(row.value_per_year)}</td>
                    <td className="px-2 py-1.5">{soles(row.cost_first_year)}</td>
                    <td className={cn("px-2 py-1.5 font-semibold", row.net_first_year < 0 && "text-red-700")}>{soles(row.net_first_year)}</td>
                    <td className="px-2 py-1.5">{row.roi === null ? "n/d" : percent(row.roi, 0)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
          <p className="mt-4 text-xs font-bold text-muted-foreground uppercase">Sensibilidad del neto anual (monto × efectividad)</p>
          <div className="mt-1 grid grid-cols-3 gap-1 text-xs tabular-nums">
            {data.sensitivity.map((cell) => (
              <span key={`${cell.amount}-${cell.effectiveness}`} className={cn("rounded px-2 py-1", cell.net_first_year < 0 ? "bg-red-50 text-red-900" : "bg-emerald-50 text-emerald-900")}>
                {soles(cell.amount)} · {percent(cell.effectiveness, 0)}: <strong>{soles(cell.net_first_year)}</strong>
              </span>
            ))}
          </div>
          <p className="mt-4 text-xs font-bold text-muted-foreground uppercase">Efecto de la escala (efectividad 10%)</p>
          <ul className="mt-1 space-y-1 text-xs tabular-nums">
            {data.by_capacity.map((row) => (
              <li key={row.capacity}>
                {row.capacity} llamadas: {number(row.traditional, 1)} → {number(row.grouped, 1)} atrasos esperados · neto anual{" "}
                <strong className={cn(row.net_moderate < 0 ? "text-red-700" : "text-emerald-800")}>{soles(row.net_moderate)}</strong>
              </li>
            ))}
          </ul>
          <ul className="mt-3 list-disc space-y-1 pl-4 text-xs text-muted-foreground">{data.assumptions.map((item) => <li key={item}>{item}</li>)}</ul>
        </Card>
        <Card className="p-5">
          <CardTitle title="Piloto propuesto" hint="Cómo convertir la simulación en evidencia" />
          <dl className="space-y-2.5 text-sm">
            {PILOT.map(([term, text]) => (
              <div key={term}><dt className="font-semibold">{term}</dt><dd className="text-muted-foreground">{text}</dd></div>
            ))}
          </dl>
        </Card>
      </div>
    </div>
  )
}
