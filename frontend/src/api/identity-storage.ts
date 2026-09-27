export type IdentityKind = "user" | "support";

export interface StoredIdentities {
  userId: number | null;
  supportAgentId: number | null;
}

const USER_ID_KEY = "afterflow.userId";
const SUPPORT_AGENT_ID_KEY = "afterflow.supportAgentId";

function readId(key: string): number | null {
  if (typeof window === "undefined") return null;
  const value = window.sessionStorage.getItem(key);
  if (!value) return null;

  const id = Number(value);
  return Number.isSafeInteger(id) && id > 0 ? id : null;
}

export function readStoredIdentities(): StoredIdentities {
  return {
    userId: readId(USER_ID_KEY),
    supportAgentId: readId(SUPPORT_AGENT_ID_KEY),
  };
}

export function writeStoredIdentities(identities: StoredIdentities): void {
  if (typeof window === "undefined") return;

  if (identities.userId === null) {
    window.sessionStorage.removeItem(USER_ID_KEY);
  } else {
    window.sessionStorage.setItem(USER_ID_KEY, String(identities.userId));
  }

  if (identities.supportAgentId === null) {
    window.sessionStorage.removeItem(SUPPORT_AGENT_ID_KEY);
  } else {
    window.sessionStorage.setItem(
      SUPPORT_AGENT_ID_KEY,
      String(identities.supportAgentId),
    );
  }
}

export function readStoredIdentity(kind: IdentityKind): number | null {
  return kind === "user"
    ? readId(USER_ID_KEY)
    : readId(SUPPORT_AGENT_ID_KEY);
}
