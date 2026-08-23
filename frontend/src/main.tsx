import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { StrictMode } from 'react'
import { createRoot } from 'react-dom/client'
import { createBrowserRouter, RouterProvider } from 'react-router'
import Layout from './Layout'
import { AuthProvider, RequireAuth } from './auth'
import './index.css'
import Connections from './pages/Connections'
import Harnesses from './pages/Harnesses'
import HarnessEditor from './pages/HarnessEditor'
import HarnessRuns from './pages/HarnessRuns'
import Login from './pages/Login'
import NotFound from './pages/NotFound'
import RunTimeline from './pages/RunTimeline'
import Runs from './pages/Runs'

const router = createBrowserRouter([
  { path: '/login', element: <Login /> },
  {
    element: (
      <RequireAuth>
        <Layout />
      </RequireAuth>
    ),
    children: [
      { path: '/', element: <Harnesses /> },
      { path: '/harnesses/new', element: <HarnessEditor /> },
      { path: '/harnesses/:harnessId', element: <HarnessRuns /> },
      { path: '/harnesses/:harnessId/edit', element: <HarnessEditor /> },
      { path: '/harnesses/:harnessId/runs/:runId', element: <RunTimeline /> },
      { path: '/runs', element: <Runs /> },
      { path: '/runs/:runId', element: <RunTimeline /> },
      { path: '/settings/connections', element: <Connections /> },
      { path: '*', element: <NotFound /> },
    ],
  },
])

// A run's timeline is polled, so stale data is expected and refetching on every window focus would
// only add noise. Retrying is left off: a 404 or a 409 from the API is an answer, not a blip.
const queryClient = new QueryClient({
  defaultOptions: { queries: { retry: false, refetchOnWindowFocus: false } },
})

createRoot(document.getElementById('root')!).render(
  <StrictMode>
    <AuthProvider>
      <QueryClientProvider client={queryClient}>
        <RouterProvider router={router} />
      </QueryClientProvider>
    </AuthProvider>
  </StrictMode>,
)
