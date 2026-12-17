// The API shapes. Every type here comes from generated.ts, which is generated
// from the API's own OpenAPI document (openapi.json, written by
// `python -m fullbook.api.openapi`). Nothing here is typed by hand, so a
// change in the backend shows up as a type error in the web app.
//
//   make types         write openapi.json and generated.ts again
//   make types-check   fail if the checked-in copies are out of date (CI runs it)
//
// Dates and datetimes arrive as ISO strings.

import type { components } from './generated'

type Schemas = components['schemas']

// What the server sends. The OpenAPI document marks a field that has a default
// as optional, because a caller may leave it out. In a response the server
// always fills every field, so the types of things we read have none optional.
export type Sent<T> = T extends (infer Item)[]
  ? Sent<Item>[]
  : T extends object
    ? { [Key in keyof T]-?: Sent<T[Key]> }
    : T

// ---- gateway shapes, as the API passes them through -----------------------

export type Evidence = Sent<Schemas['Evidence']>
export type Account = Sent<Schemas['Account']>
export type AccountKind = Account['kind']
export type AccountsData = Sent<Schemas['AccountsData']>
export type ExternalFlow = Sent<Schemas['ExternalFlow']>
export type OneOff = Sent<Schemas['OneOff']>
export type CashFlowSummary = Sent<Schemas['CashFlowSummary']>
export type Person = Sent<Schemas['Person']>
export type Goal = Sent<Schemas['Goal']>
export type Commitment = Sent<Schemas['Commitment']>
export type LifeEvent = Sent<Schemas['LifeEvent']>
export type Consent = Sent<Schemas['Consent']>
export type HouseholdSummary = Sent<Schemas['HouseholdSummary']>
export type Profile = Sent<Schemas['Profile']>
export type RiskBand = Profile['risk_tolerance']
export type ProjectionInputs = Sent<Schemas['ProjectionInputs']>
export type ProjectionPoint = Sent<Schemas['ProjectionPoint']>
export type GoalResult = Sent<Schemas['GoalResult']>
export type Projection = Sent<Schemas['Projection']>
export type ReasonCode = Sent<Schemas['ReasonCode']>
export type Score = Sent<Schemas['Score']>
export type Draft = Sent<Schemas['Draft']>
export type DraftKind = Draft['kind']

// ---- the app's own shapes ---------------------------------------------------

export type User = Sent<Schemas['User']>
export type ModelInfo = Sent<Schemas['ModelInfo']>
export type RuleOutcome = Schemas['RuleOutcome']
export type RuleResult = Sent<Schemas['RuleResult']>
export type Statement = Sent<Schemas['Statement']>
export type DroppedStatement = Sent<Schemas['DroppedStatement']>
export type Recommendation = Sent<Schemas['Recommendation']>
export type RecommendationKind = Recommendation['kind']
export type BalanceSheetLine = Sent<Schemas['BalanceSheetLine']>
export type BalanceSheet = Sent<Schemas['BalanceSheet']>
export type CheckerVerdict = Sent<Schemas['CheckerVerdict']>
export type PlanStatus = Schemas['PlanStatus']
export type Lane = Schemas['Lane']
export type Edit = Sent<Schemas['Edit']>
export type Approval = Sent<Schemas['Approval']>
export type Plan = Sent<Schemas['Plan']>
export type PlanDetail = Sent<Schemas['PlanDetail']>
export type QueueItem = Sent<Schemas['QueueItem']>
export type Insight = Sent<Schemas['Insight']>
export type InsightKind = Insight['kind']
export type AuditEvent = Sent<Schemas['AuditEvent']>
export type AuditFilters = Sent<Schemas['AuditFilters']>
export type RunInfo = Sent<Schemas['RunInfo']>
export type AskAnswer = Sent<Schemas['AskAnswer']>
export type EditValidationResponse = Sent<Schemas['EditValidationResponse']>
export type PlanSummary = Sent<Schemas['PlanSummary']>
export type HouseholdView = Sent<Schemas['HouseholdView']>
export type RuleInfo = Sent<Schemas['RuleInfo']>
export type ToolInfo = Sent<Schemas['ToolInfo']>
export type AgentScope = Sent<Schemas['AgentScope']>
export type ControlsView = Sent<Schemas['ControlsView']>
export type Metrics = Sent<Schemas['Metrics']>
export type SystemStatus = Sent<Schemas['SystemStatus']>

// ---- request bodies, as the API accepts them --------------------------------
// A field with a default on the server may be left out here.

export type AskRequest = Schemas['AskRequest']
export type EditValidationRequest = Schemas['EditValidationRequest']
export type ApproveRequest = Schemas['ApproveRequest']
/** An edit as a request carries it. `old` and `new` may be left out, for example when a line is removed. */
export type EditInput = Schemas['Edit']
export type RejectRequest = Schemas['RejectRequest']
export type StartRunRequest = Schemas['StartRunRequest']
