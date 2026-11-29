import { useMutation } from "@tanstack/react-query"
import { Send, ShieldCheck, Sparkles } from "lucide-react"
import { useState } from "react"
import { Button } from "@/components/ui/button"
import { Card } from "@/components/ui/card"
import { api } from "@/services/api"
import type { ChatResponse, Source } from "@/types/api"

const demoSuggestions = [
  "¿Por qué tiene este nivel de riesgo?",
  "¿Qué señales explican la predicción?",
  "¿Existe suficiente información GPS?",
  "¿Qué acción debería tomar cobranzas?",
]

const realSuggestions = [
  "¿Qué cuotas explican esta revisión?",
  "¿Hay reportes GPS antes del corte?",
  "¿Qué acción debería revisar cobranzas?",
]

export function CopilotPanel({ id, source }: { id: string; source: Source }) {
  const [question, setQuestion] = useState("")
  const [turns, setTurns] = useState<{ question: string; answer: ChatResponse }[]>([])
  const chat = useMutation({
    mutationFn: (text: string) => api.chat({ id_contrato: id, question: text }),
    onSuccess: (answer, text) => {
      setTurns((previous) => [...previous, { question: text, answer }])
      setQuestion("")
    },
  })

  return (
    <Card className="overflow-hidden">
      <header className="flex items-center gap-3 border-b border-border bg-blue-50/65 p-5">
        <span className="grid size-9 shrink-0 place-items-center rounded-lg bg-primary text-white">
          <Sparkles className="size-4" aria-hidden />
        </span>
        <div>
          <h2 className="font-bold">Millennium Copilot</h2>
          <p className="text-xs text-muted-foreground">{source === "real" ? "Asistente local" : "Asistente simulado"} · {id}</p>
        </div>
      </header>
      <div className="space-y-4 p-4 sm:p-5">
        <p className="text-sm leading-relaxed text-muted-foreground">
          Consulta las evidencias de pagos, la cobertura GPS o la acción preventiva de este contrato.
        </p>
        <div className="flex flex-wrap gap-2">
          {(source === "real" ? realSuggestions : demoSuggestions).map((text) => (
            <Button key={text} variant="outline" className="h-auto whitespace-normal px-2.5 py-1.5 text-left text-xs"
              disabled={chat.isPending} onClick={() => chat.mutate(text)}>
              {text}
            </Button>
          ))}
        </div>
        <div className="space-y-4 empty:hidden" role="log" aria-label="Respuestas del asistente">
          {turns.map(({ question: asked, answer }, index) => (
            <article key={index} className="space-y-2 text-sm">
              <p className="ml-5 rounded-lg bg-blue-50 px-3 py-2 font-semibold text-blue-950">{asked}</p>
              <div className="space-y-2 rounded-lg border border-border px-3 py-3">
                <p className="font-semibold">{answer.risk_summary}</p>
                <p>{answer.alert_reason}</p>
                <ul className="list-disc space-y-1 pl-4 text-muted-foreground">
                  {answer.evidence.map((item) => (
                    <li key={item.label}><strong>{item.source}:</strong> {item.detail}</li>
                  ))}
                </ul>
                <p><strong>Acción sugerida:</strong> {answer.recommended_action}</p>
                <p className="text-xs text-muted-foreground">{answer.limitations.join(" ")}</p>
              </div>
            </article>
          ))}
        </div>
        {chat.isPending && <p role="status" className="text-sm text-muted-foreground">Consultando evidencias…</p>}
        {chat.error && <p role="alert" className="text-sm text-red-700">{chat.error.message}</p>}
        <form className="flex items-end gap-2" onSubmit={(event) => {
          event.preventDefault()
          if (question.trim() && !chat.isPending) chat.mutate(question.trim())
        }}>
          <label className="min-w-0 flex-1">
            <span className="sr-only">Pregunta para Copilot</span>
            <input className="field w-full" placeholder="Escribe una pregunta…" value={question}
              maxLength={1000} disabled={chat.isPending} onChange={(event) => setQuestion(event.target.value)} />
          </label>
          <Button type="submit" className="size-10 shrink-0 p-0" aria-label="Enviar pregunta"
            disabled={chat.isPending || !question.trim()}>
            <Send aria-hidden />
          </Button>
        </form>
        <p className="flex items-center gap-1.5 text-xs text-muted-foreground">
          <ShieldCheck className="size-4 shrink-0 text-primary" aria-hidden /> Revisión humana obligatoria.
        </p>
      </div>
    </Card>
  )
}
