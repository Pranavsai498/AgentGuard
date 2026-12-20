import { createClient, type SupabaseClient } from "@supabase/supabase-js";

const rawUrl = import.meta.env.VITE_SUPABASE_URL;
const rawAnonKey = import.meta.env.VITE_SUPABASE_ANON_KEY;

function isConfiguredValue(value: unknown, placeholder: string): value is string {
  return (
    typeof value === "string" &&
    value.trim().length > 0 &&
    !value.includes(placeholder)
  );
}

export const isSupabaseConfigured =
  isConfiguredValue(rawUrl, "your-project-ref") &&
  isConfiguredValue(rawAnonKey, "your-supabase-anon-key") &&
  (rawUrl.startsWith("https://") || rawUrl.startsWith("http://"));

export const supabase: SupabaseClient | null = isSupabaseConfigured
  ? createClient(rawUrl.trim(), rawAnonKey.trim(), {
      auth: {
        persistSession: true,
        autoRefreshToken: true,
        detectSessionInUrl: true,
      },
    })
  : null;
