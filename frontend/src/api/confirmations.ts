import { apiRequest } from "./client";
import type {
  ConfirmationExecutionRead,
  ConfirmationRead,
} from "../types/api";

export function getConfirmation(confirmationId: number): Promise<ConfirmationRead> {
  return apiRequest<ConfirmationRead>(`/confirmations/${confirmationId}`, {
    identity: "user",
  });
}

export function confirmConfirmation(
  confirmationId: number,
): Promise<ConfirmationExecutionRead> {
  return apiRequest<ConfirmationExecutionRead>(
    `/confirmations/${confirmationId}/confirm`,
    { method: "POST", identity: "user" },
  );
}

export function cancelConfirmation(
  confirmationId: number,
): Promise<ConfirmationRead> {
  return apiRequest<ConfirmationRead>(
    `/confirmations/${confirmationId}/cancel`,
    { method: "POST", identity: "user" },
  );
}
