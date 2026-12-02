import { Download } from "lucide-react"
import { Button } from "@/components/ui/button"
import { api } from "@/services/api"
import { CopilotPanel } from "@/components/CopilotPanel"
import { CardTitle, PageHeading } from "@/components/PageElements"
import { Card } from "@/components/ui/card"

const TOOLS = [
  ["resumen_cartera · listar_prioridades", "Estado del corte y cola de gestión"],
  ["perfil_contrato · historial_pagos", "Riesgo y cuotas anteriores al corte"],
  ["actividad_gps", "Cobertura y uso, sin ubicaciones"],
  ["explicar_riesgo", "Factores del modelo en lenguaje de negocio"],
  ["accion_recomendada · politica_cobranza", "Gestión permitida y límites"],
  ["plan_cobranza · comparar_escenarios", "Plan según capacidad y escenarios"],
  ["comparar_contratos · datos_insuficientes", "Varios contratos y vacíos de información"],
  ["informe_ejecutivo", "Informe con observado, estimado y supuestos"],
  ["tendencia_cartera", "Cómo cambia la cartera semana a semana"],
  ["resultado_priorizacion · limitaciones_prediccion", "Alcance del 20% y qué no se puede afirmar"],
  ["cuotas_prioritarias · plan_cuotas", "Riesgo por cuota, calendario y plan por capacidad"],
  ["rendimiento_modelo · simular_impacto", "Validación y escenario económico"],
]

export default function AgentPage() {
  return (
    <div className="space-y-5">
      <PageHeading eyebrow="IA agéntica" title="Agente de cobranza"
        action={<Button asChild variant="outline"><a href={api.reportUrl}><Download aria-hidden /> Informe ejecutivo</a></Button>}
        description="Planifica qué consultar, encadena herramientas de solo lectura, cita la evidencia y propone; una persona decide." />
      <div className="grid items-start gap-4 xl:grid-cols-[minmax(0,1.6fr)_minmax(0,1fr)]">
        <CopilotPanel suggestions={[
          "¿Qué cuotas tienen mayor riesgo esta semana?",
          "Tengo capacidad para 20 cuotas, genera el plan de contacto",
          "¿Qué contratos debemos revisar hoy?",
          "Tengo capacidad para 25 llamadas, arma un plan",
          "Prepara un informe para la gerencia",
          "¿Dónde faltan datos para decidir?",
          "¿Cómo cambia el riesgo de la cartera?",
          "¿Qué resultado tendría priorizar el 20% de mayor riesgo?",
          "¿Cuáles son las limitaciones de la predicción?",
          "¿Quiénes están en mora?",
          "¿El GPS aporta al modelo?",
          "¿Qué impacto económico tiene?",
          "¿Qué está prohibido en cobranza?",
        ]} />
        <Card className="p-5">
          <CardTitle title="Herramientas disponibles" hint="Todas locales y de solo lectura" />
          <ul className="space-y-3 text-sm">
            {TOOLS.map(([name, description]) => (
              <li key={name}><code className="text-xs font-semibold text-primary">{name}</code><span className="block text-muted-foreground">{description}</span></li>
            ))}
          </ul>
          <p className="mt-4 border-t border-border pt-3 text-xs leading-relaxed text-muted-foreground">
            Motor de reglas: determinista e inmediato. LLM local (Ollama): decide qué herramientas llamar y redacta; si falla, no consulta evidencia o propone algo prohibido, se usa el motor de reglas. Ningún dato sale de este equipo.
          </p>
        </Card>
      </div>
    </div>
  )
}
