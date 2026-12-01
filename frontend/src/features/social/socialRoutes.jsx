import { lazy } from 'react'
import { Route } from 'react-router-dom'

// Feature 6 social publishing routes. App.jsx mounts these only when the
// build sets VITE_PART2_SOCIAL_ENABLED='true'; the deployed DEV bundle does
// not, so these paths are not served and the SPA route list is unchanged.
const SocialWorkspace = lazy(() => import('./SocialWorkspace.jsx').then(m => ({ default: m.SocialWorkspace })))
const SocialOAuthCallback = lazy(() => import('./SocialOAuthCallback.jsx').then(m => ({ default: m.SocialOAuthCallback })))

export const SOCIAL_ROUTE_PATHS = ['/social', '/social/oauth/callback/:provider']

export function socialRoutes() {
  return [
    <Route key="social" path={SOCIAL_ROUTE_PATHS[0]} element={<SocialWorkspace />} />,
    <Route key="social-oauth" path={SOCIAL_ROUTE_PATHS[1]} element={<SocialOAuthCallback />} />,
  ]
}
