import { useMutation } from "@tanstack/react-query"
import { Bot, CheckCircle2, LoaderCircle, SendHorizontal, ShieldCheck, Wrench } from "lucide-react"
import { useEffect, useRef, useState, type FormEvent } from "react"
import { Button } from "@/components/ui/button"
import { Card } from "@/components/ui/card"
import { cn } from "@/lib/utils"
import { api } from "@/services/api"
import type { ChatResponse, Engine } from "@/types/api"

interface Turn {
  question: string
  reply?: ChatResponse
  error?: string
}

function Reply({ reply }: { reply: ChatResponse }) {
  return (
    <div className="space-y-2.5">
      <p className={cn("w-fit rounded-full px-2.5 py-0.5 text-xs font-bold", reply.engine === "local" ? "bg-muted text-foreground" : "bg-violet-100 text-violet-900")}>
        {reply.engine === "local" ? "Respondido por reglas (sin modelo de lenguaje)" : `Redactado por modelo local ${reply.engine.replace("ollama:", "")}`}
      </p>
      {reply.limitations.some((note) => note.includes("generada por reglas")) && (
        <p className="text-xs text-amber-900">{reply.limitations.find((note) => note.includes("generada por reglas"))}</p>
      )}
      <details className="rounded-lg border border-border bg-muted/60 text-xs" open>
        <summary className="flex cursor-pointer items-center gap-1.5 px-3 py-2 font-semibold">
          <Wrench className="size-3.5 text-primary" aria-hidden />
          {reply.steps.length} herramientas consultadas · motor {reply.engine === "local" ? "de reglas local" : reply.engine}
        </summary>
        <ol className="space-y-1 border-t border-border px-3 py-2">
          {reply.steps.map((step, index) => (
            <li key={index} className="flex gap-2">
              <CheckCircle2 className="mt-0.5 size-3 shrink-0 text-emerald-700" aria-hidden />
              <span><code className="font-semibold">{step.tool}</code> — {step.summary}</span>
            </li>
          ))}
        </ol>
      </details>
      <p className="text-sm leading-relaxed whitespace-pre-line">{reply.answer}</p>
      {reply.evidence.length > 0 && (
        <details className="text-xs">
          <summary className="cursor-pointer font-semibold text-primary">Ver evidencia ({reply.evidence.length})</summary>
          <ul className="mt-2 space-y-1.5">
            {reply.evidence.map((item, index) => (
              <li key={index} className="rounded-md bg-muted px-2.5 py-1.5">
                <strong>{item.source} · {item.label}.</strong> {item.detail}
              </li>
            ))}
          </ul>
        </details>
      )}
      <details className="text-xs text-muted-foreground">
        <summary className="cursor-pointer">Limitaciones ({reply.limitations.length})</summary>
        <ul className="mt-1.5 list-disc space-y-1 pl-4">
          {reply.limitations.map((item) => <li key={item}>{item}</li>)}
        </ul>
      </details>
      <p className="flex items-center gap-1.5 text-xs font-semibold text-amber-900">
        <ShieldCheck className="size-3.5" aria-hidden /> Requiere revisión humana
      </p>
    </div>
  )
}

export function CopilotPanel({ contractId, suggestions, className }: {
  contractId?: string
  suggestions: string[]
  className?: string
}) {
  const [question, setQuestion] = useState("")
  const [engine, setEngine] = useState<Engine>("local")
  const [turns, setTurns] = useState<Turn[]>([])
  const log = useRef<HTMLDivElement>(null)
  const chat = useMutation({ mutationFn: api.chat })

  useEffect(() => {
    // Deja a la vista la última pregunta y el inicio de su respuesta.
    const last = log.current?.querySelector<HTMLElement>("[data-turn]:last-of-type")
    if (log.current && last) log.current.scrollTop = last.offsetTop - log.current.offsetTop
  }, [turns])

  function ask(text: string) {
    const value = text.trim()
    if (!value || chat.isPending) return
    setQuestion("")
    setTurns((previous) => [...previous, { question: value }])
    const finish = (patch: Partial<Turn>) =>
      setTurns((previous) => previous.map((turn, index) => index === previous.length - 1 ? { ...turn, ...patch } : turn))
    chat.mutate(
      { question: value, id_contrato: contractId ?? null, engine },
      { onSuccess: (reply) => finish({ reply }), onError: (error) => finish({ error: error.message }) },
    )
  }

  function submit(event: FormEvent) {
    event.preventDefault()
    ask(question)
  }

  return (
    <Card className={cn("flex flex-col", className)} aria-label="Agente Copilot">
      <div className="flex flex-wrap items-center justify-between gap-2 border-b border-border px-4 py-3">
        <div className="flex items-center gap-2.5">
          <span className="grid size-8 place-items-center rounded-lg bg-primary text-white"><Bot className="size-4" aria-hidden /></span>
          <div>
            <h2 className="text-sm font-bold">Agente Copilot</h2>
            <p className="text-xs text-muted-foreground">Consulta herramientas y cita evidencia</p>
          </div>
        </div>
        <label className="text-xs text-muted-foreground">
          Motor{" "}
          <select className="field h-8 text-xs" value={engine} onChange={(event) => setEngine(event.target.value as Engine)}>
            <option value="local">Reglas (rápido)</option>
            <option value="ollama">LLM local (Ollama)</option>
          </select>
        </label>
      </div>
      <div ref={log} className="max-h-[34rem] min-h-24 flex-1 space-y-4 overflow-y-auto px-4 py-4" aria-live="polite">
        {turns.length === 0 && (
          <p className="text-sm text-muted-foreground">
            Pregunta por {contractId ? "este contrato" : "la cartera o un contrato"}: riesgo, pagos, GPS, gestión sugerida, impacto o rendimiento del modelo.
          </p>
        )}
        {turns.map((turn, index) => (
          <div key={index} data-turn className="space-y-2.5">
            <p className="ml-auto w-fit max-w-[85%] rounded-xl rounded-br-sm bg-primary px-3 py-2 text-sm text-white">{turn.question}</p>
            {turn.reply ? <Reply reply={turn.reply} /> : turn.error ? (
              <p className="text-sm text-red-700" role="alert">{turn.error}</p>
            ) : (
              <p className="flex items-center gap-2 text-sm text-muted-foreground">
                <LoaderCircle className="size-4 animate-spin" aria-hidden />
                {engine === "ollama" ? "El modelo local está razonando; puede tardar un minuto…" : "Consultando herramientas…"}
              </p>
            )}
          </div>
        ))}
      </div>
      <div className="space-y-2.5 border-t border-border px-4 py-3">
        <div className="flex flex-wrap gap-1.5">
          {suggestions.map((text) => (
            <button key={text} type="button" disabled={chat.isPending} onClick={() => ask(text)}
              className="rounded-full border border-border px-2.5 py-1 text-xs font-medium hover:bg-muted disabled:opacity-50">
              {text}
            </button>
          ))}
        </div>
        <form onSubmit={submit} className="flex gap-2">
          <input className="field min-w-0 flex-1" value={question} maxLength={1000} aria-label="Pregunta para el agente"
            placeholder="Escribe tu consulta…" onChange={(event) => setQuestion(event.target.value)} />
          <Button type="submit" disabled={!question.trim() || chat.isPending} aria-label="Enviar pregunta">
            <SendHorizontal aria-hidden />
          </Button>
        </form>
      </div>
    </Card>
  )
}
