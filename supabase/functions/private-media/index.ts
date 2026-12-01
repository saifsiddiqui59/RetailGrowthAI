// Supabase Edge Function entry. Deployed with --no-verify-jwt because the
// handler verifies the caller's live session itself on every request.
import { createHandler } from './handler.mjs'

Deno.serve(createHandler({env: Deno.env}))
