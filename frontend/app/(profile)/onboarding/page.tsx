// Onboarding — 3-step wizard (90s, threshold ≥3 cats OR 1cat+price, Option C fallback)
// Step1: Categories chips from GET /taxonomy (≥30 leaves) + attributes typeahead
// Step2: Budget slider min/max + currency + budget tier + GET /merchants multi-select
// Step3: Digest opt-in + IANA timezone auto-detect + preview 3 cards with why_for_you.display
// Skip → GET /feed returns fallback_popular + needs_onboarding:true + banner "Popular deals — complete your taste for personalized picks"
// Persist wizard to localStorage, copy "Improve your feed" (never SFT)
export default function OnboardingPage() {
  return <div>Onboarding wizard — see spec t.j7zu9x96cnl §5, mock pxl.cl/c4mtd</div>
}
