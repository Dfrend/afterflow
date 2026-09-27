import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { getDevIdentities } from "../api/dev";
import {
  cancelConfirmation,
  confirmConfirmation,
  getConfirmation,
} from "../api/confirmations";
import {
  createConversation,
  getConversation,
  getConversationMessages,
  getConversations,
  getPendingConfirmation,
  postConversationMessage,
} from "../api/conversations";
import {
  createAfterSalesCase,
  getAfterSalesCase,
  getAfterSalesCases,
} from "../api/after-sales";
import { getOrder, getOrders } from "../api/orders";
import {
  approveManualWarranty,
  approveSupportWarranty,
  acceptSupportHandoff,
  closeSupportHandoff,
  getSupportHandoff,
  getSupportHandoffs,
  getSupportHandoffMessages,
  postSupportHumanMessage,
  rejectManualWarranty,
  rejectSupportWarranty,
} from "../api/support";
import { ApiError } from "../api/client";
import type {
  ConversationRead,
  ConfirmationExecutionRead,
  ConfirmationRead,
  CloseHandoffRequest,
  CreateAfterSalesCaseRequest,
  HandoffDetailRead,
  ManualWarrantyApproveRequest,
  ManualWarrantyRejectRequest,
  MessageRead,
  SupportHandoffSummary,
  WarrantyApproveRequest,
  WarrantyRejectRequest,
} from "../types/api";

const HANDOFF_POLL_INTERVAL_MS = 3_000;

export const conversationQueryKeys = {
  list: (userId: number | null) => ["conversations", userId, "list"] as const,
  detail: (userId: number | null, conversationId: number | null) =>
    ["conversations", userId, "detail", conversationId] as const,
  messages: (userId: number | null, conversationId: number | null) =>
    ["conversations", userId, "messages", conversationId] as const,
  pendingConfirmation: (userId: number | null, conversationId: number | null) =>
    ["conversations", userId, "pending-confirmation", conversationId] as const,
};

export const confirmationQueryKeys = {
  detail: (userId: number | null, confirmationId: number | null) =>
    ["confirmations", userId, "detail", confirmationId] as const,
};

function mergeMessages(current: MessageRead[] | undefined, incoming: MessageRead[]) {
  const messages = new Map((current ?? []).map((message) => [message.id, message]));
  for (const message of incoming) messages.set(message.id, message);
  return [...messages.values()].sort((a, b) => a.sequence_no - b.sequence_no);
}

async function refreshConversationAfterConfirmation(
  queryClient: ReturnType<typeof useQueryClient>,
  userId: number | null,
  conversationId: number,
  includeAfterSales: boolean,
) {
  const refreshes = [
    queryClient.invalidateQueries({
      queryKey: conversationQueryKeys.detail(userId, conversationId),
    }),
    queryClient.invalidateQueries({
      queryKey: conversationQueryKeys.pendingConfirmation(userId, conversationId),
    }),
    queryClient.invalidateQueries({
      queryKey: conversationQueryKeys.messages(userId, conversationId),
    }),
  ];
  if (includeAfterSales && userId !== null) {
    refreshes.push(
      queryClient.fetchQuery({
        queryKey: ["after-sales", userId],
        queryFn: getAfterSalesCases,
        staleTime: 0,
      }),
    );
  }
  await Promise.allSettled(refreshes);
}

export function useDevIdentities() {
  return useQuery({
    queryKey: ["dev", "identities"],
    queryFn: getDevIdentities,
    staleTime: 60_000,
  });
}

export function useUserOrders(userId: number | null, enabled: boolean) {
  return useQuery({
    queryKey: ["orders", userId],
    queryFn: getOrders,
    enabled: enabled && userId !== null,
  });
}

export function useOrder(
  userId: number | null,
  orderId: number | null,
  enabled: boolean,
) {
  return useQuery({
    queryKey: ["orders", userId, "detail", orderId],
    queryFn: () => getOrder(orderId!),
    enabled: enabled && userId !== null && orderId !== null,
  });
}

export function useAfterSalesCases(userId: number | null, enabled: boolean) {
  return useQuery({
    queryKey: ["after-sales", userId],
    queryFn: getAfterSalesCases,
    enabled: enabled && userId !== null,
  });
}

export function useAfterSalesCase(
  userId: number | null,
  caseId: number | null,
  enabled: boolean,
) {
  return useQuery({
    queryKey: ["after-sales", userId, "detail", caseId],
    queryFn: () => getAfterSalesCase(caseId!),
    enabled: enabled && userId !== null && caseId !== null,
  });
}

export function useCreateAfterSalesCase(userId: number | null) {
  const queryClient = useQueryClient();

  return useMutation({
    mutationKey: ["after-sales", userId, "create"],
    mutationFn: (request: CreateAfterSalesCaseRequest) =>
      createAfterSalesCase(request),
    onSuccess: async () => {
      if (userId === null) return;
      await Promise.all([
        queryClient.invalidateQueries({ queryKey: ["after-sales", userId] }),
        queryClient.invalidateQueries({ queryKey: ["orders", userId] }),
      ]);
    },
  });
}

export const supportHandoffQueryKeys = {
  queue: (supportAgentId: number | null) => ["support", "handoffs", supportAgentId] as const,
  detail: (supportAgentId: number | null, ticketId: number | null) =>
    ["support", "handoffs", supportAgentId, "detail", ticketId] as const,
  messages: (supportAgentId: number | null, ticketId: number | null) =>
    ["support", "handoffs", supportAgentId, "messages", ticketId] as const,
};

function lostSupportAccess(error: unknown) {
  return error instanceof ApiError && [401, 403, 404].includes(error.status);
}

export function useSupportHandoffs(supportAgentId: number | null, enabled: boolean) {
  return useQuery({
    queryKey: supportHandoffQueryKeys.queue(supportAgentId),
    queryFn: getSupportHandoffs,
    enabled: enabled && supportAgentId !== null,
  });
}

export function useSupportHandoff(
  supportAgentId: number | null,
  ticketId: number | null,
  enabled: boolean,
) {
  return useQuery({
    queryKey: supportHandoffQueryKeys.detail(supportAgentId, ticketId),
    queryFn: ({ signal }) => getSupportHandoff(ticketId!, signal),
    enabled: (query) => enabled && supportAgentId !== null && ticketId !== null &&
      !lostSupportAccess(query.state.error),
    retry: false,
    refetchInterval: (query) => {
      if (lostSupportAccess(query.state.error)) return false;
      const detail = query.state.data;
      return detail?.status === "PROCESSING" && detail.conversation_status === "HUMAN_ACTIVE"
        ? HANDOFF_POLL_INTERVAL_MS
        : false;
    },
  });
}

export function useSupportHandoffMessages(
  supportAgentId: number | null,
  ticketId: number | null,
  enabled: boolean,
) {
  return useQuery({
    queryKey: supportHandoffQueryKeys.messages(supportAgentId, ticketId),
    queryFn: ({ signal }) => getSupportHandoffMessages(ticketId!, signal),
    enabled: (query) => enabled && supportAgentId !== null && ticketId !== null &&
      !lostSupportAccess(query.state.error),
    retry: false,
    refetchInterval: (query) => lostSupportAccess(query.state.error)
      ? false
      : enabled ? HANDOFF_POLL_INTERVAL_MS : false,
  });
}

export function useAcceptSupportHandoff(supportAgentId: number | null) {
  const queryClient = useQueryClient();

  return useMutation({
    mutationKey: ["support", "handoffs", supportAgentId, "accept"],
    mutationFn: (ticketId: number) => acceptSupportHandoff(ticketId),
    retry: false,
    onSuccess: async (detail: HandoffDetailRead) => {
      queryClient.setQueryData<SupportHandoffSummary[]>(
        supportHandoffQueryKeys.queue(supportAgentId),
        (current) => current?.map((handoff) =>
          handoff.ticket_id === detail.ticket_id ? { ...handoff, ...detail } : handoff,
        ),
      );
      queryClient.setQueryData(
        supportHandoffQueryKeys.detail(supportAgentId, detail.ticket_id),
        detail,
      );
      await Promise.all([
        queryClient.invalidateQueries({
          queryKey: supportHandoffQueryKeys.queue(supportAgentId),
        }),
        queryClient.invalidateQueries({
          queryKey: supportHandoffQueryKeys.detail(supportAgentId, detail.ticket_id),
        }),
      ]);
    },
  });
}

export function useSendSupportHumanMessage(
  supportAgentId: number | null,
  ticketId: number | null,
) {
  const queryClient = useQueryClient();

  return useMutation({
    mutationKey: ["support", "handoffs", supportAgentId, ticketId, "send-human-message"],
    mutationFn: (content: string) => {
      if (ticketId === null) throw new Error("Handoff is not ready");
      return postSupportHumanMessage(ticketId, content);
    },
    retry: false,
    onSuccess: async () => {
      if (ticketId === null) return;
      await Promise.all([
        queryClient.invalidateQueries({
          queryKey: supportHandoffQueryKeys.messages(supportAgentId, ticketId),
        }),
        queryClient.invalidateQueries({
          queryKey: supportHandoffQueryKeys.detail(supportAgentId, ticketId),
        }),
      ]);
    },
    onError: async () => {
      if (ticketId === null) return;
      await Promise.allSettled([
        queryClient.invalidateQueries({
          queryKey: supportHandoffQueryKeys.messages(supportAgentId, ticketId),
        }),
        queryClient.invalidateQueries({
          queryKey: supportHandoffQueryKeys.detail(supportAgentId, ticketId),
        }),
        queryClient.invalidateQueries({
          queryKey: supportHandoffQueryKeys.queue(supportAgentId),
        }),
      ]);
    },
  });
}

export function useSupportHandoffActions(
  supportAgentId: number | null,
  ticketId: number,
) {
  const queryClient = useQueryClient();
  const detailKey = supportHandoffQueryKeys.detail(supportAgentId, ticketId);
  const queueKey = supportHandoffQueryKeys.queue(supportAgentId);
  const messagesKey = supportHandoffQueryKeys.messages(supportAgentId, ticketId);

  const refreshQueries = async (includeMessages: boolean) => {
    const queries = [
      queryClient.invalidateQueries({ queryKey: detailKey }),
      queryClient.invalidateQueries({ queryKey: queueKey }),
    ];
    if (includeMessages) {
      queries.push(queryClient.invalidateQueries({ queryKey: messagesKey }));
    }
    await Promise.allSettled(queries);
  };
  const refresh = () => refreshQueries(true);
  const refreshState = () => refreshQueries(false);

  const approveManual = useMutation({
    mutationKey: ["support", "handoffs", supportAgentId, ticketId, "manual-warranty-approve"],
    mutationFn: (request: ManualWarrantyApproveRequest) => approveManualWarranty(ticketId, request),
    retry: false,
    onSuccess: () => refresh(),
    onError: () => refresh(),
  });
  const rejectManual = useMutation({
    mutationKey: ["support", "handoffs", supportAgentId, ticketId, "manual-warranty-reject"],
    mutationFn: (request: ManualWarrantyRejectRequest) => rejectManualWarranty(ticketId, request),
    retry: false,
    onSuccess: async (detail: HandoffDetailRead) => {
      queryClient.setQueryData(detailKey, detail);
      await refreshState();
    },
    onError: () => refreshState(),
  });
  const approveWarranty = useMutation({
    mutationKey: ["support", "handoffs", supportAgentId, ticketId, "warranty-approve"],
    mutationFn: (request: WarrantyApproveRequest) => approveSupportWarranty(ticketId, request),
    retry: false,
    onSuccess: () => refresh(),
    onError: () => refresh(),
  });
  const rejectWarranty = useMutation({
    mutationKey: ["support", "handoffs", supportAgentId, ticketId, "warranty-reject"],
    mutationFn: (request: WarrantyRejectRequest) => rejectSupportWarranty(ticketId, request),
    retry: false,
    onSuccess: () => refresh(),
    onError: () => refresh(),
  });
  const close = useMutation({
    mutationKey: ["support", "handoffs", supportAgentId, ticketId, "close"],
    mutationFn: (request: CloseHandoffRequest) => closeSupportHandoff(ticketId, request),
    retry: false,
    onSuccess: async (detail: HandoffDetailRead) => {
      queryClient.setQueryData(detailKey, detail);
      await refreshState();
    },
    onError: () => refreshState(),
  });

  return { approveManual, rejectManual, approveWarranty, rejectWarranty, close };
}

export function useConversations(userId: number | null, enabled: boolean) {
  return useQuery({
    queryKey: conversationQueryKeys.list(userId),
    queryFn: getConversations,
    enabled: enabled && userId !== null,
  });
}

export function useConversation(
  userId: number | null,
  conversationId: number | null,
  enabled: boolean,
  initialData?: ConversationRead,
) {
  return useQuery({
    queryKey: conversationQueryKeys.detail(userId, conversationId),
    queryFn: () => getConversation(conversationId!),
    enabled: enabled && userId !== null && conversationId !== null,
    initialData,
    refetchInterval: (query) => {
      const status = query.state.data?.status;
      return status === "HANDOFF_PENDING" || status === "HUMAN_ACTIVE"
        ? HANDOFF_POLL_INTERVAL_MS
        : false;
    },
  });
}

export function useConversationMessages(
  userId: number | null,
  conversationId: number | null,
  enabled: boolean,
  polling = false,
) {
  return useQuery({
    queryKey: conversationQueryKeys.messages(userId, conversationId),
    queryFn: () => getConversationMessages(conversationId!),
    enabled: enabled && userId !== null && conversationId !== null,
    refetchInterval: polling ? HANDOFF_POLL_INTERVAL_MS : false,
  });
}

export function usePendingConfirmation(
  userId: number | null,
  conversationId: number | null,
  enabled: boolean,
) {
  return useQuery({
    queryKey: conversationQueryKeys.pendingConfirmation(userId, conversationId),
    queryFn: () => getPendingConfirmation(conversationId!),
    enabled: enabled && userId !== null && conversationId !== null,
  });
}

export function useConfirmation(
  userId: number | null,
  confirmationId: number | null,
  enabled: boolean,
) {
  return useQuery({
    queryKey: confirmationQueryKeys.detail(userId, confirmationId),
    queryFn: () => getConfirmation(confirmationId!),
    enabled: enabled && userId !== null && confirmationId !== null,
  });
}

export interface ConfirmationActionVariables {
  confirmationId: number;
  conversationId: number;
}

export function useConfirmConfirmation(userId: number | null) {
  const queryClient = useQueryClient();
  return useMutation({
    mutationKey: ["confirmations", userId, "confirm"],
    mutationFn: ({ confirmationId }: ConfirmationActionVariables) =>
      confirmConfirmation(confirmationId),
    retry: false,
    onSuccess: async (result: ConfirmationExecutionRead) => {
      const { confirmation } = result;
      queryClient.setQueryData<ConfirmationRead>(
        confirmationQueryKeys.detail(userId, confirmation.id),
        confirmation,
      );
      queryClient.setQueryData<MessageRead[]>(
        conversationQueryKeys.messages(userId, confirmation.conversation_id),
        (current) => mergeMessages(current, result.output_messages),
      );
      await refreshConversationAfterConfirmation(
        queryClient,
        userId,
        confirmation.conversation_id,
        true,
      );
    },
    onError: async (_error, variables) => {
      await Promise.allSettled([
        refreshConversationAfterConfirmation(
          queryClient,
          userId,
          variables.conversationId,
          false,
        ),
        queryClient.fetchQuery({
          queryKey: confirmationQueryKeys.detail(userId, variables.confirmationId),
          queryFn: () => getConfirmation(variables.confirmationId),
          staleTime: 0,
        }),
      ]);
    },
  });
}

export function useCancelConfirmation(userId: number | null) {
  const queryClient = useQueryClient();
  return useMutation({
    mutationKey: ["confirmations", userId, "cancel"],
    mutationFn: ({ confirmationId }: ConfirmationActionVariables) =>
      cancelConfirmation(confirmationId),
    retry: false,
    onSuccess: async (confirmation: ConfirmationRead) => {
      queryClient.setQueryData<ConfirmationRead>(
        confirmationQueryKeys.detail(userId, confirmation.id),
        confirmation,
      );
      await refreshConversationAfterConfirmation(
        queryClient,
        userId,
        confirmation.conversation_id,
        false,
      );
    },
    onError: async (_error, variables) => {
      await Promise.allSettled([
        refreshConversationAfterConfirmation(
          queryClient,
          userId,
          variables.conversationId,
          false,
        ),
        queryClient.fetchQuery({
          queryKey: confirmationQueryKeys.detail(userId, variables.confirmationId),
          queryFn: () => getConfirmation(variables.confirmationId),
          staleTime: 0,
        }),
      ]);
    },
  });
}

export function useCreateConversation(userId: number | null) {
  const queryClient = useQueryClient();

  return useMutation({
    mutationKey: ["conversations", userId, "create"],
    mutationFn: createConversation,
    onSuccess: (created) => {
      const listKey = conversationQueryKeys.list(userId);
      const conversations = queryClient.getQueryData<ConversationRead[]>(listKey) ?? [];
      queryClient.setQueryData<ConversationRead[]>(
        listKey,
        [created, ...conversations.filter(({ id }) => id !== created.id)],
      );
      queryClient.setQueryData(
        conversationQueryKeys.detail(userId, created.id),
        created,
      );
    },
    onError: async () => {
      if (userId !== null) {
        await queryClient.invalidateQueries({
          queryKey: conversationQueryKeys.list(userId),
        });
      }
    },
  });
}

export function useSendConversationMessage(
  userId: number | null,
  conversationId: number | null,
) {
  const queryClient = useQueryClient();

  return useMutation({
    mutationKey: ["conversations", userId, conversationId, "send-message"],
    mutationFn: (content: string) => {
      if (conversationId === null) {
        throw new Error("Conversation is not ready");
      }
      return postConversationMessage(conversationId, content);
    },
    retry: false,
    onSuccess: async (interaction) => {
      if (userId === null || conversationId === null) return;
      const messagesKey = conversationQueryKeys.messages(userId, conversationId);
      queryClient.setQueryData<MessageRead[]>(messagesKey, (current) => {
        return mergeMessages(current, [
          interaction.user_message,
          ...interaction.output_messages,
        ]);
      });
      queryClient.setQueryData(
        conversationQueryKeys.pendingConfirmation(userId, conversationId),
        { confirmation: interaction.confirmation },
      );
      queryClient.setQueryData<ConversationRead>(
        conversationQueryKeys.detail(userId, conversationId),
        (current) => current
          ? { ...current, status: interaction.conversation_status }
          : current,
      );
      queryClient.setQueryData<ConversationRead[]>(
        conversationQueryKeys.list(userId),
        (current) => current?.map((conversation) =>
          conversation.id === conversationId
            ? { ...conversation, status: interaction.conversation_status }
            : conversation,
        ),
      );
      await Promise.all([
        queryClient.invalidateQueries({
          queryKey: conversationQueryKeys.list(userId),
        }),
        queryClient.invalidateQueries({
          queryKey: conversationQueryKeys.detail(userId, conversationId),
        }),
        queryClient.invalidateQueries({
          queryKey: conversationQueryKeys.pendingConfirmation(userId, conversationId),
        }),
      ]);
    },
    onError: async () => {
      if (userId === null || conversationId === null) return;
      await Promise.allSettled([
        queryClient.refetchQueries({
          queryKey: conversationQueryKeys.list(userId),
        }),
        queryClient.refetchQueries({
          queryKey: conversationQueryKeys.detail(userId, conversationId),
        }),
        queryClient.refetchQueries({
          queryKey: conversationQueryKeys.messages(userId, conversationId),
        }),
        queryClient.refetchQueries({
          queryKey: conversationQueryKeys.pendingConfirmation(userId, conversationId),
        }),
      ]);
    },
  });
}
