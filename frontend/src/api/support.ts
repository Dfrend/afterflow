import { apiRequest } from "./client";
import type {
  CloseHandoffRequest,
  HandoffDetailRead,
  HumanWarrantyDecisionRead,
  ManualWarrantyApproveRequest,
  ManualWarrantyRejectRequest,
  MessageRead,
  SupportHandoffSummary,
  WarrantyApproveRequest,
  WarrantyRejectRequest,
} from "../types/api";

export function getSupportHandoffs(): Promise<SupportHandoffSummary[]> {
  return apiRequest<SupportHandoffSummary[]>("/support/handoffs", {
    identity: "support",
  });
}

export function getSupportHandoff(ticketId: number, signal?: AbortSignal): Promise<HandoffDetailRead> {
  return apiRequest<HandoffDetailRead>(`/support/handoffs/${ticketId}`, {
    identity: "support",
    signal,
  });
}

export function getSupportHandoffMessages(
  ticketId: number,
  signal?: AbortSignal,
): Promise<MessageRead[]> {
  return apiRequest<MessageRead[]>(`/support/handoffs/${ticketId}/messages`, {
    identity: "support",
    signal,
  });
}

export function acceptSupportHandoff(ticketId: number): Promise<HandoffDetailRead> {
  return apiRequest<HandoffDetailRead>(`/support/handoffs/${ticketId}/accept`, {
    method: "POST",
    identity: "support",
  });
}

export function postSupportHumanMessage(
  ticketId: number,
  content: string,
): Promise<MessageRead> {
  return apiRequest<MessageRead>(`/support/handoffs/${ticketId}/messages`, {
    method: "POST",
    identity: "support",
    body: { content },
  });
}

export function approveSupportWarranty(
  ticketId: number,
  request: WarrantyApproveRequest,
): Promise<HumanWarrantyDecisionRead> {
  return apiRequest<HumanWarrantyDecisionRead>(`/support/handoffs/${ticketId}/warranty/approve`, {
    method: "POST",
    identity: "support",
    body: request,
  });
}

export function rejectSupportWarranty(
  ticketId: number,
  request: WarrantyRejectRequest,
): Promise<HumanWarrantyDecisionRead> {
  return apiRequest<HumanWarrantyDecisionRead>(`/support/handoffs/${ticketId}/warranty/reject`, {
    method: "POST",
    identity: "support",
    body: request,
  });
}

export function approveManualWarranty(
  ticketId: number,
  request: ManualWarrantyApproveRequest,
): Promise<HumanWarrantyDecisionRead> {
  return apiRequest<HumanWarrantyDecisionRead>(`/support/handoffs/${ticketId}/manual-warranty/approve`, {
    method: "POST",
    identity: "support",
    body: request,
  });
}

export function rejectManualWarranty(
  ticketId: number,
  request: ManualWarrantyRejectRequest,
): Promise<HandoffDetailRead> {
  return apiRequest<HandoffDetailRead>(`/support/handoffs/${ticketId}/manual-warranty/reject`, {
    method: "POST",
    identity: "support",
    body: request,
  });
}

export function closeSupportHandoff(
  ticketId: number,
  request: CloseHandoffRequest,
): Promise<HandoffDetailRead> {
  return apiRequest<HandoffDetailRead>(`/support/handoffs/${ticketId}/close`, {
    method: "POST",
    identity: "support",
    body: request,
  });
}
