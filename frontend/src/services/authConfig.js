import { Amplify } from "aws-amplify";
import { fetchAuthSession, signIn, signOut } from "aws-amplify/auth";

export const AUTH_MODE = import.meta.env.VITE_AUTH_MODE || "local";

export function configureAmplifyAuth() {
  const poolId = import.meta.env.VITE_COGNITO_USER_POOL_ID;
  const clientId = import.meta.env.VITE_COGNITO_CLIENT_ID;
  if (AUTH_MODE === "cognito" && poolId && clientId) {
    Amplify.configure({
      Auth: {
        Cognito: {
          userPoolId: poolId,
          userPoolClientId: clientId,
        },
      },
    });
  }
}

export async function signInCognito(username, password) {
  await signIn({ username, password });
  const sess = await fetchAuthSession();
  const idToken = sess.tokens?.idToken;
  const payload = idToken?.payload || {};
  const groups = payload["cognito:groups"] || ["Coordinator"];
  return {
    sub: payload.sub || username,
    email: payload.email || username,
    tenantId: payload["custom:tenantId"] || "tenant-delhi",
    role: Array.isArray(groups) ? groups[0] : "Coordinator",
    volunteerId: payload["custom:volunteerId"] || null,
    jwtToken: idToken?.toString(),
    mode: "cognito",
  };
}

export async function signOutCognito() {
  if (AUTH_MODE === "cognito") {
    await signOut();
  }
}
