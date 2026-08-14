import { createClient } from '@supabase/supabase-js'

// The publishable key is meant to reach the browser: it identifies the project, it does not grant
// anything. Authority comes from the user's access token, which the API verifies against Supabase's
// published JWKS. The secret key must never appear here.

const url = import.meta.env.VITE_SUPABASE_URL
const key = import.meta.env.VITE_SUPABASE_PUBLISHABLE_KEY

if (!url || !key) {
  throw new Error('VITE_SUPABASE_URL and VITE_SUPABASE_PUBLISHABLE_KEY must be set')
}

export const supabase = createClient(url, key)
