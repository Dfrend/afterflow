export interface DevIdentity {
  id: number;
  name: string;
}

export interface DevIdentities {
  users: DevIdentity[];
  support_agents: DevIdentity[];
}

export type ConversationStatus =
  | "AGENT_ACTIVE"
  | "HANDOFF_PENDING"
  | "HUMAN_ACTIVE"
  | "CLOSED";

export interface ConversationRead {
  id: number;
  user_id: number;
  status: ConversationStatus;
  created_at: string;
  updated_at: string;
  closed_at: string | null;
}

export type MessageSenderType = "USER" | "AGENT" | "HUMAN" | "SYSTEM";

export interface MessageRead {
  id: number;
  conversation_id: number;
  sender_type: MessageSenderType;
  content: string;
  sequence_no: number;
  created_at: string;
}

export type ConfirmationStatus = "PENDING" | "EXECUTED" | "CANCELLED" | "FAILED";

export interface ConfirmationRead {
  id: number;
  conversation_id: number;
  tool_name: string;
  arguments: Record<string, unknown>;
  summary: string;
  status: ConfirmationStatus;
  created_at: string;
  resolved_at: string | null;
}

export interface PendingConfirmationRead {
  confirmation: ConfirmationRead | null;
}

export interface ToolResultRead {
  success: boolean;
  data?: unknown;
  error?: {
    code: string;
    message: string;
  } | null;
}

export interface ConfirmationExecutionRead {
  confirmation: ConfirmationRead;
  output_messages: MessageRead[];
  tool_result: ToolResultRead;
}

export interface ConversationInteractionRead {
  user_message: MessageRead;
  output_messages: MessageRead[];
  conversation_status: ConversationStatus;
  confirmation: ConfirmationRead | null;
}

export type OrderStatus =
  | "PENDING_PAYMENT"
  | "PAID"
  | "SHIPPED"
  | "DELIVERED"
  | "COMPLETED"
  | "CANCELLED";

export interface OrderRead {
  id: number;
  user_id: number;
  status: OrderStatus;
  total_amount: number | string;
  created_at: string;
  paid_at: string | null;
  shipped_at: string | null;
  delivered_at: string | null;
  items: OrderItemRead[];
}

export interface OrderItemRead {
  id: number;
  product_id: number;
  quantity: number;
  unit_price: number | string;
  product: {
    id: number;
    name: string;
    brand: string | null;
    model: string | null;
    category: string;
    warranty_months: number | null;
  };
}

export type AfterSalesType =
  | "REFUND"
  | "EXCHANGE"
  | "RETURN_REFUND"
  | "WARRANTY_SERVICE";

export type OrdinaryAfterSalesType = Exclude<AfterSalesType, "WARRANTY_SERVICE">;

export type AfterSalesStatus =
  | "PENDING"
  | "PROCESSING"
  | "COMPLETED"
  | "REJECTED"
  | "CANCELLED";

export type WarrantyResolution = "REPAIR" | "REPLACEMENT";

export interface AfterSalesCaseCreated {
  id: number;
  order_item_id: number;
  type: AfterSalesType;
  status: AfterSalesStatus;
  reason: string;
  warranty_resolution: WarrantyResolution | null;
}

export interface AfterSalesCaseListItem {
  id: number;
  order_item_id: number;
  type: AfterSalesType;
  status: AfterSalesStatus;
  reason: string;
  warranty_resolution: WarrantyResolution | null;
  created_at: string;
  order_item: OrderItemRead;
}

export interface AfterSalesCaseDetail extends AfterSalesCaseListItem {
  user_id: number;
  refund_amount: number | string | null;
  updated_at: string;
}

export interface CreateAfterSalesCaseRequest {
  order_item_id: number;
  after_sales_type: OrdinaryAfterSalesType;
  reason: string;
}

export type HandoffStatus = "PENDING" | "PROCESSING" | "CLOSED";

export type HandoffReason =
  | "USER_REQUEST"
  | "MANUAL_REVIEW"
  | "AGENT_CANNOT_RESOLVE"
  | "KNOWLEDGE_INSUFFICIENT"
  | "TOOL_FAILURE"
  | "SYSTEM_ERROR";

export interface SupportHandoffSummary {
  ticket_id: number;
  conversation_id: number;
  status: HandoffStatus;
  reason: HandoffReason;
  summary: string;
  related_order_item_id: number | null;
  related_after_sales_case_id: number | null;
  support_agent_id: number | null;
  support_agent: DevIdentity | null;
  created_at: string;
}

export interface HandoffOrderContextRead {
  id: number;
  status: OrderStatus;
  created_at: string;
  paid_at: string | null;
  shipped_at: string | null;
  delivered_at: string | null;
}

export interface HandoffDetailRead extends SupportHandoffSummary {
  resolution_summary: string | null;
  accepted_at: string | null;
  closed_at: string | null;
  conversation_status: ConversationStatus;
  messages: MessageRead[];
  related_order_item: OrderItemRead | null;
  related_order: HandoffOrderContextRead | null;
  related_after_sales_case: AfterSalesCaseDetail | null;
}

export interface HumanWarrantyDecisionRead {
  case: HumanReviewCaseRead;
  message: MessageRead;
}

export interface HumanReviewCaseRead {
  id: number;
  user_id: number;
  order_item_id: number;
  type: AfterSalesType;
  reason: string;
  status: AfterSalesStatus;
  refund_amount: number | string | null;
  warranty_resolution: WarrantyResolution | null;
  created_at: string;
  updated_at: string;
}

export interface WarrantyApproveRequest {
  resolution: WarrantyResolution;
  review_note: string;
}

export interface WarrantyRejectRequest {
  review_note: string;
}

export interface ManualWarrantyApproveRequest {
  reason: string;
}

export interface ManualWarrantyRejectRequest {
  review_note: string;
}

export interface CloseHandoffRequest {
  resolution_summary: string;
}

export interface ApiErrorResponse {
  error?: {
    code?: string;
    message?: string;
    details?: unknown;
  };
  detail?: unknown;
}
