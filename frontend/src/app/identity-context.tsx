import {
  createContext,
  useContext,
  useMemo,
  useState,
  type PropsWithChildren,
} from "react";
import {
  readStoredIdentities,
  writeStoredIdentities,
  type StoredIdentities,
} from "../api/identity-storage";

interface IdentityContextValue extends StoredIdentities {
  setUserId: (id: number | null) => void;
  setSupportAgentId: (id: number | null) => void;
}

const IdentityContext = createContext<IdentityContextValue | null>(null);

export function IdentityProvider({ children }: PropsWithChildren) {
  const [identities, setIdentities] = useState(readStoredIdentities);

  const value = useMemo<IdentityContextValue>(
    () => ({
      ...identities,
      setUserId: (userId) => {
        const next = { ...identities, userId };
        writeStoredIdentities(next);
        setIdentities(next);
      },
      setSupportAgentId: (supportAgentId) => {
        const next = { ...identities, supportAgentId };
        writeStoredIdentities(next);
        setIdentities(next);
      },
    }),
    [identities],
  );

  return <IdentityContext.Provider value={value}>{children}</IdentityContext.Provider>;
}

export function useIdentity(): IdentityContextValue {
  const context = useContext(IdentityContext);
  if (!context) {
    throw new Error("useIdentity must be used inside IdentityProvider");
  }
  return context;
}
