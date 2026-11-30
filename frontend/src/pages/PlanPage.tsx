import { keepPreviousData, useQuery } from "@tanstack/react-query"
import { Download } from "lucide-react"
import { useState } from "react"
import { Link } from "react-router-dom"
import { CardTitle, PageHeading, ProvenanceNotice, QueryState, Stat } from "@/components/PageElements"
import { Button } from "@/components/ui/button"
import { Card } from "@/components/ui/card"
import { number, percent } from "@/lib/utils"
import { api } from "@/services/api"

const PILOT = [
  ["Semana 0", "Confirmar reglas oficiales, responsables y qué cuenta como gestión. Fijar la métrica: % de contratos que llegan a 7 días."],
  ["Semanas 1–6", "Cada lunes: predecir, repartir al azar los contratos priorizados entre gestión con Copilot y gestión actual, y registrar cada contacto y resultado."],
  ["Semana 7", "Comparar ambos grupos con intervalo. Continuar solo si la diferencia compensa el costo por gestión."],
  ["Después", "Autenticación y base de datos, carga programada, monitoreo semanal del alcance y de la calibración, reentrenamiento cuando cambien las reglas."],
]

export default function PlanPage() {
  const [capacity, setCapacity] = useState<number | null>(null)
  const query = useQuery({
    queryKey: ["plan", capacity],
    queryFn: ({ signal }) => api.plan(capacity, signal),
    placeholderData: keepPreviousData,
  })
  const plan = query.data
  const per100 = plan && plan.capacidad ? (100 * plan.atrasos_esperados_cubiertos) / plan.capacidad : null
  return (
    <div className="space-y-5">
      <PageHeading title="Plan de cobranza"
        description="Indica cuántas gestiones puede hacer tu equipo en este ciclo de dos semanas. El plan reparte esa capacidad por perfil y separa la mora y la revisión técnica."
        action={<Button asChild variant="outline"><a href={api.reportUrl}><Download aria-hidden /> Informe ejecutivo</a></Button>} />
      <QueryState pending={query.isPending} error={query.error} retry={() => query.refetch()} />
      {plan && (
        <>
          <ProvenanceNotice />
          <Card className="p-5">
            <label className="text-sm font-semibold">
              Capacidad de gestiones preventivas
              <span className="mt-2 flex items-center gap-3">
                <input type="range" className="min-w-0 flex-1" min={1} max={Math.max(1, plan.elegibles)} value={capacity ?? plan.capacidad}
                  onChange={(event) => setCapacity(Number(event.target.value))} />
                <input type="number" aria-label="Capacidad exacta" className="field w-24" min={1} max={plan.elegibles} value={capacity ?? plan.capacidad}
                  onChange={(event) => setCapacity(Math.max(1, Math.min(plan.elegibles, Number(event.target.value) || 1)))} />
              </span>
              <span className="text-xs font-normal text-muted-foreground">De {plan.elegibles} contratos aún prevenibles ({percent(plan.fraccion, 0)} seleccionado).</span>
            </label>
          </Card>
          <div className="grid gap-3 sm:grid-cols-2 xl:grid-cols-4">
            <Stat label="Atrasos alcanzados (estimado)" tone="primary" value={number(plan.atrasos_esperados_cubiertos, 1)} hint={`de ${number(plan.atrasos_esperados_total, 1)} esperados en 14 días`} />
            <Stat label="Por cada 100 gestiones" value={per100 === null ? "n/d" : number(per100, 1)} hint="Productividad esperada: atrasos alcanzados, no evitados" />
            <Stat label="Medido en validación" value={plan.alcance_medido_en_validacion === null ? "n/d" : percent(plan.alcance_medido_en_validacion, 0)}
              hint={plan.alcance_regla_en_validacion === null ? undefined : `Gestión tradicional (por atraso): ${percent(plan.alcance_regla_en_validacion, 0)} con la misma capacidad`} />
            <Stat label="Mora vigente aparte" tone="critical" value={plan.mora_vigente} hint={`${plan.revision_tecnica_total} contratos para revisión técnica del GPS`} />
          </div>
          <div className="grid gap-4 xl:grid-cols-3">
            {plan.grupos.map((group) => (
              <Card key={group.perfil} className="p-5">
                <CardTitle title={group.perfil} hint={`${group.contratos} contratos · ${number(group.atrasos_esperados, 1)} atrasos esperados`} />
                <p className="text-sm">{group.estrategia}</p>
                <p className="mt-3 text-xs font-semibold text-muted-foreground">Empezar por</p>
                <p className="flex flex-wrap gap-x-3 text-sm">
                  {group.ejemplos.map((id) => <Link key={id} className="font-bold text-primary hover:underline" to={`/contratos/${id}`}>{id}</Link>)}
                </p>
              </Card>
            ))}
          </div>
          <Card className="p-5">
            <CardTitle title="Primeros de la cola" />
            <div className="overflow-x-auto">
              <table className="w-full min-w-[560px] text-left text-sm">
                <thead className="section-label border-b border-border"><tr>{["Contrato", "Riesgo", "Atraso", "Acción", "Plazo"].map((title) => <th key={title} className="px-2 py-2">{title}</th>)}</tr></thead>
                <tbody className="divide-y divide-border">
                  {plan.primeros.map((row) => (
                    <tr key={row.id_contrato}>
                      <td className="px-2 py-1.5"><Link className="font-bold text-primary hover:underline" to={`/contratos/${row.id_contrato}`}>{row.id_contrato}</Link></td>
                      <td className="px-2 py-1.5 tabular-nums">{percent(row.probabilidad)}</td><td className="px-2 py-1.5">{row.dias_atraso} d</td>
                      <td className="px-2 py-1.5">{row.accion}</td><td className="px-2 py-1.5">{row.plazo}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </Card>
          <Card className="p-5">
            <CardTitle title="Propuesta de piloto y escalamiento" hint="Propuesta, no resultados: la efectividad de la gestión aún no se ha medido" />
            <ol className="space-y-2 text-sm">
              {PILOT.map(([when, what]) => <li key={when} className="grid gap-1 sm:grid-cols-[8rem_1fr]"><strong>{when}</strong><span>{what}</span></li>)}
            </ol>
            <p className="mt-3 text-sm"><Link className="font-semibold text-primary hover:underline" to="/impacto">Simular el valor económico con tus supuestos</Link></p>
          </Card>
        </>
      )}
    </div>
  )
}
