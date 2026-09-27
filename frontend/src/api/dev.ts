import { apiRequest } from "./client";
import type { DevIdentities } from "../types/api";

export function getDevIdentities(): Promise<DevIdentities> {
  return apiRequest<DevIdentities>("/dev/identities");
}
