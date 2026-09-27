import { apiRequest } from "./client";
import type {
  ConversationInteractionRead,
  ConversationRead,
  MessageRead,
  PendingConfirmationRead,
} from "../types/api";

export function getConversations(): Promise<ConversationRead[]> {
  return apiRequest<ConversationRead[]>("/conversations", { identity: "user" });
}

export function getConversation(conversationId: number): Promise<ConversationRead> {
  return apiRequest<ConversationRead>(`/conversations/${conversationId}`, {
    identity: "user",
  });
}

export function createConversation(): Promise<ConversationRead> {
  return apiRequest<ConversationRead>("/conversations", {
    method: "POST",
    identity: "user",
    body: {},
  });
}

export function getConversationMessages(conversationId: number): Promise<MessageRead[]> {
  return apiRequest<MessageRead[]>(`/conversations/${conversationId}/messages`, {
    identity: "user",
  });
}

export function getPendingConfirmation(
  conversationId: number,
): Promise<PendingConfirmationRead> {
  return apiRequest<PendingConfirmationRead>(
    `/conversations/${conversationId}/pending-confirmation`,
    { identity: "user" },
  );
}

export function postConversationMessage(
  conversationId: number,
  content: string,
): Promise<ConversationInteractionRead> {
  return apiRequest<ConversationInteractionRead>(
    `/conversations/${conversationId}/messages`,
    {
      method: "POST",
      identity: "user",
      body: { content },
    },
  );
}
