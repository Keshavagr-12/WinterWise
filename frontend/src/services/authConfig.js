import { Amplify } from "aws-amplify";
import {
  confirmResetPassword,
  confirmSignUp,
  fetchAuthSession,
  resetPassword,
  signIn,
  signOut,
  signUp,
} from "aws-amplify/auth";

export const AUTH_MODE =
  import.meta.env.VITE_AUTH_MODE ||
  (import.meta.env.VITE_COGNITO_USER_POOL_ID ? "cognito" : "local");

export function configureAmplifyAuth() {
  const poolId = import.meta.env.VITE_COGNITO_USER_POOL_ID;
  const clientId = import.meta.env.VITE_COGNITO_CLIENT_ID;
  if (poolId && clientId) {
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
  const res = await signIn({ username, password });
  if (!res.isSignedIn && res.nextStep) {
    const err = new Error(`Additional verification step required: ${res.nextStep.signInStep}`);
    err.nextStep = res.nextStep;
    throw err;
  }
  const sess = await fetchAuthSession();
  const idToken = sess.tokens?.idToken;
  const payload = idToken?.payload || {};
  const groups = payload["cognito:groups"] || [];
  if (!payload["custom:tenantId"]) {
    throw new Error("Account is missing verified custom:tenantId organization claim");
  }
  return {
    sub: payload.sub || username,
    email: payload.email || username,
    tenantId: payload["custom:tenantId"],
    role: Array.isArray(groups) && groups.length ? groups[0] : "READ_ONLY_VIEWER",
    volunteerId: payload["custom:volunteerId"] || null,
    jwtToken: idToken?.toString(),
    mode: "cognito",
  };
}

export async function registerCognito(email, password, tenantId, volunteerId = "") {
  const userAttributes = { email, "custom:tenantId": tenantId };
  if (volunteerId) {
    userAttributes["custom:volunteerId"] = volunteerId;
  }
  return signUp({
    username: email,
    password,
    options: { userAttributes },
  });
}

export async function confirmCognitoSignUp(email, code) {
  return confirmSignUp({ username: email, confirmationCode: code });
}

export async function requestCognitoPasswordReset(email) {
  return resetPassword({ username: email });
}

export async function completeCognitoPasswordReset(email, code, newPassword) {
  return confirmResetPassword({ username: email, confirmationCode: code, newPassword });
}

export async function signOutCognito() {
  if (AUTH_MODE === "cognito") {
    await signOut({ global: true });
  }
}
