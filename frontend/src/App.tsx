import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query"
import { Activity, Bot, CalendarDays, FileUp, ChartNoAxesCombined, ClipboardList, Coins, Inbox, Layers3, LayoutDashboard, ShieldCheck } from "lucide-react"
import { lazy, Suspense } from "react"
import { Navigate, NavLink, Route, Routes, useLocation } from "react-router-dom"
import { LoadingState } from "@/components/PageElements"
import { cn } from "@/lib/utils"
const OverviewPage = lazy(() => import("@/pages/OverviewPage"))
import { RiskQueuePage } from "@/pages/RiskQueuePage"
import { api } from "@/services/api"

const ContractPage = lazy(() => import("@/pages/ContractPage"))
const MetricsPage = lazy(() => import("@/pages/MetricsPage"))
const ImpactPage = lazy(() => import("@/pages/ImpactPage"))
const AgentPage = lazy(() => import("@/pages/AgentPage"))
const PredictPage = lazy(() => import("@/pages/PredictPage"))
const PlanPage = lazy(() => import("@/pages/PlanPage"))
const CuotasPage = lazy(() => import("@/pages/CuotasPage"))

const navigation = [
  { path: "/", label: "Resumen", icon: LayoutDashboard },
  { path: "/bandeja", label: "Bandeja de gestión", icon: Inbox },
  { path: "/cuotas", label: "Cuotas y calendario", icon: CalendarDays },
  { path: "/plan", label: "Plan de cobranza", icon: ClipboardList },
  { path: "/nuevas", label: "Nuevas predicciones", icon: FileUp },
  { path: "/agente", label: "Agente", icon: Bot },
  { path: "/rendimiento", label: "Rendimiento", icon: ChartNoAxesCombined },
  { path: "/impacto", label: "Impacto", icon: Coins },
]

export default function App() {
  const { data: health } = useQuery({ queryKey: ["health"], queryFn: ({ signal }) => api.health(signal) })
  const { pathname } = useLocation()
  const isDetail = pathname.startsWith("/contratos/")
  const batch = useQuery({ queryKey: ["predict-info"], queryFn: ({ signal }) => api.predictInfo(signal) })
  const client = useQueryClient()
  const reset = useMutation({ mutationFn: api.resetBatch, onSuccess: () => client.invalidateQueries() })
  const section = isDetail ? "Contrato" : navigation.find((item) => item.path === pathname)?.label

  return (
    <div className="min-h-screen md:grid md:grid-cols-[230px_minmax(0,1fr)]">
      <aside className="flex flex-col gap-5 bg-sidebar px-4 py-5 text-white md:sticky md:top-0 md:h-screen md:gap-10 md:p-5">
        <div className="flex items-center gap-3">
          <span className="grid size-10 shrink-0 place-items-center rounded-xl bg-blue-600">
            <Layers3 className="size-5" aria-hidden />
          </span>
          <div>
            <p className="text-sm font-bold">Millennium</p>
            <p className="text-xs text-blue-200">Copilot</p>
          </div>
        </div>
        <nav aria-label="Navegación principal">
          <p className="mb-2 hidden px-3 text-[10px] font-semibold tracking-widest text-slate-400 uppercase md:block">Inteligencia de riesgo</p>
          <div className="flex flex-wrap gap-1 md:flex-col">
            {navigation.map(({ path, label, icon: Icon }) => (
              <NavLink
                key={path}
                to={path}
                end
                className={({ isActive }) => cn(
                  "flex items-center gap-2.5 rounded-lg px-3 py-2.5 text-sm font-medium text-slate-300 hover:bg-white/10 hover:text-white",
                  (isActive || (path === "/bandeja" && isDetail)) && "bg-blue-500/20 text-blue-100",
                )}
              >
                <Icon className="size-4" aria-hidden /> {label}
              </NavLink>
            ))}
          </div>
        </nav>
        <div className="mt-auto hidden items-start gap-2.5 rounded-lg border border-white/10 p-3 text-xs text-slate-300 md:flex">
          <ShieldCheck className="size-4 shrink-0 text-blue-300" aria-hidden />
          <p><strong className="block text-white">Control humano</strong> Las acciones se revisan antes de ejecutarse.</p>
        </div>
      </aside>

      <div className="min-w-0">
        <header className="flex flex-wrap items-center justify-between gap-2 border-b border-border bg-card px-4 py-3.5 sm:px-8">
          <div className="flex items-center gap-2 text-sm text-muted-foreground">
            <Activity className="size-4 text-primary" aria-hidden />
            <span>Alertas tempranas</span>
            <span aria-hidden>/</span>
            <strong className="text-foreground">{section}</strong>
          </div>
          {health && (
            <span className="inline-flex items-center gap-1.5 rounded-full bg-amber-50 px-2.5 py-1 text-xs font-semibold text-amber-900">
              <span className="size-1.5 rounded-full bg-amber-500" aria-hidden />
              {health.millennium_mode === "http" ? "Datos reales · Uso interno" : "Demostración · datos sintéticos"}
            </span>
          )}
        </header>
        {batch.data?.active_batch && (
          <div className="flex flex-wrap items-center justify-between gap-2 border-b border-blue-300 bg-blue-100 px-4 py-2.5 text-sm text-blue-950 sm:px-8" role="status">
            <span><strong>Estás viendo una cartera cargada</strong> (corte {batch.data.active_cutoff}). La cartera original y su CSV no cambiaron.</span>
            <button type="button" className="rounded-md bg-white px-3 py-1 font-semibold shadow-xs disabled:opacity-50" disabled={reset.isPending} onClick={() => reset.mutate()}>Volver a la original</button>
          </div>
        )}
        <main className="mx-auto w-full max-w-[1440px] px-4 py-6 sm:px-8 sm:py-8" id="main">
          <Suspense fallback={<LoadingState />}>
            <Routes>
              <Route path="/" element={<OverviewPage />} />
              <Route path="/bandeja" element={<RiskQueuePage />} />
              <Route path="/cuotas" element={<CuotasPage />} />
              <Route path="/plan" element={<PlanPage />} />
              <Route path="/nuevas" element={<PredictPage />} />
              <Route path="/agente" element={<AgentPage />} />
              <Route path="/impacto" element={<ImpactPage />} />
              <Route path="/contratos/:id" element={<ContractPage />} />
              <Route path="/rendimiento" element={<MetricsPage />} />
              <Route path="*" element={<Navigate to="/" replace />} />
            </Routes>
          </Suspense>
        </main>
      </div>
    </div>
  )
}
