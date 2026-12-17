// The model portfolios, as fixed in docs/architecture/contracts.md section 3.
// The API has no call that lists them, so the edit form uses this list.
// The policy check on the server is still what decides.

export const SHELF = [
  { portfolio_id: 'MP-CON', name: 'Conservative Income', note: 'conservative' },
  { portfolio_id: 'MP-BAL', name: 'Balanced Growth', note: 'balanced' },
  { portfolio_id: 'MP-GRO', name: 'Long-Term Growth', note: 'growth' },
  { portfolio_id: 'MP-THM', name: 'Thematic Opportunities', note: 'growth, not on the approved shelf' },
] as const

export function portfolioName(id: string | null | undefined): string {
  if (!id) return 'no portfolio'
  return SHELF.find((p) => p.portfolio_id === id)?.name ?? id
}
