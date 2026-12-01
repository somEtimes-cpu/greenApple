"use client";

import { useEffect, useRef } from "react";
import { useAuth } from "../../auth-provider";
import { AuthView } from "../../auth-view";
import {
  OAUTH_CALLBACK_PATH,
  readOAuthCallback,
  type OAuthCallback,
} from "../../../lib/auth/oauth";

/** Supabase returns here from Google. The sign-in screen shows progress, errors and the TOTP step. */
export function OAuthCallbackView() {
  const { state, completeOAuth } = useAuth();
  const callback = useRef<OAuthCallback | null>(null);
  const completed = useRef(false);
  useEffect(() => {
    if (callback.current) return;
    callback.current = readOAuthCallback(window.location.href);
    // The one-time code leaves the address bar and history before it is used.
    window.history.replaceState(null, "", OAUTH_CALLBACK_PATH);
  }, []);
  useEffect(() => {
    // Wait for the session to start, so the exchange runs as an explicit sign-in.
    if (completed.current || !callback.current || state.tag === "initializing") return;
    completed.current = true;
    void completeOAuth(callback.current);
  }, [completeOAuth, state.tag]);
  return <AuthView route="login" />;
}
