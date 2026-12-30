import { onMounted, ref } from 'vue'
import { useMarketData } from '@/features/market/utils/useMarketData'

export function useDashboard(pathname: string) {
  const { summary, providers, marketError, loadMarket } = useMarketData()
  const refreshRevision = ref(0)

  function refreshDashboard() {
    refreshRevision.value++
    void loadMarket()
  }
  const path = pathname.replace(/\/$/, '')
  const isMarket = path === '/market'
  const isWatchlist = path === '/watchlist'
  const isCandidate = path === '/candidate'
  const isAccount = path === '/account'
  const isCompanyResearch = path.startsWith('/company-research/')
  const title = `CareerInsights · ${isAccount ? 'My Account' : isCandidate ? 'Candidate' : isWatchlist ? 'Watchlist' : isCompanyResearch ? 'Company research' : isMarket ? 'Market' : 'Jobs'}`

  onMounted(() => {
    if (!isWatchlist && !isCandidate && !isAccount && !isCompanyResearch) void loadMarket()
  })

  return { summary, providers, marketError, loadMarket, refreshRevision, refreshDashboard, isMarket, isWatchlist, isCandidate, isAccount, isCompanyResearch, title }
}
