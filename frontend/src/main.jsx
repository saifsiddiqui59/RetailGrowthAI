import React from 'react'
import { createRoot } from 'react-dom/client'
import { BrowserRouter } from 'react-router-dom'
import App from './App.jsx'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { installOtelPropagation } from './lib/otel-propagation.mjs'

installOtelPropagation(import.meta.env?.VITE_CAMPAIGN_API_BASE_URL)

const queryClient = new QueryClient({ defaultOptions: { queries: { retry: false, refetchOnWindowFocus: false, gcTime: 0 } } })
import './shadcn.css'
import './styles.css'
import './retail-terminal-theme.css'
// Loaded last: the 2026 design system (tokens, buttons, motion, mobile).
import './rg-design-system.css'

createRoot(document.getElementById('root')).render(
  <React.StrictMode>
    <QueryClientProvider client={queryClient}>
      <BrowserRouter>
        <App />
      </BrowserRouter>
    </QueryClientProvider>
  </React.StrictMode>,
)
