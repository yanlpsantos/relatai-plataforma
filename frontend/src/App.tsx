import { lazy, Suspense, useLayoutEffect } from 'react'
import { Navigate, Route, Routes, useLocation } from 'react-router'

import { AppShell } from '@/components/layout/AppShell'
import { FullPageSpinner } from '@/components/ui/spinner'
import { AccountPage } from '@/features/account/AccountPage'
import { ForgotPasswordPage } from '@/features/auth/ForgotPasswordPage'
import { LoginPage } from '@/features/auth/LoginPage'
import { RequireAuth } from '@/features/auth/RequireAuth'
import { ResetPasswordPage } from '@/features/auth/ResetPasswordPage'
import { SignupPage } from '@/features/auth/SignupPage'
import { VerifyEmailPage } from '@/features/auth/VerifyEmailPage'
import { CatalogPage } from '@/features/catalog/CatalogPage'
import { CatalogTablePage } from '@/features/catalog/CatalogTablePage'
import { StudyReviewPage } from '@/features/catalog/StudyReviewPage'
import { DashboardPage } from '@/features/dashboard/DashboardPage'
import { DataSourceFormPage } from '@/features/datasources/DataSourceFormPage'
import { DataSourcesPage } from '@/features/datasources/DataSourcesPage'
import { NewReportPage } from '@/features/editor/NewReportPage'
import { CategoriesPage } from '@/features/reports/CategoriesPage'
import { ReportsPage } from '@/features/reports/ReportsPage'
import { RunReportPage } from '@/features/reports/RunReportPage'
import { VersionsPage } from '@/features/reports/VersionsPage'
import { ScheduleFormPage } from '@/features/schedules/ScheduleFormPage'
import { SchedulesPage } from '@/features/schedules/SchedulesPage'
import { AcceptInvitationPage } from '@/features/users/AcceptInvitationPage'
import { UsersPage } from '@/features/users/UsersPage'
import { applyTheme, themeForPath } from '@/lib/theme'

// O editor (e a biblioteca de arrastar) só é baixado por quem abre o editor.
const EditorPage = lazy(() => import('@/features/editor/EditorPage').then((m) => ({ default: m.EditorPage })))

function Editor() {
  return (
    <Suspense fallback={<FullPageSpinner label="Abrindo o editor…" />}>
      <EditorPage />
    </Suspense>
  )
}

/** Troca claro/escuro ao entrar ou sair das telas de acesso (que abrem no escuro). */
function RouteTheme() {
  const { pathname } = useLocation()
  useLayoutEffect(() => applyTheme(themeForPath(pathname)), [pathname])
  return null
}

export function App() {
  return (
    <>
      <RouteTheme />
      <Routes>
        <Route path="/login" element={<LoginPage />} />
        <Route path="/cadastro" element={<SignupPage />} />
        <Route path="/verificar-email" element={<VerifyEmailPage />} />
        <Route path="/esqueci-senha" element={<ForgotPasswordPage />} />
        <Route path="/redefinir-senha" element={<ResetPasswordPage />} />
        <Route path="/convite" element={<AcceptInvitationPage />} />
        <Route element={<RequireAuth />}>
          {/* O editor ocupa a tela inteira (sem o menu lateral), com a própria barra. */}
          <Route path="/relatorios/novo/editor" element={<Editor />} />
          <Route path="/relatorios/:id/editar" element={<Editor />} />
          <Route element={<AppShell />}>
            <Route index element={<DashboardPage />} />
            <Route path="/conta" element={<AccountPage />} />
            <Route path="/usuarios" element={<UsersPage />} />
            <Route path="/agendamentos" element={<SchedulesPage />} />
            <Route path="/agendamentos/novo" element={<ScheduleFormPage />} />
            <Route path="/agendamentos/:id" element={<ScheduleFormPage />} />
            <Route path="/relatorios" element={<ReportsPage />} />
            <Route path="/relatorios/categorias" element={<CategoriesPage />} />
            <Route path="/relatorios/novo" element={<NewReportPage />} />
            <Route path="/relatorios/:id" element={<RunReportPage />} />
            <Route path="/relatorios/:id/versoes" element={<VersionsPage />} />
            <Route path="/fontes" element={<DataSourcesPage />} />
            <Route path="/fontes/nova" element={<DataSourceFormPage />} />
            <Route path="/fontes/:id" element={<DataSourceFormPage />} />
            <Route path="/fontes/:id/tabelas" element={<CatalogPage />} />
            <Route path="/fontes/:id/tabelas/:tableId" element={<CatalogTablePage />} />
            <Route path="/fontes/:id/sugestoes/:studyId" element={<StudyReviewPage />} />
          </Route>
        </Route>
        <Route path="*" element={<Navigate to="/" replace />} />
      </Routes>
    </>
  )
}
