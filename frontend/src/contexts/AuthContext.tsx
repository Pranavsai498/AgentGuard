import type { Session } from "@supabase/supabase-js";
import {
  createContext,
  useCallback,
  useContext,
  useEffect,
  useRef,
  useState,
  type ReactNode,
} from "react";
import {
  ApiClientError,
  bootstrapCustomerWorkspace,
  createOrganization,
  fetchMe,
  recordLoginEvent,
  updateUserLanguage,
} from "../api/client";
import { normalizeLanguageCode, setAppLanguage, type SupportedLanguageCode } from "../i18n";
import { clearSwrCache } from "../lib/swrCache";
import { isSupabaseConfigured, supabase } from "../lib/supabase";
import type { MeResponse, MembershipSummary } from "../types/api";

interface AuthContextValue {
  configured: boolean;
  loading: boolean;
  session: Session | null;
  accessToken: string | null;
  profile: MeResponse | null;
  profileError: string | null;
  selectedOrg: MembershipSummary | null;
  setSelectedOrgId: (orgId: string) => void;
  signIn: (email: string, password: string) => Promise<void>;
  signUp: (email: string, password: string) => Promise<{ needsEmailConfirm: boolean }>;
  signOut: () => Promise<void>;
  refreshProfile: () => Promise<void>;
  createOrg: (name: string, slug: string) => Promise<void>;
  bootstrapCustomer: () => Promise<void>;
  updateLanguage: (code: SupportedLanguageCode) => Promise<void>;
}

const AuthContext = createContext<AuthContextValue | null>(null);

export function AuthProvider({ children }: { children: ReactNode }) {
  const [loading, setLoading] = useState(isSupabaseConfigured);
  const [session, setSession] = useState<Session | null>(null);
  const [profile, setProfile] = useState<MeResponse | null>(null);
  const [profileError, setProfileError] = useState<string | null>(null);
  const [selectedOrgId, setSelectedOrgId] = useState<string | null>(null);
  const recordedTokenRef = useRef<string | null>(null);
  const lastUserIdRef = useRef<string | null>(null);
  const profileReqIdRef = useRef(0);
  const langReqIdRef = useRef(0);
  const userPickedLangRef = useRef(false);

  const loadProfile = useCallback(
    async (token: string, preserveOnTransientError = false, hydrateLanguage = true) => {
      const reqId = ++profileReqIdRef.current;
      try {
        const me = await fetchMe(token);
        if (reqId !== profileReqIdRef.current) return;
        setProfile(me);
        setProfileError(null);
        // Do not clobber a freshly chosen guest/local language or TOKEN_REFRESHED state.
        if (hydrateLanguage && !userPickedLangRef.current && me.preferred_language) {
          void setAppLanguage(normalizeLanguageCode(me.preferred_language));
        }
        setSelectedOrgId((prev) => {
          if (prev && me.memberships.some((m) => m.org_id === prev)) {
            return prev;
          }
          return me.memberships[0]?.org_id ?? null;
        });
      } catch (err: unknown) {
        if (reqId !== profileReqIdRef.current) return;
        const isAuthFailure =
          err instanceof ApiClientError && (err.status === 401 || err.status === 403);
        if (!preserveOnTransientError || isAuthFailure) {
          setProfile(null);
        }
        setProfileError(
          err instanceof ApiClientError
            ? err.message
            : "Unable to load authenticated profile from backend.",
        );
      }
    },
    [],
  );

  useEffect(() => {
    if (!supabase) {
      setLoading(false);
      return;
    }

    let mounted = true;
    supabase.auth
      .getSession()
      .then(async ({ data }) => {
        if (!mounted) return;
        setSession(data.session);
        if (data.session?.access_token) {
          lastUserIdRef.current = data.session.user?.id ?? null;
          await loadProfile(data.session.access_token);
        }
        if (mounted) setLoading(false);
      })
      .catch(() => {
        if (!mounted) return;
        setLoading(false);
      });

    const { data: listener } = supabase.auth.onAuthStateChange((event, nextSession) => {
      if (!mounted) return;
      setSession(nextSession);
      if (!nextSession?.access_token) {
        profileReqIdRef.current += 1;
        setProfile(null);
        setProfileError(null);
        setSelectedOrgId(null);
        lastUserIdRef.current = null;
        clearSwrCache();
        recordedTokenRef.current = null;
        return;
      }
      const nextUid = nextSession.user?.id ?? null;
      if (lastUserIdRef.current && nextUid && lastUserIdRef.current !== nextUid) {
        clearSwrCache();
        setSelectedOrgId(null);
      }
      lastUserIdRef.current = nextUid;
      if (event === "SIGNED_IN" && recordedTokenRef.current !== nextSession.access_token) {
        recordedTokenRef.current = nextSession.access_token;
        void recordLoginEvent(nextSession.access_token).catch(() => {
          // Non-fatal in UI; backend logs any auth/DB issue cleanly.
        });
      }
      void loadProfile(
        nextSession.access_token,
        event === "TOKEN_REFRESHED",
        event !== "TOKEN_REFRESHED",
      );
    });

    return () => {
      mounted = false;
      listener.subscription.unsubscribe();
    };
  }, [loadProfile]);

  const signIn = useCallback(async (email: string, password: string) => {
    if (!supabase) {
      throw new Error("Supabase Auth is not configured in frontend/.env.");
    }
    const { error } = await supabase.auth.signInWithPassword({ email, password });
    if (error) throw new Error(error.message);
  }, []);

  const signUp = useCallback(async (email: string, password: string) => {
    if (!supabase) {
      throw new Error("Supabase Auth is not configured in frontend/.env.");
    }
    const configuredSiteUrl = (import.meta.env.VITE_SITE_URL as string | undefined)?.trim();
    const emailRedirectTo = configuredSiteUrl || window.location.origin;
    const { data, error } = await supabase.auth.signUp({
      email,
      password,
      options: { emailRedirectTo },
    });
    if (error) throw new Error(error.message);
    return { needsEmailConfirm: data.session === null };
  }, []);

  const signOut = useCallback(async () => {
    profileReqIdRef.current += 1;
    try {
      if (supabase) {
        await supabase.auth.signOut();
      }
    } catch {
      // Clear local session state even if network sign-out fails.
    } finally {
      setSession(null);
      setProfile(null);
      setProfileError(null);
      setSelectedOrgId(null);
      lastUserIdRef.current = null;
      userPickedLangRef.current = false;
      clearSwrCache();
      recordedTokenRef.current = null;
    }
  }, []);

  const refreshProfile = useCallback(async () => {
    if (session?.access_token) {
      await loadProfile(session.access_token);
    }
  }, [loadProfile, session]);

  const createOrg = useCallback(
    async (name: string, slug: string) => {
      if (!session?.access_token) {
        throw new Error("Please sign in first.");
      }
      const org = await createOrganization(session.access_token, name, slug);
      await loadProfile(session.access_token);
      setSelectedOrgId(org.id);
    },
    [loadProfile, session],
  );

  const bootstrapCustomer = useCallback(async () => {
    if (!session?.access_token) {
      throw new Error("Please sign in first.");
    }
    const me = await bootstrapCustomerWorkspace(session.access_token);
    setProfile(me);
    setProfileError(null);
    if (!userPickedLangRef.current && me.preferred_language) {
      void setAppLanguage(normalizeLanguageCode(me.preferred_language));
    }
    if (me.memberships.length > 0) {
      setSelectedOrgId(me.memberships[0].org_id);
    }
  }, [session]);

  const updateLanguage = useCallback(
    async (code: SupportedLanguageCode) => {
      const normalized = normalizeLanguageCode(code);
      userPickedLangRef.current = true;
      if (!session?.access_token) return;
      const reqId = ++langReqIdRef.current;
      const res = await updateUserLanguage(session.access_token, normalized);
      if (reqId !== langReqIdRef.current) return;
      setProfile((prev) =>
        prev ? { ...prev, preferred_language: res.preferred_language } : prev,
      );
    },
    [session],
  );

  const selectedOrg =
    profile?.memberships.find((m) => m.org_id === selectedOrgId) ??
    profile?.memberships[0] ??
    null;

  return (
    <AuthContext.Provider
      value={{
        configured: isSupabaseConfigured,
        loading,
        session,
        accessToken: session?.access_token ?? null,
        profile,
        profileError,
        selectedOrg,
        setSelectedOrgId,
        signIn,
        signUp,
        signOut,
        refreshProfile,
        createOrg,
        bootstrapCustomer,
        updateLanguage,
      }}
    >
      {children}
    </AuthContext.Provider>
  );
}

// eslint-disable-next-line react-refresh/only-export-components
export function useAuth(): AuthContextValue {
  const ctx = useContext(AuthContext);
  if (!ctx) {
    throw new Error("useAuth must be used inside AuthProvider.");
  }
  return ctx;
}
