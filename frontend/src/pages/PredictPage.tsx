import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query"
import { AlertTriangle, CheckCircle2, Download, FileUp, LoaderCircle, Plus, Trash2 } from "lucide-react"
import { useState, type FormEvent } from "react"
import { Link } from "react-router-dom"
import { CardTitle, PageHeading, ProbabilityBar, QueryState, RiskBadge, Stat } from "@/components/PageElements"
import { Button } from "@/components/ui/button"
import { Card } from "@/components/ui/card"
import { cn, percent, shortDate } from "@/lib/utils"
import { api } from "@/services/api"
import type { ContractDetail, InstallmentInput, PredictionInfo, PredictionResult, UploadedFile } from "@/types/api"

const MAX_BYTES = 8_000_000

async function toUpload(file: File): Promise<UploadedFile> {
  if (file.size > MAX_BYTES) throw new Error(`${file.name}: supera 8 MB.`)
  const bytes = new Uint8Array(await file.arrayBuffer())
  let binary = ""
  for (let start = 0; start < bytes.length; start += 0x8000) {
    binary += String.fromCharCode(...bytes.subarray(start, start + 0x8000))
  }
  return { name: file.name, content_base64: btoa(binary) }
}

function Errors({ error }: { error: Error | null }) {
  if (!error) return null
  return (
    <div className="flex gap-3 rounded-xl border border-red-300 bg-red-50 p-4 text-sm text-red-950" role="alert">
      <AlertTriangle className="size-5 shrink-0" aria-hidden />
      <div>
        <p className="font-bold">No se pudo calcular. Revisa lo siguiente:</p>
        <p className="mt-1 whitespace-pre-line">{error.message}</p>
      </div>
    </div>
  )
}

function FilePicker({ label, hint, file, onChange, required }: {
  label: string
  hint: string
  file: File | null
  onChange: (file: File | null) => void
  required?: boolean
}) {
  return (
    <label className="block rounded-xl border border-dashed border-border p-4 text-sm">
      <span className="flex items-center gap-2 font-bold"><FileUp className="size-4 text-primary" aria-hidden /> {label}{required ? "" : " (opcional)"}</span>
      <span className="mt-1 block text-xs text-muted-foreground">{hint}</span>
      <input type="file" accept=".csv,.xlsx" className="mt-3 block w-full text-sm" onChange={(event) => onChange(event.target.files?.[0] ?? null)} />
      {file && <span className="mt-1 block text-xs text-emerald-800">Seleccionado: {file.name}</span>}
    </label>
  )
}

function Templates({ usesGps }: { usesGps: boolean }) {
  const kinds = ["cuotas", "gps"] as const
  return (
    <div className="flex flex-wrap gap-2 text-sm">
      {kinds.map((kind) => (
        <span key={kind} className="flex gap-1">
          <Button asChild variant="outline"><a href={api.templateUrl(kind, false)}><Download aria-hidden /> Plantilla {kind}</a></Button>
          <Button asChild variant="ghost"><a href={api.templateUrl(kind, true)}>Ejemplo {kind}</a></Button>
        </span>
      ))}
      <p className="w-full text-xs text-muted-foreground">
        Fechas como aaaa-mm-dd o dd/mm/aaaa. {usesGps ? "El modelo actual usa GPS: cada contrato necesita días consultados." : "El modelo actual usa solo pagos; el GPS añade contexto."} Un día sin reportes se escribe «sin señal», sin valores.
      </p>
    </div>
  )
}

function Detail({ item }: { item: ContractDetail }) {
  const rising = item.factors.filter((factor) => factor.direction === "aumenta")
  return (
    <div className="space-y-2 rounded-lg bg-muted/60 p-4 text-sm">
      <p><strong>Por qué:</strong> {rising.length ? rising.map((factor) => factor.detail).join(" ") : "Ningún factor eleva el riesgo."}</p>
      <p><strong>Acción:</strong> {item.action.titulo} · {item.action.canal} · {item.action.plazo}</p>
      <p>{item.action.guion}</p>
      <p><strong>Datos {item.data_quality?.level ?? "n/d"}.</strong> {item.data_quality?.notes.join(" ")}</p>
      {item.uncertainty && item.risk_level !== "en mora" && (
        <p className="text-xs text-muted-foreground">Entre {item.uncertainty.models} modelos cercanos: {percent(item.uncertainty.low)} a {percent(item.uncertainty.high)}. {item.evidence.map((entry) => entry.detail).join(" ")}</p>
      )}
      <p className="text-xs font-semibold text-amber-900">Requiere revisión humana antes de gestionar.</p>
    </div>
  )
}

function Results({ result, info }: { result: PredictionResult; info: PredictionInfo }) {
  const client = useQueryClient()
  const [open, setOpen] = useState<string | null>(result.items.length === 1 ? result.items[0].id_contrato : null)
  const [confirming, setConfirming] = useState(false)
  const activate = useMutation({ mutationFn: api.activateBatch, onSuccess: () => client.invalidateQueries() })
  const active = result.id !== null && info.active_batch === result.id
  return (
    <div className="space-y-4" aria-live="polite">
      <div className="grid gap-3 sm:grid-cols-2 xl:grid-cols-4">
        <Stat label="Puntuados" value={result.scored} tone="primary" hint={`de ${result.contracts} contratos recibidos`} />
        <Stat label="En alerta preventiva" value={result.priority_count} tone="warning" />
        <Stat label="Ya en mora" value={result.in_default} tone="critical" hint="Sin probabilidad: requieren gestión de mora" />
        <Stat label="Sin información suficiente" value={result.insufficient.length} />
      </div>
      {result.warnings.length > 0 && (
        <ul className="list-disc rounded-xl border border-amber-300 bg-amber-50 py-3 pr-4 pl-8 text-sm text-amber-950">
          {result.warnings.map((warning) => <li key={warning}>{warning}</li>)}
        </ul>
      )}
      {result.id && (
        <Card className="flex flex-wrap items-center gap-3 p-4">
          <Button asChild variant="outline"><a href={api.batchExportUrl(result.id)}><Download aria-hidden /> Exportar resultados</a></Button>
          {active ? (
            <p className="flex items-center gap-2 text-sm font-semibold text-emerald-800"><CheckCircle2 className="size-4" aria-hidden /> La aplicación ya muestra esta cartera. <Link className="text-primary underline" to="/">Ver resumen</Link></p>
          ) : confirming ? (
            <>
              <p className="text-sm">El resumen, la bandeja y el agente mostrarán estos {result.items.length} contratos. La cartera original no se modifica.</p>
              <Button disabled={activate.isPending} onClick={() => result.id && activate.mutate(result.id)}>Confirmar actualización</Button>
              <Button variant="ghost" onClick={() => setConfirming(false)}>Cancelar</Button>
            </>
          ) : (
            <Button disabled={!result.items.length} onClick={() => setConfirming(true)}>Actualizar cartera con estos resultados</Button>
          )}
          <Errors error={activate.error} />
        </Card>
      )}
      {result.items.length > 0 && (
        <Card className="overflow-x-auto">
          <table className="w-full min-w-[640px] text-left text-sm">
            <thead className="section-label border-b border-border">
              <tr>{["Contrato", "Riesgo a 14 días", "Nivel", "Atraso", "Gestión", ""].map((title) => <th key={title} className="px-4 py-3">{title}</th>)}</tr>
            </thead>
            <tbody className="divide-y divide-border">
              {result.items.slice(0, 100).map((item) => (
                <FragmentRow key={item.id_contrato} item={item} open={open === item.id_contrato}
                  toggle={() => setOpen(open === item.id_contrato ? null : item.id_contrato)} />
              ))}
            </tbody>
          </table>
          {result.items.length > 100 && <p className="border-t border-border p-3 text-xs text-muted-foreground">Se muestran los primeros 100; exporta para ver los {result.items.length}.</p>}
        </Card>
      )}
      {result.insufficient.length > 0 && (
        <Card className="p-5">
          <CardTitle title="Qué falta" hint="Estos contratos no reciben probabilidad: no se inventan datos" />
          <ul className="space-y-1.5 text-sm">
            {result.insufficient.slice(0, 50).map((entry) => (
              <li key={entry.id_contrato}><strong>{entry.id_contrato}:</strong> {entry.reasons.join(" ")}</li>
            ))}
          </ul>
        </Card>
      )}
    </div>
  )
}

function FragmentRow({ item, open, toggle }: { item: ContractDetail; open: boolean; toggle: () => void }) {
  return (
    <>
      <tr className="align-top">
        <td className="px-4 py-3 font-bold">{item.id_contrato}</td>
        <td className="px-4 py-3">{item.risk_level === "en mora" ? <span className="text-xs text-muted-foreground">Ya en mora</span> : <ProbabilityBar value={item.probability} />}</td>
        <td className="px-4 py-3"><RiskBadge level={item.risk_level} /></td>
        <td className="px-4 py-3 tabular-nums">{item.days_overdue} d</td>
        <td className="px-4 py-3">{item.recommended_action}</td>
        <td className="px-4 py-3"><Button variant="ghost" aria-expanded={open} onClick={toggle}>{open ? "Ocultar" : "Explicar"}</Button></td>
      </tr>
      {open && <tr><td colSpan={6} className="px-4 pb-4"><Detail item={item} /></td></tr>}
    </>
  )
}

function Batch({ info, cutoff }: { info: PredictionInfo; cutoff: string }) {
  const [cuotas, setCuotas] = useState<File | null>(null)
  const [gps, setGps] = useState<File | null>(null)
  const run = useMutation({
    mutationFn: async () => {
      if (!cuotas) throw new Error("Elige el archivo de cuotas.")
      return api.predictBatch({ cutoff, cuotas: await toUpload(cuotas), gps: gps ? await toUpload(gps) : null })
    },
  })
  return (
    <div className="space-y-4">
      <Card className="space-y-4 p-5">
        <CardTitle title="1. Descarga el formato" hint="También se acepta el Excel oficial de cuotas y pagos" />
        <Templates usesGps={info.uses_gps} />
        <CardTitle title="2. Carga los archivos" />
        <div className="grid gap-3 md:grid-cols-2">
          <FilePicker label="Cuotas y pagos" hint="CSV o Excel, hasta 8 MB" file={cuotas} onChange={(file) => { setCuotas(file); run.reset() }} required />
          <FilePicker label="GPS por día" hint="CSV o Excel con actividad diaria agregada, sin ubicaciones" file={gps} onChange={(file) => { setGps(file); run.reset() }} required={info.uses_gps} />
        </div>
        <Button disabled={!cuotas || run.isPending} onClick={() => run.mutate()}>
          {run.isPending && <LoaderCircle className="animate-spin" aria-hidden />} 3. Validar y calcular
        </Button>
        <p className="text-xs text-muted-foreground">Primero verás una vista previa; nada cambia hasta que confirmes.</p>
      </Card>
      <Errors error={run.error} />
      {run.data && <Results key={run.data.id} result={run.data} info={info} />}
    </div>
  )
}

const EMPTY: InstallmentInput = { numero_cuota: 1, fecha_vencimiento: "", fecha_primer_pago: "", fecha_completada: "", refinanciada: false }

function addDays(day: string, amount: number) {
  const date = new Date(`${day}T00:00:00Z`)
  date.setUTCDate(date.getUTCDate() + amount)
  return date.toISOString().slice(0, 10)
}

function Single({ info, cutoff }: { info: PredictionInfo; cutoff: string }) {
  const [contract, setContract] = useState("")
  const [rows, setRows] = useState<InstallmentInput[]>([{ ...EMPTY }, { ...EMPTY, numero_cuota: 2 }])
  const [gps, setGps] = useState<File | null>(null)
  const run = useMutation({
    mutationFn: async () => api.predictSingle({ cutoff, id_contrato: contract.trim(), cuotas: rows, gps_file: gps ? await toUpload(gps) : null }),
  })
  const update = (index: number, patch: Partial<InstallmentInput>) => {
    setRows(rows.map((row, position) => position === index ? { ...row, ...patch } : row))
    run.reset()
  }
  const add = () => {
    const last = rows.at(-1)
    setRows([...rows, { ...EMPTY, numero_cuota: (last?.numero_cuota ?? 0) + 1, fecha_vencimiento: last?.fecha_vencimiento ? addDays(last.fecha_vencimiento, 7) : "" }])
  }
  const example = () => {
    setContract("EJEMPLO-010")
    setRows([1, 2, 3, 4, 5, 6].map((number) => {
      const due = addDays(cutoff, -7 * (7 - number) + 3)
      const paid = number < 6 ? addDays(due, number % 3) : ""
      return { numero_cuota: number, fecha_vencimiento: due, fecha_primer_pago: paid, fecha_completada: paid, refinanciada: false }
    }))
    run.reset()
  }
  const submit = (event: FormEvent) => { event.preventDefault(); run.mutate() }
  return (
    <div className="space-y-4">
      <form onSubmit={submit}>
        <Card className="space-y-4 p-5">
          <CardTitle title="Datos del contrato" hint="Escribe las cuotas conocidas antes del corte. Deja vacío lo que aún no se pagó."
            action={<Button type="button" variant="outline" onClick={example}>Rellenar con un ejemplo</Button>} />
          <label className="block text-sm font-semibold">
            Identificador del contrato
            <input required className="field mt-1 block w-full max-w-xs" value={contract} maxLength={40} pattern="[A-Za-z0-9][A-Za-z0-9_\-]*"
              title="Letras, números, guion y guion bajo" onChange={(event) => { setContract(event.target.value); run.reset() }} />
          </label>
          <div className="overflow-x-auto">
            <table className="w-full min-w-[620px] text-left text-sm">
              <thead className="section-label">
                <tr>{["N.º", "Vence", "Primer pago", "Completada", "Refinanciada", ""].map((title) => <th key={title} className="py-1 pr-3">{title}</th>)}</tr>
              </thead>
              <tbody>
                {rows.map((row, index) => (
                  <tr key={index}>
                    <td className="py-1 pr-3"><input aria-label={`Número de cuota ${index + 1}`} type="number" min={1} required className="field w-20" value={row.numero_cuota} onChange={(event) => update(index, { numero_cuota: Number(event.target.value) })} /></td>
                    {(["fecha_vencimiento", "fecha_primer_pago", "fecha_completada"] as const).map((key) => (
                      <td key={key} className="py-1 pr-3"><input aria-label={`${key.replaceAll("_", " ")} ${index + 1}`} type="date" required={key === "fecha_vencimiento"} className="field" value={row[key]} onChange={(event) => update(index, { [key]: event.target.value })} /></td>
                    ))}
                    <td className="py-1 pr-3"><input aria-label={`Refinanciada ${index + 1}`} type="checkbox" checked={row.refinanciada} onChange={(event) => update(index, { refinanciada: event.target.checked })} /></td>
                    <td className="py-1"><Button type="button" variant="ghost" aria-label={`Quitar cuota ${index + 1}`} disabled={rows.length === 1} onClick={() => { setRows(rows.filter((_, position) => position !== index)); run.reset() }}><Trash2 aria-hidden /></Button></td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
          <Button type="button" variant="outline" onClick={add}><Plus aria-hidden /> Añadir cuota semanal</Button>
          <FilePicker label="GPS del contrato" hint="Mismo formato que la carga masiva" file={gps} onChange={(file) => { setGps(file); run.reset() }} required={info.uses_gps} />
          <Button type="submit" disabled={run.isPending}>
            {run.isPending && <LoaderCircle className="animate-spin" aria-hidden />} Calcular riesgo
          </Button>
        </Card>
      </form>
      <Errors error={run.error} />
      {run.data && <Results key={contract + run.submittedAt} result={run.data} info={info} />}
    </div>
  )
}

export default function PredictPage() {
  const info = useQuery({ queryKey: ["predict-info"], queryFn: ({ signal }) => api.predictInfo(signal) })
  const [tab, setTab] = useState<"masiva" | "individual">("masiva")
  const [chosen, setChosen] = useState("")
  const data = info.data
  const cutoff = chosen || data?.trained_cutoff || ""
  return (
    <div className="space-y-5">
      <PageHeading eyebrow="Operación" title="Nuevas predicciones"
        description="Puntúa contratos con el modelo ya entrenado, sin reentrenar. Solo se usa información anterior a la fecha de corte; si falta, se explica qué completar." />
      <QueryState pending={info.isPending} error={info.error} retry={() => info.refetch()} />
      {data && !data.ready && <Card className="p-6 text-sm">{data.reason}</Card>}
      {data?.ready && (
        <>
          <Card className="flex flex-wrap items-end gap-5 p-5">
            <label className="text-sm font-semibold">
              Fecha de corte
              <input type="date" className="field mt-1 block" min={data.min_cutoff ?? undefined} max={data.max_cutoff ?? undefined}
                value={cutoff} onChange={(event) => setChosen(event.target.value)} />
            </label>
            <p className="max-w-xl text-xs text-muted-foreground">
              Cortes válidos: {data.min_cutoff && shortDate(data.min_cutoff)} – {data.max_cutoff && shortDate(data.max_cutoff)} · Modelo entrenado al {data.trained_cutoff && shortDate(data.trained_cutoff)} ({data.uses_gps ? "pagos y GPS" : "solo pagos"}). Se necesitan al menos {data.min_installments} cuotas vencidas por contrato.
            </p>
            <div className="ml-auto flex rounded-lg bg-muted p-1" role="group" aria-label="Tipo de predicción">
              {(["masiva", "individual"] as const).map((key) => (
                <button key={key} type="button" aria-pressed={tab === key} onClick={() => setTab(key)}
                  className={cn("rounded-md px-3 py-1.5 text-sm font-semibold text-muted-foreground", tab === key && "bg-card text-foreground shadow-xs")}>
                  {key === "masiva" ? "Varios contratos" : "Un contrato"}
                </button>
              ))}
            </div>
          </Card>
          {tab === "masiva" ? <Batch key={cutoff} info={data} cutoff={cutoff} /> : <Single key={cutoff} info={data} cutoff={cutoff} />}
        </>
      )}
    </div>
  )
}
