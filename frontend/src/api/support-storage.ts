const OWNED_HANDOFFS_KEY_PREFIX = "afterflow.supportAgent.";

function storageKey(supportAgentId: number) {
  return `${OWNED_HANDOFFS_KEY_PREFIX}${supportAgentId}.ownedHandoffs`;
}

export function readKnownOwnedHandoffs(supportAgentId: number | null): number[] {
  if (supportAgentId === null || typeof window === "undefined") return [];
  try {
    const value: unknown = JSON.parse(window.sessionStorage.getItem(storageKey(supportAgentId)) ?? "[]");
    return Array.isArray(value)
      ? [...new Set(value.filter((id): id is number => Number.isSafeInteger(id) && id > 0))]
      : [];
  } catch {
    return [];
  }
}

export function rememberOwnedHandoff(supportAgentId: number, ticketId: number): number[] {
  const ids = [...new Set([...readKnownOwnedHandoffs(supportAgentId), ticketId])].slice(-100);
  if (typeof window !== "undefined") {
    try {
      window.sessionStorage.setItem(storageKey(supportAgentId), JSON.stringify(ids));
    } catch {
      // If storage is unavailable, the server queue and current detail still work normally.
    }
  }
  return ids;
}
